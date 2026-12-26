# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formulas, names and sheet protection of an ``.xls`` workbook (#1002).

The cells are in the model already, with the results Excel saved. Here each formula joins its
cell; the result stays on show until something it depends on changes.
"""

from __future__ import annotations

import logging
import struct
from collections.abc import Iterable
from typing import Any

from atboffice.modules.spreadsheet.calc.grid_spill import FILE_ARRAYS, adopt_file_arrays
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.io.xls_formulas import Base, FormulaTokenError, decode_formula
from atboffice.modules.spreadsheet.io.xls_records import BOF, EOF, Record, XlsRecords
from atboffice.modules.spreadsheet.models.sheet_model import CellData, SheetDataModel

logger = logging.getLogger(__name__)

_FORMULA, _SHRFMLA, _ARRAY = 0x0006, 0x04BC, 0x0221
_PROTECT, _PASSWORD, _OBJECTPROTECT, _SCENPROTECT, _FEATHEADR = 0x12, 0x13, 0x63, 0xDD, 0x0867
_TOKEN_EXP = 0x01  # the formula is in the SHRFMLA or ARRAY record of a cell
_ISF_PROTECTION = 2

#: Bits of the enhanced protection flags -> attribute, and its value when people may do it.
_ALLOWED = (
    (0x0004, "formatCells"),
    (0x0008, "formatColumns"),
    (0x0010, "formatRows"),
    (0x0020, "insertColumns"),
    (0x0040, "insertRows"),
    (0x0080, "insertHyperlinks"),
    (0x0100, "deleteColumns"),
    (0x0200, "deleteRows"),
    (0x0800, "sort"),
    (0x1000, "autoFilter"),
    (0x2000, "pivotTables"),
)


def own_records(records: Iterable[Record]) -> list[Record]:
    """The records of the sheet itself, without those of the charts in it."""
    own: list[Record] = []
    depth = 0
    for rec in records:
        if rec.type == BOF:
            depth += 1
        elif rec.type == EOF:
            depth -= 1
        elif depth == 1:
            own.append(rec)
    return own


def _expression(data: bytes, pos: int) -> tuple[bytes, bytes]:
    """The tokens behind their size at ``pos``, and the data that follows them."""
    (size,) = struct.unpack_from("<H", data, pos)
    return data[pos + 2 : pos + 2 + size], data[pos + 2 + size :]


def import_formulas(book: XlsRecords, records: list[Record], sheet: SheetDataModel) -> int:
    """Give the cells of ``sheet`` their formulas; returns how many could not be read."""
    cells: list[tuple[int, int, bytes, bytes]] = []
    shared: dict[tuple[int, int], tuple[bytes, bytes]] = {}
    arrays: dict[tuple[int, int], tuple[str, bytes, bytes]] = {}
    target = (-1, -1)
    for rec in records:
        if rec.type == _FORMULA:
            data = rec.data
            row, col = struct.unpack_from("<HH", data)
            tokens, extra = _expression(data, 20)
            cells.append((row, col, tokens, extra))
            if len(tokens) == 5 and tokens[0] == _TOKEN_EXP:
                target = struct.unpack_from("<HH", tokens, 1)
        elif rec.type == _SHRFMLA:  # stands behind the first cell that uses it
            shared[target] = _expression(rec.data, 8)
        elif rec.type == _ARRAY:
            r1, r2, c1, c2 = struct.unpack_from("<HHBB", rec.data)
            ref = cell_name(r1, c1)
            if (r1, c1) != (r2, c2):
                ref += ":" + cell_name(r2, c2)
            arrays[(r1, c1)] = (ref, *_expression(rec.data, 12))

    failed = 0
    for row, col, tokens, extra in cells:
        try:
            if len(tokens) == 5 and tokens[0] == _TOKEN_EXP:
                key = struct.unpack_from("<HH", tokens, 1)
                if key in arrays:
                    if key != (row, col):
                        continue  # only the first cell of an array holds its formula
                    ref, tokens, extra = arrays[key]
                    text = decode_formula(book, tokens, extra, Base(row, col))
                    sheet.extra.setdefault(FILE_ARRAYS, {})[(row, col)] = (ref, text)
                elif key in shared:
                    text = decode_formula(book, *shared[key], Base(row, col))
                else:
                    raise FormulaTokenError("shared formula missing")
            else:
                text = decode_formula(book, tokens, extra, Base(row, col))
        except FormulaTokenError as err:
            failed += 1
            logger.debug("%s!%s keeps its value: %s", sheet.name, cell_name(row, col), err)
            continue
        cell = sheet.cells.get((row, col))
        if cell is None:
            cell = CellData()
            sheet.set_cell(row, col, cell)
        cell.formula = text
        cell.cached_value = cell.value
    adopt_file_arrays(sheet)
    return failed


def import_protection(records: list[Record], sheet: SheetDataModel) -> None:
    """Sheet protection as the ``<sheetProtection>`` attributes Ledger keeps."""
    found = {rec.type: rec.data for rec in records if rec.type != _FEATHEADR}

    def on(kind: int) -> bool:
        data = found.get(kind, b"")
        return len(data) >= 2 and struct.unpack_from("<H", data)[0] != 0

    if not on(_PROTECT):
        return
    attrs = {"sheet": "1"}
    if on(_PASSWORD):
        attrs["password"] = f"{struct.unpack_from('<H', found[_PASSWORD])[0]:04X}"
    if on(_OBJECTPROTECT):
        attrs["objects"] = "1"
    if on(_SCENPROTECT):
        attrs["scenarios"] = "1"
    for rec in records:
        data = rec.data
        if rec.type != _FEATHEADR or len(data) < 23:
            continue
        if struct.unpack_from("<H", data, 12)[0] != _ISF_PROTECTION:
            continue
        (allowed,) = struct.unpack_from("<I", data, 19)
        attrs.update({name: "0" for bit, name in _ALLOWED if allowed & bit})
        if not allowed & 0x0400:
            attrs["selectLockedCells"] = "1"
        if not allowed & 0x4000:
            attrs["selectUnlockedCells"] = "1"
    sheet.protection = {**attrs, "enabled": True, "locked": True, "attrs": dict(attrs)}
    sheet.extra["protection"] = dict(attrs)


def import_names(book: XlsRecords, workbook: Any, places: dict[int, int]) -> None:
    """Every defined name: ranges, formulas, constants, print areas and sheet names.

    ``places`` says where each worksheet is among the sheets of ``workbook``.
    """
    from atboffice.modules.spreadsheet.io.xlsx_writer import RE_UNSAFE_XML
    from atboffice.modules.spreadsheet.models import defined_names

    names = []
    taken: set[tuple[str, int | None]] = set()
    for record in book.names:
        # Excel 2003 names each newer function a formula uses; those are not ranges.
        if record.macro or not record.name or record.name.startswith("_xlfn"):
            continue
        if not record.name.isprintable():
            logger.debug("The damaged name %r is left out", record.name)
            continue
        try:
            ref = decode_formula(book, record.tokens, record.extra, Base(signed=True))
        except FormulaTokenError as err:
            logger.debug("The name %r is left out: %s", record.name, err)
            continue
        name = f"_xlnm.{record.name}" if record.builtin else record.name
        scope = None if record.sheet is None else places.get(record.sheet)
        if RE_UNSAFE_XML.search(ref):
            logger.debug("The name %r is left out: its text is damaged", record.name)
            continue
        if (name.lower(), scope) in taken:  # Excel takes a name once only
            logger.debug("The second name %r is left out", record.name)
            continue
        taken.add((name.lower(), scope))
        attrs = {"hidden": "1"} if record.hidden else {}
        names.append(defined_names.DefinedName(name, ref, scope, attrs))
    if names:
        defined_names.write(workbook, names)
        defined_names.apply_print_names(workbook)
