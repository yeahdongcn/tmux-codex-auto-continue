#!/usr/bin/env python3
"""Test agy prompt recognition and per-process retry limits."""

import runpy
from unittest.mock import patch

from agy_integration import LIMIT, NETWORK, VERIFY, WATCHER

watcher = runpy.run_path(str(WATCHER))
terminal_event = watcher["terminal_event"]
idle_prompt = watcher["idle_prompt"]
PaneState = watcher["PaneState"]
Event = watcher["Event"]
ERROR_ID = "12345678-1234-1234-1234-123456789abc-12345"


def screen(message: str) -> str:
    rule = "─" * 80
    return (
        f"⚠ {message}\nError ID: {ERROR_ID}\n\n{rule}\n>\n{rule}\n"
        "? for shortcuts   auto · Gemini 4 Carbon · high\n"
    )


def event(text: str):
    return terminal_event(text, len(text.splitlines()) - 3)


def idle() -> str:
    rule = "─" * 80
    return f"previous output\n\n{rule}\n>\n{rule}\n? for shortcuts   auto · Gemini 4 Carbon · high\n"


def main() -> None:
    verify = Event("403", ERROR_ID)
    for message, kind in (
        (VERIFY, "403"),
        (VERIFY.replace("'", '"'), "403"),
        (VERIFY.replace("account to", "account\n  to"), "403"),
        (NETWORK, "network"),
        (NETWORK.replace("connecting", "connec\nting"), "network"),
        (LIMIT, "429"),
        ("Error code: 429", "429"),
        ("Error code: 429 - Too Many Requests", "429"),
        ("429 Too Many Requests", "429"),
    ):
        assert event(screen(message)) == Event(kind, ERROR_ID), message
    for message in (
        VERIFY.replace("Verify your account to continue.", "Permission denied."),
        VERIFY.replace("403", "401"),
        NETWORK + " other",
        LIMIT.replace("429", "4290"),
        "Other 429",
    ):
        assert event(screen(message)) is None
    text = screen(NETWORK)
    for invalid in (
        " " + text,
        "> " + text,
        text.replace("⚠ ", ""),
        text.replace("Error ID:", "invalid:"),
        text.replace(ERROR_ID, "malformed"),
        text.replace("\n\n", "\n● Working\n\n"),
        text.replace("\n\n", "\n> Continue\n\n"),
        text.replace("\n>\n", "\n> user draft\n"),
        text.replace("? for shortcuts", "esc to cancel"),
        text + "more output\n",
    ):
        assert event(invalid) is None
    assert terminal_event(text, 3) is None
    idle_text = idle()
    assert idle_prompt(idle_text, len(idle_text.splitlines()) - 3)
    assert not idle_prompt(text, len(text.splitlines()) - 3)

    # Each 403 retry may fail with a new ID. A failed submission, duplicate
    # frame or redraw must neither consume nor replenish the three attempts.
    state = PaneState("pane-a")
    for i in range(3):
        failure = Event("403", f"{ERROR_ID[:-5]}{12345 + i}")
        assert state.ready(failure)
        assert state.ready(failure)
        state.submitted(failure)
        assert not state.ready(failure)
        assert not state.ready(None)
    new = Event("403", "new")
    assert not state.ready(new)
    assert not state.ready(None)
    assert not state.ready(new)
    assert PaneState("pane-b").ready(new)

    # Network failures bypass the shared limit without changing its deadline.
    other = Event("network", "network")
    assert state.ready(other)
    deadline = state.deadline
    state.submitted(other)
    assert not state.ready(other)
    assert state.deadline == deadline
    assert not state.ready(new)
    assert not state.ready(Event("429", "limit"))

    # Replay a run of 11 fresh 429 IDs at four-minute intervals. The same
    # policy applies when the error codes switch between attempts.
    for kinds in (("429",), ("403",), ("403", "429")):
        burst = PaneState("burst")
        sent = []
        with patch.dict(PaneState.ready.__globals__, {"now": lambda: clock}):
            for i in range(11):
                clock = 100 + i * 240
                error = Event(kinds[i % len(kinds)], f"id-{i}")
                if burst.ready(error):
                    burst.submitted(error)
                    sent.append(i)
            assert sent == [0, 1, 2]
            checkpoint = burst.checkpoint()
            assert "id-2" not in checkpoint
            assert PaneState.restore("other", checkpoint).ready(error)
            burst = PaneState.restore("burst", checkpoint)
            clock = 100 + 2 * 240 + 3599.999
            assert not burst.ready(error)
            clock += 0.001
            assert not burst.ready(None)
            assert not burst.ready(Event(kinds[0], "id-2"))
            assert burst.ready(error)
            # A late, successful submission starts a full hour from the
            # actual send. A failed final guard consumes no retry.
            clock += 120
            assert burst.ready(error)
            burst.submitted(error)
            clock += 3599
            assert not burst.ready(new)
            clock += 1
            assert not burst.ready(error)
            assert burst.ready(new)

    # One clean frame amid redraws, a draft, a busy turn or an unsupported
    # error must not replenish the retry count.
    y = len(idle_text.splitlines()) - 3
    for invalid in (
        "",
        idle_text.replace("previous output", ""),
        idle_text.replace("previous output", "> Continue"),
        idle_text.replace("previous output", "⚠ Other error"),
        idle_text.replace("previous output", "Error ID: malformed"),
        idle_text.replace("? for shortcuts", "esc to cancel"),
        idle_text.replace("\n>\n", "\n> draft\n"),
        idle_text + "more output\n",
    ):
        assert state.observe(idle_text, y) is None
        assert state.observe(invalid, y) is None
        assert not state.ready(new)
    assert state.observe(idle_text, y) is None
    assert not state.ready(new)
    assert state.observe(idle_text, y) is None
    assert state.ready(new)
    assert not state.ready(verify)

    # No send after a pane changes owner or stops showing the same error.
    row = "|".join(
        ["1", "$1", "@1", "%1", "2", "4", "80", "7", *watcher["REQUIRED"].values()]
    )
    submit = watcher["submit"]
    for frame, identity in ((None, "old"), (new, "old"), (verify, "new")):
        with patch.dict(
            submit.__globals__,
            {
                "capture": lambda *_: frame,
                "agy_identity": lambda *_: identity,
                "tmux": lambda *_: (_ for _ in ()).throw(
                    AssertionError("unexpected send")
                ),
            },
        ):
            assert not submit("socket", row, "old", verify)
    print("agy-unit: PASS")


if __name__ == "__main__":
    main()
