# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Painting helpers for imported DrawingML floating objects on the worksheet.

Covers preset/custom geometry, linear/radial/path gradients, 54 ECMA-376 patterns,
blip fills, compound/dashed/capped lines, line ends, shadows/glows, group
children and aspect-locked pictures.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
)

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.dml_painter import (
    build_dml_pen,
    build_gradient_brush,
    dml_color,
    paint_dml_arrow_heads,
    paint_dml_fill,
    stroke_dml_path,
)
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.text_painter import paint_outer_effects, paint_text_path
from atboffice.modules.presentation.views.geometry_helper import (
    create_shape_path,
    flip_transform,
)
from atboffice.modules.spreadsheet.dialogs.pattern_defs import create_pattern_brush

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.views.object_layer import FloatingObject


def child_rect(parent: QRect, frac: tuple[float, float, float, float] | None) -> QRect:
    """Map a group child's fractional frame into its parent's rectangle."""
    if frac is None:
        return QRect(parent)
    fx, fy, fw, fh = frac
    return QRect(
        round(parent.x() + fx * parent.width()),
        round(parent.y() + fy * parent.height()),
        max(1, round(fw * parent.width())),
        max(1, round(fh * parent.height())),
    )


def _color(hex_color: str, alpha: float) -> QColor:
    return dml_color(hex_color, alpha)


def _obj_to_dml_fill(obj: FloatingObject) -> DmlFill:
    return DmlFill(
        kind=getattr(obj, "fill_type", "solid") or "solid",
        color=getattr(obj, "fill_color", "#4F81BD") or "#4F81BD",
        alpha=float(getattr(obj, "fill_alpha", 1.0)),
        stops=list(getattr(obj, "gradient_stops", None) or []),
        angle=float(getattr(obj, "gradient_angle", 0.0)),
        grad_type=getattr(obj, "gradient_type", "lin") or "lin",
        fill_to_rect=getattr(obj, "gradient_fill_to_rect", None),
        pattern=getattr(obj, "pattern", "") or "",
        bg_color=getattr(obj, "pattern_bg", "#FFFFFF") or "#FFFFFF",
        bg_alpha=float(getattr(obj, "pattern_bg_alpha", 1.0)),
        image_bytes=getattr(obj, "image_data", None),
        blip_tile=bool(getattr(obj, "blip_tile", False)),
    )


def fill_brush(obj: FloatingObject, rect: QRectF) -> QBrush:
    """Build the brush for an object's fill inside ``rect``."""
    if obj.fill_type == "none":
        return QBrush(Qt.BrushStyle.NoBrush)
    if obj.fill_type == "gradient" and obj.gradient_stops:
        return build_gradient_brush(
            obj.gradient_stops,
            rect,
            angle=obj.gradient_angle,
            grad_type=getattr(obj, "gradient_type", "lin") or "lin",
            fill_to_rect=getattr(obj, "gradient_fill_to_rect", None),
        )
    if obj.fill_type == "pattern":
        fg = _color(obj.fill_color, obj.fill_alpha)
        bg = _color(obj.pattern_bg, getattr(obj, "pattern_bg_alpha", 1.0))
        return create_pattern_brush(obj.pattern or "pct50", fg, bg)
    return QBrush(_color(obj.fill_color, obj.fill_alpha))


def shape_path(obj: FloatingObject, rect: QRect) -> QPainterPath:
    """Return the object's outline path in widget coordinates."""
    w, h = float(max(1, rect.width())), float(max(1, rect.height()))
    path = create_shape_path(obj.geometry, w, h, obj.geometry_adj, obj.custom_path)
    if obj.flip_h or obj.flip_v:
        path = flip_transform(w, h, obj.flip_h, obj.flip_v).map(path)
    return path.translated(float(rect.x()), float(rect.y()))


def group_outline(group: FloatingObject, rect: QRect) -> QPainterPath:
    """The union of the outlines of a group's visible members, for its own effects."""
    out = QPainterPath()
    out.setFillRule(Qt.FillRule.WindingFill)
    for sub in getattr(group, "children", None) or ():
        sub_rect = child_rect(rect, sub.group_frac)
        if sub.kind in ("group", "diagram"):
            out = out.united(group_outline(sub, sub_rect))
            continue
        filled = getattr(sub, "fill_type", "none") not in ("none", None)
        if not filled and not sub.line_visible and sub.kind != "image":
            continue
        if sub.geometry and sub.kind != "chart":
            out = out.united(shape_path(sub, sub_rect))
        else:
            piece = QPainterPath()
            piece.addRect(QRectF(sub_rect))
            out = out.united(piece)
    return out


def object_pen(obj: FloatingObject) -> QPen:
    """The pen for the object's outline: colour, weight, dashes, cap and join."""
    if not obj.line_visible:
        return QPen(Qt.PenStyle.NoPen)
    return build_dml_pen(
        _color(obj.line_color, getattr(obj, "line_alpha", 1.0)),
        max(0.5, obj.line_width),
        dash=getattr(obj, "line_dash", "solid") or "solid",
        custom_dash=getattr(obj, "line_custom_dash", None),
        cap=getattr(obj, "line_cap", "flat") or "flat",
        join=getattr(obj, "line_join", "miter") or "miter",
    )


def simple_path(obj: FloatingObject, rect: QRect) -> QPainterPath | None:
    """The outline of a shape drawn here, which has a kind but no preset geometry yet."""
    path = QPainterPath()
    box = QRectF(rect)
    if obj.kind in ("rect", "textbox"):
        path.addRect(box)
    elif obj.kind == "roundRect":
        path.addRoundedRect(box, 8.0, 8.0)
    elif obj.kind == "oval":
        path.addEllipse(box)
    elif obj.kind in ("line", "arrow"):
        # Flips choose which corners the line joins.
        x1, x2 = (box.right(), box.left()) if obj.flip_h else (box.left(), box.right())
        y1, y2 = (box.bottom(), box.top()) if obj.flip_v else (box.top(), box.bottom())
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
    else:
        return None
    return path


def paint_geometry(painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
    """Paint a preset or custom geometry shape with its fill, outline, effects and line ends."""
    path = shape_path(obj, rect)
    is_open = obj.geometry in OPEN_GEOMETRIES or obj.kind == "line"
    painter.save()

    pen = object_pen(obj)

    paint_outer_effects(
        painter, obj, path, is_open=is_open, pen_width=pen.widthF() if obj.line_visible else 1.0
    )

    if not is_open:
        paint_dml_fill(painter, path, QRectF(rect), _obj_to_dml_fill(obj))

    if obj.line_visible:
        stroke_dml_path(painter, path, pen, cmpd=getattr(obj, "line_cmpd", "sng") or "sng")
        head = getattr(obj, "head_end_spec", None) or (
            {"type": obj.head_end, "w": "med", "len": "med"} if obj.head_end else None
        )
        tail = getattr(obj, "tail_end_spec", None) or (
            {"type": obj.tail_end, "w": "med", "len": "med"} if obj.tail_end else None
        )
        paint_dml_arrow_heads(painter, path, pen, head, tail)

    painter.restore()


def paint_image(painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
    """Paint a picture over its whole frame; undecodable ones get a placeholder.

    "Lock aspect ratio" only limits resizing: a frame of other proportions stretches the
    picture, as in Excel (issue #848).

    WMF and EMF clip art, which Qt cannot load, is played through the metafile renderer.
    """
    from atboffice.modules.presentation.views.picture_painter import (
        decode_picture_bytes,
        picture_target_rect,
    )

    img = decode_picture_bytes(bytes(obj.image_data)) if obj.image_data else None
    if img is not None:
        outline = QPainterPath()
        outline.addRect(QRectF(rect))
        paint_outer_effects(painter, obj, outline)
        if obj.flip_h or obj.flip_v:
            img = img.mirrored(obj.flip_h, obj.flip_v)
        if (crop := obj.source_crop) is not None:
            left, top, right, bottom = crop
            if obj.flip_h:
                left, right = right, left
            if obj.flip_v:
                top, bottom = bottom, top
            sides = {"l": left, "t": top, "r": right, "b": bottom}
            whole = picture_target_rect(sides, rect.width(), rect.height())
            painter.save()
            painter.setClipRect(QRectF(rect), Qt.ClipOperation.IntersectClip)
            painter.drawImage(whole.translated(rect.x(), rect.y()), img)
            painter.restore()
        else:
            painter.drawImage(QRectF(rect), img)
        if obj.line_visible:
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)  # the picture border, with the pen already set
            painter.restore()
        return
    # Undecodable picture: neutral frame instead of a shape-colored box.
    painter.save()
    painter.setBrush(QBrush(QColor(242, 242, 242)))
    painter.setPen(QPen(QColor(166, 166, 166), 1, Qt.PenStyle.DashLine))
    painter.drawRect(rect)
    painter.restore()


# Windows' classic control colours, which Excel uses for worksheet form controls.
_CONTROL_FACE = QColor(240, 240, 240)
_CONTROL_LIGHT = QColor(255, 255, 255)
_CONTROL_SHADOW = QColor(160, 160, 160)
_CONTROL_DARK = QColor(105, 105, 105)
_CONTROL_TEXT = QColor(0, 0, 0)
_CONTROL_BOX = 13  # px, the check box / option button glyph
_CAPTION_ACROSS = {
    "center": Qt.AlignmentFlag.AlignHCenter,
    "right": Qt.AlignmentFlag.AlignRight,
}
_CAPTION_DOWN = {"top": Qt.AlignmentFlag.AlignTop, "bottom": Qt.AlignmentFlag.AlignBottom}


def _raised(painter: QPainter, r: QRect, sunken: bool = False) -> None:
    """A Windows 3D control frame on a face-coloured fill."""
    painter.fillRect(r, _CONTROL_FACE)
    top_left, bottom_right = (
        (_CONTROL_DARK, _CONTROL_LIGHT) if sunken else (_CONTROL_LIGHT, _CONTROL_DARK)
    )
    painter.setPen(QPen(top_left, 1))
    painter.drawLine(r.topLeft(), r.topRight())
    painter.drawLine(r.topLeft(), r.bottomLeft())
    painter.setPen(QPen(bottom_right, 1))
    painter.drawLine(r.bottomLeft(), r.bottomRight())
    painter.drawLine(r.topRight(), r.bottomRight())
    painter.setPen(QPen(_CONTROL_SHADOW, 1))
    inner = r.adjusted(1, 1, -1, -1)
    if sunken:
        painter.drawLine(inner.topLeft(), inner.topRight())
        painter.drawLine(inner.topLeft(), inner.bottomLeft())
    else:
        painter.drawLine(inner.bottomLeft(), inner.bottomRight())
        painter.drawLine(inner.topRight(), inner.bottomRight())


def _field(painter: QPainter, r: QRect) -> None:
    """A white edit field with a sunken border (list box, text box, combo box)."""
    painter.fillRect(r, _CONTROL_LIGHT)
    painter.setPen(QPen(_CONTROL_SHADOW, 1))
    painter.drawLine(r.topLeft(), r.topRight())
    painter.drawLine(r.topLeft(), r.bottomLeft())
    painter.setPen(QPen(_CONTROL_LIGHT, 1))
    painter.drawLine(r.bottomLeft(), r.bottomRight())
    painter.drawLine(r.topRight(), r.bottomRight())
    painter.setPen(QPen(_CONTROL_DARK, 1))
    inner = r.adjusted(1, 1, -1, -1)
    painter.drawLine(inner.topLeft(), inner.topRight())
    painter.drawLine(inner.topLeft(), inner.bottomLeft())


def _arrow(painter: QPainter, r: QRect, direction: str) -> None:
    """A small filled arrow glyph centred in ``r`` (``up``/``down``/``left``/``right``)."""
    cx, cy = r.center().x() + 0.5, r.center().y() + 0.5
    size = max(2.0, min(r.width(), r.height()) / 5)
    path = QPainterPath()
    if direction == "down":
        path.moveTo(cx - size, cy - size / 2)
        path.lineTo(cx + size, cy - size / 2)
        path.lineTo(cx, cy + size / 2)
    elif direction == "up":
        path.moveTo(cx - size, cy + size / 2)
        path.lineTo(cx + size, cy + size / 2)
        path.lineTo(cx, cy - size / 2)
    elif direction == "left":
        path.moveTo(cx + size / 2, cy - size)
        path.lineTo(cx + size / 2, cy + size)
        path.lineTo(cx - size / 2, cy)
    else:
        path.moveTo(cx - size / 2, cy - size)
        path.lineTo(cx - size / 2, cy + size)
        path.lineTo(cx + size / 2, cy)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(_CONTROL_TEXT))
    painter.drawPath(path)


_ACTIVEX_EXTRA_KINDS = frozenset(
    {
        "formListBox",
        "formTextBox",
        "formComboBox",
        "formScrollBar",
        "formSpin",
        "formSlider",
        "formImage",
        "formToggle",
    }
)


def _paint_activex_extra(painter: QPainter, kind: str, rect: QRect, obj: FloatingObject) -> bool:
    """ActiveX controls with no Form Control twin. False when ``kind`` is not one."""
    if kind not in _ACTIVEX_EXTRA_KINDS:
        return False
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    if kind in ("formListBox", "formTextBox"):
        _field(painter, rect)
        return True
    if kind == "formComboBox":
        # The text field fills the frame; the drop button runs down its right edge.
        _field(painter, rect)
        btn_w = min(17, rect.width() // 2)
        btn = QRect(rect.right() - btn_w - 1, rect.top() + 2, btn_w, rect.height() - 4)
        _raised(painter, btn)
        _arrow(painter, btn, "down")
        return True
    if kind in ("formScrollBar", "formSpin"):
        vertical = rect.height() >= rect.width()
        if kind == "formScrollBar":
            painter.fillRect(rect, QColor(230, 230, 230))
        if vertical:
            side = min(17, rect.width()) if kind == "formScrollBar" else rect.height() // 2
            first = QRect(rect.left(), rect.top(), rect.width(), min(side, rect.height() // 2))
            second = QRect(
                rect.left(), rect.bottom() - first.height() + 1, rect.width(), first.height()
            )
            dirs = ("up", "down")
        else:
            side = min(17, rect.height()) if kind == "formScrollBar" else rect.width() // 2
            first = QRect(rect.left(), rect.top(), min(side, rect.width() // 2), rect.height())
            second = QRect(
                rect.right() - first.width() + 1, rect.top(), first.width(), rect.height()
            )
            dirs = ("left", "right")
        for btn, direction in zip((first, second), dirs, strict=True):
            _raised(painter, btn)
            _arrow(painter, btn, direction)
        return True
    if kind == "formSlider":
        cy = rect.top() + rect.height() // 3
        left, right = rect.left() + 6, rect.right() - 6
        _field(painter, QRect(left, cy - 2, max(4, right - left), 4))
        painter.setPen(QPen(_CONTROL_TEXT, 1))
        ticks = 10
        for i in range(ticks + 1):
            x = left + round((right - left) * i / ticks)
            painter.drawLine(x, rect.bottom() - 5, x, rect.bottom() - 2)
        thumb = QRect(left - 5, cy - 8, 10, 16)
        _raised(painter, thumb)
        return True
    if kind == "formImage":
        painter.fillRect(rect, _CONTROL_FACE)
        painter.setPen(QPen(_CONTROL_SHADOW, 1))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        return True
    if kind == "formToggle":
        _raised(painter, rect, sunken=bool(obj.checked))
        painter.setPen(QPen(_CONTROL_TEXT))
        painter.drawText(
            rect.adjusted(3, 3, -3, -3),
            int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
            obj.text,
        )
        return True
    return False


def paint_form_control(painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
    """A worksheet form control (#637): push button, check box, option button,
    label or group box, drawn as Excel draws them."""
    from PySide6.QtGui import QFont

    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = QFont(obj.font_family or "Calibri")
        font.setPixelSize(max(8, round(obj.font_size * 4 / 3)))
        font.setBold(obj.text_bold)
        font.setItalic(obj.text_italic)
        font.setUnderline(obj.text_underline)
        font.setStrikeOut(obj.text_strike)
        painter.setFont(font)
        caption_pen = QPen(QColor(obj.text_color or _CONTROL_TEXT))
        one_line = int(Qt.TextFlag.TextSingleLine)
        kind = obj.kind
        if _paint_activex_extra(painter, kind, rect, obj):
            return
        if kind == "formButton":
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.fillRect(rect, _CONTROL_FACE)
            r = rect
            painter.setPen(QPen(_CONTROL_LIGHT, 1))
            painter.drawLine(r.topLeft(), r.topRight())
            painter.drawLine(r.topLeft(), r.bottomLeft())
            painter.setPen(QPen(_CONTROL_DARK, 1))
            painter.drawLine(r.bottomLeft(), r.bottomRight())
            painter.drawLine(r.topRight(), r.bottomRight())
            painter.setPen(QPen(_CONTROL_SHADOW, 1))
            inner = r.adjusted(1, 1, -1, -1)
            painter.drawLine(inner.bottomLeft(), inner.bottomRight())
            painter.drawLine(inner.topRight(), inner.bottomRight())
            painter.setPen(caption_pen)
            painter.drawText(
                rect.adjusted(3, 3, -3, -3),
                int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
                obj.text,
            )
            return
        if kind == "formGroup":
            painter.setPen(QPen(_CONTROL_SHADOW, 1))
            fm_h = painter.fontMetrics().height()
            painter.drawRect(rect.adjusted(0, fm_h // 2, -1, -1))
            if obj.text:
                w = painter.fontMetrics().horizontalAdvance(obj.text) + 4
                title = QRect(rect.left() + 6, rect.top(), w, fm_h)
                painter.fillRect(title, _CONTROL_LIGHT)
                painter.setPen(caption_pen)
                painter.drawText(title, int(Qt.AlignmentFlag.AlignCenter) | one_line, obj.text)
            return
        text_rect = rect.adjusted(2, 0, 0, 0)
        place = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        layout = int(Qt.TextFlag.TextWordWrap)
        if kind in ("formCheckbox", "formRadio"):
            if obj.fill_type == "solid":
                painter.fillRect(rect, QColor(obj.fill_color))
            box = QRectF(
                rect.left() + 2.5,
                rect.center().y() - _CONTROL_BOX / 2 + 0.5,
                _CONTROL_BOX - 1,
                _CONTROL_BOX - 1,
            )
            painter.setPen(QPen(_CONTROL_DARK, 1))
            painter.setBrush(QBrush(_CONTROL_LIGHT))
            if kind == "formCheckbox":
                painter.drawRect(box)
                if obj.checked:
                    pen = QPen(_CONTROL_TEXT, 2)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                    if obj.checked == 2:  # mixed
                        painter.fillRect(box.adjusted(3, 3, -3, -3), _CONTROL_SHADOW)
                    else:
                        x, y, w, h = box.x(), box.y(), box.width(), box.height()
                        path = QPainterPath()
                        path.moveTo(x + w * 0.22, y + h * 0.52)
                        path.lineTo(x + w * 0.42, y + h * 0.72)
                        path.lineTo(x + w * 0.78, y + h * 0.28)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPath(path)
            else:
                painter.drawEllipse(box)
                if obj.checked:
                    painter.setBrush(QBrush(_CONTROL_TEXT))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(box.center(), 2.5, 2.5)
            text_rect = rect.adjusted(_CONTROL_BOX + 6, 0, 0, 0)
            place = _CAPTION_ACROSS.get(obj.text_align, Qt.AlignmentFlag.AlignLeft)
            place |= _CAPTION_DOWN.get(obj.text_valign, Qt.AlignmentFlag.AlignVCenter)
            if obj.text_align == "right":
                text_rect.adjust(0, 0, -2, 0)
            elif obj.text_align == "center":
                # Excel centres in the whole control; a long caption stays clear of the box.
                middle = text_rect.adjusted(0, 0, -(_CONTROL_BOX + 6), 0)
                wide = max(map(painter.fontMetrics().horizontalAdvance, obj.text.split("\n")))
                if wide <= middle.width():
                    text_rect = middle
            line_h = painter.fontMetrics().height()
            if rect.height() < 2 * line_h:  # room for one line, which is shown whole (#1195)
                layout = one_line
                spare = max(0, line_h - rect.height() + 1) // 2
                text_rect = text_rect.adjusted(0, -spare, 0, spare)
        if obj.text:
            painter.setPen(caption_pen)
            painter.drawText(
                text_rect,
                int(place) | layout,
                obj.text,
            )
    finally:
        painter.restore()


# Excel 2010's default slicer style (SlicerStyleLight1).
_SLICER_BORDER = QColor(191, 191, 191)
_SLICER_BG = QColor(255, 255, 255)
_SLICER_TEXT = QColor(0, 0, 0)
_SLICER_ON_FILL = QColor(197, 217, 241)
_SLICER_ON_LINE = QColor(149, 179, 215)
_SLICER_OFF_LINE = QColor(217, 217, 217)
_SLICER_HEADER = 25  # px, caption band
_SLICER_PAD = 5  # px, inset of the buttons from the frame
_SLICER_GAP = 3  # px, between buttons


def slicer_button_rects(obj: FloatingObject, rect: QRect) -> list[QRect]:
    """Where each of a slicer's buttons is drawn, row by row across its columns."""
    info = obj.slicer
    if info is None or not info.items:
        return []
    cols = max(1, int(info.columns))
    top = rect.top() + (_SLICER_HEADER if info.show_caption else 0) + _SLICER_PAD
    inner_w = rect.width() - 2 * _SLICER_PAD - (cols - 1) * _SLICER_GAP
    col_w = max(1, inner_w // cols)
    out: list[QRect] = []
    for i in range(len(info.items)):
        row, col = divmod(i, cols)
        x = rect.left() + _SLICER_PAD + col * (col_w + _SLICER_GAP)
        y = top + row * (info.row_height + _SLICER_GAP)
        out.append(QRect(x, y, col_w, info.row_height))
    return out


def paint_slicer(painter: QPainter, obj: FloatingObject, rect: QRect) -> None:
    """An Excel 2010 slicer: framed caption over one button per item, the selected
    items shaded; buttons that do not fit are cut off at the frame as in Excel."""
    from PySide6.QtGui import QFont

    info = obj.slicer
    colors = info.colors if info is not None else {}

    def color(role: str, default: QColor) -> QColor:
        return QColor(colors[role]) if role in colors else default

    painter.save()
    try:
        painter.setPen(QPen(color("border", _SLICER_BORDER), 1))
        background = color("background", _SLICER_BG)
        painter.setBrush(QBrush(background))
        painter.drawRect(rect)
        painter.setClipRect(rect.adjusted(1, 1, 0, 0), Qt.ClipOperation.IntersectClip)
        font = QFont(obj.font_family or "Calibri")
        font.setPixelSize(max(8, round(obj.font_size * 4 / 3)))
        painter.setFont(font)
        if info is not None and info.show_caption:
            icon = 16 if info.filtered else 0
            band = QRect(rect.left() + 8, rect.top(), rect.width() - 16 - icon, _SLICER_HEADER)
            if "header_fill" in colors:
                painter.fillRect(
                    QRect(rect.left() + 1, rect.top() + 1, rect.width() - 1, _SLICER_HEADER),
                    color("header_fill", background),
                )
            if "header_line" in colors:
                painter.setPen(QPen(color("header_line", _SLICER_BORDER), 1))
                y = rect.top() + _SLICER_HEADER
                painter.drawLine(band.left(), y, rect.right() - 8, y)
            painter.setPen(color("header_text", color("off_text", _SLICER_TEXT)))
            caption = painter.fontMetrics().elidedText(
                info.caption, Qt.TextElideMode.ElideRight, band.width()
            )
            painter.drawText(band, int(Qt.AlignmentFlag.AlignVCenter), caption)
            if icon:
                _paint_clear_filter_icon(
                    painter, QRect(rect.right() - 6 - icon, rect.top() + 5, icon, icon)
                )
        items = info.items if info is not None else []
        for (label, selected), btn in zip(items, slicer_button_rects(obj, rect), strict=False):
            if selected:
                line, fill = color("on_line", _SLICER_ON_LINE), color("on_fill", _SLICER_ON_FILL)
                text_color = color("on_text", _SLICER_TEXT)
            else:
                line, fill = color("off_line", _SLICER_OFF_LINE), color("off_fill", background)
                text_color = color("off_text", _SLICER_TEXT)
            painter.setPen(QPen(line, 1))
            painter.setBrush(QBrush(fill))
            painter.drawRect(btn)
            text_rect = btn.adjusted(6, 0, -6, 0)
            painter.setPen(text_color)
            text = painter.fontMetrics().elidedText(
                label, Qt.TextElideMode.ElideRight, text_rect.width()
            )
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignVCenter), text)
    finally:
        painter.restore()


def _paint_clear_filter_icon(painter: QPainter, box: QRect) -> None:
    """Excel's Clear Filter button: a funnel crossed by a small red x."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF

    x, y, w, h = box.left(), box.top(), box.width(), box.height()
    funnel = QPolygonF(
        [
            QPointF(x + 1, y + 2),
            QPointF(x + w * 0.7, y + 2),
            QPointF(x + w * 0.45, y + h * 0.5),
            QPointF(x + w * 0.45, y + h - 2),
            QPointF(x + w * 0.3, y + h - 4),
            QPointF(x + w * 0.3, y + h * 0.5),
        ]
    )
    painter.setPen(QPen(QColor(89, 89, 89), 1))
    painter.setBrush(QBrush(QColor(242, 242, 242)))
    painter.drawPolygon(funnel)
    painter.setPen(QPen(QColor(192, 0, 0), 2))
    cx, cy = x + w * 0.72, y + h * 0.68
    painter.drawLine(QPointF(cx - 3, cy - 3), QPointF(cx + 3, cy + 3))
    painter.drawLine(QPointF(cx - 3, cy + 3), QPointF(cx + 3, cy - 3))


def wordart_text_path(
    text: str, font: QFont, rect: QRectF, flags: int
) -> tuple[QPainterPath, float]:
    """The outline of ``text`` laid out in ``rect`` as ``drawText(rect, flags)`` would, and
    the baseline of its last line."""
    from PySide6.QtGui import QTextLayout, QTextOption

    path = QPainterPath()
    fm = QFontMetricsF(font)
    wrap = bool(flags & int(Qt.TextFlag.TextWordWrap))
    lines: list[tuple[str, float]] = []
    for para in text.split("\n"):
        layout = QTextLayout(para, font)
        opt = QTextOption()
        opt.setWrapMode(
            QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
            if wrap
            else QTextOption.WrapMode.NoWrap
        )
        layout.setTextOption(opt)
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(rect.width() if wrap else 1e6)
            piece = para[line.textStart() : line.textStart() + line.textLength()]
            lines.append((piece.rstrip(), line.naturalTextWidth()))
        layout.endLayout()
        if not para:
            lines.append(("", 0.0))
    height = fm.height() * len(lines)
    if flags & int(Qt.AlignmentFlag.AlignVCenter):
        y = rect.top() + (rect.height() - height) / 2.0
    elif flags & int(Qt.AlignmentFlag.AlignBottom):
        y = rect.bottom() - height
    else:
        y = rect.top()
    for piece, _natural in lines:
        width = fm.horizontalAdvance(piece)
        if flags & int(Qt.AlignmentFlag.AlignHCenter):
            x = rect.left() + (rect.width() - width) / 2.0
        elif flags & int(Qt.AlignmentFlag.AlignRight):
            x = rect.right() - width
        else:
            x = rect.left()
        if piece:
            path.addText(QPointF(x, y + fm.ascent()), font, piece)
        y += fm.height()
    return path, y - fm.descent()


def paint_wordart_text(
    painter: QPainter, obj: FloatingObject, rect: QRectF, font: QFont, flags: int
) -> None:
    """Shape text with WordArt styling (#772): its shadow or glow, then its gradient,
    picture or solid fill, then its outline."""
    path, baseline = wordart_text_path(obj.text, font, rect, flags)
    paint_text_path(painter, path, obj.text_effects or {}, obj.text_color, baseline)
