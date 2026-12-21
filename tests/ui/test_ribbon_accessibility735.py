"""#735: ribbon tabs read as tabs with unique ids, buttons are named, comment badges sit outside."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QAccessible, QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QToolButton

from atboffice.core.i18n import load_locale
from atboffice.core.settings import AppSettings
from atboffice.ui.components.ribbon_accessibility import RibbonTabButton, automation_id
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture(autouse=True)
def _clean_settings():
    AppSettings.reset_instance()
    AppSettings.get_instance().set_value("ui/ribbon_collapsed_quire", False)
    load_locale("zh-CN")
    yield
    load_locale("zh-CN")
    AppSettings.reset_instance()


@pytest.fixture()
def ribbon(qapp: QApplication):
    win = QuireWindow()
    win.resize(1280, 820)
    win.show()
    win.set_theme("paper2016")
    qapp.processEvents()
    try:
        assert win.ribbon_bar is not None
        yield win.ribbon_bar
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_ribbon_tabs_report_the_page_tab_role(ribbon, qapp) -> None:
    home = ribbon.tab_button("home")
    assert isinstance(home, RibbonTabButton)
    assert home.objectName() == "RibbonTabButton"  # the style sheet keys on it
    iface = QAccessible.queryAccessibleInterface(home)
    assert iface is not None
    assert iface.role() == QAccessible.Role.PageTab
    assert iface.text(QAccessible.Text.Name) == home.text() == "开始"
    assert iface.text(QAccessible.Text.Identifier) == "RibbonTab_home"
    home.setChecked(True)
    assert iface.state().selected


def test_tab_identifiers_are_unique_and_names_follow_the_language(ribbon, qapp) -> None:
    ids = [
        QAccessible.queryAccessibleInterface(btn).text(QAccessible.Text.Identifier)
        for btn in ribbon._tab_buttons.values()
    ]
    assert len(ids) == len(set(ids))
    load_locale("en")
    qapp.processEvents()
    home = ribbon.tab_button("home")
    assert home.accessibleName() == "Home"


def test_command_buttons_have_automation_ids_and_spoken_names(ribbon, qapp) -> None:
    named = [b for b in ribbon.findChildren(QToolButton) if b.objectName().startswith("RibbonCmd_")]
    assert named, "no ribbon command button carries a RibbonCmd_ object name"
    assert all(b.accessibleName() for b in named)
    assert automation_id("RibbonCmd", "quire.format.bold") == "RibbonCmd_quire_format_bold"


def test_comment_badge_sits_up_and_left_of_its_anchor(qapp) -> None:
    from atboffice.modules.presentation.models.comment import Comment
    from atboffice.modules.presentation.views.comment_overlay import CommentMarkerItem

    marker = CommentMarkerItem(Comment(id="c1", author_id="a", text="hi", x=0.0, y=0.0))
    box = marker.boundingRect()
    assert box.right() <= 2.0 and box.bottom() <= 2.0

    img = QImage(80, 80, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.translate(QPointF(40, 40))  # the anchor
    marker.paint(p, None, None)
    p.end()
    # Nothing is painted over the shape below and right of the anchor.
    below_right = QRectF(43, 43, 30, 30)
    for y in range(int(below_right.top()), int(below_right.bottom())):
        for x in range(int(below_right.left()), int(below_right.right())):
            assert QColor(img.pixel(x, y)) == QColor("#FFFFFF")
    assert QColor(img.pixel(40 - 19, 40 - 22)) != QColor("#FFFFFF")  # the bubble


def test_command_button_names_follow_the_language(ribbon, qapp) -> None:
    named = [b for b in ribbon.findChildren(QToolButton) if b.objectName().startswith("RibbonCmd_")]
    before = {b.objectName(): b.accessibleName() for b in named}
    load_locale("en")
    qapp.processEvents()
    after = {
        b.objectName(): b.accessibleName()
        for b in ribbon.findChildren(QToolButton)
        if b.objectName().startswith("RibbonCmd_")
    }
    changed = [k for k in before if k in after and before[k] != after[k]]
    assert changed, "no ribbon command button changed its spoken name with the language"
    assert all(after.values())
