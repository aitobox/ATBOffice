# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #487: VML v:shape/v:line/v:polyline/v:group/watermarks, vertical text,
EMF/WMF metafile rendering, w:w/w:position/w:vanish/w:ruby, and linked textboxes."""

from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    RubyItem,
    Story,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.drawing import (
    LinkedTextBoxChain,
    PictureItem,
    ShapeItem,
)
from atboffice.modules.writer.models.properties import SectionProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.shape_painter import layout_shape_text, paint_shape

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_V_NS = "urn:schemas-microsoft-com:vml"
_O_NS = "urn:schemas-microsoft-com:office:office"


def _build_minimal_docx(document_xml: str) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as zf:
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
            "</Types>",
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
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            "</Relationships>",
        )
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _make_minimal_emf() -> bytes:
    """Build a minimal valid EMF (header + rectangle + EOF) for metafile rasterization tests."""
    # EMR_RECTANGLE (type=43, size=24, rect=10,10,90,90)
    rect_rec = struct.pack("<IIiiii", 43, 24, 10, 10, 90, 90)
    # EMR_EOF (type=14, size=20, nPalEntries=0, offPalEntries=0, sizeLast=20)
    eof_rec = struct.pack("<IIIII", 14, 20, 0, 0, 20)
    hdr_size = 88
    total_bytes = hdr_size + len(rect_rec) + len(eof_rec)
    # 88-byte EMR_HEADER: type, size, bounds(4i), frame(4i), sig, ver, bytes, records,
    # handles(H), reserved(H), nDesc, offDesc, nPal, dev_cx, dev_cy, mm_cx, mm_cy
    header = struct.pack(
        "<IIiiii iiii IIII HH III ii ii",
        1,
        hdr_size,
        0,
        0,
        100,
        100,
        0,
        0,
        2645,
        2645,
        0x464D4520,
        0x00010000,
        total_bytes,
        3,
        1,
        0,
        0,
        0,
        0,
        100,
        100,
        26,
        26,
    )
    return header + rect_rec + eof_rec


def test_vml_shapes_line_polyline_group_watermark_and_vertical_text(tmp_path: Path) -> None:
    """Parse & render VML v:shape (path + watermark), v:line, v:polyline, v:group, eaVert."""
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}" xmlns:v="{_V_NS}" xmlns:o="{_O_NS}"><w:body>'
        f"  <w:p>"
        f"    <w:r><w:pict>"
        f'      <v:line id="L1" from="0pt,0pt" to="100pt,20pt" '
        f'strokecolor="#FF0000" strokeweight="2pt"/>'
        f"    </w:pict></w:r>"
        f"    <w:r><w:pict>"
        f'      <v:polyline id="PL1" points="0pt,0pt 40pt,30pt 80pt,0pt" strokecolor="#0000FF"/>'
        f"    </w:pict></w:r>"
        f"    <w:r><w:pict>"
        f'      <v:shape id="PowerPlusWaterMarkObject1" '
        f'style="position:absolute;width:200pt;height:60pt;rotation:315;z-index:-251658240" '
        f'fillcolor="#C0C0C0">'
        f'        <v:fill opacity=".5"/>'
        f'        <v:textpath string="CONFIDENTIAL" style="font-family:Arial;font-size:36pt"/>'
        f"      </v:shape>"
        f"    </w:pict></w:r>"
        f"    <w:r><w:pict>"
        f'      <v:shape id="VertBox" style="width:40pt;height:120pt" '
        f'coordsize="100,100" path="m0,0 l100,0 l100,100 l0,100 x e" fillcolor="#EEF2FF">'
        f'        <v:textbox style="layout-flow:vertical-ideographic">'
        f"          <w:txbxContent><w:p><w:r><w:t>竖排文本</w:t></w:r></w:p></w:txbxContent>"
        f"        </v:textbox>"
        f"      </v:shape>"
        f"    </w:pict></w:r>"
        f"    <w:r><w:pict>"
        f'      <v:group id="G1" style="width:120pt;height:80pt" '
        f'coordorigin="0,0" coordsize="120,80">'
        f'        <v:rect id="GR1" style="left:0;top:0;width:50;height:40" fillcolor="#00FF00"/>'
        f'        <v:oval id="GO1" style="left:60;top:10;width:40;height:40" fillcolor="#FF00FF"/>'
        f"      </v:group>"
        f"    </w:pict></w:r>"
        f"  </w:p>"
        f"</w:body></w:document>"
    )
    in_path = tmp_path / "vml.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml))
    doc = read_docx(str(in_path))
    p0 = doc.main.blocks[0]
    assert isinstance(p0, Paragraph)
    shapes = [r for r in p0.runs if isinstance(r, ShapeItem)]
    assert len(shapes) == 5

    line_s, poly_s, wm_s, vert_s, grp_s = shapes
    assert line_s.geometry == "line"
    assert line_s.width == 100.0 and line_s.height == 20.0
    assert poly_s.geometry == "custom" and poly_s.custom_path is not None
    assert wm_s.rotation == 315.0
    assert wm_s.float_pr is not None and wm_s.float_pr.behind is True
    assert wm_s.story is not None and plain_text(wm_s.story.blocks[0]) == "CONFIDENTIAL"
    assert vert_s.text_dir == "eaVert"
    assert vert_s.custom_path is not None
    assert len(grp_s.children) == 2
    assert grp_s.children[0].item.geometry == "rect"
    assert grp_s.children[1].item.geometry == "ellipse"

    # Paint all 5 shapes onto an offscreen image without error
    img = QImage(300, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    try:
        for idx, sh in enumerate(shapes):
            paint_shape(painter, sh, QRectF(10 + idx * 40, 20, 60, 60), 1.0, doc=doc)
    finally:
        painter.end()
    non_white = sum(
        1
        for y in range(0, img.height(), 2)
        for x in range(0, img.width(), 2)
        if img.pixel(x, y) != 0xFFFFFFFF
    )
    assert non_white > 10


def test_emf_metafile_fallback_renders_non_null_pixmap() -> None:
    """Embedded EMF bytes decode via atboffice.vfs.metafile into a valid non-null QPixmap."""
    emf_bytes = _make_minimal_emf()
    doc = Document()
    pic = PictureItem(
        width=80.0,
        height=80.0,
        image_part="word/media/image1.emf",
        raw_data={"bytes": emf_bytes},
    )
    doc.main.blocks = [Paragraph(runs=[pic])]
    canvas = WriterCanvasView(doc)
    pm = canvas._resolve_pixmap(pic)
    assert pm is not None
    assert not pm.isNull()
    assert pm.width() > 0 and pm.height() > 0


def test_run_w_scale_position_vanish_and_ruby_roundtrip_and_paint(tmp_path: Path) -> None:
    """Parse, round-trip, lay out, and paint w:w, w:position, w:vanish, and w:ruby."""
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        f"  <w:p>"
        f'    <w:r><w:rPr><w:w w:val="150"/></w:rPr><w:t>Wide</w:t></w:r>'
        f'    <w:r><w:rPr><w:position w:val="8"/></w:rPr><w:t>Raised</w:t></w:r>'
        f"    <w:r><w:rPr><w:vanish/></w:rPr><w:t>Hidden</w:t></w:r>"
        f"    <w:r><w:ruby>"
        f"      <w:rubyPr>"
        f'        <w:rubyAlign w:val="distributeSpace"/>'
        f'        <w:hps w:val="12"/>'
        f"      </w:rubyPr>"
        f"      <w:rt><w:r><w:t>hàn</w:t></w:r></w:rt>"
        f"      <w:rubyBase><w:r><w:t>汉</w:t></w:r></w:rubyBase>"
        f"    </w:ruby></w:r>"
        f"  </w:p>"
        f"</w:body></w:document>"
    )
    in_path = tmp_path / "rpr.docx"
    out_path = tmp_path / "rpr_out.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml))

    doc = read_docx(str(in_path))
    p0 = doc.main.blocks[0]
    assert isinstance(p0, Paragraph)
    wide_r, raised_r, hidden_r, ruby_r = p0.runs
    assert isinstance(wide_r, TextItem) and wide_r.r_pr.w_scale == 150
    assert isinstance(raised_r, TextItem) and raised_r.r_pr.position == 4.0
    assert isinstance(hidden_r, TextItem) and hidden_r.r_pr.vanish is True
    assert isinstance(ruby_r, RubyItem) and ruby_r.base == "汉" and ruby_r.rt == "hàn"

    # Layout checks: vanish omitted, w:w scales width, w:position shifts baseline, ruby adds height
    pl = layout_paragraph(p0, container_width=400.0, doc=doc)
    portions = [po for ln in pl.lines for po in ln.portions]
    texts = [po.text for po in portions]
    assert "Hidden" not in texts
    wide_po = next(po for po in portions if po.text == "Wide")
    raised_po = next(po for po in portions if po.text == "Raised")
    ruby_po = next(po for po in portions if po.ruby_text == "hàn")
    assert wide_po.h_scale == 1.5
    assert raised_po.baseline_shift == 4.0
    assert ruby_po.text == "汉" and ruby_po.ruby_font_size == 6.0

    # Paint onto offscreen image without error
    doc.sect = SectionProperties(pg_w=400.0, pg_h=200.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    page = paginate_document(doc).pages[0]
    canvas = WriterCanvasView(doc)
    img = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    try:
        canvas.render_page_to_painter(painter, page)
    finally:
        painter.end()

    # Round-trip save & reload
    write_docx(doc, str(out_path))
    doc2 = read_docx(str(out_path))
    p0_rt = doc2.main.blocks[0]
    assert isinstance(p0_rt, Paragraph)
    w2, r2, h2, rb2 = p0_rt.runs
    assert w2.r_pr.w_scale == 150
    assert r2.r_pr.position == 4.0
    assert h2.r_pr.vanish is True
    assert isinstance(rb2, RubyItem) and rb2.base == "汉" and rb2.rt == "hàn"


def test_linked_textboxes_wired_into_pagination() -> None:
    """paginate_document flows overflowing linked text box stories across chained ShapeItems."""
    doc = Document()
    src_paras = [Paragraph(runs=[TextItem(f"Linked line {i}")]) for i in range(8)]
    box1 = ShapeItem(
        id=101,
        width=120.0,
        height=45.0,
        story=Story(kind="textbox", blocks=src_paras),
        chain=LinkedTextBoxChain(chain_id="chainA", seq=0),
    )
    box2 = ShapeItem(
        id=102,
        width=120.0,
        height=200.0,
        story=Story(kind="textbox", blocks=[]),
        chain=LinkedTextBoxChain(chain_id="chainA", seq=1),
    )
    doc.main.blocks = [Paragraph(runs=[box1, box2])]

    res = paginate_document(doc)
    assert "chainA" in res.linked_textbox_flows
    flow = res.linked_textbox_flows["chainA"]
    assert len(flow.placed_blocks[101]) > 0
    assert len(flow.placed_blocks[102]) > 0
    assert len(flow.placed_blocks[101]) + len(flow.placed_blocks[102]) >= 8
    # shape_painter picks up the flowed story for box2
    tb2_blocks = layout_shape_text(box2, doc)
    assert len(tb2_blocks) > 0
