# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 605 (L29): row and column sizes in Excel units, accurate AutoFit."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.excel_units import chars_to_px, px_to_chars
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(900, 600)
    w.show()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _answer(monkeypatch: pytest.MonkeyPatch, value: float, seen: list) -> None:
    def fake(_parent, _title, _label, current, *_a, **_k):
        seen.append(current)
        return value, True

    monkeypatch.setattr(QInputDialog, "getDouble", staticmethod(fake))


def test_unit_conversions() -> None:
    assert px_to_chars(64, 7) == 8.43
    assert chars_to_px(8.43, 7) == 64
    assert chars_to_px(0, 7) == 0


def test_column_width_dialog_uses_characters(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = win.spreadsheet_view.grid
    seen: list = []
    _answer(monkeypatch, 20, seen)
    grid.select_at(0, 2)
    grid.set_col_width_dialog()
    assert seen == [px_to_chars(64, grid.sheet_mdw())]  # the sheet font's characters
    assert grid.geometry_mapper.col_size(2) == chars_to_px(20, grid.sheet_mdw())
    grid.undo()
    assert grid.geometry_mapper.col_size(2) == 64


def test_row_height_dialog_uses_points(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    grid = win.spreadsheet_view.grid
    seen: list = []
    _answer(monkeypatch, 30, seen)
    grid.select_at(4, 0)
    grid.set_row_height_dialog()
    assert seen == [round(grid.geometry_mapper.default_row_height * 0.75, 2)]
    assert grid.geometry_mapper.row_size(4) == 40  # 30 pt


def test_standard_width_changes_the_default_and_round_trips(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    grid = win.spreadsheet_view.grid
    grid.geometry_mapper.set_col_width(0, 100)
    seen: list = []
    _answer(monkeypatch, 12, seen)
    grid.set_standard_col_width_dialog()
    assert seen == [px_to_chars(64, grid.sheet_mdw())]  # the sheet font's characters
    geo = grid.geometry_mapper
    assert geo.default_col_width == chars_to_px(12, grid.sheet_mdw())
    assert geo.col_size(5) == geo.default_col_width and geo.col_size(0) == 100
    assert 5 not in geo.custom_col_widths, "no explicit width is set"
    path = tmp_path / "w.xlsx"
    write_xlsx(win.spreadsheet_view.workbook, str(path))
    assert read_xlsx(str(path)).sheets[0].geometry.default_col_width == geo.default_col_width


def test_autofit_measures_formatted_text_with_the_cell_font(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    m = grid.model
    m.set_cell(2000, 1, CellData(value=1234567.891, format_code="#,##0.00"))
    m.set_cell(3, 1, CellData(value="short"))
    grid.autofit_columns([1])
    w_small = grid.geometry_mapper.col_size(1)
    m.set_cell(4, 1, CellData(value="x" * 120, font_size=20, bold=True))
    grid.autofit_columns([1])
    w_big = grid.geometry_mapper.col_size(1)
    assert w_small > 60, "row 2000 counts: used cells, not the first 500 rows"
    assert w_big > 500, "no 500 px cap"


def test_double_click_border_fits_and_is_undoable(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell(0, 0, CellData(value="a much longer piece of text"))
    with grid.undoable_edit("col_width"):
        grid.autofit_columns(grid.cols_for_resize(0))
    assert grid.geometry_mapper.col_size(0) > 64
    grid.undo()
    assert grid.geometry_mapper.col_size(0) == 64


# --- Excel column metrics and shape text (#780) ------------------------------------------


def _cjk_drawing_xlsx(font: str) -> bytes:
    """A 宋体/等线 workbook whose text box is anchored as Excel saved it.

    Excel wrote the anchor's a:xfrm from its own column widths: width 9 is 72px with
    an 8px maximum digit width, so the box (columns B+67px to D+59px) is 136px wide.
    """
    import io
    import zipfile

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    xdr = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    emu = 9525
    parts = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.drawing+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" '
            f'Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
            '<sheet name="首页" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{pkg}">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/></Relationships>'
        ),
        "xl/styles.xml": (
            f'<styleSheet xmlns="{main}"><fonts count="1"><font><sz val="11"/>'
            f'<name val="{font}"/><charset val="134"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
            '</cellStyleXfs><cellXfs count="1">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            "</styleSheet>"
        ),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{main}" xmlns:r="{rel}">'
            '<sheetFormatPr defaultColWidth="9" defaultRowHeight="13.5"/>'
            '<cols><col min="1" max="1" width="13.5" customWidth="1"/></cols>'
            '<sheetData/><drawing r:id="rId1"/></worksheet>'
        ),
        "xl/worksheets/_rels/sheet1.xml.rels": (
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" '
            f'Type="{rel}/drawing" Target="../drawings/drawing1.xml"/></Relationships>'
        ),
        "xl/drawings/drawing1.xml": (
            f'<xdr:wsDr xmlns:xdr="{xdr}" xmlns:a="{a}"><xdr:twoCellAnchor>'
            f"<xdr:from><xdr:col>1</xdr:col><xdr:colOff>{67 * emu}</xdr:colOff>"
            "<xdr:row>18</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
            f"<xdr:to><xdr:col>3</xdr:col><xdr:colOff>{59 * emu}</xdr:colOff>"
            "<xdr:row>20</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
            '<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="2" name="文本框 1"/>'
            '<xdr:cNvSpPr txBox="1"/></xdr:nvSpPr><xdr:spPr>'
            f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{136 * emu}" cy="{36 * emu}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>'
            '<xdr:txBody><a:bodyPr wrap="square" anchor="ctr"/><a:lstStyle/>'
            '<a:p><a:pPr algn="ctr"/><a:r><a:rPr lang="zh-CN" sz="1400" b="1"/>'
            "<a:t>科目名称设置</a:t></a:r></a:p></xdr:txBody></xdr:sp><xdr:clientData/>"
            "</xdr:twoCellAnchor></xdr:wsDr>"
        ),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("font", ["宋体", "等线"])
def test_cjk_default_columns_are_excels_72px(font: str) -> None:
    from atboffice.modules.spreadsheet.models.excel_units import excel_mdw, width_to_px

    assert excel_mdw(font, 11) == 8
    assert width_to_px(9, 8) == 72  # Excel: 8.38 characters, 72 pixels
    sheet = read_xlsx(_cjk_drawing_xlsx(font)).sheets[0]
    assert sheet.geometry.default_col_width == 72
    assert sheet.geometry.col_size(0) == 108


@pytest.mark.parametrize("font", ["宋体", "等线"])
def test_cell_anchored_shape_keeps_the_width_excel_saved(qapp: QApplication, font: str) -> None:
    from atboffice.modules.spreadsheet.views.object_layer import object_sheet_rect

    sheet = read_xlsx(_cjk_drawing_xlsx(font)).sheets[0]
    box = sheet.drawings[0]
    assert object_sheet_rect(box, sheet.geometry)[2] == 136  # the shape's own a:xfrm width


def test_one_line_label_does_not_wrap_for_a_slightly_wider_face(qapp: QApplication) -> None:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QFontMetricsF

    from atboffice.modules.spreadsheet.views.object_layer import (
        DEFAULT_TEXT_INSETS,
        shape_text_font,
        shape_text_rect,
    )

    sheet = read_xlsx(_cjk_drawing_xlsx("宋体")).sheets[0]
    box = sheet.drawings[0]
    font = shape_text_font(box)
    natural = QFontMetricsF(font).horizontalAdvance(box.text)
    # Wide enough for the text, but not for the text and DrawingML's default margins.
    rect = QRectF(0, 0, natural + DEFAULT_TEXT_INSETS[0], 36)
    assert shape_text_rect(box, rect, font).width() == rect.width()
    # A box too narrow even without margins keeps them, and the text wraps.
    narrow = QRectF(0, 0, natural - 10, 36)
    assert shape_text_rect(box, narrow, font).width() == pytest.approx(
        narrow.width() - DEFAULT_TEXT_INSETS[0] - DEFAULT_TEXT_INSETS[2]
    )
    # Two lines on purpose keep the margins.
    box.text = "科目\n名称"
    assert shape_text_rect(box, rect, font).width() < rect.width()


def test_shape_text_is_sized_in_sheet_pixels_at_any_dpi(qapp: QApplication) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
    from atboffice.modules.spreadsheet.views.object_layer import shape_text_font

    obj = FloatingObject(font_family="宋体", font_size=14, text="科目")
    assert shape_text_font(obj, 96).pointSizeF() == pytest.approx(14.0)
    # At 120 dpi a 14pt face would be 23px; the sheet's 96-dpi pixels need 18.7px.
    assert shape_text_font(obj, 120).pointSizeF() * 120 / 72 == pytest.approx(14 * 4 / 3)
