# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Write a document somewhere else, in another format, without moving it.

Unlike a save, an export leaves the session as it was: its path, its modified
mark and its undo history do not change. Editable formats go through the same
:class:`~atboffice.model.formats.FormatAdapter` a save uses. PDF and pictures
are painted by the editor's own printing code, which lives in the View layer, so
it is looked up by its dotted name when an export runs.

Painting needs the widget library: a desktop session has it, and a headless
process gets an application on the ``offscreen`` platform.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError
from atboffice.control.runtime import (
    UnsupportedDocumentError,
    ensure_widget_application,
    get_loader,
    is_offscreen,
    scratch_file,
    write_copy,
)
from atboffice.control.session import DocumentSession
from atboffice.model.formats import PRESENTATION, SPREADSHEET, WRITER

logger = logging.getLogger(__name__)

FORMAT_PDF = "pdf"
FORMAT_PNG = "png"

#: Each editor's :class:`~atboffice.ui.printing.page_export.PageSource`.
PAGE_SOURCES: dict[str, str] = {
    WRITER: "atboffice.modules.writer.views.export_pages:QuirePages",
    SPREADSHEET: "atboffice.modules.spreadsheet.views.export_pages:LedgerPages",
    PRESENTATION: "atboffice.modules.presentation.views.export_pages:LecternPages",
}
PAGE_WRITERS = "atboffice.ui.printing.page_export"

MIN_DPI, MAX_DPI = 36, 600


@dataclass
class ExportOptions:
    """How to export; they apply to PDF and PNG.

    Attributes:
        page: Only this page or slide, counted from 1; every page when omitted.
        dpi: Resolution of a PNG picture, 36 to 600.
        sheet: Ledger: the sheet to export; the active one when omitted.
        all_sheets: Ledger: export every visible sheet.
    """

    page: int | None = None
    dpi: int = 150
    sheet: str | None = None
    all_sheets: bool = False


def export_format(target: Path, name: str | None) -> str:
    """The format asked for, or the one ``target``'s extension names."""
    wanted = (name or target.suffix).lower().lstrip(".")
    if not wanted:
        raise CommandError(
            ERROR_INVALID_PARAMS, "Pass `format`, or a target path with an extension"
        )
    if name and target.suffix and target.suffix.lower().lstrip(".") != wanted:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"The target ends in {target.suffix}, and the format asked for is {wanted}",
        )
    return wanted


def export_session(
    session: DocumentSession,
    target: Path,
    *,
    format: str | None = None,
    options: ExportOptions | None = None,
    may_write: Callable[[Path], None] = lambda path: None,
) -> list[Path]:
    """Export ``session`` to ``target``; returns the files written.

    Several pages exported as pictures become ``name-1.png``, ``name-2.png`` and
    so on. ``may_write`` is asked about every file before any is written, and
    raises to refuse. Each file replaces its target only once it is complete.

    Raises:
        CommandError: The options do not fit the document.
        UnsupportedDocumentError: The editor does not write that format.
        OSError: A file could not be written.
    """
    wanted = export_format(target, format)
    if not target.suffix:
        target = target.with_name(f"{target.name}.{wanted}")
    opts = options if options is not None else ExportOptions()
    if wanted not in (FORMAT_PDF, FORMAT_PNG):
        may_write(target)
        return [write_copy(session, target)]
    if not MIN_DPI <= opts.dpi <= MAX_DPI:
        raise CommandError(ERROR_INVALID_PARAMS, f"dpi must be from {MIN_DPI} to {MAX_DPI}")
    if opts.sheet is not None and session.kind == SPREADSHEET:
        names = [sheet.name for sheet in session.model.sheets]
        if opts.sheet.casefold() not in [name.casefold() for name in names]:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"No sheet named {opts.sheet!r}", detail={"sheets": names}
            )

    ensure_widget_application()
    writers = importlib.import_module(PAGE_WRITERS)
    with _page_source(session, opts) as source:
        numbers = _chosen_pages(source, opts.page)
        if wanted == FORMAT_PDF:
            files = [target]
        elif len(numbers) == 1:
            files = [target]
        else:
            files = [target.with_name(f"{target.stem}-{n}{target.suffix}") for n in numbers]
        for file in files:
            may_write(file)
        target.parent.mkdir(parents=True, exist_ok=True)
        if wanted == FORMAT_PDF:
            with scratch_file(target) as scratch:
                writers.write_pdf(source, scratch, numbers)
        else:
            for file, number in zip(files, numbers, strict=True):
                with scratch_file(file) as scratch:
                    writers.write_png(source, scratch, number, opts.dpi)
    return files


@contextmanager
def _page_source(session: DocumentSession, options: ExportOptions) -> Iterator[Any]:
    """The editor's pages of ``session``, let go of afterwards."""
    dotted = PAGE_SOURCES.get(session.kind)
    if dotted is None:
        raise UnsupportedDocumentError(f"{session.kind} documents cannot be drawn")
    module, _, name = dotted.partition(":")
    source = getattr(importlib.import_module(module), name)(
        session, sheet=options.sheet, all_sheets=options.all_sheets
    )
    try:
        yield source
    finally:
        source.close()
        if is_offscreen():
            # A headless process runs no Qt event loop to delete the view for us.
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def _chosen_pages(source: Any, page: int | None) -> list[int]:
    """The page numbers to export."""
    numbers: list[int] = source.numbers()
    if page is None:
        if not numbers:
            raise CommandError(ERROR_INVALID_PARAMS, "There is nothing to export")
        return numbers
    # A deck also has hidden slides, exported when asked for by number.
    last = source.total() if hasattr(source, "total") else len(numbers)
    if not 1 <= page <= last:
        raise CommandError(ERROR_INVALID_PARAMS, f"There is no page {page}", detail={"pages": last})
    return [page]


def writable_formats(kind: str) -> list[str]:
    """What :func:`export_session` can write for a document kind, without dots."""
    loader = get_loader(kind)
    found = [ext.lstrip(".") for ext in loader.write_extensions] if loader else []
    return [*found, FORMAT_PDF, FORMAT_PNG] if kind in PAGE_SOURCES else found


__all__ = [
    "ExportOptions",
    "export_format",
    "export_session",
    "writable_formats",
]
