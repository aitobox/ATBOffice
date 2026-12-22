# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's file formats as :class:`~atboffice.model.formats.FormatAdapter` plugins.

``QuireWindow`` used to pick a reader and a writer with an ``if ext in`` chain
that also sniffed the file's first bytes and showed the text-encoding warning
itself. Each format is now one adapter, so a window, a headless script and an
MCP agent open and save a document through the same code:

>>> result = read_document(Path("notes.txt"))
>>> result.warnings  # an undecodable byte run is reported, not shown
[]

Nothing here opens a dialog. What the window used to show is *returned*:
``ReadResult.warnings`` holds translatable source strings (the lossy text
import), and ``ReadResult.metadata`` says what was read (the encoding of a
text file, the adapter that read it). The window still asks about Word
compatibility losses before it saves a ``.docx``; :data:`DOCX_ADAPTER_ID`
tells it which save that is.

The readers are imported inside each method, so registering these adapters at
startup costs nothing until a document is actually opened.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import IO, Any

from atboffice.model.formats import (
    EXTENSION_PRIORITY,
    SNIFF_PRIORITY,
    WRITER,
    BaseFormatAdapter,
    FormatAdapter,
    FormatCapabilities,
    ReadOptions,
    ReadResult,
    UnsupportedFormatError,
    WriteOptions,
    WriterFormatAdapter,
    looks_like_markup,
    strip_bom,
)

logger = logging.getLogger(__name__)

#: Above the routing-only ``atboffice.writer`` adapter, so a Quire format is
#: read by the adapter that can actually read it.
QUIRE_IO_PRIORITY = EXTENSION_PRIORITY + 10

#: Above the routing-only markup sniffer (which only recognises the file) and
#: below the XML spreadsheet sniffer, so an Excel page saved as ``.xml`` still
#: opens in Ledger.
QUIRE_MARKUP_PRIORITY = SNIFF_PRIORITY - 5

#: Extensions each adapter handles.
DOCX_EXTENSIONS: tuple[str, ...] = (".docx", ".docm", ".dotx", ".dotm")
RTF_EXTENSIONS: tuple[str, ...] = (".rtf",)
HTML_EXTENSIONS: tuple[str, ...] = (".html", ".htm")
MARKDOWN_EXTENSIONS: tuple[str, ...] = (".md", ".markdown")
MARKDOWN_ZIP_EXTENSIONS: tuple[str, ...] = (".zip",)
TEXT_EXTENSIONS: tuple[str, ...] = (".txt",)

#: Word saves RTF and HTML under these names; the bytes decide which it is.
DISGUISED_EXTENSIONS: tuple[str, ...] = (".doc", ".dot")
#: Markup Quire reads as HTML whatever the extension says.
MARKUP_EXTENSIONS: tuple[str, ...] = (*DISGUISED_EXTENSIONS, ".xml")

DOCX_ADAPTER_ID = "atboffice.writer.docx"

#: The warning a text import returns when some bytes could not be decoded.
#: ``{0}`` is the file's name.
LOSSY_TEXT_WARNING = "“{0}”中有无法识别的字符，已显示为 �。保存前请检查文本。"


def _suffix(path: Path | None) -> str:
    return path.suffix.lower() if path is not None else ""


def _source_bytes(source: Path | bytes) -> bytes:
    return source if isinstance(source, bytes) else Path(source).read_bytes()


def _source_name(source: Path | bytes, options: ReadOptions) -> str:
    if options.path is not None:
        return options.path.name
    if isinstance(source, Path):
        return source.name
    return ""


def _write_bytes(target: Path | IO[bytes], payload: bytes) -> None:
    """Write ``payload`` to a path or an open binary stream."""
    if isinstance(target, (str, Path)):
        destination = Path(target)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
    else:
        target.write(payload)


def _source_text(source: Path | bytes) -> str:
    """UTF-8 text of ``source``; a file is read with universal newlines, as before."""
    if isinstance(source, bytes):
        return source.decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


def _write_text(target: Path | IO[bytes], text: str) -> None:
    """Write UTF-8 text; a file gets the platform's line endings, as before."""
    if isinstance(target, (str, Path)):
        destination = Path(target)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
    else:
        target.write(text.encode("utf-8"))


def _require_document(model: Any, adapter_id: str) -> Any:
    """``model`` if it looks like a Quire Document; otherwise a typed refusal."""
    if model is None or not hasattr(model, "main"):
        raise UnsupportedFormatError(f"Adapter {adapter_id!r} writes documents, got {model!r}")
    return model


def is_rtf(head: bytes) -> bool:
    """Whether ``head`` starts an RTF document (after any BOM and white space)."""
    return strip_bom(head).lstrip().startswith(b"{\\rtf")


def empty_document() -> Any:
    """The one-paragraph document a zero-byte file opens as."""
    from atboffice.modules.writer.models.document import Document, Paragraph

    doc = Document()
    doc.main.blocks.append(Paragraph())
    return doc


def document_plain_text(doc: Any) -> str:
    """Flatten a Quire document to plain text: one line per paragraph, tab-separated cells."""
    from atboffice.modules.writer.models.document import Paragraph, Table, plain_text

    lines: list[str] = []

    def walk(blocks: Any) -> None:
        for block in blocks or []:
            if isinstance(block, Paragraph):
                lines.append(plain_text(block))
            elif isinstance(block, Table):
                for row in block.rows:
                    cell_texts = []
                    for cell in row.cells:
                        cell_lines: list[str] = []
                        for inner in cell.blocks or []:
                            if isinstance(inner, Paragraph):
                                cell_lines.append(plain_text(inner))
                        cell_texts.append(" ".join(t for t in cell_lines if t))
                    lines.append("\t".join(cell_texts))

    main = getattr(doc, "main", None)
    walk(getattr(main, "blocks", None))
    return "\n".join(lines) + ("\n" if lines else "")


class QuireFormatAdapter(BaseFormatAdapter):
    """Shared declarations for Quire's adapters."""

    kind = WRITER
    priority = QUIRE_IO_PRIORITY


class DocxFormatAdapter(QuireFormatAdapter):
    """Word documents, read and written by patching the package XML in place.

    An encrypted package is decrypted by the shared pre-stage first and handed
    over as bytes.
    """

    id = DOCX_ADAPTER_ID
    extensions = DOCX_EXTENSIONS
    capabilities = FormatCapabilities(
        can_read=True, can_write=True, lossless_preserve=True, supports_encrypted=True
    )

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.writer.io.docx_reader import read_docx

        doc = read_docx(source)
        return ReadResult(model=doc, metadata={"losses": getattr(doc, "losses", None)})

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.writer.io.docx_writer import write_docx

        doc = _require_document(model, self.id)
        if isinstance(target, (str, Path)):
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            write_docx(doc, Path(target))
        else:
            target.write(write_docx(doc))


class RtfFormatAdapter(QuireFormatAdapter):
    """Rich Text Format, including the ``.doc`` files Word saves as RTF."""

    id = "atboffice.writer.rtf"
    extensions = (*RTF_EXTENSIONS, *DISGUISED_EXTENSIONS)
    write_extensions: tuple[str, ...] = RTF_EXTENSIONS
    sniffs_content = True
    #: ``.rtf`` is recognised by name; only these need the file's bytes.
    sniffed_extensions: tuple[str, ...] = DISGUISED_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """``.rtf`` by name; ``.doc``/``.dot`` when the bytes start ``{\\rtf``."""
        ext = _suffix(path)
        if ext in RTF_EXTENSIONS:
            return True
        return ext in DISGUISED_EXTENSIONS and bool(head) and is_rtf(head)

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.writer.io.rtf_io import RtfReader

        return ReadResult(model=RtfReader().read(_source_bytes(source)))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.writer.io.rtf_io import write_rtf

        _write_bytes(target, write_rtf(_require_document(model, self.id)))


class HtmlFormatAdapter(QuireFormatAdapter):
    """Web pages, and the ``.doc``/``.dot``/``.xml`` files Word saves as HTML or XML."""

    id = "atboffice.writer.html"
    extensions = (*HTML_EXTENSIONS, *MARKUP_EXTENSIONS)
    write_extensions: tuple[str, ...] = HTML_EXTENSIONS
    priority = QUIRE_MARKUP_PRIORITY
    sniffs_content = True
    #: ``.html``/``.htm`` are recognised by name; only these need the file's bytes.
    sniffed_extensions: tuple[str, ...] = MARKUP_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """``.html``/``.htm`` by name; the disguised names when the bytes are markup.

        A routed file still needs one of Word's markers, as the routing sniffer
        asks, so an unmarked ``.xml`` is not claimed for the word processor;
        :func:`read_document` reads any markup once Quire has been handed it.
        """
        from atboffice.model.formats import WRITER_MARKUP_MARKERS, markup_text

        ext = _suffix(path)
        if ext in HTML_EXTENSIONS:
            return True
        if ext not in MARKUP_EXTENSIONS or not head or not looks_like_markup(head):
            return False
        text = markup_text(head)
        return any(marker in text for marker in WRITER_MARKUP_MARKERS)

    def opens_in_quire(self, path: Path | None, head: bytes) -> bool:
        """Whether Quire reads ``path`` as HTML once it has been handed the file.

        Quire has always read any markup ``.doc``/``.dot``/``.xml`` as HTML,
        marker or not, so a file opened in Quire directly keeps doing so.
        """
        if self.can_read(path, head):
            return True
        return _suffix(path) in MARKUP_EXTENSIONS and bool(head) and looks_like_markup(head)

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.writer.io.html_io import read_html

        return ReadResult(model=read_html(source))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.writer.io.html_io import write_html

        doc = _require_document(model, self.id)
        if isinstance(target, (str, Path)):
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            write_html(doc, Path(target))
        else:
            target.write(write_html(doc).encode("utf-8"))


class MarkdownFormatAdapter(QuireFormatAdapter):
    """Markdown text (UTF-8); pictures are not written next to the file."""

    id = "atboffice.writer.markdown"
    extensions = MARKDOWN_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.writer.io.markdown_io import MarkdownReader

        return ReadResult(model=MarkdownReader().read(_source_text(source)))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.writer.io.markdown_io import write_markdown

        text, _images = write_markdown(_require_document(model, self.id))
        _write_text(target, text)


class MarkdownZipFormatAdapter(QuireFormatAdapter):
    """A ``.zip`` bundle of one Markdown file and its pictures.

    Quire saves these; it does not route a ``.zip`` to itself when one is
    opened, so :meth:`can_read` declines and a caller reads a bundle by asking
    this adapter directly.
    """

    id = "atboffice.writer.markdown_zip"
    extensions = MARKDOWN_ZIP_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """Never claim a ``.zip`` by itself: most archives are not documents."""
        return False

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.writer.io.markdown_io import read_markdown_zip

        return ReadResult(model=read_markdown_zip(source))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.writer.io.markdown_io import write_markdown_zip

        _write_bytes(target, write_markdown_zip(_require_document(model, self.id)))


class TextFormatAdapter(QuireFormatAdapter):
    """Plain text: one paragraph per line in, one line per paragraph out (UTF-8)."""

    id = "atboffice.writer.text"
    extensions = TEXT_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        """Decode the text; undecodable bytes become U+FFFD and a returned warning."""
        from atboffice.modules.writer.io.text_io import decode_text
        from atboffice.modules.writer.models.document import (
            Document,
            Paragraph,
            Story,
            TextItem,
        )

        decoded = decode_text(_source_bytes(source))
        doc = Document()
        doc.main = Story(kind="main", blocks=[])
        for line in decoded.text.splitlines() or [""]:
            paragraph = Paragraph()
            paragraph.runs.append(TextItem(text=line))
            doc.main.blocks.append(paragraph)
        warnings: list[str] = []
        if decoded.lossy:  # say so rather than silently replace the bytes (#575)
            logger.warning(
                "Undecodable bytes in %s replaced with U+FFFD", _source_name(source, options)
            )
            warnings.append(LOSSY_TEXT_WARNING)
        return ReadResult(
            model=doc,
            warnings=warnings,
            metadata={"encoding": decoded.encoding, "lossy": decoded.lossy},
        )

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        _write_text(target, document_plain_text(_require_document(model, self.id)))


def writer_adapters() -> list[FormatAdapter]:
    """Quire's readers and writers, for :func:`~atboffice.model.formats.builtin_adapters`."""
    return [
        DocxFormatAdapter(),
        RtfFormatAdapter(),
        HtmlFormatAdapter(),
        MarkdownFormatAdapter(),
        MarkdownZipFormatAdapter(),
        TextFormatAdapter(),
    ]


def reader_for(path: Path, head: bytes) -> FormatAdapter | None:
    """The Quire adapter that reads ``path`` once Quire has been handed it, if any."""
    from atboffice.model.formats import get_format_registry

    registry = get_format_registry()
    html = registry.get(HtmlFormatAdapter.id)
    if isinstance(html, HtmlFormatAdapter) and html.opens_in_quire(path, head):
        # Markup wins over an RTF or binary guess, as the window always read it.
        return html
    return registry.find_adapter(path, head, kind=WRITER, readable=True)


def read_document(
    path: str | Path,
    options: ReadOptions | None = None,
    *,
    source: Path | bytes | None = None,
) -> ReadResult:
    """Read a word-processing file with the Quire adapter that handles it.

    ``source`` replaces the file's bytes (the decrypted payload of a protected
    package) while ``path`` still names the file.

    Raises:
        UnsupportedFormatError: No Quire adapter reads ``path`` (a binary
            Word 97–2003 ``.doc``, for one).
    """
    from atboffice.model.formats import get_format_registry

    target = Path(path)
    if source is None and target.is_file() and target.stat().st_size == 0:
        # A zero-byte file opens as an empty document whatever its extension.
        return ReadResult(model=empty_document(), metadata={"empty": True})
    registry = get_format_registry()
    adapter: FormatAdapter | None
    if isinstance(source, bytes) and source[:2] == b"PK":
        # A decrypted package is an OOXML ZIP whatever the file was called.
        adapter = registry.get(DOCX_ADAPTER_ID)
    else:
        if isinstance(source, bytes):
            head = source[:512]
        else:
            head = registry.read_head(target) if target.is_file() else b""
        adapter = reader_for(target, head)
    if adapter is None or not adapter.capabilities.can_read:
        raise UnsupportedFormatError(f"Quire cannot open {target.name}")
    opts = options if options is not None else ReadOptions()
    if opts.path is None:
        opts.path = target
    result = adapter.read(source if source is not None else target, opts)
    result.metadata.setdefault("adapter", adapter.id)
    result.metadata.setdefault("kind", adapter.kind)
    return result


def writer_for(path: Path) -> FormatAdapter | None:
    """The Quire adapter that saves files with ``path``'s extension, if any."""
    from atboffice.model.formats import get_format_registry

    ext = _suffix(path)
    for adapter in get_format_registry().adapters:
        # The routing-only adapter declares can_write for the OOXML family but
        # refuses to write, so it is never the answer.
        if adapter.kind != WRITER or isinstance(adapter, WriterFormatAdapter):
            continue
        if not adapter.capabilities.can_write:
            continue
        if ext in getattr(adapter, "write_extensions", adapter.extensions):
            return adapter
    return None


def write_document(
    model: Any,
    target: str | Path,
    options: WriteOptions | None = None,
) -> FormatAdapter:
    """Write ``model`` to ``target`` with the Quire adapter for its extension.

    Returns the adapter that wrote it.

    Raises:
        UnsupportedFormatError: No Quire adapter writes that extension.
    """
    destination = Path(target)
    adapter = writer_for(destination)
    if adapter is None:
        raise UnsupportedFormatError(f"Quire cannot save {destination.suffix or destination.name}")
    adapter.write(model, destination, options or WriteOptions())
    return adapter
