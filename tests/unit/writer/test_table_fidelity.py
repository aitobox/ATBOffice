# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Quire table width (pct), alignment (jc), padding, and rich cell painting (#481)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import lxml.etree as ET
import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io import read_docx, write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import layout_table
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
)
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    CellProperties,
    ParagraphProperties,
    RowProperties,
    RunProperties,
    ShadingProperties,
    TableProperties,
)
from atboffice.modules.writer.models.styles import Style
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"


def _build_minimal_docx(tmp_path: Path, body_xml: str, styles_xml: str = "") -> Path:
    """Create a minimal valid .docx archive with custom body (and optional styles) XML."""
    out = tmp_path / "sample.docx"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        + (
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            if styles_xml
            else ""
        )
        + "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + (
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            if styles_xml
            else ""
        )
        + "</Relationships>"
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>{body_xml}</w:body></w:document>'
    )
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/document.xml", doc_xml)
        if styles_xml:
            zf.writestr("word/styles.xml", styles_xml)
    return out


def test_tblw_pct_parse_layout_and_roundtrip(tmp_path: Path) -> None:
    """w:tblW w:type='pct' stores raw fiftieths-of-percent, layouts accurately, and round-trips."""
    body_xml = (
        "<w:tbl>"
        "  <w:tblPr>"
        '    <w:tblW w:w="5000" w:type="pct"/>'
        '    <w:jc w:val="center"/>'
        "  </w:tblPr>"
        '  <w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid>'
        "  <w:tr>"
        "    <w:tc>"
        '      <w:tcPr><w:tcW w:w="2500" w:type="pct"/></w:tcPr>'
        "      <w:p><w:r><w:t>Left</w:t></w:r></w:p>"
        "    </w:tc>"
        "    <w:tc>"
        '      <w:tcPr><w:tcW w:w="50%" w:type="pct"/></w:tcPr>'
        "      <w:p><w:r><w:t>Right</w:t></w:r></w:p>"
        "    </w:tc>"
        "  </w:tr>"
        "</w:tbl>"
    )
    src = _build_minimal_docx(tmp_path, body_xml)
    doc = read_docx(src)
    tbl = next(b for b in doc.main.blocks if isinstance(b, Table))

    assert tbl.tbl_pr.w_type == "pct"
    assert tbl.tbl_pr.w == pytest.approx(5000.0)
    assert tbl.rows[0].cells[0].tc_pr.w_type == "pct"
    assert tbl.rows[0].cells[0].tc_pr.w == pytest.approx(2500.0)
    assert tbl.rows[0].cells[1].tc_pr.w == pytest.approx(2500.0)

    # 5000 fiftieths of a percent == 100% of container width (NOT 5%).
    tl = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl.width == pytest.approx(400.0, abs=0.2)

    # 50% width table (2500) resolves to 200pt.
    tbl.tbl_pr.w = 2500.0
    tl_half = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_half.width == pytest.approx(200.0, abs=0.2)
    assert tl_half.x == pytest.approx(100.0, abs=0.2)

    # Round-trip save must preserve raw pct values (not multiplied by 20).
    tbl.tbl_pr.w = 5000.0
    dst = tmp_path / "roundtrip.docx"
    write_docx(doc, dst)
    with zipfile.ZipFile(dst) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    tbl_w = root.find(".//w:tbl/w:tblPr/w:tblW", {"w": _W_NS})
    assert tbl_w is not None
    assert tbl_w.get(f"{_W}type") == "pct"
    assert tbl_w.get(f"{_W}w") == "5000"

    tc_w = root.find(".//w:tc/w:tcPr/w:tcW", {"w": _W_NS})
    assert tc_w is not None
    assert tc_w.get(f"{_W}type") == "pct"
    assert tc_w.get(f"{_W}w") == "2500"

    doc2 = read_docx(dst)
    tbl2 = next(b for b in doc2.main.blocks if isinstance(b, Table))
    assert tbl2.tbl_pr.w_type == "pct"
    assert tbl2.tbl_pr.w == pytest.approx(5000.0)


def test_table_alignment_center_right_and_overhang() -> None:
    """tblPr/jc centers and right-aligns tables, overhanging margins when wider than container."""
    doc = Document()
    tbl = Table(
        grid=[100.0, 100.0],
        tbl_pr=TableProperties(jc="center", jc_explicit=True, layout="fixed"),
        rows=[
            Row(
                cells=[
                    Cell(blocks=[Paragraph(runs=[TextItem("A")])]),
                    Cell(blocks=[Paragraph(runs=[TextItem("B")])]),
                ]
            )
        ],
    )

    # Narrower than container (200pt in 400pt): centered at x=100pt.
    tl_center = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_center.width == pytest.approx(200.0)
    assert tl_center.x == pytest.approx(100.0)

    # Right-aligned narrower table (200pt in 400pt): flush right at x=200pt.
    tbl.tbl_pr.jc = "right"
    tl_right = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_right.x == pytest.approx(200.0)

    # OOXML "end" alias behaves like "right".
    tbl.tbl_pr.jc = "end"
    tl_end = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_end.x == pytest.approx(200.0)

    # Wider than container (440pt in 400pt): center overhangs both margins evenly (-20pt).
    tbl.grid = [220.0, 220.0]
    tbl.tbl_pr.jc = "center"
    tl_over_center = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_over_center.width == pytest.approx(440.0)
    assert tl_over_center.x == pytest.approx(-20.0)

    # Wider than container: right overhangs left margin (-40pt).
    tbl.tbl_pr.jc = "right"
    tl_over_right = layout_table(tbl, container_width=400.0, doc=doc)
    assert tl_over_right.width == pytest.approx(440.0)
    assert tl_over_right.x == pytest.approx(-40.0)

    # Style-inherited jc="center" can be overridden by explicit direct jc="left".
    doc.styles["CenteredTable"] = Style(
        id="CenteredTable",
        name="CenteredTable",
        style_type="table",
        tbl_pr={"jc": "center"},
    )
    tbl_st = Table(
        grid=[100.0],
        tbl_pr=TableProperties(style="CenteredTable", layout="fixed"),
        rows=[Row(cells=[Cell(blocks=[Paragraph(runs=[TextItem("S")])])])],
    )
    assert layout_table(tbl_st, container_width=300.0, doc=doc).x == pytest.approx(100.0)
    tbl_st.tbl_pr.jc = "left"
    tbl_st.tbl_pr.jc_explicit = True
    assert layout_table(tbl_st, container_width=300.0, doc=doc).x == pytest.approx(0.0)


def test_tcmar_start_end_aliases_parsed(tmp_path: Path) -> None:
    """w:tcMar supports OOXML start/end aliases alongside left/right."""
    body_xml = (
        "<w:tbl>"
        '  <w:tblGrid><w:gridCol w:w="3000"/></w:tblGrid>'
        "  <w:tr><w:tc>"
        "    <w:tcPr><w:tcMar>"
        '      <w:top w:w="60" w:type="dxa"/>'
        '      <w:start w:w="200" w:type="dxa"/>'
        '      <w:bottom w:w="80" w:type="dxa"/>'
        '      <w:end w:w="240" w:type="dxa"/>'
        "    </w:tcMar></w:tcPr>"
        "    <w:p><w:r><w:t>Padded</w:t></w:r></w:p>"
        "  </w:tc></w:tr>"
        "</w:tbl>"
    )
    doc = read_docx(_build_minimal_docx(tmp_path, body_xml))
    tbl = next(b for b in doc.main.blocks if isinstance(b, Table))
    tl = layout_table(tbl, container_width=300.0, doc=doc)
    cl = tl.rows[0].cells[0]
    assert cl.mar_t == pytest.approx(3.0)
    assert cl.mar_b == pytest.approx(4.0)
    assert cl.mar_l == pytest.approx(10.0)
    assert cl.mar_r == pytest.approx(12.0)


def test_cell_rich_text_painting_colors_highlight_dark_bg_and_borders(qapp) -> None:
    """Cell painting honors run color, highlight, decorations, dark cell auto-white, and borders."""
    doc = Document()
    doc.main.blocks.clear()

    # Cell 0: red underlined text with yellow highlight + red right border
    p0 = Paragraph(
        runs=[
            TextItem(
                "RED TEXT",
                r_pr=RunProperties(
                    sz=16.0,
                    b=True,
                    color="#FF0000",
                    u="single",
                    strike=True,
                    highlight="yellow",
                ),
            )
        ],
        p_pr=ParagraphProperties(jc="center"),
    )
    # Cell 1: dark navy fill with auto-colored text (should resolve to white)
    p1 = Paragraph(runs=[TextItem("WHITE", r_pr=RunProperties(sz=16.0, b=True))])

    border_blue = BorderProperties(val="single", sz=2.0, color="#0000FF")
    tbl = Table(
        grid=[180.0, 180.0],
        tbl_pr=TableProperties(
            jc="center",
            jc_explicit=True,
            cell_mar={"t": 6.0, "b": 6.0, "l": 10.0, "r": 10.0},
            cell_mar_explicit=True,
            borders={
                "top": border_blue,
                "bottom": border_blue,
                "left": border_blue,
                "right": border_blue,
                "insideV": border_blue,
            },
        ),
        rows=[
            Row(
                tr_pr=RowProperties(h=44.0, h_rule="atLeast"),
                cells=[
                    Cell(blocks=[p0]),
                    Cell(
                        blocks=[p1],
                        tc_pr=CellProperties(shd=ShadingProperties(val="clear", fill="#102040")),
                    ),
                ],
            )
        ],
    )
    tbl.tbl_pr.layout = "fixed"
    doc.main.blocks.append(tbl)

    res = paginate_document(doc)
    page = res.pages[0]

    # Verify dark cell background turned auto-colored text white in layout portions.
    tl = next(
        f.table_layout
        for reg in page.regions
        for col in reg.columns
        for f in col.fragments
        if f.table_layout is not None
    )
    c1_portions = tl.rows[0].cells[1].paragraphs_layout[0].lines[0].portions
    assert any(getattr(po, "color", "").upper() == "#FFFFFF" for po in c1_portions if po.text)

    # Render page onto an offscreen image and verify rich colors + unclipped center border.
    canvas = WriterCanvasView(doc)
    img = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    try:
        canvas.render_page_to_painter(painter, page)
    finally:
        painter.end()

    # Scan the rendered table region for red text, yellow highlight, dark navy fill,
    # white text on navy, and blue border pixels.
    has_red = False
    has_yellow = False
    has_navy = False
    has_blue_border = False
    has_white_in_c1 = False

    frag = next(
        f
        for reg in page.regions
        for col in reg.columns
        for f in col.fragments
        if f.table_layout is not None
    )
    tbl_left = int(page.body_left + tl.x)
    tbl_top = int(page.body_top + frag.top)
    tbl_right = int(tbl_left + tl.width)
    tbl_bottom = int(tbl_top + tl.height)
    mid_x = int(tbl_left + 180)

    for y in range(max(0, tbl_top - 2), min(img.height(), tbl_bottom + 2)):
        for x in range(max(0, tbl_left - 2), min(img.width(), tbl_right + 2)):
            c = img.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            if r > 180 and g < 80 and b < 80:
                has_red = True
            if r > 220 and g > 220 and b < 80:
                has_yellow = True
            if r < 40 and g < 55 and 50 <= b <= 90:
                has_navy = True
            if x >= mid_x + 4 and r > 200 and g > 200 and b > 200:
                has_white_in_c1 = True
            if abs(x - mid_x) <= 2 and r < 50 and g < 50 and b > 180:
                has_blue_border = True

    assert has_red, "Expected red run text pixels in cell 0"
    assert has_yellow, "Expected yellow highlight pixels in cell 0"
    assert has_navy, "Expected dark navy cell shading pixels in cell 1"
    assert has_white_in_c1, "Expected auto-white text pixels inside dark cell 1"
    assert has_blue_border, "Expected unclipped blue insideV border between cell 0 and cell 1"


# --- #762 W-16: borderless tables, hyphen breaks, relative-size shapes -----------------

_DOCX_DIR = Path(__file__).resolve().parents[2] / "docs" / "word" / "craft"


def _page_ink(tmp_path: Path, body_xml: str, name: str) -> QImage:
    sub = tmp_path / name
    sub.mkdir()
    path = _build_minimal_docx(sub, body_xml)
    canvas = WriterCanvasView(doc=read_docx(path))
    canvas.resize(900, 700)
    image = QImage(900, 700, QImage.Format.Format_ARGB32)
    canvas.render(image)
    return image


def test_borderless_table_draws_no_cell_lines(tmp_path: Path, qapp) -> None:
    """fdo66474: a table with no borders (Normal Table style) shows no grid, as in Word."""
    table = (
        '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="800"/></w:tblGrid>'
        '<w:tr><w:trPr><w:trHeight w:hRule="exact" w:val="793"/></w:trPr>'
        "<w:tc><w:p/></w:tc><w:tc><w:p/></w:tc></w:tr></w:tbl><w:p/>"
    )
    # The caret starts in the first paragraph; in the table it would show the handles (#840).
    with_table = _page_ink(tmp_path, "<w:p/>" + table, "table")
    without = _page_ink(tmp_path, "<w:p/><w:p/><w:p/>", "plain")
    assert with_table == without


def test_hyphenated_word_breaks_after_its_hyphen(qapp) -> None:
    """complex tables.docx: "Turn-Around" wraps as "Turn-" / "Around" in its narrow cell."""
    doc = read_docx(_DOCX_DIR / "openxml-sdk__2a0c3f69d48f__complex tables.docx")
    result = paginate_document(doc)
    found = []
    for region in result.pages[0].regions:
        for col in region.columns:
            for frag in col.fragments:
                if frag.table_layout is None:
                    continue
                for row in frag.table_layout.rows:
                    for cell in row.cells:
                        for pl in cell.paragraphs_layout:
                            texts = ["".join(p.text for p in ln.portions) for ln in pl.lines]
                            if any("Turn" in t for t in texts):
                                found.append(texts)
    assert found == [["Turn-", "Around"]]


def test_relative_height_stretches_a_divider_line() -> None:
    """poi__60316: a line sized to 105% of the margin height spans the page, not its extent."""
    from atboffice.modules.writer.layout.wrap import resolve_float_box
    from atboffice.modules.writer.models.drawing import (
        DrawingObject,
        FloatProperties,
        PositionV,
    )

    item = DrawingObject(width=2.16, height=99.0)
    item.float_pr = FloatProperties(
        pos_v=PositionV(rel="page", align="center"), size_rel_v=("margin", 1.05)
    )
    box = resolve_float_box(item, (612.0, 792.0), (237.6, 36.0, 54.0, 54.0), (237.6, 338.4), 0.0)
    assert box.h == pytest.approx(684.0 * 1.05)
    assert box.y == pytest.approx((792.0 - 684.0 * 1.05) / 2.0, abs=0.01)
    assert box.w == pytest.approx(2.16)
