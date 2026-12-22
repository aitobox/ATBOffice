# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for TASK-BFC-04 & TASK-BFC-05 Ledger visual parity fixes."""

from __future__ import annotations

import gc
import io
import time
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    DrawingContext,
    first_shape_element,
    parse_shape_element,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    SheetDataModel,
    SheetViewState,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport, HitZone
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
    SpreadsheetObjectLayer,
)
from atboffice.vfs import etree as vfs_et

_MAIN_REPO_DOCS = Path(__file__).resolve().parents[2] / "tests" / "docs"


def _corpus_doc(rel: str) -> Path:
    local = _MAIN_REPO_DOCS / rel
    if local.exists():
        return local
    alt = Path("D:/work/aitobox/ATBOffice/tests/docs") / rel
    if alt.exists():
        return alt
    pytest.skip(f"corpus fixture missing: {rel}")


def _dummy_ctx() -> DrawingContext:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dummy.txt", b"ok")
    zf_read = zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r")
    return DrawingContext(
        zip_file=zf_read,
        rels={},
        theme={"accent4": "#FFC000", "accent6": "#9BBB59", "bg1": "#FFFFFF", "dk1": "#000000"},
    )


# ---------------------------------------------------------------------------
# 1. zeroHeight="1" dashboard cell fills & twoCellAnchor buttons (5c39bbfe)
# ---------------------------------------------------------------------------


def test_zero_height_sheet_sizes_styled_rows_beyond_row_5(qtbot) -> None:
    """Styled/filled rows on a zeroHeight=1 sheet paint beyond row 5 and keep buttons unclipped."""
    sheet = SheetDataModel("Dashboard")
    sheet.geometry.zero_height = True
    sheet.geometry.default_row_height = 0
    for r in range(29):
        for c in range(11):
            sheet.set_cell(r, c, CellData(bg_color="#000000"))
    # Emulate auto-fitted title band rows 2..4 leaving rows 0, 1, 5..28 at 0 before GridViewport.
    for r in (2, 3, 4):
        sheet.geometry.set_row_height(r, 51)

    btn = FloatingObject(
        id=10,
        name="NavBtn",
        kind="roundRect",
        geometry="flowChartAlternateProcess",
        anchor_type=AnchorType.TWO_CELL,
        from_point=CellAnchorPoint(col=4, col_off=10, row=9, row_off=2),
        to_point=CellAnchorPoint(col=7, col_off=10, row=11, row_off=12),
        fill_type="solid",
        fill_color="#92D050",
        text="库存汇总",
        text_align="center",
        text_valign="center",
        text_bold=True,
    )
    sheet.drawings.append(btn)

    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(1100, 800)
    view.show()
    qtbot.waitExposed(view)

    # Rows 0..28 must all have non-zero height; row 29 remains 0px.
    for r in range(29):
        assert sheet.geometry.row_size(r) > 0
    assert sheet.geometry.row_size(29) == 0

    img = view.grid.grab().toImage()
    # Row 20 col 2 (far beyond row 5) must be painted black, not white.
    c_rect = view.grid.device_cell_rect(20, 2)
    px = img.pixelColor(c_rect.center().x(), c_rect.center().y())
    assert (px.red(), px.green(), px.blue()) == (0, 0, 0)

    # Button anchored at rows 9..11 must have full height (> 25px), not collapsed to 4px.
    btn_rect = view.object_layer.get_object_rect(btn)
    assert btn_rect.height() > 25
    assert btn_rect.top() > view.grid.cell_rect(5, 0).bottom()


# ---------------------------------------------------------------------------
# 2. Shape text alignment, bold, upright, and rotated twoCellAnchor (bnc762542)
# ---------------------------------------------------------------------------


def test_parse_shape_text_props_and_rotated_two_cell_anchor(qapp) -> None:
    """twoCellAnchor with rot=90deg, pre-rot xfrm, and upright=1 paints horizontal box."""
    ns_xdr = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    anchor_xml = (
        f'<xdr:twoCellAnchor xmlns:xdr="{ns_xdr}" xmlns:a="{ns_a}">'.encode()
        + b"<xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff>"
        b"<xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
        b"<xdr:to><xdr:col>4</xdr:col><xdr:colOff>0</xdr:colOff>"
        b"<xdr:row>2</xdr:row><xdr:rowOff>76200</xdr:rowOff></xdr:to>"
        b"<xdr:sp>"
        b'<xdr:nvSpPr><xdr:cNvPr id="443" name="Text Box 136"/>'
        b'<xdr:cNvSpPr txBox="1"/></xdr:nvSpPr>'
        b"<xdr:spPr>"
        b'<a:xfrm rot="5400000"><a:off x="0" y="0"/>'
        b'<a:ext cx="263906" cy="1980000"/></a:xfrm>'
        b'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        b'<a:solidFill><a:srgbClr val="FCD5B5"/></a:solidFill>'
        b"<a:ln><a:noFill/></a:ln>"
        b"</xdr:spPr>"
        b"<xdr:txBody>"
        b'<a:bodyPr vert="horz" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr" upright="1"/>'
        b"<a:lstStyle/>"
        b'<a:p><a:pPr algn="ctr"/><a:r>'
        b'<a:rPr sz="1200" b="1"><a:solidFill><a:srgbClr val="000000"/></a:solidFill>'
        b'<a:latin typeface="Arial"/></a:rPr>'
        b"<a:t>Description 1</a:t></a:r></a:p>"
        b"</xdr:txBody>"
        b"</xdr:sp></xdr:twoCellAnchor>"
    )
    anchor_el = vfs_et.fromstring(anchor_xml)
    sp_el = first_shape_element(anchor_el)
    assert sp_el is not None
    ctx = _dummy_ctx()
    try:
        obj = parse_shape_element(sp_el, ctx)
    finally:
        ctx.zip_file.close()

    assert obj is not None
    assert obj.rotation == pytest.approx(90.0)
    assert obj.text_upright is True
    assert obj.text_align == "center"
    assert obj.text_valign == "center"
    assert obj.text_bold is True
    assert obj.text_insets == (0, 0, 0, 0)
    assert obj.xfrm_size is not None

    obj.from_point = CellAnchorPoint(col=1, col_off=0, row=1, row_off=0)
    obj.to_point = CellAnchorPoint(col=4, col_off=0, row=2, row_off=8)

    sheet = SheetDataModel()
    sheet.drawings.append(obj)
    layer = SpreadsheetObjectLayer(model=sheet)
    layer.resize(500, 300)

    img = QImage(500, 300, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    layer.render(img)

    rect = layer.get_object_rect(obj)
    assert rect.width() > 3 * rect.height()  # wide horizontal bar

    # The horizontal peach fill must stay inside rect (not rotated vertically outside rect!).
    left_mid = img.pixelColor(rect.left() + 8, rect.center().y())
    assert (left_mid.red(), left_mid.green(), left_mid.blue()) == (252, 213, 181)

    above = img.pixelColor(rect.center().x(), max(0, rect.top() - 25))
    below = img.pixelColor(rect.center().x(), min(299, rect.bottom() + 25))
    assert (above.red(), above.green(), above.blue()) != (252, 213, 181)
    assert (below.red(), below.green(), below.blue()) != (252, 213, 181)

    # Dark text glyphs ("Description 1") must be rendered horizontally inside the center band.
    dark_in_rect = sum(
        1
        for x in range(rect.left() + 10, rect.right() - 10)
        for y in range(rect.top() + 2, rect.bottom() - 2)
        if img.pixelColor(x, y).lightness() < 100
    )
    assert dark_in_rect > 20


# ---------------------------------------------------------------------------
# 3. Slicer & Timeline AlternateContent fallback suppression
# ---------------------------------------------------------------------------


def test_slicer_and_timeline_alternate_content_skipped() -> None:
    """mc:AlternateContent wrapping sle:slicer reads the slicer, not its fallback text."""
    ns_xdr = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
    ns_mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ns_a14 = "http://schemas.microsoft.com/office/drawing/2010/main"
    ns_sle = "http://schemas.microsoft.com/office/drawing/2010/slicer"
    slicer_anchor = vfs_et.fromstring(
        (
            f'<xdr:twoCellAnchor xmlns:xdr="{ns_xdr}" xmlns:mc="{ns_mc}" '
            f'xmlns:a="{ns_a}" xmlns:a14="{ns_a14}">'
            '<mc:AlternateContent><mc:Choice Requires="a14"><xdr:graphicFrame>'
            '<xdr:nvGraphicFramePr><xdr:cNvPr id="23" name="Size"/>'
            "<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr>"
            '<xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
            "<a:graphic><a:graphicData "
            'uri="http://schemas.microsoft.com/office/drawing/2010/slicer">'
            f'<sle:slicer xmlns:sle="{ns_sle}" name="Size"/>'
            "</a:graphicData></a:graphic></xdr:graphicFrame></mc:Choice>"
            '<mc:Fallback><xdr:sp><xdr:nvSpPr><xdr:cNvPr id="0" name=""/>'
            "<xdr:cNvSpPr/></xdr:nvSpPr>"
            "<xdr:spPr/><xdr:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>"
            "This shape represents a slicer."
            "</a:t></a:r></a:p></xdr:txBody></xdr:sp></mc:Fallback>"
            "</mc:AlternateContent></xdr:twoCellAnchor>"
        ).encode()
    )
    # Excel 2010 slicers are read from their graphicFrame, not the fallback text box
    frame = first_shape_element(slicer_anchor)
    assert frame is not None and frame.tag.endswith("graphicFrame")

    normal_anchor = vfs_et.fromstring(
        (
            f'<xdr:twoCellAnchor xmlns:xdr="{ns_xdr}" xmlns:mc="{ns_mc}">'
            '<mc:AlternateContent><mc:Choice Requires="x14"/><mc:Fallback>'
            '<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="5" name="Box"/><xdr:cNvSpPr/></xdr:nvSpPr>'
            "<xdr:spPr/></xdr:sp></mc:Fallback></mc:AlternateContent></xdr:twoCellAnchor>"
        ).encode()
    )
    res = first_shape_element(normal_anchor)
    assert res is not None and res.tag.endswith("sp")


# ---------------------------------------------------------------------------
# 4. Split panes (<pane state="split"/>) & initial activeCell reveal on resize
# ---------------------------------------------------------------------------


def test_split_panes_render_divider_both_panes_and_hit_test(qtbot) -> None:
    """Non-frozen split_pane renders left pane (A..E), divider bar, and right pane (F..)."""
    sheet = SheetDataModel("Split")
    sheet.set_cell(0, 0, CellData(value="LEFT_A1", bg_color="#FFEEEE"))
    sheet.set_cell(0, 5, CellData(value="RIGHT_F1", bg_color="#EEFFEE"))
    sheet.view_state = SheetViewState(active_cell="F1", sqref="F1")
    sheet.extra["split_pane"] = {
        "x_split": 4500.0,  # 300px from left edge -> 275px after 25px row header
        "y_split": 0.0,
        "top_left_cell": "F1",
        "active_pane": "topRight",
    }

    sel = SelectionModel()
    sel.select_cell(0, 5)
    grid = GridViewport(model=sheet, selection=sel)
    qtbot.addWidget(grid)
    grid.resize(900, 400)
    grid.show()
    qtbot.waitExposed(grid)

    sp_c_w, sp_r_h, bar_w, _bar_h, _tl_sx, _tl_sy = grid._split_pane_geometry()
    assert sp_c_w > 0 and sp_r_h == 0 and bar_w == grid.SPLIT_BAR_SIZE

    img = grid.grab().toImage()
    # Left pane shows A1 (#FFEEEE) — sample the corner away from "LEFT_A1" glyphs.
    a1_px = img.pixelColor(grid.row_header_width + 2, grid.col_header_height + 2)
    assert (a1_px.red(), a1_px.green(), a1_px.blue()) == (255, 238, 238)

    # Split bar sits at x0 + sp_c_w
    bar_px = img.pixelColor(grid.row_header_width + sp_c_w + 2, grid.col_header_height + 20)
    assert bar_px.name() == "#dce1ee"

    # Right pane starts at F1 (#EEFFEE)
    f1_rect = grid.cell_rect(0, 5)
    assert f1_rect.left() == grid.row_header_width + sp_c_w + bar_w
    f1_px = img.pixelColor(int(f1_rect.left()) + 3, int(f1_rect.top()) + 3)
    assert (f1_px.red(), f1_px.green(), f1_px.blue()) == (238, 255, 238)

    # Hit test distinguishes left pane, split bar, and right pane
    hit_left = grid.hit_test(grid.row_header_width + 10, grid.col_header_height + 10)
    hit_bar = grid.hit_test(grid.row_header_width + sp_c_w + 2, grid.col_header_height + 10)
    hit_right = grid.hit_test(f1_rect.center().x(), f1_rect.center().y())
    assert (hit_left.zone, hit_left.row, hit_left.col) == (HitZone.CELL, 0, 0)
    assert hit_bar.zone == HitZone.NONE
    assert (hit_right.zone, hit_right.row, hit_right.col) == (HitZone.CELL, 0, 5)


def test_active_cell_scroll_re_reveals_when_initial_window_shrinks(qtbot) -> None:
    """If window shrinks after initial paint before user interaction, activeCell stays visible."""
    sheet = SheetDataModel("ScrollReveal")
    sheet.view_state = SheetViewState(active_cell="A42", sqref="A42")
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(1000, 1100)
    view.show()
    qtbot.waitExposed(view)
    assert view.grid.verticalScrollBar().value() == 0

    # Shrink viewport so row 42 is below the initial fold -> must scroll into view.
    view.resize(1000, 500)
    qtbot.waitUntil(lambda: view.grid.verticalScrollBar().value() > 0)
    rect = view.grid.cell_rect(41, 0)
    _vw, vh = view.grid._view_size()
    assert rect.bottom() <= vh


def test_active_cell_outside_excels_saved_window_is_not_revealed(qtbot) -> None:
    """Excel opens at A1 when its saved window did not show the active cell (#769)."""
    sheet = SheetDataModel("Stress")
    # stress020: windowHeight 10340 twips, active cell I46, no topLeftCell
    sheet.view_state = SheetViewState(
        active_cell="I46", sqref="I46", excel_window_pt=(1195.0, 517.0)
    )
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(1000, 500)
    view.show()
    qtbot.waitExposed(view)
    qtbot.wait(50)
    assert view.grid.verticalScrollBar().value() == 0
    assert view.grid.horizontalScrollBar().value() == 0


def test_active_cell_inside_excels_saved_window_stays_revealed(qtbot) -> None:
    """A cell Excel's larger window showed from A1 is scrolled into a smaller view (#769)."""
    sheet = SheetDataModel("Coffee")
    # Excel's window was 786pt high, so A42 was on screen without scrolling.
    sheet.view_state = SheetViewState(
        active_cell="A42", sqref="A42", excel_window_pt=(1452.0, 786.0)
    )
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(1000, 500)
    view.show()
    qtbot.waitExposed(view)
    qtbot.waitUntil(lambda: view.grid.verticalScrollBar().value() > 0)
    rect = view.grid.cell_rect(41, 0)
    _vw, vh = view.grid._view_size()
    assert rect.bottom() <= vh


def test_reader_keeps_excels_workbook_window_size() -> None:
    path = Path(__file__).parents[1] / "docs" / "excel" / "xlsx" / "poi__49156.xlsx"
    sheet = read_xlsx(path).sheets[0]
    assert sheet.view_state.excel_window_pt == (17550 / 20, 12180 / 20)


def test_top_left_cell_honored_without_override(qtbot) -> None:
    """Saved topLeftCell scroll offset is honored on initial open."""
    sheet = SheetDataModel("TopLeft")
    sheet.view_state = SheetViewState(top_left_cell="A8", active_cell="A1")
    view = SpreadsheetView(workbook=WorkbookModel(sheets=[sheet]))
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    qtbot.waitExposed(view)
    assert view.grid.verticalScrollBar().value() == sheet.geometry.row_pos(7)


# ---------------------------------------------------------------------------
# 5. Fast _is_merged_cell cache for 6,500+ merges (5ba20cb5)
# ---------------------------------------------------------------------------


def test_is_merged_cell_fast_with_many_merges(qapp) -> None:
    """_is_merged_cell completes thousands of lookups in milliseconds on 6,500 merges."""
    sheet = SheetDataModel("ManyMerges")
    for i in range(6500):
        r = i * 2
        sheet.merges.append((r, 0, r, 3))
    grid = GridViewport(model=sheet)
    # Time the lookups alone: a collection pause that frees earlier tests' objects
    # on this worker is not part of _is_merged_cell's cost.
    gc.collect()
    gc.disable()
    try:
        t0 = time.perf_counter()
        hits = sum(1 for r in range(0, 13000, 2) if grid._is_merged_cell(r, 2))
        misses = sum(1 for r in range(1, 13000, 2) if grid._is_merged_cell(r, 2))
        elapsed = time.perf_counter() - t0
    finally:
        gc.enable()
    assert hits == 6500 and misses == 0
    assert elapsed < 0.5


# ---------------------------------------------------------------------------
# 6. Corpus verification tests (run when corpus files are available)
# ---------------------------------------------------------------------------


def test_corpus_bnc762542_horizontal_description_1_upright(qtbot) -> None:
    path = _corpus_doc("full_corpus/excel/libreoffice__8e1e24052d5c__bnc762542.xlsx")
    wb = read_xlsx(path)
    desc1 = next(d for d in wb.sheets[0].drawings if d.text == "Description 1")
    assert desc1.rotation == pytest.approx(90.0)
    assert desc1.text_upright is True
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    view.resize(1427, 706)
    rect = view.object_layer.get_object_rect(desc1)
    assert rect.width() > 3 * rect.height()


def test_corpus_coffee_sales_suppresses_slicer_placeholders(qtbot) -> None:
    path = _corpus_doc("full_corpus/excel/supplemental__coffeeSalesProject.xlsx")
    wb = read_xlsx(path)
    texts = [d.text for d in wb.sheets[0].drawings]
    assert not any("This shape represents a slicer" in t for t in texts)
    assert not any("Timeline: Works in Excel 2013" in t for t in texts)
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    view.resize(1440, 900)
    view.show()
    qtbot.waitExposed(view)
    view.resize(1427, 706)
    qtbot.waitUntil(lambda: view.grid.verticalScrollBar().value() > 0)


def test_corpus_split_panes_parses_or_renders_when_reader_provides_split_pane(qtbot) -> None:
    path = _corpus_doc("full_corpus/excel/libreoffice__bbb81014f285__split-panes.xlsx")
    wb = read_xlsx(path)
    sheet = wb.sheets[0]
    if "split_pane" not in sheet.extra:
        # In branches before io-hangs-fixer's xlsx_reader commit is merged, seed the XML metadata.
        sheet.extra["split_pane"] = {
            "x_split": 5220.0,
            "y_split": 0.0,
            "top_left_cell": "F1",
            "active_pane": "topRight",
        }
    view = SpreadsheetView(workbook=wb)
    qtbot.addWidget(view)
    view.resize(1427, 706)
    view.show()
    qtbot.waitExposed(view)
    sp_c_w, _sp_r_h, bar_w, _bar_h, _tl_sx, _tl_sy = view.grid._split_pane_geometry()
    assert sp_c_w > 0
    f1_rect = view.grid.cell_rect(0, 5)
    assert f1_rect.left() == view.grid.row_header_width + sp_c_w + bar_w
