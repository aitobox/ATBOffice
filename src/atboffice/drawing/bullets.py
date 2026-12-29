# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bullets and automatic numbers of DrawingML text (``a:buChar``, ``a:buAutoNum``)."""

from __future__ import annotations

from typing import Any


def _int_to_roman(n: int, upper: bool = False) -> str:
    """Convert positive integer to Roman numeral string."""
    if n <= 0:
        return str(n)
    numerals = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    out: list[str] = []
    rem = n
    for val, sym in numerals:
        while rem >= val:
            out.append(sym)
            rem -= val
    res = "".join(out)
    return res if upper else res.lower()


def _int_to_alpha(n: int, upper: bool = False) -> str:
    """Convert 1-based integer to Excel/OOXML alphabetic sequence (a, b, ..., z, aa)."""
    if n <= 0:
        return str(n)
    out: list[str] = []
    rem = n
    base = ord("A") if upper else ord("a")
    while rem > 0:
        rem -= 1
        out.append(chr(base + (rem % 26)))
        rem //= 26
    return "".join(reversed(out))


_AUTONUM_SUFFIX = {
    "Period": "{}.",
    "ParenR": "{})",
    "ParenBoth": "({})",
    "Plain": "{}",
    "Minus": "{}-",
}

_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def format_bullet_number(index: int, scheme: str | None = None) -> str:
    """Format a 1-based list counter according to OOXML ``buAutoNum`` scheme.

    Covers the arabic, alpha and roman families with every suffix (Period, ParenR,
    ParenBoth, Plain), double-byte arabic and circled numbers.
    """
    sc = (scheme or "arabicPeriod").strip()
    if sc.startswith("circleNum") and 1 <= index <= len(_CIRCLED):
        return _CIRCLED[index - 1]
    if sc in ("arabic1Minus", "arabic2Minus"):
        return f"{index} -" if sc == "arabic1Minus" else f"- {index} -"
    if sc.startswith("arabicDb"):
        digits = "".join(chr(0xFF10 + int(d)) for d in str(index))
        return digits + ("．" if sc.endswith("Period") else "")
    for prefix, fmt in (
        ("arabic", str),
        ("alphaLc", lambda n: _int_to_alpha(n, upper=False)),
        ("alphaUc", lambda n: _int_to_alpha(n, upper=True)),
        ("romanLc", lambda n: _int_to_roman(n, upper=False)),
        ("romanUc", lambda n: _int_to_roman(n, upper=True)),
    ):
        suffix = _AUTONUM_SUFFIX.get(sc[len(prefix) :]) if sc.startswith(prefix) else None
        if suffix is not None:
            return suffix.format(fmt(index))
    return f"{index}."


def bullet_glyph(char: Any) -> str:
    """The glyph PowerPoint draws for a ``buChar``: only its first character.

    ``<a:buChar char="••"/>`` shows a single bullet. The model keeps the
    file's text so saving does not change it.
    """
    text = str(char or "")
    return text[:1]
