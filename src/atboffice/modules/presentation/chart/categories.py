# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Category labels that are numbers or dates, shown in their number format (#1102)."""

from __future__ import annotations

import logging
from typing import Any

from atboffice.drawing.locale_dates import display_format
from atboffice.drawing.numfmt import format_value
from atboffice.modules.presentation.chart.blanks import points_by_index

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


def _axis_format(plot_area: Any, ns: dict[str, str]) -> str:
    """The format the category axis sets itself, or "" while it follows the cells."""
    for axis in plot_area:
        if axis.tag.rsplit("}", 1)[-1] in ("catAx", "dateAx"):
            fmt = axis.find("c:numFmt", ns)
            if fmt is not None and fmt.get("sourceLinked") in ("0", "false"):
                return str(fmt.get("formatCode") or "")
            return ""
    return ""


def point_texts(source: Any, ns: dict[str, str]) -> list[str]:
    """The texts of the points in ``source``, "" where one is missing."""
    points = points_by_index(source, ns)
    return [pt.findtext("c:v", "", ns) if pt is not None else "" for pt in points]


def read_categories(
    ser: Any, chart_space: Any, plot_area: Any, ns: dict[str, str]
) -> tuple[list[str], dict[str, Any]]:
    """The labels in the ``c:cat`` of a series: text as it is, numbers in their format.

    The second value is what the labels were made from, kept as ``ax["c"]["num"]`` so that
    a chart written anew has the numbers again (:func:`number_source`): the shown "cats",
    the "vals", their format "code", and "own" when the axis sets that format itself.
    """
    cat = ser.find("c:cat", ns)
    if cat is None:
        return [], {}
    numbers = cat.find(".//c:numCache", ns)
    if numbers is None:
        numbers = cat.find(".//c:numLit", ns)
    if numbers is None:
        return point_texts(cat, ns), {}
    own = _axis_format(plot_area, ns)
    common = numbers.findtext("c:formatCode", "", ns)
    epoch = chart_space.find("c:date1904", ns)
    date1904 = epoch is not None and epoch.get("val", "1") in ("1", "true")
    labels: list[str] = []
    values: list[str] = []
    formatted = False
    numeric = True
    for pt in points_by_index(numbers, ns):
        text = pt.findtext("c:v", "", ns) if pt is not None else ""
        values.append(text)
        if not text:  # a blank cell
            labels.append("")
            continue
        code = own or pt.get("formatCode") or common
        if code and code.lower() != "general":
            try:
                text = category_text(float(text), code, date1904) or text
                formatted = True
            except ValueError:
                logger.debug("Category %r is not a number", text)
                numeric = False
        labels.append(text)
    if not (formatted and numeric):
        return labels, {}
    source: dict[str, Any] = {"cats": list(labels), "vals": values, "code": own or common}
    if own:
        source["own"] = True
    if date1904:
        source["date1904"] = True
    return labels, source


def number_source(ax: dict[str, Any], cats: list[str]) -> dict[str, Any] | None:
    """The numbers and format behind ``cats``, or None once somebody changed the labels."""
    source = (ax.get("c") or {}).get("num")
    if not isinstance(source, dict) or source.get("cats") != list(cats):
        return None
    return source


def axis_format(ax: dict[str, Any] | None) -> str:
    """The number format the category axis sets itself, or "" while it follows the cells."""
    source = ((ax or {}).get("c") or {}).get("num")
    return str(source.get("code") or "") if isinstance(source, dict) and source.get("own") else ""
