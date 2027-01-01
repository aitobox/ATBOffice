# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Which files an embedded editor can open, and what it can do with them."""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from atboffice.model.formats import (
    PRESENTATION,
    SPREADSHEET,
    WRITER,
    FormatAdapter,
    get_format_registry,
)

logger = logging.getLogger(__name__)

Kind = Literal["writer", "spreadsheet", "presentation"]

#: Left to the host's own text and web viewers unless it asks for them.
TEXT_SUFFIXES = frozenset({".txt", ".md", ".markdown", ".csv", ".tsv", ".html", ".htm"})
MARKDOWN_ZIP_ID = "atboffice.writer.markdown_zip"

#: Where a document that cannot be written back to its own format is saved instead.
_SAVE_AS = {WRITER: ".docx", SPREADSHEET: ".xlsx", PRESENTATION: ".pptx"}


@dataclass(frozen=True)
class EmbedCapabilities:
    """What an embedded editor can do with one file.

    Attributes:
        supported: An embedded editor opens the file.
        kind: The editor that opens it.
        adapter_id: The format adapter that reads it, e.g. ``"atboffice.writer.docx"``.
        can_read: The file can be read.
        can_write: The file can be saved in place.
        supports_encrypted: Files of this format may be protected with a password.
        suggested_save_ext: The extension to save under when the file cannot be saved in
            place, such as ``".xlsx"`` for an ``.xls`` workbook; None when it can.
    """

    supported: bool
    kind: Kind | None
    adapter_id: str | None
    can_read: bool
    can_write: bool
    supports_encrypted: bool
    suggested_save_ext: str | None


UNSUPPORTED = EmbedCapabilities(
    supported=False,
    kind=None,
    adapter_id=None,
    can_read=False,
    can_write=False,
    supports_encrypted=False,
    suggested_save_ext=None,
)


def writer_for(kind: str, path: Path) -> FormatAdapter | None:
    """The adapter that saves a document of ``kind`` under ``path``'s extension, if any."""
    if kind == WRITER:
        from atboffice.modules.writer.io import adapters as writer_io

        return writer_io.writer_for(path)
    if kind == SPREADSHEET:
        from atboffice.modules.spreadsheet.io import adapters as spreadsheet_io

        return spreadsheet_io.writer_for(path)
    from atboffice.modules.presentation.io import adapters as presentation_io

    return presentation_io.writer_for(path)


def _holds_markdown(path: Path) -> bool:
    """Whether ``path`` is an archive with a Markdown file in it, as Quire saves them."""
    try:
        with zipfile.ZipFile(path) as archive:
            return any(name.lower().endswith((".md", ".markdown")) for name in archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def probe(path: str | Path, *, office_only: bool = True) -> EmbedCapabilities:
    """Look at a file's name and first bytes and say what an embedded editor can do with it.

    Args:
        path: The file. One that is missing or cannot be read is not supported.
        office_only: Leave text, Markdown, CSV and HTML files to the host's own viewers.
    """
    file = Path(path)
    suffix = file.suffix.lower()
    if office_only and suffix in TEXT_SUFFIXES:
        return UNSUPPORTED
    registry = get_format_registry()
    try:
        if not file.is_file():
            return UNSUPPORTED
        adapter = registry.find_adapter(file, readable=True)
        if adapter is None and suffix == ".zip" and not office_only and _holds_markdown(file):
            adapter = registry.get(MARKDOWN_ZIP_ID)
    except OSError:
        logger.info("Cannot read %s", file, exc_info=True)
        return UNSUPPORTED
    if adapter is None or adapter.kind not in _SAVE_AS:
        return UNSUPPORTED
    if office_only and adapter.id == MARKDOWN_ZIP_ID:
        return UNSUPPORTED
    can_write = writer_for(adapter.kind, file) is not None
    return EmbedCapabilities(
        supported=True,
        kind=adapter.kind,  # type: ignore[arg-type]
        adapter_id=adapter.id,
        can_read=True,
        can_write=can_write,
        supports_encrypted=adapter.capabilities.supports_encrypted,
        suggested_save_ext=None if can_write else _SAVE_AS[adapter.kind],
    )
