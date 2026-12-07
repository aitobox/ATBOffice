# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office Clipboard pane: shared history, Ledger paste and Paste All (issue #507)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor, QGuiApplication, QImage

from atboffice.modules.writer.models.document import Paragraph, plain_text
from atboffice.ui.panes.clipboard_pane import ClipboardHistory, ClipItem
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def history(qapp) -> ClipboardHistory:
    hist = ClipboardHistory.instance()
    hist.clear()
    yield hist
    hist.clear()


def _window(cls: type, qtbot) -> Any:
    win = cls()
    qtbot.addWidget(win)
    win.init_task_pane_dock() if getattr(win, "clipboard_pane", None) is None else None
    return win


def test_history_is_shared_once_across_windows(qtbot, qapp, history) -> None:
    quire = _window(QuireWindow, qtbot)
    ledger = _window(LedgerWindow, qtbot)
    QGuiApplication.clipboard().setText("shared clip")
    qapp.processEvents()
    assert quire.clipboard_pane.count() == 1
    assert ledger.clipboard_pane.count() == 1
    # Pasting a clip from one window must not collect it again anywhere.
    ledger.clipboard_pane.paste_item(ledger.clipboard_pane.items()[0])
    qapp.processEvents()
    assert quire.clipboard_pane.count() == 1
    for w in (quire, ledger):
        w.set_modified(False)


def test_custom_mime_is_kept_and_images_deduplicated(qapp, history) -> None:
    mime = QMimeData()
    mime.setText("a\tb")
    mime.setData("application/x-atboffice-cells", b"payload")
    QGuiApplication.clipboard().setMimeData(mime)
    qapp.processEvents()
    clip = history.items()[0]
    assert bytes(clip.mime_data.data("application/x-atboffice-cells").data()) == b"payload"

    img = QImage(4, 4, QImage.Format.Format_ARGB32)
    img.fill(QColor("#ff0000"))
    history.add(ClipItem(item_type="image", mime_data=_image_mime(img)))
    history.add(ClipItem(item_type="image", mime_data=_image_mime(img)))
    assert len(history.items()) == 2  # text clip + one image
    other = QImage(4, 4, QImage.Format.Format_ARGB32)
    other.fill(QColor("#00ff00"))
    history.add(ClipItem(item_type="image", mime_data=_image_mime(other)))
    assert len(history.items()) == 3


def _image_mime(img: QImage) -> QMimeData:
    mime = QMimeData()
    mime.setImageData(img)
    return mime


def test_ledger_clip_click_pastes_into_active_cell(qtbot, qapp, history) -> None:
    ledger = _window(LedgerWindow, qtbot)
    ledger.clipboard_pane.add_clip_item(ClipItem(text="from pane"))
    ledger.spreadsheet_view.selection.select_cell(2, 1)
    ledger.formula_bar.setFocus() if hasattr(ledger.formula_bar, "setFocus") else None
    ledger.clipboard_pane.paste_item(ledger.clipboard_pane.items()[0])
    assert ledger.spreadsheet_view.model.get_cell_value(2, 1) == "from pane"
    assert ledger.is_modified
    ledger.set_modified(False)


def test_ledger_paste_all_fills_successive_rows(qtbot, qapp, history) -> None:
    ledger = _window(LedgerWindow, qtbot)
    pane = ledger.clipboard_pane
    pane.add_clip_item(ClipItem(text="first"))
    pane.add_clip_item(ClipItem(text="second"))
    ledger.spreadsheet_view.selection.select_cell(0, 0)
    pane.paste_all()
    model = ledger.spreadsheet_view.model
    assert model.get_cell_value(0, 0) == "first"
    assert model.get_cell_value(1, 0) == "second"
    ledger.set_modified(False)


def test_quire_paste_all_separates_clips_into_paragraphs(qtbot, qapp, history) -> None:
    quire = _window(QuireWindow, qtbot)
    pane = quire.clipboard_pane
    pane.add_clip_item(ClipItem(text="alpha"))
    pane.add_clip_item(ClipItem(text="beta"))
    quire.writer_view.canvas_view.setFocus()
    pane.paste_all()
    doc = quire.writer_view.canvas_view.doc
    texts = [plain_text(b) for b in doc.main.blocks if isinstance(b, Paragraph)]
    assert "alpha" in texts and "beta" in texts
    quire.set_modified(False)
