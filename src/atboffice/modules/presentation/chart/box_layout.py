# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where a file puts the title and the legend of a chart by hand (#1260).

A place is the ``c:manualLayout`` of the file: ``x``, ``y``, ``w`` and ``h`` as shares of the
chart, and ``xMode``, ``yMode``, ``wMode`` and ``hMode``, which are "edge" where a number is
measured from the chart's edge. ``overlay`` is true where the plot takes no notice of the box.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF

from atboffice.modules.presentation.chart.model import (
    LAYOUT_MODES,
    LAYOUT_NUMBERS,
    clean_layout,
)
from atboffice.vfs import etree as ET


def read_layout(box: ET.Element | None, ns: dict[str, str]) -> dict[str, Any] | None:
    """The place a ``c:title`` or ``c:legend`` is given by hand."""
    manual = box.find("c:layout/c:manualLayout", ns) if box is not None else None
    if box is None or manual is None:
        return None
    values: dict[str, Any] = {}
    for name in LAYOUT_NUMBERS + LAYOUT_MODES:
        el = manual.find(f"c:{name}", ns)
        if el is not None:
            values[name] = el.get("val", "factor" if name in LAYOUT_MODES else None)
    overlay = box.find("c:overlay", ns)
    values["overlay"] = overlay is not None and overlay.get("val", "1") in ("1", "true")
    return clean_layout(values)


def layout_xml(layout: Mapping[str, Any] | None) -> str:
    """``c:layout`` of a title or legend placed by hand; empty for another."""
    place = clean_layout(layout)
    if place is None:
        return ""
    parts = [f'<c:{name} val="{place[name]}"/>' for name in LAYOUT_MODES if name in place]
    parts += [f'<c:{name} val="{place[name]!r}"/>' for name in LAYOUT_NUMBERS if name in place]
    return f"<c:layout><c:manualLayout>{''.join(parts)}</c:manualLayout></c:layout>"


def overlay_xml(layout: Mapping[str, Any] | None) -> str:
    return f'<c:overlay val="{int(bool(layout and layout.get("overlay")))}"/>'


def place_box(
    layout: Mapping[str, Any], automatic: QRectF, bounds: QRectF, *, sized: bool = True
) -> QRectF:
    """Where ``layout`` puts a box in the chart ``bounds``.

    ``automatic`` is the box as it would be without a layout. What the layout leaves out is
    as there, and so is the size of a box that is not ``sized``: Office fits a title's to its
    text. The box is kept inside the chart.
    """

    def along(
        at: str, length: str, start: float, size: float, low: float, room: float
    ) -> tuple[float, float]:
        if at in layout:
            shift = layout[at] * room
            start = low + shift if layout.get(f"{at}Mode") == "edge" else start + shift
        if sized and length in layout:
            given = layout[length] * room
            if layout.get(f"{length}Mode") == "edge":  # where the box ends
                given = low + given - start
            size = given if given > 0 else size
        size = min(size, room)
        return max(low, min(start, low + room - size)), size

    x, w = along("x", "w", automatic.left(), automatic.width(), bounds.left(), bounds.width())
    y, h = along("y", "h", automatic.top(), automatic.height(), bounds.top(), bounds.height())
    return QRectF(x, y, w, h)


__all__ = ["layout_xml", "overlay_xml", "place_box", "read_layout"]
