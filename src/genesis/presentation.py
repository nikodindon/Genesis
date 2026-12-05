"""Plain terminal rendering for untrusted provider output."""

import re

# C0/C1, DEL and bidi formatting controls; allow tabs and newlines in messages.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def terminal_text(text: str) -> str:
    return _CONTROL.sub("", text)


def terminal_label(text: str) -> str:
    return " ".join(terminal_text(text).split())
