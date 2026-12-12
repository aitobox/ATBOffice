# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #555: failed opens leave no window behind, and a file opens in one window only."""

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.core.recent_files import RecentFilesManager
from atboffice.core.window_manager import WindowManager
from atboffice.ui.shell.base_window import BaseOfficeWindow, FileOpenCancelled

GOOD_FILES = {
    "quire": Path("tests/docs/word/docx/libreoffice__strict.docx"),
    "ledger": Path("tests/docs/excel/xlsx/libreoffice__cell-value.xlsx"),
    "lectern": Path("tests/docs/powerpoint/pptx/poi__56812.pptx"),
}
SUFFIXES = {"quire": ".docx", "ledger": ".xlsx", "lectern": ".pptx"}


@pytest.fixture
def wm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A fresh WindowManager with private recent files and silenced error dialogs."""
    WindowManager.reset_instance()
    mgr = WindowManager.get_instance()
    mgr.recent_files = RecentFilesManager(storage_path=tmp_path / "recents.json")
    dialogs: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: dialogs.append("critical"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: dialogs.append("warning"))
    mgr.test_dialogs = dialogs  # type: ignore[attr-defined]
    yield mgr
    for win in list(mgr.active_windows):
        win.set_modified(False)
        win.close()
    if mgr.start_center is not None:
        mgr.start_center.close()
    WindowManager.reset_instance()


def _visible_editor_windows() -> list[BaseOfficeWindow]:
    return [
        w
        for w in QApplication.topLevelWidgets()
        if isinstance(w, BaseOfficeWindow) and w.isVisible() and w.app_type != "start_center"
    ]


def _open(mgr: WindowManager, app_type: str, path: Path) -> BaseOfficeWindow | None:
    return getattr(mgr, f"open_{app_type}")(path)


@pytest.mark.parametrize("app_type", ["quire", "ledger", "lectern"])
def test_corrupt_file_leaves_no_window_and_leaves_recents(qtbot, wm, tmp_path, app_type):
    bad = tmp_path / f"broken{SUFFIXES[app_type]}"
    bad.write_bytes(b"PK\x03\x04 this is not a real package" * 4)
    wm.recent_files.add_file(bad, app_type)
    before = len(_visible_editor_windows())

    win = _open(wm, app_type, bad)

    assert win is None
    assert wm.active_windows == set()
    assert len(_visible_editor_windows()) == before
    assert wm.test_dialogs, "the person must still see why the open failed"
    assert not any(Path(e.path) == bad.resolve() for e in wm.recent_files.get_entries())


@pytest.mark.parametrize("app_type", ["quire", "ledger", "lectern"])
def test_missing_file_leaves_no_window(qtbot, wm, tmp_path, app_type):
    missing = tmp_path / f"gone{SUFFIXES[app_type]}"
    wm.recent_files.add_file(missing, app_type)

    assert wm.open_file_auto(missing) is None
    assert wm.active_windows == set()
    assert not any(Path(e.path) == missing.resolve() for e in wm.recent_files.get_entries())


def test_cancelled_open_keeps_recent_entry(qtbot, wm, tmp_path, monkeypatch):
    """A cancelled password prompt is not a broken file, so Recent Files keeps it."""
    doc = tmp_path / "locked.docx"
    doc.write_bytes(GOOD_FILES["quire"].read_bytes())
    wm.recent_files.add_file(doc, "quire")

    def cancel(self, path):
        raise FileOpenCancelled("password prompt cancelled")

    from atboffice.ui.shell.quire_window import QuireWindow

    monkeypatch.setattr(QuireWindow, "do_open", cancel)
    assert wm.open_quire(doc) is None
    assert wm.active_windows == set()
    assert any(Path(e.path) == doc.resolve() for e in wm.recent_files.get_entries())


@pytest.mark.parametrize("app_type", ["quire", "ledger", "lectern"])
def test_reopening_an_open_file_activates_its_window(qtbot, wm, app_type):
    path = GOOD_FILES[app_type].resolve()

    first = _open(wm, app_type, path)
    assert first is not None
    qtbot.addWidget(first)
    # A different spelling of the same path must still match.
    second = wm.open_file_auto(path.parent / ".." / path.parent.name / path.name)

    assert second is first
    assert len(wm.active_windows) == 1


def test_file_open_inside_a_window_defers_to_the_window_that_has_it(qtbot, wm):
    path = GOOD_FILES["quire"].resolve()
    owner = wm.open_quire(path)
    other = wm.open_quire()
    assert owner is not None
    qtbot.addWidget(owner)
    qtbot.addWidget(other)

    assert other.open_file(path) is False
    assert other.last_open_failure == "already_open"
    assert other.current_file_path is None
    assert owner.current_file_path == path
