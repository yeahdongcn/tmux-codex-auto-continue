#!/usr/bin/env python3
"""Test per-pane agy recovery on a private tmux server with a fake TUI."""

from __future__ import annotations

import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty
from pathlib import Path

WATCHER = Path(__file__).resolve().parents[1] / "bin" / "tmux-agy-auto-continue"
SESSION = "agy_magi2"
VERIFY = (
    "Error code: 403 - {'error': {'message': 'Verify your account to continue.', "
    "'type': 'upstream_error', 'param': '', 'code': 403}}"
)
NETWORK = "There was a network issue connecting to the server, please try again."
LIMIT = "Error code: 429 - {'error': {'message': 'Too many requests', 'code': 429}}"


def fake_agy(screen: Path) -> None:
    """Render agy rows, leave the cursor in the composer and record raw keys."""
    tty.setraw(0)
    width, height = os.get_terminal_size()
    rule = "─" * width
    footer = "? for shortcuts" + "auto · Gemini 4 Carbon · high".rjust(width - 15)
    previous = ""
    with screen.with_suffix(".keys").open("wb", buffering=0) as keys:
        while True:
            current = screen.read_text()
            if current and current != previous:
                previous = current
                number = int(current)
                message = [VERIFY, NETWORK, NETWORK, LIMIT][number]
                draft = "draft" if number == 1 else ""
                print(
                    f"\033[2J\033[{height - 6};1H⚠ {message}\r\n"
                    f"Error ID: 12345678-abcd-4abc-b123-123456789abc-{10000 + number}\r\n\r\n"
                    f"{rule}\r\n> {draft}\r\n{rule}\r\n{footer}"
                    f"\033[{height - 2};3H",
                    end="",
                    flush=True,
                )
            if select.select([0], [], [], 0.05)[0]:
                keys.write(os.read(0, 4096))


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="agy-test-") as directory:
        root = Path(directory)
        home = root / "home"
        agy = home / ".local" / "bin" / "agy"
        agy.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, agy)
        socket = str(root / "tmux.sock")
        env = dict(
            os.environ, HOME=str(home), XDG_RUNTIME_DIR=directory, LC_ALL="C.UTF-8"
        )
        env.pop("TMUX", None)
        env.pop("TMUX_PANE", None)
        server = ["tmux", "-f", "/dev/null", "-S", socket]

        def tmux(*args: str) -> str:
            return subprocess.check_output([*server, *args], text=True, env=env).strip()

        def create(name: str, initial: str, executable: str = str(agy)) -> str:
            screen = root / name
            screen.write_text(initial)
            pane = tmux(
                "new-session",
                "-d",
                "-s",
                name,
                "-x",
                "151",
                "-y",
                "20",
                "-P",
                "-F",
                "#{pane_id}",
                executable,
                str(Path(__file__).resolve()),
                "--fake-agy",
                str(screen),
            )
            for _ in range(100):
                if "Error ID:" in tmux("capture-pane", "-p", "-t", pane):
                    return pane
                time.sleep(0.05)
            raise AssertionError(f"fake agy did not render in {name}")

        def expect_keys(expected: bytes, name: str = SESSION) -> None:
            keys = (root / name).with_suffix(".keys")
            for _ in range(100):
                assert watcher.poll() is None, "agy watcher exited unexpectedly"
                data = keys.read_bytes()
                if data == expected:
                    return
                assert expected.startswith(data), (name, data)
                time.sleep(0.05)
            raise AssertionError(
                (name, expected, data, tmux("capture-pane", "-p", "-t", name))
            )

        watcher = None
        try:
            other = SESSION + "_other"
            create(other, "2")
            create("agy_lookalike", "2", sys.executable)
            synced = create("synced", "2")
            tmux("set-window-option", "-t", synced, "synchronize-panes", "on")
            pane = create(SESSION, "0")
            screen = root / SESSION
            tmux("set-option", "-g", "@agy-auto-continue", "on")
            watcher = subprocess.Popen(
                [sys.executable, str(WATCHER), "--socket", socket],
                env=env,
            )
            expect_keys(b"Continue\r", other)
            # Created after the first recovery, with an unrelated session name.
            create("project_notes", "3")
            expect_keys(b"Continue\r", "project_notes")
            time.sleep(1.5)
            expect_keys(b"")  # Startup verification error must wait an hour.
            screen.write_text("1")
            time.sleep(1.5)
            expect_keys(b"")  # Cursor at the start of an existing draft.
            tmux("copy-mode", "-t", pane)
            screen.write_text("2")
            time.sleep(1.5)
            assert tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}") == "1"
            expect_keys(b"")
            tmux("send-keys", "-t", pane, "-X", "cancel")
            expect_keys(b"Continue\r")
            screen.write_text("3")
            expect_keys(b"Continue\rContinue\r")
            time.sleep(1.5)  # The same Error ID is still visible.
            expect_keys(b"Continue\rContinue\r")
            expect_keys(b"Continue\r", other)
            expect_keys(b"Continue\r", "project_notes")
            expect_keys(b"", "agy_lookalike")
            expect_keys(b"", "synced")
            # A second start must leave this watcher's deadlines and latches intact.
            subprocess.run(watcher.args, env=env, timeout=5, check=True)
            tmux("set-option", "-g", "@agy-auto-continue", "off")
            create("disabled", "2")
            time.sleep(1.2)
            expect_keys(b"", "disabled")
            tmux("set-option", "-g", "@agy-auto-continue", "on")
            expect_keys(b"Continue\r", "disabled")
            expect_keys(b"Continue\rContinue\r")
            # Advance only this test watcher's verification delay. The unit
            # test separately checks the production boundary at 3,600 s.
            watcher.terminate()
            watcher.wait(timeout=5)
            tmux("set-option", "-g", "@agy-auto-continue", "off")
            delayed = create("verification", "0")
            tmux("set-option", "-t", delayed, "@agy-auto-continue", "on")
            watcher = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "import runpy, sys; watch = runpy.run_path(sys.argv[1])['watch']; "
                    "watch.__globals__['VERIFY_DELAY'] = 2; sys.exit(watch(sys.argv[2]))",
                    str(WATCHER),
                    socket,
                ],
                env=env,
            )
            time.sleep(1.2)
            expect_keys(b"", "verification")
            expect_keys(b"Continue\r", "verification")
            time.sleep(1.2)
            expect_keys(b"Continue\r", "verification")
            expect_keys(b"Continue\rContinue\r")
            print("agy-integration: PASS")
        finally:
            if watcher is not None and watcher.poll() is None:
                watcher.terminate()
                watcher.wait(timeout=5)
            subprocess.run([*server, "kill-server"], env=env, check=False)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fake-agy"]:
        fake_agy(Path(sys.argv[2]))
    else:
        main()
