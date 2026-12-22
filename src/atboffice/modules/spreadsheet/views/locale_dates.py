# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Built-in date formats that follow the system's regional settings (#771).

Excel shows built-in number format 14 (``m/d/yyyy``) and 22 (``m/d/yyyy h:mm``)
in the operating system's short date: 14/03/2012 in Britain, 2012/3/14 in China.
The file keeps the built-in id, so only the display changes.
"""

from __future__ import annotations

import re
from functools import lru_cache

from PySide6.QtCore import QLocale

#: Built-in format 14, as the reader names it.
BUILTIN_SHORT_DATE = "m/d/yyyy"
#: Built-in format 22.
BUILTIN_SHORT_DATE_TIME = "m/d/yyyy h:mm"

_QT_TOKEN = re.compile(r"'[^']*'|y+|M+|d+|.", re.DOTALL)


def excel_short_date(qt_pattern: str) -> str | None:
    """Excel's format code for a Qt short-date pattern, year in four digits.

    Returns None for a pattern that is not a plain day-month-year date.
    """
    out: list[str] = []
    seen = set()
    for tok in _QT_TOKEN.findall(qt_pattern):
        ch = tok[0]
        if ch == "y":
            out.append("yyyy")
        elif ch == "M":
            if len(tok) > 2:
                return None  # month names
            out.append("m" * len(tok))
        elif ch == "d":
            if len(tok) > 2:
                return None  # weekday names
            out.append("d" * len(tok))
        elif ch == "'":
            out.append('"' + tok[1:-1] + '"' if len(tok) > 2 else "")
            continue
        elif ch.isalpha():
            return None
        else:
            out.append(ch)
            continue
        seen.add(ch)
    return "".join(out) if seen == {"y", "M", "d"} else None


@lru_cache(maxsize=8)
def _short_date_for(locale_name: str, pattern: str) -> str:
    if locale_name in ("C", "POSIX", "en_US"):
        return BUILTIN_SHORT_DATE
    return excel_short_date(pattern) or BUILTIN_SHORT_DATE


def system_short_date() -> str:
    """The system's short date as an Excel format code (``m/d/yyyy`` when unknown)."""
    loc = QLocale.system()
    return _short_date_for(loc.name(), loc.dateFormat(QLocale.FormatType.ShortFormat))


def display_format(code: str) -> str:
    """``code`` as Excel shows it: the built-in short date formats in the system's."""
    if code == BUILTIN_SHORT_DATE:
        return system_short_date()
    if code == BUILTIN_SHORT_DATE_TIME:
        return system_short_date() + " h:mm"
    return code
