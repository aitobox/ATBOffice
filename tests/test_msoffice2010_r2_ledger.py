# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger differences against Excel 2010, round 2 (Epic #644).

Issue #651: the scroll position frozen panes open at, and drawings that paint over the
row and column headers once the sheet is scrolled.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel, SheetViewState
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import CellAnchorPoint, FloatingObject


@pytest.fixture
def make_view(qtbot):
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    def _make(wb: WorkbookModel) -> SpreadsheetView:
        view = SpreadsheetView(workbook=wb)
        qtbot.addWidget(view)
        view.resize(900, 600)
        return view

    return _make


def _sheet_xml(wb: WorkbookModel) -> str:
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        return zf.read("xl/worksheets/sheet1.xml").decode("utf-8")


def _frozen_sheet(pane_top_left: str = "C40") -> SheetDataModel:
    sheet = SheetDataModel()
    sheet.freeze_rows = 1
    sheet.freeze_cols = 1
    sheet.view_state = SheetViewState(top_left_cell="A1", pane_top_left_cell=pane_top_left)
    return sheet


# -- #651 X-03: where frozen panes open ---------------------------------------------------


def test_frozen_panes_open_at_the_scrolling_pane_top_left_cell(make_view) -> None:
    sheet = _frozen_sheet()
    view = make_view(WorkbookModel(sheets=[sheet]))
    geo = sheet.geometry
    # C40 starts the scrolling pane, right under row 1 and right of column A.
    assert view.grid.verticalScrollBar().value() == geo.row_pos(39) - geo.row_pos(1)
    assert view.grid.horizontalScrollBar().value() == geo.col_pos(2) - geo.col_pos(1)


def test_pane_top_left_cell_is_read_and_written_back() -> None:
    wb = WorkbookModel(sheets=[_frozen_sheet()])
    xml = _sheet_xml(wb)
    assert 'topLeftCell="C40"' in xml and 'state="frozen"' in xml
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    back = read_xlsx(buf.getvalue()).sheets[0]
    assert back.view_state.pane_top_left_cell == "C40"
    assert (back.freeze_rows, back.freeze_cols) == (1, 1)


def test_pane_top_left_cell_inside_the_frozen_panes_is_moved_out() -> None:
    xml = _sheet_xml(WorkbookModel(sheets=[_frozen_sheet("A1")]))
    assert 'topLeftCell="B2"' in xml


# -- #651 X-03: drawings stay off the headers -------------------------------------------


def _layer_after_scroll(make_view, qtbot, freeze_rows: int = 0):
    sheet = SheetDataModel()
    sheet.freeze_rows = freeze_rows
    sheet.drawings = [
        FloatingObject(
            fill_color="#FF0000",
            line_color="#FF0000",
            from_point=CellAnchorPoint(col=1, row=1),
            to_point=CellAnchorPoint(col=4, row=8),
        )
    ]
    view = make_view(WorkbookModel(sheets=[sheet]))
    view.show()
    qtbot.waitExposed(view)
    view.resize(901, 601)  # the layer follows the grid viewport on resize
    grid, layer = view.grid, view.object_layer
    qtbot.waitUntil(lambda: layer.height() > 200)
    grid.verticalScrollBar().setValue(sheet.geometry.row_pos(4))
    img = layer.grab().toImage()
    x = grid.row_header_width + sheet.geometry.col_pos(2)
    return sheet, grid, img, x


def _red(img, x: int, y: int) -> bool:
    c = QColor(img.pixel(x, y))
    return c.red() > 200 and c.green() < 60 and c.blue() < 60 and c.alpha() > 200


def test_scrolled_drawing_does_not_paint_over_the_column_headers(make_view, qtbot) -> None:
    _sheet, grid, img, x = _layer_after_scroll(make_view, qtbot)
    assert not any(_red(img, x, y) for y in range(grid.col_header_height))
    assert _red(img, x, grid.col_header_height + 2)


def test_scrolled_drawing_stays_under_frozen_rows(make_view, qtbot) -> None:
    sheet, grid, img, x = _layer_after_scroll(make_view, qtbot, freeze_rows=1)
    frozen_bottom = grid.col_header_height + sheet.geometry.row_pos(1)
    assert not any(_red(img, x, y) for y in range(frozen_bottom))
    assert _red(img, x, frozen_bottom + 2)


# -- #652 X-01 / X-02 / X-04: slicers, timelines, EMF pictures, Page Layout pages ----------

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
_SLE = "http://schemas.microsoft.com/office/drawing/2010/slicer"
_DRAWING_NS = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    f'xmlns:r="{_REL}"'
)


def _rels(items) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{g}"/>' for i, t, g in items)
    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{body}</Relationships>"
    )


def _anchor(content: str) -> str:
    return (
        "<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff>"
        "<xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>4</xdr:col>"
        "<xdr:colOff>0</xdr:colOff><xdr:row>10</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>"
        f"{content}<xdr:clientData/></xdr:twoCellAnchor>"
    )


def _package(anchors, extra=None, sheet_rels=(), wb_rels=(), wb_extra="") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.drawing+xml"/></Types>',
        )
        z.writestr("_rels/.rels", _rels([("rId1", f"{_REL}/officeDocument", "xl/workbook.xml")]))
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{_NS_MAIN}" xmlns:r="{_REL}"><sheets>'
            f'<sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>{wb_extra}</workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            _rels([("rId1", f"{_REL}/worksheet", "worksheets/sheet1.xml"), *wb_rels]),
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{_NS_MAIN}" xmlns:r="{_REL}"><sheetData/>'
            '<drawing r:id="rIdD"/></worksheet>',
        )
        z.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            _rels([("rIdD", f"{_REL}/drawing", "../drawings/drawing1.xml"), *sheet_rels]),
        )
        z.writestr(
            "xl/drawings/drawing1.xml", f"<xdr:wsDr {_DRAWING_NS}>{''.join(anchors)}</xdr:wsDr>"
        )
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def _fallback_shape(text: str) -> str:
    return (
        '<mc:Fallback><xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="3" name="fb"/>'
        '<xdr:cNvSpPr/></xdr:nvSpPr><xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f"</xdr:spPr><xdr:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p>"
        "</xdr:txBody></xdr:sp></mc:Fallback>"
    )


def _slicer_workbook() -> bytes:
    frame = (
        '<mc:AlternateContent><mc:Choice xmlns:a14="http://schemas.microsoft.com/office/'
        'drawing/2010/main" Requires="a14"><xdr:graphicFrame macro=""><xdr:nvGraphicFramePr>'
        '<xdr:cNvPr id="2" name="Region"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr>'
        '<xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic>'
        f'<a:graphicData uri="{_SLE}"><sle:slicer xmlns:sle="{_SLE}" name="Region"/>'
        "</a:graphicData></a:graphic></xdr:graphicFrame></mc:Choice>"
        f"{_fallback_shape('This shape represents a slicer.')}</mc:AlternateContent>"
    )
    extra = {
        "xl/slicers/slicer1.xml": (
            f'<slicers xmlns="{_X14}"><slicer name="Region" cache="Slicer_Region" '
            'caption="Sales region" rowHeight="241300"/></slicers>'
        ),
        "xl/slicerCaches/slicerCache1.xml": (
            f'<slicerCacheDefinition xmlns="{_X14}" name="Slicer_Region" sourceName="Region">'
            '<data><tabular pivotCacheId="7"><items count="3"><i x="2" s="1"/><i x="0" s="1"/>'
            '<i x="1"/></items></tabular></data></slicerCacheDefinition>'
        ),
        "xl/pivotCache/pivotCacheDefinition1.xml": (
            f'<pivotCacheDefinition xmlns="{_NS_MAIN}"><cacheFields count="2">'
            '<cacheField name="Amount"><sharedItems/></cacheField><cacheField name="Region">'
            '<sharedItems count="3"><s v="East"/><s v="North"/><s v="West"/></sharedItems>'
            "</cacheField></cacheFields></pivotCacheDefinition>"
        ),
    }
    return _package(
        [_anchor(frame)],
        extra,
        sheet_rels=[
            (
                "rIdS",
                "http://schemas.microsoft.com/office/2007/relationships/slicer",
                "../slicers/slicer1.xml",
            )
        ],
        wb_rels=[("rIdP", f"{_REL}/pivotCacheDefinition", "pivotCache/pivotCacheDefinition1.xml")],
        wb_extra='<pivotCaches><pivotCache cacheId="7" r:id="rIdP"/></pivotCaches>',
    )


def test_timeline_reads_its_fallback_shape() -> None:
    timeline = (
        '<mc:AlternateContent><mc:Choice xmlns:tsle="http://schemas.microsoft.com/office/'
        'drawing/2012/timeslicer" Requires="tsle"><xdr:graphicFrame macro="">'
        '<xdr:nvGraphicFramePr><xdr:cNvPr id="3" name="Date"/><xdr:cNvGraphicFramePr/>'
        "</xdr:nvGraphicFramePr><xdr:xfrm/><a:graphic><a:graphicData uri="
        '"http://schemas.microsoft.com/office/drawing/2012/timeslicer">'
        '<tsle:timeslicer name="NativeTimeline_Date"/></a:graphicData></a:graphic>'
        "</xdr:graphicFrame></mc:Choice>"
        f"{_fallback_shape('Timeline: Works in Excel 2013 or higher.')}</mc:AlternateContent>"
    )
    (obj,) = read_xlsx(_package([_anchor(timeline)])).sheets[0].drawings
    assert obj.kind != "slicer"
    assert "Timeline: Works in Excel 2013" in obj.text


def test_slicer_reads_caption_and_items_from_its_cache() -> None:
    (obj,) = read_xlsx(_slicer_workbook()).sheets[0].drawings
    assert obj.kind == "slicer"
    assert obj.slicer.caption == "Sales region"
    assert obj.slicer.items == [("West", True), ("East", True), ("North", False)]


def test_slicer_paints_its_caption_band_and_selected_buttons(qapp) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter

    from atboffice.modules.spreadsheet.views.object_painting import (
        paint_slicer,
        slicer_button_rects,
    )

    (obj,) = read_xlsx(_slicer_workbook()).sheets[0].drawings
    rect = QRect(0, 0, 200, 160)
    buttons = slicer_button_rects(obj, rect)
    assert len(buttons) == 3
    img = QImage(200, 160, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    paint_slicer(painter, obj, rect)
    painter.end()
    # the first two items are selected and filled, the third is not
    sel = buttons[0]
    unsel = buttons[2]
    assert QColor(img.pixel(sel.left() + 3, sel.center().y())).name() == "#c5d9f1"
    assert QColor(img.pixel(unsel.left() + 3, unsel.center().y())).name() != "#c5d9f1"
    assert buttons[0].top() >= 25  # below the caption band


def _emf_red_rectangle() -> bytes:
    import struct

    records = [
        (39, struct.pack("<IIII", 1, 0, 0x0000FF, 0)),  # EMR_CREATEBRUSHINDIRECT, red
        (37, struct.pack("<I", 1)),  # EMR_SELECTOBJECT
        (43, struct.pack("<iiii", 0, 0, 200, 100)),  # EMR_RECTANGLE
    ]
    blobs = [struct.pack("<II", t, 8 + len(p)) + p for t, p in records]
    eof = struct.pack("<IIIII", 14, 20, 0, 0, 20)
    n_bytes = 88 + sum(len(b) for b in blobs) + len(eof)
    header = (
        struct.pack("<II", 1, 88)
        + struct.pack("<iiii", 0, 0, 200, 100)
        + struct.pack("<iiii", 0, 0, 2000, 1000)
        + struct.pack("<IIII", 0x464D4520, 0x00010000, n_bytes, len(blobs) + 2)
        + struct.pack("<HHIII", 8, 0, 0, 0, 0)
        + struct.pack("<iiii", 1000, 1000, 100, 100)
    )
    return header + b"".join(blobs) + eof


def test_emf_picture_is_drawn_not_left_blank(qapp) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter

    from atboffice.modules.spreadsheet.views.object_painting import paint_image

    img = QImage(200, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    obj = FloatingObject(kind="image", image_data=_emf_red_rectangle())
    paint_image(painter, obj, QRect(0, 0, 200, 100))
    painter.end()
    assert QColor(img.pixel(100, 50)).name() == "#ff0000"


def test_emf_picture_keeps_its_type_on_read_and_save() -> None:
    pic = (
        '<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="2" name="Clip"/><xdr:cNvPicPr/></xdr:nvPicPr>'
        '<xdr:blipFill><a:blip r:embed="rIdI"/><a:stretch><a:fillRect/></a:stretch>'
        '</xdr:blipFill><xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        "</xdr:spPr></xdr:pic>"
    )
    extra = {
        "xl/media/image1.emf": _emf_red_rectangle(),
        "xl/drawings/_rels/drawing1.xml.rels": _rels(
            [("rIdI", f"{_REL}/image", "../media/image1.emf")]
        ),
    }
    wb = read_xlsx(_package([_anchor(pic)], extra))
    (obj,) = wb.sheets[0].drawings
    assert obj.kind == "image"
    assert obj.image_mime == "image/x-emf"
    # edited drawings are written again; the picture keeps its .emf part name
    obj.name = "Clip 2"
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        media = [n for n in z.namelist() if n.startswith("xl/media/")]
    assert media and all(n.endswith(".emf") for n in media)


def test_page_layout_puts_blank_paper_beside_the_printed_page(qtbot) -> None:
    from pathlib import Path

    from atboffice.modules.spreadsheet.view import SpreadsheetView

    path = Path(__file__).parent / "docs" / "excel" / "xlsx" / "poi__45540_form_Header.xlsx"
    view = SpreadsheetView(workbook=read_xlsx(path))
    qtbot.addWidget(view)
    view.resize(1400, 700)
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    assert grid.view_mode == "page_layout"
    sx, sy = grid.horizontalScrollBar().value(), grid.verticalScrollBar().value()
    (page, _n, _py, _px), *_rest = grid._page_layout_pages(sx, sy)
    img = grid.grab().toImage()
    dpr = img.devicePixelRatio() or 1.0
    z = grid.zoom
    # the top margin right of the printed page is paper, not the grey desk: dimmed, as
    # there is nothing to print on it (#903)
    x, y = page.right() + 60, page.top() + 30
    colour = img.pixelColor(int(x * z * dpr), int(y * z * dpr))
    assert colour.name() == "#e6e6e6"


# -- #653 X-05 / X-08 / X-09: data bars, rotated text, line breaks ------------------------


def test_referenced_line_break_shows_as_one_word_when_not_wrapped() -> None:
    from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

    # tdf169326: =A1 where A1 holds "Hello\nWorld" shows HelloWorld, not "Hello World"
    assert GridViewport._normalize_unwrapped_text("Hello\nWorld", False) == "HelloWorld"
    assert GridViewport._normalize_unwrapped_text("Hello\r\nWorld", False) == "HelloWorld"
    assert GridViewport._normalize_unwrapped_text("Hello\nWorld", True) == "Hello\nWorld"


def _data_bar_rule(path: str):
    from pathlib import Path

    full = Path(__file__).parent / "docs" / "excel" / "xlsx" / path
    sheet = read_xlsx(full).sheets[0]
    for cf in sheet.conditional_formats:
        for rule in cf.rules:
            if rule.data_bar is not None:
                return sheet, rule.data_bar
    raise AssertionError("no data bar")


def test_excel_2007_data_bar_has_no_border() -> None:
    from atboffice.modules.spreadsheet.models import conditional_format as cfmod

    sheet, bar = _data_bar_rule("openxml-sdk__NoExtDataB1.xlsx")
    assert bar.border is False and bar.gradient is True
    # the bar still grows with the value between 10% and 90% of the cell
    low = cfmod.evaluate_cf_for_cell(sheet, 1, 0).data_bar["frac"]
    high = cfmod.evaluate_cf_for_cell(sheet, 185, 0).data_bar["frac"]
    assert low == pytest.approx(0.1) and high > 0.85


def test_excel_2010_data_bar_options_round_trip() -> None:
    from atboffice.modules.spreadsheet.models.conditional_format import (
        CFVO,
        CFRule,
        ConditionalFormat,
        DataBarRule,
    )

    sheet = SheetDataModel()
    for r in range(5):
        sheet.ensure_cell(r, 0).value = r + 1
    bar = DataBarRule(
        cfvos=[CFVO(type="min"), CFVO(type="max")],
        border=True,
        gradient=False,
        min_len=0.0,
        max_len=1.0,
    )
    sheet.add_conditional_format(
        ConditionalFormat(
            sqref="A1:A5",
            ranges=[(0, 0, 4, 0)],
            rules=[CFRule(type="dataBar", priority=1, data_bar=bar)],
        )
    )
    buf = io.BytesIO()
    write_xlsx(WorkbookModel(sheets=[sheet]), buf)
    xml = zipfile.ZipFile(io.BytesIO(buf.getvalue())).read("xl/worksheets/sheet1.xml").decode()
    assert "<x14:id>" in xml and 'border="1"' in xml and 'gradient="0"' in xml
    back = read_xlsx(buf.getvalue()).sheets[0].conditional_formats[0].rules[0].data_bar
    assert (back.border, back.gradient, back.min_len, back.max_len) == (True, False, 0.0, 1.0)


def _dark_rows(img, x0: int, x1: int) -> list[int]:
    return [
        y
        for y in range(img.height())
        if any(QColor(img.pixel(x, y)).lightness() < 100 for x in range(x0, x1))
    ]


def test_rotated_text_turns_up_and_stacks(qapp) -> None:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter

    from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport

    fm = QFontMetrics(QFont("Arial", 10))
    heights = {}
    for rotation in (0, 90, 255):
        img = QImage(60, 160, QImage.Format.Format_ARGB32)
        img.fill(QColor(255, 255, 255))
        painter = QPainter(img)
        painter.setFont(QFont("Arial", 10))
        painter.setPen(QColor(0, 0, 0))
        GridViewport._paint_rotated_text(
            painter, "Vertical", QRectF(2, 2, 56, 156), rotation, "center", "bottom", fm
        )
        painter.end()
        dark = _dark_rows(img, 0, 60)
        heights[rotation] = dark[-1] - dark[0] if dark else 0
    assert heights[0] < fm.height()
    assert heights[90] > fm.horizontalAdvance("Vertical") * 0.8
    assert heights[255] > fm.height() * 6  # eight characters one under the other


def test_cell_with_text_rotation_is_drawn_rotated(make_view, qtbot) -> None:
    sheet = SheetDataModel()
    cell = sheet.ensure_cell(0, 1)
    cell.value = "Vertical"
    cell.text_rotation = 255
    sheet.geometry.set_row_height(0, 140)
    view = make_view(WorkbookModel(sheets=[sheet]))
    view.show()
    qtbot.waitExposed(view)
    grid = view.grid
    rect = grid.cell_rect(0, 1)
    img = grid.grab().toImage()
    dpr = img.devicePixelRatio() or 1.0
    z = grid.zoom
    dark = [
        y
        for y in range(rect.top() + 2, rect.bottom() - 1)
        if any(
            QColor(img.pixel(int(x * z * dpr), int(y * z * dpr))).lightness() < 100
            for x in range(rect.left() + 2, rect.right() - 2)
        )
    ]
    assert dark and dark[-1] - dark[0] > 80


# -- #739 X-01: ActiveX controls --------------------------------------------------------

_AX_NS = "http://schemas.microsoft.com/office/2006/activeX"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_AX_CONTROLS = [
    # name, class id, binary caption (None: no binary stream)
    ("CheckBox1", "{8BD21D40-EC42-11CE-9E0D-00AA006002F3}", b"CheckBox1\x00t\x00Sheet1ox"),
    ("OptionButton1", "{8BD21D50-EC42-11CE-9E0D-00AA006002F3}", b"OptionButton1\x00\x00\x00"),
    ("Label1", "{978C9E23-D4B0-11CE-BF2D-00AA003F40D0}", b"Label1i\x00"),
    ("ToggleButton1", "{8BD21D60-EC42-11CE-9E0D-00AA006002F3}", b"ToggleButton1\x00\x00\x00"),
    ("ListBox1", "{8BD21D20-EC42-11CE-9E0D-00AA006002F3}", None),
    ("ComboBox1", "{8BD21D30-EC42-11CE-9E0D-00AA006002F3}", None),
    ("ScrollBar1", "{DFD181E0-5E2F-11CE-A449-00AA004A803D}", None),
    ("Frame1", "{6E182020-F460-11CE-9BCD-00AA00608E01}", b"Frame1\x00\x00"),
    ("Slider1", "{F08DF954-8592-11D1-B16A-00C0F0283628}", None),
]


def _activex_package() -> tuple[zipfile.ZipFile, str]:
    """A sheet whose VML holds only picture placeholders for ActiveX controls."""
    files: dict[str, bytes | str] = {}
    shapes, controls, rels = [], [], []
    for i, (name, clsid, caption) in enumerate(_AX_CONTROLS, start=1):
        spid = 1024 + i
        shapes.append(
            f'<v:shape id="{name}" o:spid="_x0000_s{spid}" type="#_x0000_t201">'
            f'<x:ClientData ObjectType="Pict"><x:Anchor>{i}, 0, 1, 0, {i + 1}, 0, 4, 0'
            "</x:Anchor><x:CF>Pict</x:CF></x:ClientData></v:shape>"
        )
        controls.append(f'<control shapeId="{spid}" r:id="rIdC{i}" name="{name}"/>')
        rels.append(
            f'<Relationship Id="rIdC{i}" Type="{_R_NS}/control" '
            f'Target="../activeX/activeX{i}.xml"/>'
        )
        persist = ' ax:persistence="persistStreamInit" r:id="rId1"' if caption else ""
        files[f"xl/activeX/activeX{i}.xml"] = (
            f'<ax:ocx xmlns:ax="{_AX_NS}" xmlns:r="{_R_NS}" ax:classid="{clsid}"{persist}/>'
        )
        if caption:
            files[f"xl/activeX/_rels/activeX{i}.xml.rels"] = (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                'relationships"><Relationship Id="rId1" Type="http://schemas.microsoft.com/'
                f'office/2006/relationships/activeXControlBinary" Target="activeX{i}.bin"/>'
                "</Relationships>"
            )
            # class id, a few header bytes, the caption, then the font
            files[f"xl/activeX/activeX{i}.bin"] = (
                bytes(16) + b"\x00\x02\x20\x00(\x00\x00\x00" + caption + b"\x00\x02Calibri\x00"
            )
    rels.append(
        f'<Relationship Id="rIdV" Type="{_R_NS}/vmlDrawing" Target="../drawings/vmlDrawing1.vml"/>'
    )
    files["xl/drawings/vmlDrawing1.vml"] = (
        '<xml xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" '
        'xmlns:x="urn:schemas-microsoft-com:office:excel">' + "".join(shapes) + "</xml>"
    )
    files["xl/worksheets/_rels/sheet1.xml.rels"] = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    )
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="{_R_NS}"><sheetData/><legacyDrawing r:id="rIdV"/>'
        f"<controls>{''.join(controls)}</controls></worksheet>"
    )
    files["xl/worksheets/sheet1.xml"] = sheet
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buf.getvalue())), sheet


def test_activex_controls_are_read_with_kinds_and_captions() -> None:
    from atboffice.modules.spreadsheet.io.xlsx_form_controls import parse_form_controls
    from atboffice.vfs import etree as ET

    zf, sheet = _activex_package()
    controls = parse_form_controls(zf, "xl/worksheets/sheet1.xml", ET.fromstring(sheet))
    got = {c.name: (c.kind, c.text) for c in controls}
    assert got == {
        "CheckBox1": ("formCheckbox", "CheckBox1"),
        "OptionButton1": ("formRadio", "OptionButton1"),
        "Label1": ("formLabel", "Label1"),
        "ToggleButton1": ("formToggle", "ToggleButton1"),
        "ListBox1": ("formListBox", ""),
        "ComboBox1": ("formComboBox", ""),
        "ScrollBar1": ("formScrollBar", ""),
        "Frame1": ("formGroup", "Frame1"),
        "Slider1": ("formSlider", ""),
    }


@pytest.mark.parametrize(
    "kind",
    [
        "formToggle",
        "formListBox",
        "formComboBox",
        "formScrollBar",
        "formSpin",
        "formSlider",
        "formImage",
    ],
)
def test_activex_control_kinds_are_painted(qtbot, kind) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter

    from atboffice.modules.spreadsheet.views.object_painting import paint_form_control

    img = QImage(120, 80, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    obj = FloatingObject(id=1, name="c", kind=kind, text="Go")
    painter = QPainter(img)
    paint_form_control(painter, obj, QRect(10, 10, 100, 60))
    painter.end()
    inked = sum(
        1
        for x in range(0, 120, 2)
        for y in range(0, 80, 2)
        if img.pixelColor(x, y) != QColor(255, 255, 255)
    )
    assert inked > 20, f"{kind} drew nothing"
