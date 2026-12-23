# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire Table Tools > Layout: AutoFit, cell size, nine alignments and cell margins (#870)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.commands.tables import set_cell_text
from atboffice.modules.writer.dialogs.table_options import PT_PER_CM, TableOptionsDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Paragraph, Table, reindex
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table, merge_cells
from atboffice.ui.shell.quire_table_tools import CELL_ALIGNMENTS
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _canvas(win):
    return win.writer_view.canvas_view


def _table(win, rows: int = 3, cols: int = 3) -> Table:
    _canvas(win).insert_table(rows, cols)
    return _canvas(win).get_current_table_context()["tbl"]


def _now(win) -> Table:
    return next(b for b in _canvas(win).doc.main.blocks if isinstance(b, Table))


def _select(win, table: Table, first: tuple[int, int], last: tuple[int, int] | None = None) -> None:
    def pos(rc: tuple[int, int]) -> DocPos:
        return DocPos(table.rows[rc[0]].cells[rc[1]].blocks[0].id, 0)

    _canvas(win).controller.set_pos(pos(first))
    if last is not None:
        win.ensure_session().set_selection(pos(first), pos(last))
    win._sync_toolbar_states()


def _box(win, name: str):
    win.set_theme("blue", style="ribbon")
    from atboffice.ui.shell.quire_table_tools import cell_size_box

    return cell_size_box(win, name)(win)


def test_table_layout_tab_offers_every_word_control(quire):
    quire.set_theme("blue", style="ribbon")
    tables = next(c for c in quire.ribbon_bar.spec.contextual if c.set_id == "table")
    layout = next(t for t in tables.tabs if t.tab_id == "tableLayout")
    ids, boxes = set(), set()
    for group in layout.groups:
        for item in group.items:
            for part in getattr(item, "row", None) or (item,):
                if getattr(part, "widget_factory", None):
                    boxes.add(part.widget_factory(None).toolTip())
                else:
                    ids.add(getattr(part, "cmd", part))
    assert {a[0] for a in CELL_ALIGNMENTS} | {"tableAutofit", "tableCellMargins"} <= ids
    assert boxes == {"表格行高", "表格列宽"}
    assert all(quire.action_registry.has_command(aid) for aid in ids)


def test_table_autofit_contents_narrows_columns_to_their_text(quire):
    table = _table(quire)
    set_cell_text(table, 0, 0, "x")
    set_cell_text(table, 0, 1, "a longer heading")
    before = list(table.grid)
    assert quire.action_registry.trigger_action("tableAutofitContents")
    table = _now(quire)
    assert table.grid[0] < table.grid[1] < before[1]
    assert (table.tbl_pr.layout, table.tbl_pr.w_type) == ("autofit", "auto")
    assert quire.is_modified
    quire.undo()
    assert _now(quire).grid == before
    quire.redo()
    assert _now(quire).grid[0] < before[0]


def test_table_autofit_contents_stays_inside_the_page(quire):
    table = _table(quire, 1, 2)
    set_cell_text(table, 0, 0, "many words " * 60)
    set_cell_text(table, 0, 1, "word " * 10)
    assert quire.run_command("quire.table.autofit", {"mode": "contents"}).ok
    sect = _canvas(quire).doc.sect
    grid = _now(quire).grid
    assert sum(grid) <= sect.pg_w - sect.ml - sect.mr + 0.1
    assert grid[0] > grid[1]


def test_table_autofit_contents_with_a_merged_heading(quire):
    table = _table(quire, 2, 2)
    merge_cells(table, 0, 0, 0, 1)
    set_cell_text(table, 0, 0, "a heading over both columns")
    assert quire.run_command("quire.table.autofit", {"mode": "contents"}).ok
    table = _now(quire)
    assert table.rows[0].cells[0].tc_pr.w == pytest.approx(sum(table.grid), abs=0.1)
    assert sum(table.grid) > 100


def test_table_autofit_window_and_fixed(quire):
    table = _table(quire)
    quire.run_command("quire.table.set_size", {"width": 40.0, "cols": [0, 2]})
    assert sum(_now(quire).grid) == pytest.approx(120.0)
    quire.action_registry.trigger_action("tableAutofitWindow")
    table = _now(quire)
    sect = _canvas(quire).doc.sect
    assert sum(table.grid) == pytest.approx(sect.pg_w - sect.ml - sect.mr, abs=0.1)
    assert (table.tbl_pr.w, table.tbl_pr.w_type) == (5000.0, "pct")
    quire.action_registry.trigger_action("tableFixedWidth")
    table = _now(quire)
    assert (table.tbl_pr.layout, table.tbl_pr.w_type) == ("fixed", "dxa")


def test_table_autofit_window_of_a_nested_table_fits_its_cell(quire):
    outer = _table(quire, 1, 2)
    inner = create_simple_table(1, 2, width=40.0)
    outer.rows[0].cells[0].blocks.insert(0, inner)
    reindex(_canvas(quire).doc)
    _select(quire, inner, (0, 0))
    assert quire.run_command("quire.table.autofit", {"mode": "window"}).ok
    inner = _now(quire).rows[0].cells[0].blocks[0]
    assert sum(inner.grid) == pytest.approx(_now(quire).grid[0] - 10.8, abs=0.1)


def test_table_size_boxes_follow_the_caret_and_edit(quire):
    table = _table(quire)
    height, width = _box(quire, "height"), _box(quire, "width")
    _select(quire, table, (1, 1))
    assert width.value() == pytest.approx(table.grid[1] / PT_PER_CM, abs=0.01)
    height.setValue(2.0)
    width.setValue(3.0)
    table = _now(quire)
    assert [r.tr_pr.h for r in table.rows][1] == pytest.approx(2.0 * PT_PER_CM, abs=0.01)
    assert table.rows[1].tr_pr.h_rule == "atLeast"
    assert table.rows[0].tr_pr.h is None
    assert table.grid[1] == pytest.approx(3.0 * PT_PER_CM, abs=0.01)
    quire.undo()
    quire.undo()
    assert _now(quire).rows[1].tr_pr.h is None
    outside = next(b for b in _canvas(quire).doc.main.blocks if isinstance(b, Paragraph))
    _canvas(quire).controller.set_pos(DocPos(outside.id, 0))
    quire._sync_toolbar_states()
    assert not height.isEnabled() and not width.isEnabled()


def test_table_size_of_every_selected_row_and_column(quire):
    table = _table(quire)
    _select(quire, table, (0, 0), (1, 1))
    assert quire.run_command("quire.table.set_size", {"height": 30.0, "width": 50.0}).ok
    table = _now(quire)
    assert [r.tr_pr.h for r in table.rows] == [30.0, 30.0, None]
    assert table.grid[:2] == [50.0, 50.0] and table.grid[2] != 50.0


@pytest.mark.parametrize(("aid", "_label", "horizontal", "vertical"), CELL_ALIGNMENTS)
def test_table_nine_way_alignment(quire, aid, _label, horizontal, vertical):
    table = _table(quire)
    _select(quire, table, (1, 1))
    quire.action_registry.trigger_action(aid)
    cell = _now(quire).rows[1].cells[1]
    assert (cell.blocks[0].p_pr.jc, cell.tc_pr.v_align) == (horizontal, vertical)
    assert quire.action_registry.is_checked(aid)
    assert sum(quire.action_registry.is_checked(a[0]) for a in CELL_ALIGNMENTS) == 1
    assert _now(quire).rows[0].cells[0].tc_pr.v_align == "top"
    quire.undo()
    cell = _now(quire).rows[1].cells[1]
    assert (cell.blocks[0].p_pr.jc or "left", cell.tc_pr.v_align) == ("left", "top")


def test_table_cell_margins_dialog_round_trip(quire, monkeypatch):
    _table(quire)

    def fake_exec(dialog: TableOptionsDialog):
        assert dialog.spins["left"].value() == pytest.approx(0.19)
        dialog.spins["top"].setValue(0.5)
        dialog.check_spacing.setChecked(True)
        dialog.spin_spacing.setValue(0.1)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TableOptionsDialog, "exec", fake_exec)
    quire.action_registry.trigger_action("tableCellMargins")
    pr = _now(quire).tbl_pr
    assert pr.cell_mar["t"] == pytest.approx(0.5 * PT_PER_CM, abs=0.01)
    assert pr.cell_mar["l"] == 5.4  # untouched sides keep their exact value
    assert pr.cell_spacing == pytest.approx(0.1 * PT_PER_CM, abs=0.01)
    again = next(
        b for b in read_docx(write_docx(_canvas(quire).doc)).main.blocks if isinstance(b, Table)
    )
    assert again.tbl_pr.cell_mar["t"] == pytest.approx(pr.cell_mar["t"], abs=0.05)
    quire.undo()
    assert _now(quire).tbl_pr.cell_mar["t"] == 0.0


def test_status_language_without_a_paragraph_falls_back_to_the_interface(quire):
    _canvas(quire).controller.set_pos(DocPos(-1, 0))
    assert quire._status_language()


def test_table_options_dialog_unchanged_asks_for_nothing(qtbot):
    dialog = TableOptionsDialog({"t": 0.0, "b": 0.0, "l": 5.4, "r": 5.4}, 0.0)
    qtbot.addWidget(dialog)
    assert dialog.values() == {}


@pytest.mark.parametrize(
    ("command", "params"),
    [
        ("quire.table.set_size", {}),
        ("quire.table.set_size", {"height": -3.0}),
        ("quire.table.set_size", {"width": 50.0, "cols": [0, 9]}),
        ("quire.table.align_cells", {"horizontal": "left", "vertical": "top", "rows": [2]}),
        ("quire.table.set_margins", {}),
        ("quire.table.set_margins", {"left": -1.0}),
        ("quire.table.autofit", {"mode": "contents", "table": 7}),
    ],
)
def test_table_layout_commands_refuse_bad_parameters(quire, command, params):
    before = list(_table(quire).grid)
    result = quire.run_command(command, params)
    assert not result.ok
    assert _now(quire).grid == before
