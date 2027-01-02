# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML 3D scene (``a:scene3d``) and shape extrusion (``a:sp3d``) renderer."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, NamedTuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF, QTransform

from atboffice.drawing.scene3d_materials import Material, lit_material, shows_its_back

_OBLIQUE_DIRS: dict[str, tuple[float, float]] = {
    "legacyObliqueTopLeft": (-0.7071, -0.7071),
    "legacyObliqueTop": (0.0, -1.0),
    "legacyObliqueTopRight": (0.7071, -0.7071),
    "legacyObliqueLeft": (-1.0, 0.0),
    "legacyObliqueFront": (0.0, 0.0),
    "legacyObliqueRight": (1.0, 0.0),
    "legacyObliqueBottomLeft": (-0.7071, 0.7071),
    "legacyObliqueBottom": (0.0, 1.0),
    "legacyObliqueBottomRight": (0.7071, 0.7071),
    "legacyPerspectiveTopLeft": (-0.7071, -0.7071),
    "legacyPerspectiveTop": (0.0, -1.0),
    "legacyPerspectiveTopRight": (0.7071, -0.7071),
    "legacyPerspectiveLeft": (-1.0, 0.0),
    "legacyPerspectiveFront": (0.0, 0.0),
    "legacyPerspectiveRight": (1.0, 0.0),
    "legacyPerspectiveBottomLeft": (-0.7071, 0.7071),
    "legacyPerspectiveBottom": (0.0, 1.0),
    "legacyPerspectiveBottomRight": (0.7071, 0.7071),
}

_ANGLES = ("lat", "lon", "rev")
_WIREFRAMES = frozenset({"legacyWireframe", "wireframe"})
# How far an ``oblique...`` camera shows the depth of a solid, against a ``legacyOblique...``
# one: an estimate, as there is no measured picture of these.
_OBLIQUE_DEPTH = 0.6

_LIGHT_DIRS: dict[str, tuple[float, float]] = {
    "t": (-0.25, -0.97),
    "tl": (-0.7071, -0.7071),
    "tr": (0.7071, -0.7071),
    "l": (-1.0, 0.0),
    "r": (1.0, 0.0),
    "b": (0.0, 1.0),
    "bl": (-0.7071, 0.7071),
    "br": (0.7071, 0.7071),
}


# Implied camera turn (lat, lon, rev in degrees) of the perspective presets that
# carry no <a:rot>. "Right facing" turns the front toward the right, so its right
# edge recedes and the left side wall shows; "contrasting" turns further. The turn is
# in screen terms, so ``lon`` has the opposite sign of the file's ``lon``.
_PERSPECTIVE_TURNS: dict[str, tuple[float, float, float]] = {
    "perspectiveLeft": (0.0, -20.0, 0.0),
    "perspectiveRight": (0.0, 20.0, 0.0),
    "perspectiveAbove": (-20.0, 0.0, 0.0),
    "perspectiveBelow": (20.0, 0.0, 0.0),
    "perspectiveAboveLeftFacing": (-10.0, -20.0, 0.0),
    "perspectiveAboveRightFacing": (-10.0, 20.0, 0.0),
    # Measured on PowerPoint 2010's own picture of a right-facing arrow (#810).
    "perspectiveContrastingLeftFacing": (10.4, -43.9, -3.6),
    "perspectiveContrastingRightFacing": (10.4, 43.9, 3.6),
    "perspectiveHeroicLeftFacing": (5.0, -35.0, 0.0),
    "perspectiveHeroicRightFacing": (5.0, 35.0, 0.0),
    "perspectiveHeroicExtremeLeftFacing": (10.0, -40.0, 0.0),
    "perspectiveHeroicExtremeRightFacing": (10.0, 40.0, 0.0),
    "perspectiveRelaxed": (-30.0, 0.0, 0.0),
    "perspectiveRelaxedModerately": (-20.0, 0.0, 0.0),
}

# The turn an ``isometric...`` camera stands for (lat, lon, rev as the file counts them), for
# files that name the camera only (#1269).
_ISOMETRIC_TURNS: dict[str, tuple[float, float, float]] = {
    "isometricLeftDown": (35.0, 45.0, 0.0),
    "isometricRightUp": (35.0, 315.0, 0.0),
    "isometricTopUp": (324.6, 314.7, 60.2),
    "isometricBottomDown": (35.4, 314.7, 299.8),
    # Off the axis (#1330); the first one is as in PowerPoint 2010's picture of a frame.
    "isometricOffAxis1Right": (18.0, 334.0, 0.0),
    "isometricOffAxis1Left": (18.0, 64.0, 0.0),
    "isometricOffAxis1Top": (301.3, 306.5, 57.6),
    "isometricOffAxis2Right": (18.0, 296.0, 0.0),
    "isometricOffAxis2Left": (18.0, 26.0, 0.0),
    "isometricOffAxis2Top": (301.3, 53.5, 302.4),
    "isometricOffAxis3Right": (342.0, 334.0, 0.0),
    "isometricOffAxis3Left": (342.0, 64.0, 0.0),
    "isometricOffAxis3Bottom": (58.7, 306.5, 302.4),
    "isometricOffAxis4Right": (342.0, 296.0, 0.0),
    "isometricOffAxis4Left": (342.0, 26.0, 0.0),
    "isometricOffAxis4Bottom": (58.7, 53.5, 57.6),
}

_DEFAULT_FOV = 45.0


def is_wireframe(scene3d: dict[str, Any] | None) -> bool:
    """True for a solid that shows only its edges (``a:sp3d prstMaterial``, #1169)."""
    return bool(scene3d) and (scene3d or {}).get("material") in _WIREFRAMES


def camera_turn(scene3d: dict[str, Any]) -> tuple[float, float, float]:
    """The turn of the shape on screen, in degrees: the camera's ``a:rot`` or its preset's.

    A positive ``lon`` moves the right edge away. The file counts ``lon`` the other way:
    "contrasting right facing" is stored as 316.1 degrees.
    """
    lat = float(scene3d.get("lat", 0.0) or 0.0)
    lon = float(scene3d.get("lon", 0.0) or 0.0)
    rev = float(scene3d.get("rev", 0.0) or 0.0)
    if abs(lat) < 1e-3 and abs(lon) < 1e-3 and abs(rev) < 1e-3:
        camera = str(scene3d.get("camera", "") or "")
        if camera in _ISOMETRIC_TURNS:
            lat, lon, rev = _ISOMETRIC_TURNS[camera]
            return lat, -lon, rev
        return _PERSPECTIVE_TURNS.get(camera, (0.0, 0.0, 0.0))
    return lat, -lon, rev


def _perspective_transform(
    w: float, h: float, lat: float, lon: float, rev: float, fov: float
) -> QTransform:
    """Project the turned shape through a pinhole camera with the given field of view."""
    cx, cy = w * 0.5, h * 0.5
    half_fov = math.radians(max(10.0, min(150.0, fov)) / 2.0)
    # PowerPoint's eye stands one shape diagonal away at a 120 degree field of view.
    dist = math.hypot(w, h) * math.sqrt(3.0) / math.tan(half_fov)
    cos_lon, sin_lon = math.cos(math.radians(lon)), math.sin(math.radians(lon))
    cos_lat, sin_lat = math.cos(math.radians(lat)), math.sin(math.radians(lat))

    def project(x: float, y: float) -> QPointF:
        dx, dy = x - cx, y - cy
        # Turn about the vertical axis (lon), then the horizontal one (lat).
        px, pz = dx * cos_lon, dx * sin_lon
        py, pz = dy * cos_lat - pz * sin_lat, pz * cos_lat + dy * sin_lat
        scale = dist / max(dist * 0.2, dist + pz)
        return QPointF(cx + px * scale, cy + py * scale)

    src = QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h), QPointF(0, h)])
    dst = QPolygonF([project(0, 0), project(w, 0), project(w, h), project(0, h)])
    xf = QTransform()
    if not QTransform.quadToQuad(src, dst, xf):
        return QTransform()
    if abs(rev) > 1e-3:
        spin = QTransform()
        spin.translate(cx, cy)
        spin.rotate(-rev)
        spin.translate(-cx, -cy)
        xf = xf * spin
    return xf


def scene3d_transform(w: float, h: float, scene3d: dict[str, Any] | None) -> QTransform:
    """Build the 2D projected QTransform for a shape's ``a:scene3d`` camera rotation."""
    if not scene3d:
        return QTransform()
    lat, lon, rev = camera_turn(scene3d)
    if abs(lat) < 1e-3 and abs(lon) < 1e-3 and abs(rev) < 1e-3:
        return QTransform()

    camera = str(scene3d.get("camera", "") or "")
    if camera.startswith("perspective") and w > 0 and h > 0:
        fov = float(scene3d.get("fov", _DEFAULT_FOV) or _DEFAULT_FOV)
        return _perspective_transform(w, h, lat, lon, rev, fov)
    if camera.startswith("isometric"):
        return turned_plane_transform(w, h, scene3d)

    cx, cy = w * 0.5, h * 0.5
    sx = max(0.2, abs(math.cos(math.radians(lon))))
    sy = max(0.2, abs(math.cos(math.radians(lat))))

    xf = QTransform()
    xf.translate(cx, cy)
    if abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4:
        xf.scale(sx, sy)
    if abs(rev) > 1e-3:
        # DrawingML positive revolution rotates counter-clockwise in screen space.
        xf.rotate(-rev)
    xf.translate(-cx, -cy)
    if shows_its_back(scene3d):  # the face to see is the one at the other end (#1364)
        ex, ey = extrusion_vector(scene3d)
        xf *= QTransform.fromTranslate(-ex, -ey)
    return xf


def turned_plane_transform(w: float, h: float, scene3d: dict[str, Any] | None) -> QTransform:
    """The picture of a turned ``w`` x ``h`` plane, for the 3-D look of text (``a:bodyPr``).

    Unlike :func:`scene3d_transform`, which only narrows a shape under an orthographic
    camera, this slants it as well: turned about both axes, a level line rises or falls.
    An ``isometric...`` camera shows shapes like this too (#1305).
    """
    if not scene3d or str(scene3d.get("camera", "") or "").startswith("perspective"):
        return scene3d_transform(w, h, scene3d)
    lat, lon, rev = (math.radians(angle) for angle in camera_turn(scene3d))
    cx, cy = w * 0.5, h * 0.5
    turn = QTransform(math.cos(lon), -math.sin(lon) * math.sin(lat), 0.0, math.cos(lat), 0.0, 0.0)
    turn = QTransform.fromTranslate(-cx, -cy) * turn
    return turn * QTransform().rotate(-math.degrees(rev)) * QTransform.fromTranslate(cx, cy)


def extrusion_vector(scene3d: dict[str, Any] | None) -> tuple[float, float]:
    """Compute the 2D screen extrusion offset ``(ex, ey)`` in points."""
    if not scene3d:
        return 0.0, 0.0
    ext_h = float(scene3d.get("extrusion_h", 0.0) or 0.0)
    if ext_h <= 0.1:
        return 0.0, 0.0

    camera = str(scene3d.get("camera", "orthographicFront") or "orthographicFront")
    lat, lon, _rev = camera_turn(scene3d)

    if camera in _OBLIQUE_DIRS:
        ux, uy = _OBLIQUE_DIRS[camera]
        if ux == 0.0 and uy == 0.0 and (abs(lat) > 0.5 or abs(lon) > 0.5):
            ux = -math.sin(math.radians(lon))
            uy = -math.sin(math.radians(lat)) * math.cos(math.radians(lon))
        scale = ext_h * 0.75
        return ux * scale, uy * scale

    if is_wireframe(scene3d) and camera.startswith("oblique"):
        ux, uy = _OBLIQUE_DIRS.get(f"legacyO{camera[1:]}", (0.0, 0.0))
        scale = ext_h * 0.75 * _OBLIQUE_DEPTH
        return ux * scale, uy * scale

    if camera.startswith("isometric") and any((lat, lon, _rev)):
        ux, uy = depth_direction(scene3d)
        return ux * ext_h, uy * ext_h

    if camera.startswith("isometric"):
        low = camera.lower()
        ux = -0.6 if "left" in low else (0.6 if "right" in low else 0.0)
        uy = -0.45 if "top" in low or "up" in low else 0.45
        if ux == 0.0 and uy == 0.0:
            ux, uy = 0.5, 0.5
        return ux * ext_h, uy * ext_h

    if abs(lat) > 0.5 or abs(lon) > 0.5:
        # Where the turned shape's back face lies relative to its front.
        ux = -math.sin(math.radians(lon))
        uy = -math.sin(math.radians(lat)) * math.cos(math.radians(lon))
        if shows_its_back(scene3d):  # from there the front lies behind
            ux, uy = -ux, -uy
        return ux * ext_h, uy * ext_h

    return 0.0, 0.0


def with_isometric_turn(scene3d: dict[str, Any]) -> dict[str, Any]:
    """``scene3d`` with the angles its isometric camera implies, where it gives none."""
    turn = _ISOMETRIC_TURNS.get(str(scene3d.get("camera", "")))
    if turn is None or any(abs(float(scene3d.get(k, 0.0) or 0.0)) > 1e-3 for k in _ANGLES):
        return scene3d
    return {**scene3d, **dict(zip(_ANGLES, turn, strict=True))}


def depth_direction(scene3d: dict[str, Any]) -> tuple[float, float]:
    """How far a point one unit behind a turned plane lies from the plane's own on screen.

    :func:`extrusion_vector` leaves out the turn in the plane of the screen (``rev``).
    """
    lat, lon, rev = (math.radians(angle) for angle in camera_turn(scene3d))
    x, y = -math.sin(lon), -math.sin(lat) * math.cos(lon)
    return x * math.cos(rev) + y * math.sin(rev), y * math.cos(rev) - x * math.sin(rev)


def three_pt_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall under a ``threePt`` rig, where the walls turned away are the lit ones."""
    return _three_pt_wall_color(base, -ndotl)


def extruded_plane_bounds(w: float, h: float, scene3d: dict[str, Any]) -> QRectF:
    """What a turned and extruded ``w`` x ``h`` plane takes up (:func:`turned_plane_transform`)."""
    front = turned_plane_transform(w, h, scene3d).mapRect(QRectF(0.0, 0.0, w, h))
    margin = float(scene3d.get("contour_w", 0.0) or 0.0)
    both = front.united(front.translated(*extrusion_vector(scene3d)))
    return both.adjusted(-margin, -margin, margin, margin)


#: Outlines that turn by less than this at a point, in degrees, are curves without an edge.
_EDGE_TURN = 20.0


def _edge_points(outline: QPolygonF, ex: float, ey: float) -> list[QPointF]:
    """Where a closed outline has an edge that runs back along ``(ex, ey)``.

    These are its corners, and the outermost points of its curves seen along the extrusion.
    """
    points: list[QPointF] = []
    for pt in outline:
        if not points or math.hypot(pt.x() - points[-1].x(), pt.y() - points[-1].y()) > 1e-3:
            points.append(pt)
    if (
        len(points) > 1
        and math.hypot(points[0].x() - points[-1].x(), points[0].y() - points[-1].y()) <= 1e-3
    ):
        points.pop()
    if len(points) < 3:
        return points
    found = []
    for i, pt in enumerate(points):
        before, after = points[i - 1], points[(i + 1) % len(points)]
        turn = math.degrees(
            math.atan2(after.y() - pt.y(), after.x() - pt.x())
            - math.atan2(pt.y() - before.y(), pt.x() - before.x())
        )
        if abs((turn + 180.0) % 360.0 - 180.0) > _EDGE_TURN:
            found.append(pt)

    def across(pt: QPointF) -> float:
        return pt.x() * ey - pt.y() * ex

    for outermost in (min(points, key=across), max(points, key=across)):
        if outermost not in found:
            found.append(outermost)
    return found


def paint_wireframe(
    painter: QPainter, front_path: QPainterPath, scene3d: dict[str, Any], pen: QPen
) -> None:
    """Draw a solid by its edges: the front, the back and the lines between them."""
    ex, ey = extrusion_vector(scene3d)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    if math.hypot(ex, ey) >= 0.5:
        painter.drawPath(front_path.translated(ex, ey))
        for scaled in front_path.toSubpathPolygons(QTransform.fromScale(4.0, 4.0)):
            outline = QPolygonF([QPointF(pt.x() * 0.25, pt.y() * 0.25) for pt in scaled])
            for pt in _edge_points(outline, ex, ey):
                painter.drawLine(pt, QPointF(pt.x() + ex, pt.y() + ey))
    painter.drawPath(front_path)
    painter.restore()


def _polygon_signed_area(poly: QPolygonF) -> float:
    n = poly.count()
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        p0 = poly.at(i)
        p1 = poly.at((i + 1) % n)
        area += p0.x() * p1.y() - p1.x() * p0.y()
    return area * 0.5


# Shading of a "threePt" light rig seen through a legacy oblique camera, measured on
# PowerPoint 2010's picture of an extruded plaque (#890): for the cosine between a wall's
# normal and the light, the share of the wall's colour that is left and the highlight added.
_THREE_PT_SHADES: tuple[tuple[float, float, float], ...] = (
    (-1.0, 0.25, 0.0),
    (-0.64, 0.25, 0.0),
    (-0.55, 0.19, 0.0),
    (-0.33, 0.07, 0.0),
    (-0.05, 0.17, 0.0),
    (0.23, 0.29, 0.0),
    (0.51, 0.38, 0.0),
    (0.64, 0.52, 0.0),
    (0.76, 0.80, 0.0),
    (0.86, 0.95, 0.0),
    (0.955, 1.0, 28.0),
    (0.975, 1.0, 55.0),
    (1.0, 1.0, 60.0),
)
_FRONT_HIGHLIGHT = 62


def _has_three_pt_oblique_light(scene3d: dict[str, Any]) -> bool:
    return (
        str(scene3d.get("camera", "") or "").startswith("legacyOblique")
        and scene3d.get("rig") == "threePt"
    )


# The same light seen through an ``oblique...`` camera, measured on PowerPoint 2010's picture of
# an extruded snipped rectangle (#1284). Here the walls turned to the rig are the lit ones, and
# the shares are those of the fill itself.
_OBLIQUE_SHADES: tuple[tuple[float, float], ...] = (
    (-1.0, 0.15),
    (-0.25, 0.15),
    (0.38, 0.30),
    (0.75, 0.74),
    (1.0, 1.0),
)
_OBLIQUE_FRONT = 1.065


def has_oblique_light(scene3d: dict[str, Any] | None) -> bool:
    """True for a solid under a ``threePt`` rig and an ``oblique...`` (not a legacy) camera."""
    return (
        bool(scene3d)
        and str((scene3d or {}).get("camera", "") or "").startswith("oblique")
        and (scene3d or {}).get("rig") == "threePt"
    )


# The same rig seen through the ``isometricRightUp`` camera, fitted to the four faces in PowerPoint
# 2010's picture of an extruded pentagon (#1305): what is left of a colour without light, and
# what the way a face looks (right, down, away) adds. There is no such picture of the others.
# The same rig seen by a ``perspective...LeftFacing`` camera, from PowerPoint 2010's picture of a
# snipped rectangle (#1331): its right side is all but black. The shares are those of the fill.
_LEFT_FACING_SHADES: tuple[tuple[float, float], ...] = (
    (-1.0, 0.118),
    (-0.3, 0.118),
    (0.27, 0.304),
    (0.93, 0.76),
    (1.0, 0.80),
)
_LEFT_FACING_FRONT = 1.04

# The same rig seen by a ``perspective...RightFacing`` camera, from PowerPoint 2010's picture of a
# corner (#1365): its left side at 0.24 is lighter than its colour's share, its top at 0.98 is
# not. The walls turned away from the light are an estimate. The front is as above.
_RIGHT_FACING_SHADES: tuple[tuple[float, float, float], ...] = (
    (-1.0, 0.118, 0.0),
    (-0.3, 0.30, 0.0),
    (0.24, 0.584, 27.0),
    (0.9, 0.73, 0.0),
    (1.0, 0.741, 0.0),
)

_Vector = tuple[float, float, float]


def has_right_facing_light(scene3d: dict[str, Any] | None) -> bool:
    """True for a solid under a ``threePt`` rig that a perspective camera shows facing right."""
    camera = str((scene3d or {}).get("camera", "") or "")
    return (
        camera.startswith("perspective")
        and camera.endswith("RightFacing")
        and (scene3d or {}).get("rig") == "threePt"
    )


def has_left_facing_light(scene3d: dict[str, Any] | None) -> bool:
    """True for a solid under a ``threePt`` rig that a perspective camera shows facing left."""
    camera = str((scene3d or {}).get("camera", "") or "")
    return (
        camera.startswith("perspective")
        and camera.endswith("LeftFacing")
        and (scene3d or {}).get("rig") == "threePt"
    )


def is_lit_as_measured(scene3d: dict[str, Any] | None) -> bool:
    """True where the shares of the light are those of the fill itself."""
    return (
        has_oblique_light(scene3d)
        or has_isometric_light(scene3d)
        or has_left_facing_light(scene3d)
        or has_right_facing_light(scene3d)
    )


class _IsometricLight(NamedTuple):
    ambient: float
    way: _Vector
    darkest: float
    #: What a face brighter than its colour gets on top, for each time that it is.
    glare: float = 0.0


_ISOMETRIC_THREE_PT = _IsometricLight(0.396, (0.233, 0.188, -0.851), 0.15)
# A ``harsh`` rig turned by ``a:rot`` before the ``isometricOffAxis1Right`` camera, from the
# picture of an extruded frame (#1330): it shines from the left, on no other of its faces.
_HARSH_TURNED = _IsometricLight(0.447, (-1.186, 0.0, 0.0), 0.447, 48.0)
_HARSH_TURN = (315.0, 330.0, 0.0)
# The same rig and camera with ``dir="r"`` in place of the turn, from the picture of the same
# frame (#1391): 0.865 is left of a colour on the left, 1.51 on the top and 0.836 in front.
_HARSH_RIGHT = _IsometricLight(0.447, (-0.205, -0.848, -0.834), 0.447)


def _harsh_light(scene3d: dict[str, Any]) -> _IsometricLight | None:
    """The light of a ``harsh`` rig where it was measured."""
    if scene3d.get("camera") != "isometricOffAxis1Right" or scene3d.get("rig") != "harsh":
        return None
    turn = tuple(float(angle) for angle in scene3d.get("light_rot") or ())
    if not any(turn):
        return _HARSH_RIGHT if scene3d.get("light_dir") == "r" else None
    if len(turn) == 3 and all(abs(a - b) < 1.0 for a, b in zip(turn, _HARSH_TURN, strict=True)):
        return _HARSH_TURNED
    return None


def _isometric_light(scene3d: dict[str, Any] | None) -> _IsometricLight | None:
    if not scene3d:
        return None
    if scene3d.get("camera") == "isometricRightUp" and scene3d.get("rig") == "threePt":
        return _ISOMETRIC_THREE_PT
    return _harsh_light(scene3d)


def has_isometric_light(scene3d: dict[str, Any] | None) -> bool:
    """True for a solid under an isometric camera and a light rig that were measured together."""
    return _isometric_light(scene3d) is not None


def _axes_on_screen(
    scene3d: dict[str, Any], *, rolled: bool = True
) -> tuple[_Vector, _Vector, _Vector]:
    """Where the turned shape's right, down and back point: right, down and away on screen.

    The light does not turn when the camera is ``rolled`` (``rev``): it falls on a shape as on
    the same one seen level (#1365).
    """
    lat, lon, rev = (math.radians(angle) for angle in camera_turn(scene3d))
    rev = rev if rolled else 0.0

    def spun(x: float, y: float, z: float) -> _Vector:
        return x * math.cos(rev) + y * math.sin(rev), y * math.cos(rev) - x * math.sin(rev), z

    return (
        spun(math.cos(lon), -math.sin(lon) * math.sin(lat), math.sin(lon) * math.cos(lat)),
        spun(0.0, math.cos(lat), math.sin(lat)),
        spun(-math.sin(lon), -math.cos(lon) * math.sin(lat), math.cos(lon) * math.cos(lat)),
    )


def _isometric_share(light: _IsometricLight, normal: _Vector, rotation: float = 0.0) -> float:
    """What the light leaves of the colour of a face; ``rotation`` is that of the painter."""
    x, y, z = normal
    turn = math.radians(rotation)
    x, y = x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)
    right, down, away = light.way
    return max(light.darkest, light.ambient + right * x + down * y + away * z)


def _isometric_wall_shade(
    scene3d: dict[str, Any], light: _IsometricLight, rotation: float
) -> Callable[[float, float], float] | None:
    """The share of its colour a side wall keeps, by the run of its front edge on screen."""
    normal = _wall_normals(scene3d)
    if normal is None:
        return None
    return lambda dx, dy: _isometric_share(light, normal(dx, dy), rotation)


def _material_wall_color(
    scene3d: dict[str, Any], material: Material, rotation: float
) -> Callable[[QColor, float, float], QColor] | None:
    """The colour of a side wall made of ``material``, by the run of its front edge on screen."""
    normal = _wall_normals(scene3d)
    if normal is None:
        return None
    turn = math.radians(rotation)

    def color(base: QColor, dx: float, dy: float) -> QColor:
        x, y, _z = normal(dx, dy)
        return _with_highlight(base, *material.wall(x * math.sin(turn) + y * math.cos(turn)))

    return color


def _wall_normals(scene3d: dict[str, Any]) -> Callable[[float, float], _Vector] | None:
    """Which way a side wall looks in the light, by the run of its front edge on screen."""
    right, down, _back = _axes_on_screen(scene3d)
    lit_right, lit_down, _back = _axes_on_screen(scene3d, rolled=False)
    det = right[0] * down[1] - right[1] * down[0]
    if abs(det) < 1e-6:
        return None

    def normal(dx: float, dy: float) -> _Vector:
        # The edge in the plane of the shape, and square to it the way the wall looks.
        along = (dx * down[1] - dy * down[0]) / det
        across = (right[0] * dy - right[1] * dx) / det
        length = math.hypot(along, across) or 1.0
        x, y, z = (
            (across * r - along * d) / length for r, d in zip(lit_right, lit_down, strict=True)
        )
        # Only walls that face the viewer are painted.
        return (x, y, z) if z <= 0.0 else (-x, -y, -z)

    return normal


# A side wall under a ``twoPt`` rig and a turned camera, for the cosine between its normal and
# the light. PowerPoint 2010's picture of an extruded arrow (#1306) has walls at 0.25 only, in
# two greens this lies between; the ends are estimates.
_TWO_PT_SHADES: tuple[tuple[float, float], ...] = ((-1.0, 0.25), (0.25, 0.53), (1.0, 0.85))
_TWO_PT_HIGHLIGHT = 25.0


def _has_two_pt_light(scene3d: dict[str, Any]) -> bool:
    camera = str(scene3d.get("camera", "") or "")
    return scene3d.get("rig") == "twoPt" and camera.startswith(("orthographic", "perspective"))


# What the front keeps of its colour under a ``twoPt`` rig from the top when a
# ``legacyObliqueFront`` camera turns it by 60 degrees, from PowerPoint 2010's picture of an
# extruded arrow (#1392). Between there and a front seen straight, which keeps its colour, and
# beyond, the share is an estimate.
_LEGACY_TWO_PT_FRONT = 0.375
_LEGACY_TWO_PT_DARKEST = 0.25


def _legacy_two_pt_front(scene3d: dict[str, Any]) -> float | None:
    """The share of its colour a turned front keeps, or None where the light is another one."""
    if (
        scene3d.get("camera") != "legacyObliqueFront"
        or scene3d.get("rig") != "twoPt"
        or scene3d.get("light_dir") != "t"
        or any(scene3d.get("light_rot") or ())
    ):
        return None
    lat, lon, _rev = camera_turn(scene3d)
    if abs((lat + 180.0) % 360.0 - 180.0) > 0.5:
        return None
    away = (1.0 - math.cos(math.radians(lon))) / (1.0 - math.cos(math.radians(60.0)))
    if away < 1e-4:
        return None
    return max(_LEGACY_TWO_PT_DARKEST, 1.0 - away * (1.0 - _LEGACY_TWO_PT_FRONT))


def _two_pt_wall_color(base: QColor, ndotl: float) -> QColor:
    return _with_highlight(base, _share(_TWO_PT_SHADES, ndotl), _TWO_PT_HIGHLIGHT)


def _oblique_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall under :func:`has_oblique_light`."""
    return _with_highlight(base, _share(_OBLIQUE_SHADES, ndotl), 0.0)


def _left_facing_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall under :func:`has_left_facing_light`."""
    return _with_highlight(base, _share(_LEFT_FACING_SHADES, ndotl), 0.0)


def _right_facing_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall under :func:`has_right_facing_light`."""
    shares = tuple((x, share) for x, share, _add in _RIGHT_FACING_SHADES)
    highlights = tuple((x, add) for x, _share, add in _RIGHT_FACING_SHADES)
    return _with_highlight(base, _share(shares, ndotl), _share(highlights, ndotl))


def _share(shades: tuple[tuple[float, float], ...], ndotl: float) -> float:
    """What the measured ``shades`` leave of a colour at ``ndotl``."""
    ndotl = max(shades[0][0], min(shades[-1][0], ndotl))
    for (x0, share0), (x1, share1) in zip(shades, shades[1:]):
        if ndotl <= x1:
            return share0 + (share1 - share0) * (ndotl - x0) / (x1 - x0)
    return shades[-1][1]


def _with_highlight(color: QColor, share: float, highlight: float) -> QColor:
    channels = (color.red(), color.green(), color.blue())
    r, g, b = (max(0, min(255, round(c * share + highlight))) for c in channels)
    return QColor(r, g, b, color.alpha())


def lit_front_color(color: QColor, scene3d: dict[str, Any] | None) -> QColor:
    """The colour of an extruded shape's front face under its light rig."""
    if not scene3d or float(scene3d.get("extrusion_h", 0.0) or 0.0) <= 0.1:
        return color
    if has_oblique_light(scene3d):
        return _with_highlight(color, _OBLIQUE_FRONT, 0.0)
    if has_left_facing_light(scene3d) or has_right_facing_light(scene3d):
        return _with_highlight(color, _LEFT_FACING_FRONT, 0.0)
    if shows_its_back(scene3d) and (material := lit_material(scene3d)) is not None:
        return _with_highlight(color, material.back, 0.0)
    if (light := _isometric_light(scene3d)) is not None:
        x, y, z = _axes_on_screen(scene3d, rolled=False)[2]
        return _with_highlight(color, _isometric_share(light, (-x, -y, -z)), 0.0)
    if (share := _legacy_two_pt_front(scene3d)) is not None:
        return _with_highlight(color, share, 0.0)
    if not _has_three_pt_oblique_light(scene3d):
        return color
    return _with_highlight(color, 1.0, _FRONT_HIGHLIGHT)


def lit_outline_color(color: QColor, scene3d: dict[str, Any] | None) -> QColor:
    """The colour of the outline round the front face, where the light on it was measured."""
    measured = scene3d and (
        _harsh_light(scene3d)
        or shows_its_back(scene3d)
        or _legacy_two_pt_front(scene3d) is not None
    )
    return lit_front_color(color, scene3d) if measured else color


def _three_pt_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall by interpolating the measured shades."""
    ndotl = max(-1.0, min(1.0, ndotl))
    for (x0, share0, add0), (x1, share1, add1) in zip(_THREE_PT_SHADES, _THREE_PT_SHADES[1:]):
        if ndotl <= x1:
            t = (ndotl - x0) / (x1 - x0)
            return _with_highlight(base, share0 + (share1 - share0) * t, add0 + (add1 - add0) * t)
    return base


def _shade_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade an extruded side wall using surface-normal lighting intensity ``ndotl``."""
    r, g, b, a = base.red(), base.green(), base.blue(), base.alpha()
    if ndotl >= 0.0:
        # Highlight facing the light source
        t = min(0.55, ndotl * 0.50)
        nr = round(r + (255 - r) * t)
        ng = round(g + (255 - g) * t)
        nb = round(b + (255 - b) * t)
    else:
        # Shadow facing away from the light source
        factor = max(0.08, 1.0 + ndotl * 0.90)
        nr = round(r * factor)
        ng = round(g * factor)
        nb = round(b * factor)
    return QColor(max(0, min(255, nr)), max(0, min(255, ng)), max(0, min(255, nb)), a)


# Shares of a wall's colour under the light of 3-D text, for the cosine between the wall's
# normal and the light, measured on PowerPoint 2010's picture of extruded WordArt (#1141).
_TEXT_SHADES: tuple[tuple[float, float], ...] = (
    (-1.0, 0.30),
    (0.0, 0.52),
    (0.35, 0.66),
    (0.97, 1.42),
    (1.0, 1.44),
)


def text_wall_color(base: QColor, ndotl: float) -> QColor:
    """Shade a side wall of extruded text."""
    return _with_highlight(base, _share(_TEXT_SHADES, ndotl), 0.0)


def _is_hole(index: int, polygons: list[QPolygonF]) -> bool:
    """True for the inside of a letter: an outline that lies in one drawn the other way."""
    own = polygons[index]
    area = _polygon_signed_area(own)
    return any(
        other is not own
        and _polygon_signed_area(other) * area < 0.0
        and other.boundingRect().contains(own.boundingRect())
        and other.containsPoint(own.at(0), Qt.FillRule.OddEvenFill)
        for other in polygons
    )


def _is_opening(index: int, polygons: list[QPolygonF]) -> bool:
    """True for a hole in a shape, such as a frame's: outlines drawn either way enclose it."""
    own = polygons[index]
    around = [
        other
        for other in polygons
        if other is not own
        and other.boundingRect().contains(own.boundingRect())
        and other.containsPoint(own.at(0), Qt.FillRule.OddEvenFill)
    ]
    return len(around) % 2 == 1


def paint_extruded_text(
    painter: QPainter,
    front: QPainterPath,
    scene3d: dict[str, Any],
    wall: QColor,
    contour: QColor | None = None,
) -> bool:
    """Paint the side walls and the contour of extruded letters behind ``front``.

    ``front`` is their outline on screen; ``contour`` is the colour of the line round the
    edges (``a:contourClr``). The front face is left to the caller.
    """
    ex, ey = extrusion_vector(scene3d)
    if math.hypot(ex, ey) < 0.5 or front.isEmpty():
        return False
    width = float(scene3d.get("contour_w", 0.0) or 0.0)
    pen = QPen(Qt.PenStyle.NoPen)
    if contour is not None and width > 0.0:
        pen = QPen(contour, width, j=Qt.PenJoinStyle.RoundJoin)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if pen.style() != Qt.PenStyle.NoPen:
        painter.strokePath(front.translated(ex, ey), pen)
    paint_extrusion_walls(painter, front, scene3d, wall, shade=text_wall_color, with_holes=True)
    if pen.style() != Qt.PenStyle.NoPen:
        painter.strokePath(front, pen)
    painter.restore()
    return True


def paint_extrusion_walls(
    painter: QPainter,
    front_path: QPainterPath,
    scene3d: dict[str, Any],
    base_color: QColor,
    *,
    shade: Callable[[QColor, float], QColor] | None = None,
    with_holes: bool = False,
    vector: tuple[float, float] | None = None,
    rotation: float = 0.0,
) -> bool:
    """Paint shaded 3D extruded side walls behind ``front_path``.

    ``shade`` replaces the shading of the light rig; ``with_holes`` lights the walls inside
    letters from their own side; ``vector`` is where the back lies, if the caller knows better.
    ``rotation`` is how far the painter is turned, in degrees clockwise; an ``oblique...`` or
    left- or right-facing camera has its light in place on the slide.
    Returns ``True`` if extrusion walls were painted.
    """
    ex, ey = extrusion_vector(scene3d) if vector is None else vector
    if math.hypot(ex, ey) < 0.5 or front_path.isEmpty():
        return False

    light_dir = str(scene3d.get("light_dir", "t") or "t")
    lx, ly = _LIGHT_DIRS.get(light_dir, (-0.25, -0.97))

    back = -0.85
    wall_share: Callable[[float, float], float] | None = None
    wall_color: Callable[[QColor, float, float], QColor] | None = None
    glare = 0.0
    if shade is not None:
        pass
    elif (material := lit_material(scene3d)) is not None:
        wall_color = _material_wall_color(scene3d, material, rotation)
        shade = _two_pt_wall_color
    elif (light := _isometric_light(scene3d)) is not None:
        wall_share = _isometric_wall_shade(scene3d, light, rotation)
        glare = light.glare
        shade = _shade_wall_color
    elif _has_two_pt_light(scene3d):
        shade = _two_pt_wall_color
    elif (
        has_oblique_light(scene3d)
        or has_left_facing_light(scene3d)
        or has_right_facing_light(scene3d)
    ):
        turn = math.radians(-rotation)
        lx, ly = (
            lx * math.cos(turn) - ly * math.sin(turn),
            lx * math.sin(turn) + ly * math.cos(turn),
        )
        shade = _left_facing_wall_color
        if has_oblique_light(scene3d):
            shade = _oblique_wall_color
        elif has_right_facing_light(scene3d):
            shade = _right_facing_wall_color
    elif not _has_three_pt_oblique_light(scene3d):
        shade = _shade_wall_color
    else:
        # There the walls turned away from the rig's direction are the lit ones.
        lx, ly = -lx, -ly
        shade = _three_pt_wall_color
        back = -0.33

    # Paint the back face first in a dark extrusion tone so no gaps appear.
    dark_back = shade(base_color, back)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(dark_back))
    painter.drawPath(front_path.translated(ex, ey))

    # Under the other cameras the walls inside a hole are not painted.
    shows_openings = str(scene3d.get("camera", "")).startswith("isometricOffAxis")
    if wall_color is not None and vector is None and shows_its_back(scene3d):
        shows_openings = True
    quads: list[tuple[bool, float, QPolygonF, QColor]] = []
    fine_xf = QTransform.fromScale(4.0, 4.0)
    outlines = [
        QPolygonF([QPointF(pt.x() * 0.25, pt.y() * 0.25) for pt in scaled_poly])
        for scaled_poly in front_path.toSubpathPolygons(fine_xf)
    ]
    for index, poly in enumerate(outlines):
        n = poly.count()
        if n < 2:
            continue
        area = _polygon_signed_area(poly)
        # In Y-down screen coordinates, positive area means clockwise winding
        # (interior is to the right of p0->p1, so outward normal is (dy, -dx)).
        sign = 1.0 if area >= 0.0 else -1.0
        if with_holes:
            is_hole = _is_hole(index, outlines)
        else:
            is_hole = shows_openings and _is_opening(index, outlines)
        if is_hole:
            sign = -sign
        # What shows through an opening lies behind the outer walls.
        inside = is_hole and not with_holes
        for i in range(n):
            p0 = poly.at(i)
            p1 = poly.at((i + 1) % n)
            dx = p1.x() - p0.x()
            dy = p1.y() - p0.y()
            elen = math.hypot(dx, dy)
            if elen < 1e-4:
                continue
            nx = (dy / elen) * sign
            ny = (-dx / elen) * sign
            if nx * ex + ny * ey <= 0.0:
                continue  # behind the front face
            ndotl = nx * lx + ny * ly
            if wall_color is not None:
                wall_col = wall_color(base_color, dx, dy)
            elif wall_share is not None:
                left = wall_share(dx, dy)
                wall_col = _with_highlight(base_color, left, max(0.0, left - 1.0) * glare)
            else:
                wall_col = shade(base_color, ndotl)
            mx = (p0.x() + p1.x()) * 0.5
            my = (p0.y() + p1.y()) * 0.5
            depth = mx * ex + my * ey
            quad = QPolygonF(
                [
                    p0,
                    p1,
                    QPointF(p1.x() + ex, p1.y() + ey),
                    QPointF(p0.x() + ex, p0.y() + ey),
                ]
            )
            quads.append((inside, depth, quad, wall_col))

    # Painter's algorithm: farthest from camera (largest dot with extrusion vector) first.
    quads.sort(key=lambda item: item[:2], reverse=True)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for _inside, _depth, quad, wall_col in quads:
        painter.setPen(QPen(wall_col, 1.0))
        painter.setBrush(QBrush(wall_col))
        painter.drawPolygon(quad)

    painter.restore()
    return True
