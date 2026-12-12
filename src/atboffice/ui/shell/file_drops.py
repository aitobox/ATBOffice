# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Files dropped on the Start Center or an editor window: open documents, insert pictures.

Documents open in the editor that owns their type (or bring forward the window that
already shows them). Pictures dropped on an editor are inserted into its document.
Anything else is refused with a message, rather than opened in the word processor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QMimeData
from PySide6.QtWidgets import QMessageBox, QWidget

from atboffice.core.i18n import safe_tr

#: Picture types every editor's insert-picture path can read.
IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
)


@dataclass
class DroppedFiles:
    """Local files from a drop, sorted by what can be done with them."""

    documents: list[Path] = field(default_factory=list)
    images: list[Path] = field(default_factory=list)
    unsupported: list[Path] = field(default_factory=list)


def _document_extensions() -> frozenset[str]:
    from atboffice.core.window_manager import WindowManager

    return WindowManager.document_extensions()


def classify_drop(mime: QMimeData | None, *, images: bool) -> DroppedFiles:
    """Sort the local files of ``mime``; ``images`` says whether pictures are wanted."""
    result = DroppedFiles()
    if mime is None or not mime.hasUrls():
        return result
    docs = _document_extensions()
    for url in mime.urls():
        local = url.toLocalFile()
        if not local:
            continue
        path = Path(local)
        suffix = path.suffix.lower()
        if path.is_file() and suffix in docs:
            result.documents.append(path)
        elif images and path.is_file() and suffix in IMAGE_EXTENSIONS:
            result.images.append(path)
        else:
            result.unsupported.append(path)
    return result


def can_accept(mime: QMimeData | None, *, images: bool) -> bool:
    """True when the drag carries at least one file this target can use."""
    found = classify_drop(mime, images=images)
    return bool(found.documents or found.images)


def report_unsupported(parent: QWidget | None, paths: list[Path]) -> None:
    """Tell the person which dropped files were not opened, and why."""
    if not paths:
        return
    names = "\n".join(p.name or str(p) for p in paths[:10])
    if len(paths) > 10:
        names += "\n…"
    QMessageBox.information(
        parent,
        safe_tr("无法打开文件"),
        safe_tr("以下文件不是受支持的文档类型，未能打开：\n{files}").format(files=names),
    )
