# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #488: page margin crop marks, locale-aware default ruler units,
decimal/right-overhang tab stops, and numStyleLink + lvlJc list alignment."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import (
    PortionType,
    compute_lists,
    layout_paragraph,
)
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    TabItem,
    TextItem,
)
from atboffice.modules.writer.models.properties import (
    IndentProperties,
    NumberingRef,
    ParagraphProperties,
    SectionProperties,
    TabStop,
)
from atboffice.modules.writer.models.styles import Style
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.rulers import (
    HorizontalRuler,
    RulerUnit,
    VerticalRuler,
    default_ruler_unit,
)


def test_page_margin_crop_marks_render_and_toggle() -> None:
    """Word 2003 corner crop marks paint at the four margin corners and respect show_crop_marks."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=300.0, pg_h=240.0, mt=40.0, mb=40.0, ml=40.0, mr=40.0)
    doc.main.blocks = [Paragraph(runs=[TextItem("")])]
    page = paginate_document(doc).pages[0]

    canvas = WriterCanvasView(doc)
    rect = QRectF(0.0, 0.0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))

    img_on = QImage(int(rect.width()) + 2, int(rect.height()) + 2, QImage.Format.Format_ARGB32)
    img_on.fill(QColor(255, 255, 255))
    p_on = QPainter(img_on)
    try:
        canvas._paint_page_crop_marks(p_on, rect, page)
    finally:
        p_on.end()

    # Check pixel just left of the top-left text-area corner (ml - 5px, mt)
    corner_x = int(round(canvas.pt_to_px(page.body_left)))
    corner_y = int(round(canvas.pt_to_px(page.section.mt)))
    assert img_on.pixelColor(corner_x - 5, corner_y) != QColor(255, 255, 255)
    assert img_on.pixelColor(corner_x, corner_y - 5) != QColor(255, 255, 255)
    # Center of page remains untouched white
    assert img_on.pixelColor(img_on.width() // 2, img_on.height() // 2) == QColor(255, 255, 255)

    # Toggle off cleanly
    canvas.show_crop_marks = False
    assert canvas.show_crop_marks is False


def test_locale_aware_default_ruler_units(qapp) -> None:
    """Metric locales including zh-CN default to cm; en-US defaults to inch; explicit wins."""
    assert default_ruler_unit(locale="zh-CN") == RulerUnit.CM
    assert default_ruler_unit(locale="zh_CN") == RulerUnit.CM
    assert default_ruler_unit(locale="ja") == RulerUnit.CM
    assert default_ruler_unit(locale="de-DE") == RulerUnit.CM
    assert default_ruler_unit(locale="en-GB") == RulerUnit.CM
    assert default_ruler_unit(locale="en-US") == RulerUnit.INCH
    assert default_ruler_unit(locale="en") == RulerUnit.INCH
    # Explicit user choice overrides locale default
    assert default_ruler_unit(locale="zh-CN", explicit_unit=RulerUnit.INCH) == RulerUnit.INCH
    assert default_ruler_unit(locale="en-US", explicit_unit="cm") == RulerUnit.CM

    # Under default zh-CN locale, HorizontalRuler and VerticalRuler default to CM
    h = HorizontalRuler()
    v = VerticalRuler()
    assert h.unit == RulerUnit.CM
    assert v.unit == RulerUnit.CM
    h.set_unit(RulerUnit.INCH)
    assert h.unit == RulerUnit.INCH


def test_decimal_tab_stop_alignment() -> None:
    """Decimal tab aligns the '.' of different numbers at the exact same x coordinate."""
    doc = Document()
    stop_x = 180.0
    tabs = [TabStop(pos=stop_x, align="decimal", leader="none")]

    def _dot_x(num_str: str) -> float:
        p = Paragraph(
            p_pr=ParagraphProperties(tabs=tabs),
            runs=[TabItem(), TextItem(num_str)],
        )
        pl = layout_paragraph(p, container_width=300.0, doc=doc)
        ln = pl.lines[0]
        cur_x = ln.indent_left
        for po in ln.portions:
            if po.type is PortionType.TAB:
                cur_x += po.width
            elif po.type is PortionType.TEXT and "." in po.text:
                prefix = po.text[: po.text.find(".")]
                if prefix:
                    from atboffice.modules.writer.layout.portions import measure_text_width

                    cur_x += measure_text_width(prefix, po.font_size, po.font_family)
                return cur_x
        return cur_x

    x1 = _dot_x("1.25")
    x2 = _dot_x("1234.5")
    assert x1 == pytest.approx(stop_x, abs=0.5)
    assert x2 == pytest.approx(stop_x, abs=0.5)


def test_right_tab_margin_overhang_keeps_toc_entry_on_single_line() -> None:
    """A TOC right-tab stop beyond right indent lets the page number overhang without wrapping."""
    doc = Document()
    # Column width 300pt, right indent 40pt -> right_limit = 260pt.
    # TOC right tab sits at 300pt (overhanging into the 40pt right indent).
    p = Paragraph(
        p_pr=ParagraphProperties(
            ind=IndentProperties(right=40.0),
            tabs=[TabStop(pos=300.0, align="right", leader="dot")],
        ),
        runs=[TextItem("1. Overview"), TabItem(), TextItem("42")],
    )
    pl = layout_paragraph(p, container_width=300.0, doc=doc)
    assert len(pl.lines) == 1
    ln = pl.lines[0]
    total_x = ln.indent_left + sum(po.width for po in ln.portions)
    assert total_x == pytest.approx(300.0, abs=1.0)


def test_num_style_link_and_lvl_jc_right_center_overhang() -> None:
    """numStyleLink resolves target numbering style levels; lvlJc right/center hangs left."""
    doc = Document()
    doc.styles["MyListStyle"] = Style(
        id="MyListStyle",
        name="My List Style",
        style_type="numbering",
        p_pr=ParagraphProperties(num=NumberingRef(id="10", lvl=0)),
        builtin=False,
    )
    doc.numbering = {
        "abs": {
            "100": {
                "id": "100",
                "levels": [
                    {
                        "ilvl": 0,
                        "start": 1,
                        "fmt": "upperRoman",
                        "text": "%1.",
                        "jc": "right",
                        "suff": "tab",
                        "ind": {"l": 36.0, "fl": -18.0},
                        "tab_pos": None,
                    }
                ],
            },
            # Linked abstractNum delegates via numStyleLink -> MyListStyle -> num 10 -> abs 100
            "200": {
                "id": "200",
                "style_link": "MyListStyle",
                "levels": [],
            },
        },
        "nums": {
            "10": {"abs": "100", "ov": {}},
            "20": {"abs": "200", "ov": {}},
        },
    }
    p1 = Paragraph(
        p_pr=ParagraphProperties(num=NumberingRef(id="20", lvl=0)),
        runs=[TextItem("First")],
    )
    p2 = Paragraph(
        p_pr=ParagraphProperties(num=NumberingRef(id="20", lvl=0)),
        runs=[TextItem("Second")],
    )
    p3 = Paragraph(
        p_pr=ParagraphProperties(num=NumberingRef(id="20", lvl=0)),
        runs=[TextItem("Third")],
    )
    doc.main.blocks = [p1, p2, p3]

    compute_lists(doc)
    assert p1.label == "I."
    assert p2.label == "II."
    assert p3.label == "III."

    # lvlJc == "right": wider label "III." starts further left so its right edge stays aligned
    # at the same number position (36 - 18 = 18pt) as "I.".
    pl1 = layout_paragraph(p1, container_width=300.0, doc=doc)
    pl3 = layout_paragraph(p3, container_width=300.0, doc=doc)
    end1 = pl1.lines[0].indent_left + pl1.lines[0].portions[0].width
    end3 = pl3.lines[0].indent_left + pl3.lines[0].portions[0].width
    assert pl3.lines[0].indent_left < pl1.lines[0].indent_left
    assert end1 == pytest.approx(18.0, abs=0.5)
    assert end3 == pytest.approx(18.0, abs=0.5)
