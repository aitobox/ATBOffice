# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table AutoFormat gallery, live preview, undo and DOCX round trip (#516)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.table_dialogs import TableAutoFormatDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem
from atboffice.modules.writer.models.styles import builtin_styles
from atboffice.modules.writer.models.table import cell_at, create_simple_table
from atboffice.modules.writer.models.table_autoformat import (
    AUTOFORMAT_STYLE_NAMES,
    build_table_style,
    ensure_table_style,
    gallery_name,
)
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.ui.shell.quire_window import QuireWindow

WORD_2003_GALLERY = (
    ["Table 3D effects 1", "Table 3D effects 2", "Table 3D effects 3"]
    + [f"Table Classic {i}" for i in range(1, 5)]
    + [f"Table Colorful {i}" for i in range(1, 4)]
    + [f"Table Columns {i}" for i in range(1, 6)]
    + ["Table Contemporary", "Table Elegant", "Table Grid"]
    + [f"Table Grid {i}" for i in range(1, 9)]
    + [f"Table List {i}" for i in range(1, 9)]
    + ["Table Normal", "Table Professional"]
    + [f"Table Simple {i}" for i in range(1, 4)]
    + ["Table Subtle 1", "Table Subtle 2", "Table Theme"]
    + [f"Table Web {i}" for i in range(1, 4)]
)


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _doc_with_table() -> tuple[Document, Table]:
    tbl = create_simple_table(3, 3)
    for r, row in enumerate(tbl.rows):
        for c, cell in enumerate(row.cells):
            cell.blocks = [Paragraph(runs=[TextItem(f"r{r}c{c}")])]
    doc = Document()
    doc.styles = builtin_styles()
    doc.main.blocks = [Paragraph(), tbl, Paragraph()]
    return doc, tbl


def test_gallery_lists_every_word_2003_table_style() -> None:
    assert sorted(AUTOFORMAT_STYLE_NAMES) == sorted(WORD_2003_GALLERY)
    assert len(AUTOFORMAT_STYLE_NAMES) == 45
    for name in AUTOFORMAT_STYLE_NAMES:
        style = build_table_style(name)
        assert style.style_type == "table"
        assert style.id == name.replace(" ", "") or name == "Table Normal"
        assert gallery_name(style.id) == name


def test_dialog_lists_all_styles_and_selects_the_current_one(qapp) -> None:
    dlg = TableAutoFormatDialog(current_style="TableList3")
    assert dlg.list_styles.count() == 45
    assert dlg.get_format_settings()["style"] == "Table List 3"


def test_preview_follows_style_and_option_changes(qapp) -> None:
    dlg = TableAutoFormatDialog(current_style="Table Classic 2")
    header_fill = dlg.preview.cells[0][1][0]
    assert header_fill and header_fill.lower() == "#800080"
    assert dlg.preview.cells[0][1][2] is True  # bold header

    dlg.chk_shading.setChecked(False)
    assert dlg.preview.cells[0][1][0] is None
    dlg.chk_heading_rows.setChecked(False)
    assert dlg.preview.cells[0][1][2] is False

    dlg.list_styles.setCurrentRow(AUTOFORMAT_STYLE_NAMES.index("Table Grid 8"))
    dlg.chk_shading.setChecked(True)
    dlg.chk_heading_rows.setChecked(True)
    assert dlg.preview.cells[0][1][0].lower() == "#000080"
    assert set(dlg.preview.cells[2][2][4]) >= {"top", "left", "bottom", "right"}
    dlg.grab()  # paints without error


def test_apply_installs_style_renders_and_undoes(quire, monkeypatch) -> None:
    doc, tbl = _doc_with_table()
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(cell_at(tbl, 0, 0).blocks[0].id, 0))

    def fake_exec(dlg: TableAutoFormatDialog) -> int:
        dlg.list_styles.setCurrentRow(AUTOFORMAT_STYLE_NAMES.index("Table Professional"))
        dlg.chk_last_row.setChecked(True)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TableAutoFormatDialog, "exec", fake_exec)
    quire.set_modified(False)
    quire.open_table_autoformat_dialog()

    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.tbl_pr.style == "TableProfessional"
    assert "TableProfessional" in canvas.doc.styles
    assert tbl.tbl_pr.look["lastRow"] is True and tbl.tbl_pr.look["firstCol"] is True
    assert quire.is_modified
    tl = layout_table(tbl, 400.0, canvas.doc)
    header = tl.rows[0].cells[0]
    assert header.shd.effective_fill().lower() == "#000000"
    assert tl.rows[1].cells[1].borders["top"].val == "single"

    quire.undo()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.tbl_pr.style != "TableProfessional"
    assert "TableProfessional" not in canvas.doc.styles


def test_partial_formats_use_their_own_style_id() -> None:
    doc, _tbl = _doc_with_table()
    full = ensure_table_style(doc, "Table Classic 2")
    part = ensure_table_style(doc, "Table Classic 2", shading=False)
    assert full == "TableClassic2" and part == "TableClassic2-BFC"
    assert doc.styles[full].cond["firstRow"]["tc_pr"]["shd"].fill == "800080"
    assert "shd" not in doc.styles[part].cond["firstRow"].get("tc_pr", {})
    assert ensure_table_style(doc, "Table Normal") == "TableNormal"
    assert doc.styles["TableNormal"].is_default


def test_autoformat_style_round_trips_through_docx(tmp_path: Path) -> None:
    doc, tbl = _doc_with_table()
    tbl.tbl_pr.style = ensure_table_style(doc, "Table Grid 8")
    path = tmp_path / "autoformat.docx"
    write_docx(doc, str(path))
    back = read_docx(str(path))
    st = back.styles["TableGrid8"]
    assert st.style_type == "table"
    assert st.cond["firstRow"]["tc_pr"]["shd"].fill.lstrip("#").upper() == "000080"
    assert st.tbl_pr["borders"]["insideH"].val == "single"
    back_tbl = next(b for b in back.main.blocks if isinstance(b, Table))
    assert back_tbl.tbl_pr.style == "TableGrid8"
    header = layout_table(back_tbl, 400.0, back).rows[0].cells[1]
    assert header.shd.effective_fill().lower() == "#000080"


def _drag_ruler(ruler, x0: float, x1: float) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    y = ruler.height() // 2
    QTest.mousePress(
        ruler, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, QPoint(int(x0), y)
    )
    QTest.mouseMove(ruler, QPoint(int(x1), y))
    QTest.mouseRelease(
        ruler, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, QPoint(int(x1), y)
    )


def test_ruler_table_column_markers_resize_columns_undoably(quire) -> None:
    doc, tbl = _doc_with_table()
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(cell_at(tbl, 0, 0).blocks[0].id, 0))
    ruler = quire.writer_view.h_ruler
    ruler.update_geometry_from_canvas()
    assert len(ruler.table_markers) == 4
    quire.set_modified(False)
    w0, w1 = tbl.grid[0], tbl.grid[1]
    total = sum(tbl.grid)

    x = ruler.pt_to_ruler_x(ruler.table_markers[1])
    _drag_ruler(ruler, x, x + 30 * ruler.px_per_pt())
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.grid[0] == pytest.approx(w0 + 30, abs=1.0)
    assert tbl.grid[1] == pytest.approx(w1 - 30, abs=1.0)
    assert sum(tbl.grid) == pytest.approx(total, abs=0.1)
    assert quire.is_modified

    # The right edge grows the last column; the left edge moves the indent.
    ruler.update_geometry_from_canvas()
    x = ruler.pt_to_ruler_x(ruler.table_markers[-1])
    _drag_ruler(ruler, x, x - 20 * ruler.px_per_pt())
    assert tbl.grid[-1] < w0 - 15
    ruler.update_geometry_from_canvas()
    x = ruler.pt_to_ruler_x(ruler.table_markers[0])
    _drag_ruler(ruler, x, x + 10 * ruler.px_per_pt())
    assert (tbl.tbl_pr.ind or 0.0) == pytest.approx(10, abs=1.0)

    for _ in range(3):
        quire.undo()
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    assert tbl.grid[0] == pytest.approx(w0) and tbl.grid[1] == pytest.approx(w1)
    assert not tbl.tbl_pr.ind


def test_autoformat_replaces_direct_table_borders(quire) -> None:
    from atboffice.modules.writer.models.properties import BorderProperties
    from atboffice.modules.writer.views import doc_actions

    doc, tbl = _doc_with_table()
    tbl.tbl_pr.borders = {k: BorderProperties(val="single") for k in ("insideH", "insideV")}
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(cell_at(tbl, 1, 1).blocks[0].id, 0))
    quire._apply_dialog(lambda: doc_actions.table_autoformat(canvas, {"style": "Table Simple 1"}))
    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    tl = layout_table(tbl, 400.0, canvas.doc)
    middle = tl.rows[1].cells[1]
    assert middle.borders["left"].val == "none"  # no inside grid lines in Simple 1
    assert tl.rows[0].cells[1].borders["top"].val == "single"
