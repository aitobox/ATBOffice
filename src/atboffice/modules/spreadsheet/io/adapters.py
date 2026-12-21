# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's file formats as :class:`~atboffice.model.formats.FormatAdapter` plugins.

``LedgerWindow`` used to choose a reader and a writer with an ``if ext in`` chain
that also held the CSV delimiter, the XLS password prompt and the XML sniffing.
Each format is now one adapter, so a window, a headless script and an MCP agent
open and save a workbook through the same code:

>>> registry = get_format_registry()
>>> result = registry.read(Path("book.csv"), kind="spreadsheet")
>>> result.model.sheets[0].name
'book'

Nothing here opens a dialog. What a GUI would ask the person is passed in
through :class:`~atboffice.model.formats.ReadOptions` /
:class:`~atboffice.model.formats.WriteOptions` instead:

* ``ReadOptions.password`` or ``extras["password_provider"]`` for an ``.xls``
  protected with a password other than Excel's default one;
* ``extras["delimiter"]`` / ``extras["encoding"]`` for a CSV import, and
  ``extras["delimiter"]`` / ``extras["bom"]`` for a CSV export;
* ``extras["source_opc"]`` for the package an ``.xlsx`` came from, so parts the
  model does not own survive the save;
* ``extras["cancel_check"]`` / ``extras["progress_callback"]`` for a long
  ``.xls`` import.

The readers are imported inside each method, so registering these adapters at
startup costs nothing until a workbook is actually opened.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from atboffice.model.formats import (
    EXTENSION_PRIORITY,
    SNIFF_PRIORITY,
    SPREADSHEET,
    SPREADSHEET_MARKUP_MARKERS,
    BaseFormatAdapter,
    FormatAdapter,
    FormatCapabilities,
    ReadOptions,
    ReadResult,
    SpreadsheetFormatAdapter,
    UnsupportedFormatError,
    WriteOptions,
    looks_like_markup,
    markup_text,
)

logger = logging.getLogger(__name__)

#: Above the routing-only ``atboffice.spreadsheet`` adapter, so a Ledger format
#: is read by the adapter that can actually read it.
LEDGER_IO_PRIORITY = EXTENSION_PRIORITY + 10

#: Below Quire's ``.html`` routing, so a web page still opens in the word
#: processor by default; Ledger asks for this adapter by kind when it imports
#: or saves an ``.html`` table.
LEDGER_HTML_PRIORITY = EXTENSION_PRIORITY - 5

#: Extensions each adapter handles.
XLSX_EXTENSIONS: tuple[str, ...] = (".xlsx", ".xlsm", ".xltx", ".xltm")
XLS_EXTENSIONS: tuple[str, ...] = (".xls", ".xlt")
XMLSS_EXTENSIONS: tuple[str, ...] = (".xml", ".xmlss", ".xls", ".xlt")
CSV_EXTENSIONS: tuple[str, ...] = (".csv", ".tsv")
HTML_EXTENSIONS: tuple[str, ...] = (".html", ".htm")

#: Asked for an ``.xls`` password with the file's name; None means cancelled.
PasswordProvider = Callable[[str], str | None]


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


def _new_workbook(sheets: list[Any]) -> Any:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    return WorkbookModel(sheets=sheets)


def _new_sheet(name: str) -> Any:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

    return SheetDataModel(name=name)


def _require_workbook(model: Any, adapter_id: str) -> Any:
    """``model`` if it looks like a WorkbookModel; otherwise a typed refusal."""
    if model is None or not hasattr(model, "sheets"):
        raise UnsupportedFormatError(f"Adapter {adapter_id!r} writes workbooks, got {model!r}")
    return model


def empty_workbook() -> Any:
    """The one-sheet workbook a zero-byte spreadsheet file opens as."""
    return _new_workbook([_new_sheet("Sheet1")])


class LedgerFormatAdapter(BaseFormatAdapter):
    """Shared declarations for Ledger's adapters."""

    kind = SPREADSHEET
    priority = LEDGER_IO_PRIORITY

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        """Read ``source``; a zero-byte file is an empty workbook, as Excel opens it."""
        if isinstance(source, Path) and source.is_file() and source.stat().st_size == 0:
            return ReadResult(model=empty_workbook(), metadata={"empty": True})
        if isinstance(source, bytes) and not source:
            return ReadResult(model=empty_workbook(), metadata={"empty": True})
        return self._read(source, options)

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        raise UnsupportedFormatError(f"Adapter {self.id!r} cannot read")


class XlsxFormatAdapter(LedgerFormatAdapter):
    """Office Open XML workbooks, read and written by patching package XML in place."""

    id = "atboffice.spreadsheet.xlsx"
    extensions = XLSX_EXTENSIONS
    capabilities = FormatCapabilities(
        can_read=True, can_write=True, lossless_preserve=True, supports_encrypted=True
    )

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

        return ReadResult(model=read_xlsx(source))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Write ``model``, starting from ``extras["source_opc"]`` when given."""
        from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

        workbook = _require_workbook(model, self.id)
        source_opc = options.extras.get("source_opc") if options.preserve_unknown else None
        if isinstance(source_opc, (str, Path)) and not Path(source_opc).exists():
            source_opc = None
        if isinstance(target, (str, Path)):
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            write_xlsx(workbook, Path(target), source_opc=source_opc)
        else:
            target.write(write_xlsx(workbook, None, source_opc=source_opc))


class XlsFormatAdapter(LedgerFormatAdapter):
    """Binary Excel 97–2003 workbooks, read-only through ``xlrd``.

    ``.xls`` files that are really XML or HTML are left to
    :class:`XmlssFormatAdapter`, which sniffs them first.
    """

    id = "atboffice.spreadsheet.xls"
    extensions = XLS_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=False)

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """Accept a binary ``.xls``/``.xlt`` (not one that is XML in disguise)."""
        if not super().can_read(path, head):
            return False
        return not looks_like_markup(head) if head else True

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        """Read with Excel's default password, then the supplied or provided one.

        Raises:
            UnsupportedFormatError: ``xlrd`` is not installed.
            PermissionError: The workbook is protected and no password opens it
                (none was supplied, or the one supplied is wrong).
            PasswordCancelled: The password provider declined to give one.
            InterruptedError: ``extras["cancel_check"]`` asked to stop.
        """
        from atboffice.model.crypto import PasswordCancelled
        from atboffice.modules.spreadsheet.io.xls_reader import is_xls_supported, read_xls

        if not is_xls_supported():
            raise UnsupportedFormatError("Reading .xls workbooks needs the xlrd package")
        cancel_check = options.extras.get("cancel_check")
        progress = options.extras.get("progress_callback")

        def _read_with(password: str | None) -> Any:
            return read_xls(
                source,
                cancel_check=cancel_check,
                progress_callback=progress,
                password=password,
            )

        password = options.password
        try:
            workbook = _read_with(password)
        except PermissionError:
            provider: PasswordProvider | None = options.extras.get("password_provider")
            if password is not None or provider is None:
                raise
            supplied = provider(_source_name(source, options))
            if supplied is None:
                raise PasswordCancelled("No password supplied for the workbook") from None
            workbook = _read_with(supplied)
            password = supplied
        return ReadResult(model=workbook, metadata={"read_only_import": True, "password": password})


class XmlssFormatAdapter(LedgerFormatAdapter):
    """XML Spreadsheet 2003, including the ``.xls`` files Excel saves as XML."""

    id = "atboffice.spreadsheet.xmlss"
    extensions = XMLSS_EXTENSIONS
    #: Saving to ``.xls`` stays refused: Ledger does not write Excel 97–2003.
    write_extensions: tuple[str, ...] = (".xml", ".xmlss")
    # One above the routing sniffer, which recognises the same files by the
    # same markers but cannot read them.
    priority = SNIFF_PRIORITY + 1
    sniffs_content = True
    #: ``.xmlss`` is recognised by name; only these need the file's bytes.
    sniffed_extensions: tuple[str, ...] = (".xml", ".xls", ".xlt")
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """``.xmlss`` by name; ``.xml``/``.xls``/``.xlt`` when the markup says spreadsheet.

        This is what routes a file to Ledger, so it asks for the same markers
        the routing sniffer does: an HTML page saved as ``.xls`` with no Excel
        marker still opens in Quire.
        """
        ext = _suffix(path)
        if ext == ".xmlss":
            return True
        if ext not in self.extensions or not looks_like_markup(head):
            return False
        text = markup_text(head)
        return any(marker in text for marker in SPREADSHEET_MARKUP_MARKERS)

    def opens_in_ledger(self, path: Path | None, head: bytes) -> bool:
        """Whether Ledger reads ``path`` as XML once it has been handed the file.

        Ledger has always read any markup ``.xls``/``.xlt`` as XML Spreadsheet,
        marker or not, so a file opened in Ledger directly keeps doing so.
        """
        if self.can_read(path, head):
            return True
        return _suffix(path) in XLS_EXTENSIONS and looks_like_markup(head)

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.spreadsheet.io.xmlss_io import read_xmlss_workbook

        return ReadResult(model=read_xmlss_workbook(_source_bytes(source)))

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Write the workbook as XML Spreadsheet 2003 text (UTF-8)."""
        from atboffice.modules.spreadsheet.io.xmlss_io import write_xmlss

        workbook = _require_workbook(model, self.id)
        _write_bytes(target, write_xmlss(workbook).encode("utf-8"))


class CsvFormatAdapter(LedgerFormatAdapter):
    """Comma- and tab-separated text: one sheet in, the active sheet out."""

    id = "atboffice.spreadsheet.csv"
    extensions = CSV_EXTENSIONS
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    @staticmethod
    def default_delimiter(path: Path | None) -> str:
        """Tab for ``.tsv``, comma for everything else."""
        return "\t" if _suffix(path) == ".tsv" else ","

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.spreadsheet.io.csv_io import (
            decode_bytes,
            parse_delimited,
            populate_sheet,
        )

        named = options.path if options.path is not None else source
        path = named if isinstance(named, Path) else None
        delimiter = options.extras.get("delimiter") or self.default_delimiter(path)
        raw = _source_bytes(source)
        text, encoding = decode_bytes(raw, encoding=options.extras.get("encoding"))
        sheet = _new_sheet((path.stem if path is not None else "") or "Sheet1")
        populate_sheet(sheet, parse_delimited(text, delims=delimiter))
        warnings = ["文件中有无法识别的字符，已替换为 �。"] if "\ufffd" in text else []
        return ReadResult(
            model=_new_workbook([sheet]),
            warnings=warnings,
            metadata={"encoding": encoding, "delimiter": delimiter},
        )

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Write the active sheet (or ``extras["sheet"]``) as delimited text."""
        from atboffice.modules.spreadsheet.io.csv_io import export_csv, write_csv

        sheet = options.extras.get("sheet")
        if sheet is None:
            workbook = _require_workbook(model, self.id)
            sheet = workbook.active_sheet
        target_path = Path(target) if isinstance(target, (str, Path)) else None
        delimiter = options.extras.get("delimiter") or self.default_delimiter(target_path)
        bom = options.extras.get("bom")
        if target_path is not None:
            write_csv(sheet, target_path, delimiter=delimiter, bom=bom)
            return
        text = export_csv(sheet, delimiter=delimiter)
        encoding = "utf-8-sig" if bom else "utf-8"
        target.write(text.encode(encoding))


class HtmlTableFormatAdapter(LedgerFormatAdapter):
    """Web pages: each ``<table>`` becomes a sheet; saving writes one table per sheet."""

    id = "atboffice.spreadsheet.html"
    extensions = HTML_EXTENSIONS
    priority = LEDGER_HTML_PRIORITY
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def _read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.spreadsheet.io.html_io import import_table, parse_html_tables

        text = _source_bytes(source).decode("utf-8", errors="replace")
        tables = parse_html_tables(text) or []
        sheets = []
        for number, table in enumerate(tables or [None], start=1):
            sheet = _new_sheet(f"Sheet{number}")
            if table is not None:
                import_table(sheet, table)
            sheets.append(sheet)
        warnings = [] if tables else ["网页中没有表格，已打开一张空白工作表。"]
        return ReadResult(
            model=_new_workbook(sheets), warnings=warnings, metadata={"tables": len(tables)}
        )

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Write every sheet, or only the active one with ``extras["active_only"]``."""
        from atboffice.modules.spreadsheet.io.html_io import write_html

        workbook = _require_workbook(model, self.id)
        active_only = bool(options.extras.get("active_only", False))
        if isinstance(target, (str, Path)):
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            write_html(workbook, Path(target), active_only=active_only)
            return
        # write_html writes to a path; render into memory for a stream target.
        import tempfile

        with tempfile.TemporaryDirectory() as scratch:
            page = Path(scratch) / "workbook.html"
            write_html(workbook, page, active_only=active_only)
            target.write(page.read_bytes())


def spreadsheet_adapters() -> list[FormatAdapter]:
    """Ledger's readers and writers, for :func:`~atboffice.model.formats.builtin_adapters`."""
    return [
        XmlssFormatAdapter(),
        XlsxFormatAdapter(),
        XlsFormatAdapter(),
        CsvFormatAdapter(),
        HtmlTableFormatAdapter(),
    ]


def read_workbook(
    path: str | Path,
    options: ReadOptions | None = None,
    *,
    source: Path | bytes | None = None,
) -> ReadResult:
    """Read a spreadsheet file with the Ledger adapter that handles it.

    ``source`` replaces the file's bytes (the decrypted payload of a protected
    package) while ``path`` still decides the format.

    Raises:
        UnsupportedFormatError: No Ledger adapter reads ``path``.
    """
    from atboffice.model.formats import get_format_registry

    target = Path(path)
    if source is None and target.is_file() and target.stat().st_size == 0:
        # A zero-byte file opens as an empty workbook whatever its extension.
        return ReadResult(model=empty_workbook(), metadata={"empty": True})
    registry = get_format_registry()
    if isinstance(source, bytes):
        head = source[:512]
    else:
        head = registry.read_head(target) if target.is_file() else b""
    adapter: FormatAdapter | None
    if isinstance(source, bytes) and source[:2] == b"PK":
        # A decrypted package is an OOXML ZIP whatever the file was called.
        adapter = registry.get(XlsxFormatAdapter.id)
    else:
        adapter = registry.find_adapter(target, head, kind=SPREADSHEET, readable=True)
        xmlss = registry.get(XmlssFormatAdapter.id)
        if isinstance(xmlss, XmlssFormatAdapter) and xmlss.opens_in_ledger(target, head):
            adapter = xmlss
    if adapter is None or not adapter.capabilities.can_read:
        raise UnsupportedFormatError(f"Ledger cannot open {target.name}")
    opts = options if options is not None else ReadOptions()
    if opts.path is None:
        opts.path = target
    result = adapter.read(source if source is not None else target, opts)
    result.metadata.setdefault("adapter", adapter.id)
    result.metadata.setdefault("kind", adapter.kind)
    return result


def write_workbook(
    model: Any,
    target: str | Path,
    options: WriteOptions | None = None,
) -> FormatAdapter:
    """Write ``model`` to ``target`` with the Ledger adapter for its extension.

    Returns the adapter that wrote it.

    Raises:
        UnsupportedFormatError: No Ledger adapter writes that extension.
    """
    destination = Path(target)
    adapter = writer_for(destination)
    if adapter is None:
        raise UnsupportedFormatError(f"Ledger cannot save {destination.suffix or destination.name}")
    adapter.write(model, destination, options or WriteOptions())
    return adapter


def writer_for(path: Path) -> FormatAdapter | None:
    """The Ledger adapter that saves files with ``path``'s extension, if any."""
    from atboffice.model.formats import get_format_registry

    ext = _suffix(path)
    for adapter in get_format_registry().adapters:
        # The routing-only adapter declares can_write for the OOXML family but
        # refuses to write, so it is never the answer.
        if adapter.kind != SPREADSHEET or isinstance(adapter, SpreadsheetFormatAdapter):
            continue
        if not adapter.capabilities.can_write:
            continue
        if ext in getattr(adapter, "write_extensions", adapter.extensions):
            return adapter
    return None
