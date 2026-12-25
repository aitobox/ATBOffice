# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Row heights, header widths and one-line wrapped rows as in Excel at 200% (#989)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.core.i18n import get_i18n_manager
from atboffice.modules.spreadsheet.io.xlsx_reader import _fits_on_one_line, read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import excel_units as units
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

STRESS = Path(__file__).parents[2] / "docs/excel/craft/poi__8ff3dee63a9c__stress020.xlsx"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DRAW = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FORMAT_TEXT = '[>999999]#,,"M";[>999]#,"K";#'


@pytest.fixture
def at_200(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(units, "_screen_scale", 2.0)


def _book(fonts: str, body: str, *, hans: str = "宋体") -> bytes:
    n = fonts.count("<font>")
    align = '<alignment wrapText="{}"/>'
    xfs = "".join(
        f'<xf fontId="{i}" applyFont="1" applyAlignment="1">{align.format(int(i == 1))}</xf>'
        for i in range(n)
    )
    rel = '<Relationship Id="{}" Type="' + REL + '/{}" Target="{}"/>'
    rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "_rels/.rels": rels.format(rel.format("rId1", "officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
        '<sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": rels.format(
            rel.format("rId1", "worksheet", "worksheets/sheet1.xml")
            + rel.format("rId2", "styles", "styles.xml")
            + rel.format("rId3", "theme", "theme/theme1.xml")
        ),
        "xl/styles.xml": f'<styleSheet xmlns="{MAIN}"><fonts>{fonts}</fonts>'
        f"<cellXfs>{xfs}</cellXfs></styleSheet>",
        "xl/theme/theme1.xml": f'<a:theme xmlns:a="{DRAW}" name="T"><a:themeElements>'
        '<a:fontScheme name="F"><a:majorFont><a:latin typeface="Cambria"/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="Calibri"/><a:font script="Hans" typeface="{hans}"/>'
        "</a:minorFont></a:fontScheme></a:themeElements></a:theme>",
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{MAIN}">{body}</worksheet>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def _font(name: str, size: int = 11, scheme: str = "") -> str:
    tail = f'<scheme val="{scheme}"/>' if scheme else ""
    return f'<font><sz val="{size}"/><name val="{name}"/>{tail}</font>'


def _sheet(data: bytes) -> SheetDataModel:
    return read_xlsx(data).sheets[0]


ROWS = '<sheetFormatPr defaultRowHeight="15"/><sheetData/>'


@pytest.mark.parametrize(
    ("font", "hans", "height"),
    [
        (_font("Calibri", scheme="minor"), "宋体", 18),
        (_font("Calibri", scheme="minor"), "等线", 19),
        (_font("Calibri"), "宋体", 19),
    ],
)
def test_theme_body_rows_follow_the_chinese_face(at_200, font: str, hans: str, height: int) -> None:
    sheet = _sheet(_book(font, ROWS, hans=hans))
    assert sheet.geometry.default_row_height == height
    assert sheet.extra["header_row_height"] == height


def test_theme_body_rows_elsewhere_are_unchanged(at_200, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_i18n_manager(), "_current_locale", "en")
    data = _book(_font("Calibri", scheme="minor"), ROWS)
    assert _sheet(data).geometry.default_row_height == 19


def test_theme_body_rows_at_100_percent_are_unchanged() -> None:
    data = _book(_font("Calibri", scheme="minor"), ROWS)
    assert _sheet(data).geometry.default_row_height == 20


def test_pmingliu_rows() -> None:
    assert units.font_row_pt("新細明體", 12) == units.font_row_pt("PMingLiU", 12) == 16.5
    assert units.font_row_pt("新細明體", 11) == 14.25


COLS = (
    '<sheetFormatPr defaultRowHeight="{}"{}/><cols><col min="1" max="{}" width="9" style="{}"/>'
    "</cols><sheetData/>"
)


@pytest.mark.parametrize(
    ("stated", "extra", "last", "style", "height"),
    [
        ("16.5", "", 16384, 1, 20),  # 微软雅黑 on every column, as 5c3c366286843.xlsx
        ("16.5", "", 100, 1, 19),
        ("16.5", "", 16384, 0, 19),
        ("14.25", "", 16384, 1, 19),
        ("24", ' customHeight="1"', 16384, 1, 32),
        ("16.5", "", 16384, 9, 19),  # no such style
    ],
)
def test_a_style_on_every_column_sizes_the_rows(
    stated: str, extra: str, last: int, style: int, height: int
) -> None:
    fonts = _font("等线") + _font("微软雅黑")
    sheet = _sheet(_book(fonts, COLS.format(stated, extra, last, style)))
    assert sheet.geometry.default_row_height == height


def _wrapped(text: str, width: float) -> SheetDataModel:
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = (
        f'<cols><col min="1" max="1" width="{width}" customWidth="1"/></cols><sheetData>'
        f'<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>{escaped}</t></is></c></row></sheetData>'
    )
    return _sheet(_book(_font("Calibri") * 2, body))


def test_wrapped_text_that_fits_keeps_a_one_line_row() -> None:
    sheet = _wrapped(FORMAT_TEXT, 30.85546875)
    assert sheet.geometry.row_size(0) == sheet.geometry.default_row_height


def test_wrapped_text_that_does_not_fit_still_grows_its_row() -> None:
    sheet = _wrapped(FORMAT_TEXT, 15)
    assert sheet.geometry.row_size(0) > 1.5 * sheet.geometry.default_row_height


def test_one_line_is_only_claimed_where_the_widths_are_known() -> None:
    assert _fits_on_one_line("a, b", "Calibri", 11, False, 40)
    assert not _fits_on_one_line("a, b", "Calibri", 11, False, 15)
    assert not _fits_on_one_line("a, b", "Verdana", 11, False, 400)
    assert not _fits_on_one_line("中文", "Calibri", 11, False, 400)
    assert not _fits_on_one_line("a\tb", "Calibri", 11, False, 400)


def test_rows_of_stress020(at_200) -> None:
    wb = read_xlsx(STRESS.read_bytes())
    geo = wb.sheets[0].geometry
    # 35, 21, 18, 18, 18 and 21 pixels in the capture; row 3 is rich text
    assert [geo.row_size(r) for r in range(6)] == [35, 21, 18, 18, 18, 21]
    wb.sheets[0].dirty = wb.dirty = True
    with zipfile.ZipFile(io.BytesIO(write_xlsx(wb))) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    rows = dict(re.findall(r'<row r="(\d+)"([^>]*)>', xml))
    assert 'ht="25.5"' in rows["1"] and 'ht="15"' in rows["3"]
    assert "customHeight" not in rows["1"] + rows["3"]


@pytest.mark.parametrize(
    ("face", "size", "width"),
    [
        ("宋体", 11, 28),
        ("Calibri", 11, 28),
        ("新細明體", 12, 30),
        ("Arial", 10, 26),
        ("Verdana", 9, 0),
    ],
)
def test_row_header_widths(at_200, face: str, size: int, width: int) -> None:
    assert units.row_header_px(face, size) == width


def test_row_headers_at_100_percent_are_unchanged(qtbot) -> None:
    from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

    assert units.row_header_px("宋体", 11) == 0
    grid = GridViewport()
    qtbot.addWidget(grid)
    grid.update_header_dimensions()
    assert grid.row_header_width == grid.MIN_ROW_HEADER_WIDTH
    grid.model.extra["row_header_px"] = 30
    assert grid.update_header_dimensions()
    assert grid.row_header_width == 30
