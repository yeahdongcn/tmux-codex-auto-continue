#!/usr/bin/env python3
"""Exercise checkout installation and startup on a private tmux socket."""

import os
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "tmux-agy-auto-continue"
START = f"# >>> {NAME} >>>"
CODEX = (
    "# >>> tmux-codex-auto-continue >>>\n"
    "set -goq @codex-auto-continue off\n"
    "# <<< tmux-codex-auto-continue <<<\n"
)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="agy-install-") as directory:
        root = Path(directory)
        home = root / "temporary home"
        home.mkdir()
        config = home / ".tmux.conf"
        script = home / ".local/bin" / NAME
        log = home / ".cache" / f"{NAME}.log"
        socket = str(root / "test socket")
        env = dict(os.environ, HOME=str(home), XDG_RUNTIME_DIR=directory)
        env.pop("TMUX", None)
        env.pop("TMUX_PANE", None)

        def install(*args: str, check: bool = True) -> int:
            return subprocess.run(
                ["sh", str(ROOT / "install-agy.sh"), *args],
                cwd=home,
                env=env,
                check=check,
                capture_output=True,
            ).returncode

        def tmux(*args: str) -> str:
            return subprocess.check_output(
                ["tmux", "-S", socket, "-f", str(config), *args], text=True, env=env
            ).strip()

        config.write_text(CODEX)
        config.chmod(0o640)
        install()
        assert script.read_bytes() == (ROOT / "bin" / NAME).read_bytes()
        assert os.access(script, os.X_OK)
        assert config.stat().st_mode & 0o777 == 0o640
        first = config.read_text()
        assert first.startswith(CODEX) and first.count(START) == 1
        trailing = "set -g mouse on\n"
        config.write_text(first + trailing)
        install()
        assert config.read_text() == first + trailing
        assert not log.exists()

        tmux("new-session", "-d", "sleep", "60")
        try:
            assert tmux("show-options", "-gqv", "@agy-auto-continue") == "on"
            assert tmux("show-options", "-gqv", "@codex-auto-continue") == "off"
            server = tmux("display-message", "-p", "#{pid}")
            for _ in range(100):
                if log.exists() and f"server {server}" in log.read_text():
                    break
                time.sleep(0.05)
            else:
                raise AssertionError(
                    log.read_text() if log.exists() else "no watcher log"
                )
            assert log.stat().st_mode & 0o777 == 0o600
            install("--uninstall")
            assert not script.exists()
            assert config.read_text() == CODEX + trailing
            assert tmux("display-message", "-p", "#{pid}") == server
            assert tmux("show-options", "-gqv", "@agy-auto-continue") == "on"
        finally:
            tmux("kill-server")

        install("--uninstall")
        assert config.read_text() == CODEX + trailing
        malformed = CODEX + START + "\n" + trailing
        config.write_text(malformed)
        for args in [(), ("--uninstall",)]:
            assert install(*args, check=False) != 0
            assert config.read_text() == malformed
            assert not script.exists()
        print("agy-install-integration: PASS")


if __name__ == "__main__":
    main()
