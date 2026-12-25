# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger rendering parity with Excel 2010 (Epic #633: #637, #638)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import evaluate_cf_for_cell
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    FloatingObject,
    object_sheet_rect,
)
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control
from atboffice.ui.styles.luna_2003 import current_theme_tokens

XLSX_DIR = Path(__file__).parent / "docs" / "excel" / "xlsx"


# --- #637: conditional format fills and form controls ------------------------------


def test_contains_text_rule_matches_each_cell_by_its_own_text() -> None:
    sheet = read_xlsx(XLSX_DIR / "libreoffice__conditional_fmt_origin.xlsx").sheets[0]
    for r, c in ((4, 1), (1, 6)):  # B5 and G2 hold "BAC"
        res = evaluate_cf_for_cell(sheet, r, c)
        assert res is not None and res.bg_color == "#00B050"
    for r, c in ((3, 1), (0, 6)):  # B4 and G1 hold "ABC"
        assert evaluate_cf_for_cell(sheet, r, c) is None


def test_form_control_button_is_read_from_the_vml_drawing() -> None:
    sheet = read_xlsx(XLSX_DIR / "libreoffice__macro-button-form-control.xlsm").sheets[0]
    assert sheet.drawings == []  # the DrawingML copy is hidden
    (button,) = sheet.form_controls
    assert button.kind == "formButton"
    assert button.text == 'Button 1 "y" z'
    assert (button.from_point.col, button.from_point.row) == (1, 3)
    assert (button.to_point.col, button.to_point.row) == (3, 7)


def test_activex_check_boxes_are_read_with_their_placement() -> None:
    sheet = read_xlsx(XLSX_DIR / "poi__45540_form_Header.xlsx").sheets[0]
    boxes = sheet.form_controls
    assert len(boxes) == 40 and all(b.kind == "formCheckbox" for b in boxes)
    first = boxes[0]
    assert (first.from_point.col, first.from_point.row) == (5, 7)
    placed = [b for b in boxes if b.anchor_type == AnchorType.ABSOLUTE]
    assert placed and all(object_sheet_rect(b, sheet.geometry)[2] == 22 for b in placed)


def _paint(obj: FloatingObject, rect: QRect) -> QImage:
    img = QImage(rect.right() + 10, rect.bottom() + 10, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    paint_form_control(painter, obj, rect)
    painter.end()
    return img


def test_button_paints_a_raised_face(qapp) -> None:
    rect = QRect(0, 0, 120, 40)
    img = _paint(FloatingObject(kind="formButton", text=""), rect)
    assert QColor(img.pixel(60, 8)).name() == "#f0f0f0"
    assert QColor(img.pixel(119, 20)).lightness() < 120  # dark right edge


def test_check_box_paints_its_box_and_check_mark(qapp) -> None:
    rect = QRect(0, 0, 100, 20)
    empty = _paint(FloatingObject(kind="formCheckbox", text="Mr."), rect)
    checked = _paint(FloatingObject(kind="formCheckbox", text="Mr.", checked=1), rect)
    assert QColor(empty.pixel(2, 10)).lightness() < 140  # box edge
    inside = [QColor(checked.pixel(x, y)).lightness() for x in range(5, 13) for y in range(6, 14)]
    blank = [QColor(empty.pixel(x, y)).lightness() for x in range(5, 13) for y in range(6, 14)]
    assert min(inside) < 80 and min(blank) > 200


def test_worksheet_view_paints_form_controls(qapp) -> None:
    from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

    sheet = read_xlsx(XLSX_DIR / "libreoffice__macro-button-form-control.xlsm").sheets[0]
    layer = SpreadsheetObjectLayer()
    layer.set_model(sheet)
    layer.resize(800, 400)
    img = QImage(800, 400, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    layer.render(img)
    rect = layer.get_object_rect(sheet.form_controls[0])
    assert QColor(img.pixel(rect.left() + 6, rect.top() + 6)).name() == "#f0f0f0"


# --- #638: PivotTables, input messages, Page Break Preview, Page Layout view ---------


def _show(qtbot, name: str, size: tuple[int, int] = (1000, 600), sheet: int = 0):
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    wb = read_xlsx(XLSX_DIR / name)
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    if sheet:
        view.set_active_sheet_index(sheet)
    view.resize(*size)
    view.show()
    qtbot.waitExposed(view)
    return view


def _grid_image(view) -> tuple[QImage, float]:
    img = view.grid.viewport().grab().toImage()
    return img, img.devicePixelRatio() or 1.0


def test_pivot_layout_is_read_from_the_definition() -> None:
    sheet = read_xlsx(XLSX_DIR / "libreoffice__Pivot2_Row.xlsx").sheets[1]
    (view,) = sheet.pivot_views
    assert (view.r1, view.c1, view.r2, view.c2, view.first_data_row) == (2, 0, 7, 2, 3)
    # tabular form: the outer "Type" items (A4, A6, A8) get [-] buttons and their
    # subheading style; both row field headers get filter arrows
    assert view.buttons == [(3, 0), (5, 0), (7, 0)]
    assert view.filter_cells == [(2, 0), (2, 1)]
    header = view.cell_style(2, 1)
    assert header is not None and header.borders["b"].style == "thin"
    # PivotStyleLight24 without stripes: accent text and lines, no shading, no bold (#902)
    for cell in ((2, 1), (3, 0), (3, 1), (7, 2)):
        style = view.cell_style(*cell)
        assert style.font_color and not style.fill and not style.bold
    assert view.cell_style(9, 0) is None  # outside the table


def test_pivot_outline_rows_get_headings_and_grand_total() -> None:
    sheet = read_xlsx(XLSX_DIR / "openxml-sdk__RelationalPivotA4.xlsx").sheets[0]
    (view,) = sheet.pivot_views
    assert view.row_roles[2] == ("heading", 0)  # "Albuquerque", subtotal at top
    assert view.row_roles[244] == ("grand", 0)
    assert view.buttons[:3] == [(2, 0), (3, 1), (4, 2)]
    assert view.cell_style(2, 7).bold  # the heading row's values are bold too
    assert view.cell_style(244, 0).bold
    assert view.cell_style(7, 6) is None or not view.cell_style(7, 6).bold  # leaf row


def test_pivot_style_paints_fill_buttons_and_arrows(qtbot) -> None:
    view = _show(qtbot, "libreoffice__Pivot2_Row.xlsx", sheet=1)
    img, dpr = _grid_image(view)
    grid = view.grid
    a4 = grid.device_cell_rect(3, 0)
    # [-] button: grey frame and black minus sign at the left of A4
    bx = a4.left() + 2
    by = a4.top() + (a4.height() - 9) // 2
    assert img.pixelColor(int((bx + 4) * dpr), int((by + 4) * dpr)).name() == "#000000"
    assert img.pixelColor(int((bx + 4) * dpr), int((by + 2) * dpr)).name() == "#ffffff"
    # the item cell has no fill (#902)
    fill = img.pixelColor(int((a4.right() - 3) * dpr), int((a4.top() + 3) * dpr))
    assert fill.name() == "#ffffff"
    # filter arrow button on the "Type" header cell A3
    a3 = grid.device_cell_rect(2, 0)
    btn = img.pixelColor(int((a3.right() - 4) * dpr), int((a3.bottom() - 3) * dpr))
    assert btn.name() == "#ece9d8"


def test_input_message_wraps_below_the_active_cell(qtbot) -> None:
    view = _show(qtbot, "libreoffice__totalsRowFunction.xlsx")
    grid = view.grid
    sheet = grid.model
    dv = sheet.get_validation_at(0, 0)
    assert dv is not None and dv.show_input_message
    a1 = grid.cell_rect(0, 0)
    box, _title, body = grid._dv_input_message_rect(dv, a1.x(), a1.y(), a1.width(), a1.height())
    line_h = QFontMetrics(grid.font()).height()
    assert body.height() >= 2 * line_h  # wrapped onto several lines
    assert box.width() <= grid._DV_MESSAGE_MAX_TEXT_W + 12
    assert box.top() > a1.bottom()
    # painted last, over the table's filter buttons
    img, dpr = _grid_image(view)
    z = grid.zoom
    px = img.pixelColor(int((box.right() - 4) * z * dpr), int((box.top() + 3) * z * dpr))
    assert px.name() == "#ffffe1"


def test_page_break_preview_shows_cjk_watermark_and_active_cell(qtbot) -> None:
    from atboffice.utils.font_registry import glyph_fallback_families

    view = _show(qtbot, "poi__49156.xlsx", size=(1500, 500))
    grid = view.grid
    assert grid.view_mode == "page_break"
    qtbot.waitUntil(lambda: grid.verticalScrollBar().value() > 0)
    # no saved topLeftCell: the active cell C32 is scrolled into view
    rect = grid.cell_rect(31, 2)
    _w, vh = grid._view_size()
    assert grid.col_header_height <= rect.top() and rect.bottom() <= vh
    # cells outside the print area (A1:J78) are greyed under their content
    img, dpr = _grid_image(view)
    k = grid.device_cell_rect(31, 10)
    outside = img.pixelColor(int((k.left() + 3) * dpr), int((k.top() + 3) * dpr))
    assert outside.name() == grid.PAGE_BREAK_OUTSIDE.name()
    # the watermark font falls back to a face that has 第 and 页
    if glyph_fallback_families():
        from PySide6.QtGui import QFont

        from atboffice.utils.font_registry import with_glyph_fallbacks

        font = with_glyph_fallbacks(QFont(grid.font().family(), 46))
        assert len(font.families()) > 1


def test_page_layout_view_shows_margins_and_header(qtbot) -> None:
    view = _show(qtbot, "poi__45540_form_Header.xlsx", size=(1100, 500))
    grid = view.grid
    assert grid.view_mode == "page_layout"
    inset_x, inset_y = grid.page_layout_inset()
    assert inset_y == grid.PAGE_LAYOUT_GAP + round(0.75 * 72 * 4 / 3)
    assert grid.verticalScrollBar().value() == -inset_y
    assert grid.horizontalScrollBar().value() == -inset_x
    a1 = grid.cell_rect(0, 0)
    assert a1.top() == grid.col_header_height + inset_y
    # "testdoc test phrase" is drawn in the header band of the first page
    img, dpr = _grid_image(view)
    z = grid.zoom
    band_top = grid.col_header_height + grid.PAGE_LAYOUT_GAP + round(0.5 * 72 * 4 / 3)
    dark = 0
    for y in range(band_top, band_top + 20):
        for x in range(grid.row_header_width + 100, grid.row_header_width + 800, 2):
            if img.pixelColor(int(x * z * dpr), int(y * z * dpr)).lightness() < 100:
                dark += 1
    assert dark > 20
    # the desk left of the page is grey, the margin inside it white
    desk = img.pixelColor(int((grid.row_header_width + 2) * z * dpr), int((a1.top() + 5) * z * dpr))
    assert desk.name() == current_theme_tokens(grid).page_desk.lower()


def test_chart_style_colours_series_and_keeps_the_3d_view(qapp) -> None:
    from atboffice.modules.presentation.chart.model import ChartData
    from atboffice.modules.presentation.chart.renderers.three_d import is_3d_bar

    wb = read_xlsx(XLSX_DIR / "openxml-sdk__NoExtDataB1.xlsx")
    charts = [d for sh in wb.sheets for d in sh.drawings if d.kind == "chart"]
    assert charts
    chart = ChartData.from_dict(charts[0].chart_data)
    assert chart.kind == "bar"
    # c:style 13 colours its series in shades of accent 3 (green in this theme).
    assert [s.color for s in chart.series] == [wb.theme_colors[6]]
    assert is_3d_bar(chart)


def test_chart_style_palette_rows() -> None:
    from atboffice.modules.presentation.chart.io import chart_style_palette

    accents = ["#111111", "#222222", "#333333", "#444444", "#555555", "#666666"]
    assert chart_style_palette(2, 3, accents) is None
    assert chart_style_palette(None, 3, accents) is None
    assert chart_style_palette(13, 1, accents) == ["#333333"]
    assert chart_style_palette(3, 1, accents) == ["#111111"]
    assert chart_style_palette(48, 1, accents) == ["#666666"]
    shades = chart_style_palette(13, 4, ["#4F81BD", "#C0504D", "#9BBB59"] + accents[3:])
    assert shades is not None and len(shades) == 4
    lightness = [QColor(c).lightnessF() for c in shades]
    assert lightness == sorted(lightness)
