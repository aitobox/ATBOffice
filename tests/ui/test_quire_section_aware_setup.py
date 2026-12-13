# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Columns and Page Setup act on the caret's section with "Apply to" (#579, Q32/Q33)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.columns_dialog import ColumnsDialog
from atboffice.modules.writer.dialogs.page_setup import PageSetupDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, sections
from atboffice.modules.writer.models.properties import SectionProperties
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow

ACCEPTED = int(QDialog.DialogCode.Accepted)


def _two_section_doc() -> tuple[Document, Paragraph, Paragraph, Paragraph]:
    doc = Document()
    a = Paragraph(runs=[TextItem("section one")])
    a.sect = SectionProperties(ml=72.0)
    b = Paragraph(runs=[TextItem("section two, first")])
    c = Paragraph(runs=[TextItem("section two, second")])
    doc.main.blocks = [a, b, c]
    return doc, a, b, c


def _window(qtbot, doc: Document, caret: Paragraph) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.pos = DocPos(caret.id, 0)
    canvas.controller.selection = Selection(DocPos(caret.id, 0), DocPos(caret.id, 0))
    return win


def test_column_button_changes_caret_section(qtbot) -> None:
    doc, a, b, _c = _two_section_doc()
    win = _window(qtbot, doc, a)
    win.action_registry.trigger_action("col_left")
    assert a.sect.cols.num == 2
    assert doc.sect.cols.num == 1
    win.set_modified(False)


def test_columns_dialog_this_section(qtbot, monkeypatch) -> None:
    doc, a, _b, _c = _two_section_doc()
    win = _window(qtbot, doc, a)

    def fake_exec(dlg: ColumnsDialog) -> int:
        dlg.spin_num.setValue(3)
        return ACCEPTED

    monkeypatch.setattr(ColumnsDialog, "exec", fake_exec)
    win.open_columns_dialog()
    assert a.sect.cols.num == 3
    assert doc.sect.cols.num == 1
    win.action_registry.trigger_action("undo")
    assert win.writer_view.canvas_view.doc.main.blocks[0].sect.cols.num == 1
    win.set_modified(False)


def test_columns_dialog_whole_document(qtbot, monkeypatch) -> None:
    doc, a, _b, _c = _two_section_doc()
    win = _window(qtbot, doc, a)

    def fake_exec(dlg: ColumnsDialog) -> int:
        dlg.spin_num.setValue(2)
        dlg.combo_apply.setCurrentIndex(dlg.combo_apply.findData("all"))
        return ACCEPTED

    monkeypatch.setattr(ColumnsDialog, "exec", fake_exec)
    win.open_columns_dialog()
    assert a.sect.cols.num == 2 and doc.sect.cols.num == 2
    win.set_modified(False)


def test_columns_dialog_this_point_forward_splits_section(qtbot, monkeypatch) -> None:
    doc, _a, b, c = _two_section_doc()
    win = _window(qtbot, doc, c)

    def fake_exec(dlg: ColumnsDialog) -> int:
        dlg.spin_num.setValue(2)
        dlg.combo_apply.setCurrentIndex(dlg.combo_apply.findData("forward"))
        return ACCEPTED

    monkeypatch.setattr(ColumnsDialog, "exec", fake_exec)
    win.open_columns_dialog()
    secs = sections(doc)
    assert len(secs) == 3
    assert b.sect is not None and b.sect.cols.num == 1
    assert doc.sect.cols.num == 2 and doc.sect.sect_type == "continuous"
    win.set_modified(False)


def test_page_setup_applies_to_caret_section(qtbot, monkeypatch) -> None:
    doc, a, _b, _c = _two_section_doc()
    win = _window(qtbot, doc, a)

    def fake_exec(dlg: PageSetupDialog) -> int:
        assert dlg.spin_left.value() == 72.0  # seeded from the caret's section
        dlg.spin_top.setValue(100.0)
        return ACCEPTED

    monkeypatch.setattr(PageSetupDialog, "exec", fake_exec)
    win.action_registry.trigger_action("pageSetup")
    assert a.sect.mt == 100.0
    assert doc.sect.mt == 72.0
    win.set_modified(False)


def test_page_setup_odd_even_gutter_and_mirror(qtbot, monkeypatch, tmp_path: Path) -> None:
    doc, a, _b, _c = _two_section_doc()
    doc.settings["evenAndOddHeaders"] = True
    win = _window(qtbot, doc, a)
    seen: dict[str, bool] = {}

    def fake_exec(dlg: PageSetupDialog) -> int:
        seen["odd_even"] = dlg.check_odd_even.isChecked()
        dlg.combo_gutter_pos.setCurrentIndex(dlg.combo_gutter_pos.findData("top"))
        dlg.combo_multiple_pages.setCurrentIndex(dlg.combo_multiple_pages.findData("mirror"))
        dlg.check_odd_even.setChecked(False)
        return ACCEPTED

    monkeypatch.setattr(PageSetupDialog, "exec", fake_exec)
    win.action_registry.trigger_action("pageSetup")
    canvas = win.writer_view.canvas_view
    assert seen["odd_even"] is True
    settings = canvas.doc.settings
    assert settings["gutterAtTop"] is True
    assert settings["mirrorMargins"] is True
    assert settings["evenAndOddHeaders"] is False

    out = tmp_path / "setup.docx"
    write_docx(canvas.doc, out)
    xml = zipfile.ZipFile(out).read("word/settings.xml").decode()
    assert "mirrorMargins" in xml and "gutterAtTop" in xml
    assert "evenAndOddHeaders" not in xml
    assert xml.index("mirrorMargins") < xml.index("gutterAtTop") < xml.index("defaultTabStop")
    doc2 = read_docx(out)
    assert doc2.settings.get("gutterAtTop") is True
    assert doc2.settings.get("mirrorMargins") is True

    win.action_registry.trigger_action("undo")
    assert not canvas.doc.settings.get("gutterAtTop")
    win.set_modified(False)


def test_gutter_at_top_moves_body_down(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x")])]
    doc.sect.gutter = 36.0
    win = _window(qtbot, doc, doc.main.blocks[0])
    canvas = win.writer_view.canvas_view
    canvas.refresh_layout()
    left_side = canvas.pagination.pages[0].body_left
    doc.settings["gutterAtTop"] = True
    canvas.refresh_layout()
    page = canvas.pagination.pages[0]
    assert page.body_left == left_side - 36.0
    assert page.body_top >= doc.sect.mt + 36.0
    win.set_modified(False)
