# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Layout Options button beside a selected picture or shape (#839).

One click on it lists the wrapping modes, so a picture that sits in the text can be
made to float (and then be dragged anywhere) without looking for the command.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QActionGroup, QColor, QPainter
from PySide6.QtWidgets import QMenu, QToolTip

from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import package_available
from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.views import float_edit
from atboffice.ui.icons import get_office_icon
from atboffice.ui.styles.luna_2003 import theme_tokens

_SIZE = 22.0
_GAP = 10.0  # clear of the sizing handles
_ICON = 16

WRAP_CHOICES: tuple[tuple[WrapMode, str], ...] = (
    (WrapMode.INLINE, "嵌入型"),
    (WrapMode.SQUARE, "四周型"),
    (WrapMode.TIGHT, "紧密型"),
    (WrapMode.THROUGH, "穿越型"),
    (WrapMode.TOP_BOTTOM, "上下型"),
    (WrapMode.BEHIND, "衬于文字下方"),
    (WrapMode.IN_FRONT, "浮于文字上方"),
)


def badge_rect(canvas: Any) -> QRectF | None:
    """The button in viewport pixels, or None while there is nothing to offer it for."""
    if canvas._float_drag is not None or canvas.crop_mode or getattr(canvas, "_printing", False):
        return None
    if canvas.wrap_points_mode:
        return None
    boxes = canvas._selected_boxes()
    if len(boxes) != 1:
        return None
    page_idx, fb = boxes[0]
    page = canvas.page_rect_canvas(page_idx)
    left = page.left() - canvas.horizontalScrollBar().value()
    top = page.top() - canvas.verticalScrollBar().value()
    (x, y, w, h), angle = float_edit.selection_frame(fb)
    if angle:  # beside the turned object, not its unrotated frame
        from atboffice.modules.writer.layout.wrap import rotation_pad

        px, py = rotation_pad(w, h, angle)
        x, y, w, h = x - px, y - py, w + 2 * px, h + 2 * py
    box = QRectF(
        left + canvas.pt_to_px(x),
        top + canvas.pt_to_px(y),
        canvas.pt_to_px(w),
        canvas.pt_to_px(h),
    )
    view = QRectF(canvas.viewport().rect())
    if not box.intersects(view):
        return None
    bx = box.right() + _GAP
    if bx + _SIZE > view.right():
        bx = box.left() - _GAP - _SIZE
    if bx < view.left():  # no room on either side: inside the object's corner
        bx = min(box.right(), view.right()) - _GAP - _SIZE
    by = max(view.top() + 2.0, min(box.top(), view.bottom() - _SIZE - 2.0))
    return QRectF(bx, by, _SIZE, _SIZE)


def paint_badge(canvas: Any, painter: QPainter) -> None:
    rect = badge_rect(canvas)
    if rect is None:
        return
    tokens = theme_tokens()
    painter.save()
    painter.setPen(QColor(tokens.menu_border))
    painter.setBrush(QColor(tokens.menu_face))
    painter.drawRoundedRect(rect, 3.0, 3.0)
    pad = (_SIZE - _ICON) / 2.0
    get_office_icon("textWrap").paint(
        painter, rect.adjusted(pad, pad, -pad, -pad).toRect(), Qt.AlignmentFlag.AlignCenter
    )
    painter.restore()


def badge_at(canvas: Any, vp_pt: QPoint) -> bool:
    if canvas._float_sel is None:  # the usual case, on every mouse move
        return False
    rect = badge_rect(canvas)
    return rect is not None and rect.contains(QPointF(vp_pt))


def hover_badge(canvas: Any, vp_pt: QPoint) -> bool:
    """Pointer and tip over the button. True when the pointer is on it."""
    if not badge_at(canvas, vp_pt):
        return False
    canvas.viewport().setCursor(Qt.CursorShape.ArrowCursor)
    QToolTip.showText(canvas.viewport().mapToGlobal(vp_pt), safe_tr("布局选项"), canvas.viewport())
    return True


def build_menu(canvas: Any) -> QMenu:
    """The wrapping modes, with the selected object's own one checked, and its position."""
    from atboffice.modules.writer.views.canvas_object_commands import (
        format_object,
        moves_with_text,
        set_move_with_text,
        set_wrap_mode,
    )

    menu = QMenu(canvas)
    menu.setTitle(safe_tr("布局选项"))
    item = canvas.selected_float()
    fp = getattr(item, "float_pr", None)
    current = WrapMode.INLINE if fp is None else WrapMode(fp.wrap)
    if fp is not None and fp.behind:
        current = WrapMode.BEHIND
    group = QActionGroup(menu)
    for mode, label in WRAP_CHOICES:
        action = menu.addAction(safe_tr(label))
        action.setCheckable(True)
        action.setChecked(mode is current)
        action.setData(mode)
        group.addAction(action)
        if mode is not current:
            action.triggered.connect(lambda _=False, m=mode: set_wrap_mode(canvas, m))
        if mode is WrapMode.INLINE:
            menu.addSeparator()
    menu.addSeparator()
    moving = QActionGroup(menu)
    for label, on in (("随文字移动", True), ("在页面上的位置固定", False)):
        action = menu.addAction(safe_tr(label))
        action.setCheckable(True)
        action.setEnabled(fp is not None)
        action.setChecked(fp is not None and moves_with_text(item) == on)
        moving.addAction(action)
        action.triggered.connect(lambda _=False, v=on: set_move_with_text(canvas, v))
    menu.addSeparator()
    more = menu.addAction(safe_tr("查看更多..."))
    more.triggered.connect(lambda _=False: format_object(canvas, canvas.window()))
    more.setEnabled(package_available("atboffice.modules.writer.dialogs"))
    return menu


def press_badge(canvas: Any, vp_pt: QPoint) -> bool:
    """Open the menu when ``vp_pt`` is on the button."""
    if not badge_at(canvas, vp_pt):
        return False
    rect = badge_rect(canvas)
    assert rect is not None
    menu = build_menu(canvas)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    menu.popup(canvas.viewport().mapToGlobal(rect.bottomLeft().toPoint()))
    return True
