# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #485: tblStylePr conditional table styles, tblLook, tblShd, gridBefore/After,
diagonal borders (tl2br/tr2bl), and mid-row cross-page splitting."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.table_layout import (
    cell_conds,
    layout_table,
    split_table_for_page,
)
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
    RowProperties,
    RunProperties,
    SectionProperties,
    ShadingProperties,
    TableProperties,
)
from atboffice.modules.writer.models.styles import Style
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _build_minimal_docx(document_xml: str, styles_xml: str | None = None) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as zf:
        ct_styles = (
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            if styles_xml is not None
            else ""
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            f"{ct_styles}</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        rel_styles = (
            '<Relationship Id="rId2" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            if styles_xml is not None
            else ""
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rel_styles}</Relationships>",
        )
        zf.writestr("word/document.xml", document_xml)
        if styles_xml is not None:
            zf.writestr("word/styles.xml", styles_xml)
    return buf.getvalue()


def test_conditional_table_styles_tbl_look_and_precedence() -> None:
    """Resolve firstRow, band1Horz/band2Horz, lastRow, firstCol, corner cells, and tblLook."""
    doc = Document()
    doc.styles["BandedGrid"] = Style(
        id="BandedGrid",
        name="Banded Grid",
        style_type="table",
        based_on="TableNormal",
        builtin=False,
        tbl_pr={
            "shd": ShadingProperties(val="clear", fill="#F8F8F8"),
            "borders": {
                "top": BorderProperties(val="single", sz=1.0, color="000000"),
                "bottom": BorderProperties(val="single", sz=1.0, color="000000"),
                "insideH": BorderProperties(val="single", sz=0.5, color="CCCCCC"),
            },
        },
        cond={
            "firstRow": {
                "r_pr": RunProperties(b=True, color="FFFFFF"),
                "tc_pr": {"shd": ShadingProperties(val="clear", fill="#2F5496")},
            },
            "band1Horz": {
                "tc_pr": {"shd": ShadingProperties(val="clear", fill="#D9E1F2")},
            },
            "band2Horz": {
                "tc_pr": {"shd": ShadingProperties(val="clear", fill="#FFFFFF")},
            },
            "lastRow": {
                "r_pr": RunProperties(b=True),
                "tc_pr": {"shd": ShadingProperties(val="clear", fill="#EDEDED")},
            },
            "nwCell": {
                "tc_pr": {"shd": ShadingProperties(val="clear", fill="#1F3864")},
            },
        },
    )

    rows = [
        Row(cells=[Cell(blocks=[Paragraph(runs=[TextItem(f"R{r}C{c}")])]) for c in range(3)])
        for r in range(4)
    ]
    tbl = Table(
        grid=[80.0, 80.0, 80.0],
        rows=rows,
        tbl_pr=TableProperties(
            style="BandedGrid",
            look={
                "firstRow": True,
                "lastRow": True,
                "firstCol": True,
                "lastCol": False,
                "noHBand": False,
                "noVBand": True,
            },
        ),
    )

    tl = layout_table(tbl, container_width=300.0, doc=doc)
    # Row 0, Col 0 hits nwCell > firstRow
    assert tl.rows[0].cells[0].shd.effective_fill() == "#1F3864"
    # Row 0, Col 1 hits firstRow (bold + dark blue fill)
    assert tl.rows[0].cells[1].shd.effective_fill() == "#2F5496"
    assert tl.rows[0].cells[1].paragraphs_layout[0].lines[0].portions[0].bold is True
    # Row 1 hits band1Horz, Row 2 hits band2Horz, Row 3 hits lastRow
    assert tl.rows[1].cells[1].shd.effective_fill() == "#D9E1F2"
    assert tl.rows[2].cells[1].shd.effective_fill() == "#FFFFFF"
    assert tl.rows[3].cells[1].shd.effective_fill() == "#EDEDED"

    # Toggle noHBand=True and firstRow=False -> falls back to table shading #F8F8F8
    tbl.tbl_pr.look["noHBand"] = True
    tbl.tbl_pr.look["firstRow"] = False
    tl2 = layout_table(tbl, container_width=300.0, doc=doc)
    assert tl2.rows[0].cells[1].shd.effective_fill() == "#F8F8F8"
    assert tl2.rows[1].cells[1].shd.effective_fill() == "#F8F8F8"
    assert tl2.rows[3].cells[1].shd.effective_fill() == "#EDEDED"


def test_cell_conds_respects_multi_row_tblheader_and_band_sizes() -> None:
    """Leading consecutive tblHeader rows all receive firstRow; band sizes group rows."""
    tbl = Table(
        grid=[60.0, 60.0],
        rows=[
            Row(tr_pr=RowProperties(tbl_header=True), cells=[Cell(), Cell()]),
            Row(tr_pr=RowProperties(tbl_header=True), cells=[Cell(), Cell()]),
            Row(cells=[Cell(), Cell()]),
            Row(cells=[Cell(), Cell()]),
            Row(cells=[Cell(), Cell()]),
        ],
    )
    look = {"firstRow": True, "noHBand": False, "noVBand": True}
    assert "firstRow" in cell_conds(tbl, 0, 0, 5, 2, look, row_band=2)
    assert "firstRow" in cell_conds(tbl, 1, 0, 5, 2, look, row_band=2)
    assert "band1Horz" in cell_conds(tbl, 2, 0, 5, 2, look, row_band=2)
    assert "band1Horz" in cell_conds(tbl, 3, 0, 5, 2, look, row_band=2)
    assert "band2Horz" in cell_conds(tbl, 4, 0, 5, 2, look, row_band=2)


def test_docx_roundtrip_tblstylepr_tbllook_tblshd_gridbefore_and_diagonals(tmp_path: Path) -> None:
    """Parse and round-trip tblStylePr, tblLook, tblShd, gridBefore/After, and tl2br/tr2bl."""
    styles_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:styles xmlns:w="{_W_NS}">'
        f'  <w:style w:type="table" w:styleId="CustomBand">'
        f'    <w:name w:val="Custom Band"/>'
        f"    <w:tblPr>"
        f'      <w:tblStyleRowBandSize w:val="2"/>'
        f'      <w:shd w:val="clear" w:color="auto" w:fill="FAFAFA"/>'
        f"    </w:tblPr>"
        f'    <w:tblStylePr w:type="firstRow">'
        f"      <w:rPr><w:b/></w:rPr>"
        f'      <w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="4472C4"/></w:tcPr>'
        f"    </w:tblStylePr>"
        f'    <w:tblStylePr w:type="band1Horz">'
        f'      <w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="E9EDF4"/></w:tcPr>'
        f"    </w:tblStylePr>"
        f"  </w:style>"
        f"</w:styles>"
    )
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        f"  <w:tbl>"
        f"    <w:tblPr>"
        f'      <w:tblStyle w:val="CustomBand"/>'
        f'      <w:shd w:val="clear" w:color="auto" w:fill="FFF2CC"/>'
        f'      <w:tblLayout w:type="fixed"/>'
        f'      <w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" '
        f'w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>'
        f"    </w:tblPr>"
        f"    <w:tblGrid>"
        f'<w:gridCol w:w="1440"/><w:gridCol w:w="1440"/><w:gridCol w:w="1440"/>'
        f"</w:tblGrid>"
        f"    <w:tr>"
        f"      <w:tc>"
        f"        <w:tcPr>"
        f"          <w:tcBorders>"
        f'            <w:tl2br w:val="single" w:sz="8" w:space="0" w:color="FF0000"/>'
        f'            <w:tr2bl w:val="single" w:sz="4" w:space="0" w:color="0000FF"/>'
        f"          </w:tcBorders>"
        f"        </w:tcPr>"
        f"        <w:p><w:r><w:t>Diag</w:t></w:r></w:p>"
        f"      </w:tc>"
        f"      <w:tc><w:p><w:r><w:t>H2</w:t></w:r></w:p></w:tc>"
        f"      <w:tc><w:p><w:r><w:t>H3</w:t></w:r></w:p></w:tc>"
        f"    </w:tr>"
        f"    <w:tr>"
        f'      <w:trPr><w:gridBefore w:val="1"/><w:gridAfter w:val="1"/></w:trPr>'
        f"      <w:tc><w:p><w:r><w:t>Middle</w:t></w:r></w:p></w:tc>"
        f"    </w:tr>"
        f"  </w:tbl>"
        f"</w:body></w:document>"
    )

    in_path = tmp_path / "in.docx"
    out_path = tmp_path / "out.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml, styles_xml))

    doc = read_docx(str(in_path))
    st = doc.styles["CustomBand"]
    assert st.tbl_pr["row_band"] == 2
    assert st.tbl_pr["shd"].effective_fill() == "#FAFAFA"
    assert "firstRow" in st.cond
    assert st.cond["firstRow"]["tc_pr"]["shd"].effective_fill() == "#4472C4"
    assert st.cond["band1Horz"]["tc_pr"]["shd"].effective_fill() == "#E9EDF4"

    tbl = doc.main.blocks[0]
    assert isinstance(tbl, Table)
    assert tbl.tbl_pr.shd.effective_fill() == "#FFF2CC"
    assert tbl.tbl_pr.look["firstRow"] is True
    assert tbl.tbl_pr.look["noVBand"] is True
    assert tbl.tbl_pr.look["noHBand"] is False
    assert tbl.rows[0].cells[0].tc_pr.borders["tl2br"].val == "single"
    assert tbl.rows[0].cells[0].tc_pr.borders["tr2bl"].color == "0000FF"
    assert tbl.rows[1].tr_pr.grid_before == 1
    assert tbl.rows[1].tr_pr.grid_after == 1

    # Layout checks: middle cell sits at col_idx=1 (x=72.0pt) and diagonal borders resolve
    tl = layout_table(tbl, container_width=300.0, doc=doc)
    assert tl.rows[1].cells[0].col_idx == 1
    assert tl.rows[1].cells[0].x == 72.0
    assert "tl2br" in tl.rows[0].cells[0].borders
    assert "tr2bl" in tl.rows[0].cells[0].borders

    # Save & re-read round-trip (force style rewrite by editing a custom style property)
    st.cond["lastRow"] = {"tc_pr": {"shd": ShadingProperties(val="clear", fill="#EEEEEE")}}
    write_docx(doc, str(out_path))
    doc2 = read_docx(str(out_path))
    tbl2 = doc2.main.blocks[0]
    assert isinstance(tbl2, Table)
    assert tbl2.tbl_pr.shd.effective_fill() == "#FFF2CC"
    assert tbl2.tbl_pr.look["firstRow"] is True
    assert tbl2.tbl_pr.look["noVBand"] is True
    assert tbl2.rows[1].tr_pr.grid_before == 1
    assert tbl2.rows[1].tr_pr.grid_after == 1
    assert tbl2.rows[0].cells[0].tc_pr.borders["tl2br"].val == "single"
    assert tbl2.rows[0].cells[0].tc_pr.borders["tr2bl"].val == "single"
    assert doc2.styles["CustomBand"].cond["lastRow"]["tc_pr"]["shd"].effective_fill() == "#EEEEEE"


def test_diagonal_borders_paint_without_error() -> None:
    """Painting cells with tl2br and tr2bl diagonal borders draws red and blue pixels."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=300.0, pg_h=200.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    tbl = Table(
        grid=[100.0],
        rows=[
            Row(
                tr_pr=RowProperties(h=60.0, h_rule="exact"),
                cells=[
                    Cell(
                        tc_pr=CellProperties(
                            borders={
                                "top": BorderProperties(val="single", sz=1.0, color="000000"),
                                "bottom": BorderProperties(val="single", sz=1.0, color="000000"),
                                "left": BorderProperties(val="single", sz=1.0, color="000000"),
                                "right": BorderProperties(val="single", sz=1.0, color="000000"),
                                "tl2br": BorderProperties(val="single", sz=1.5, color="FF0000"),
                                "tr2bl": BorderProperties(val="single", sz=1.5, color="0000FF"),
                            }
                        ),
                        blocks=[Paragraph(runs=[TextItem(" ")])],
                    )
                ],
            )
        ],
    )
    doc.main.blocks = [tbl]
    pages = paginate_document(doc).pages
    page = pages[0]
    canvas = WriterCanvasView(doc)
    img = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    try:
        canvas.render_page_to_painter(painter, page)
    finally:
        painter.end()
    has_red = False
    has_blue = False
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.red() > 200 and c.green() < 60 and c.blue() < 60:
                has_red = True
            if c.blue() > 200 and c.green() < 60 and c.red() < 60:
                has_blue = True
    assert has_red and has_blue


def test_mid_row_cross_page_split_and_cant_split_guard() -> None:
    """A tall row without cantSplit splits across pages; cantSplit keeps it whole."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=360.0, pg_h=160.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    # Body height is 120pt. Build a 1-row table with 12 paragraphs (~180pt tall).
    tall_paras = [Paragraph(runs=[TextItem(f"Line {i}")]) for i in range(12)]
    tbl = Table(
        grid=[150.0, 150.0],
        rows=[
            Row(
                cells=[
                    Cell(blocks=tall_paras),
                    Cell(blocks=[Paragraph(runs=[TextItem("Right side")])]),
                ],
                tr_pr=RowProperties(cant_split=False),
            )
        ],
    )
    doc.main.blocks = [tbl]
    pages = paginate_document(doc).pages
    assert len(pages) >= 2
    # Collect all table row slices across pages: row 0 appears on multiple pages
    row_slices = [
        frag.table_layout
        for p in pages
        for reg in p.regions
        for col in reg.columns
        for frag in col.fragments
        if frag.table_layout is not None
    ]
    assert len(row_slices) >= 2
    assert all(sl.rows[0].row_idx == 0 for sl in row_slices)
    total_lines_col0 = sum(
        sum(len(pl.lines) for pl in sl.rows[0].cells[0].paragraphs_layout) for sl in row_slices
    )
    assert total_lines_col0 == 12

    # Direct split_table_for_page API test with cantSplit=True prevents mid-row splitting
    tbl.rows[0].tr_pr.cant_split = True
    tl = layout_table(tbl, container_width=300.0, doc=doc)
    s1, next_r = split_table_for_page(
        tl, start_row=0, avail_height=70.0, is_first_page=True, is_page_empty=True
    )
    assert s1 is not None
    assert s1.continuation_cell_state is None
    assert next_r is None
