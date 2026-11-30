# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office 2003 Luna-style complex toolbar buttons: SplitButton and DropDownButton."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QFocusEvent,
    QIcon,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPolygon,
)
from PySide6.QtWidgets import (
    QComboBox,
    QMenu,
    QStyle,
    QStyleOptionToolButton,
    QToolButton,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import (
    LUNA_BLUE_HOT_BORDER,
    format_mnemonic,
)


class OfficeSplitButton(QToolButton):
    """Office 2003 split tool button with default action and dropdown menu arrow.

    Clicking the main area executes the default action.
    Clicking the arrow area pops up the dropdown menu.
    Features a classic Luna 2003 vertical divider line between the action and arrow.
    """

    def __init__(
        self,
        action: QAction | None = None,
        menu: QMenu | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIconSize(QSize(16, 16))

        if action:
            self.setDefaultAction(action)
        if menu:
            self.setMenu(menu)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        # Office 2003 standard button height is 22px, split button width ~34px
        if self.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly or not self.text():
            target_w = 34
        else:
            target_w = max(hint.width(), 34)
        return QSize(target_w, 22)

    def retranslate_ui(self, tr_func: Callable[[str], str] | None = None) -> None:
        """Update localized text and accessibility descriptions."""
        act = self.defaultAction()
        if act:
            translate = tr_func or safe_tr
            text = act.text()
            tip = act.toolTip()
            if text:
                formatted = format_mnemonic(translate(text))
                self.setText(formatted)
                self.setAccessibleName(formatted)
            if tip:
                self.setToolTip(translate(tip))
                self.setStatusTip(translate(tip))

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)

        # Draw classic Office 2003 vertical separator and drop-down arrow
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)

        arrow_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ToolButton,
            opt,
            QStyle.SubControl.SC_ToolButtonMenu,
            self,
        )

        if not arrow_rect.isValid() or arrow_rect.width() <= 0:
            arrow_rect = QRect(self.width() - 12, 0, 12, self.height())

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        # 1. Draw 1px vertical divider between main button and arrow area
        divider_x = arrow_rect.left()
        top_y = opt.rect.top() + 2
        bottom_y = opt.rect.bottom() - 2

        is_hovered = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        is_enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)

        if is_hovered and is_enabled:
            # Hot state divider
            painter.setPen(QColor(LUNA_BLUE_HOT_BORDER))
            painter.drawLine(divider_x, top_y, divider_x, bottom_y)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawLine(divider_x + 1, top_y, divider_x + 1, bottom_y)
        else:
            # Subtle resting divider
            painter.setPen(QColor("#7BA4E0"))
            painter.drawLine(divider_x, top_y, divider_x, bottom_y)
            painter.setPen(QColor("#F1F9FF"))
            painter.drawLine(divider_x + 1, top_y, divider_x + 1, bottom_y)

        # 2. Draw down-arrow triangle centered in arrow_rect
        cx = arrow_rect.left() + arrow_rect.width() // 2
        cy = arrow_rect.top() + arrow_rect.height() // 2 - 1

        arrow_color = QColor("#000000") if is_enabled else QColor("#8D8D8D")
        painter.setBrush(arrow_color)
        painter.setPen(arrow_color)

        # 5px wide, 3px high down-pointing triangle
        points = [
            QPoint(cx - 2, cy - 1),
            QPoint(cx + 2, cy - 1),
            QPoint(cx, cy + 1),
        ]
        painter.drawPolygon(QPolygon(points))
        painter.end()


class OfficeDropDownButton(QToolButton):
    """Office 2003 dropdown tool button.

    Clicking anywhere on the button immediately displays the attached dropdown menu.
    Displays icon and/or text with a downward arrow indicator.
    """

    def __init__(
        self,
        text: str = "",
        icon: QIcon | None = None,
        menu: QMenu | None = None,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._raw_text = text
        self._raw_tip = tooltip
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIconSize(QSize(16, 16))

        if text and not icon:
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        elif icon and not text:
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        elif icon and text:
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        if text:
            formatted = format_mnemonic(text)
            self.setText(formatted)
            self.setToolTip(formatted)
            self.setStatusTip(formatted)
            self.setAccessibleName(formatted)
        if tooltip:
            tip_formatted = format_mnemonic(tooltip)
            self.setToolTip(tip_formatted)
            self.setStatusTip(tip_formatted)
            self.setAccessibleName(tip_formatted)
        if icon:
            self.setIcon(icon)
        if menu:
            self.setMenu(menu)

    def retranslate_ui(self, tr_func: Callable[[str], str] | None = None) -> None:
        """Update localized text and accessibility descriptions."""
        translate = tr_func or safe_tr
        if self._raw_text:
            formatted = format_mnemonic(translate(self._raw_text))
            self.setText(formatted)
            if not self._raw_tip:
                self.setToolTip(formatted)
                self.setStatusTip(formatted)
                self.setAccessibleName(formatted)
        if self._raw_tip:
            tip_formatted = format_mnemonic(translate(self._raw_tip))
            self.setToolTip(tip_formatted)
            self.setStatusTip(tip_formatted)
            self.setAccessibleName(tip_formatted)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        w = hint.width() + 10 if self._raw_text else max(hint.width() + 10, 24)
        return QSize(w, 22)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)

        # Draw down-arrow on the right side
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)

        is_enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)
        arrow_color = QColor("#000000") if is_enabled else QColor("#8D8D8D")

        painter.setBrush(arrow_color)
        painter.setPen(arrow_color)

        cx = self.width() - 7
        cy = self.height() // 2 - 1

        points = [
            QPoint(cx - 2, cy - 1),
            QPoint(cx + 2, cy - 1),
            QPoint(cx, cy + 1),
        ]
        painter.drawPolygon(QPolygon(points))
        painter.end()


class _ToolbarComboFilter(QObject):
    """Event filter supporting Enter-to-commit, Esc-to-revert, and document refocus."""

    def __init__(
        self,
        combo: QComboBox,
        state: dict[str, object],
        refocus_cb: Callable[[], None] | None,
    ) -> None:
        super().__init__(combo)
        self._combo = combo
        self._state = state
        self._refocus_cb = refocus_cb

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        et = event.type()
        if et == QEvent.Type.FocusIn:
            self._state["committed"] = self._combo.currentText()
        elif et == QEvent.Type.FocusOut and isinstance(event, QFocusEvent):
            if event.reason() != Qt.FocusReason.PopupFocusReason:
                self._state["typing"] = False
        elif et == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Escape:
                self._state["typing"] = False
                committed = str(self._state.get("committed", ""))
                self._combo.blockSignals(True)
                self._combo.setCurrentText(committed)
                self._combo.blockSignals(False)
                if self._refocus_cb is not None:
                    self._refocus_cb()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._state["typing"] = False
            elif (event.text() and event.text().isprintable()) or event.key() in (
                Qt.Key.Key_Backspace,
                Qt.Key.Key_Delete,
            ):
                self._state["typing"] = True
        return super().eventFilter(obj, event)


def wire_toolbar_combo(
    combo: QComboBox,
    on_commit: Callable[[str], None],
    refocus_cb: Callable[[], None] | None = None,
) -> None:
    """Bind a toolbar/Ribbon QComboBox without per-keystroke commits or focus traps.

    * Dropdown selection (``activated``) commits and calls ``refocus_cb``.
    * User typing inside an editable combo waits for ``Enter``/``Return`` before
      committing and refocusing; ``Escape`` reverts and refocuses.
    * Programmatic ``setCurrentText(...)`` still commits via ``currentTextChanged``
      when not actively typing.
    """
    state: dict[str, object] = {
        "committed": combo.currentText(),
        "typing": False,
        "just_committed": None,
    }
    flt = _ToolbarComboFilter(combo, state, refocus_cb)
    combo.installEventFilter(flt)

    if combo.isEditable() and combo.lineEdit() is not None:
        le = combo.lineEdit()
        le.installEventFilter(flt)
        le.textEdited.connect(lambda _txt: state.__setitem__("typing", True))

        def _on_return() -> None:
            state["typing"] = False
            txt = combo.currentText()
            state["committed"] = txt
            state["just_committed"] = None
            on_commit(txt)
            if refocus_cb is not None:
                refocus_cb()

        le.returnPressed.connect(_on_return)

    def _on_text_changed(txt: str) -> None:
        if state.get("typing"):
            return
        state["committed"] = txt
        state["just_committed"] = txt
        on_commit(txt)

    def _on_activated(idx: int) -> None:
        state["typing"] = False
        txt = combo.itemText(idx)
        if state.get("just_committed") == txt:
            state["just_committed"] = None
        else:
            state["committed"] = txt
            on_commit(txt)
        if refocus_cb is not None:
            refocus_cb()

    combo.currentTextChanged.connect(_on_text_changed)
    combo.activated.connect(_on_activated)
