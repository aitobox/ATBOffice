# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Category labels that are numbers or dates, shown in their number format (#1102)."""

from __future__ import annotations

import logging
from typing import Any

from atboffice.drawing.locale_dates import display_format
from atboffice.drawing.numfmt import _is_date_format, format_value

logger = logging.getLogger(__name__)


def category_text(value: float, code: str, date1904: bool = False) -> str:
    """``value`` as a label in the number format ``code``; "" when it does not fit it.

    The built-in short date follows the system's regional settings, as in Office.
    """
    try:
        shown = format_value(value, display_format(code), date1904=date1904)
    except (ValueError, ArithmeticError):
        logger.debug("Could not format a category as %r", code, exc_info=True)
        return ""
    return "" if shown.is_error else shown.text


def _is_date(code: str) -> bool:
    try:
        return _is_date_format(code)
    except (ValueError, ArithmeticError):
        logger.debug("Could not read the number format %r", code, exc_info=True)
        return False


def _axis_format(plot_area: Any, ns: dict[str, str]) -> str:
    """The format the category axis sets itself, or "" while it follows the cells."""
    for axis in plot_area:
        if axis.tag.rsplit("}", 1)[-1] in ("catAx", "dateAx"):
            fmt = axis.find("c:numFmt", ns)
            if fmt is not None and fmt.get("sourceLinked") in ("0", "false"):
                return str(fmt.get("formatCode") or "")
            return ""
    return ""


def read_categories(
    ser: Any, chart_space: Any, plot_area: Any, ns: dict[str, str]
) -> tuple[list[str], bool]:
    """The labels in the ``c:cat`` of a series: text as it is, numbers in their format.

    The second value tells whether they are dates.
    """
    cat = ser.find("c:cat", ns)
    if cat is None:
        return [], False
    numbers = cat.find(".//c:numCache", ns)
    if numbers is None:
        numbers = cat.find(".//c:numLit", ns)
    if numbers is None:
        return [v.text or "" for v in cat.findall(".//c:pt//c:v", ns)], False
    own = _axis_format(plot_area, ns)
    common = numbers.findtext("c:formatCode", "", ns)
    epoch = chart_space.find("c:date1904", ns)
    date1904 = epoch is not None and epoch.get("val", "1") in ("1", "true")
    labels = []
    for pt in numbers.findall("c:pt", ns):
        text = pt.findtext("c:v", "", ns)
        code = own or pt.get("formatCode") or common
        if code and code.lower() != "general":
            try:
                text = category_text(float(text), code, date1904) or text
            except ValueError:
                logger.debug("Category %r is not a number", text)
        labels.append(text)
    return labels, _is_date(own or common)
