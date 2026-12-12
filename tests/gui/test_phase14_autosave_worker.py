# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #556: autosave snapshots on the UI thread and serializes on a worker thread."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from atboffice.core.recovery_service import RecoveryService
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow

WRITERS = {
    QuireWindow: ("atboffice.modules.writer.io.docx_writer", "write_docx", ".docx"),
    LedgerWindow: ("atboffice.modules.spreadsheet.io.xlsx_writer", "write_xlsx", ".xlsx"),
    LecternWindow: ("atboffice.modules.presentation.io.pptx_writer", "write_pptx", ".pptx"),
}


def _make(qtbot, cls, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    win = cls()
    qtbot.addWidget(win)
    monkeypatch.setattr(win.recovery_service, "_recovery_dir", tmp_path)
    win.set_modified(True)
    return win


def _gate_writer(monkeypatch: pytest.MonkeyPatch, module: str, name: str):
    """Make the format writer wait for a release, recording the thread it ran on."""
    import importlib

    mod = importlib.import_module(module)
    real = getattr(mod, name)
    started = threading.Event()
    release = threading.Event()
    threads: list[threading.Thread] = []

    def gated(model, path, *args, **kwargs):
        threads.append(threading.current_thread())
        started.set()
        assert release.wait(10), "test never released the writer"
        return real(model, path, *args, **kwargs)

    monkeypatch.setattr(mod, name, gated)
    return started, release, threads


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_autosave_tick_serializes_off_the_ui_thread(qtbot, tmp_path, monkeypatch, cls):
    module, name, suffix = WRITERS[cls]
    win = _make(qtbot, cls, tmp_path, monkeypatch)
    started, release, threads = _gate_writer(monkeypatch, module, name)

    # The autosave tick returns while the writer is still blocked: the UI is free.
    assert win.recovery_service.trigger_autosave() is True
    assert started.wait(10)
    assert win.recovery_service.is_writing()
    assert threads[0] is not threading.main_thread()
    assert list(tmp_path.glob(f"*{suffix}")) == []  # nothing half-written in place

    release.set()
    assert win.recovery_service.wait_for_draft(10000)
    (draft,) = list(tmp_path.glob(f"*{suffix}"))
    assert draft.stat().st_size > 0
    assert not list(tmp_path.glob("*.partial"))
    win.set_modified(False)


def test_draft_holds_the_document_as_it_was_at_the_tick(qtbot, tmp_path, monkeypatch):
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.models.document import Paragraph, TextItem, all_paragraphs, ptext

    win = _make(qtbot, QuireWindow, tmp_path, monkeypatch)
    run = TextItem(text="before")
    para = Paragraph()
    para.runs.append(run)
    win.writer_view.canvas_view.doc.main.blocks.insert(0, para)
    started, release, _ = _gate_writer(
        monkeypatch, "atboffice.modules.writer.io.docx_writer", "write_docx"
    )
    assert win.recovery_service.trigger_autosave() is True
    assert started.wait(10)
    run.text = "after"  # the person keeps typing while the draft is written
    release.set()
    assert win.recovery_service.wait_for_draft(10000)

    (draft,) = list(tmp_path.glob("*.docx"))
    text = "".join(ptext(p) for p in all_paragraphs(read_docx(draft)))
    assert "before" in text
    assert "after" not in text
    win.set_modified(False)


def test_save_during_a_draft_drops_that_draft(qtbot, tmp_path, monkeypatch):
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    win = _make(qtbot, QuireWindow, drafts, monkeypatch)
    started, release, _ = _gate_writer(
        monkeypatch, "atboffice.modules.writer.io.docx_writer", "write_docx"
    )
    assert win.recovery_service.trigger_autosave() is True
    assert started.wait(10)

    win.recovery_service.clear_draft()  # what a manual save does
    release.set()
    assert win.recovery_service.wait_for_draft(10000)
    assert list(drafts.iterdir()) == []
    win.set_modified(False)


def test_stop_waits_for_the_draft_in_flight(qtbot, tmp_path, monkeypatch):
    win = _make(qtbot, QuireWindow, tmp_path, monkeypatch)
    started, release, _ = _gate_writer(
        monkeypatch, "atboffice.modules.writer.io.docx_writer", "write_docx"
    )
    assert win.recovery_service.trigger_autosave() is True
    assert started.wait(10)
    threading.Timer(0.2, release.set).start()

    win.recovery_service.stop(timeout_ms=10000)

    assert not win.recovery_service.is_writing()
    (draft,) = list(tmp_path.glob("*.docx"))
    assert draft.stat().st_size > 0
    assert not list(tmp_path.glob("*.partial"))
    win.set_modified(False)


def test_failed_draft_is_logged_and_leaves_nothing(qtbot, tmp_path, monkeypatch, caplog):
    win = _make(qtbot, QuireWindow, tmp_path, monkeypatch)

    def broken(path: Path) -> None:
        path.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(win, "recovery_snapshot", lambda: broken)
    with caplog.at_level("WARNING", logger="atboffice.core.recovery_service"):
        assert win.recovery_service.trigger_autosave(wait=True) is False
    assert "Failed to save recovery draft" in caplog.text
    assert list(tmp_path.iterdir()) == []
    win.set_modified(False)


def test_window_without_snapshot_support_still_gets_a_draft(qapp, tmp_path):
    """A window that only implements do_save is serialized on the UI thread as before."""

    class Plain:
        recovery_suffix = ".txt"
        current_file_path = None
        default_doc_name = "Plain"
        _is_autosaving = False

        def is_modified(self) -> bool:
            return True

        def do_save(self, path: Path) -> bool:
            path.write_text("hello", encoding="utf-8")
            return True

    service = RecoveryService(recovery_dir=tmp_path)
    service._window = Plain()  # type: ignore[assignment]
    assert service.trigger_autosave(wait=True) is True
    (draft,) = list(tmp_path.iterdir())
    assert draft.read_text(encoding="utf-8") == "hello"
    service.cleanup()
