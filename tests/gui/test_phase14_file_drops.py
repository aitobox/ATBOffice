# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #559: editors take dropped files, and nothing unsupported opens in Quire."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from atboffice.core.recent_files import RecentFilesManager
from atboffice.core.window_manager import WindowManager
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.shell.start_center import StartCenterWindow

XLSX = Path("tests/docs/excel/xlsx/libreoffice__cell-value.xlsx")


@pytest.fixture
def wm(tmp_path, monkeypatch):
    WindowManager.reset_instance()
    mgr = WindowManager.get_instance()
    mgr.recent_files = RecentFilesManager(storage_path=tmp_path / "recents.json")
    infos: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: infos.append(a[2]))
    mgr.test_infos = infos  # type: ignore[attr-defined]
    yield mgr
    for win in list(mgr.active_windows):
        win.set_modified(False)
        win.close()
    WindowManager.reset_instance()


def _mime(*paths: Path) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p.resolve())) for p in paths])
    return mime


def _drop(widget, *paths: Path) -> QDropEvent:
    mime = _mime(*paths)
    enter = QDragEnterEvent(
        QPointF(10, 10).toPoint(),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.dragEnterEvent(enter)
    event = QDropEvent(
        QPointF(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.dropEvent(event)
    event.enter_accepted = enter.isAccepted()  # type: ignore[attr-defined]
    return event


def _png(tmp_path: Path) -> Path:
    path = tmp_path / "dot.png"
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    assert image.save(str(path))
    return path


def test_start_center_open_filter_lists_every_supported_extension(qtbot, wm, monkeypatch):
    seen: list[str] = []

    def fake_dialog(*args, **kwargs):
        seen.append(args[3])
        return "", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_dialog)
    center = StartCenterWindow()
    qtbot.addWidget(center)
    center._on_open_file_clicked()
    first_group = seen[0].split(";;")[0]
    listed = {"." + ext for ext in re.findall(r"\*\.(\w+)", first_group)}
    supported = (
        WindowManager.QUIRE_EXTENSIONS
        | WindowManager.LEDGER_EXTENSIONS
        | WindowManager.LECTERN_EXTENSIONS
    )
    assert supported - listed == set()


def test_start_center_refuses_pictures_and_unknown_files(qtbot, wm, tmp_path):
    center = StartCenterWindow()
    qtbot.addWidget(center)
    note = tmp_path / "notes.xyz"
    note.write_text("x")
    event = _drop(center, _png(tmp_path), note)
    assert not wm.active_windows
    assert not event.enter_accepted
    assert len(wm.test_infos) == 1
    assert "dot.png" in wm.test_infos[0] and "notes.xyz" in wm.test_infos[0]


def test_start_center_routes_a_dropped_workbook_to_ledger(qtbot, wm, tmp_path):
    center = StartCenterWindow()
    qtbot.addWidget(center)
    book = tmp_path / "book.xlsx"
    shutil.copy(XLSX, book)
    event = _drop(center, book)
    assert event.enter_accepted
    assert [w.app_type for w in wm.active_windows] == ["ledger"]


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_editor_opens_a_dropped_document(qtbot, wm, tmp_path, monkeypatch, cls):
    win = cls()
    qtbot.addWidget(win)
    assert win.acceptDrops()
    opened: list[Path] = []
    monkeypatch.setattr(wm, "open_file_auto", lambda p: opened.append(Path(p)))
    book = tmp_path / "book.xlsx"
    shutil.copy(XLSX, book)
    event = _drop(win, book)
    assert event.enter_accepted
    assert opened == [book.resolve()]


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_editor_inserts_a_dropped_picture(qtbot, wm, tmp_path, monkeypatch, cls):
    win = cls()
    qtbot.addWidget(win)
    inserted: list[tuple[int, str, str]] = []

    def fake_insert(data: bytes, ext: str = "png", name: str = "") -> bool:
        inserted.append((len(data), ext, name))
        return True

    monkeypatch.setattr(win, "insert_image_bytes", fake_insert)
    picture = _png(tmp_path)
    event = _drop(win, picture)
    assert event.enter_accepted
    assert inserted == [(picture.stat().st_size, "png", "dot")]


def _pictures(win) -> int:
    from atboffice.modules.writer.models.drawing import PictureItem

    doc = win.writer_view.canvas_view.doc
    return sum(isinstance(it, PictureItem) for p in doc.main.paras for it in p.runs)


def test_quire_drop_really_inserts_an_undoable_picture(qtbot, wm, tmp_path):
    win = QuireWindow()
    qtbot.addWidget(win)
    assert _pictures(win) == 0
    _drop(win, _png(tmp_path))
    assert _pictures(win) == 1
    assert win.is_modified
    win.undo()
    assert _pictures(win) == 0


@pytest.mark.parametrize("cls", [QuireWindow, LedgerWindow, LecternWindow])
def test_drag_over_the_editing_area_reaches_the_window(qtbot, wm, tmp_path, monkeypatch, cls):
    """The canvas, grid or slide view must not swallow a file drag before the window sees it."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    win = cls()
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    qtbot.waitExposed(win)
    seen: list[bool] = []
    original = win.dragEnterEvent

    def spy(event):
        seen.append(True)
        original(event)

    monkeypatch.setattr(win, "dragEnterEvent", spy)
    target = QApplication.widgetAt(win.mapToGlobal(QPoint(500, 400)))
    assert target is not None and win.isAncestorOf(target)
    mime = _mime(_png(tmp_path))  # the event does not own its mime data
    event = QDragEnterEvent(
        QPoint(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(target, event)
    assert seen and event.isAccepted()
