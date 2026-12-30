# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""High-performance presentation background rendering engine for Lectern.

Supports painting solid, gradient, pattern (54 Office presets), procedural textures
(18 classics), and custom picture backgrounds onto arbitrary QPainter targets.
"""

from __future__ import annotations

import dataclasses
import math
import os
import random
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)

from atboffice.drawing.picture_effects import effects_of
from atboffice.drawing.picture_tile_painter import natural_size_pt, tile_brush
from atboffice.modules.presentation.models.designs import resolve_color
from atboffice.modules.presentation.models.shape import Fill
from atboffice.modules.presentation.views.picture_painter import (
    apply_picture_adjustments,
    picture_target_rect,
    with_transparent_color,
)
from atboffice.modules.spreadsheet.dialogs.pattern_defs import (
    create_pattern_brush,
)

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.designs import DesignTemplate


# 21 Office 2003 Classic Gradient Presets
GRAD_PRESETS: list[tuple[str, list[tuple[float, str]]]] = [
    ("早期黄昏", [(0.0, "#000082"), (0.3, "#66008F"), (0.65, "#BA0066"), (1.0, "#FF8200")]),
    ("晚霞", [(0.0, "#000000"), (0.5, "#000040"), (1.0, "#FF8C00")]),
    ("夜幕", [(0.0, "#000000"), (0.6, "#0A128C"), (1.0, "#181CC7")]),
    ("黎明", [(0.0, "#5E9EFF"), (0.4, "#85C2FF"), (0.7, "#C4D6EB"), (1.0, "#FFEBFA")]),
    (
        "地平线",
        [(0.0, "#DCEBF5"), (0.4, "#83A7C3"), (0.5, "#768FB9"), (0.6, "#83A7C3"), (1.0, "#FFFFFF")],
    ),
    ("沙漠", [(0.0, "#9C3500"), (0.3, "#E8A15C"), (0.6, "#FFDF9C"), (1.0, "#FFFFFF")]),
    ("海洋", [(0.0, "#03D4A8"), (0.5, "#21D6E0"), (1.0, "#0087E6")]),
    ("平静水面", [(0.0, "#CCCCFF"), (0.5, "#99CCFF"), (1.0, "#CCCCFF")]),
    ("火焰", [(0.0, "#FFF200"), (0.45, "#FF7A00"), (0.7, "#FF0300"), (1.0, "#4D0808")]),
    ("薄雾", [(0.0, "#8488C4"), (0.5, "#D4DEFF"), (1.0, "#96AB94")]),
    ("青苔", [(0.0, "#DDEBCF"), (0.5, "#9CB86E"), (1.0, "#156B13")]),
    (
        "孔雀",
        [(0.0, "#3399FF"), (0.2, "#00CCCC"), (0.5, "#9999FF"), (0.8, "#2E6792"), (1.0, "#3333CC")],
    ),
    (
        "麦浪",
        [(0.0, "#FBEAC7"), (0.2, "#FEE7F2"), (0.5, "#FAC77D"), (0.8, "#FBA97D"), (1.0, "#FBD49C")],
    ),
    ("羊皮纸", [(0.0, "#FFEFD1"), (0.65, "#F0EBD5"), (1.0, "#D1C39F")]),
    ("红木", [(0.0, "#D6B19C"), (0.3, "#D49E6C"), (0.7, "#A65528"), (1.0, "#663012")]),
    (
        "彩虹",
        [
            (0.0, "#A603AB"),
            (0.2, "#0819FB"),
            (0.4, "#1A8D48"),
            (0.6, "#FFFF00"),
            (0.8, "#EE3F17"),
            (1.0, "#E81766"),
        ],
    ),
    (
        "金色",
        [(0.0, "#E6DCAC"), (0.15, "#E6D78A"), (0.4, "#C7AC4C"), (0.6, "#E6D78A"), (1.0, "#E6DCAC")],
    ),
    (
        "黄铜",
        [
            (0.0, "#825600"),
            (0.15, "#FFA800"),
            (0.35, "#825600"),
            (0.55, "#FFA800"),
            (0.8, "#825600"),
            (1.0, "#FFA800"),
        ],
    ),
    (
        "铬黄",
        [
            (0.0, "#FFFFFF"),
            (0.2, "#000000"),
            (0.4, "#FFFFFF"),
            (0.6, "#000000"),
            (0.8, "#FFFFFF"),
            (1.0, "#000000"),
        ],
    ),
    ("银白", [(0.0, "#FFFFFF"), (0.3, "#E6E6E6"), (0.6, "#7D8496"), (1.0, "#FFFFFF")]),
    ("蓝宝石", [(0.0, "#000082"), (0.5, "#0047FF"), (1.0, "#000082")]),
]

# 18 Office 2003 Classic Procedural Textures
TEXTURE_NAMES: list[str] = [
    "画布",
    "牛仔布",
    "牛皮纸袋",
    "报纸",
    "再生纸",
    "羊皮纸",
    "花岗岩",
    "白大理石",
    "绿大理石",
    "沙石",
    "软木",
    "橡木",
    "胡桃木",
    "水滴",
    "蓝色薄纸",
    "草席",
    "信纸",
    "布料",
]

TEXTURE_KEY_MAP: dict[str, str] = {
    "Canvas": "画布",
    "Denim": "牛仔布",
    "Paper bag": "牛皮纸袋",
    "Newsprint": "报纸",
    "Recycled paper": "再生纸",
    "Parchment": "羊皮纸",
    "Granite": "花岗岩",
    "White marble": "白大理石",
    "Green marble": "绿大理石",
    "Sand": "沙石",
    "Cork": "软木",
    "Oak": "橡木",
    "Walnut": "胡桃木",
    "Water droplets": "水滴",
    "Blue tissue paper": "蓝色薄纸",
    "Woven mat": "草席",
    "Stationery": "信纸",
    "Fabric": "布料",
}

_TEXTURE_CACHE: dict[str, QPixmap] = {}
# Decoded pictures with the size, in points, that each prints at.
_IMAGE_BYTES_CACHE: dict[tuple[int, int], tuple[QPixmap, tuple[float, float]]] = {}
_CACHE_APP_ID: int | None = None


def clear_texture_cache() -> None:
    """Release cached procedural texture and embedded image pixmaps."""
    _TEXTURE_CACHE.clear()
    _IMAGE_BYTES_CACHE.clear()


def _ensure_app_cache_hook() -> None:
    global _CACHE_APP_ID
    app = QCoreApplication.instance()
    if app is not None and id(app) != _CACHE_APP_ID:
        _CACHE_APP_ID = id(app)
        try:
            app.aboutToQuit.connect(clear_texture_cache)
        except Exception:
            pass  # The application is shutting down; the cache goes with the process.


def resolve_fill_color(
    color_val: str | None,
    design: DesignTemplate | None = None,
    default: str = "#FFFFFF",
    clr_map_ovr: dict[str, str] | None = None,
) -> QColor:
    """Resolve theme tokens, standard names, or hex strings to QColor.

    With a design, scheme tokens go through the slide's ``clrMapOvr`` and the
    master's ``clrMap`` first (issue #723): a layout that maps ``bg2`` to ``dk2``
    paints a dark background, not the master's light ``lt2``.
    """
    if not color_val:
        return QColor(default)

    c_str = str(color_val).strip()
    if c_str.startswith("#") or c_str.startswith("rgb"):
        return QColor(c_str)

    if design is not None and hasattr(design, "colors"):
        resolved = resolve_color(c_str, design, fallback="", clr_map_ovr=clr_map_ovr)
        if resolved:
            return QColor(resolved)
    elif clr_map_ovr and c_str in clr_map_ovr:
        c_str = clr_map_ovr[c_str]

    # Check design template color palette if provided
    if design and hasattr(design, "colors"):
        colors = design.colors
        mapping = {
            "dk1": colors.dk1,
            "lt1": colors.lt1,
            "dk2": colors.dk2,
            "lt2": colors.lt2,
            "accent1": colors.accent1,
            "accent2": colors.accent2,
            "accent3": colors.accent3,
            "accent4": colors.accent4,
            "accent5": colors.accent5,
            "accent6": colors.accent6,
            "hlink": colors.hlink,
            "folHlink": colors.folHlink,
            "bg1": colors.lt1,
            "bg2": colors.lt2,
            "tx1": colors.dk1,
            "tx2": colors.dk2,
        }
        if c_str in mapping:
            return QColor(mapping[c_str])

    # Preset fallback mappings
    fallback_map = {
        "accent1": "#2B579A",
        "accent2": "#D24726",
        "accent3": "#008A00",
        "accent4": "#825A2C",
        "accent5": "#002050",
        "accent6": "#E2B200",
        "bg1": "#FFFFFF",
        "bg2": "#F2F2F2",
        "tx1": "#000000",
        "tx2": "#595959",
        "lt1": "#FFFFFF",
        "dk1": "#000000",
        "lt2": "#EBEBEB",
        "dk2": "#1E1E1E",
    }
    return QColor(fallback_map.get(c_str, default))


def decoded_picture(raw_bytes: bytes) -> tuple[QPixmap, tuple[float, float]] | None:
    """The picture in ``raw_bytes`` and its size in points, or None when it cannot be read."""
    _ensure_app_cache_hook()
    ckey = (len(raw_bytes), hash(raw_bytes))
    entry = _IMAGE_BYTES_CACHE.get(ckey)
    if entry is None:
        qimg = QImage.fromData(raw_bytes)
        if qimg.isNull():
            return None
        entry = (QPixmap.fromImage(qimg), natural_size_pt(qimg))
        if len(_IMAGE_BYTES_CACHE) >= 32:
            _IMAGE_BYTES_CACHE.pop(next(iter(_IMAGE_BYTES_CACHE)))
        _IMAGE_BYTES_CACHE[ckey] = entry
    return entry


def _recolored(pix: QPixmap, fill: Fill) -> QPixmap:
    """``pix`` with the recolouring of its ``a:blip`` that can be painted."""
    effects = effects_of(fill.blip_effects)
    picture: QPixmap | QImage = pix
    if effects.clr_change:
        picture = with_transparent_color(picture, effects.clr_change)
    picture = apply_picture_adjustments(picture, effects)
    return picture if isinstance(picture, QPixmap) else QPixmap.fromImage(picture)


def _cropped(
    pix: QPixmap, size_pt: tuple[float, float], crop: dict[str, float]
) -> tuple[QPixmap, tuple[float, float]]:
    """The part of ``pix`` that a tile shows, and its size; padding is not repeated."""
    left, top, right, bottom = (max(0.0, crop[side]) for side in "ltrb")
    if left + right >= 1.0 or top + bottom >= 1.0:
        return pix, size_pt
    width, height = 1.0 - left - right, 1.0 - top - bottom
    part = pix.copy(
        round(left * pix.width()),
        round(top * pix.height()),
        max(1, round(width * pix.width())),
        max(1, round(height * pix.height())),
    )
    return part, (size_pt[0] * width, size_pt[1] * height)


def _paint_picture(
    painter: QPainter, rect: QRectF, pix: QPixmap, size_pt: tuple[float, float], fill: Fill
) -> None:
    """Tile or stretch a decoded picture, recoloured and cropped as ``fill`` says, over ``rect``."""
    pix = _recolored(pix, fill)
    crop = dict(zip("ltrb", fill.src_rect, strict=True)) if any(fill.src_rect or ()) else None
    if getattr(fill, "tile", False):
        if crop is not None:
            pix, size_pt = _cropped(pix, size_pt, crop)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(rect, tile_brush(pix, size_pt, rect, fill.tile_attrs))
        painter.restore()
        return
    if crop is not None:
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        whole = picture_target_rect(crop, rect.width(), rect.height()).translated(rect.topLeft())
        painter.drawPixmap(whole, pix, QRectF(pix.rect()))
        painter.restore()
        return
    painter.drawPixmap(
        rect.toRect(),
        pix.scaled(
            rect.size().toSize(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ),
    )


def get_procedural_texture(name: str) -> QPixmap:
    """Generate or retrieve a cached procedural texture QPixmap (64x64 or 128x128)."""
    _ensure_app_cache_hook()
    norm_name = TEXTURE_KEY_MAP.get(name, name)
    if norm_name in _TEXTURE_CACHE:
        return _TEXTURE_CACHE[norm_name]

    s = 128
    img = QImage(s, s, QImage.Format.Format_ARGB32_Premultiplied)
    rng = random.Random(norm_name)

    def fill_noise(base_hex: str, amt: int) -> None:
        base_c = QColor(base_hex)
        r0, g0, b0 = base_c.red(), base_c.green(), base_c.blue()
        for y in range(s):
            for x in range(s):
                n = int((rng.random() - 0.5) * amt)
                r = max(0, min(255, r0 + n))
                g = max(0, min(255, g0 + n))
                b = max(0, min(255, b0 + n))
                img.setPixelColor(x, y, QColor(r, g, b))

    if norm_name == "画布":
        fill_noise("#E9E1CC", 25)
        p = QPainter(img)
        p.setPen(QPen(QColor(160, 138, 96, 50), 1))
        for i in range(0, s, 3):
            p.drawLine(0, i, s, i)
            p.drawLine(i, 0, i, s)
        p.end()

    elif norm_name == "牛仔布":
        fill_noise("#3E5F8A", 30)
        p = QPainter(img)
        p.setPen(QPen(QColor(207, 224, 245, 60), 1))
        for i in range(-s, s * 2, 4):
            p.drawLine(i, 0, i + s, s)
        p.end()

    elif norm_name == "牛皮纸袋":
        fill_noise("#B8915F", 30)
        p = QPainter(img)
        for _ in range(50):
            c = QColor(138, 106, 62, 70) if rng.random() > 0.5 else QColor(214, 184, 138, 70)
            rx = int(rng.random() * s)
            ry = int(rng.random() * s)
            rw = int(rng.random() * 20 + 2)
            p.fillRect(rx, ry, rw, 1, c)
        p.end()

    elif norm_name == "报纸":
        fill_noise("#E3E0D8", 18)
        p = QPainter(img)
        for _ in range(120):
            p.fillRect(int(rng.random() * s), int(rng.random() * s), 1, 1, QColor(80, 80, 80, 50))
        p.end()

    elif norm_name == "再生纸":
        fill_noise("#DCD3C0", 20)
        p = QPainter(img)
        colors = [
            QColor(122, 107, 85, 120),
            QColor(164, 152, 132, 120),
            QColor(94, 84, 68, 120),
        ]
        for i in range(100):
            rx = int(rng.random() * s)
            ry = int(rng.random() * s)
            rw = int(rng.random() * 3 + 1)
            p.fillRect(rx, ry, rw, 1, colors[i % 3])
        p.end()

    elif norm_name == "羊皮纸":
        p = QPainter(img)
        grad = QRadialGradient(QPointF(s / 2.0, s / 2.0), s * 0.75)
        grad.setColorAt(0.0, QColor("#FBF1D4"))
        grad.setColorAt(1.0, QColor("#E2CC97"))
        p.fillRect(0, 0, s, s, QBrush(grad))
        p.end()
        # overlay subtle noise
        for y in range(s):
            for x in range(s):
                orig = img.pixelColor(x, y)
                n = int((rng.random() - 0.5) * 16)
                r_val = max(0, min(255, orig.red() + n))
                g_val = max(0, min(255, orig.green() + n))
                b_val = max(0, min(255, orig.blue() + n))
                img.setPixelColor(x, y, QColor(r_val, g_val, b_val))

    elif norm_name == "花岗岩":
        fill_noise("#9A9A9A", 50)
        p = QPainter(img)
        for _ in range(300):
            col = rng.choice([QColor("#2B2B2B"), QColor("#E8E8E8"), QColor("#6B4F4F")])
            col.setAlpha(150)
            sz = int(rng.random() * 2 + 1)
            p.fillRect(int(rng.random() * s), int(rng.random() * s), sz, sz, col)
        p.end()

    elif norm_name == "白大理石":
        fill_noise("#F2F2F0", 12)
        p = QPainter(img)
        p.setPen(QPen(QColor(154, 154, 154, 80), 1))
        for _ in range(5):
            x = rng.random() * s
            y = 0.0
            while y < s:
                nx = x + (rng.random() - 0.5) * 16
                ny = y + 8
                p.drawLine(QPointF(x, y), QPointF(nx, ny))
                x, y = nx, ny
        p.end()

    elif norm_name == "绿大理石":
        fill_noise("#2E6B4F", 30)
        p = QPainter(img)
        p.setPen(QPen(QColor(207, 232, 216, 110), 1))
        for _ in range(5):
            x = rng.random() * s
            y = 0.0
            while y < s:
                nx = x + (rng.random() - 0.5) * 16
                ny = y + 8
                p.drawLine(QPointF(x, y), QPointF(nx, ny))
                x, y = nx, ny
        p.end()

    elif norm_name == "沙石":
        fill_noise("#D9C29A", 35)

    elif norm_name == "软木":
        fill_noise("#B07A45", 45)
        p = QPainter(img)
        for _ in range(250):
            col = QColor("#6B4423") if rng.random() > 0.5 else QColor("#D9A066")
            col.setAlpha(130)
            p.fillRect(int(rng.random() * s), int(rng.random() * s), 2, 2, col)
        p.end()

    elif norm_name == "橡木":
        p = QPainter(img)
        p.fillRect(0, 0, s, s, QColor("#C49A6C"))
        for y in range(0, s, 3):
            col = QColor(138, 95, 52, 90) if rng.random() > 0.5 else QColor(224, 189, 143, 90)
            p.setPen(QPen(col, 1))
            for x in range(0, s, 8):
                dy = int(math.sin(x / 15.0 + y / 20.0) * 2.5)
                p.drawLine(x, y + dy, x + 8, y + dy)
        p.end()

    elif norm_name == "胡桃木":
        p = QPainter(img)
        p.fillRect(0, 0, s, s, QColor("#5C3A21"))
        for y in range(0, s, 3):
            col = QColor(58, 35, 18, 90) if rng.random() > 0.5 else QColor(138, 90, 54, 90)
            p.setPen(QPen(col, 1))
            for x in range(0, s, 8):
                dy = int(math.sin(x / 12.0 + y / 18.0) * 3)
                p.drawLine(x, y + dy, x + 8, y + dy)
        p.end()

    elif norm_name == "水滴":
        fill_noise("#9CC3D9", 15)
        p = QPainter(img)
        for _ in range(35):
            cx = rng.random() * s
            cy = rng.random() * s
            r = rng.random() * 5 + 3
            rg = QRadialGradient(QPointF(cx - r / 3.0, cy - r / 3.0), r)
            rg.setColorAt(0.0, QColor(255, 255, 255, 230))
            rg.setColorAt(1.0, QColor(60, 110, 150, 90))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(rg))
            p.drawEllipse(QPointF(cx, cy), r, r)
        p.end()

    elif norm_name == "蓝色薄纸":
        fill_noise("#BFD3EE", 20)
        p = QPainter(img)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        for _ in range(25):
            x1 = rng.random() * s
            y1 = rng.random() * s
            p.drawLine(QPointF(x1, y1), QPointF(x1 + rng.random() * 20, y1 + rng.random() * 20))
        p.end()

    elif norm_name == "草席":
        p = QPainter(img)
        p.fillRect(0, 0, s, s, QColor("#D8C08E"))
        for y in range(0, s, 16):
            for x in range(0, s, 16):
                col = QColor("#C2A46B") if (x + y) % 32 else QColor("#E8D3A5")
                p.fillRect(x, y, 16, 8, col)
                col2 = QColor("#E8D3A5") if (x + y) % 32 else QColor("#C2A46B")
                p.fillRect(x, y + 8, 16, 8, col2)
        p.end()

    elif norm_name == "信纸":
        p = QPainter(img)
        p.fillRect(0, 0, s, s, QColor("#FFFFF4"))
        p.setPen(QPen(QColor("#B9D3EE"), 1))
        for y in range(8, s, 16):
            p.drawLine(0, y, s, y)
        p.end()

    else:  # 布料 or default
        fill_noise("#B04A5A", 30)
        p = QPainter(img)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        for i in range(0, s, 4):
            p.drawLine(i, 0, i, s)
            p.drawLine(0, i, s, i)
        p.end()

    pix = QPixmap.fromImage(img)
    _TEXTURE_CACHE[norm_name] = pix
    return pix


def linear_gradient_line(rect: QRectF, angle: float) -> tuple[QPointF, QPointF]:
    """Start and end of a DrawingML ``a:lin`` gradient across ``rect``.

    ``angle`` is in degrees clockwise from the +x axis, as ``a:lin/@ang``
    stores it: 0 runs left to right, 90 top to bottom, 180 right to left. The
    line passes through the centre and is just long enough for the first and
    last stops to touch opposite corners.
    """
    rad = math.radians(angle % 360.0)
    dx, dy = math.cos(rad), math.sin(rad)
    half = (abs(rect.width() * dx) + abs(rect.height() * dy)) / 2.0
    c = rect.center()
    return (
        QPointF(c.x() - dx * half, c.y() - dy * half),
        QPointF(c.x() + dx * half, c.y() + dy * half),
    )


def fill_gradient(
    rect: QRectF,
    fill: Fill,
    design: DesignTemplate | None = None,
    clr_map_ovr: dict[str, str] | None = None,
) -> QLinearGradient | QRadialGradient:
    """The gradient of ``fill`` (type "grad") laid over ``rect``."""
    stops = sorted(fill.stops, key=lambda s: s.get("p", 0.0))
    if len(stops) < 2:
        stops = [{"p": 0.0, "c": "#FFFFFF", "a": 1.0}, {"p": 1.0, "c": "#3366CC", "a": 1.0}]

    # Radial / Rect / Shape Gradient
    if fill.path in ("circle", "rect", "shape"):
        ftr = getattr(fill, "fill_to_rect", None)
        if ftr is not None:
            left, top, right, bottom = ftr
            fx = (left + (1.0 - right)) * 0.5
            fy = (top + (1.0 - bottom)) * 0.5
            center = QPointF(rect.left() + rect.width() * fx, rect.top() + rect.height() * fy)
            corners = (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight())
            radius = max(
                1.0,
                max(math.hypot(pt.x() - center.x(), pt.y() - center.y()) for pt in corners),
            )
        elif fill.path == "rect":
            center = rect.topLeft()
            radius = math.hypot(rect.width(), rect.height())
        else:
            center = rect.center()
            radius = max(rect.width(), rect.height()) / 1.414
        gradient: QLinearGradient | QRadialGradient = QRadialGradient(center, radius)
    # Linear Gradient
    else:
        p1, p2 = linear_gradient_line(rect, float(fill.angle))
        gradient = QLinearGradient(p1, p2)

    for s in stops:
        pos = max(0.0, min(1.0, float(s.get("p", 0.0))))
        scol = resolve_fill_color(s.get("c"), design, "#FFFFFF", clr_map_ovr)
        salpha = max(0.0, min(1.0, float(s.get("a", 1.0))))
        scol.setAlphaF(salpha)
        gradient.setColorAt(pos, scol)
    return gradient


def paint_fill_rect(
    painter: QPainter,
    rect: QRectF,
    fill: Fill | None,
    design: DesignTemplate | None = None,
    clr_map_ovr: dict[str, str] | None = None,
) -> None:
    """Render any fill type (solid, grad, patt, img) onto a target rectangle using QPainter."""
    if rect.width() <= 0 or rect.height() <= 0:
        return

    # 1. Fallback or None Fill -> inherit from design or pure white
    if fill is None or fill.type == "none":
        if design and hasattr(design, "bg") and design.bg and design.bg.type != "none":
            paint_fill_rect(painter, rect, design.bg, design=design, clr_map_ovr=clr_map_ovr)
        else:
            default_color = (
                design.colors.lt1 if (design and hasattr(design, "colors")) else "#FFFFFF"
            )
            painter.fillRect(rect, QColor(default_color))
        return

    # 2. Solid Fill
    if fill.type == "solid":
        col = resolve_fill_color(fill.color, design, "#FFFFFF", clr_map_ovr)
        alpha = max(0.0, min(1.0, float(getattr(fill, "alpha", 1.0))))
        col.setAlphaF(alpha)
        painter.fillRect(rect, col)
        return

    # 3. Gradient Fill
    if fill.type == "grad":
        painter.fillRect(rect, QBrush(fill_gradient(rect, fill, design, clr_map_ovr)))
        return

    # 4. Pattern Fill
    if fill.type == "patt":
        prst = fill.pattern or "pct50"
        fg_col = resolve_fill_color(fill.fg or "#000000", design, "#000000", clr_map_ovr)
        bg_col = resolve_fill_color(fill.bg or "#FFFFFF", design, "#FFFFFF", clr_map_ovr)
        bg_alpha = max(0.0, min(1.0, float(getattr(fill, "bg_alpha", 1.0))))
        bg_col.setAlphaF(bg_alpha)
        brush = create_pattern_brush(prst, fg_col, bg_col)
        painter.fillRect(rect, brush)
        return

    # 5. Image or Procedural Texture Fill
    if fill.type == "img":
        if fill.alpha < 1.0:
            painter.save()
            painter.setOpacity(painter.opacity() * max(0.0, fill.alpha))
            paint_fill_rect(
                painter, rect, dataclasses.replace(fill, alpha=1.0), design, clr_map_ovr
            )
            painter.restore()
            return
        ftr = getattr(fill, "fill_to_rect", None)
        if ftr is not None and not getattr(fill, "tile", False):
            # a:stretch/a:fillRect: the picture fills the box inset by these fractions
            # (negative ones push it past the box, which then crops it).
            stretched = rect.adjusted(
                ftr[0] * rect.width(),
                ftr[1] * rect.height(),
                -ftr[2] * rect.width(),
                -ftr[3] * rect.height(),
            )
            if stretched.width() > 0 and stretched.height() > 0:
                painter.save()
                painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
                paint_fill_rect(
                    painter,
                    stretched,
                    dataclasses.replace(fill, fill_to_rect=None),
                    design,
                    clr_map_ovr,
                )
                painter.restore()
            return
        target_sz = rect.size().toSize()
        target_rect = rect.toRect()
        if target_sz.width() <= 0 or target_sz.height() <= 0:
            return

        img_key = getattr(fill, "image_path", "") or getattr(fill, "pattern", "")
        tile_mode = getattr(fill, "tile", False)

        # A: Check procedural texture names first
        norm_key = TEXTURE_KEY_MAP.get(img_key, img_key)
        if norm_key in TEXTURE_NAMES:
            tex_pix = get_procedural_texture(norm_key)
            if tex_pix.isNull():
                return
            if tile_mode:
                painter.drawTiledPixmap(target_rect, tex_pix)
            else:
                painter.drawPixmap(
                    target_rect,
                    tex_pix.scaled(
                        target_sz,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ),
                )
            return

        # B: Embedded media bytes (e.g. PPTX slide/layout/master blipFill)
        raw_bytes = getattr(fill, "image_bytes", None)
        if raw_bytes:
            decoded = decoded_picture(raw_bytes)
            if decoded is not None:
                _paint_picture(painter, rect, *decoded, fill)
                return

        # C: Check local file path on disk
        if img_key and os.path.exists(img_key):
            qimg = QImage(img_key)
            if not qimg.isNull():
                _paint_picture(painter, rect, QPixmap.fromImage(qimg), natural_size_pt(qimg), fill)
                return

        # Fallback for missing image
        painter.fillRect(rect, QColor("#E0E0E0"))
        return

    # Default fallback
    painter.fillRect(rect, QColor("#FFFFFF"))
