# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Header/footer fields at the caret, mail-merge undo and the navigation dock (#582)."""

from __future__ import annotations

import re

from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import get_i18n_manager
from atboffice.modules.writer.dialogs import mailmerge_wizard as mmw
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    Paragraph,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.mailmerge import MailMergeDataSource
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def _window(qtbot) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    return win


def _source() -> MailMergeDataSource:
    return MailMergeDataSource(name="people", fields=["Name"], rows=[["Ann"], ["Bo"], ["Cy"]])


def test_page_number_goes_to_the_caret_in_the_header(qtbot) -> None:
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    win.action_registry.trigger_action("headerFooter")
    assert canvas.hf_edit_kind == "hdr"
    canvas.controller.insert_text("AB")
    ctl = canvas.controller
    para = ctl._paragraph_by_id(ctl.pos.para_id)
    ctl.pos = DocPos(para.id, 1)
    ctl.selection = Selection(ctl.pos, ctl.pos)
    win.action_registry.trigger_action("hfPageNum")

    para = ctl._paragraph_by_id(ctl.pos.para_id)
    kinds = [type(r).__name__ for r in para.runs]
    begin = kinds.index("FieldBeginItem")
    assert plain_text(para).startswith("A") and plain_text(para).endswith("B")
    assert 0 < begin < len(kinds) - 1
    win.set_modified(False)


def test_header_date_uses_locale_format(qtbot) -> None:
    mgr = get_i18n_manager()
    original = mgr.current_locale
    win = _window(qtbot)
    try:
        mgr.set_locale("zh-CN")
        win.action_registry.trigger_action("headerFooter")
        win.action_registry.trigger_action("hfDate")
        canvas = win.writer_view.canvas_view
        ctl = canvas.controller
        para = ctl._paragraph_by_id(ctl.pos.para_id)
        field = next(r for r in para.runs if isinstance(r, FieldBeginItem))
        assert "yyyy" in field.instr
        assert re.search(r"\d{4}/\d{1,2}/\d{1,2}", plain_text(para))
    finally:
        mgr.set_locale(original)
    win.set_modified(False)


def test_merge_to_printer_keeps_document_and_undo(qtbot, monkeypatch) -> None:
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    win.writer_view.mailmerge_engine.set_data_source(_source())
    canvas.controller.insert_text("Dear ")
    doc_before = canvas.doc
    pos_before = canvas.controller.pos
    assert canvas.can_undo()
    printed: list[object] = []

    def fake_print(*_a, **_k) -> bool:
        printed.append(win._print_canvas.doc)
        return False  # cancelled

    monkeypatch.setattr(win, "print_document", fake_print)
    assert win.action_registry.trigger_action("mmMergePrint")
    assert printed and printed[0] is not doc_before
    assert canvas.doc is doc_before
    assert canvas.controller.pos == pos_before
    assert canvas.can_undo()
    win.set_modified(False)


def test_wizard_merge_field_is_undoable(qtbot) -> None:
    win = _window(qtbot)
    view = win.writer_view
    canvas = view.canvas_view
    view.mailmerge_engine.set_data_source(_source())
    dlg = mmw.MailMergeWizardDialog(
        doc=canvas.doc, engine=view.mailmerge_engine, writer_view=view, parent=win
    )
    qtbot.addWidget(dlg)
    dlg._do_insert_field("Name")
    para = canvas.doc.main.paras[0]
    assert any(isinstance(r, FieldBeginItem) for r in para.runs)
    canvas.undo()
    para = canvas.doc.main.paras[0]
    assert not any(isinstance(r, FieldBeginItem) for r in para.runs)
    win.set_modified(False)


def test_nav_dock_follows_new_document(qtbot) -> None:
    win = _window(qtbot)
    doc = Document()
    h = Paragraph(runs=[TextItem("Chapter")])
    h.p_pr.style = "Heading1"
    doc.main.blocks = [h]
    win.writer_view.canvas_view.set_document(doc)
    assert win.nav_dock.doc_map_pane.doc is doc
    assert win.new_file() is not False
    assert win.nav_dock.doc_map_pane.doc is win.writer_view.canvas_view.doc
    assert win.nav_dock.doc_map_pane.doc is not doc
    win.set_modified(False)


def test_record_combo_follows_records(qtbot) -> None:
    win = _window(qtbot)
    win.writer_view.mailmerge_engine.set_data_source(_source())
    win.action_registry.trigger_action("mmNext")
    combo = win.toolbars["mailMerge"].findChild(type(win.zoom_combo), "Quire_MMRecordCombo")
    assert combo.count() == 3
    assert combo.currentText() == "2"
    win.set_modified(False)


def test_mail_merge_buttons_open_their_own_step(qtbot, monkeypatch) -> None:
    steps: list[int] = []

    def fake_exec(dlg: mmw.MailMergeWizardDialog) -> int:
        steps.append(dlg.current_step)
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(mmw.MailMergeWizardDialog, "exec", fake_exec)
    win = _window(qtbot)
    win.action_registry.trigger_action("mmMainDoc")
    win.action_registry.trigger_action("mmOpenSource")
    win.action_registry.trigger_action("mmRecipients")  # no data source yet
    assert steps == [1, 3, 3]
    win.set_modified(False)
