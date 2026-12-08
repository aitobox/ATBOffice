# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire table split/merge, merged-cell lookups, resize undo and dialog options (#516)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.table_dialogs import SplitCellsDialog, TableSortDialog
from atboffice.modules.writer.dialogs.table_properties import TablePropertiesDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.table import cell_at, create_simple_table, table_map
from atboffice.modules.writer.views import doc_actions
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _table_doc(
    rows: int, cols: int, texts: list[list[str]] | None = None
) -> tuple[Document, Table]:
    tbl = create_simple_table(rows, cols)
    for r, row in enumerate(tbl.rows):
        for c, cell in enumerate(row.cells):
            text = texts[r][c] if texts else f"r{r}c{c}"
            cell.blocks = [Paragraph(runs=[TextItem(text)])]
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("before")]), tbl, Paragraph()]
    return doc, tbl


def _load(quire: QuireWindow, doc: Document) -> Any:
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    return canvas


def _caret_in(canvas: Any, tbl: Table, r: int, c: int, *, focus: tuple[int, int] | None = None):
    anchor = cell_at(tbl, r, c).blocks[0]
    pos = DocPos(anchor.id, 0)
    if focus is None:
        canvas.controller.set_pos(pos)
        return
    far = cell_at(tbl, *focus).blocks[0]
    canvas.controller.selection = Selection(pos, DocPos(far.id, 0))
    canvas.controller.pos = DocPos(far.id, 0)


def _texts(tbl: Table) -> list[list[str]]:
    return [
        [
            " ".join(plain_text(b) for b in cell.blocks if isinstance(b, Paragraph))
            for cell in row.cells
        ]
        for row in tbl.rows
    ]


def test_split_cells_dialog_uses_columns_and_rows_in_the_right_order(quire, monkeypatch) -> None:
    doc, tbl = _table_doc(1, 1)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0)

    def fake_exec(dlg: SplitCellsDialog) -> int:
        dlg.spin_cols.setValue(3)
        dlg.spin_rows.setValue(2)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SplitCellsDialog, "exec", fake_exec)
    assert quire.action_registry.trigger_action("splitCells") is True  # opens the dialog
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert len(tbl.rows) == 2
    assert len(tbl.grid) == 3
    assert all(len(row.cells) == 3 for row in tbl.rows)
    quire.undo()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert len(tbl.rows) == 1 and len(tbl.rows[0].cells) == 1


def test_merge_cells_merges_the_selected_rectangle(quire) -> None:
    doc, tbl = _table_doc(3, 3)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0, focus=(1, 1))
    canvas.merge_table_cells()
    grid = table_map(tbl)
    top = grid[0][0]
    assert top.span == 2 and top.rowspan == 2
    assert "r0c0" in _texts(tbl)[0][0] and "r1c1" in _texts(tbl)[0][0]
    assert cell_at(tbl, 2, 2) is not None
    quire.undo()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert all(len(row.cells) == 3 for row in tbl.rows)


def test_split_with_merge_first_merges_the_selection_then_splits(quire) -> None:
    doc, tbl = _table_doc(2, 2)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0, focus=(0, 1))
    canvas.split_table_cells(num_rows=1, num_cols=3, merge_first=True)
    assert len(tbl.rows[0].cells) == 3
    assert "r0c0" in _texts(tbl)[0][0] and "r0c1" in _texts(tbl)[0][0]


def test_lookups_on_merged_rows_use_grid_columns(quire) -> None:
    doc, tbl = _table_doc(2, 3)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0, focus=(0, 1))
    canvas.merge_table_cells()
    # Row 0 now has 2 cells covering grid columns 0-1 and 2.
    assert cell_at(tbl, 0, 2) is tbl.rows[0].cells[1]
    assert cell_at(tbl, 0, 1) is tbl.rows[0].cells[0]
    dlg = TablePropertiesDialog(table=tbl, row_idx=0, col_idx=2, parent=quire)
    dlg.apply_to_table(tbl)  # no IndexError, edits the cell of grid column 2
    assert tbl.rows[0].cells[1].tc_pr.v_align_explicit
    # AutoSum / formula neighbours: grid column 2 above row 1 is the r0c2 cell.
    cell_at(tbl, 0, 2).blocks = [Paragraph(runs=[TextItem("7")])]
    reindex(canvas.doc)
    _caret_in(canvas, tbl, 1, 2)
    ctx = canvas.get_current_table_context()
    assert ctx["col_idx"] == 2
    nums = doc_actions._neighbour_numbers(ctx, "ABOVE")
    assert nums == [7.0]


def test_divider_drag_resize_is_undoable_and_marks_modified(quire) -> None:
    doc, tbl = _table_doc(2, 2)
    canvas = _load(quire, doc)
    quire.set_modified(False)
    w0 = tbl.grid[0]
    canvas._resizing_table = True
    canvas._resize_info = {
        "table": tbl,
        "index": 0,
        "kind": "col",
        "initial_size": w0,
        "start_pt": QPoint(100, 100),
    }
    QTest.mouseRelease(
        canvas.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(140, 100),
    )
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.grid[0] > w0 + 10
    assert quire.is_modified
    quire.undo()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.grid[0] == pytest.approx(w0)


def test_distribute_rows_uses_the_average_height(quire) -> None:
    doc, tbl = _table_doc(2, 2)
    tbl.rows[0].tr_pr.h, tbl.rows[0].tr_pr.h_rule = 60.0, "exact"
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0)
    heights = canvas._laid_out_row_heights(tbl)
    canvas.distribute_table_rows()
    hs = {row.tr_pr.h for row in tbl.rows}
    assert len(hs) == 1
    assert hs.pop() == pytest.approx(sum(heights) / 2, abs=0.01)
    assert heights[0] == pytest.approx(60.0, abs=0.5)


def test_sort_dialog_keys_types_and_header(quire, monkeypatch) -> None:
    doc, tbl = _table_doc(4, 2, [["Name", "Qty"], ["b", "10"], ["a", "9"], ["c", "100"]])
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 1, 1)

    def fake_exec(dlg: TableSortDialog) -> int:
        dlg.combo_type1.setCurrentIndex(1)  # number
        dlg.radio_asc1.setChecked(False)
        if hasattr(dlg, "radio_desc1"):
            dlg.radio_desc1.setChecked(True)
        dlg.radio_has_header.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TableSortDialog, "exec", fake_exec)
    quire.open_table_sort_dialog()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert [r[1] for r in _texts(tbl)] == ["Qty", "100", "10", "9"]


def test_tab_skips_cells_continuing_a_vertical_merge(quire) -> None:
    doc, tbl = _table_doc(3, 2)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 1, focus=(1, 1))
    canvas.merge_table_cells()  # column 1, rows 0-1 merged vertically
    _caret_in(canvas, tbl, 1, 0)
    assert canvas.controller.handle_tab() is True
    pid = canvas.controller.pos.para_id
    assert pid == cell_at(tbl, 2, 0).blocks[0].id  # not the hidden continue cell


def test_insert_and_delete_cells_shift_instead_of_whole_rows(quire) -> None:
    doc, tbl = _table_doc(2, 2)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0)
    doc_actions.table_insert_cells(canvas, "right")
    assert len(tbl.rows[0].cells) == 3 and len(tbl.rows[1].cells) == 2
    assert _texts(tbl)[0][1] == "r0c0"
    doc_actions.table_delete_cells(canvas, "left")  # deletes the new, active cell
    assert _texts(tbl)[0] == ["r0c0", "r0c1"]

    _caret_in(canvas, tbl, 0, 1)
    doc_actions.table_insert_cells(canvas, "down")
    assert len(tbl.rows) == 3
    assert [r[1] for r in _texts(tbl)] == ["", "r0c1", "r1c1"]
    assert [r[0] for r in _texts(tbl)][:2] == ["r0c0", "r1c0"]
    _caret_in(canvas, tbl, 0, 1)
    doc_actions.table_delete_cells(canvas, "up")
    assert [r[1] for r in _texts(tbl)] == ["r0c1", "r1c1", ""]


def test_insert_table_dialog_fit_options(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.insert_table(rows=2, cols=3, fit="fixed", col_width=50.0)
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.grid == [50.0, 50.0, 50.0] and tbl.tbl_pr.layout == "fixed"
    canvas.controller.set_pos(DocPos(canvas.doc.main.paras[0].id, 0))
    canvas.insert_table(rows=1, cols=2, fit="window")
    tables = [b for b in canvas.doc.main.blocks if isinstance(b, Table)]
    assert any(t.tbl_pr.w_type == "pct" and t.tbl_pr.w == 5000.0 for t in tables)


def test_table_properties_keep_indent_spacing_layout_and_shading(tmp_path: Path, qapp) -> None:
    doc, tbl = _table_doc(1, 2)
    tbl.tbl_pr.ind = 18.0
    dlg = TablePropertiesDialog(table=tbl, row_idx=0, col_idx=0)
    assert dlg.spin_table_indent.value() == pytest.approx(18.0)
    dlg.spin_table_indent.setValue(36.0)
    dlg._cell_spacing = 2.0
    dlg._auto_resize = False
    assert not dlg.group_table_wrap.isVisibleTo(dlg)
    dlg.apply_to_table(tbl)
    assert tbl.tbl_pr.ind == pytest.approx(36.0)
    assert tbl.tbl_pr.cell_spacing == pytest.approx(2.0)
    assert tbl.tbl_pr.layout == "fixed"

    out = tmp_path / "t.docx"
    write_docx(doc, str(out))
    back = read_docx(str(out))
    reindex(back)
    rt = next(b for b in back.main.blocks if isinstance(b, Table))
    assert rt.tbl_pr.cell_spacing == pytest.approx(2.0)
    assert rt.tbl_pr.layout == "fixed"
    assert rt.tbl_pr.ind == pytest.approx(36.0)


def test_borders_dialog_applies_table_shading(quire, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs.borders_shading import BordersShadingDialog
    from atboffice.modules.writer.models.properties import ShadingProperties

    doc, tbl = _table_doc(1, 2)
    canvas = _load(quire, doc)
    _caret_in(canvas, tbl, 0, 0)
    monkeypatch.setattr(BordersShadingDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        BordersShadingDialog,
        "get_properties",
        lambda self: {
            "borders": {},
            "shading": ShadingProperties(fill="FFFF00"),
            "apply_to": "table",
        },
    )
    quire.open_borders_dialog()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.tbl_pr.shd.fill == "FFFF00"
