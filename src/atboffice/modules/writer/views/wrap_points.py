# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word's Edit Wrap Points: change the outline text wraps around on the page (#937).

Drag a point to move it, drag the line between two points to add one, and Ctrl+click a
point to delete it. Escape or a click elsewhere ends the mode.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.models.wrap_points import (
    MIN_POINTS,
    Point,
    nearest_edge,
    open_points,
    set_wrap_points,
)
from atboffice.ui.styles.luna_2003 import theme_tokens

_REACH_PX = 6.0
_KNOB_PX = 6.0


@dataclass
class PointDrag:
    """The outline while one of its points follows the pointer, in page points."""

    page_index: int
    points: list[Point]
    index: int
    moved: bool = False


def _turn(points: list[Point], fb: Any, angle: float) -> list[Point]:
    """``points`` of the page turned by ``angle`` degrees about the middle of ``fb``."""
    if not angle % 360.0:
        return points
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    cx, cy = fb.x + fb.w / 2.0, fb.y + fb.h / 2.0
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in points]


def _outline(canvas: Any) -> tuple[int, Any, list[Point]] | None:
    """Page, box and outline (in page points) of the object being edited."""
    found = canvas._selected_float_box()
    if found is None or getattr(found[1].item, "float_pr", None) is None:
        return None
    page_index, fb = found
    fp = fb.item.float_pr
    outline = fp.wrap_polygon
    if fp.wrap not in (WrapMode.TIGHT, WrapMode.THROUGH) or not outline:
        from atboffice.modules.writer.views.wrap_outline import RECTANGLE, auto_wrap_polygon

        # A square object starts from its rectangle, which is what text wraps around now.
        follows = fp.wrap in (WrapMode.TIGHT, WrapMode.THROUGH)
        outline = auto_wrap_polygon(canvas, fb.item) if follows else RECTANGLE
    points = [(fb.x + x * fb.w, fb.y + y * fb.h) for x, y in open_points(outline)]
    return page_index, fb, _turn(points, fb, float(getattr(fb.item, "rotation", 0.0) or 0.0))


def start(canvas: Any, status_cb: Callable[[str], None] | None = None) -> bool:
    """Turn the mode on for the selected object, or off. It changes nothing by itself."""
    from atboffice.modules.writer.views.canvas_object_commands import (
        _show_hint,
        selected_float_or_hint,
    )

    if canvas.wrap_points_mode:
        running = _outline(canvas) is not None
        stop(canvas)
        if running:
            return False
    item = selected_float_or_hint(canvas, status_cb=status_cb)
    if item is None:
        return False
    if getattr(item, "float_pr", None) is None:
        _show_hint(canvas, safe_tr("嵌入型对象没有环绕顶点，请先更改文字环绕方式"), status_cb)
        return False
    canvas.crop_mode = False
    canvas.wrap_points_mode = True
    _show_hint(canvas, safe_tr("拖动顶点或线条可更改环绕轮廓，按住 Ctrl 单击可删除顶点"), status_cb)
    canvas.viewport().update()
    return False


def stop(canvas: Any) -> bool:
    """Leave the mode; False when it was not on."""
    if not canvas.wrap_points_mode:
        return False
    canvas.wrap_points_mode = False
    canvas._wrap_point_drag = None
    canvas.viewport().update()
    return True


def _commit(canvas: Any, fb: Any, points: list[Point]) -> bool:
    item = fb.item
    flat = _turn(points, fb, -float(getattr(item, "rotation", 0.0) or 0.0))
    w, h = max(0.01, fb.w), max(0.01, fb.h)
    outline = [((x - fb.x) / w, (y - fb.y) / h) for x, y in flat]
    return bool(
        canvas.run_undoable(lambda: set_wrap_points(item, outline), safe_tr("编辑环绕顶点"))
    )


def _hit(canvas: Any, points: list[Point], pt: QPointF) -> tuple[int | None, int | None]:
    """The point under ``pt``, or else the edge under it."""
    reach = canvas.px_to_pt(_REACH_PX)
    at = (pt.x(), pt.y())
    near = min(range(len(points)), key=lambda i: math.dist(points[i], at))
    if math.dist(points[near], at) <= reach:
        return near, None
    edge, distance = nearest_edge(points, at)
    return None, edge if distance <= reach else None


def press(canvas: Any, page_index: int, pt: QPointF, ctrl: bool) -> bool:
    """Mouse press in the mode. False (and the mode ends) away from the outline."""
    if not canvas.wrap_points_mode:
        return False
    found = _outline(canvas)
    if found is None or found[0] != page_index:
        stop(canvas)
        return False
    _page, fb, points = found
    index, edge = _hit(canvas, points, pt)
    if index is None and edge is None:
        stop(canvas)
        return False
    if ctrl and index is not None:
        if len(points) > MIN_POINTS:
            _commit(canvas, fb, points[:index] + points[index + 1 :])
        return True
    if index is None and edge is not None:
        index = edge + 1
        points.insert(index, (pt.x(), pt.y()))
        if ctrl:  # Ctrl+click adds a point on the line at once
            _commit(canvas, fb, points)
            return True
    assert index is not None
    canvas._wrap_point_drag = PointDrag(page_index, points, index)
    canvas.viewport().update()
    return True


def move(canvas: Any, page_index: int, pt: QPointF) -> bool:
    """Mouse move in the mode: drag a point, or show what can be dragged."""
    if not canvas.wrap_points_mode:
        return False
    drag = canvas._wrap_point_drag
    if drag is not None:
        if page_index == drag.page_index:
            drag.points[drag.index] = (pt.x(), pt.y())
            drag.moved = True
            canvas.viewport().update()
        return True
    found = _outline(canvas)
    if found is None:
        stop(canvas)  # its object is gone
        return False
    if found[0] != page_index:
        return False
    index, edge = _hit(canvas, found[2], pt)
    if index is None and edge is None:
        return False
    canvas.viewport().setCursor(
        Qt.CursorShape.SizeAllCursor if index is not None else Qt.CursorShape.CrossCursor
    )
    return True


def release(canvas: Any) -> bool:
    """End of a drag: the new outline is one undo step."""
    drag = canvas._wrap_point_drag
    if drag is None:
        return False
    canvas._wrap_point_drag = None
    found = canvas._selected_float_box()
    if drag.moved and found is not None:
        _commit(canvas, found[1], drag.points)
    canvas.viewport().update()
    return True


def cancel(canvas: Any) -> bool:
    """Escape: drop the drag in progress, or else leave the mode."""
    if canvas._wrap_point_drag is not None:
        canvas._wrap_point_drag = None
        canvas.viewport().update()
        return True
    return stop(canvas)


def paint(canvas: Any, painter: QPainter, page_index: int, page_rect: QRectF) -> bool:
    """Draw the outline and its points on page ``page_index``; False if it has none."""
    if not canvas.wrap_points_mode:
        return False
    drag = canvas._wrap_point_drag
    if drag is not None:
        page, points = drag.page_index, drag.points
    else:
        found = _outline(canvas)
        if found is None:
            return False
        page, points = found[0], found[2]
    if page != page_index:
        return False
    tokens = theme_tokens()
    knobs = [
        QPointF(page_rect.left() + canvas.pt_to_px(x), page_rect.top() + canvas.pt_to_px(y))
        for x, y in points
    ]
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor(tokens.highlight), 1.0, Qt.PenStyle.DashLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolygon(QPolygonF(knobs))
    painter.setPen(QPen(QColor(tokens.menu_face), 1.0))
    painter.setBrush(QColor(tokens.menu_border))
    half = _KNOB_PX / 2.0
    for knob in knobs:
        painter.drawRect(QRectF(knob.x() - half, knob.y() - half, _KNOB_PX, _KNOB_PX))
    painter.restore()
    return True
