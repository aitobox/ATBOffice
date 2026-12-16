# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Classic Office 2003 Command Bar and custom dotted grip toolbar components."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QHoverEvent,
    QIcon,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QMenu, QStyle, QStyleOptionToolBar, QToolBar, QWidget

from atboffice.platform.cursors import handle_toolbar_hover_move
from atboffice.ui.components.toolbar_buttons import (
    OfficeDropDownButton,
    OfficeSplitButton,
)
from atboffice.ui.components.toolbar_overflow import ToolBarOverflowController
from atboffice.ui.styles.luna_2003 import (
    active_theme_and_style,
    format_mnemonic,
    theme_tokens,
)


class DottedGrip(QWidget):
    """Classic Office 2003 3D dotted grip handle with shadow and highlight dots."""

    def __init__(self, parent: QToolBar | None = None) -> None:
        super().__init__(parent)
        self.toolbar = parent
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedWidth(7)
        self.setMinimumHeight(24)

    def sizeHint(self) -> QSize:
        if self.toolbar and self.toolbar.orientation() == Qt.Orientation.Vertical:
            return QSize(24, 7)
        return QSize(7, 28)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        color, ui_style = active_theme_and_style(self)
        tok = theme_tokens(color)
        is_vertical = self.toolbar and self.toolbar.orientation() == Qt.Orientation.Vertical
        dot_color = QColor(tok.grip)
        hi_color = QColor(tok.grip_hi)
        if color == "apple" or ui_style in ("paper", "ribbon"):
            dot_color.setAlpha(150)

        rect = self.rect()

        if not is_vertical:
            # Horizontal toolbar: draw 2 vertical columns of dots
            x_start = rect.left() + 1
            y_start = rect.top() + (rect.height() - 16) // 2
            for col in range(2):
                x = x_start + col * 3
                for row in range(5):
                    y = y_start + row * 3
                    # Highlight offset by +1, +1
                    painter.fillRect(x + 1, y + 1, 1, 1, hi_color)
                    # Shadow dot
                    painter.fillRect(x, y, 1, 1, dot_color)
        else:
            # Vertical toolbar: draw 2 horizontal rows of dots
            x_start = rect.left() + (rect.width() - 16) // 2
            y_start = rect.top() + 1
            for row in range(2):
                y = y_start + row * 3
                for col in range(5):
                    x = x_start + col * 3
                    painter.fillRect(x + 1, y + 1, 1, 1, hi_color)
                    painter.fillRect(x, y, 1, 1, dot_color)

        painter.end()


class OfficeToolBarSeparator(QWidget):
    """Office 2003 classic double-line 3D separator or clean modern hairline."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(4)
        self.setMinimumHeight(24)

    def sizeHint(self) -> QSize:
        return QSize(4, 28)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        h = self.height()
        y1 = 4
        y2 = h - 5

        color, ui_style = active_theme_and_style(self)
        tok = theme_tokens(color)
        if color == "apple" or ui_style in ("paper", "ribbon"):
            painter.setPen(QColor(tok.tb_border))
            painter.drawLine(1, y1, 1, y2)
        else:
            painter.setPen(QColor(tok.tb_edge))
            painter.drawLine(1, y1, 1, y2)
            painter.setPen(QColor("#F1F9FF"))
            painter.drawLine(2, y1, 2, y2)
        painter.end()


class OfficeToolBar(QToolBar):
    """Office 2003 styled toolbar with custom dotted grip handle and mnemonic actions."""

    user_closed = Signal()

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        self.setObjectName(f"OfficeToolBar_{title}")
        self.setProperty("officeToolBar", True)
        self.setMovable(True)
        self.setFloatable(True)
        self.setIconSize(QSize(20, 20))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)

        # Dotted grip handle at the front
        self.grip_handle = DottedGrip(self)
        self._grip_action = self.addWidget(self.grip_handle)

        # Visible "Toolbar Options" chevron listing the items that do not fit (#671)
        self.overflow = ToolBarOverflowController(self, lambda: {self._grip_action})

        self.orientationChanged.connect(self._on_orientation_changed)

    def _on_orientation_changed(self, orientation: Qt.Orientation) -> None:
        if orientation == Qt.Orientation.Vertical:
            self.grip_handle.setFixedHeight(7)
            self.grip_handle.setMinimumWidth(24)
        else:
            self.grip_handle.setFixedWidth(7)
            self.grip_handle.setMinimumHeight(24)
        self.grip_handle.updateGeometry()
        self.grip_handle.update()

    def setMovable(self, movable: bool) -> None:
        super().setMovable(movable)
        if hasattr(self, "grip_handle"):
            self.grip_handle.setVisible(movable)

    def drag_handle_rect(self) -> QRect:
        """Return the full leftmost drag handle area including the visible dotted grip.

        Qt's ``QToolBar`` only treats ``SE_ToolBarHandle`` as draggable, whereas
        ``OfficeToolBar`` renders its visible ``DottedGrip`` widget immediately
        beside ``SE_ToolBarHandle``. Unifying both (plus the leading border
        padding up to the grip) makes clicking directly on the dotted grip float
        and drag the toolbar reliably.
        """
        opt = QStyleOptionToolBar()
        self.initStyleOption(opt)
        handle_rect = self.style().subElementRect(QStyle.SubElement.SE_ToolBarHandle, opt, self)
        if not self.isMovable() or self.isFloating():
            return handle_rect
        rect = QRect(handle_rect)
        if hasattr(self, "grip_handle") and self.grip_handle.isVisible():
            rect = rect.united(self.grip_handle.geometry())
        if rect.isValid():
            if self.orientation() == Qt.Orientation.Horizontal:
                rect.setLeft(0)
                rect.setTop(0)
                rect.setBottom(max(rect.bottom(), self.height() - 1))
            else:
                rect.setLeft(0)
                rect.setTop(0)
                rect.setRight(max(rect.right(), self.width() - 1))
        return rect

    def event(self, event: QEvent) -> bool:
        """Handle macOS HoverMove cursor guard and remap grip clicks into Qt's handle."""
        if event.type() == QEvent.Type.HoverMove and isinstance(event, QHoverEvent):
            if handle_toolbar_hover_move(self, event):
                return QWidget.event(self, event)
            if self.isMovable() and not self.isFloating():
                pos = event.position().toPoint()
                if self.drag_handle_rect().contains(pos):
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                    return QWidget.event(self, event)
        elif (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
            and self.isMovable()
            and not self.isFloating()
        ):
            opt = QStyleOptionToolBar()
            self.initStyleOption(opt)
            native_handle = self.style().subElementRect(
                QStyle.SubElement.SE_ToolBarHandle, opt, self
            )
            pos = event.position().toPoint()
            if (
                native_handle.isValid()
                and not native_handle.contains(pos)
                and self.drag_handle_rect().contains(pos)
            ):
                clamped = QPointF(
                    float(max(native_handle.left(), min(pos.x(), native_handle.right()))),
                    float(max(native_handle.top(), min(pos.y(), native_handle.bottom()))),
                )
                remapped = QMouseEvent(
                    event.type(),
                    clamped,
                    event.scenePosition(),
                    event.globalPosition(),
                    event.button(),
                    event.buttons(),
                    event.modifiers(),
                )
                handled = super().event(remapped)
                if remapped.isAccepted():
                    event.accept()
                return handled
        return super().event(event)

    def retranslate_ui(self) -> None:
        """Refresh the overflow chevron's localized tooltip."""
        self.overflow.retranslate_ui()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Notify the owning window when a floating toolbar is closed by the user."""
        self.user_closed.emit()
        super().closeEvent(event)

    def add_office_action(
        self,
        text: str,
        icon: QIcon | None = None,
        tooltip: str = "",
        callback: Callable[..., Any] | None = None,
        checkable: bool = False,
    ) -> QAction:
        """Create and add a toolbar action with platform-aware mnemonic handling."""
        action_text = format_mnemonic(text)
        action = QAction(action_text, self)
        if icon:
            action.setIcon(icon)
        if tooltip:
            action.setToolTip(tooltip)
            action.setStatusTip(tooltip)
        if checkable:
            action.setCheckable(True)
        if callback:
            action.triggered.connect(callback)

        self.addAction(action)
        return action

    def add_office_separator(self) -> QAction:
        """Add classic Office 2003 double-line separator."""
        sep = OfficeToolBarSeparator(self)
        return self.addWidget(sep)

    def add_split_action(
        self,
        action: QAction,
        menu: QMenu,
    ) -> OfficeSplitButton:
        """Add an Office 2003 split button with a default action and drop-down menu."""
        btn = OfficeSplitButton(action=action, menu=menu, parent=self)
        self.addWidget(btn)
        return btn

    def add_drop_button(
        self,
        text: str,
        icon: QIcon | None,
        menu: QMenu,
        tooltip: str = "",
    ) -> OfficeDropDownButton:
        """Add an Office 2003 drop-down button that reveals a menu upon click."""
        btn = OfficeDropDownButton(text=text, icon=icon, menu=menu, tooltip=tooltip, parent=self)
        self.addWidget(btn)
        return btn
