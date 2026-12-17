#!/usr/bin/env python3
"""Test agy prompt recognition and per-process retry deadlines without sleeping."""

import runpy
from unittest.mock import patch

from agy_integration import LIMIT, NETWORK, VERIFY, WATCHER

watcher = runpy.run_path(str(WATCHER))
terminal_event = watcher["terminal_event"]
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

    # Distinct IDs have independent deadlines, even for identical messages.
    state = PaneState("pane-a")
    assert not state.ready(verify, 10)
    assert not state.ready(verify, 3609.999)
    assert not state.ready(None, 3610)
    assert state.ready(verify, 3610)
    state.sent.append(verify.error_id)
    assert not state.ready(verify, 8000)
    new = Event("403", "new")
    assert not state.ready(new, 8000)
    assert not state.ready(new, 11599)
    assert state.ready(new, 11600)
    other = PaneState("pane-b")
    assert not other.ready(new, 11600)
    assert other.ready(Event("network", "n"), 11600)
    assert other.ready(Event("429", "r"), 11600)
    assert not other.ready(new, 11601)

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
