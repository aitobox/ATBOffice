# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for layout & visual parity fixes against .vibeoffice."""

from __future__ import annotations

import io
import zipfile

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import (
    PageHeaderFooter,
    layout_hf_story,
    paginate_document,
)
from atboffice.modules.writer.layout.portions import (
    FORBIDDEN_LINE_STARTS,
    PortionType,
    layout_paragraph,
)
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Story,
    TabItem,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.properties import (
    DocGridProperties,
    ParagraphProperties,
    RunProperties,
    SectionProperties,
    SpacingProperties,
    TabStop,
)
from atboffice.modules.writer.views.canvas_view import WriterCanvasView


def _make_docx(parts: dict[str, str | bytes]) -> bytes:
    """Create a minimal in-memory DOCX archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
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
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        for name, data in parts.items():
            zf.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return buf.getvalue()


def test_sect_pr_pg_num_type_restarts_page_number_and_odd_even_hf() -> None:
    """<w:pgNumType w:start='1'/> restarts page numbering and odd/even header selection."""
    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    docx_bytes = _make_docx(
        {
            "word/_rels/document.xml.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rHdrOdd" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
                'Target="header1.xml"/>'
                '<Relationship Id="rHdrEven" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
                'Target="header2.xml"/>'
                "</Relationships>"
            ),
            "word/settings.xml": (
                f'<w:settings xmlns:w="{ns_w}"><w:evenAndOddHeaders w:val="1"/></w:settings>'
            ),
            "word/header1.xml": (
                f'<w:hdr xmlns:w="{ns_w}"><w:p><w:r><w:t>ODD</w:t></w:r></w:p></w:hdr>'
            ),
            "word/header2.xml": (
                f'<w:hdr xmlns:w="{ns_w}"><w:p><w:r><w:t>EVEN</w:t></w:r></w:p></w:hdr>'
            ),
            "word/document.xml": (
                f'<w:document xmlns:w="{ns_w}" xmlns:r="{ns_r}">'
                "<w:body>"
                "<w:p><w:pPr><w:sectPr>"
                '<w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgNumType w:fmt="decimal" w:start="1"/>'
                "</w:sectPr></w:pPr><w:r><w:t>Cover</w:t></w:r></w:p>"
                "<w:p><w:r><w:t>Chapter 1</w:t></w:r></w:p>"
                "<w:sectPr>"
                '<w:headerReference w:type="default" r:id="rHdrOdd"/>'
                '<w:headerReference w:type="even" r:id="rHdrEven"/>'
                '<w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgNumType w:fmt="lowerRoman" w:start="1"/>'
                "</w:sectPr>"
                "</w:body></w:document>"
            ),
        }
    )

    doc = read_docx(io.BytesIO(docx_bytes))
    assert doc.sect.pg_num.start == 1
    assert doc.sect.pg_num.fmt == "lowerRoman"

    pag = paginate_document(doc)
    assert len(pag.pages) == 2
    assert pag.pages[0].page_number == 1
    assert pag.pages[1].page_number == 1
    assert pag.pages[1].page_number_format == "lowerRoman"
    assert pag.pages[1].header is not None
    assert pag.pages[1].header.story is doc.hf["rHdrOdd"]


def test_hf_floating_shape_evaluates_page_field_and_paints(qapp: QApplication) -> None:
    """Floating shapes in headers/footers resolve FloatBox, evaluate PAGE, and paint."""
    doc = Document()
    doc.main.blocks.clear()
    for i in range(60):
        doc.main.blocks.append(Paragraph(runs=[TextItem(f"Line {i}")]))

    static_hdr_shape = ShapeItem(
        id=10,
        name="HdrTitle",
        width=80.0,
        height=12.0,
        float_pr=FloatProperties(
            wrap=WrapMode.BEHIND,
            behind=True,
            pos_h=PositionH(rel="page", offset=60.0),
            pos_v=PositionV(rel="page", offset=30.0),
        ),
        story=Story(
            kind="textbox",
            blocks=[Paragraph(runs=[TextItem("Book Header", r_pr=RunProperties(sz=9.0))])],
        ),
    )
    dynamic_ftr_shape = ShapeItem(
        id=11,
        name="FtrPageNum",
        width=20.0,
        height=12.0,
        float_pr=FloatProperties(
            wrap=WrapMode.BEHIND,
            behind=True,
            pos_h=PositionH(rel="page", offset=300.0),
            pos_v=PositionV(rel="page", offset=740.0),
        ),
        story=Story(
            kind="textbox",
            blocks=[
                Paragraph(
                    runs=[
                        FieldBeginItem(instr=" PAGE "),
                        FieldSeparateItem(),
                        TextItem("#", r_pr=RunProperties(sz=9.0)),
                        FieldEndItem(),
                    ]
                )
            ],
        ),
    )
    doc.hf["rHdr"] = Story(kind="hdr", blocks=[Paragraph(runs=[static_hdr_shape])])
    doc.hf["rFtr"] = Story(kind="ftr", blocks=[Paragraph(runs=[dynamic_ftr_shape])])
    doc.sect.refs = {"hdr": {"default": "rHdr"}, "ftr": {"default": "rFtr"}}
    reindex(doc)

    pag = paginate_document(doc)
    assert len(pag.pages) >= 2

    # Static header shape is laid out & cached with identical float box on both pages
    assert pag.pages[0].header is not None and len(pag.pages[0].header.float_boxes) == 1
    assert pag.pages[1].header is not None and len(pag.pages[1].header.float_boxes) == 1
    assert pag.pages[0].header.float_boxes[0].x == 60.0
    assert pag.pages[0].header.float_boxes[0].y == 30.0

    # Dynamic footer shape evaluates PAGE per page without sharing stale cache
    ftr0 = pag.pages[0].footer
    ftr1 = pag.pages[1].footer
    assert ftr0 is not None and len(ftr0.float_boxes) == 1
    assert ftr1 is not None and len(ftr1.float_boxes) == 1
    txt0 = "".join(
        r.text for r in ftr0.float_boxes[0].item.story.blocks[0].runs if isinstance(r, TextItem)
    )
    txt1 = "".join(
        r.text for r in ftr1.float_boxes[0].item.story.blocks[0].runs if isinstance(r, TextItem)
    )
    assert txt0 == "1"
    assert txt1 == "2"

    # Painting header/footer renders non-white pixels in the header & footer shape boxes
    cv = WriterCanvasView(doc=doc)
    img = QImage(900, 1100, QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    page_rect = QRectF(0.0, 0.0, cv.pt_to_px(pag.pages[0].width), cv.pt_to_px(pag.pages[0].height))
    cv._paint_header_footer(painter, page_rect, pag.pages[0], pag.pages[0].header, True)
    cv._paint_header_footer(painter, page_rect, pag.pages[0], pag.pages[0].footer, False)
    painter.end()

    def _has_ink(rect_pt: tuple[float, float, float, float]) -> bool:
        x0 = int(cv.pt_to_px(rect_pt[0]))
        y0 = int(cv.pt_to_px(rect_pt[1]))
        x1 = int(cv.pt_to_px(rect_pt[0] + rect_pt[2])) + 5
        y1 = int(cv.pt_to_px(rect_pt[1] + rect_pt[3])) + 5
        return any(img.pixel(x, y) != 0xFFFFFFFF for x in range(x0, x1) for y in range(y0, y1))

    assert _has_ink((60.0, 30.0, 80.0, 12.0))
    assert _has_ink((300.0, 740.0, 20.0, 12.0))


def test_cjk_justification_distributes_slack_across_cjk_gaps(qapp: QApplication) -> None:
    """Justified CJK lines with a single ASCII space must not dump all slack into that space."""
    doc = Document()
    sect = SectionProperties(doc_grid=DocGridProperties(type="none"))
    # Line 1 has 22 CJK chars + 1 ASCII space (~202.5pt) on a 240pt container,
    # followed by text that wraps to Line 2 so Line 1 is justified.
    text = "自年初至今公开的各年度实盘在极少 交易永远满仓情况下收益率分别为很多很多"
    p = Paragraph(
        p_pr=ParagraphProperties(jc="both"),
        runs=[TextItem(text=text, r_pr=RunProperties(font="宋体", sz=9.0))],
    )
    pl = layout_paragraph(p, container_width=240.0, section_props=sect, doc=doc)
    assert len(pl.lines) >= 2
    ln0 = pl.lines[0]
    assert ln0.extra_space_per_cjk_gap > 0.0
    blanks = [po for po in ln0.portions if po.type is PortionType.BLANK]
    assert len(blanks) == 1
    # Before fix, single blank absorbed all ~37pt slack; with CJK gap distribution, it is < 8pt.
    assert blanks[0].width < 8.0


def test_kinsoku_prevents_leading_comma_after_micro_compression_and_blank() -> None:
    """Comma after compressed line or trailing space must not start the next line."""
    doc = Document()
    sect = SectionProperties(doc_grid=DocGridProperties(type="none"))
    # Test around 180pt width with spaces triggering micro-compression and trailing blanks
    for text in (
        "自年初 公开 的各年度实盘 收益率，唐书房发布的文章",
        "自年初公开的各年度实盘收益率 ，唐书房发布的文章",
        "测试中文段落结尾连续标点符号，”。后面继续文字内容测试",
    ):
        p = Paragraph(
            p_pr=ParagraphProperties(jc="both"),
            runs=[TextItem(text=text, r_pr=RunProperties(font="宋体", sz=9.0))],
        )
        for width in (140.0, 144.0, 148.0, 152.0, 156.0, 160.0):
            pl = layout_paragraph(p, container_width=width, section_props=sect, doc=doc)
            for ln in pl.lines[1:]:
                first_txt = next(
                    (po.text for po in ln.portions if po.type is PortionType.TEXT and po.text),
                    "",
                )
                if first_txt:
                    assert first_txt[0] not in FORBIDDEN_LINE_STARTS


def test_exact_line_spacing_centers_baseline_vertically() -> None:
    """line_rule='exact' applies half-leading so glyphs are vertically centered in line height."""
    doc = Document()
    sect = SectionProperties(doc_grid=DocGridProperties(type="none"))
    p = Paragraph(
        p_pr=ParagraphProperties(sp=SpacingProperties(line=21.1, line_rule="exact")),
        runs=[TextItem(text="测试垂直居中", r_pr=RunProperties(font="宋体", sz=9.0))],
    )
    pl = layout_paragraph(p, container_width=300.0, section_props=sect, doc=doc)
    ln = pl.lines[0]
    assert ln.height == 21.1
    expected_half_leading = (21.1 - (ln.ascent + ln.descent)) / 2.0
    assert abs(ln.baseline - (ln.ascent + expected_half_leading)) < 1e-3
    assert ln.baseline > ln.ascent


def test_right_aligned_tab_stop_renders_at_exact_target_right_edge(qapp: QApplication) -> None:
    """Visual painting of right-aligned tab stops uses Qt advances so page numbers align."""
    doc = Document()
    doc.main.blocks.clear()
    tab = TabStop(pos=300.0, align="right", leader="dot")
    p1 = Paragraph(
        p_pr=ParagraphProperties(tabs=[tab]),
        runs=[
            TextItem("第一章 短标题", r_pr=RunProperties(font="宋体", sz=12.0)),
            TabItem(),
            TextItem("1", r_pr=RunProperties(font="Times New Roman", sz=10.0)),
        ],
    )
    p2 = Paragraph(
        p_pr=ParagraphProperties(tabs=[tab]),
        runs=[
            TextItem("第二章 很长很长的章节标题测试", r_pr=RunProperties(font="宋体", sz=12.0)),
            TabItem(),
            TextItem("231", r_pr=RunProperties(font="Times New Roman", sz=10.0)),
        ],
    )
    doc.main.blocks.extend([p1, p2])
    reindex(doc)
    cv = WriterCanvasView(doc=doc)
    pag = cv.pagination
    pg = pag.pages[0]

    drawn_positions: list[tuple[str, float]] = []
    orig_draw_text = QPainter.drawText

    def spy_draw_text(self_painter: QPainter, *args: object) -> None:
        if len(args) == 2 and isinstance(args[0], QPointF) and isinstance(args[1], str):
            drawn_positions.append((args[1], args[0].x()))
        return orig_draw_text(self_painter, *args)

    img = QImage(900, 400, QImage.Format.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    painter = QPainter(img)
    page_rect = QRectF(0.0, 0.0, cv.pt_to_px(pg.width), cv.pt_to_px(pg.height))
    orig = QPainter.drawText
    QPainter.drawText = spy_draw_text  # type: ignore[method-assign]
    try:
        cv._paint_page_content(painter, page_rect, pg)
    finally:
        QPainter.drawText = orig  # type: ignore[method-assign]
        painter.end()

    # Check right edge of "1" and "231" align at body_left + tab.pos
    x_1 = next(x for txt, x in drawn_positions if txt == "1")
    x_231 = next(x for txt, x in drawn_positions if txt == "231")
    _f, fm_num = cv._get_font_and_metrics("Times New Roman", 10.0, False, False)
    right_1 = x_1 + fm_num.horizontalAdvance("1")
    right_231 = x_231 + fm_num.horizontalAdvance("231")
    target_px = cv.pt_to_px(pg.body_left + 300.0)
    assert abs(right_1 - target_px) < 1.0
    assert abs(right_231 - target_px) < 1.0


def test_layout_hf_story_standalone_with_float() -> None:
    """layout_hf_story resolves floating items even when called directly."""
    doc = Document()
    shp = ShapeItem(
        id=99,
        width=50.0,
        height=10.0,
        float_pr=FloatProperties(
            wrap=WrapMode.BEHIND,
            pos_h=PositionH(rel="page", offset=100.0),
            pos_v=PositionV(rel="page", offset=20.0),
        ),
        story=Story(kind="textbox", blocks=[Paragraph(runs=[TextItem("PAGE")])]),
    )
    st = Story(kind="hdr", blocks=[Paragraph(runs=[shp])])
    hf: PageHeaderFooter = layout_hf_story(
        doc,
        st,
        doc.sect,
        400.0,
        "header",
        10.0,
        page_number=7,
    )
    assert len(hf.float_boxes) == 1
    assert hf.float_boxes[0].x == 100.0
    assert hf.float_boxes[0].y == 20.0
    assert hf.float_boxes[0].item.story.blocks[0].runs[0].text == "7"
