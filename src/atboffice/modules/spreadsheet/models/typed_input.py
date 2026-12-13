# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel-style parsing of typed cell entries and their edit text (issue 598, L21/L23).

:func:`parse_entry` turns what a person types into a value and, when the entry
implies one, a number format (``12%`` -> 0.12 with ``0%``). :func:`edit_text`
is the reverse: what the formula bar and in-cell editor show for a stored cell.
"""

from __future__ import annotations

import datetime
import math
import re
from typing import Any

from atboffice.drawing.numfmt import date_to_serial, serial_to_parts

_CURRENCY = "$¥￥€£"
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+"
_NUMBER_RE = re.compile(
    rf"^(?P<sign>[+-])?(?P<cur>[{_CURRENCY}])?(?P<num>{_NUM})(?P<exp>[eE][+-]?\d+)?(?P<pct>%)?$"
)
_FRACTION_RE = re.compile(r"^(?P<sign>-)?(?P<whole>\d+) (?P<n>\d+)/(?P<d>\d+)$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_TIME_RE = re.compile(
    r"^(?P<h>\d{1,2}):(?P<m>\d{1,2})(?::(?P<s>\d{1,2}(?:\.\d+)?))?\s*(?P<ap>[AaPp][Mm]?)?$"
)


def _number(text: str) -> tuple[float | int, str | None] | None:
    t = text.strip()
    neg_paren = t.startswith("(") and t.endswith(")")
    if neg_paren:
        t = t[1:-1].strip()
    # A currency sign may come before or after the minus sign: -$5 and $-5.
    if len(t) > 1 and t[0] in _CURRENCY and t[1] in "+-":
        t = t[1] + t[0] + t[2:]
    m = _NUMBER_RE.match(t)
    if m is None:
        return None
    num = m.group("num")
    grouped = "," in num
    decimals = len(num.split(".", 1)[1]) if "." in num else 0
    raw = num.replace(",", "") + (m.group("exp") or "")
    try:
        value: float | int = float(raw) if ("." in raw or m.group("exp")) else int(raw)
    except ValueError:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if m.group("sign") == "-" or neg_paren:
        value = -value
    fmt: str | None = None
    if m.group("pct"):
        value = value / 100
        fmt = "0%" if decimals == 0 else "0." + "0" * decimals + "%"
    elif m.group("cur"):
        fmt = f'"{m.group("cur")}"#,##0' + (".00" if decimals else "")
        if m.group("cur") == "$":
            fmt = "$#,##0" + (".00" if decimals else "")
    elif m.group("exp"):
        fmt = "0.00E+00"
    elif grouped:
        fmt = "#,##0" + (".00" if decimals else "")
    if isinstance(value, float) and value.is_integer() and not m.group("exp") and fmt is None:
        return value, None
    return value, fmt


def _fraction(text: str) -> tuple[float, str] | None:
    m = _FRACTION_RE.match(text.strip())
    if m is None or int(m.group("d")) == 0:
        return None
    value = int(m.group("whole")) + int(m.group("n")) / int(m.group("d"))
    return (-value if m.group("sign") else value), "# ?/?"


def _time(text: str) -> tuple[float, str] | None:
    m = _TIME_RE.match(text.strip())
    if m is None:
        return None
    h, mi = int(m.group("h")), int(m.group("m"))
    s = float(m.group("s") or 0)
    ap = (m.group("ap") or "").lower()
    if ap:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap.startswith("p") else 0)
    if h > 23 or mi > 59 or s >= 60:
        return None
    fmt = "h:mm" + (":ss" if m.group("s") else "") + (" AM/PM" if ap else "")
    return (h * 3600 + mi * 60 + s) / 86400, fmt


def _month(name: str) -> int | None:
    key = name[:3].lower()
    return _MONTHS.index(key) + 1 if key in _MONTHS else None


def _date(text: str, today: datetime.date) -> tuple[int, str] | None:
    t = text.strip()
    parts = re.split(r"[/\-]", t)
    if len(parts) not in (2, 3) or not all(parts):
        return None
    sep = "/" if "/" in t else "-"
    y: int | None
    if all(p.isdigit() for p in parts):
        nums = [int(p) for p in parts]
        if len(parts) == 3 and len(parts[0]) == 4:  # 2024/1/2
            y, mo, d = nums
            fmt = f"yyyy{sep}m{sep}d"
        elif len(parts) == 3:  # 1/2/2024 or 1/2/24
            mo, d, y = nums
            if len(parts[2]) <= 2:
                y += 2000 if y < 30 else 1900
            fmt = f"m{sep}d{sep}yyyy"
        elif len(parts[0]) == 4:  # 2024/1 -> 1st of the month
            y, mo, d = nums[0], nums[1], 1
            fmt = "yyyy/m" if sep == "/" else "mmm-yy"
        else:  # 1/2 -> this year
            mo, d = nums
            y = today.year
            fmt = "d-mmm"
    else:
        # 2-Jan, 2-Jan-2024, Jan-24
        mon_idx = next((i for i, p in enumerate(parts) if not p.isdigit()), -1)
        mo_opt = _month(parts[mon_idx])
        if mo_opt is None or sum(not p.isdigit() for p in parts) != 1:
            return None
        mo = mo_opt
        nums = [int(p) for i, p in enumerate(parts) if i != mon_idx]
        if len(parts) == 3 and mon_idx == 1:
            d, y = nums
            if y < 100:
                y += 2000 if y < 30 else 1900
            fmt = "d-mmm-yy"
        elif len(parts) == 2 and mon_idx == 1:
            d, y = nums[0], today.year
            fmt = "d-mmm"
        elif len(parts) == 2 and mon_idx == 0:
            d, y = 1, nums[0]
            if y < 100:
                y += 2000 if y < 30 else 1900
            fmt = "mmm-yy"
        else:
            return None
    try:
        datetime.date(y, mo, d)
    except ValueError:
        return None
    if y < 1900:
        return None
    return date_to_serial(y, mo, d), fmt


def parse_entry(text: str, today: datetime.date | None = None) -> tuple[Any, str | None]:
    """Value (and implied number format) of a typed constant entry.

    A leading apostrophe forces text; ``1_000`` and ``1e999`` stay text.
    """
    if text == "":
        return None, None
    if text.startswith("'"):
        return text[1:], None
    t = text.strip()
    if t.upper() == "TRUE":
        return True, None
    if t.upper() == "FALSE":
        return False, None
    for parse in (_number, _fraction, _time):
        res = parse(t)
        if res is not None:
            return res
    today = today or datetime.date.today()
    if " " in t:
        d_part, _, t_part = t.partition(" ")
        d_res, t_res = _date(d_part, today), _time(t_part)
        if d_res is not None and t_res is not None:
            date_fmt = d_res[1] if "y" in d_res[1] else "yyyy/m/d"
            return d_res[0] + t_res[0], f"{date_fmt} {t_res[1]}"
    res_d = _date(t, today)
    if res_d is not None:
        return res_d
    return text, None


def number_stored_as_text(cell: Any) -> bool:
    """A text value that would be a number if typed (Excel's error-check rule)."""
    value = getattr(cell, "value", None)
    if not isinstance(value, str) or cell.quote_prefix or cell.formula or not value.strip():
        return False
    if (cell.format_code or "General") == "@":
        return False
    return _number(value) is not None


def _general(v: float) -> str:
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e15):
        return str(int(v))
    return f"{v:.15g}".replace("e+", "E+").replace("e-", "E-")


def _is_date_code(code: str) -> bool:
    from atboffice.drawing.numfmt import _is_date_format

    return _is_date_format(code)


def edit_text(cell: Any) -> str:
    """What the formula bar and in-cell editor show for ``cell`` (Excel's edit text)."""
    if cell is None:
        return ""
    if cell.formula:
        return "=" + cell.formula.lstrip("=")
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        code = cell.format_code or "General"
        if code != "General" and _is_date_code(code) and value >= 0:
            p = serial_to_parts(float(value))
            has_date = int(value) != 0
            frac = float(value) - int(value)
            date_s = f"{p.year}/{p.month}/{p.day}" if has_date else ""
            time_s = ""
            if frac > 1e-9 or not has_date:
                time_s = f"{p.hour}:{p.minute:02d}:{p.second:02d}"
            return " ".join(s for s in (date_s, time_s) if s)
        if code.endswith("%") and "%" not in code[:-1]:
            return _general(round(value * 100, 13)) + "%"
        return _general(value)
    code_attr = getattr(value, "code", None)
    if code_attr is not None:
        return str(code_attr)
    return ("'" if cell.quote_prefix else "") + str(value)
