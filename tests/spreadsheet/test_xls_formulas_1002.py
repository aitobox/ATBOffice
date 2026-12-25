# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formulas, names and protection of .xls workbooks (#1002)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xls_formulas import Base, FormulaTokenError, decode_formula
from atboffice.modules.spreadsheet.io.xls_reader import read_xls
from atboffice.modules.spreadsheet.io.xls_records import NameRecord, SupBook, XlsRecords
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import defined_names
from tests._legacy_fixtures import _rec, build_biff8_xls

_CORPUS = Path(__file__).resolve().parents[1] / "docs" / "full_corpus" / "excel"
_REL = 0xC000  # row and column relative


def _ref(row: int, col: int, flags: int = _REL, token: int = 0x44) -> bytes:
    return struct.pack("<BHH", token, row, col | flags)


def _area(r1: int, r2: int, c1: int, c2: int, flags: int = 0) -> bytes:
    return struct.pack("<BHHHH", 0x25, r1, r2, c1 | flags, c2 | flags)


def _int(value: int) -> bytes:
    return struct.pack("<BH", 0x1E, value)


def _str(text: str) -> bytes:
    return struct.pack("<BBB", 0x17, len(text), 0) + text.encode("latin-1")


def _func(index: int, count: int) -> bytes:
    return struct.pack("<BBH", 0x42, count, index)


_BOOK = XlsRecords(
    b"",
    sheet_names=["One", "My Sheet"],
    names=[NameRecord("Rate", b"", b""), NameRecord("Print_Area", b"", b"", 0, builtin=True)],
    supbooks=[SupBook("internal"), SupBook("addin", ["NETWORKDAYS"]), SupBook("external", ["x"])],
    extern_sheets=[(0, 0, 0), (0, 1, 1), (0, 0, 1), (0, -1, -1), (1, -2, -2), (2, 0, 0)],
    sheet_index=[0, 1, None],
)


def _ref3d(sheet: int) -> bytes:
    return struct.pack("<BHHH", 0x3A, sheet, 0, 0)


@pytest.mark.parametrize(
    ("tokens", "want"),
    [
        (_ref(0, 0) + _ref(1, 1, 0) + b"\x03", "A1+$B$2"),
        (_int(1) + _int(2) + b"\x03\x15" + _int(3) + b"\x05", "(1+2)*3"),
        (_ref(0, 0, 0x8000) + b"\x13\x14", "-$A1%"),
        (_str('say "hi"') + _str("x") + b"\x08", '"say ""hi"""&"x"'),
        (b"\x1f" + struct.pack("<d", 0.1 + 0.2), "0.3"),
        (b"\x1f" + struct.pack("<d", 1e300), "1E+300"),
        (b"\x1d\x01", "TRUE"),
        (b"\x1c\x2a", "#N/A"),
        (_area(0, 9, 0, 1) + b"\x19\x10\x00\x00", "SUM($A$1:$B$10)"),
        (_area(0, 65535, 2, 3), "$C:$D"),
        (_area(4, 5, 0, 255), "$5:$6"),
        (_area(0, 65535, 0, 255), "$1:$1048576"),
        (_ref(0, 0) + _int(1) + b"\x16" + _func(1, 3), "IF(A1,1,)"),
        (_int(1) + b"\x41" + struct.pack("<H", 15), "SIN(1)"),
        (_ref3d(0), "One!$A$1"),
        (_ref3d(1), "'My Sheet'!$A$1"),
        (_ref3d(2), "'One:My Sheet'!$A$1"),
        (_ref3d(3), "#REF!"),
        (struct.pack("<BHH", 0x43, 1, 0) + _int(2) + b"\x05", "Rate*2"),
        (struct.pack("<BHH", 0x43, 2, 0), "_xlnm.Print_Area"),
        (struct.pack("<BHHH", 0x59, 4, 1, 0) + _int(1) + _func(255, 2), "NETWORKDAYS(1)"),
        (struct.pack("<BIH", 0x26, 0, 9) + _area(0, 1, 0, 0), "$A$1:$A$2"),
    ],
)
def test_decode_formula(tokens: bytes, want: str) -> None:
    assert decode_formula(_BOOK, tokens) == want


def test_decode_array_constant() -> None:
    extra = struct.pack("<BH", 1, 1) + b"\x01" + struct.pack("<d", 1.5)
    extra += b"\x02" + struct.pack("<HB", 1, 0) + b"a"
    extra += b"\x04\x01" + bytes(7) + b"\x10\x07" + bytes(7)
    assert decode_formula(_BOOK, b"\x60" + bytes(7), extra) == '{1.5,"a";TRUE,#DIV/0!}'


def test_offsets_count_from_the_base_cell() -> None:
    up_left = _ref(0xFFFF, 0xFF, _REL, 0x4C)
    assert decode_formula(_BOOK, up_left, base=Base(5, 2)) == "B5"
    assert decode_formula(_BOOK, up_left, base=Base(signed=True)) == "XFD1048576"


@pytest.mark.parametrize(
    "tokens",
    [b"", b"\x03", b"\x44\x00", _ref3d(5), _ref3d(77), b"\x18\x01", _func(9999, 0), _int(1) * 2],
)
def test_unreadable_expressions_are_refused(tokens: bytes) -> None:
    with pytest.raises(FormulaTokenError):
        decode_formula(_BOOK, tokens)


# -- whole workbooks ----------------------------------------------------------


def _formula(row: int, col: int, result: float, tokens: bytes) -> bytes:
    head = struct.pack("<HHHdHI", row, col, 15, result, 0, 0)
    return _rec(0x0006, head + struct.pack("<H", len(tokens)) + tokens)


def _name(name: bytes, tokens: bytes, tab: int = 0, flags: int = 0) -> bytes:
    head = struct.pack("<HBBHHHBBBB", flags, 0, len(name), len(tokens), 0, tab, 0, 0, 0, 0)
    return _rec(0x0018, head + b"\x00" + name + tokens)


def _workbook() -> bytes:
    exp = struct.pack("<BHH", 0x01, 1, 1)
    shared = _ref(0, 0xFF, _REL, 0x4C) + _int(2) + b"\x05"
    array_exp = struct.pack("<BHH", 0x01, 0, 3)
    array = _area(0, 1, 0, 0, _REL) + _int(10) + b"\x05"
    records = (
        _formula(0, 1, 30.0, _ref(0, 0) + _ref(1, 0) + b"\x03")
        + _formula(1, 1, 40.0, exp)
        + _rec(0x04BC, struct.pack("<HHBBBBH", 1, 2, 1, 1, 0, 2, len(shared)) + shared)
        + _formula(2, 1, 60.0, exp)
        + _formula(0, 3, 100.0, array_exp)
        + _rec(0x0221, struct.pack("<HHBBHIH", 0, 1, 3, 3, 0, 0, len(array)) + array)
        + _formula(1, 3, 200.0, array_exp)
        + _formula(3, 1, 7.0, _ref3d(0)[:1] + struct.pack("<HHH", 1, 0, 0))
        + _rec(0x0012, b"\x01\x00")
        + _rec(0x0013, b"\x1a\xcc")
        + _rec(0x0063, b"\x01\x00")
        + _rec(0x0867, struct.pack("<HHQHBII", 0x0867, 0, 0, 2, 1, 0xFFFFFFFF, 0x4404))
    )
    names = (
        _rec(0x01AE, struct.pack("<HH", 2, 0x0401))
        + _rec(0x01AE, struct.pack("<HHBB", 1, 4, 0, 1) + b"book")
        + _rec(0x0017, struct.pack("<HHhhHhh", 2, 0, 0, 0, 1, 0, 0))
        + _name(b"Data", struct.pack("<BHHHHH", 0x3B, 0, 0, 2, 0, 0))
        + _name(b"Twice", struct.pack("<BHH", 0x23, 1, 0) + _int(2) + b"\x05")
        + _name(b"\x06", struct.pack("<BHHHHH", 0x3B, 0, 0, 2, 0, 1), tab=2, flags=0x20)
        + _name(b"Macro", b"\x1c\x1d", flags=0x0E)
    )
    cells = {(0, 0): 10, (1, 0): 20, (2, 0): 30}
    return build_biff8_xls(
        [("One", cells, []), ("Two", {(0, 0): 1}, [])],
        global_records=names,
        sheet_records={0: records},
    )


def test_formulas_join_their_cached_values() -> None:
    sheet = read_xls(_workbook()).sheets[0]
    formulas = {pos: cell.formula for pos, cell in sheet.cells.items() if cell.formula}
    assert formulas == {(0, 1): "A1+A2", (1, 1): "A2*2", (2, 1): "A3*2", (0, 3): "A1:A2*10"}
    assert sheet.extra["xlsx_array_formulas"] == {(0, 3): ("D1:D2", "A1:A2*10")}
    assert [sheet.get_cell_value(r, 1) for r in range(4)] == [30, 40, 60, 7]
    assert sheet.get_cell_value(1, 3) == 200


def test_names_keep_formulas_and_scope() -> None:
    workbook = read_xls(_workbook())
    names = {(n.name, n.local_sheet_id): n.ref for n in defined_names.read(workbook)}
    assert names == {
        ("Data", None): "One!$A$1:$A$3",
        ("Twice", None): "Data*2",
        ("_xlnm.Print_Area", 1): "One!$A$1:$B$3",
    }


def test_sheet_protection() -> None:
    workbook = read_xls(_workbook())
    protection = workbook.sheets[0].protection
    assert protection is not None and protection["enabled"]
    assert protection["attrs"] == {
        "sheet": "1",
        "password": "CC1A",
        "objects": "1",
        "formatCells": "0",
    }
    assert workbook.sheets[1].protection is None


def test_saving_as_xlsx_writes_the_formulas() -> None:
    again = read_xlsx(write_xlsx(read_xls(_workbook())))
    sheet = again.sheets[0]
    assert sheet.cells[(2, 1)].formula == "A3*2"
    assert sheet.get_cell_value(2, 1) == 60
    assert sheet.extra["xlsx_array_formulas"][(0, 3)][0] == "D1:D2"
    assert "Twice" in {n.name for n in defined_names.read(again)}
    assert sheet.protection["attrs"]["password"] == "CC1A"


def test_several_print_areas_survive_until_the_area_is_edited() -> None:
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup

    workbook = read_xlsx(write_xlsx(read_xls(_workbook())))
    both = "One!$A$1:$B$2,One!$D$1:$E$2"
    defined_names.set_name(workbook, "_xlnm.Print_Area", both, 0)
    defined_names.apply_print_names(workbook)

    def saved() -> str:
        names = defined_names.read(read_xlsx(write_xlsx(workbook)))
        return next(n.ref for n in names if (n.name, n.local_sheet_id) == ("_xlnm.Print_Area", 0))

    assert saved() == both
    sheet = workbook.sheets[0]
    setup = get_print_setup(sheet)
    setup.print_area = (0, 0, 4, 4)
    set_print_setup(sheet, setup)
    assert saved() == "One!$A$1:$E$5"


def test_a_damaged_record_costs_only_itself(caplog) -> None:
    broken = _formula(0, 1, 5.0, b"\x03") + _formula(1, 1, 6.0, _ref(0, 0))
    data = build_biff8_xls([("One", {(0, 0): 6}, [])], sheet_records={0: broken})
    sheet = read_xls(data).sheets[0]
    assert (sheet.cells[(0, 1)].formula, sheet.get_cell_value(0, 1)) == (None, 5)
    assert sheet.cells[(1, 1)].formula == "A1"
    assert "1 formulas" in caplog.text


@pytest.mark.parametrize(
    ("digest", "at_least"),
    [("0186f1e8206a", 1), ("117eee169197", 1), ("004d92281c28", 1)],
)
def test_evidence_files_have_formulas(digest: str, at_least: int) -> None:
    path = next(_CORPUS.glob(f"*{digest}*"), None) if _CORPUS.is_dir() else None
    if path is None:
        pytest.skip("Optional full_corpus not downloaded")
    cells = [c for s in read_xls(path).sheets for c in s.cells.values() if c.formula]
    assert len(cells) >= at_least
    assert all(c.value is not None for c in cells)
