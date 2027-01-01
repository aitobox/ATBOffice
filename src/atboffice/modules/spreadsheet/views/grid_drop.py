# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The grid as a drop target: text, CSV/TSV/text files and images (issue 607, L30)."""

from __future__ import annotations

import csv
import io
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice, QMimeData
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage

from atboffice.core.editor_window import editor_window
from atboffice.modules.spreadsheet.models.tsv import parse_tsv, tsv_value

logger = logging.getLogger(__name__)

_TEXT_FILES = {".csv", ".tsv", ".txt", ".tab"}
_IMAGE_FILES = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}


def _accepts(mime: QMimeData | None) -> bool:
    """Text and image data; dragged files are left to the window, which opens them."""
    if mime is None or mime.hasUrls():
        return False
    return mime.hasImage() or mime.hasText()


class GridDropMixin:
    """Mixed into ``GridViewport``."""

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if not self.is_read_only() and _accepts(event.mimeData()):  # type: ignore[attr-defined]
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802
        if not self.is_read_only() and _accepts(event.mimeData()):  # type: ignore[attr-defined]
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if self.handle_drop(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def handle_drop(self, event: QDropEvent) -> bool:
        """Put the dropped content at the cell under the drop point."""
        mime = event.mimeData()
        if not _accepts(mime) or self.guard_protect(cell_edit=True):  # type: ignore[attr-defined]
            return False
        pos = event.position()
        x, y = self.map_from_device(pos.x(), pos.y())  # type: ignore[attr-defined]
        hit = self.hit_test(x, y)  # type: ignore[attr-defined]
        r = hit.row if hit.row is not None else self.selection.active_cell[0]  # type: ignore[attr-defined]
        c = hit.col if hit.col is not None else self.selection.active_cell[1]  # type: ignore[attr-defined]
        self.select_at(r, c)  # type: ignore[attr-defined]
        if mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            return self._drop_files([Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()])
        if mime.hasImage():
            image = QImage(mime.imageData())
            return self._drop_image(image)
        if mime.hasText():
            return self._drop_rows(parse_tsv(mime.text()))
        return False

    def _drop_rows(self, rows: list[list[str]]) -> bool:
        if not rows:
            return False
        ar, ac = self.selection.active_cell  # type: ignore[attr-defined]
        width = max(len(fields) for fields in rows)
        dest = (ar, ac, ar + len(rows) - 1, ac + max(width, 1) - 1)
        if self.guard_pivot_table([dest]):  # type: ignore[attr-defined]
            return False
        before = self._snapshot_state()  # type: ignore[attr-defined]
        for dr, fields in enumerate(rows):
            for dc, field in enumerate(fields):
                val, fmt = tsv_value(field)
                cell = self.model.ensure_cell(ar + dr, ac + dc)  # type: ignore[attr-defined]
                cell.value, cell.formula, cell.cached_value = val, None, None
                if fmt and cell.format_code == "General":
                    cell.format_code = fmt
        self._recalculate_workbook()  # type: ignore[attr-defined]
        self._commit_undo(before, action="paste")  # type: ignore[attr-defined]
        self.viewport().update()  # type: ignore[attr-defined]
        return True

    def _drop_image(self, image: QImage) -> bool:
        if image.isNull():
            return False
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        insert = getattr(editor_window(self), "insert_image_bytes", None)  # type: ignore[attr-defined]
        return bool(insert is not None and insert(bytes(buf.data()), "png", "Picture"))

    def _drop_files(self, paths: list[Path]) -> bool:
        done = False
        insert = getattr(editor_window(self), "insert_image_bytes", None)  # type: ignore[attr-defined]
        for path in paths:
            ext = path.suffix.lower()
            try:
                if ext in _IMAGE_FILES and insert is not None:
                    done = bool(insert(path.read_bytes(), ext, path.stem)) or done
                elif ext in _TEXT_FILES:
                    text = path.read_text(encoding="utf-8-sig", errors="replace")
                    rows: list[Any]
                    if ext == ".csv":
                        rows = [list(row) for row in csv.reader(io.StringIO(text))]
                    else:
                        rows = parse_tsv(text)
                    done = self._drop_rows(rows) or done
            except OSError:
                logger.exception("Could not read the dropped file %s", path)
        return done
