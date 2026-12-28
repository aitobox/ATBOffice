# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraph borders (w:pBdr) and paragraph/run shading (w:shd) (#479)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    ParagraphProperties,
    RunProperties,
    ShadingProperties,
    is_dark_color,
)
from atboffice.modules.writer.models.styles import (
    Style,
    resolve_p_props_readonly,
    resolve_r_props_readonly,
)
from atboffice.modules.writer.views.paragraph_frame import FrameEntry, paragraph_frame_ops

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CRAFT = Path(__file__).parents[2] / "docs/word/craft"
BIG_DOC = Path("tests/docs/big_files/word/手把手教你读财报2021.docx")

_BOX = (
    "<w:pBdr>"
    '<w:top w:val="single" w:sz="4" w:space="1" w:color="auto"/>'
    '<w:left w:val="single" w:sz="4" w:space="4" w:color="auto"/>'
    '<w:bottom w:val="double" w:sz="8" w:space="1" w:color="FF0000"/>'
    '<w:right w:val="single" w:sz="4" w:space="4" w:color="auto"/>'
    '<w:between w:val="dotted" w:sz="4" w:space="1" w:color="auto"/>'
    "</w:pBdr>"
)


def _docx(body: str) -> bytes:
    """A docx with ``body`` as the document body, built from a saved blank document."""
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="x")])]
    reindex(doc)
    src = write_docx(doc)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src)) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data = (
                    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>'
                ).encode()
            zout.writestr(item, data)
    return out.getvalue()


def _document_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


# --- parse ------------------------------------------------------------------------------


def test_parse_paragraph_borders() -> None:
    doc = read_docx(_docx(f"<w:p><w:pPr>{_BOX}</w:pPr><w:r><w:t>x</w:t></w:r></w:p>"))
    b = doc.main.blocks[0].p_pr.borders
    assert set(b) == {"top", "left", "bottom", "right", "between"}
    assert b["bottom"].val == "double"
    assert b["bottom"].sz == pytest.approx(1.0)
    assert b["bottom"].color == "FF0000"
    assert b["left"].space == pytest.approx(4.0)


def test_parse_paragraph_and_run_shading() -> None:
    doc = read_docx(
        _docx(
            '<w:p><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="D9D9D9"/></w:pPr>'
            '<w:r><w:rPr><w:shd w:val="pct25" w:color="000000" w:fill="FFFFFF"/></w:rPr>'
            "<w:t>x</w:t></w:r></w:p>"
        )
    )
    para = doc.main.blocks[0]
    assert para.p_pr.shd.effective_fill() == "#D9D9D9"
    r_shd = para.runs[0].r_pr.shd
    assert r_shd.val == "pct25"
    assert r_shd.effective_fill() == "#BFBFBF"


def test_theme_fill_resolves_through_theme() -> None:
    doc = read_docx(
        _docx(
            '<w:p><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="auto"'
            ' w:themeFill="text1"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
        )
    )
    shd = doc.main.blocks[0].p_pr.shd
    assert shd.theme_attrs == {"themeFill": "text1"}
    assert is_dark_color(shd.effective_fill())


@pytest.mark.parametrize(
    ("fill", "dark"),
    [
        ("#000000", True),
        ("#000080", True),
        ("#8064A2", False),
        ("#FF0000", False),  # 255: no longer dark
        ("#FE0000", True),
        ("#007F00", True),
        ("#008000", False),
        ("#FFFFFF", False),
        (None, False),
    ],
)
def test_automatic_text_turns_white_on_what_word_calls_dark(fill: str | None, dark: bool) -> None:
    assert is_dark_color(fill) is dark


def test_automatic_text_on_a_medium_fill_is_black(qapp: object) -> None:
    doc = read_docx(CRAFT / "libreoffice__83305a329cd7__para-shading.docx")
    (para,) = doc.main.blocks
    assert para.p_pr.shd.effective_fill() == "#8064A2"
    (line,) = layout_paragraph(p=para, container_width=400.0, doc=doc).lines
    assert [po.color for po in line.portions] == ["auto"]  # painted black, not "#FFFFFF"


@pytest.mark.parametrize(
    ("shd", "expected"),
    [
        (ShadingProperties(val="clear", fill="auto"), None),
        (ShadingProperties(val="clear", fill="#00FF00"), "#00FF00"),
        (ShadingProperties(val="solid", color="#112233", fill="#FFFFFF"), "#112233"),
        (ShadingProperties(val="solid", color="auto"), "#000000"),
        (ShadingProperties(val="pct50", color="auto", fill="auto"), "#808080"),
        (ShadingProperties(val="nil", fill="#00FF00"), None),
    ],
)
def test_effective_fill(shd: ShadingProperties, expected: str | None) -> None:
    assert shd.effective_fill() == expected


# --- inherit ----------------------------------------------------------------------------


def test_borders_and_shading_inherit_from_style_per_side() -> None:
    doc = Document()
    doc.styles["Boxed"] = Style(
        id="Boxed",
        name="Boxed",
        builtin=False,
        p_pr=ParagraphProperties(
            borders={
                "top": BorderProperties(val="single"),
                "bottom": BorderProperties(val="single"),
            },
            shd=ShadingProperties(fill="#EEEEEE"),
        ),
        r_pr=RunProperties(shd=ShadingProperties(fill="#FFFF00")),
    )
    para = Paragraph(
        runs=[TextItem(text="x")],
        p_pr=ParagraphProperties(style="Boxed", borders={"bottom": BorderProperties(val="double")}),
    )
    p_pr = resolve_p_props_readonly(doc, para)
    assert p_pr.borders["top"].val == "single"
    assert p_pr.borders["bottom"].val == "double"
    assert p_pr.shd.effective_fill() == "#EEEEEE"
    assert resolve_r_props_readonly(doc, para, para.runs[0]).shd.fill == "#FFFF00"


# --- round trip -------------------------------------------------------------------------


def test_borders_and_shading_round_trip() -> None:
    body = (
        f'<w:p><w:pPr>{_BOX}<w:shd w:val="clear" w:color="auto" w:fill="D9D9D9"/></w:pPr>'
        '<w:r><w:rPr><w:shd w:val="clear" w:color="auto" w:fill="FFFF00"/></w:rPr>'
        "<w:t>x</w:t></w:r></w:p>"
    )
    out = write_docx(read_docx(_docx(body)))
    xml = _document_xml(out)
    assert "<w:pBdr>" in xml and "<w:between " in xml
    assert 'w:fill="D9D9D9"' in xml and 'w:fill="FFFF00"' in xml
    # pBdr and shd sit before spacing/ind/jc in pPr (schema order).
    assert xml.index("<w:pBdr>") < xml.index('w:fill="D9D9D9"')
    doc2 = read_docx(out)
    para = doc2.main.blocks[0]
    assert para.p_pr.borders["bottom"].val == "double"
    assert para.p_pr.borders["left"].space == pytest.approx(4.0)
    assert para.p_pr.shd.effective_fill() == "#D9D9D9"
    assert para.runs[0].r_pr.shd.effective_fill() == "#FFFF00"


def test_theme_fill_round_trips() -> None:
    body = (
        '<w:p><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="auto" w:themeFill="accent1"'
        ' w:themeFillTint="33"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    xml = _document_xml(write_docx(read_docx(_docx(body))))
    assert 'w:themeFill="accent1"' in xml and 'w:themeFillTint="33"' in xml


# --- layout: run shading and automatic contrast ----------------------------------------


def test_run_shading_and_white_auto_text_on_dark_fill() -> None:
    doc = Document()
    para = Paragraph(
        runs=[
            TextItem(text="dark", r_pr=RunProperties(shd=ShadingProperties(fill="#000080"))),
            TextItem(
                text="red",
                r_pr=RunProperties(color="#FF0000", shd=ShadingProperties(fill="#000080")),
            ),
            TextItem(text="light", r_pr=RunProperties(shd=ShadingProperties(fill="#FFFF00"))),
        ]
    )
    portions = layout_paragraph(para, 400.0, doc=doc).lines[0].portions
    by_text = {po.text: po for po in portions if po.text}
    assert by_text["dark"].shading == "#000080"
    assert by_text["dark"].color == "#FFFFFF"
    assert by_text["red"].color == "#FF0000"
    assert by_text["light"].color in (None, "auto")


def test_auto_text_turns_white_on_dark_paragraph_shading() -> None:
    doc = Document()
    para = Paragraph(
        runs=[TextItem(text="x")],
        p_pr=ParagraphProperties(shd=ShadingProperties(val="solid", color="auto")),
    )
    (po,) = [p for p in layout_paragraph(para, 400.0, doc=doc).lines[0].portions if p.text]
    assert po.color == "#FFFFFF"


# --- frame geometry ---------------------------------------------------------------------


def _entry(p_pr: ParagraphProperties, top: float, bottom: float, **kw) -> FrameEntry:
    return FrameEntry(p_pr=p_pr, left=100.0, right=300.0, top=top, bottom=bottom, **kw)


def _boxed(**kw) -> ParagraphProperties:
    side = BorderProperties(val="single", sz=1.0, space=2.0)
    borders = {s: side for s in ("top", "left", "bottom", "right")}
    borders.update(kw)
    return ParagraphProperties(borders=borders)


def test_identical_borders_merge_into_one_box() -> None:
    p = _boxed()
    fills, lines = paragraph_frame_ops([_entry(p, 10, 20), _entry(p, 30, 40), _entry(p, 50, 60)])
    assert not fills
    horizontals = [ln for ln in lines if ln.y1 == ln.y2]
    assert len(horizontals) == 2  # one top, one bottom for the whole group
    # top/bottom pushed out by space + half the line width
    assert min(ln.y1 for ln in horizontals) == pytest.approx(10 - 2.5)
    assert max(ln.y1 for ln in horizontals) == pytest.approx(60 + 2.5)
    verticals = [ln for ln in lines if ln.x1 == ln.x2]
    assert sorted(ln.x1 for ln in verticals) == [pytest.approx(97.5), pytest.approx(302.5)]
    assert all(ln.y1 == pytest.approx(7.5) and ln.y2 == pytest.approx(62.5) for ln in verticals)


def test_between_border_separates_group_members() -> None:
    p = _boxed(between=BorderProperties(val="single", sz=1.0, space=1.0))
    _fills, lines = paragraph_frame_ops([_entry(p, 10, 20), _entry(p, 30, 40)])
    horizontals = sorted(ln.y1 for ln in lines if ln.y1 == ln.y2)
    assert horizontals == [pytest.approx(7.5), pytest.approx(28.5), pytest.approx(42.5)]


def test_different_borders_are_separate_boxes() -> None:
    a = _boxed()
    b = ParagraphProperties(borders={"bottom": BorderProperties(val="single")})
    _fills, lines = paragraph_frame_ops([_entry(a, 10, 20), _entry(b, 30, 40)])
    assert len([ln for ln in lines if ln.y1 == ln.y2]) == 3


def test_continued_fragment_skips_top_and_bottom() -> None:
    p = _boxed()
    _fills, lines = paragraph_frame_ops([_entry(p, 0, 20, starts_paragraph=False)])
    ys = [ln.y1 for ln in lines if ln.y1 == ln.y2]
    assert ys == [pytest.approx(22.5)]  # bottom only


def test_grouped_shading_fills_the_gap_between_paragraphs() -> None:
    p = _boxed()
    p.shd = ShadingProperties(fill="#EEEEEE")
    fills, _lines = paragraph_frame_ops([_entry(p, 10, 20), _entry(p, 30, 40)])
    assert len(fills) == 2
    assert fills[0].y + fills[0].h == pytest.approx(fills[1].y)
    assert fills[0].color == "#EEEEEE"


def test_shading_without_borders_fills_text_box() -> None:
    p = ParagraphProperties(shd=ShadingProperties(fill="#EEEEEE"))
    fills, lines = paragraph_frame_ops([_entry(p, 10, 20)])
    assert not lines
    assert (fills[0].x, fills[0].y, fills[0].w, fills[0].h) == (100.0, 10.0, 200.0, 10.0)


# --- paint ------------------------------------------------------------------------------


def test_canvas_paints_paragraph_border_and_shading(qapp) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    doc = Document()
    side = BorderProperties(val="single", sz=2.0, color="#FF0000")
    doc.main.blocks = [
        Paragraph(
            runs=[TextItem(text="boxed")],
            p_pr=ParagraphProperties(
                borders={"top": side, "bottom": side},
                shd=ShadingProperties(fill="#00FF00"),
            ),
        )
    ]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    page = canvas.pagination.pages[0]
    img = QImage(int(page.width) + 1, int(page.height) + 1, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    canvas.render_page_to_painter(painter, page)
    painter.end()

    frag = page.regions[0].columns[0].fragments[0]
    top = page.body_top + frag.top + frag.lines[0].top
    x = int(page.body_left + 150)
    border_y = int(round(top - 1.0))
    colors = {img.pixelColor(x, y).name() for y in range(border_y - 1, border_y + 2)}
    assert "#ff0000" in colors
    mid = int(top + frag.lines[0].height / 2)
    right_of_text = int(page.body_left + page.body_width - 20)
    assert img.pixelColor(right_of_text, mid).name() == "#00ff00"


# --- corpus -----------------------------------------------------------------------------


def _bordered_paragraphs(blocks) -> int:
    count = 0
    for b in blocks:
        if isinstance(b, Paragraph):
            if b.p_pr.borders:
                count += 1
            for r in b.runs:
                if isinstance(r, ShapeItem) and r.story is not None:
                    count += _bordered_paragraphs(r.story.blocks)
        elif getattr(b, "rows", None) is not None:
            for row in b.rows:
                for cell in row.cells:
                    count += _bordered_paragraphs(cell.blocks)
    return count


@pytest.mark.skipif(not BIG_DOC.exists(), reason="large corpus document not checked out")
def test_all_pbdr_elements_load_from_corpus_document() -> None:
    from lxml import etree

    with zipfile.ZipFile(BIG_DOC) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    ns = {"w": W, "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006"}
    total = len(root.xpath("//w:pBdr", namespaces=ns))
    # mc:Fallback repeats the text boxes of mc:Choice; the reader keeps one copy.
    fallback = len(root.xpath("//mc:Fallback//w:pBdr", namespaces=ns))
    assert total == 46
    doc = read_docx(BIG_DOC)
    assert _bordered_paragraphs(doc.main.blocks) == total - fallback
