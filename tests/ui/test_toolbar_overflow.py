# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Toolbar overflow chevron and "Toolbar Options" menu on narrow windows (#671)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QApplication, QComboBox, QMainWindow, QMenu, QToolButton

from atboffice.core.i18n import load_locale
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton, OfficeSplitButton
from atboffice.ui.components.toolbar_overflow import EXTENSION_BUTTON_NAME
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.styles.luna_2003 import apply_luna_theme


@pytest.fixture(autouse=True)
def _zh_locale(qapp: QApplication) -> Iterator[None]:
    load_locale("zh-CN")
    yield
    load_locale("zh-CN")


class _Host:
    """A main window with one OfficeToolBar holding every kind of toolbar control."""

    def __init__(self) -> None:
        self.win = QMainWindow()
        apply_luna_theme(self.win, "blue", "classic")
        self.tb = OfficeToolBar("Test", self.win)
        self.win.addToolBar(self.tb)
        self.hits: list[str] = []

        self.first = self.tb.add_office_action("First", callback=lambda: self.hits.append("first"))
        self.tb.add_office_separator()
        self.plain = self.tb.add_office_action("Plain", callback=lambda: self.hits.append("plain"))
        self.hidden = self.tb.add_office_action("Unhandled")
        self.hidden.setVisible(False)
        self.tb.add_office_separator()

        self.split_default = QAction("Undo", self.win)
        self.split_default.triggered.connect(lambda: self.hits.append("split"))
        self.split_menu = QMenu(self.win)
        self.split_item = self.split_menu.addAction("Undo two")
        self.split = self.tb.add_split_action(self.split_default, self.split_menu)

        self.drop_menu = QMenu(self.win)
        self.drop_menu.addAction("Columns one")
        self.drop = self.tb.add_drop_button("分栏", None, self.drop_menu)

        self.color = ColorPickerButton(mode="font", default_color="#FF0000", parent=self.tb)
        self.colors: list[str] = []
        self.color.color_applied.connect(self.colors.append)
        self.tb.addWidget(self.color)

        self.tb.add_office_separator()
        self.combo = QComboBox(self.tb)
        self.combo.addItems(["100%", "75%", "50%"])
        self.combo.setToolTip("显示比例")
        self.activated: list[int] = []
        self.combo.activated.connect(self.activated.append)
        self.tb.addWidget(self.combo)
        self.tb.add_office_separator()

    def show(self, width: int) -> None:
        self.win.resize(width, 300)
        self.win.show()
        QApplication.processEvents()

    def close(self) -> None:
        self.win.close()
        self.win.deleteLater()
        QApplication.processEvents()


@pytest.fixture
def host(qapp: QApplication) -> Iterator[_Host]:
    h = _Host()
    yield h
    h.close()


def _visible_rows(menu: QMenu) -> list[QAction]:
    return [a for a in menu.actions() if a.isVisible()]


def _assert_clean_separators(menu: QMenu) -> None:
    rows = _visible_rows(menu)
    assert rows, "overflow menu is empty"
    assert not rows[0].isSeparator()
    assert not rows[-1].isSeparator()
    for prev, cur in zip(rows, rows[1:], strict=False):
        assert not (prev.isSeparator() and cur.isSeparator())
    for row in rows:
        if not row.isSeparator():
            assert row.text().strip(), "overflow menu has a blank row"


def test_chevron_hidden_when_everything_fits(host: _Host) -> None:
    host.show(1600)
    ext = host.tb.overflow.button
    assert ext is not None and ext.objectName() == EXTENSION_BUTTON_NAME
    assert not ext.isVisible()
    assert host.tb.overflow.overflow_actions() == []


def test_narrow_toolbar_lists_every_hidden_control(host: _Host) -> None:
    host.show(90)
    ext = host.tb.overflow.button
    assert ext is not None and ext.isVisible()
    assert ext.toolTip() == "工具栏选项"

    hidden = host.tb.overflow.overflow_actions()
    assert host.hidden not in hidden, "an invisible (unhandled) action leaked into overflow"
    menu = host.tb.overflow.build_menu()
    try:
        _assert_clean_separators(menu)
        rows = [a for a in _visible_rows(menu) if not a.isSeparator()]
        texts = [a.text() for a in rows]
        assert host.plain in rows
        assert "Unhandled" not in texts
        assert "Undo" in texts
        assert any("分栏" in t for t in texts)
        assert "字体颜色" in texts
        assert "显示比例" in texts
    finally:
        menu.deleteLater()


def test_overflow_items_run_the_toolbar_commands(host: _Host) -> None:
    host.show(90)
    menu = host.tb.overflow.build_menu()
    try:
        rows = {a.text(): a for a in _visible_rows(menu) if not a.isSeparator()}

        # A plain action is the toolbar's own QAction.
        rows["Plain"].trigger()
        assert host.hits == ["plain"]

        # Split button: default command first, then its drop-down items.
        split_sub = rows["Undo"].menu()
        assert isinstance(split_sub, QMenu)
        sub_actions = [a for a in split_sub.actions() if not a.isSeparator()]
        assert sub_actions[0] is host.split_default
        assert host.split_item in sub_actions
        sub_actions[0].trigger()
        assert host.hits == ["plain", "split"]

        # Drop-down button: opens the very same menu.
        drop_row = next(a for t, a in rows.items() if "分栏" in t)
        assert drop_row.menu() is host.drop_menu

        # Color picker: apply current color, or open the palette.
        color_sub = rows["字体颜色"].menu()
        assert isinstance(color_sub, QMenu)
        apply_act, more_act = color_sub.actions()
        apply_act.trigger()
        assert host.colors == ["#FF0000"]
        assert "其他颜色" in more_act.text()
        more_act.trigger()
        QApplication.processEvents()
        assert host.color.popup.isVisible()
        host.color.popup.hide()

        # Combo box: picking an item selects it like the combo's own list.
        combo_sub = rows["显示比例"].menu()
        assert isinstance(combo_sub, QMenu)
        items = combo_sub.actions()
        assert [a.text() for a in items] == ["100%", "75%", "50%"]
        assert items[0].isChecked()
        items[2].trigger()
        assert host.combo.currentIndex() == 2
        assert host.activated == [2]
    finally:
        menu.deleteLater()


def test_clicking_chevron_opens_menu_instead_of_expanding(host: _Host) -> None:
    host.show(90)
    ext = host.tb.overflow.button
    assert ext is not None
    height_before = host.tb.height()
    QApplication.sendEvent(
        ext,
        _mouse(QPoint(ext.width() // 2, ext.height() // 2), press=True),
    )
    QApplication.sendEvent(
        ext,
        _mouse(QPoint(ext.width() // 2, ext.height() // 2), press=False),
    )
    QApplication.processEvents()
    menu = host.tb.overflow.menu
    assert menu is not None and menu.isVisible()
    assert host.tb.height() == height_before, "toolbar expanded instead of popping a menu"
    menu.close()
    QApplication.processEvents()
    assert not ext.isDown()


def _mouse(pos: QPoint, press: bool):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    kind = QEvent.Type.MouseButtonPress if press else QEvent.Type.MouseButtonRelease
    buttons = Qt.MouseButton.LeftButton if press else Qt.MouseButton.NoButton
    return QMouseEvent(
        kind,
        QPointF(pos),
        QPointF(pos),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def test_chevron_paints_a_visible_glyph(host: _Host) -> None:
    host.show(90)
    ext = host.tb.overflow.button
    assert ext is not None
    image = ext.grab().toImage()
    glyph = ext.palette().color(ext.palette().ColorRole.ButtonText)
    dark = 0
    for x in range(image.width()):
        for y in range(image.height()):
            c = QColor(image.pixel(x, y))
            if abs(c.lightness() - glyph.lightness()) < 40:
                dark += 1
    # Two chevrons and a drop-down arrow: well over a dozen pixels.
    assert dark >= 12


def test_chevron_tooltip_follows_locale(host: _Host) -> None:
    load_locale("en")
    host.tb.retranslate_ui()
    ext = host.tb.overflow.button
    assert ext is not None
    assert ext.toolTip() == "Toolbar Options"


def test_extension_button_style_rule_present() -> None:
    from atboffice.ui.styles.luna_2003 import get_luna_stylesheet

    for theme, style in (("blue", "classic"), ("paper", "paper"), ("apple", "classic")):
        qss = get_luna_stylesheet(theme, style)
        assert "QToolButton#qt_toolbar_ext_button" in qss


@pytest.mark.parametrize("window_cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_editor_toolbars_overflow_at_narrow_width(
    qapp: QApplication, window_cls: type[QMainWindow]
) -> None:
    win = window_cls()
    try:
        win.resize(640, 600)
        win.show()
        qapp.processEvents()
        overflowed = 0
        for tb in win.findChildren(OfficeToolBar):
            if not tb.isVisible():
                continue
            ext = tb.findChild(QToolButton, EXTENSION_BUTTON_NAME)
            hidden = tb.overflow.overflow_actions()
            controls = [a for a in hidden if not _is_separator(tb, a)]
            if not controls:
                continue
            overflowed += 1
            assert ext is not None and ext.isVisible()
            menu = tb.overflow.build_menu()
            try:
                _assert_clean_separators(menu)
                rows = [a for a in _visible_rows(menu) if not a.isSeparator()]
                # One menu row per hidden control (widgets without a menu form are skipped).
                assert len(rows) == len(controls)
                for action in controls:
                    widget = tb.widgetForAction(action)
                    if isinstance(widget, OfficeDropDownButton):
                        assert any(r.menu() is widget.menu() for r in rows)
                    elif isinstance(widget, OfficeSplitButton):
                        assert any(
                            r.menu() is not None and widget.defaultAction() in r.menu().actions()
                            for r in rows
                        )
                    elif not isinstance(widget, (ColorPickerButton, QComboBox)):
                        assert action in rows
            finally:
                menu.deleteLater()
        assert overflowed, f"{window_cls.__name__}: no toolbar overflowed at 640px"
    finally:
        if hasattr(win, "set_modified"):
            win.set_modified(False)
        win.close()
        qapp.processEvents()


def _is_separator(tb: OfficeToolBar, action: QAction) -> bool:
    from atboffice.ui.components.toolbar import OfficeToolBarSeparator

    return isinstance(tb.widgetForAction(action), OfficeToolBarSeparator)


def test_reopening_menu_keeps_the_newest_reference(host: _Host) -> None:
    host.show(90)
    first = host.tb.overflow.show_menu()
    assert first is not None
    # Asking again while it is open returns the open menu.
    assert host.tb.overflow.show_menu() is first
    first.close()
    second = host.tb.overflow.show_menu()
    assert second is not None and second is not first
    QApplication.sendPostedEvents(None, 0)  # deletes the first menu
    assert host.tb.overflow.menu is second
    second.close()


def test_press_that_closed_the_menu_does_not_reopen_it(host: _Host) -> None:
    host.show(90)
    ext = host.tb.overflow.button
    assert ext is not None
    menu = host.tb.overflow.show_menu()
    assert menu is not None
    menu.close()  # an outside click on the chevron closes the popup ...
    centre = QPoint(ext.width() // 2, ext.height() // 2)
    QApplication.sendEvent(ext, _mouse(centre, press=True))  # ... and Qt replays it
    assert host.tb.overflow.menu is None or not host.tb.overflow.menu.isVisible()


def test_drop_down_menu_is_restored_after_overflow_menu_dies(host: _Host) -> None:
    import shiboken6

    host.show(90)
    own_action = shiboken6.getCppPointer(host.drop_menu.menuAction())
    menu = host.tb.overflow.build_menu()
    shiboken6.delete(menu)
    assert shiboken6.getCppPointer(host.drop_menu.menuAction()) == own_action
    assert host.drop_menu.title() == ""
