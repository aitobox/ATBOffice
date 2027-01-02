# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paints a text box that holds nothing but formulas with fractions, roots and scripts."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter

from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.text_picture_brush import run_color
from atboffice.modules.writer.layout.math_layout import layout_math_item, paint_math
from atboffice.modules.writer.layout.math_wrap import split_display

# Formula sizes are points of a 96-dpi page; a slide's scene has one unit per point.
_POINTS = 72.0 / 96.0


def paint_equations(painter: QPainter, body: TextBody, rect: QRectF, color_resolver: Any) -> bool:
    """Paint ``body`` and return True, or return False when it also holds other text."""
    paragraphs = [p for p in body.paragraphs if p.runs]
    if not paragraphs or any(r.equation is None for p in paragraphs for r in p.runs):
        return False
    rows = []
    for para in paragraphs:
        boxes = []
        for run in para.runs:
            size = float(run.size or 18.0) * (body.font_scale or 1.0)
            run.math.font_size = size
            boxes.append((run, run.math, layout_math_item(run.math, size)))
        if len(boxes) == 1 and body.wrap and run.math.display:
            lines = split_display(run.math, rect.width(), size)
            if len(lines) > 1:  # they stand at the left, as in PowerPoint
                rows += [("l", [(run, line, line.layout_box)]) for line in lines]
                continue
        rows.append((str(para.props.get("algn", "l")), boxes))
    heights = [max(box.height for _run, _item, box in boxes) for _algn, boxes in rows]
    spare = rect.height() - sum(heights)
    top = rect.y() + {"ctr": spare / 2.0, "b": spare}.get(body.anchor or "t", 0.0)
    for (algn, boxes), height in zip(rows, heights):
        spare_w = rect.width() - sum(box.width for _run, _item, box in boxes)
        left = rect.x() + {"ctr": spare_w / 2.0, "r": spare_w}.get(algn, 0.0)
        baseline = top + max(box.baseline for _run, _item, box in boxes)
        for run, item, box in boxes:
            color = run_color(run, color_resolver)
            paint_math(painter, item, left, baseline, font_dpi_scale=_POINTS, color=color)
            left += box.width
        top += height
    return True


__all__ = ["paint_equations"]
