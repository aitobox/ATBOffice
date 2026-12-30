# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""3-D geometry for column and bar charts (``c:bar3DChart``).

With right-angle axes (``c:rAngAx`` on) the chart is seen obliquely: depth is a
2-D offset ``(dx, dy)`` derived from the ``c:view3D`` rotation angles, the way
the reference renderer draws it. Without them Excel draws in perspective
(``c:perspective``, a field of view in half degrees): the back of the plot is
smaller and every depth edge runs toward one vanishing point (#770).
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF

from atboffice.modules.presentation.chart.model import ChartData

BAR_KINDS = ("col", "colStacked", "colPct", "bar", "barStacked", "barPct")
WALL_LINE = "#BFBFBF"

Offset = tuple[float, float]


class Depth(tuple):  # type: ignore[type-arg]
    """The ``(dx, dy)`` offset of the back of the plot from its front.

    In perspective it also carries the vanishing point and the scale of the back
    plane; :meth:`at` places a point at a depth ``w`` (0 = front, 1 = back).
    It compares equal to the plain ``(dx, dy)`` tuple.
    """

    vp: QPointF | None
    back: float

    def __new__(cls, dx: float, dy: float, vp: QPointF | None = None, back: float = 1.0) -> Depth:
        obj = super().__new__(cls, (float(dx), float(dy)))
        obj.vp = vp
        obj.back = back
        return obj

    @property
    def perspective(self) -> bool:
        return self.vp is not None and self.back < 1.0

    def at(self, x: float, y: float, w: float) -> QPointF:
        """Screen position of the front-plane point ``(x, y)`` moved back by ``w``."""
        if not self.perspective or self.vp is None:
            return QPointF(x + w * self[0], y + w * self[1])
        # 1/z grows linearly with depth, so the scale does too in 1/scale.
        f = 1.0 / (1.0 + w * (1.0 / self.back - 1.0))
        return QPointF(self.vp.x() + (x - self.vp.x()) * f, self.vp.y() + (y - self.vp.y()) * f)


def as_depth(dep: Offset) -> Depth:
    return dep if isinstance(dep, Depth) else Depth(dep[0], dep[1])


def uses_perspective(view3d: dict[str, Any] | None) -> bool:
    """Excel draws in perspective when right-angle axes are off."""
    if not view3d:
        return False
    return not view3d.get("rAngAx", True) and float(view3d.get("perspective", 30) or 0) > 0


def with_perspective(dep: Offset, front: QRectF, view3d: dict[str, Any]) -> Depth:
    """``dep`` with the vanishing point and back scale of ``view3d``'s perspective.

    The eye sits at the distance that gives the front plot box the field of view
    ``perspective / 2`` degrees; the box is as deep as its oblique offset is long,
    doubled for the foreshortening of a view at Excel's default angles.
    """
    dx, dy = dep[0], dep[1]
    if not uses_perspective(view3d) or (dx == 0 and dy == 0):
        return as_depth(dep)
    fov = math.radians(max(1.0, min(240.0, float(view3d.get("perspective", 30)))) / 2.0)
    eye = (max(front.width(), front.height()) / 2.0) / math.tan(fov / 2.0)
    deep = 2.0 * math.hypot(dx, dy)
    back = eye / (eye + deep)
    centre = front.center()
    vp = QPointF(centre.x() + dx / (1.0 - back), centre.y() + dy / (1.0 - back))
    return Depth(dx, dy, vp, back)


def is_3d_bar(chart: ChartData) -> bool:
    """True when the chart is a column/bar chart seen at a non-zero 3-D angle."""
    v3 = chart.view3d
    if not v3 or chart.kind not in BAR_KINDS:
        return False
    return bool(float(v3.get("rotX", 0) or 0) or float(v3.get("rotY", 0) or 0))


def value_scale_opts(chart: ChartData) -> dict[str, Any]:
    """Options for the value-axis auto scale.

    Office adds no headroom above a 3-D chart, nor above 100% of a stack (#1297).
    """
    return {"noHead": True} if chart.kind.endswith("Pct") or is_3d_bar(chart) else {}


def is_deep(chart: ChartData) -> bool:
    """Series sit in separate depth rows (``grouping="standard"``), never when stacked."""
    return bool(chart.view3d and chart.view3d.get("deep") and chart.kind in ("col", "bar"))


def depth_offset(
    view3d: dict[str, Any],
    rect: QRectF,
    n_cats: int,
    n_series: int,
    horizontal: bool,
) -> Offset:
    """Screen offset of the back of the plot relative to its front."""
    rot_x = float(view3d.get("rotX", 0) or 0)
    rot_y = float(view3d.get("rotY", 0) or 0)
    if not rot_x and not rot_y:
        return (0.0, 0.0)
    deep = bool(view3d.get("deep"))
    n_deep = max(1, n_series) if deep else 1
    share = 0.32 if deep else 0.18
    band = (rect.height() if horizontal else rect.width()) / max(n_cats, 1)
    depth = min(band * 0.45 * n_deep, rect.height() * share, rect.width() * share)
    depth *= max(0.2, min(2.0, float(view3d.get("depth", 100) or 100) / 100.0))
    vx = math.sin(math.radians(rot_y))
    vy = math.sin(math.radians(rot_x))
    norm = math.hypot(vx, vy) or 1.0
    return (depth * vx / norm, -depth * vy / norm)


def shrink_for_depth(rect: QRectF, dx: float, dy: float) -> QRectF:
    """Front plot box that leaves room for the depth inside ``rect``."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    if dx > 0:
        w -= dx
    else:
        x -= dx
        w += dx
    if dy < 0:
        y -= dy
        h += dy
    else:
        h -= dy
    return QRectF(x, y, max(4.0, w), max(4.0, h))


def depth_grid_segments(
    rect: QRectF,
    dx: float,
    dy: float,
    positions: list[float],
    horizontal: bool,
    depth: Depth | None = None,
) -> list[tuple[QPointF, QPointF]]:
    """Value gridlines on the back wall plus their run across the side wall/floor."""
    d = depth if depth is not None else Depth(dx, dy)
    segs: list[tuple[QPointF, QPointF]] = []
    if horizontal:
        for x in positions:
            segs.append((d.at(x, rect.top(), 1.0), d.at(x, rect.bottom(), 1.0)))
            segs.append((QPointF(x, rect.bottom()), d.at(x, rect.bottom(), 1.0)))
    else:
        side_x = _side_x(rect, d, horizontal)
        for y in positions:
            segs.append((d.at(rect.left(), y, 1.0), d.at(rect.right(), y, 1.0)))
            segs.append((QPointF(side_x, y), d.at(side_x, y, 1.0)))
    return segs


def _side_x(rect: QRectF, d: Depth, horizontal: bool) -> float:
    """x of the side wall: the edge whose depth line runs inward, as the eye sees it."""
    if horizontal:
        return rect.left()
    if d.perspective:
        return (
            rect.left()
            if d.at(rect.left(), rect.center().y(), 1.0).x() > rect.left()
            else (rect.right())
        )
    return rect.left() if d[0] >= 0 else rect.right()


def draw_walls(
    painter: QPainter,
    rect: QRectF,
    dx: float,
    dy: float,
    horizontal: bool,
    depth: Depth | None = None,
    wall: QColor | None = None,
    floor: QColor | None = None,
) -> None:
    """Outline the back wall, side wall and floor of the 3-D plot, filled when they have
    a colour of their own."""
    d = depth if depth is not None else Depth(dx, dy)
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    back = [d.at(x0, y0, 1), d.at(x1, y0, 1), d.at(x1, y1, 1), d.at(x0, y1, 1)]
    ground = [QPointF(x0, y1), QPointF(x1, y1), d.at(x1, y1, 1), d.at(x0, y1, 1)]
    side_x = _side_x(rect, d, horizontal)
    side = [QPointF(side_x, y0), d.at(side_x, y0, 1), d.at(side_x, y1, 1), QPointF(side_x, y1)]
    painter.setPen(QPen(QColor(WALL_LINE), 0.75))
    for pts, fill in ((back, wall), (side, wall), (ground, floor)):
        painter.setBrush(Qt.BrushStyle.NoBrush if fill is None else fill)
        painter.drawPolygon(QPolygonF(pts))
    painter.setBrush(Qt.BrushStyle.NoBrush)


def shade(color: QColor, amount: float) -> QColor:
    """Mix toward white (``amount > 0``) or black (``amount < 0``)."""
    r, g, b = color.red(), color.green(), color.blue()
    if amount >= 0:
        mix = lambda c: round(c + (255 - c) * amount)  # noqa: E731
    else:
        mix = lambda c: round(c * (1 + amount))  # noqa: E731
    return QColor(mix(r), mix(g), mix(b), color.alpha())


def draw_box(
    painter: QPainter,
    front: QRectF,
    color: QColor,
    dx: float,
    dy: float,
    *,
    depth: Depth | None = None,
    w0: float = 0.0,
    w1: float = 1.0,
) -> None:
    """A box: the front face, then a lighter top and a darker side.

    With ``depth`` in perspective the box spans depths ``w0`` to ``w1`` of the plot
    and its faces are drawn from their projected corners.
    """
    edge = QPen(color.darker(110), 0.5)
    painter.setPen(edge)
    if depth is not None and depth.perspective:
        _draw_box_perspective(painter, front, color, depth, w0, w1)
        return
    painter.setBrush(QBrush(color))
    painter.drawRect(front)
    bx, by, bw, bh = front.x(), front.y(), front.width(), front.height()
    top = [(bx, by), (bx + bw, by), (bx + bw + dx, by + dy), (bx + dx, by + dy)]
    sx = bx + bw if dx >= 0 else bx
    side = [(sx, by), (sx + dx, by + dy), (sx + dx, by + bh + dy), (sx, by + bh)]
    for pts, col in ((top, shade(color, 0.25)), (side, shade(color, -0.25))):
        painter.setBrush(QBrush(col))
        painter.drawPolygon(QPolygonF([QPointF(px, py) for px, py in pts]))


def _draw_box_perspective(
    painter: QPainter, front: QRectF, color: QColor, d: Depth, w0: float, w1: float
) -> None:
    x0, y0, x1, y1 = front.left(), front.top(), front.right(), front.bottom()

    def quad(w: float) -> list[QPointF]:
        return [d.at(x0, y0, w), d.at(x1, y0, w), d.at(x1, y1, w), d.at(x0, y1, w)]

    f, b = quad(w0), quad(w1)
    faces: list[tuple[list[QPointF], QColor]] = []
    # A face shows when its far edge lies beyond its near one, as seen from the eye.
    if b[0].y() < f[0].y():
        faces.append(([f[0], f[1], b[1], b[0]], shade(color, 0.25)))
    elif b[3].y() > f[3].y():
        faces.append(([f[3], f[2], b[2], b[3]], shade(color, -0.1)))
    if b[1].x() > f[1].x():
        faces.append(([f[1], b[1], b[2], f[2]], shade(color, -0.25)))
    elif b[0].x() < f[0].x():
        faces.append(([f[0], b[0], b[3], f[3]], shade(color, -0.25)))
    for pts, col in faces:
        painter.setBrush(QBrush(col))
        painter.drawPolygon(QPolygonF(pts))
    painter.setBrush(QBrush(color))
    painter.drawPolygon(QPolygonF(f))


# -- true perspective (horizontal bar charts, #783) ----------------------------------

Point3 = tuple[float, float, float]

#: The six faces of a box as corner indices (see :meth:`Projection.box_corners`), each
#: with its outward normal in box space and the shade Office gives it.
_BOX_FACES: tuple[tuple[tuple[int, int, int, int], Point3, float], ...] = (
    ((0, 1, 2, 3), (0.0, 0.0, -1.0), 0.0),  # front
    ((5, 4, 7, 6), (0.0, 0.0, 1.0), 0.0),  # back
    ((4, 5, 1, 0), (0.0, -1.0, 0.0), 0.25),  # top
    ((3, 2, 6, 7), (0.0, 1.0, 0.0), -0.1),  # bottom
    ((4, 0, 3, 7), (-1.0, 0.0, 0.0), -0.25),  # left
    ((1, 5, 6, 2), (1.0, 0.0, 0.0), -0.25),  # right
)


def uses_true_perspective(chart: ChartData) -> bool:
    """A horizontal 3-D bar chart without right-angle axes: Excel turns the whole plot.

    Office projects such a chart as a box rotated by ``rotY`` about the vertical and
    ``rotX`` about the horizontal and seen in perspective, so the value axis recedes
    (X-05). Column charts keep the oblique view of #770.
    """
    return (
        chart.kind in ("bar", "barStacked", "barPct")
        and is_3d_bar(chart)
        and uses_perspective(chart.view3d)
    )


class Projection:
    """Screen position of a point of the plot box ``W x H x D`` seen as Excel shows it.

    Box space: ``x`` along the value axis (right), ``y`` along the category axis
    (down), ``z`` into the screen (0 = front). The box turns about its centre by
    ``rotY`` (the right side toward the eye) then ``rotX`` (seen from above), and is
    seen from an eye whose field of view across the box is ``perspective`` degrees;
    Excel 2010's rendering of the R1 baseline matches a full-degree field of view.
    :meth:`fit` then scales and moves the projection into a screen rectangle.
    """

    def __init__(self, size: Point3, view3d: dict[str, Any]) -> None:
        self.w, self.h, self.d = (max(1e-6, float(v)) for v in size)
        rot_y = math.radians(float(view3d.get("rotY", 20) or 0))
        rot_x = math.radians(float(view3d.get("rotX", 15) or 0))
        self._cy, self._sy = math.cos(rot_y), math.sin(rot_y)
        self._cx, self._sx = math.cos(rot_x), math.sin(rot_x)
        fov = math.radians(max(1.0, min(120.0, float(view3d.get("perspective", 30) or 30))))
        self.eye = (max(self.w, self.h) / 2.0) / math.tan(fov / 2.0)
        self._k = 1.0
        self._ox = 0.0
        self._oy = 0.0

    def _turn(self, x: float, y: float, z: float) -> Point3:
        """Box-space vector (from the centre) in camera space."""
        x1 = x * self._cy + z * self._sy
        z1 = -x * self._sy + z * self._cy
        y2 = y * self._cx - z1 * self._sx
        z2 = z1 * self._cx + y * self._sx
        return x1, y2, z2

    def camera(self, p: Point3) -> Point3:
        """Camera-space position of box point ``p`` (eye at ``(0, 0, -eye)``)."""
        return self._turn(p[0] - self.w / 2.0, p[1] - self.h / 2.0, p[2] - self.d / 2.0)

    def _raw(self, p: Point3) -> tuple[float, float]:
        x, y, z = self.camera(p)
        s = self.eye / max(1e-6, self.eye + z)
        return x * s, y * s

    def at(self, p: Point3) -> QPointF:
        """Screen position of box point ``p``."""
        x, y = self._raw(p)
        return QPointF(self._ox + x * self._k, self._oy + y * self._k)

    def box_corners(self, lo: Point3, hi: Point3) -> list[Point3]:
        """Corners 0-3 on the front (TL, TR, BR, BL), 4-7 the same at the back."""
        (x0, y0, z0), (x1, y1, z1) = lo, hi
        front = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]
        return front + [(x, y, z1) for x, y, _ in front]

    def fit(self, rect: QRectF) -> None:
        """Scale and centre the projected box so it fills ``rect``."""
        self._k, self._ox, self._oy = 1.0, 0.0, 0.0
        pts = [self._raw(p) for p in self.box_corners((0, 0, 0), (self.w, self.h, self.d))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
        self._k = min(rect.width() / max(span_x, 1e-6), rect.height() / max(span_y, 1e-6))
        self._ox = rect.center().x() - (min(xs) + max(xs)) / 2.0 * self._k
        self._oy = rect.center().y() - (min(ys) + max(ys)) / 2.0 * self._k

    def faces_toward_eye(self, normal: Point3, centre: Point3) -> bool:
        """Whether a face with this outward ``normal`` at ``centre`` is seen from the front."""
        n = self._turn(*normal)
        c = self.camera(centre)
        return n[0] * c[0] + n[1] * c[1] + n[2] * (c[2] + self.eye) < 0.0

    def depth_of(self, p: Point3) -> float:
        """Distance from the eye, for painting far things first."""
        x, y, z = self.camera(p)
        return math.sqrt(x * x + y * y + (z + self.eye) ** 2)


#: How far Excel 2010 lightens the faces of a turned bar beside its front (#991).
_PALE_FACE = 0.7


def bar_share(view3d: dict[str, Any] | None, n_bars: int) -> float:
    """Share of a category's band its bars fill, from ``c:gapWidth`` (0.6 when not stated)."""
    gap = (view3d or {}).get("gap")
    if gap is None:
        return 0.6
    return n_bars / (n_bars + float(gap) / 100.0)


def draw_box_3d(
    painter: QPainter,
    proj: Projection,
    lo: Point3,
    hi: Point3,
    color: QColor,
    tones: tuple[float, float] | None = None,
) -> None:
    """A bar as a solid box: the faces turned toward the eye, shaded as Office does.

    ``tones`` shades the top and bottom, and the sides, against the front; None is the pale
    look of Excel's horizontal bars.
    """
    corners = proj.box_corners(lo, hi)
    screen = [proj.at(p) for p in corners]
    edge = QPen(shade(color.darker(130), 0.5), 0.5)
    for idx, normal, amount in _BOX_FACES:
        centre = tuple(sum(corners[i][k] for i in idx) / 4.0 for k in range(3))
        if not proj.faces_toward_eye(normal, centre):  # type: ignore[arg-type]
            continue
        # The front has no outline, which would make thin bars look thicker.
        painter.setPen(edge if amount and tones is None else QPen(Qt.PenStyle.NoPen))
        tone = _PALE_FACE if tones is None else tones[0 if normal[1] else 1]
        painter.setBrush(QBrush(shade(color, tone) if amount else color))
        painter.drawPolygon(QPolygonF([screen[i] for i in idx]))
