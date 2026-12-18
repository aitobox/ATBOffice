# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire document I/O subsystem: DOCX, DOCM, Markdown (GFM/ZIP), RTF, and HTML.

The readers and writers load on first use, so registering Quire's format
adapters (``atboffice.modules.writer.io.adapters``) at startup does not pull in
the DOCX reader or Qt widgets until a document is opened.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.modules.writer.io.docx_reader import DocxReader, read_docx
    from atboffice.modules.writer.io.docx_writer import DocxWriter, write_docx
    from atboffice.modules.writer.io.html_io import (
        HtmlReader,
        HtmlWriter,
        read_html,
        web_page,
        write_html,
    )
    from atboffice.modules.writer.io.markdown_io import (
        MarkdownReader,
        MarkdownWriter,
        read_markdown,
        read_markdown_zip,
        write_markdown,
        write_markdown_zip,
    )
    from atboffice.modules.writer.io.rtf_io import RtfReader, RtfWriter, read_rtf, write_rtf

_EXPORTS: dict[str, str] = {
    "DocxReader": "docx_reader",
    "read_docx": "docx_reader",
    "DocxWriter": "docx_writer",
    "write_docx": "docx_writer",
    "HtmlReader": "html_io",
    "HtmlWriter": "html_io",
    "read_html": "html_io",
    "web_page": "html_io",
    "write_html": "html_io",
    "MarkdownReader": "markdown_io",
    "MarkdownWriter": "markdown_io",
    "read_markdown": "markdown_io",
    "read_markdown_zip": "markdown_io",
    "write_markdown": "markdown_io",
    "write_markdown_zip": "markdown_io",
    "RtfReader": "rtf_io",
    "RtfWriter": "rtf_io",
    "read_rtf": "rtf_io",
    "write_rtf": "rtf_io",
}

__all__ = [
    "DocxReader",
    "DocxWriter",
    "HtmlReader",
    "HtmlWriter",
    "MarkdownReader",
    "MarkdownWriter",
    "RtfReader",
    "RtfWriter",
    "read_docx",
    "read_html",
    "read_markdown",
    "read_markdown_zip",
    "read_rtf",
    "web_page",
    "write_docx",
    "write_html",
    "write_markdown",
    "write_markdown_zip",
    "write_rtf",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
