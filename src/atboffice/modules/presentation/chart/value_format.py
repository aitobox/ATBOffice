# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Number formats of the value axes of a chart (#1152).

The format is kept with the other settings of its axis: ``ax[key]["fmt"]`` is the code,
``"fmtOwn"`` is set when the axis states it itself and does not follow the cells, and
``"date1904"`` when its dates count from 1904. ``key`` is ``"v"``, ``"v2"`` for the
secondary axis, or ``"c"`` for the X axis of a scatter or bubble chart.
"""

from __future__ import annotations

import html
import logging
from typing import Any

from atboffice.drawing.locale_dates import display_format
from atboffice.drawing.numfmt import format_value
from atboffice.modules.presentation.chart.scale import format_val

logger = logging.getLogger(__name__)


def read_value_format(
    axis: Any, points: Any, ns: dict[str, str], *, date1904: bool = False
) -> dict[str, Any]:
    """The settings of a ``c:valAx`` for its labels, or {} when they have no format.

    ``points`` is the ``c:val``, ``c:yVal`` or ``c:xVal`` of the axis's first series. An axis
    that follows the cells and does not repeat their format takes the one stored there.
    """
    if axis is None:
        return {}
    node = axis.find("c:numFmt", ns)
    own = node is not None and node.get("sourceLinked") in ("0", "false")
    code = str(node.get("formatCode") or "") if node is not None else ""
    if not code and not own:
        code = stored_format(points, ns)
    if not code or code.lower() == "general":
        return {}
    look: dict[str, Any] = {"fmt": code}
    if own:
        look["fmtOwn"] = True
    if date1904:
        look["date1904"] = True
    return look


def stored_format(points: Any, ns: dict[str, str]) -> str:
    """The format of the cells that a ``c:val``, ``c:yVal`` or ``c:xVal`` keeps with its numbers."""
    code = ""
    if points is not None:
        for cache in ("c:numRef/c:numCache", "c:numLit"):
            code = code or points.findtext(f"{cache}/c:formatCode", "", ns) or ""
    return code


def read_label_format(d_lbls: Any, points: Any, ns: dict[str, str]) -> dict[str, Any]:
    """The number format of ``c:dLbls`` or ``c:dLbl``, as :func:`read_value_format` gives it.

    ``points`` holds the numbers of the series; labels show the format of its cells unless
    they state one of their own, which may be "General".
    """
    node = d_lbls.find("c:numFmt", ns)
    code = str(node.get("formatCode") or "") if node is not None else ""
    if code and node.get("sourceLinked") in ("0", "false"):
        return {"fmt": code, "fmtOwn": True}
    stored = stored_format(points, ns)
    code = stored if stored and stored.lower() != "general" else code
    return {"fmt": code} if code and code.lower() != "general" else {}


def value_text(value: float, axis: dict[str, Any] | None, *, percent: bool = False) -> str:
    """``value`` as the label of a tick of ``axis``.

    The axis of a 100% chart has the ticks 0 to 100, which stand for 0 to 1 in Office.
    """
    axis = axis or {}
    code = str(axis.get("fmt") or "")
    if percent:
        if "%" not in code:
            return f"{value:.0f}%"
        value /= 100.0
    if not code:
        return format_val(value)
    try:
        shown = format_value(value, display_format(code), date1904=bool(axis.get("date1904")))
    except (ValueError, ArithmeticError):
        logger.debug("Could not format an axis label as %r", code, exc_info=True)
        return format_val(value)
    # A date before the first one has no text in its format.
    return format_val(value) if shown.is_error else shown.text


def source_format(axis: dict[str, Any] | None) -> str:
    """The format of the cells ``axis`` follows; "" when it has its own or none."""
    axis = axis or {}
    return "" if axis.get("fmtOwn") else str(axis.get("fmt") or "")


def value_format_xml(axis: dict[str, Any] | None) -> str:
    """``<c:numFmt>`` of a value axis."""
    axis = axis or {}
    code = html.escape(str(axis.get("fmt") or "General"))
    return f'<c:numFmt formatCode="{code}" sourceLinked="{int(not axis.get("fmtOwn"))}"/>'
