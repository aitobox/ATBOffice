# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The records of an ``.xls`` workbook that xlrd reads past (#1002, #1003).

xlrd gives cell values and styles. Formulas, protection, conditional formats and drawings
stay in the record stream, so this module opens the same stream once more and hands out its
records. Offsets and names follow [MS-XLS]. BIFF8 is Excel 97 and later; BIFF5, of Excel 5
and 95, has 8-bit strings and names the sheets of a reference in the reference itself.
"""

from __future__ import annotations

import io
import logging
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field

from atboffice.modules.spreadsheet.models.defined_names import is_valid_name

logger = logging.getLogger(__name__)

BOF, EOF, CONTINUE = 0x0809, 0x000A, 0x003C
_BOUNDSHEET, _NAME, _EXTERNSHEET, _SUPBOOK, _EXTERNNAME = 0x85, 0x18, 0x17, 0x01AE, 0x23
MSODRAWINGGROUP = 0x00EB

#: Names Excel stores as one character, by its code ([MS-XLS] 2.5.114).
_BUILTIN_NAMES = (
    "Consolidate_Area Auto_Open Auto_Close Extract Database Criteria Print_Area Print_Titles "
    "Recorder Data_Form Auto_Activate Auto_Deactivate Sheet_Title _FilterDatabase"
).split()


@dataclass
class Record:
    """One record. ``parts`` are its data and that of each CONTINUE record after it."""

    type: int
    parts: list[bytes]

    @property
    def data(self) -> bytes:
        return self.parts[0] if len(self.parts) == 1 else b"".join(self.parts)


@dataclass
class NameRecord:
    """A defined name; ``sheet`` is its scope as an index of worksheets, None for all."""

    name: str
    tokens: bytes
    extra: bytes
    sheet: int | None = None
    builtin: bool = False
    hidden: bool = False
    macro: bool = False


@dataclass
class SupBook:
    """What an EXTERNSHEET entry points into: this workbook, add-in functions or a file."""

    kind: str  # "internal", "addin" or "external"
    names: list[str] = field(default_factory=list)


@dataclass
class XlsRecords:
    """The workbook globals, and the stream position of every worksheet."""

    stream: bytes
    biff5: bool = False
    encoding: str = "latin-1"  # of BIFF5 strings
    sheet_names: list[str] = field(default_factory=list)
    offsets: list[int] = field(default_factory=list)
    names: list[NameRecord] = field(default_factory=list)
    supbooks: list[SupBook] = field(default_factory=list)
    extern_sheets: list[tuple[int, int, int]] = field(default_factory=list)
    drawing_group: bytes = b""
    # Index of every sheet, charts and macros too -> index of worksheets, or None
    sheet_index: list[int | None] = field(default_factory=list)
    # Name and stream position of the chart sheets, by their index of every sheet
    chart_sheets: dict[int, tuple[str, int]] = field(default_factory=dict)

    def sheet_records(self, index: int) -> Iterator[Record]:
        """The records of a worksheet, embedded charts included."""
        return iter_records(self.stream, self.offsets[index])

    def string(self, data: bytes, pos: int, count: int) -> tuple[str, int]:
        """A string of ``count`` characters, and the position after it."""
        if self.biff5:
            return data[pos : pos + count].decode(self.encoding, "replace"), pos + count
        return read_string(data, pos, count)


def iter_records(stream: bytes, pos: int) -> Iterator[Record]:
    """The records from the BOF at ``pos`` to its EOF, with CONTINUE records joined."""
    depth = 0
    size = len(stream)
    current: Record | None = None
    while pos + 4 <= size:
        kind, length = struct.unpack_from("<HH", stream, pos)
        data = stream[pos + 4 : pos + 4 + length]
        pos += 4 + length
        if kind == CONTINUE and current is not None:
            current.parts.append(data)
            continue
        if current is not None:
            yield current
        current = Record(kind, [data])
        depth += (kind == BOF) - (kind == EOF)
        if depth <= 0:
            break
    if current is not None:
        yield current


def read_string(data: bytes, pos: int, count: int) -> tuple[str, int]:
    """``count`` characters behind their flag byte, and the position after them."""
    flags = data[pos]
    pos += 1
    runs = ext = 0
    if flags & 0x08:
        (runs,) = struct.unpack_from("<H", data, pos)
        pos += 2
    if flags & 0x04:
        (ext,) = struct.unpack_from("<I", data, pos)
        pos += 4
    size = count * 2 if flags & 1 else count
    raw = data[pos : pos + size]
    text = raw.decode("utf-16-le", "replace") if flags & 1 else raw.decode("latin-1")
    return text, pos + size + runs * 4 + ext


def _workbook_stream(content: bytes) -> bytes | None:
    """The workbook stream, or None for files older than Excel 5."""
    from xlrd.book import Book

    book = Book()
    try:
        # xlrd reports damaged sectors on its log; the reader proper did that already.
        book.biff2_8_load(
            file_contents=content, logfile=io.StringIO(), ignore_workbook_corruption=True
        )
        stream = bytes(book.mem[book.base : book.base + book.stream_len])
    finally:
        book.release_resources()
    if len(stream) < 8:
        return None
    kind, _size, version = struct.unpack_from("<HHH", stream)
    if kind != BOF or version not in (0x0500, 0x0600):
        return None
    return stream


def _read_name(book: XlsRecords, data: bytes) -> tuple[NameRecord, int]:
    flags, _key, chars, size, _ext, tab = struct.unpack_from("<HBBHHH", data)
    text, pos = book.string(data, 14, chars)
    builtin = bool(flags & 0x20)
    if builtin:
        code = ord(text[0]) if text else 99
        text = _BUILTIN_NAMES[code] if code < len(_BUILTIN_NAMES) else ""
    elif not flags & 0x0E and not is_valid_name(text) and is_valid_name("_" + text):
        text = "_" + text  # a cell on the larger sheets of today: Excel renames TAX2010 so too
    name = NameRecord(
        name=text,
        tokens=data[pos : pos + size],
        extra=data[pos + size :],
        builtin=builtin,
        hidden=bool(flags & 0x01),
        macro=bool(flags & 0x0E),
    )
    return name, tab


def open_records(content: bytes, encoding: str | None = None) -> XlsRecords | None:
    """Read the globals of the workbook ``content``; None when it is older than Excel 5."""
    stream = _workbook_stream(content)
    if stream is None:
        return None
    biff5 = struct.unpack_from("<H", stream, 4)[0] == 0x0500
    book = XlsRecords(stream, biff5, encoding or "latin-1")
    scopes: list[int] = []

    def read(rec: Record) -> None:
        data = rec.data
        if rec.type == _BOUNDSHEET:
            offset, _state, kind, chars = struct.unpack_from("<IBBB", data)
            if kind == 0:
                book.sheet_index.append(len(book.offsets))
                book.offsets.append(offset)
                book.sheet_names.append(book.string(data, 7, chars)[0])
            else:
                if kind == 2:
                    chart = (book.string(data, 7, chars)[0], offset)
                    book.chart_sheets[len(book.sheet_index)] = chart
                book.sheet_index.append(None)
        elif rec.type == _NAME:
            name, tab = _read_name(book, data)
            book.names.append(name)
            scopes.append(tab)
        elif rec.type == MSODRAWINGGROUP:
            book.drawing_group += data
        elif biff5:
            return  # its references need none of the tables below
        elif rec.type == _SUPBOOK:
            mark = struct.unpack_from("<H", data, 2)[0]
            kind_of = {0x0401: "internal", 0x3A01: "addin"}
            book.supbooks.append(SupBook(kind_of.get(mark, "external")))
        elif rec.type == _EXTERNNAME and book.supbooks:
            book.supbooks[-1].names.append(read_string(data, 7, data[6])[0])
        elif rec.type == _EXTERNSHEET:
            (count,) = struct.unpack_from("<H", data)
            count = min(count, (len(data) - 2) // 6)
            book.extern_sheets += [
                struct.unpack_from("<Hhh", data, 2 + 6 * i) for i in range(count)
            ]

    for rec in iter_records(stream, 0):
        try:
            read(rec)
        except (struct.error, IndexError):
            if rec.type in (_BOUNDSHEET, _SUPBOOK, _EXTERNSHEET):
                raise  # what follows would point at the wrong sheets
            logger.warning("A record %#x of the .xls workbook is damaged", rec.type)
            if rec.type == _NAME:  # formulas count the names, so its place is kept
                book.names.append(NameRecord("", b"", b""))
                scopes.append(0)
            elif rec.type == _EXTERNNAME:
                book.supbooks[-1].names.append("")
    for name, tab in zip(book.names, scopes):
        if 0 < tab <= len(book.sheet_index):
            name.sheet = book.sheet_index[tab - 1]
    return book
