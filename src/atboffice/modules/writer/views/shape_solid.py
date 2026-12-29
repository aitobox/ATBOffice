# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where the parts of a shape with a 3-D look (``a:scene3d``, ``a:sp3d``) go on the page (#1269).

The solid itself is painted by :mod:`atboffice.drawing.scene3d`, as on slides. Word turns it
about the middle of the shape's box, which its shadow stays under, whatever its height above it.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform

from atboffice.drawing.scene3d import (
    camera_turn,
    depth_direction,
    extrusion_vector,
    is_wireframe,
    paint_extrusion_walls,
    paint_wireframe,
    three_pt_wall_color,
    turned_plane_transform,
)
from atboffice.drawing.scene3d_bevel import paint_bevel

#: Word draws the edges of a wireframe with a thin black line, whatever the outline is.
_WIRE = 0.75


class ShapeSolid:
    """The 3-D look of one shape, for the box ``rect`` it has on the page."""

    def __init__(self, scene3d: dict[str, Any], rect: QRectF, scale: float) -> None:
        self.scene3d = scene3d
        self.zoom = float(scene3d.get("zoom", 1.0))
        self.scale = scale * self.zoom
        w, h = rect.width(), rect.height()
        turn = QTransform.fromTranslate(-rect.left(), -rect.top())
        turn *= turned_plane_transform(w, h, scene3d)
        turn *= QTransform.fromTranslate(-w / 2.0, -h / 2.0)
        turn *= QTransform.fromScale(self.zoom, self.zoom)
        self._turn = turn * QTransform.fromTranslate(rect.center().x(), rect.center().y())
        depth = self._at_depth(float(scene3d.get("extrusion_h", 0.0)))
        if not any(abs(angle) > 0.5 for angle in camera_turn(scene3d)[:2]):
            ex, ey = extrusion_vector(scene3d)  # an oblique camera shows the depth unturned
            depth = QPointF(ex * self.scale, ey * self.scale)
        self.depth = depth

    def _at_depth(self, distance: float) -> QPointF:
        """The way on screen to what lies ``distance`` points further back."""
        x, y = depth_direction(self.scene3d)
        return QPointF(x * distance * self.scale, y * distance * self.scale)

    @property
    def is_wireframe(self) -> bool:
        return is_wireframe(self.scene3d)

    def ground(self, path: QPainterPath) -> QPainterPath:
        """``path``, an outline on the page, as the shadow of the solid shows it."""
        return self._turn.map(path)

    def front(self, path: QPainterPath) -> QPainterPath:
        """``path`` where the front of the solid is: in front of the page by its ``z``."""
        lift = self._at_depth(-float(self.scene3d.get("z", 0.0)))
        return self.ground(path).translated(lift)

    def paint_wires(self, painter: QPainter, front: QPainterPath) -> None:
        paint_wireframe(painter, front, self.scene3d, QPen(QColor(0, 0, 0), _WIRE * self.scale))

    def paint_behind(self, painter: QPainter, front: QPainterPath, fill: Any, pen: QPen) -> None:
        """The contour round the solid and its side walls, under the front face."""
        width = float(self.scene3d.get("contour_w", 0.0)) * self.scale
        color = self.scene3d.get("contour_color")
        if width > 0.0 and color:
            line = pen.widthF() if pen.style() != Qt.PenStyle.NoPen else 0.0
            contour = QPen(QColor(str(color)), 2.0 * width + line, j=Qt.PenJoinStyle.RoundJoin)
            if math.hypot(self.depth.x(), self.depth.y()) >= 0.5:
                painter.strokePath(front.translated(self.depth), contour)
            painter.strokePath(front, contour)
        if getattr(fill, "kind", "none") == "none" and pen.style() == Qt.PenStyle.NoPen:
            return
        base = self.scene3d.get("extrusion_color") or getattr(fill, "color", None) or "#808080"
        paint_extrusion_walls(
            painter,
            front,
            self.scene3d,
            QColor(str(base)),
            shade=three_pt_wall_color if self.scene3d.get("rig") == "threePt" else None,
            vector=(self.depth.x(), self.depth.y()),
        )

    def paint_rim(self, painter: QPainter, front: QPainterPath, fill: Any, pen: QPen) -> None:
        """The light on the bevel of the front face, over its fill and its outline."""
        bevel = self.scene3d.get("bevel_t")
        kind = getattr(fill, "kind", "none")
        if not isinstance(bevel, dict) or kind == "none":
            return
        opaque = kind == "solid" and float(getattr(fill, "alpha", 1.0)) >= 1.0
        stroked = pen.style() != Qt.PenStyle.NoPen
        plain = pen.style() == Qt.PenStyle.SolidLine and pen.color().alpha() == 255
        sized = {**bevel, **{k: float(bevel[k]) * self.scale for k in ("w", "h")}}
        paint_bevel(
            painter,
            front,
            {**self.scene3d, "bevel_t": sized},
            QColor(fill.color) if opaque else None,
            pen.color() if stroked and plain else None,
            pen.widthF() if stroked else 0.0,
        )


def shape_solid(shape: Any, rect: QRectF, scale: float) -> ShapeSolid | None:
    """The 3-D look of ``shape``; None for a flat one."""
    raw = getattr(shape, "raw_data", None)
    scene3d = raw.get("scene3d") if isinstance(raw, dict) else None
    return ShapeSolid(scene3d, rect, scale) if isinstance(scene3d, dict) else None


__all__ = ["ShapeSolid", "shape_solid"]
