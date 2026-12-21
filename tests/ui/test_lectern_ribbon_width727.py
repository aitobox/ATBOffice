"""#727: the PowerPoint 2010 controls must not widen the Lectern Home tab."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QToolButton

from atboffice.core.settings import AppSettings
from atboffice.ui.components.ribbon_bar import RibbonItemSpec
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture()
def lectern(qapp: QApplication):
    AppSettings.reset_instance()
    win = LecternWindow()
    win.set_theme("apple", style="ribbon")
    win.show()
    qapp.processEvents()
    try:
        yield win
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
        AppSettings.reset_instance()


def _paragraph_group(win):
    rb = win.ribbon_bar
    return next(g for g in rb.spec.tabs[0].groups if g.label == "段落")


def test_paragraph_group_keeps_two_rows_and_shows_every_command(lectern) -> None:
    group = _paragraph_group(lectern)
    rows = [it for it in group.items if isinstance(it, RibbonItemSpec) and it.row]
    assert len(rows) == 2, "a third row starts a new column and widens the Home tab"
    rb = lectern.ribbon_bar
    live = next(g for g in rb.groups_for_tab("home") if g.group_spec.label == "段落")
    shown = {
        b.objectName()
        for b in live.findChildren(QToolButton)
        if b.isVisibleTo(live) and b.objectName().startswith("RibbonCmd_")
    }
    # These #727 commands are registered before the ribbon is built, so their
    # buttons are offered, not hidden as unhandled.
    for cmd in ("alignDistributed", "convertToSmartArt", "textColumnsMenu", "alignTextMenu"):
        assert f"RibbonCmd_{cmd}" in shown, cmd


def test_drawing_order_commands_live_in_arrange(lectern) -> None:
    rb = lectern.ribbon_bar
    drawing = next(g for g in rb.spec.tabs[0].groups if g.label == "绘图")
    flat = {it if isinstance(it, str) else it.cmd for it in drawing.items}
    assert "arrangeMenu" in flat
    assert "bringFront" not in flat and "sendBack" not in flat
    arrange = rb.findChild(QToolButton, "RibbonCmd_arrangeMenu")
    titles = []
    for act in arrange.menu().actions():
        titles.append(act.text())
        if act.menu() is not None:
            titles += [a.text() for a in act.menu().actions()]
    reg = lectern.action_registry
    assert reg.get_action("bringFront").text() in titles


def test_compact_drop_buttons_are_icon_wide(lectern) -> None:
    rb = lectern.ribbon_bar
    cols = rb.findChild(QToolButton, "RibbonCmd_textColumnsMenu")
    arrange = rb.findChild(QToolButton, "RibbonCmd_arrangeMenu")
    assert cols is not None and arrange is not None
    assert cols.minimumWidth() == 28  # compact
    assert arrange.minimumWidth() == 36  # ordinary small drop keeps room for its arrow
    assert cols.menu() is not None


def test_wordart_justify_lives_on_the_wordart_tab(lectern) -> None:
    rb = lectern.ribbon_bar

    def cmds(tab) -> set[str]:
        out: set[str] = set()
        for g in tab.groups:
            for it in g.items:
                if isinstance(it, str):
                    out.add(it)
                elif it.row:
                    out |= {x if isinstance(x, str) else (x.cmd or "") for x in it.row}
                elif it.cmd:
                    out.add(it.cmd)
        return out

    assert "wa_align_justify" not in cmds(rb.spec.tabs[0])
    wordart = [t for cs in rb.spec.contextual for t in cs.tabs if t.tab_id == "wordartFormat"]
    assert wordart and "wa_align_justify" in cmds(wordart[0])
