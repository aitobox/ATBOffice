# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Crash-recovery restore and cross-app template routing (issue #511)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.core.i18n import load_locale
from atboffice.core.templates import TemplateRegistry
from atboffice.core.window_manager import WindowManager
from atboffice.modules.writer.models.document import Paragraph, TextItem
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def wm(qapp) -> Any:
    WindowManager.reset_instance()
    manager = WindowManager.get_instance()
    yield manager
    manager._is_quitting = True
    for win in list(manager.active_windows):
        win.set_modified(False)
        win.close()
    qapp.processEvents()
    WindowManager.reset_instance()


def _draft(tmp_path: Path) -> Path:
    win = QuireWindow()
    doc = win.writer_view.canvas_view.doc
    para = Paragraph()
    para.runs.append(TextItem(text="recovered text"))
    doc.main.blocks.insert(0, para)
    draft = tmp_path / "Report_recovery_99999_abcdef12.docx"
    assert win.do_save(draft)
    win.set_modified(False)
    win.close()
    return draft


def test_recovered_document_opens_untitled_modified_and_not_in_recents(wm, tmp_path) -> None:
    draft = _draft(tmp_path)
    win = wm.open_recovery_draft(draft)
    assert win is not None
    assert win.current_file_path is None
    assert win.is_modified
    assert all(Path(e.path) != draft for e in wm.recent_files.get_entries())
    # Saving to a real path deletes the draft and never overwrites it.
    target = tmp_path / "Report.docx"
    assert win.save_file(target, confirm_overwrite=False)
    assert target.exists() and not draft.exists()


def test_closing_a_recovered_document_without_saving_removes_the_draft(
    wm, tmp_path, monkeypatch
) -> None:
    draft = _draft(tmp_path)
    win = wm.open_recovery_draft(draft)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(win, "maybe_save_prompt", lambda: True)
    win.close()
    assert not draft.exists()


def test_cancelled_close_keeps_the_draft(wm, tmp_path, monkeypatch) -> None:
    draft = _draft(tmp_path)
    win = wm.open_recovery_draft(draft)
    monkeypatch.setattr(win, "maybe_save_prompt", lambda: False)
    win.close()
    assert draft.exists()
    win.set_modified(False)


def test_other_apps_template_opens_in_a_new_window_of_that_app(wm, qtbot) -> None:
    quire = wm.open_quire()
    reg = TemplateRegistry.get_instance()
    ledger_tpl = next(t for t in reg.list_templates(app="ledger"))
    assert quire.load_template(ledger_tpl.id) is True
    assert quire.active_template is None and not quire.is_modified
    assert any(isinstance(w, LedgerWindow) for w in wm.active_windows)


def test_template_names_follow_language_switch(qapp) -> None:
    reg = TemplateRegistry.get_instance()
    tpl = next(t for t in reg.list_templates(app="quire"))
    from atboffice.core.i18n import safe_tr

    try:
        load_locale("en")
        english = safe_tr(tpl.name)
        load_locale("zh-CN")
        chinese = safe_tr(tpl.name)
    finally:
        load_locale("zh-CN")
    assert english != chinese
    assert tpl.name == chinese  # registry keeps the zh-CN source
