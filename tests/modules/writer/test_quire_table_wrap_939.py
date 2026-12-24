# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table text wrapping, AutoFit to contents, and the options of floating objects (#939)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialogButtonBox

from atboffice.core import i18n
from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.writer.dialogs.table_positioning import TablePositioningDialog
from atboffice.modules.writer.dialogs.table_properties import TablePropertiesDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.io.html_io import read_html
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table, merge_cells
from atboffice.modules.writer.views import layout_options
from atboffice.modules.writer.views.canvas_object_commands import (
    anchor_tops,
    apply_format_object_settings,
)

TEXT = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "


def _table(*rows: tuple[str, ...], auto: bool = True) -> Table:
    table = create_simple_table(len(rows), len(rows[0]), width=300.0)
    for row, texts in zip(table.rows, rows, strict=True):
        for cell, text in zip(row.cells, texts, strict=True):
            cell.blocks = [Paragraph(runs=[TextItem(text)])]
    if auto:
        table.tbl_pr.layout, table.tbl_pr.w, table.tbl_pr.w_type = "autofit", 0.0, "auto"
    return table


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


@pytest.fixture
def view_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(*blocks):
        view = WriterCanvasView()
        qtbot.addWidget(view)
        view.resize(1000, 1000)
        view.set_document(_doc(*blocks))
        view.show()
        return view

    return make


# -- AutoFit --------------------------------------------------------------------------


def test_automatic_columns_are_as_wide_as_their_text() -> None:
    layout = layout_table(_table(("a", "a longer text"), ("b", "c")), 400.0, Document())
    assert layout.grid[0] < 30.0 < layout.grid[1] < 120.0
    assert all(len(c.paragraphs_layout[0].lines) == 1 for r in layout.rows for c in r.cells)


def test_long_text_shares_the_width_and_long_words_stay_whole() -> None:
    layout = layout_table(_table((TEXT * 5, "Incomprehensibilities")), 300.0, Document())
    assert sum(layout.grid) == pytest.approx(300.0, abs=0.1)
    assert layout.grid[0] > layout.grid[1]
    assert len(layout.rows[0].cells[1].paragraphs_layout[0].lines) == 1


def test_a_word_in_two_formats_stays_whole() -> None:
    table = _table((TEXT * 5, ""))
    table.rows[0].cells[1].blocks[0].runs = [TextItem("Incomprehen"), TextItem("sibilities")]
    table.rows[0].cells[1].blocks[0].runs[1].r_pr.b = True
    layout = layout_table(table, 300.0, Document())
    assert len(layout.rows[0].cells[1].paragraphs_layout[0].lines) == 1


def test_merged_and_nested_cells_count() -> None:
    table = _table(("a heading over both columns", ""), ("x", "y"))
    merge_cells(table, 0, 0, 0, 1)
    layout = layout_table(table, 400.0, Document())
    assert len(layout.rows[0].cells[0].paragraphs_layout[0].lines) == 1

    outer = _table(("", "x"))
    outer.rows[0].cells[0].blocks = [_table(("some words", "and more words")), Paragraph()]
    layout = layout_table(outer, 400.0, Document())
    inner = layout.rows[0].cells[0].block_layouts[0]
    assert all(len(c.paragraphs_layout[0].lines) == 1 for c in inner.rows[0].cells)


@pytest.mark.parametrize("kind", ["fixed", "dxa", "pct", "cell width"])
def test_tables_with_a_stated_width_keep_their_columns(kind) -> None:
    table = _table(("a", "a longer text"))
    pr = table.tbl_pr
    if kind == "fixed":
        pr.layout = "fixed"
    elif kind == "dxa":
        pr.w, pr.w_type = 300.0, "dxa"
    elif kind == "pct":
        pr.w, pr.w_type = 5000.0, "pct"
    else:
        table.rows[0].cells[0].tc_pr.w = 150.0
    width = 400.0 if kind == "pct" else 300.0
    assert layout_table(table, 400.0, Document()).grid == pytest.approx([width / 2] * 2)


def test_dragging_a_border_of_an_automatic_table_states_the_widths(view_of, qtbot) -> None:
    table = _table(("some words", "a longer text"), ("b", "c"))
    view = view_of(Paragraph(runs=[TextItem("above")]), table, Paragraph())
    page = view.pagination.pages[0]
    frag = page.regions[0].columns[0].fragments[1]
    shown = list(frag.table_layout.grid)
    origin = view.canvas_to_viewport(view.page_rect_canvas(0).topLeft())
    at = QPoint(
        round(origin.x() + view.pt_to_px(page.body_left + frag.table_layout.x + shown[0])),
        round(origin.y() + view.pt_to_px(page.body_top + frag.top + 8.0)),
    )
    left = Qt.MouseButton.LeftButton
    qtbot.mousePress(view.viewport(), left, pos=at)
    qtbot.mouseRelease(view.viewport(), left, pos=at + QPoint(round(view.pt_to_px(40.0)), 0))
    grid = view.pagination.pages[0].regions[0].columns[0].fragments[1].table_layout.grid
    assert grid[0] == pytest.approx(shown[0] + 40.0, abs=1.5)
    assert grid[1] == pytest.approx(shown[1], abs=0.1)


def test_even_columns_and_html_widths_are_kept(view_of) -> None:
    table = _table(("a", "a longer text"))
    view = view_of(table, Paragraph())
    shown = view.pagination.pages[0].regions[0].columns[0].fragments[0].table_layout.grid
    view.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    view.distribute_table_cols()
    table = view.doc.main.blocks[0]
    even = layout_table(table, 400.0, Document()).grid
    assert even == pytest.approx([sum(shown) / 2] * 2, abs=0.1)

    html = '<table><tr><td width="100pt">a</td><td width="200pt">b</td></tr></table>'
    table = next(b for b in read_html(html).main.blocks if isinstance(b, Table))
    assert layout_table(table, 400.0, Document()).grid == pytest.approx([100.0, 200.0])


# -- Table Properties -----------------------------------------------------------------


def test_text_wrapping_makes_a_table_float_and_back(qtbot, tmp_path) -> None:
    table = _table(("a", "b"), auto=False)
    dlg = TablePropertiesDialog(table=table)
    qtbot.addWidget(dlg)
    assert not dlg.btn_positioning.isEnabled()
    dlg.radio_align_center.setChecked(True)
    dlg.radio_wrap_around.setChecked(True)
    assert dlg.btn_positioning.isEnabled() and not dlg.spin_table_indent.isEnabled()
    dlg.apply_to_table(table)
    assert table.tbl_pr.tblp == {
        "leftFromText": "180",
        "rightFromText": "180",
        "vertAnchor": "text",
        "tblpY": "1",
        "tblpXSpec": "center",
    }
    path = tmp_path / "t.docx"
    write_docx(_doc(table, Paragraph()), path)
    back = read_docx(path).main.blocks[0]
    assert back.tbl_pr.tblp == table.tbl_pr.tblp

    dlg = TablePropertiesDialog(table=back)
    qtbot.addWidget(dlg)
    assert dlg.radio_wrap_around.isChecked()
    dlg.radio_wrap_none.setChecked(True)
    dlg.apply_to_table(back)
    assert back.tbl_pr.tblp is None


def test_ok_without_changes_keeps_the_position_as_it_was(qtbot) -> None:
    table = _table(("a", "b"), auto=False)
    position = {"horzAnchor": "page", "vertAnchor": "page", "tblpX": "1441", "tblpY": "2000"}
    table.tbl_pr.tblp, table.tbl_pr.overlap = dict(position), "never"
    dlg = TablePropertiesDialog(table=table)
    qtbot.addWidget(dlg)
    dlg.apply_to_table(table)
    assert (table.tbl_pr.tblp, table.tbl_pr.overlap) == (position, "never")


@pytest.mark.parametrize("jc", ["start", "both"])
def test_other_alignments_do_not_move_a_floating_table(qtbot, jc) -> None:
    table = _table(("a", "b"), auto=False)
    table.tbl_pr.jc, table.tbl_pr.tblp = jc, {"vertAnchor": "text", "tblpX": "2000"}
    dlg = TablePropertiesDialog(table=table)
    qtbot.addWidget(dlg)
    dlg.apply_to_table(table)
    assert table.tbl_pr.tblp == {"vertAnchor": "text", "tblpX": "2000"}


def test_ok_without_changes_keeps_columns_of_automatic_cells(qtbot) -> None:
    table = _table(("a", "b", "c"))
    for cell in table.rows[0].cells:
        cell.tc_pr.w, cell.tc_pr.w_type = 144.0, "auto"
    before = layout_table(table, 400.0, Document()).grid
    dlg = TablePropertiesDialog(table=table, shown_grid=before)
    qtbot.addWidget(dlg)
    dlg.apply_to_table(table)
    assert layout_table(table, 400.0, Document()).grid == before


def test_format_object_starts_from_the_simple_position(qtbot) -> None:
    shape = _shape()
    fp = shape.float_pr
    fp.use_simple_pos, fp.simple_pos = True, (300.0, 200.0)
    dlg = FormatObjectDialog(shape)
    qtbot.addWidget(dlg)
    apply_format_object_settings(shape, dlg.get_settings())
    assert fp.use_simple_pos
    dlg.spin_pos_h.setValue(dlg.spin_pos_h.value() + 10.0)
    apply_format_object_settings(shape, dlg.get_settings())
    assert not fp.use_simple_pos
    assert (fp.pos_h.rel, fp.pos_h.offset) == ("page", 310.0)
    assert (fp.pos_v.rel, fp.pos_v.offset) == ("page", 200.0)


def test_positioning_edits_only_what_was_changed(qtbot) -> None:
    position = {"vertAnchor": "text", "tblpX": "1441", "tblpY": "1", "leftFromText": "181"}
    dlg = TablePositioningDialog(None, position, "never")
    qtbot.addWidget(dlg)
    assert dlg.get_position() == (position, "never")
    assert dlg.chk_move.isChecked() and not dlg.chk_overlap.isChecked()

    dlg.combo_place_h.setCurrentIndex(dlg.combo_place_h.findData("right"))
    assert not dlg.spin_h.isEnabled()
    dlg.combo_anchor_h.setCurrentIndex(dlg.combo_anchor_h.findData("margin"))
    dlg.chk_move.setChecked(False)
    dlg.spin_v.setValue(36.0)
    dlg.dist_spins[0].setValue(9.0)
    dlg.chk_overlap.setChecked(True)
    assert dlg.get_position() == (
        {
            "horzAnchor": "margin",
            "vertAnchor": "page",
            "tblpXSpec": "right",
            "tblpY": "720",
            "leftFromText": "181",
            "topFromText": "180",
        },
        "overlap",
    )


def test_a_width_given_to_an_automatic_table_keeps_the_other_columns(qtbot) -> None:
    table = _table(("a", "a longer text"))
    shown = layout_table(table, 400.0, Document()).grid
    dlg = TablePropertiesDialog(table=table, col_idx=0, shown_grid=shown)
    qtbot.addWidget(dlg)
    assert not dlg.check_col_width.isChecked()
    assert dlg.spin_col_width.value() == pytest.approx(shown[0], abs=0.01)
    dlg.apply_to_table(table)
    assert layout_table(table, 400.0, Document()).grid == shown
    dlg.check_col_width.setChecked(True)
    dlg.spin_col_width.setValue(90.0)
    dlg.apply_to_table(table)
    assert layout_table(table, 400.0, Document()).grid == pytest.approx([90.0, shown[1]], abs=0.1)


def test_the_window_opens_the_dialog_for_the_table_at_the_caret(qtbot, monkeypatch) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.insert_table(1, 1, fit="contents")
    canvas.insert_table(1, 1)

    def accept(dlg) -> int:
        dlg.radio_wrap_around.setChecked(True)
        return 1

    monkeypatch.setattr(TablePropertiesDialog, "exec", accept)
    dlg = win.open_table_properties_dialog()  # the nested table cannot float
    assert not dlg.group_table_wrap.isEnabled()
    outer = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    canvas.controller.set_pos(DocPos(outer.rows[0].cells[0].blocks[0].id, 0))
    dlg = win.open_table_properties_dialog()
    assert dlg.group_table_wrap.isEnabled()
    outer = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert outer.tbl_pr.tblp is not None
    win.set_modified(False)
    win.close()


# -- Format Object and Layout Options ---------------------------------------------------


def _shape(wrap: WrapMode = WrapMode.SQUARE) -> ShapeItem:
    shape = ShapeItem(id=7, name="Shape 7", width=80.0, height=50.0)
    shape.float_pr = FloatProperties(
        wrap=wrap, pos_h=PositionH(offset=50.0), pos_v=PositionV(offset=20.0)
    )
    return shape


@pytest.mark.parametrize(
    ("mode", "enabled"),
    [
        (WrapMode.INLINE, (False, False, False, False)),
        (WrapMode.SQUARE, (True, True, True, True)),
        (WrapMode.TIGHT, (True, True, True, True)),
        (WrapMode.THROUGH, (True, True, True, True)),
        (WrapMode.TOP_BOTTOM, (True, True, False, False)),
        (WrapMode.BEHIND, (False, False, False, False)),
        (WrapMode.IN_FRONT, (False, False, False, False)),
    ],
)
def test_distances_are_enabled_where_text_wraps(qtbot, mode, enabled) -> None:
    dlg = FormatObjectDialog(_shape())
    qtbot.addWidget(dlg)
    dlg.combo_wrap.setCurrentIndex(dlg.combo_wrap.findData(mode.value))
    assert tuple(s.isEnabled() for s in dlg.dist_spins) == enabled
    assert dlg.chk_lock_anchor.isEnabled() == (mode is not WrapMode.INLINE)


def test_anchor_options_are_read_and_applied(qtbot) -> None:
    shape = _shape()
    shape.float_pr.locked = True
    dlg = FormatObjectDialog(shape, tops=(300.0, 280.0))
    qtbot.addWidget(dlg)
    boxes = (
        dlg.chk_move_with_text,
        dlg.chk_lock_anchor,
        dlg.chk_allow_overlap,
        dlg.chk_layout_in_cell,
    )
    assert [b.isChecked() for b in boxes] == [True, True, True, True]
    for box in boxes:
        box.setChecked(False)
    apply_format_object_settings(shape, dlg.get_settings())
    fp = shape.float_pr
    assert (fp.locked, fp.allow_overlap, fp.layout_in_cell) == (False, False, False)
    assert (fp.pos_v.rel, fp.pos_v.offset) == ("page", 300.0)
    dlg.chk_move_with_text.setChecked(True)
    apply_format_object_settings(shape, dlg.get_settings())
    assert (fp.pos_v.rel, fp.pos_v.offset) == ("paragraph", 20.0)


def test_layout_options_fix_the_object_where_it_is(view_of, monkeypatch) -> None:
    shape = _shape()
    para = Paragraph(runs=[shape, TextItem(TEXT * 4)])
    view = view_of(Paragraph(runs=[TextItem(TEXT)]), para)
    view.select_float(0, shape)

    def entry(text: str):
        return next(a for a in layout_options.build_menu(view).actions() if a.text() == text)

    top = view._selected_float_box()[1].y
    assert entry("随文字移动").isChecked()
    entry("在页面上的位置固定").trigger()
    item = view.selected_float()
    assert (item.float_pr.pos_v.rel, item.float_pr.pos_v.offset) == ("page", top)
    assert view._selected_float_box()[1].y == top
    assert entry("在页面上的位置固定").isChecked()
    entry("随文字移动").trigger()
    fp = view.selected_float().float_pr
    assert (fp.pos_v.rel, fp.pos_v.offset) == ("paragraph", pytest.approx(20.0, abs=0.05))
    view.undo()
    assert view.selected_float().float_pr.pos_v.rel == "page"

    opened = []
    monkeypatch.setattr(FormatObjectDialog, "exec", lambda dlg: opened.append(dlg._tops) or 0)
    entry("查看更多...").trigger()
    assert opened == [anchor_tops(view, view.selected_float())]


def test_the_dialogs_follow_the_language(qtbot) -> None:
    manager = i18n.get_i18n_manager()
    before = manager.current_locale
    position, table = TablePositioningDialog(), TablePropertiesDialog(table=_table(("a",)))
    options = FormatObjectDialog(_shape())
    for dlg in (position, table, options):
        qtbot.addWidget(dlg)
    try:
        manager.set_locale("en")
        for dlg in (position, table, options):
            dlg.retranslate_ui()
        assert position.windowTitle() == "Table Positioning"
        assert position.chk_overlap.text() == "Allo&w overlap"
        assert position.button_box.button(QDialogButtonBox.StandardButton.Ok).text() == "OK"
        assert table.btn_positioning.text() == "&Positioning..."
        assert options.chk_layout_in_cell.text() == "Layout in table &cell"
    finally:
        manager.set_locale(before)
