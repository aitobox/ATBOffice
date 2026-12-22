# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire rendering parity with Word 2010 (Epic #633: #634, #635, #636)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_graphics import smartart_text_colors
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_shapes import load_theme_colors
from atboffice.modules.writer.models import Paragraph, ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

DOCX_DIR = Path(__file__).parent / "docs" / "word" / "docx"
SMARTART = DOCX_DIR / "libreoffice__tdf54095_SmartArtThemeTextColor.docx"
THEME = load_theme_colors(None)
DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _render(canvas: WriterCanvasView, page_index: int = 0) -> QImage:
    page = canvas.pagination.pages[page_index]
    img = QImage(int(page.width) + 1, int(page.height) + 1, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    try:
        canvas.render_page_to_painter(p, page)
    finally:
        p.end()
    return img


def _diagram(doc) -> ShapeItem:
    (diagram,) = [
        r
        for b in doc.main.blocks
        if isinstance(b, Paragraph)
        for r in b.runs
        if isinstance(r, ShapeItem)
    ]
    return diagram


# --- #634 SmartArt text colors ------------------------------------------------


def test_smartart_text_colors_follow_colors_part_style_label() -> None:
    data = ET.fromstring(
        f'<dgm:dataModel xmlns:dgm="{DGM}"><dgm:ptLst>'
        '<dgm:pt modelId="{A}" type="pres"><dgm:prSet presStyleLbl="node1" '
        'presStyleIdx="0" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{B}" type="pres"><dgm:prSet presStyleLbl="node1" '
        'presStyleIdx="1" presStyleCnt="2"/></dgm:pt>'
        '<dgm:pt modelId="{C}" type="pres"><dgm:prSet presStyleLbl="sibTrans2D1"/></dgm:pt>'
        "</dgm:ptLst></dgm:dataModel>"
    )
    colors = ET.fromstring(
        f'<dgm:colorsDef xmlns:dgm="{DGM}" xmlns:a="{A}">'
        '<dgm:styleLbl name="node1"><dgm:txFillClrLst meth="cycle">'
        '<a:schemeClr val="dk2"/><a:srgbClr val="FF0000"/></dgm:txFillClrLst></dgm:styleLbl>'
        "</dgm:colorsDef>"
    )
    got = smartart_text_colors(data, colors, THEME)
    assert got["{A}"].upper() == THEME["dk2"].upper()
    assert got["{B}"].upper() == "#FF0000"
    assert "{C}" not in got  # no text fill for that label: the drawing's fontRef stays
    assert smartart_text_colors(None, colors, THEME) == {}


def test_smartart_boxes_take_text_color_from_colors_part() -> None:
    diagram = _diagram(read_docx(SMARTART))
    boxes = [c.item for c in diagram.children]
    texts = [b.story.blocks[0].runs[0].text for b in boxes]
    assert texts == ["One", "Two", "Three"]
    # The cached drawing says lt1 (white on a white box); Word paints dk2 (#1F497D).
    assert {b.text_color.upper() for b in boxes} == {"#1F497D"}


def test_smartart_box_text_is_painted(qapp) -> None:
    canvas = WriterCanvasView(doc=read_docx(SMARTART))
    page = canvas.pagination.pages[0]
    (fb,) = [fb for fb in page.float_boxes if isinstance(fb.item, ShapeItem)]
    img = _render(canvas)
    for ch in fb.item.children:
        x0, y0 = fb.x + ch.x, fb.y + ch.y
        w, h = ch.item.width, ch.item.height
        dark = 0
        for yy in range(int(y0 + h * 0.25), int(y0 + h * 0.75)):
            for xx in range(int(x0 + w * 0.15), int(x0 + w * 0.85)):
                c = QColor(img.pixel(xx, yy))
                if c.blue() > c.red() + 40 and c.red() < 120:
                    dark += 1
        assert dark > 20, f"no dark-blue text inside box at {x0:.0f},{y0:.0f}"


# --- #635 Arabic and symbol-font fallback, bullet markers ---------------------

BULLETS = DOCX_DIR / "openxml-sdk__bullet-complex.docx"
ARABIC = DOCX_DIR / "openxml-sdk__Comment066.docx"


def _glyphs_missing(font, text: str) -> int:
    """Glyphs Qt could not find in ``font`` or any of its fallbacks (glyph index 0)."""
    from PySide6.QtGui import QTextLayout

    layout = QTextLayout(text, font)
    layout.beginLayout()
    layout.createLine()
    layout.endLayout()
    return sum(1 for run in layout.glyphRuns() for g in run.glyphIndexes() if g == 0)


def test_glyph_fallbacks_cover_arabic(qapp) -> None:
    from PySide6.QtGui import QFontDatabase

    from atboffice.utils.font_registry import glyph_fallback_families

    arabic_faces = set(QFontDatabase.families(QFontDatabase.WritingSystem.Arabic))
    fallbacks = glyph_fallback_families()
    if arabic_faces:
        assert any(f in arabic_faces for f in fallbacks)
    assert not any("wingdings" in f.lower() or f.lower() == "symbol" for f in fallbacks)


def test_quire_fonts_carry_glyph_fallbacks(qapp) -> None:
    from atboffice.utils.font_registry import glyph_fallback_families

    canvas = WriterCanvasView(doc=read_docx(ARABIC))
    font, _fm = canvas._get_font_and_metrics("Times New Roman", 11.0)
    families = font.families()
    assert families[0] and all(f in families for f in glyph_fallback_families())
    # Arabic body text and an Arabic reviewer name resolve to real glyphs, not boxes.
    assert _glyphs_missing(font, "بغداد 02-01 (اف ب) ارمان") == 0
    balloon, _ = canvas._get_font_and_metrics("Tahoma", 7.5, bold=True)
    assert _glyphs_missing(balloon, "Comment [ارمان(ArmanAg)1]:") == 0


def test_ui_font_carries_glyph_fallbacks(qapp) -> None:
    from atboffice.ui.styles.luna_2003 import UI_FONT_FAMILIES, ui_font
    from atboffice.utils.font_registry import glyph_fallback_families

    families = ui_font().families()
    assert families[: len(UI_FONT_FAMILIES)] == list(UI_FONT_FAMILIES)
    assert all(f in families for f in glyph_fallback_families())


def test_wingdings_and_webdings_bullets_map_to_unicode() -> None:
    from atboffice.modules.writer.layout.portions import map_symbol_char

    assert map_symbol_char("", "Wingdings") == "❖"
    assert map_symbol_char("", "Wingdings") == "◉"
    assert map_symbol_char("", "Wingdings") == "❍"
    assert map_symbol_char("", "Wingdings") == "✓"
    assert map_symbol_char("", "Wingdings") == "➢"
    # Webdings has no Unicode glyphs of its own: never leave a private-use character
    assert not 0xF000 <= ord(map_symbol_char("", "Webdings")) <= 0xF0FF


def test_mapped_bullet_glyphs_have_a_face(qapp) -> None:
    canvas = WriterCanvasView(doc=read_docx(BULLETS))
    font, _fm = canvas._get_font_and_metrics("Arial", 10.0)
    assert _glyphs_missing(font, "❖✓➢◆◉❍■●") == 0


def test_empty_section_break_paragraph_shows_no_picture_bullet(qapp) -> None:
    from atboffice.modules.writer.layout.portions import PortionType, layout_paragraph
    from atboffice.modules.writer.models.document import plain_text

    doc = read_docx(BULLETS)
    blocks = doc.main.blocks
    i = next(
        k
        for k, b in enumerate(blocks)
        if isinstance(b, Paragraph) and plain_text(b).startswith("1Consumers")
    )
    sect_para, consumers = blocks[i - 1], blocks[i]
    assert sect_para.sect is not None and plain_text(sect_para) == ""

    def marker_kinds(p: Paragraph) -> list[PortionType]:
        pl = layout_paragraph(p=p, container_width=400.0, doc=doc)
        return [po.type for po in pl.lines[0].portions if po.type is PortionType.GRAPHIC]

    assert marker_kinds(sect_para) == []
    assert marker_kinds(consumers) == [PortionType.GRAPHIC]  # its own bullet stays


# --- #636: comment balloons, text frames, run-in marks, Strict chart ------------------


def test_balloons_keep_their_anchors_when_there_is_room() -> None:
    from atboffice.modules.writer.views.canvas_paint_objects import stack_balloons

    assert stack_balloons([100.0, 300.0], [40.0, 40.0], 0.0, 800.0, 4.0) == [100.0, 300.0]


def test_balloons_stack_in_order_without_overlap_inside_the_page() -> None:
    from atboffice.modules.writer.views.canvas_paint_objects import stack_balloons

    anchors = [700.0, 700.0, 710.0, 720.0, 730.0]
    heights = [30.0] * 5
    tops = stack_balloons(anchors, heights, 50.0, 800.0, 4.0)
    assert tops == sorted(tops)
    for a, b in zip(tops, tops[1:], strict=False):
        assert b >= a + 30.0 + 4.0 - 1e-6
    assert tops[0] >= 50.0 and tops[-1] + 30.0 <= 800.0 + 1e-6


def test_too_many_balloons_start_at_the_top_and_never_overlap() -> None:
    from atboffice.modules.writer.views.canvas_paint_objects import stack_balloons

    tops = stack_balloons([10.0] * 10, [100.0] * 10, 0.0, 500.0, 2.0)
    assert tops[0] == 0.0
    assert all(b - a >= 102.0 - 1e-6 for a, b in zip(tops, tops[1:], strict=False))


def _textframe() -> tuple[WriterCanvasView, ShapeItem]:
    doc = read_docx(DOCX_DIR / "libreoffice__textframe-borders.docx")
    canvas = WriterCanvasView(doc=doc)
    page = canvas.pagination.pages[0]
    (fb,) = [fb for fb in page.float_boxes if isinstance(fb.item, ShapeItem)]
    return canvas, fb.item


def test_vml_fit_shape_to_text_frame_takes_its_text_height(qapp) -> None:
    canvas, shape = _textframe()
    assert shape.autofit == "shape"
    # stored as 1in tall; one line of 11pt text plus the insets is far less
    assert 15.0 < shape.height < 40.0
    page = canvas.pagination.pages[0]
    (fb,) = [fb for fb in page.float_boxes if fb.item is shape]
    assert abs(fb.h - shape.height) < 0.5


def test_vml_shadow_becomes_a_dark_drop_shadow(qapp) -> None:
    _canvas, shape = _textframe()
    shadow = shape.raw_data["shadow"]
    assert shadow["color"].upper() == "#622423"
    assert shadow["dist"] > 1.0 and 0.0 < shadow["angle"] < 90.0


def test_vml_frame_paints_its_border_and_shadow(qapp) -> None:
    canvas, shape = _textframe()
    img = _render(canvas)
    page = canvas.pagination.pages[0]
    (fb,) = [fb for fb in page.float_boxes if fb.item is shape]
    inside = QColor(img.pixel(int(fb.x + fb.w - 20), int(fb.y + fb.h / 2)))
    assert inside.name().upper() == "#D99594"
    # the dark red shadow shows just below the frame's bottom edge
    below = [QColor(img.pixel(int(fb.x + fb.w / 2), int(fb.y + fb.h) + d)) for d in (1, 2, 3)]
    assert any(c.red() < 150 and c.green() < 80 for c in below)


def test_custom_footnote_mark_replaces_the_number() -> None:
    from atboffice.modules.writer.models.document import NoteRefItem, SymbolItem

    doc = read_docx(DOCX_DIR / "libreoffice__tdf105035_framePrB.docx")
    first = doc.main.blocks[0]
    refs = [r for r in first.runs if isinstance(r, NoteRefItem)]
    assert len(refs) == 1 and refs[0].custom_mark == " "
    assert not any(isinstance(r, SymbolItem) for r in first.runs)


def test_symbol_font_codes_map_to_unicode() -> None:
    from atboffice.modules.writer.layout.portions import map_symbol_char

    assert map_symbol_char("", "Symbol") == " "
    assert map_symbol_char("", "Symbol") == "α"
    assert map_symbol_char("", "Symbol") == "Ω"
    assert map_symbol_char("", "Symbol") == "±"


def test_strict_percent_colour_modifiers_resolve() -> None:
    from atboffice.drawing.dml import resolve_color, theme_map

    el = ET.fromstring(
        f'<a:schemeClr xmlns:a="{A}" val="tx1"><a:lumMod val="15%"/>'
        '<a:lumOff val="85%"/><a:alpha val="50%"/></a:schemeClr>'
    )
    assert resolve_color(el, theme_map(None)) == ("#D9D9D9", 0.5)


def test_strict_chart_area_border_and_title_style() -> None:
    from atboffice.core.i18n import safe_tr
    from atboffice.modules.writer.models.drawing import ChartItem

    doc = read_docx(DOCX_DIR / "libreoffice__strict.docx")
    (chart,) = [
        r.chart
        for b in doc.main.blocks
        if isinstance(b, Paragraph)
        for r in b.runs
        if isinstance(r, ChartItem)
    ]
    assert chart.title == safe_tr("图表标题")
    assert chart.border == {"c": "#D9D9D9"}
    assert chart.title_tx == {"sz": 14.0, "b": False, "color": "#595959"}


# --- #763 W-17/W-18/W-10/W-14 --------------------------------------------------------

HEADER_PIC = DOCX_DIR / "poi__headerPic.docx"
CRAFT_DIR = Path(__file__).parent / "docs" / "word" / "craft"
AQUA = CRAFT_DIR / "openxml-sdk__9bf2e1cea171__background_-_aqua_diagonal.docx"
PAGE_BORDER = CRAFT_DIR / "openxml-sdk__6d621badc2bb__PageBorder-3D.docx"
FLOAT_TABLE = CRAFT_DIR / "libreoffice__a9eb33642b27__fdo76583.docx"
DELETED_FIELD = CRAFT_DIR / "libreoffice__4bbae81274bb__tdf70234.docx"


def test_headers_are_dimmed_in_print_layout_while_editing_the_body(qapp, monkeypatch) -> None:
    """Word shows header content faded unless the header is being edited or printed."""
    canvas = WriterCanvasView(doc=read_docx(HEADER_PIC))
    canvas.resize(900, 700)
    seen: list[float] = []
    original = canvas._paint_header_footer_content

    def spy(painter, *args):
        seen.append(painter.opacity())
        return original(painter, *args)

    monkeypatch.setattr(canvas, "_paint_header_footer_content", spy)
    canvas.render(QImage(900, 700, QImage.Format.Format_ARGB32))
    assert seen and all(abs(o - 0.5) < 1e-6 for o in seen)
    seen.clear()
    _render(canvas)  # printing: full strength
    assert seen and all(abs(o - 1.0) < 1e-6 for o in seen)
    seen.clear()
    canvas.hf_edit_kind = "hdr"
    canvas.render(QImage(900, 700, QImage.Format.Format_ARGB32))
    assert seen and all(abs(o - 1.0) < 1e-6 for o in seen)


def _grey(img: QImage, x: float, y: float) -> int:
    return QColor(img.pixel(int(x), int(y))).value()


def test_aqua_diagonal_background_repeats_in_screen_sized_bands(qapp) -> None:
    """The 800x600 target screen gives mirrored diagonal bands, dark through the centre."""
    doc = read_docx(AQUA)
    assert doc.background_screen_size == (800.0, 600.0)
    canvas = WriterCanvasView(doc=doc)
    img = _render(canvas)
    page = canvas.pagination.pages[0]
    cx, cy = page.width / 2.0, page.height / 2.0
    nx, ny = 0.6, -0.8  # normal of the 800x600 screen diagonal
    band = (0.6 * 800 + 0.8 * 600) / 4.0
    dark = _grey(img, cx, cy)
    light = _grey(img, cx + nx * band, cy + ny * band)
    dark_again = _grey(img, cx + 2 * nx * band, cy + 2 * ny * band)
    assert light - dark > 60
    assert abs(dark_again - dark) < 12


def test_page_border_offset_from_page_edge_and_round_trips(qapp) -> None:
    """w:offsetFrom="page" puts the border 24pt in from the page edge, not around the text."""
    from atboffice.modules.writer.io.docx_writer import write_docx

    doc = read_docx(PAGE_BORDER)
    assert doc.sect.pg_borders_offset_from == "page"
    canvas = WriterCanvasView(doc=doc)
    img = _render(canvas)
    page = canvas.pagination.pages[0]
    assert any(_grey(img, x, page.height / 2.0) < 100 for x in (23, 24, 25))
    again = read_docx(write_docx(doc))
    assert again.sect.pg_borders_offset_from == "page"


def test_floating_table_cells_hide_wrapped_paragraph_shading(qapp) -> None:
    """fdo76583: the blue shading of the wrapping paragraph does not show inside the table."""
    canvas = WriterCanvasView(doc=read_docx(FLOAT_TABLE))
    img = _render(canvas)
    page = canvas.pagination.pages[0]
    blue = checked = 0
    for region in page.regions:
        for col in region.columns:
            for frag in col.fragments:
                tl = frag.table_layout
                if tl is None or tl.table.tbl_pr.tblp is None:
                    continue
                x0 = page.body_left + col.left + tl.x
                y0 = page.body_top + col.top + frag.top
                for row in tl.rows:
                    for cell in row.cells:
                        for dx in range(2, int(cell.width) - 2, 3):
                            for dy in range(2, int(cell.height) - 2, 3):
                                c = QColor(img.pixel(int(x0 + cell.x + dx), int(y0 + cell.y + dy)))
                                checked += 1
                                if c.blue() > 200 and c.red() < 60:
                                    blue += 1
    assert checked > 100 and blue == 0


def test_deleted_field_result_shows_revision_markup(qapp) -> None:
    """tdf70234: the deleted PAGE result "1" is drawn as a tracked deletion, not plain black."""
    from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions

    doc = read_docx(DELETED_FIELD)
    pts = decompose_paragraph_to_portions(doc.main.blocks[0], doc)
    one = next(pt for pt in pts if pt.text == "1")
    assert one.color not in (None, "auto") and one.strikethrough and one.revised
