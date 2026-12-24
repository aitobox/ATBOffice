# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What Quire, Ledger and Lectern share looks and works the same in each of them."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMenu, QWidget

from atboffice.core.settings import AppSettings
from atboffice.drawing.shape_gallery import GALLERY_SHAPES, SHAPE_GALLERY
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.views.shape_item import _draw_crisp_rule
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.writer.commands.links import link_at
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.dialogs.font_dialog import FontDialog
from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog
from atboffice.modules.writer.dialogs.paste_special_dialog import PasteSpecialDialog
from atboffice.modules.writer.dialogs.reference_dialogs import HyperlinkDialog
from atboffice.modules.writer.models.document import Table
from atboffice.modules.writer.models.position import DocPos
from atboffice.ui.components.style_drops import DRAWING_DROPS
from atboffice.ui.components.table_tools import (
    AUTOFIT_ITEMS,
    CELL_ALIGNMENTS,
    DELETE_ITEMS,
    TABLE_OPTION_ORDER,
)
from atboffice.ui.dialogs.zoom_dialog import ZoomDialog
from atboffice.ui.shell import (
    lectern_format_tools,
    lectern_table_tools,
    ledger_ribbon_tools,
    quire_comment_tools,
    quire_object_tools,
)
from atboffice.ui.shell.lectern_ribbon_actions import build_line_spacing_menu
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from tests.writer.quire_command_helpers import make_document

ACCEPTED = QDialog.DialogCode.Accepted


@pytest.fixture(autouse=True)
def _fresh_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


@pytest.fixture
def windows(qtbot):
    made = []

    def make(cls):
        win = cls()
        qtbot.addWidget(win)
        made.append(win)
        return win

    yield make
    for win in made:
        win.set_modified(False)
        win.close()


def _canvas(quire):
    return quire.writer_view.canvas_view


def _slide(lectern):
    return lectern.presentation.slides[lectern.presentation_view.workspace.current_slide_index]


def _item(quire):
    """The only object in the document."""
    (found,) = [item for _p, item in anchored_objects(_canvas(quire).doc)]
    return found


def _shape_named(aid: str):
    return next(s for s in GALLERY_SHAPES if s.aid == aid)


def _on_slide(lectern, **values) -> Shape:
    """A selected box with text on the slide."""
    shape = Shape(id="box", type="shape", geom="rect", x=100, y=100, w=300, h=80, **values)
    shape.text = shape.text or TextBody.from_text("Hello world")
    _slide(lectern).add_shape(shape)
    lectern.lectern_commands.refresh(["box"])
    return shape


def _box(lectern) -> Shape:
    return next(s for s in _slide(lectern).shapes if s.id == "box")


def _texts(menu: QMenu) -> list[str]:
    """The entries of ``menu``, submenus with theirs."""
    out = []
    for action in menu.actions():
        out.append(action.text())
        if action.menu() is not None:
            out.extend(f"{action.text()} > {a.text()}" for a in action.menu().actions())
    return out


def _pick(menu: QMenu, text: str) -> None:
    next(a for a in menu.actions() if a.text() == text).trigger()


# -- tables ----------------------------------------------------------------------------


@pytest.mark.parametrize("fit", ["fixed", "contents", "window"])
def test_lectern_inserts_a_table_with_quires_dialog(windows, monkeypatch, fit):
    lectern = windows(LecternWindow)

    def choose(dialog):
        dialog.spin_cols.setValue(4)
        dialog.spin_rows.setValue(3)
        getattr(dialog, f"radio_{fit}").setChecked(True)
        return ACCEPTED

    monkeypatch.setattr(InsertTableDialog, "exec", choose)
    lectern.action_registry.trigger_action("insertTable")
    table = next(s for s in _slide(lectern).shapes if s.tbl)
    assert (len(table.tbl["rows"]), len(table.tbl["cols"])) == (3, 4)
    assert table.x + table.w <= lectern.presentation.w + 0.01
    if fit == "fixed":
        assert table.tbl["cols"] == pytest.approx([72.0] * 4)
    lectern.undo()
    assert not any(s.tbl for s in _slide(lectern).shapes)


def test_the_remembered_table_size_is_kept_per_editor(qtbot):
    first = InsertTableDialog(app="lectern")
    qtbot.addWidget(first)
    first.spin_cols.setValue(7)
    first.radio_contents.setChecked(True)
    first.check_remember.setChecked(True)
    first.accept()
    again, other = InsertTableDialog(app="lectern"), InsertTableDialog(app="quire")
    qtbot.addWidget(again)
    qtbot.addWidget(other)
    assert again.get_dimensions()[::2] == (7, "contents") and again.check_remember.isChecked()
    assert other.get_dimensions()[0] == 5 and not other.check_remember.isChecked()
    again.check_remember.setChecked(False)
    again.accept()
    forgotten = InsertTableDialog(app="lectern")
    qtbot.addWidget(forgotten)
    assert forgotten.get_dimensions()[0] == 5


def test_typing_and_tab_work_in_a_new_table_wherever_the_focus_was(windows, qtbot):
    lectern = windows(LecternWindow)
    lectern.show()
    lectern.presentation_view.workspace.notes_pane.editor.setFocus()
    lectern_table_tools.insert_table(lectern, 2, 2)
    canvas = lectern.presentation_view.workspace.canvas_view
    assert lectern.focusWidget() is canvas or canvas.isAncestorOf(lectern.focusWidget())
    lectern.activateWindow()
    qtbot.waitUntil(canvas.hasFocus)
    keys = (Qt.Key.Key_Tab, Qt.Key.Key_Tab, Qt.Key.Key_Tab, Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
    for text, then in zip("abcde", keys, strict=True):
        QTest.keyClicks(canvas, text)
        QTest.keyClick(canvas, then)
    lectern.flush_pending_edits()
    tbl = next(s for s in _slide(lectern).shapes if s.tbl).tbl
    cells = [
        [table_ops.cell_plain_text(tbl, r, c) for c in (0, 1)] for r in range(len(tbl["rows"]))
    ]
    assert cells == [["a", "b"], ["c", "d"], ["e", ""]]  # Tab in the last cell adds a row


@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_table_borders_are_drawn_on_the_table(qtbot, scale):
    """Inside a window, or on a dense screen, the rules moved away from their cells."""

    class Page(QWidget):
        def paintEvent(self, _event):  # noqa: N802
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor("white"))
            assert _draw_crisp_rule(painter, QColor("black"), 2.0, QPointF(10, 20), QPointF(60, 20))
            painter.end()

    window = QWidget()
    qtbot.addWidget(window)
    window.resize(200, 200)
    page = Page(window)
    page.setGeometry(50, 70, 100, 60)
    image = QImage(int(200 * scale), int(200 * scale), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(scale)
    image.fill(QColor("white"))
    window.render(image)
    dark = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y) == QColor("black")
    ]
    left, top = min(dark)
    right, bottom = max(dark)
    expected = [int(v * scale) for v in (60, 89, 110, 91)]
    assert [left, top, right + 1, bottom + 1] == expected


def test_a_cancelled_dialog_inserts_nothing(windows, monkeypatch):
    monkeypatch.setattr(InsertTableDialog, "exec", lambda _d: QDialog.DialogCode.Rejected)
    for cls in (QuireWindow, LecternWindow):
        win = windows(cls)
        win.action_registry.trigger_action("insertTable")
        if cls is LecternWindow:
            assert not any(s.tbl for s in _slide(win).shapes)
        else:
            assert not any(isinstance(b, Table) for b in _canvas(win).doc.main.blocks)


@pytest.mark.parametrize("cls", [QuireWindow, LecternWindow])
def test_table_tools_are_the_same(windows, cls):
    win = windows(cls)
    ids = (
        *TABLE_OPTION_ORDER,
        *(aid for aid, *_rest in (*AUTOFIT_ITEMS, *CELL_ALIGNMENTS, *DELETE_ITEMS)),
    )
    assert [aid for aid in ids if not win.action_registry.has_command(aid)] == []


def test_lectern_table_tools_work_on_the_picked_cells(windows):
    lectern = windows(LecternWindow)
    lectern_table_tools.insert_table(lectern, 2, 2)
    reg = lectern.action_registry

    def tbl():
        return next(s for s in _slide(lectern).shapes if s.tbl).tbl

    reg.trigger_action("cellAlignMiddleCenter")
    assert tbl()["rows"][0]["cells"][0]["tx"].paragraphs[0].props["algn"] == "ctr"
    reg.trigger_action("tableTotalRow")
    assert tbl()["lastRow"] and reg.get_action("tableTotalRow").isChecked()
    reg.trigger_action("tbl_delete_table")
    assert not any(s.tbl for s in _slide(lectern).shapes)


# -- zoom ------------------------------------------------------------------------------


def _zoom_of(win) -> float:
    if isinstance(win, QuireWindow):
        return _canvas(win).zoom
    if isinstance(win, LedgerWindow):
        return win.spreadsheet_view.grid.zoom
    return win.presentation_view.workspace.canvas_view.zoom


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_every_editor_has_the_same_zoom_dialog(windows, monkeypatch, cls):
    win, seen = windows(cls), []

    def choose(dialog):
        seen.append(list(dialog.preset_radios))
        dialog.spin.setValue(130)
        return ACCEPTED

    monkeypatch.setattr(ZoomDialog, "exec", choose)
    win.show_zoom_dialog()
    assert len(seen) == 1 and {200, 100, 50} <= set(seen[0])
    assert _zoom_of(win) == pytest.approx(1.3)


def test_a_typed_zoom_replaces_the_preset_and_the_fit(qtbot):
    dialog = ZoomDialog(100, fits=(("width", "页宽"),), fit="width")
    qtbot.addWidget(dialog)
    assert dialog.choice() == "width"
    dialog.spin.setValue(137)
    assert dialog.choice() == 137
    preset = next(iter(dialog.preset_radios))
    dialog.preset_radios[preset].setChecked(True)
    assert dialog.choice() == preset


# -- shapes ----------------------------------------------------------------------------


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_the_shape_gallery_is_the_same_and_every_shape_can_be_drawn(windows, monkeypatch, cls):
    win, menus = windows(cls), []
    monkeypatch.setattr(QMenu, "popup", lambda menu, *_a: menus.append(menu))
    win.choose_shape()
    (menu,) = menus
    names = [name for name, _group in SHAPE_GALLERY]
    assert [a.text() for a in menu.actions()][: len(names)] == names
    shapes = [a for sub in menu.actions() if sub.menu() for a in sub.menu().actions()]
    assert [a.text() for a in shapes] == [s.label for s in GALLERY_SHAPES]
    for action in shapes:
        action.trigger()


def test_an_arrow_is_a_line_with_a_head_everywhere(windows):
    arrow = _shape_named("ashape_line_arrow")
    quire = windows(QuireWindow)
    _canvas(quire).insert_shape(arrow.geom, 0, (100.0, 200.0, 80.0, 40.0), arrows=arrow.arrows)
    item = _item(quire)
    assert item.geometry == "line" and item.line.tail and not item.line.head

    lectern = windows(LecternWindow)
    lectern.draw_gallery_shape(arrow)
    tool = lectern.presentation_view.workspace.scene.current_tool
    assert (tool["kind"], bool(tool.get("tail")), bool(tool.get("head"))) == ("line", True, False)


# -- the Format tabs -------------------------------------------------------------------


def _with_object(windows, cls):
    win = windows(cls)
    if cls is QuireWindow:
        canvas = _canvas(win)
        canvas.insert_shape("rect", 0, (100.0, 200.0, 80.0, 40.0))
        canvas._select_many([(0, _item(win))])
    elif cls is LedgerWindow:
        obj = FloatingObject(
            id=7,
            name="box",
            kind="rect",
            from_point=CellAnchorPoint(col=1, row=1),
            to_point=CellAnchorPoint(col=4, row=9),
        )
        win.spreadsheet_view.object_layer.add_object(obj)
        win.spreadsheet_view.object_layer.select_object(obj)
    else:
        _on_slide(win)
    return win


def _menus(win) -> tuple[QMenu, QMenu, QMenu]:
    """The fill, outline and effects menus of the selected object."""
    if isinstance(win, LecternWindow):
        tools = lectern_format_tools
        return (
            tools.build_fill_menu(win),
            tools.build_border_menu(win),
            tools.build_effects_menu(win),
        )
    tools = quire_object_tools if isinstance(win, QuireWindow) else ledger_ribbon_tools
    return tools.fill_menu(win)(), tools.outline_menu(win)(), tools.effects_menu(win)()


def _look(win) -> tuple[str, str, float]:
    if isinstance(win, QuireWindow):
        item = _item(win)
        return item.fill.color, item.line.color, item.line.width
    if isinstance(win, LedgerWindow):
        obj = win.spreadsheet_view.object_layer.objects[0]
        return obj.fill_color, obj.line_color, obj.line_width
    shape = _box(win)
    return shape.fill.color, shape.line.color, shape.line.width


def test_fill_outline_and_effects_offer_the_same_choices(windows):
    offered = [
        [_texts(menu) for menu in _menus(_with_object(windows, cls))]
        for cls in (QuireWindow, LedgerWindow, LecternWindow)
    ]
    assert offered[0] == offered[1] == offered[2]
    assert "粗细 > 3 磅" in offered[0][1] and "虚线线型 > 圆点" in offered[0][1]
    assert "箭头 > 终点箭头" in offered[0][1]


def _drop(win, aid: str) -> QMenu:
    """The menu of a drop-down of the Drawing toolbar."""
    menus = win.toolbars["drawing"].findChildren(QMenu)
    return next(m for m in menus if m.property("drop_aid") == aid)


def _checked(win, aid: str) -> list[str]:
    menu = _drop(win, aid)
    menu.aboutToShow.emit()
    return [a.text() for a in menu.actions() if a.isChecked()]


def test_the_drawing_toolbars_offer_what_the_ribbon_menus_do(windows):
    offered = []
    for cls in (QuireWindow, LedgerWindow, LecternWindow):
        win = _with_object(windows, cls)
        offered.append({drop.aid: _texts(_drop(win, drop.aid)) for drop in DRAWING_DROPS})
        _fill, outline, effects = (_texts(menu) for menu in _menus(win))
        for aid, submenu in (
            ("draw_line_style", "粗细"),
            ("draw_dash_style", "虚线线型"),
            ("draw_arrow_style", "箭头"),
        ):
            ribbon = [t.split(" > ")[1] for t in outline if t.startswith(f"{submenu} > ")]
            assert offered[-1][aid] == ribbon
        shadows = offered[-1]["draw_shadow_style"]
        assert shadows[0] == "无阴影" and set(shadows[1:]) < set(effects)
    assert offered[0] == offered[1] == offered[2]


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_the_drawing_toolbar_styles_the_object_and_checks_its_look(windows, cls):
    win = _with_object(windows, cls)
    run = win.action_registry.trigger_action
    run("draw_weight_225")
    run("draw_dash_sysdash")
    run("draw_shadow_center")
    assert _look(win)[2] == 2.25
    assert _checked(win, "draw_line_style") == ["2.25 磅"]
    assert _checked(win, "draw_dash_style") == ["方点"]
    assert _checked(win, "draw_shadow_style") == ["居中投影"]
    run("draw_shadow_none")
    assert _checked(win, "draw_shadow_style") == ["无阴影"]
    run("draw_weight_30")
    run("draw_line_style")  # the drop-down's own action repeats the last choice
    assert _look(win)[2] == 3.0
    _undo(win)
    _undo(win)
    assert _checked(win, "draw_line_style") == ["2.25 磅"]


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_arrows_are_for_lines(windows, cls):
    win = _with_object(windows, cls)
    win.action_registry.trigger_action("draw_arrow_end")
    assert win.statusBar().currentMessage() == "箭头样式仅适用于线条和连接符"
    arrows = next(a for a in _menus(win)[1].actions() if a.text() == "箭头")
    assert not arrows.isEnabled() and _checked(win, "draw_arrow_style") == []
    _make_line(win)
    win.action_registry.trigger_action("draw_arrow_both")
    assert _checked(win, "draw_arrow_style") == ["双向箭头"]
    arrows = next(a for a in _menus(win)[1].actions() if a.text() == "箭头")
    assert [a.text() for a in arrows.menu().actions() if a.isChecked()] == ["双向箭头"]
    _undo(win)
    assert _checked(win, "draw_arrow_style") == ["无箭头"]


def _undo(win) -> None:
    win.undo()
    if isinstance(win, LecternWindow):  # its undo ends the selection
        win.lectern_commands.refresh(["box"])


def _make_line(win) -> None:
    if isinstance(win, QuireWindow):
        _item(win).geometry = "line"
    elif isinstance(win, LedgerWindow):
        win.spreadsheet_view.object_layer.objects[0].geometry = "line"
    else:
        _box(win).geom = "line"


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_the_choices_change_the_object_and_are_checked_after(windows, cls):
    win = _with_object(windows, cls)
    _pick(_menus(win)[0], "红色")
    _pick(_menus(win)[1], "蓝色")
    weights = next(a.menu() for a in _menus(win)[1].actions() if a.text() == "粗细")
    _pick(weights, "3 磅")
    fill, line, width = _look(win)
    assert (fill.upper(), line.upper(), width) == ("#C00000", "#0070C0", 3.0)
    checked = [a.text() for a in _menus(win)[0].actions() if a.isChecked()]
    assert checked == ["红色"]
    win.undo()
    assert _look(win)[2] != 3.0


# -- hyperlinks ------------------------------------------------------------------------


def test_quire_edits_and_removes_the_link_at_the_caret(windows, monkeypatch):
    quire = windows(QuireWindow)
    canvas = _canvas(quire)
    canvas.set_document(make_document("see the manual now"))
    para = canvas.doc.main.blocks[0]
    canvas.controller.set_pos(DocPos(para.id, 8), extend_selection=False)
    canvas.controller.set_pos(DocPos(para.id, 14), extend_selection=True)
    seen = []

    def link(dialog):
        seen.append((dialog.edit_text.text(), dialog.btn_remove.isHidden()))
        dialog.edit_address.setText("https://example.com")
        return ACCEPTED

    monkeypatch.setattr(HyperlinkDialog, "exec", link)
    quire.open_hyperlink_dialog()
    assert seen == [("manual", True)]
    canvas.controller.set_pos(DocPos(para.id, 10), extend_selection=False)

    def remove(dialog):
        seen.append((dialog.edit_address.text(), dialog.btn_remove.isHidden()))
        dialog._remove()
        return ACCEPTED

    monkeypatch.setattr(HyperlinkDialog, "exec", remove)
    quire.open_hyperlink_dialog()
    assert seen[1] == ("https://example.com", False)
    para = canvas.doc.main.blocks[0]
    assert link_at(canvas.doc, DocPos(para.id, 10)) is None


def test_lectern_links_to_a_slide_and_removes_the_link(windows, monkeypatch):
    lectern = windows(LecternWindow)
    lectern.presentation.add_slide("text")
    _on_slide(lectern)
    target = lectern.presentation.slides[1].id

    def to_slide(dialog):
        places = dialog.tree_places.topLevelItem(0)
        dialog.tab_widget.setCurrentWidget(dialog.tab_doc)
        dialog.tree_places.setCurrentItem(places.child(1))
        assert places.childCount() == 2 and dialog.edit_text.isHidden()
        return ACCEPTED

    monkeypatch.setattr(HyperlinkDialog, "exec", to_slide)
    lectern.action_registry.trigger_action("hyperlink")
    assert _box(lectern).link["actions"]["click"]["slide"] == target

    def remove(dialog):
        assert dialog.tab_widget.currentWidget() is dialog.tab_doc
        dialog._remove()
        return ACCEPTED

    monkeypatch.setattr(HyperlinkDialog, "exec", remove)
    lectern.action_registry.trigger_action("hyperlink")
    assert not _box(lectern).link


# -- font, line spacing and paste ------------------------------------------------------


def _font_choice(monkeypatch, change):
    seen = []

    def choose(dialog):
        seen.append(dialog)
        change(dialog)
        return ACCEPTED

    monkeypatch.setattr(FontDialog, "exec", choose)
    return seen


def test_lecterns_font_dialog_changes_only_what_was_set(windows, monkeypatch):
    lectern = windows(LecternWindow)
    body = TextBody.from_text("Hello\nworld")
    body.paragraphs[0].runs[0].size, body.paragraphs[1].runs[0].size = 20.0, 32.0
    _on_slide(lectern, text=body)

    def change(dialog):
        assert dialog.combo_size.currentText() == ""  # the sizes differ
        for hidden in (dialog.check_hidden, dialog.check_dstrike):
            assert hidden.isHidden()
        dialog.check_superscript.setChecked(True)
        dialog.combo_underline.setCurrentIndex(dialog.combo_underline.findData("double"))

    seen = _font_choice(monkeypatch, change)
    lectern.action_registry.trigger_action("format_font")
    assert len(seen) == 1
    runs = [p.runs[0] for p in _box(lectern).text.paragraphs]
    assert [r.size for r in runs] == [20.0, 32.0]
    assert {(r.baseline, r.underline, r.u_style) for r in runs} == {(30000, True, "dbl")}


def test_lecterns_font_dialog_formats_the_selected_words(windows, monkeypatch):
    lectern = windows(LecternWindow)
    _on_slide(lectern)
    item = lectern.lectern_commands.selected_items()[0]
    item.start_text_editing()
    editor = item._text_editor
    cursor = editor.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)

    def change(dialog):
        dialog.combo_style.setCurrentIndex(2)
        dialog.check_small_caps.setChecked(True)
        dialog.combo_spacing.setCurrentIndex(1)
        dialog.spin_spacing_by.setValue(2.0)

    _font_choice(monkeypatch, change)
    lectern.action_registry.trigger_action("format_font")
    editor.commit_and_finish()
    runs = [r for p in _box(lectern).text.paragraphs for r in p.runs if r.text]
    assert [(r.text, r.bold, r.cap, r.spc) for r in runs] == [
        ("Hello", True, "small", 2.0),
        (" world", False, None, None),
    ]


def test_lectern_offers_quires_line_spacings(windows):
    lectern = windows(LecternWindow)
    _on_slide(lectern)
    menu = build_line_spacing_menu(lectern)
    assert _texts(menu)[:5] == ["1.0", "1.5", "2.0", "2.5", "3.0"]
    _pick(menu, "1.5")
    assert _box(lectern).text.paragraphs[0].props["lnSpc"] == {"pct": 150.0}
    checked = [a.text() for a in build_line_spacing_menu(lectern).actions() if a.isChecked()]
    assert checked == ["1.5"]


@pytest.mark.parametrize("fmt", ["text", "picture"])
def test_lectern_pastes_in_the_chosen_format(windows, monkeypatch, fmt):
    lectern = windows(LecternWindow)
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    mime = QMimeData()
    mime.setText("plain")
    mime.setImageData(image)
    monkeypatch.setattr(
        QGuiApplication,
        "clipboard",
        lambda: SimpleNamespace(
            mimeData=lambda *_a: mime, text=lambda *_a: "plain", image=lambda *_a: image
        ),
    )

    def choose(dialog):
        assert dialog._formats == ["picture", "text"]
        dialog.list_formats.setCurrentRow(dialog._formats.index(fmt))
        return ACCEPTED

    monkeypatch.setattr(PasteSpecialDialog, "exec", choose)
    before = len(_slide(lectern).shapes)
    lectern.action_registry.trigger_action("pasteSpecial")
    assert len(_slide(lectern).shapes) == before + 1
    pasted = _slide(lectern).shapes[-1]
    assert (pasted.type == "image") == (fmt == "picture")


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_paste_special_is_under_the_paste_button(windows, cls):
    win = windows(cls)
    win.set_theme("blue", style="ribbon")
    paste = next(
        item
        for group in win.ribbon_bar.spec.tabs[0].groups
        for item in group.items
        if getattr(item, "cmd", "") == "paste"
    )
    assert paste.split and len(paste.menu_builder().actions()) == 2


# -- comments --------------------------------------------------------------------------


def test_quire_steps_through_and_deletes_comments(windows):
    quire = windows(QuireWindow)
    canvas = _canvas(quire)
    canvas.set_document(make_document("first line", "second line", "third line"))
    for para in (0, 2):
        where = {"start": [para, 0], "end": [para, 5]}
        assert quire.run_command("quire.review.add_comment", {"text": "note", "range": where}).ok
    paras = canvas.doc.main.blocks
    canvas.controller.set_pos(DocPos(paras[1].id, 0), extend_selection=False)
    assert quire_comment_tools.current_comment(quire) is None
    quire.action_registry.trigger_action("commentNext")
    assert canvas.controller.pos.para_id == paras[2].id
    quire.action_registry.trigger_action("commentNext")  # round the end
    assert canvas.controller.pos.para_id == paras[0].id
    quire.action_registry.trigger_action("commentPrevious")
    assert canvas.controller.pos.para_id == paras[2].id
    quire.action_registry.trigger_action("commentDelete")
    left = quire_comment_tools.comment_ranges(canvas.doc)
    assert [start[0] for _cid, start, _end in left] == [0]
    quire.undo()
    assert len(quire_comment_tools.comment_ranges(canvas.doc)) == 2


@pytest.mark.parametrize("kind", ["rect", "textbox", "roundRect", "oval", "line", "arrow"])
def test_ledger_draws_the_effects_and_dashes_of_a_new_shape(windows, kind):
    """A shape has a preset geometry only once its workbook was reopened."""
    ledger = windows(LedgerWindow)
    layer = ledger.spreadsheet_view.object_layer
    end = CellAnchorPoint(col=4, row=9)
    look = {"id": 1, "name": kind, "kind": kind, "to_point": end}
    look |= {"from_point": CellAnchorPoint(col=1, row=1), "line_visible": True}

    def painted(**extra) -> QImage:
        image = QImage(120, 90, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        layer._paint_object(painter, FloatingObject(**look, **extra), QRect(30, 25, 60, 40))
        painter.end()
        return image

    plain = painted()
    assert painted(line_dash="dash", line_width=2.0) != painted(line_width=2.0)
    assert painted(glow={"rad": 8.0, "color": "#FF0000", "alpha": 0.6}) != plain
    assert painted(shadow={"dist": 6.0, "blur": 4.0, "angle": 45.0, "alpha": 0.5}) != plain


@pytest.mark.parametrize("stored", ["0563C1", "#0563C1"])
def test_quire_draws_a_link_in_its_colour(windows, stored):
    """Without the "#" the canvas could not read the colour, and drew links black."""
    assert _canvas(windows(QuireWindow))._resolve_color(stored) == QColor("#0563C1")
