# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office 2003 "Toolbar Options" overflow chevron for ``OfficeToolBar`` (#671).

When a docked toolbar is narrower than its contents, ``QToolBarLayout`` hides the
trailing items and shows its built-in extension button (``qt_toolbar_ext_button``).
Out of the box that button is clipped to a dot by the toolbar style sheet, and its
popup cannot show the custom widget controls the editors put on their toolbars
(split buttons, drop-down buttons, color pickers and combo boxes): they are
anonymous ``QWidgetAction`` items without text or icon.

:class:`ToolBarOverflowController` takes the extension button over. It paints a
theme-coloured chevron with a drop-down arrow, and on click opens a menu listing
every hidden item. Plain actions appear as themselves; each widget control is
mirrored by menu items that run the same command or open the same menu.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QPolygon,
)
from PySide6.QtWidgets import (
    QComboBox,
    QMenu,
    QToolBar,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import active_theme_and_style, theme_tokens

logger = logging.getLogger(__name__)

#: Object name Qt gives the extension button of every ``QToolBar``.
EXTENSION_BUTTON_NAME = "qt_toolbar_ext_button"

#: Source text of the extension button's tooltip (Office 2003 "Toolbar Options").
TOOLBAR_OPTIONS_TEXT = "工具栏选项"

#: Source text of the color picker entry that opens the full palette.
MORE_COLORS_TEXT = "其他颜色(&M)..."

#: Seconds after the menu closes during which a press on the chevron only closed it.
_REPLAY_WINDOW_S = 0.25


def _is_separator_widget(widget: QWidget) -> bool:
    # Imported lazily: toolbar.py imports this module.
    from atboffice.ui.components.toolbar import OfficeToolBarSeparator

    return isinstance(widget, OfficeToolBarSeparator)


class ToolBarOverflowController(QObject):
    """Paint and drive the overflow chevron of one toolbar.

    ``skip_actions`` returns actions that never belong in the overflow menu (the
    toolbar's own grip handle).
    """

    def __init__(
        self,
        toolbar: QToolBar,
        skip_actions: Callable[[], set[QAction]] | None = None,
    ) -> None:
        super().__init__(toolbar)
        self._toolbar = toolbar
        self._skip_actions = skip_actions or (lambda: set())
        self._menu: QMenu | None = None
        #: When the menu last closed: a click on the chevron that closed it is
        #: replayed to the chevron by Qt and must not open it again.
        self._hidden_at = -1.0
        self._button = toolbar.findChild(QToolButton, EXTENSION_BUTTON_NAME)
        if self._button is None:
            logger.warning("Toolbar %r has no extension button", toolbar.objectName())
            return
        self._button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._button.installEventFilter(self)
        self.retranslate_ui()

    # ------------------------------------------------------------------ public API
    @property
    def button(self) -> QToolButton | None:
        """The toolbar's extension (overflow) button."""
        return self._button

    @property
    def menu(self) -> QMenu | None:
        """The overflow menu shown last, while it is alive."""
        return self._menu

    def retranslate_ui(self) -> None:
        """Refresh the chevron's tooltip and accessible name for the active locale."""
        if self._button is None:
            return
        text = safe_tr(TOOLBAR_OPTIONS_TEXT)
        self._button.setToolTip(text)
        self._button.setAccessibleName(text)

    def overflow_actions(self) -> list[QAction]:
        """Visible toolbar actions that the layout has pushed off the toolbar.

        ``QToolBarLayout`` hides the widget of every item that does not fit, and
        shows every item that does. Actions hidden on purpose (``setVisible(False)``,
        such as commands an editor has no handler for) are left out.
        """
        skipped = self._skip_actions()
        hidden: list[QAction] = []
        for action in self._toolbar.actions():
            if action in skipped or not action.isVisible():
                continue
            widget = self._toolbar.widgetForAction(action)
            if widget is not None and widget.isHidden():
                hidden.append(action)
        return hidden

    def build_menu(self) -> QMenu:
        """A new menu mirroring every overflowed toolbar item, in toolbar order."""
        menu = QMenu(self._toolbar)
        menu.setObjectName("OfficeToolBarOverflowMenu")
        pending_separator = False
        for action in self.overflow_actions():
            widget = self._toolbar.widgetForAction(action)
            if widget is not None and _is_separator_widget(widget):
                pending_separator = bool(menu.actions())
                continue
            entry = self._menu_entry(menu, action, widget)
            if entry is None:
                continue
            if pending_separator:
                menu.addSeparator()
                pending_separator = False
            menu.addAction(entry)
        return menu

    def show_menu(self) -> QMenu | None:
        """Open the overflow menu under (or beside) the chevron."""
        button = self._button
        if button is None:
            return None
        if self._menu is not None and self._menu.isVisible():
            return self._menu
        menu = self.build_menu()
        if not menu.actions():
            menu.deleteLater()
            return None
        self._menu = menu
        menu.aboutToHide.connect(self._on_menu_hidden)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.destroyed.connect(lambda _obj=None, m=menu: self._forget_menu(m))
        button.setDown(True)
        if self._toolbar.orientation() == Qt.Orientation.Vertical:
            pos = button.mapToGlobal(QPoint(button.width(), 0))
        else:
            pos = button.mapToGlobal(QPoint(0, button.height()))
        menu.popup(pos)
        return menu

    # ------------------------------------------------------------------ menu items
    def _menu_entry(self, menu: QMenu, action: QAction, widget: QWidget | None) -> QAction | None:
        # Local import: color_picker depends on the toolbar button module.
        from atboffice.ui.components.color_picker import ColorPickerButton
        from atboffice.ui.components.toolbar_buttons import (
            OfficeDropDownButton,
            OfficeSplitButton,
        )

        if not isinstance(action, QWidgetAction):
            return action
        if isinstance(widget, OfficeSplitButton):
            return self._split_entry(menu, widget)
        if isinstance(widget, ColorPickerButton):
            return self._color_entry(menu, widget)
        if isinstance(widget, OfficeDropDownButton):
            return self._button_entry(menu, widget)
        if isinstance(widget, QComboBox):
            return self._combo_entry(menu, widget)
        if isinstance(widget, QToolButton):
            default = widget.defaultAction()
            return default if default is not None else self._button_entry(menu, widget)
        logger.debug("No overflow entry for toolbar widget %r", widget)
        return None

    @staticmethod
    def _label(widget: QWidget) -> str:
        text = widget.text() if isinstance(widget, QToolButton) else ""
        return text or widget.toolTip() or widget.accessibleName()

    def _button_entry(self, menu: QMenu, button: QToolButton) -> QAction:
        """A drop-down button opens its own menu; a plain button clicks itself."""
        proxy = QAction(button.icon(), self._label(button), menu)
        proxy.setToolTip(button.toolTip())
        proxy.setStatusTip(button.statusTip())
        proxy.setEnabled(button.isEnabled())
        source_menu = button.menu()
        if source_menu is not None:
            proxy.setMenu(source_menu)
        else:
            proxy.triggered.connect(button.click)
        return proxy

    def _split_entry(self, menu: QMenu, button: QToolButton) -> QAction:
        """A submenu with the split button's default command, then its drop-down items."""
        default = button.defaultAction()
        label = default.text() if default is not None else self._label(button)
        icon = default.icon() if default is not None else button.icon()
        sub = QMenu(label, menu)
        sub.setIcon(icon)
        source_menu = button.menu()

        def fill() -> None:
            sub.clear()
            if default is not None:
                sub.addAction(default)
            if source_menu is None or not source_menu.actions():
                return
            sub.addSeparator()
            if any(isinstance(a, QWidgetAction) for a in source_menu.actions()):
                # A widget action can live in one menu only: open the original.
                nested = QAction(source_menu.icon(), label, sub)
                nested.setMenu(source_menu)
                sub.addAction(nested)
                return
            for item in source_menu.actions():
                sub.addAction(item)

        fill()
        sub.aboutToShow.connect(fill)
        entry = sub.menuAction()
        entry.setEnabled(button.isEnabled())
        return entry

    def _color_entry(self, menu: QMenu, button: QToolButton) -> QAction:
        """A submenu that applies the current color or opens the color palette."""
        label = button.toolTip()
        sub = QMenu(label, menu)
        sub.setIcon(button.icon())
        apply_act = QAction(button.icon(), label, sub)
        apply_act.triggered.connect(button.click)
        sub.addAction(apply_act)
        more_act = QAction(safe_tr(MORE_COLORS_TEXT), sub)
        more_act.triggered.connect(lambda _checked=False: self._show_color_popup(button))
        sub.addAction(more_act)
        entry = sub.menuAction()
        entry.setEnabled(button.isEnabled())
        return entry

    def _show_color_popup(self, button: QToolButton) -> None:
        anchor = self._button if self._button is not None else self._toolbar
        show_at = getattr(button, "show_popup_at", None)
        if show_at is None:
            logger.warning("Color button %r cannot open its palette", button)
            return
        show_at(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def _combo_entry(self, menu: QMenu, combo: QComboBox) -> QAction:
        """A submenu of the combo box's items; picking one acts like choosing it."""
        label = combo.toolTip() or combo.accessibleName() or combo.currentText()
        sub = QMenu(label, menu)
        group = QActionGroup(sub)
        group.setExclusive(True)
        current = combo.currentIndex()
        for index in range(combo.count()):
            item = QAction(combo.itemIcon(index), combo.itemText(index), sub)
            item.setCheckable(True)
            item.setChecked(index == current)
            item.triggered.connect(
                lambda _checked=False, i=index: self._choose_combo_item(combo, i)
            )
            group.addAction(item)
            sub.addAction(item)
        entry = sub.menuAction()
        entry.setEnabled(combo.isEnabled() and combo.count() > 0)
        return entry

    @staticmethod
    def _choose_combo_item(combo: QComboBox, index: int) -> None:
        """Select ``index`` the way a pick from the combo's own list does."""
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        combo.textActivated.emit(combo.itemText(index))

    # ------------------------------------------------------------------ button
    def _on_menu_hidden(self) -> None:
        self._hidden_at = time.monotonic()
        if self._button is not None:
            self._button.setDown(False)
            self._button.update()

    def _forget_menu(self, menu: QMenu) -> None:
        # A menu closed by a newer one is destroyed later: keep the newer reference.
        if self._menu is menu:
            self._menu = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is not self._button:
            return super().eventFilter(obj, event)
        et = event.type()
        if et == QEvent.Type.Paint:
            self._paint_button()
            return True
        if et in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                if time.monotonic() - self._hidden_at > _REPLAY_WINDOW_S:
                    self.show_menu()
                return True
        elif et == QEvent.Type.MouseButtonRelease:
            if isinstance(event, QMouseEvent) and event.button() == Qt.MouseButton.LeftButton:
                # Swallowed so Qt never expands the toolbar or opens its own popup.
                return True
        elif et in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and isinstance(event, QKeyEvent):
            if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if et == QEvent.Type.KeyPress:
                    self.show_menu()
                return True
        elif et == QEvent.Type.LanguageChange:
            self.retranslate_ui()
        return super().eventFilter(obj, event)

    def _paint_button(self) -> None:
        """Office 2003 "Toolbar Options": a double chevron above a drop-down arrow."""
        button = self._button
        if button is None:
            return
        color, _ui_style = active_theme_and_style(self._toolbar)
        tok = theme_tokens(color)
        painter = QPainter(button)
        try:
            rect = button.rect().adjusted(0, 0, -1, -1)
            pressed = button.isDown() or (self._menu is not None and self._menu.isVisible())
            if pressed:
                painter.setPen(QColor(tok.press_border))
                painter.setBrush(QColor(tok.press_a))
                painter.drawRect(rect)
            elif button.underMouse():
                painter.setPen(QColor(tok.hot_border))
                painter.setBrush(QColor(tok.hot_a))
                painter.drawRect(rect)

            group = (
                QPalette.ColorGroup.Active if button.isEnabled() else QPalette.ColorGroup.Disabled
            )
            glyph = button.palette().color(group, QPalette.ColorRole.ButtonText)
            self._paint_glyph(painter, button.rect(), glyph)
        finally:
            painter.end()

    def _paint_glyph(self, painter: QPainter, rect: QRect, glyph: QColor) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        cx = rect.center().x()
        cy = rect.center().y()
        if self._toolbar.orientation() == Qt.Orientation.Vertical:
            # Turn the horizontal glyph a quarter: chevrons point down, arrow left.
            painter.translate(cx, cy)
            painter.rotate(90)
            cx, cy = 0, 0
        painter.setPen(QPen(glyph, 1))
        # ">>" chevrons
        top = cy - 6
        for x in (cx - 3, cx):
            painter.drawLine(x, top, x + 2, top + 2)
            painter.drawLine(x + 2, top + 2, x, top + 4)
        # drop-down arrow
        ty = cy + 2
        painter.setBrush(glyph)
        painter.drawPolygon(QPolygon([QPoint(cx - 3, ty), QPoint(cx + 3, ty), QPoint(cx, ty + 3)]))
