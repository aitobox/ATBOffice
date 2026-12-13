# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Asian typography, character indents, tab leaders and status polish (#585)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import IndentProperties
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow

ACCEPTED = int(QDialog.DialogCode.Accepted)


def _window(qtbot, doc: Document) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.writer_view.canvas_view.set_document(doc)
    p = doc.main.paras[0]
    ctl = win.writer_view.canvas_view.controller
    ctl.pos = DocPos(p.id, 0)
    ctl.selection = Selection(ctl.pos, ctl.pos)
    return win


def test_paragraph_dialog_has_asian_typography_tab(qtbot) -> None:
    dlg = ParagraphDialog()
    qtbot.addWidget(dlg)
    assert dlg.tab_widget.count() == 3
    assert dlg.check_kinsoku.isChecked()  # Word's default
    assert not dlg.check_word_wrap.isChecked()
    assert dlg.check_snap_to_grid.isChecked()


def test_asian_typography_applies_and_roundtrips(qtbot, monkeypatch, tmp_path: Path) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("中文段落")])]
    win = _window(qtbot, doc)

    def fake_exec(dlg: ParagraphDialog) -> int:
        dlg.check_kinsoku.setChecked(False)
        dlg.check_word_wrap.setChecked(True)  # allow Latin words to break
        dlg.check_contextual.setChecked(True)
        return ACCEPTED

    monkeypatch.setattr(ParagraphDialog, "exec", fake_exec)
    win.open_paragraph_dialog()
    p = win.writer_view.canvas_view.doc.main.paras[0]
    assert p.p_pr.kinsoku is False and p.p_pr.word_wrap is False
    assert p.p_pr.contextual is True
    assert p.p_pr.overflow_punct is None  # untouched settings stay unset

    out = tmp_path / "asian.docx"
    write_docx(win.writer_view.canvas_view.doc, out)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert '<w:kinsoku w:val="0"/>' in xml and '<w:wordWrap w:val="0"/>' in xml
    doc2 = read_docx(out)
    p2 = next(b for b in doc2.main.blocks if isinstance(b, Paragraph))
    assert p2.p_pr.kinsoku is False and p2.p_pr.word_wrap is False
    win.set_modified(False)


def test_character_unit_indents(qtbot, monkeypatch) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem("text")])
    para.p_pr.ind = IndentProperties(left=21.0, left_explicit=True)
    doc.main.blocks = [para]
    win = _window(qtbot, doc)

    def fake_exec(dlg: ParagraphDialog) -> int:
        dlg.combo_indent_unit.setCurrentIndex(dlg.combo_indent_unit.findData("char"))
        assert abs(dlg.spin_indent_left.value() - 2.0) < 1e-6  # 21 pt = 2 characters
        dlg.spin_indent_left.setValue(4.0)
        return ACCEPTED

    monkeypatch.setattr(ParagraphDialog, "exec", fake_exec)
    win.open_paragraph_dialog()
    p = win.writer_view.canvas_view.doc.main.paras[0]
    assert abs(p.p_pr.ind.left - 42.0) < 1e-6
    win.set_modified(False)


def test_tab_leaders_use_text_colour_and_styles(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x")])]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    from PySide6.QtGui import QFont, QFontMetricsF

    fm = QFontMetricsF(QFont("Arial", 12))
    for leader in ("dot", "middleDot", "hyphen", "underscore", "heavy"):
        img = QImage(200, 40, QImage.Format.Format_ARGB32)
        img.fill(QColor("white"))
        painter = QPainter(img)
        canvas._paint_tab_leader(painter, leader, 5.0, 195.0, 25.0, fm, QColor("#FF0000"))
        painter.end()
        reds = [
            (x, y)
            for x in range(0, 200, 2)
            for y in range(40)
            if img.pixelColor(x, y).red() > 200 and img.pixelColor(x, y).green() < 120
        ]
        assert reds, leader  # drawn in the text colour, not grey
        if leader == "middleDot":
            assert min(y for _x, y in reds) < 25  # above the baseline
    win.set_modified(False)


def test_status_messages_use_names_and_report_nothing_selected(qtbot) -> None:
    doc = Document()
    tbl = create_simple_table(2, 2)
    doc.main.blocks = [Paragraph(runs=[TextItem("x")]), tbl, Paragraph()]
    win = _window(qtbot, doc)
    messages: list[str] = []
    win.show_status_message = lambda m, timeout=None: messages.append(m)  # type: ignore[method-assign]

    win.reorder_selected_object("front")  # nothing selected: no claim of success
    assert messages[-1] == safe_tr("请先在文档中选择图片或图形对象")

    canvas = win.writer_view.canvas_view
    cell_p = tbl.rows[0].cells[0].blocks[0]
    canvas.controller.pos = DocPos(cell_p.id, 0)
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)
    win.apply_table_border("outside")
    assert "outside" not in messages[-1]
    win.set_table_cell_valign("top")
    assert not messages[-1].endswith("top")
    win.set_modified(False)


def test_double_click_errors_are_guarded(qtbot, monkeypatch) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x")])]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view

    def boom(_pt):
        raise RuntimeError("boom")

    monkeypatch.setattr(canvas, "viewport_to_doc_coords", boom)
    ev = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mouseDoubleClickEvent(ev)  # logged by the guard, not raised
    win.set_modified(False)
