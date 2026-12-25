# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Rules, filters, pictures, shapes and charts of .xls workbooks (#1003)."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.io.xls_reader import read_xls
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import AnchorType
from tests._legacy_fixtures import _biff_str, _rec, build_biff8_xls

_CORPUS = Path(__file__).resolve().parents[1] / "docs" / "full_corpus" / "excel"
_PNG = b"\x89PNG\r\n\x1a\n" + b"picture"


def _int(value: int) -> bytes:
    return struct.pack("<BH", 0x1E, value)


def _both(data: bytes):
    """The first sheet as imported, and after saving it as .xlsx."""
    workbook = read_xls(data)
    return workbook.sheets[0], read_xlsx(write_xlsx(workbook)).sheets[0]


def _sheet(records: bytes, global_records: bytes = b"", cells=None) -> bytes:
    cells = cells or {(0, 0): "h", (1, 0): 1, (2, 0): 2}
    return build_biff8_xls(
        [("One", cells, [])], global_records=global_records, sheet_records={0: records}
    )


# -- rules --------------------------------------------------------------------


def test_conditional_formats() -> None:
    areas = struct.pack("<H8H", 2, 1, 2, 0, 0, 5, 5, 1, 2)
    head = struct.pack("<HH4H", 2, 0, 1, 5, 0, 2)
    font = bytearray(118)
    struct.pack_into("<IH", font, 68, 2, 700)
    struct.pack_into("<i", font, 80, 10)  # red
    fill = struct.pack("<HH", 1 << 10, 13 << 7)  # yellow
    between = _int(1) + _int(5)
    first = struct.pack("<BBHHIH", 1, 1, 3, 3, 0x24000000, 0) + bytes(font) + fill + between
    own = struct.pack("<BHH", 0x4C, 0, 0xC000) + _int(3) + b"\x0d"
    second = struct.pack("<BBHHIH", 2, 0, len(own), 0, 0, 0) + own
    data = _sheet(_rec(0x01B0, head + areas) + _rec(0x01B1, first) + _rec(0x01B1, second))
    for sheet in _both(data):
        (cf,) = sheet.conditional_formats
        assert cf.ranges == [(1, 0, 2, 0), (5, 1, 5, 2)]
        value, formula = cf.rules
        assert (value.type, value.operator, value.formula) == ("cellIs", "between", ["1", "5"])
        assert (value.bold, value.italic) == (True, True)
        assert (value.fg_color.lower(), value.bg_color.lower()) == ("#ff0000", "#ffff00")
        assert (formula.type, formula.formula) == ("expression", ["A2>3"])


def test_data_validation() -> None:
    texts = _biff_str("Pick") + _biff_str("\0") + _biff_str("one of these") + _biff_str("No")
    choices = b"\x17\x05\x00a\0b\0c"
    flags = 3 | 1 << 4 | 0x80 | 0x100 | 0x40000 | 0x80000
    listed = struct.pack("<I", flags) + texts + struct.pack("<HH", len(choices), 0) + choices
    listed += struct.pack("<HH", 0, 0) + struct.pack("<H4H", 1, 1, 9, 0, 0)
    whole = struct.pack("<I", 1 | 4 << 20 | 0x200) + _biff_str("\0") * 4
    whole += struct.pack("<HH", 3, 0) + _int(7) + struct.pack("<HH", 0, 0)
    whole += struct.pack("<H4H", 1, 0, 0, 3, 3)
    for sheet in _both(_sheet(_rec(0x01BE, listed) + _rec(0x01BE, whole))):
        first, second = sheet.data_validations
        assert (first.type, first.formula1, first.ranges) == ("list", '"a,b,c"', [(1, 0, 9, 0)])
        assert (first.input_title, first.error_title, first.error_message) == ("Pick", "", "No")
        assert (first.error_style, first.allow_blank, first.show_dropdown) == (
            "warning",
            True,
            True,
        )
        assert (second.type, second.operator, second.formula1) == ("whole", "greaterThan", "7")
        assert (second.allow_blank, second.show_dropdown) == (False, False)


def test_auto_filter() -> None:
    area = struct.pack("<BHHHHH", 0x3B, 0, 0, 2, 0, 1)
    head = struct.pack("<HBBHHHBBBB", 0x21, 0, 1, len(area), 0, 1, 0, 0, 0, 0)
    names = (
        _rec(0x01AE, struct.pack("<HH", 1, 0x0401))
        + _rec(0x0017, struct.pack("<HHhh", 1, 0, 0, 0))
        + _rec(0x0018, head + b"\x00\x0d" + area)
    )
    number = struct.pack("<BBd", 4, 6, 1.5)
    text = struct.pack("<BBIBBH", 6, 5, 0, 2, 0, 0)
    either = struct.pack("<HH", 0, 1) + number + text + b"\x00no"
    top = struct.pack("<HH", 1, 0x10 | 0x20 | 3 << 7) + bytes(20)
    records = _rec(0x009D, b"\x02\x00") + _rec(0x009E, either) + _rec(0x009E, top)
    for sheet in _both(_sheet(records, names)):
        found = sheet.auto_filter
        assert (found.r1, found.c1, found.r2, found.c2) == (0, 0, 2, 1)
        assert found.cols[0].custom_list == [("greaterThanOrEqual", "1.5"), ("notEqual", "no")]
        assert not found.cols[0].custom_and
        assert (found.cols[1].top10_top, found.cols[1].top10_val) == (True, 3)


def test_clearing_an_imported_filter_shows_its_rows() -> None:
    from atboffice.modules.spreadsheet.models.filter_model import clear_auto_filter

    head = struct.pack("<HBBHHHBBBB", 0x21, 0, 1, 11, 0, 1, 0, 0, 0, 0)
    names = (
        _rec(0x01AE, struct.pack("<HH", 1, 0x0401))
        + _rec(0x0017, struct.pack("<HHhh", 1, 0, 0, 0))
        + _rec(0x0018, head + b"\x00\x0d" + struct.pack("<BHHHHH", 0x3B, 0, 0, 2, 0, 0))
    )
    only = struct.pack("<HH", 0, 0) + struct.pack("<BBd", 4, 2, 2.0) + bytes(10)
    records = _rec(0x009D, b"\x01\x00") + _rec(0x009E, only)
    records += _rec(0x0208, struct.pack("<HHHHHHHH", 1, 0, 1, 255, 0, 0, 0x0120, 15))
    sheet = read_xls(_sheet(records, names)).sheets[0]
    assert sheet.geometry.hidden_rows == {1}
    clear_auto_filter(sheet, sheet.auto_filter)
    assert sheet.geometry.hidden_rows == set()


# -- drawings -----------------------------------------------------------------


def _atom(kind: int, data: bytes, instance: int = 0, version: int = 0) -> bytes:
    return struct.pack("<HHI", instance << 4 | version, kind, len(data)) + data


def _box(kind: int, *parts: bytes) -> bytes:
    return _atom(kind, b"".join(parts), version=0xF)


def _props(*pairs: tuple[int, int]) -> bytes:
    data = b"".join(struct.pack("<HI", key, value) for key, value in pairs)
    return _atom(0xF00B, data, len(pairs), 3)


def _anchor(flags: int = 0) -> bytes:
    return _atom(0xF010, struct.pack("<9H", flags, 1, 512, 2, 128, 3, 0, 6, 0))


def _shape(kind: int, *parts: bytes, flags: int = 0) -> bytes:
    head = _atom(0xF00A, struct.pack("<II", 1, flags), kind, 2)
    return _box(0xF004, head, *parts, _atom(0xF011, b""))


def _obj(kind: int, number: int) -> bytes:
    return _rec(0x005D, struct.pack("<5H12x", 0x15, 0x12, kind, number, 0) + bytes(4))


def _drawing(*shapes: bytes) -> bytes:
    patriarch = _box(0xF004, _atom(0xF009, bytes(16)), _atom(0xF00A, bytes(8)))
    return _box(0xF002, _box(0xF003, patriarch, *shapes))


def _store(*blips: tuple[int, int, bytes]) -> bytes:
    entries = [
        _atom(0xF007, bytes(36) + _atom(kind, data, instance), version=2)
        for kind, instance, data in blips
    ]
    return _rec(0x00EB, _box(0xF000, _box(0xF001, *entries)))


def test_shapes_pictures_and_groups() -> None:
    wmf = zlib.compress(b"\x01\x00\x09\x00" + bytes(30))
    meta = struct.pack("<I4i2iIBB", 0, 0, 0, 20, 10, 0, 0, len(wmf), 0, 0xFE) + wmf
    dib = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 0, 0, 0, 0) + bytes(4)
    store = _store(
        (0xF01E, 0x6E0, bytes(17) + _PNG),
        (0xF01B, 0x217, bytes(32) + meta),
        (0xF01F, 0x7A8, bytes(17) + dib),
    )
    fill = _props((0x0004, 30 << 16), (0x0181, 0x00FF8000), (0x01C0, 0x0800000A), (0x01CB, 19050))
    units = _atom(0xF009, struct.pack("<4i", 0, 0, 200, 100))
    frame = _shape(0, units, _anchor(), flags=1)
    child = _atom(0xF00F, struct.pack("<4i", 100, 50, 200, 100))
    drawing = _drawing(
        _shape(3, fill, _anchor(2), flags=0x40),
        _shape(75, _props((0x0104, 1)), _anchor()),
        _shape(75, _props((0x0104, 2)), _anchor()),
        _shape(75, _props((0x0104, 3)), _anchor()),
        _box(0xF003, frame, _shape(1, child)),
        _shape(202, _anchor()),
    )
    cut = len(drawing) - 40  # the rest of the stream goes behind the text of an object
    text = _rec(0x01B6, struct.pack("<HH6xHH4x", 2 << 1 | 2 << 4, 0, 2, 16))
    text += _rec(0x003C, b"\x00hi") + _rec(0x003C, bytes(16)) + _rec(0x003C, drawing[cut:])
    objects = [
        _obj(3, 7),
        text,
        *(_obj(8, i) for i in (2, 3, 4)),
        _obj(0, 5),
        _obj(2, 6),
        _obj(6, 8),
    ]
    data = _sheet(_rec(0x00EC, drawing[:cut]) + b"".join(objects), store)

    sheet = read_xls(data).sheets[0]
    oval, png, wmf_picture, bmp, group, box = sheet.drawings
    assert (oval.kind, oval.name, oval.rotation, oval.flip_h) == ("oval", "Shape 7", 30, True)
    assert (oval.fill_color, oval.line_color.lower()) == ("#0080FF", "#ff0000")
    assert (oval.line_width, oval.text, oval.text_align) == (2, "hi", "center")
    assert oval.anchor_type == AnchorType.ONE_CELL
    width = sheet.geometry.col_size(1)
    assert (oval.from_point.col, oval.from_point.col_off) == (1, round(width / 2))
    assert (png.image_mime, png.image_data) == ("image/png", _PNG)
    assert wmf_picture.image_mime == "image/x-wmf"
    assert wmf_picture.image_data.startswith(b"\xd7\xcd\xc6\x9a")
    assert (bmp.image_mime, bmp.image_data[:2]) == ("image/bmp", b"BM")
    assert group.kind == "group" and group.children[0].group_frac == (0.5, 0.5, 0.5, 0.5)
    assert (box.kind, box.name) == ("textbox", "TextBox 8")

    saved = _both(data)[1].drawings
    assert [o.kind for o in saved] == [o.kind for o in sheet.drawings]
    assert saved[1].image_data == _PNG


def _series(name: bytes, values: bytes) -> bytes:
    def link(what: int, tokens: bytes) -> bytes:
        kind = 2 if tokens else 1
        return _rec(0x1051, struct.pack("<BBHHH", what, kind, 0, 0, len(tokens)) + tokens)

    colour = struct.pack("<3Bx3BxHHHH", 1, 2, 3, 9, 9, 9, 1, 0, 8, 9)
    look = _rec(0x1006, struct.pack("<4H", 0xFFFF, 0, 0, 0)) + _rec(0x1033)
    look += _rec(0x100A, colour) + _rec(0x1034)
    head = _rec(0x1003, bytes(12)) + _rec(0x1033) + link(0, name) + link(1, values) + link(2, b"")
    return head + look + _rec(0x1045, b"\0\0") + _rec(0x1034)


def _chart(values: bytes, cached: bytes = b"") -> bytes:
    title = _rec(0x1025, bytes(32)) + _rec(0x1033)
    title += _rec(0x100D, struct.pack("<HBB", 0, 5, 0) + b"Sales")
    title += _rec(0x1027, struct.pack("<3H", 1, 0, 0)) + _rec(0x1034)
    kind = _rec(0x1014, bytes(20)) + _rec(0x1033) + _rec(0x1017, struct.pack("<hHH", 0, 150, 1))
    kind += _rec(0x1015, bytes(16) + b"\x02\x01\x00\x00") + _rec(0x1034)
    bof = _rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0020, 0, 0, 0, 6))
    name = struct.pack("<BHHH", 0x3A, 0, 0, 0)
    return bof + _series(name, values) + kind + title + cached + _rec(0x000A)


_GLOBALS = _rec(0x01AE, struct.pack("<HH", 1, 0x0401)) + _rec(
    0x0017, struct.pack("<HHhhHhh", 2, 0, 0, 0, 0, -1, -1)
)


def test_chart_reads_its_ranges() -> None:
    values = struct.pack("<BHHHHH", 0x3B, 0, 1, 2, 0, 0)
    records = _rec(0x00EC, _drawing(_shape(201, _anchor()))) + _obj(5, 1) + _chart(values)
    sheet, saved = _both(_sheet(records, _GLOBALS))
    (chart,) = sheet.drawings
    data = chart.chart_data
    assert (data["kind"], data["title"], data["legend"]) == ("bar", "Sales", "t")
    (series,) = data["series"]
    assert (series["name"], series["vals"], series["color"]) == ("h", [1.0, 2.0], "#010203")
    assert data["source"]["custom_series"][0]["values"] == "One!$A$2:$A$3"
    assert saved.drawings[0].kind == "chart"
    assert saved.drawings[0].chart_data["series"][0]["vals"] == [1.0, 2.0]


def test_chart_of_deleted_cells_keeps_the_last_values() -> None:
    gone = struct.pack("<BHHHHH", 0x3B, 1, 1, 2, 0, 0)
    cached = _rec(0x1065, b"\x01\x00")
    cached += b"".join(_rec(0x0203, struct.pack("<HHHd", i, 0, 0, 4.0 + i)) for i in range(2))
    cached += _rec(0x1065, b"\x02\x00") + _rec(0x0204, bytes(6) + _biff_str("first"))
    records = _rec(0x00EC, _drawing(_shape(201, _anchor()))) + _obj(5, 1) + _chart(gone, cached)
    (chart,) = read_xls(_sheet(records, _GLOBALS)).sheets[0].drawings
    assert chart.chart_data["series"][0]["vals"] == [4.0, 5.0]
    assert chart.chart_data["cats"] == ["first", "2"]


def test_a_damaged_drawing_leaves_the_cells() -> None:
    records = _rec(0x00EC, _drawing(_shape(75, _props((0x0104, 9))))[:-5]) + _obj(8, 1)
    sheet = read_xls(_sheet(records)).sheets[0]
    assert sheet.drawings == [] and sheet.get_cell_value(2, 0) == 2


def _with_chart(chart: bytes, global_records: bytes = _GLOBALS) -> bytes:
    records = _rec(0x00EC, _drawing(_shape(201, _anchor()))) + _obj(5, 1) + chart
    return _sheet(records, global_records)


def test_a_chart_of_the_whole_sheet_reads_the_cells_in_use() -> None:
    whole = struct.pack("<BHHHHH", 0x3B, 0, 0, 65535, 0, 255)
    (chart,) = read_xls(_with_chart(_chart(whole))).sheets[0].drawings
    assert len(chart.chart_data["series"][0]["vals"]) == 3


def test_kept_values_beyond_the_largest_chart_are_left_out() -> None:
    gone = struct.pack("<BHHHHH", 0x3B, 1, 1, 2, 0, 0)
    cached = _rec(0x1065, b"\x01\x00")
    cached += _rec(0x0203, struct.pack("<HHHd", 0, 0, 0, 4.0))
    cached += _rec(0x0203, struct.pack("<HHHd", 65535, 0, 0, 5.0))
    (chart,) = read_xls(_with_chart(_chart(gone, cached))).sheets[0].drawings
    assert chart.chart_data["series"][0]["vals"] == [4.0]


def test_one_damaged_shape_leaves_the_others() -> None:
    broken = _box(0xF004, _atom(0xF00A, b"\0", 1, 2), _anchor(), _atom(0xF011, b""))
    records = _rec(0x00EC, _drawing(broken, _shape(3, _anchor()))) + _obj(2, 1) + _obj(3, 2)
    (shape,) = read_xls(_sheet(records)).sheets[0].drawings
    assert (shape.geometry, shape.name) == ("ellipse", "Shape 2")


def test_an_oversized_metafile_is_not_unpacked(monkeypatch) -> None:
    from atboffice.modules.spreadsheet.io import xls_drawings

    monkeypatch.setattr(xls_drawings, "_MAX_METAFILE", 1000)
    for size, kept in ((900, 1), (5000, 0)):
        packed = zlib.compress(bytes(size))
        head = struct.pack("<I4i2iIBB", 0, 0, 0, 20, 10, 0, 0, len(packed), 0, 0xFE)
        blip = (0xF01B, 0x216, bytes(16) + head + packed)
        records = _rec(0x00EC, _drawing(_shape(75, _props((0x0104, 1)), _anchor()))) + _obj(8, 1)
        assert len(read_xls(_sheet(records, _store(blip))).sheets[0].drawings) == kept


def test_scatter_points_follow_their_cells_along_both_axes() -> None:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
    from atboffice.modules.spreadsheet.tools.chart_builder import (
        build_chart_data,
        refresh_chart_data,
    )

    workbook = WorkbookModel()
    sheet = workbook.sheets[0] if workbook.sheets else workbook.add_sheet("Sheet1")
    for r in range(3):
        sheet.set_cell_value(r, 0, r)
        sheet.set_cell_value(r, 1, r * 10)
    spec = {
        "type": "scatter",
        "custom_series": [{"name": "s", "values": "B1:B3", "x_values": "A1:A3"}],
    }
    data = build_chart_data(spec, workbook, sheet)
    data["series"][0]["xs"] = [0.0, 1.0, 2.0]
    sheet.set_cell_value(2, 0, 7)
    assert refresh_chart_data(data, workbook, sheet)
    assert data["series"][0]["xs"] == [0.0, 1.0, 7.0]


@pytest.mark.parametrize(
    ("digest", "feature"),
    [
        ("2c7086e80d72", "chart"),
        ("33021d6324ca", "chart"),
        ("74c5f50e8f40", "image"),
        ("3842a54c3418", "group"),
        ("38da4e6b94ac", "image"),
        ("4e2b2ef66a06", "rules"),
        ("8a71219edfd8", "validations"),
        ("57c985097477", "filter"),
    ],
)
def test_evidence_file_shows_and_saves_the_feature(digest: str, feature: str) -> None:
    path = next(_CORPUS.glob(f"*{digest}*"), None) if _CORPUS.is_dir() else None
    if path is None:
        pytest.skip("Optional full_corpus not downloaded")

    def count(workbook) -> int:
        sheets = workbook.sheets
        if feature == "rules":
            return sum(len(cf.rules) for s in sheets for cf in s.conditional_formats)
        if feature == "validations":
            return sum(len(s.data_validations) for s in sheets)
        if feature == "filter":
            return sum(s.auto_filter is not None for s in sheets)
        return sum(o.kind == feature for s in sheets for o in s.drawings)

    workbook = read_xls(path)
    assert count(workbook) > 0
    assert count(read_xlsx(write_xlsx(workbook))) == count(workbook)
