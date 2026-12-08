# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formula typing aids: function-name completion and the argument hint.

Pure text functions, so the in-cell editor and the tests share them.
"""

from __future__ import annotations

import html
import re

from atboffice.modules.spreadsheet.calc.fn_info import ALL_FUNCTIONS_CATALOG

_IDENT_TAIL = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*$")
# A function name may start after these (or at the start of the formula).
_STARTERS = set("=(,+-*/^&<>:; ")


def _in_string(text: str) -> bool:
    return text.count('"') % 2 == 1


def completion_prefix(text: str, pos: int) -> str | None:
    """The partial function name just before ``pos`` in a formula, or None."""
    if not text.startswith("="):
        return None
    head = text[:pos]
    if _in_string(head):
        return None
    m = _IDENT_TAIL.search(head)
    if m is None:
        return None
    before = head[: m.start()]
    if before and before[-1] not in _STARTERS:
        return None
    if before.endswith("!") or "!" in m.group(0):
        return None
    return m.group(0)


def completions(prefix: str, limit: int = 12) -> list[str]:
    """Function names starting with ``prefix`` (classic Excel 2003 functions first)."""
    p = prefix.upper()
    hits = [info for name, info in ALL_FUNCTIONS_CATALOG.items() if name.startswith(p)]
    hits.sort(key=lambda info: (not info.classic, info.name))
    return [info.name for info in hits[:limit]]


def call_context(text: str, pos: int) -> tuple[str, int] | None:
    """(function name, 0-based argument index) of the call the caret is inside."""
    if not text.startswith("="):
        return None
    stack: list[list[object]] = []
    in_str = False
    i = 0
    head = text[:pos]
    while i < len(head):
        ch = head[i]
        if ch == '"':
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                m = _IDENT_TAIL.search(head[:i])
                stack.append([m.group(0).upper() if m else "", 0])
            elif ch == ")":
                if stack:
                    stack.pop()
            elif ch == "," and stack:
                stack[-1][1] = int(stack[-1][1]) + 1  # type: ignore[call-overload]
        i += 1
    while stack:
        name, idx = stack[-1]
        if name and name in ALL_FUNCTIONS_CATALOG:
            return str(name), int(idx)  # type: ignore[call-overload]
        stack.pop()
    return None


def signature_html(name: str, arg_index: int) -> str:
    """``NAME(arg1, [arg2], ...)`` with the current argument in bold."""
    info = ALL_FUNCTIONS_CATALOG.get(name.upper())
    if info is None:
        return ""
    args = list(info.args)
    current = arg_index
    if args and args[-1] == "..." and arg_index >= len(args) - 1:
        current = len(args) - 2  # repeating argument
    parts = [
        f"<b>{html.escape(arg)}</b>" if i == current else html.escape(arg)
        for i, arg in enumerate(args)
    ]
    return f"{info.name}({', '.join(parts)})"
