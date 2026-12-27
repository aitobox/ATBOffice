# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire differences against Word 2010, round 2 (Epic #644).

Issue #647: comment balloons in table cells, legacy VML pictures and OLE icon captions.
Issue #648: mirrored margins on a first page that starts on an even page.
Issue #649: justified line wraps and strikethrough.
Issue #650: floating tables, display equations and tracked-change bars.
"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.revision import comment_number, comment_order
from atboffice.modules.writer.views import canvas_paint_objects
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_BASE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _docx(body: str, comments: str = "", extra_rels: str = "", media: dict | None = None) -> bytes:
    ns = (
        f'xmlns:w="{W}" xmlns:r="{R}" xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office"'
    )
    rels = extra_rels
    overrides = ""
    if comments:
        rels += f'<Relationship Id="rIdC" Type="{REL_BASE}/comments" Target="comments.xml"/>'
        overrides += (
            '<Override PartName="/word/comments.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/'
            'vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            f"{overrides}</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{REL_BASE}/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        z.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rels}</Relationships>",
        )
        z.writestr("word/document.xml", f"<w:document {ns}><w:body>{body}</w:body></w:document>")
        if comments:
            z.writestr("word/comments.xml", f"<w:comments {ns}>{comments}</w:comments>")
        for name, data in (media or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def _commented(cid: int, text: str) -> str:
    return (
        f'<w:p><w:commentRangeStart w:id="{cid}"/><w:r><w:t>{text}</w:t></w:r>'
        f'<w:commentRangeEnd w:id="{cid}"/>'
        f'<w:r><w:commentReference w:id="{cid}"/></w:r></w:p>'
    )


def _comment(cid: int, body: str) -> str:
    return (
        f'<w:comment w:id="{cid}" w:author="Ann Author" w:initials="AA">'
        f"<w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:comment>"
    )


def _table_comments_doc():
    cells = "".join(
        '<w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr>'
        f"{_commented(i, f'cell {i}')}</w:tc>"
        for i in range(3)
    )
    body = (
        '<w:tbl><w:tblPr><w:tblW w:w="12000" w:type="dxa"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/>'
        f"</w:tblGrid><w:tr>{cells}</w:tr></w:tbl>"
        f"{_commented(3, 'after the table')}"
    )
    comments = "".join(_comment(i, f"note {i}") for i in range(4))
    return read_docx(io.BytesIO(_docx(body, comments)))


# -- #647 W-04: comments anchored in table cells ----------------------------------------


def test_comments_in_table_cells_are_numbered_in_reading_order(qapp) -> None:
    doc = _table_comments_doc()
    assert comment_order(doc) == {"0": 1, "1": 2, "2": 3, "3": 4}
    assert comment_number(doc, "2") == 3


def test_comments_in_table_cells_get_margin_balloons(qapp, monkeypatch) -> None:
    doc = _table_comments_doc()
    canvas = WriterCanvasView(doc=doc)
    page = canvas.pagination.pages[0]
    anchors: list[float] = []
    real = canvas_paint_objects.stack_balloons

    def spy(tops, heights, top, bottom, gap):
        anchors.extend(tops)
        return real(tops, heights, top, bottom, gap)

    monkeypatch.setattr(canvas_paint_objects, "stack_balloons", spy)
    img = QImage(int(page.width) + 400, int(page.height) + 1, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    try:
        canvas._paint_comments(painter, QRectF(0, 0, page.width, page.height), page)
    finally:
        painter.end()
    # Three balloons for the cells and one for the paragraph after the table.
    assert len(anchors) == 4
    # The cell comments share the table's first line; the last one sits lower.
    assert anchors[0] == anchors[1] == anchors[2] < anchors[3]


# -- #647 W-09: legacy VML pictures ----------------------------------------------------


def _png() -> bytes:
    img = QImage(6, 6, QImage.Format.Format_ARGB32)
    img.fill(QColor("#2060C0"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def test_vml_picture_with_office_relid_finds_its_image(qapp) -> None:
    body = (
        '<w:p><w:r><w:pict><v:shape id="_x0000_i1025" type="#_x0000_t75" '
        'style="width:60pt;height:40pt"><v:imagedata o:relid="rIdImg" o:title="clip"/>'
        "</v:shape></w:pict></w:r></w:p>"
    )
    rel = f'<Relationship Id="rIdImg" Type="{REL_BASE}/image" Target="media/clip.png"/>'
    doc = read_docx(io.BytesIO(_docx(body, extra_rels=rel, media={"word/media/clip.png": _png()})))
    pics = [
        it for b in doc.main.blocks for it in getattr(b, "runs", []) if isinstance(it, PictureItem)
    ]
    assert len(pics) == 1
    assert pics[0].image_part == "word/media/clip.png"
    assert abs(pics[0].width - 60.0) < 0.1


# -- #647 W-09: OLE icon captions (EMF text with a clip rectangle) --------------------


def _emf(recs: list[tuple[int, bytes]], w: int = 200, h: int = 100) -> bytes:
    blobs = []
    for rtype, payload in recs:
        payload += b"\x00" * ((4 - len(payload) % 4) % 4)
        blobs.append(struct.pack("<II", rtype, 8 + len(payload)) + payload)
    eof = struct.pack("<IIIII", 14, 20, 0, 0, 20)
    n_bytes = 88 + sum(len(b) for b in blobs) + len(eof)
    hdr = (
        struct.pack("<II", 1, 88)
        + struct.pack("<iiii", 0, 0, w, h)
        + struct.pack("<iiii", 0, 0, w * 10, h * 10)
        + struct.pack("<IIII", 0x464D4520, 0x00010000, n_bytes, len(blobs) + 2)
        + struct.pack("<HHIII", 8, 0, 0, 0, 0)
        + struct.pack("<iiii", 1000, 1000, 100, 100)
    )
    return hdr + b"".join(blobs) + eof


def test_emf_caption_keeps_every_character_when_it_has_a_clip_rectangle(qapp) -> None:
    from atboffice.vfs.metafile.player import MetafilePlayer

    text = "attached.pdf"
    n = len(text)
    # EmrText: reference, chars, offString, options (ETO_CLIPPED), rectangle, offDx.
    off_string = 76
    off_dx = off_string + n * 2
    emr_text = struct.pack(
        "<iiIIIiiiiI", 10, 60, n, off_string, 4, 0, 0, 190, 90, off_dx
    ) + text.encode("utf-16le")
    dxs = struct.pack(f"<{n}i", *([14] * n))
    recs = [
        (
            82,
            struct.pack("<IiiiiiBBBBBBBB", 1, -20, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 0, 0)
            + "Arial".encode("utf-16le").ljust(64, b"\x00"),
        ),
        (37, struct.pack("<I", 1)),
        (22, struct.pack("<I", 24)),  # TA_BASELINE
        (84, struct.pack("<iiiiIff", 0, 0, 200, 100, 1, 1.0, 1.0) + emr_text + dxs),
    ]
    img = QImage(200, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    assert MetafilePlayer().play(_emf(recs), painter, QRectF(0, 0, 200, 100), kind="emf")
    painter.end()
    inked = [
        x for x in range(200) for y in range(30, 75) if QColor(img.pixel(x, y)).lightness() < 128
    ]
    # Twelve characters 14 units apart span well past the first one.
    assert inked and max(inked) - min(inked) > 120


# -- #648 W-01: first section starting on an even page ---------------------------------

A019 = Path(__file__).parent / "docs" / "word" / "docx" / "libreoffice__A019_min.docx"


def test_even_page_first_section_lays_out_page_one_as_a_left_page(qapp) -> None:
    # Mirrored margins with left 0 / right 2418 twips; Word shows page one as a left
    # page, so the wide margin is on the left and the text is not against the edge.
    canvas = WriterCanvasView(doc=read_docx(A019))
    page = canvas.pagination.pages[0]
    assert page.page_number == 2  # as in Word 2010 (#1110)
    assert abs(page.body_left - 120.9) < 0.1
    assert abs(page.body_right) < 0.1


def test_crop_marks_sit_at_the_text_area_corners(qapp) -> None:
    from PySide6.QtGui import QPainter as _QPainter

    canvas = WriterCanvasView(doc=read_docx(A019))
    page = canvas.pagination.pages[0]
    lines: list[tuple[float, float, float, float]] = []

    class _Recorder(_QPainter):
        def drawLine(self, a, b=None):  # noqa: N802 - Qt name
            lines.append((a.x(), a.y(), b.x(), b.y()))

    img = QImage(int(page.width) + 1, int(page.height) + 1, QImage.Format.Format_ARGB32)
    painter = _Recorder(img)
    try:
        canvas._zoom = 1.0
        rect = QRectF(0.0, 0.0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
        canvas._paint_page_crop_marks(painter, rect, page)
    finally:
        painter.end()
    left_x = canvas.pt_to_px(page.body_left)
    top_y = canvas.pt_to_px(page.section.mt)
    # The top-left mark ends at the text area's top-left corner.
    assert any(abs(x2 - left_x) < 0.5 and abs(y2 - top_y) < 0.5 for _x1, _y1, x2, y2 in lines)
    assert left_x > 100.0


# -- #649 W-06: justified lines start at the margin ------------------------------------


def _justified_lines():
    words = " ".join(["word"] * 120)
    body = f'<w:p><w:pPr><w:jc w:val="both"/></w:pPr><w:r><w:t>{words}</w:t></w:r></w:p>'
    canvas = WriterCanvasView(doc=read_docx(io.BytesIO(_docx(body))))
    frag = canvas.pagination.pages[0].regions[0].columns[0].fragments[0]
    return canvas, frag.lines


def test_justified_wrapped_lines_do_not_start_with_a_space(qapp) -> None:
    _canvas, lines = _justified_lines()
    assert len(lines) > 3
    for line in lines[1:-1]:
        assert line.portions[0].type.name == "TEXT"


def test_justified_line_with_narrowed_spaces_ends_at_the_margin(qapp) -> None:
    canvas, lines = _justified_lines()
    for line in lines[:-1]:
        geom = canvas._line_geometry(line)
        ink = [s for s in geom.slots if s.portion.type.name == "TEXT"]
        right = ink[-1].x + ink[-1].advance
        assert abs(right - geom.units_per_pt * line.width) < 0.6


# -- #649 W-02: strikethrough ------------------------------------------------------------

STRIKE = Path(__file__).parent / "docs" / "word" / "docx"
STRIKE = STRIKE / "libreoffice__tdf154751_dualStrikethrough.docx"


def _strike_lines(po_flags: dict) -> list[float]:
    from PySide6.QtGui import QFont
    from PySide6.QtGui import QPainter as _QPainter

    from atboffice.modules.writer.layout.portions import Portion, PortionType

    canvas = WriterCanvasView(doc=read_docx(io.BytesIO(_docx("<w:p/>"))))
    po = Portion(type=PortionType.TEXT, text="Asd", font_size=36.0, **po_flags)
    ys: list[float] = []

    class _Recorder(_QPainter):
        def drawLine(self, a, b=None):  # noqa: N802 - Qt name
            ys.append(a.y())

    img = QImage(200, 100, QImage.Format.Format_ARGB32)
    painter = _Recorder(img)
    try:
        canvas._draw_strike_decoration(painter, po, QFont("Arial"), QColor("black"), 0, 100, 80)
    finally:
        painter.end()
    return ys


def test_double_strike_draws_two_lines_and_single_strike_one(qapp) -> None:
    assert len(_strike_lines({"dstrike": True})) == 2
    assert len(_strike_lines({"strikethrough": True})) == 1


def test_dstrike_set_off_keeps_the_single_strike(qapp) -> None:
    # tdf154751: <w:strike/> followed by <w:dstrike w:val="0"/>; Word shows one line.
    doc = read_docx(STRIKE)
    run = doc.main.blocks[0].runs[0]
    assert run.r_pr.strike is True
    assert run.r_pr.dstrike is False


# -- #650 W-10: floating tables (w:tblpPr) --------------------------------------------------

_TBLP = (
    '<w:tblpPr w:leftFromText="180" w:rightFromText="180" w:vertAnchor="text" '
    'w:horzAnchor="margin" w:tblpXSpec="right" w:tblpY="200"/><w:tblOverlap w:val="never"/>'
)


def _floating_table_doc(tblp: str = _TBLP):
    words = " ".join(["word"] * 200)
    cells = "".join(f"<w:p><w:r><w:t>line {i}</w:t></w:r></w:p>" for i in range(3))
    body = (
        f'<w:tbl><w:tblPr>{tblp}<w:tblW w:w="2880" w:type="dxa"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="2880"/></w:tblGrid>'
        f"<w:tr><w:tc>{cells}</w:tc></w:tr></w:tbl>"
        f"<w:p><w:r><w:t>{words}</w:t></w:r></w:p>"
    )
    return read_docx(io.BytesIO(_docx(body)))


def test_floating_table_sits_at_its_position_and_text_wraps_beside_it(qapp) -> None:
    canvas = WriterCanvasView(doc=_floating_table_doc())
    page = canvas.pagination.pages[0]
    col = page.regions[0].columns[0]
    table_frag, para_frag = col.fragments
    tl = table_frag.table_layout
    # Right-aligned to the margin, 10 pt below the top of the following paragraph.
    assert abs(tl.x + tl.width - col.width) < 0.01
    assert abs(table_frag.top - 10.0) < 0.01
    assert para_frag.top == 0.0
    beside = [ln for ln in para_frag.lines if ln.top < table_frag.top + table_frag.height]
    below = [ln for ln in para_frag.lines if ln.top > table_frag.top + table_frag.height + 16]
    gap = 9.0  # rightFromText / leftFromText 180 twips
    assert beside and all(ln.width <= tl.x - gap + 0.01 for ln in beside)
    assert below and max(ln.width for ln in below) > tl.x + 50


def test_table_without_tblppr_still_flows_with_the_text(qapp) -> None:
    canvas = WriterCanvasView(doc=_floating_table_doc(tblp=""))
    col = canvas.pagination.pages[0].regions[0].columns[0]
    table_frag, para_frag = col.fragments
    assert table_frag.table_layout.x == 0.0
    assert para_frag.top >= table_frag.top + table_frag.height
    assert not canvas.pagination.pages[0].table_wrap_boxes


def test_floating_table_position_survives_a_save(qapp) -> None:
    doc = read_docx(io.BytesIO(write_docx(_floating_table_doc())))
    tbl_pr = doc.main.blocks[0].tbl_pr
    assert tbl_pr.tblp == {
        "leftFromText": "180",
        "rightFromText": "180",
        "vertAnchor": "text",
        "horzAnchor": "margin",
        "tblpXSpec": "right",
        "tblpY": "200",
    }
    assert tbl_pr.overlap == "never"


# -- #650 W-08: display equations ---------------------------------------------------------

_M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'


def _math_line(math: str, ppr: str = ""):
    doc = read_docx(io.BytesIO(_docx(f"<w:p>{ppr}{math}</w:p>")))
    col = WriterCanvasView(doc=doc).pagination.pages[0].regions[0].columns[0]
    return col, col.fragments[0].lines[0]


def _display(para_pr: str = "") -> str:
    return (
        f"<m:oMathPara {_M}>{para_pr}<m:oMath><m:r><m:t>a+b=c</m:t></m:r></m:oMath></m:oMathPara>"
    )


def test_display_equation_is_centred_in_a_left_aligned_paragraph(qapp) -> None:
    col, line = _math_line(_display())
    width = line.portions[0].width
    assert abs(line.indent_left - (col.width - width) / 2.0) < 0.5


def test_display_equation_keeps_its_own_left_alignment(qapp) -> None:
    _col, line = _math_line(_display('<m:oMathParaPr><m:jc m:val="left"/></m:oMathParaPr>'))
    assert line.indent_left == 0.0


def test_inline_equation_follows_the_paragraph_alignment(qapp) -> None:
    _col, line = _math_line(
        f"<w:r><w:t>Let </w:t></w:r><m:oMath {_M}><m:r><m:t>x=1</m:t></m:r></m:oMath>"
    )
    assert line.indent_left == 0.0


# -- #650 W-03: change bars beside tracked changes ---------------------------------------


def _change_bar_ink() -> tuple[list[int], list[int]]:
    """Inked rows in the change-bar column, beside the plain and the revised paragraph."""
    from atboffice.modules.writer.views.canvas_paint import CHANGE_BAR_GAP

    body = (
        "<w:p><w:r><w:t>Plain text</w:t></w:r></w:p>"
        '<w:p><w:r><w:t>Kept </w:t></w:r><w:ins w:id="1" w:author="Ann" '
        'w:date="2010-01-01T00:00:00Z"><w:r><w:t>added</w:t></w:r></w:ins></w:p>'
    )
    canvas = WriterCanvasView(doc=read_docx(io.BytesIO(_docx(body))))
    page = canvas.pagination.pages[0]
    col = page.regions[0].columns[0]
    img = QImage(int(page.width), int(page.height), QImage.Format.Format_ARGB32)
    img.setDotsPerMeterX(round(72 / 0.0254))
    img.setDotsPerMeterY(round(72 / 0.0254))
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    try:
        canvas.render_page_to_painter(painter, page)
    finally:
        painter.end()
    x = round(page.body_left - CHANGE_BAR_GAP)
    spans = []
    for frag in col.fragments:
        top = page.body_top + col.top + frag.top
        ys = range(int(top) + 1, int(top + frag.lines[0].height) - 1)
        spans.append([y for y in ys if QColor(img.pixel(x, y)).lightness() < 128])
    return spans[0], spans[1]


def test_revised_line_gets_a_change_bar_and_a_plain_line_does_not(qapp) -> None:
    plain, revised = _change_bar_ink()
    assert not plain
    assert len(revised) > 8


def test_inserted_run_portions_are_marked_revised(qapp) -> None:
    body = (
        '<w:p><w:r><w:t>Kept</w:t></w:r><w:ins w:id="1" w:author="Ann">'
        "<w:r><w:t>added</w:t></w:r></w:ins></w:p>"
    )
    col = WriterCanvasView(doc=read_docx(io.BytesIO(_docx(body)))).pagination.pages[0]
    portions = col.regions[0].columns[0].fragments[0].lines[0].portions
    marks = {p.text: p.revised for p in portions if p.text}
    assert marks == {"Kept": False, "added": True}


# -- #753 W-09: Webdings clip-art glyphs and empty VML picture containers ------------------

SDSD = (
    Path(__file__).resolve().parent
    / "docs"
    / "word"
    / "craft"
    / "openxml-sdk__8ebf4a8ee5a2__sdsd.docx"
)


def test_webdings_symbols_map_to_their_unicode_pictographs() -> None:
    from atboffice.modules.writer.layout.portions import map_symbol_char

    assert map_symbol_char("\uf045", "Webdings") == "\U0001f3dc"  # desert
    assert map_symbol_char("\uf04a", "Webdings") == "\U0001f3dd"  # desert island
    assert map_symbol_char("\uf049", "Webdings") == "\U0001f3d6"  # beach with umbrella
    assert map_symbol_char("\uf061", "Webdings") == "\u2714"
    assert map_symbol_char("\uf020", "Webdings") == " "


def test_empty_pict_takes_no_room_and_survives_save(qapp) -> None:
    from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions
    from atboffice.modules.writer.models.document import Paragraph

    body = "<w:p><w:r><w:t>a</w:t><w:pict></w:pict><w:pict/><w:t>b</w:t></w:r></w:p>"
    doc = read_docx(io.BytesIO(_docx(body)))
    para = next(b for b in doc.main.blocks if isinstance(b, Paragraph))
    pics = [it for it in para.runs if isinstance(it, PictureItem)]
    assert len(pics) == 2 and all(p.empty_container for p in pics)
    graphics = [p for p in decompose_paragraph_to_portions(para, doc) if p.data in pics]
    assert len(graphics) == 2
    assert all(p.width == 0.0 and p.ascent == 0.0 and not p.counts_for_height for p in graphics)

    out = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        assert z.read("word/document.xml").count(b"pict") >= 2


def test_sdsd_lays_out_on_three_lines_without_placeholders(qapp) -> None:
    """sdsd.docx: Word shows three lines of text and clip art, no picture boxes."""
    from atboffice.modules.writer.layout.pagination import paginate_document

    doc = read_docx(SDSD)
    runs = [it for b in doc.main.blocks for it in getattr(b, "runs", [])]
    pics = [it for it in runs if isinstance(it, PictureItem)]
    assert len(pics) == 4 and all(p.empty_container for p in pics)
    result = paginate_document(doc)
    assert result.total_pages == 1
    fragment = result.pages[0].regions[0].columns[0].fragments[0]
    assert len(fragment.lines) == 3


# -- #758 W-03: formatting-change balloons ---------------------------------------------

OVERLAP = (
    Path(__file__).resolve().parent
    / "docs"
    / "word"
    / "craft"
    / "libreoffice__afa3522eeb39__accept-all-overlap.docx"
)


def test_formatting_changes_get_margin_balloons(qapp, monkeypatch) -> None:
    canvas = WriterCanvasView(doc=read_docx(OVERLAP))
    assert canvas._comment_gutter_px() > 0
    page = canvas.pagination.pages[0]
    entries = canvas._format_change_balloons(page)
    assert entries and all(text.endswith(": 加粗") for _k, text, _a, _y in entries)
    anchors: list[float] = []
    real = canvas_paint_objects.stack_balloons

    def spy(tops, heights, top, bottom, gap):
        anchors.extend(tops)
        return real(tops, heights, top, bottom, gap)

    monkeypatch.setattr(canvas_paint_objects, "stack_balloons", spy)
    img = QImage(int(page.width) + 400, int(page.height) + 1, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    try:
        canvas._paint_comments(painter, QRectF(0, 0, page.width, page.height), page)
    finally:
        painter.end()
    assert len(anchors) == len(entries)


# -- #760 W-08: equations alone in a paragraph, n-ary limits and operator spacing -----

MATH_NARY = (
    Path(__file__).resolve().parent
    / "docs"
    / "word"
    / "craft"
    / "libreoffice__a28940fefb5f__math-nary.docx"
)
STRESS007 = (
    Path(__file__).resolve().parent
    / "docs"
    / "word"
    / "craft"
    / "poi__8bbbd34f1f14__stress007.docx"
)


def _text_ops(item) -> list:
    from atboffice.modules.writer.layout.math_layout import RenderText

    return [op for op in item.layout_box.render_ops if isinstance(op, RenderText)]


def test_equations_alone_in_a_paragraph_are_centred_display_math(qapp) -> None:
    """math-nary.docx: three m:oMath zones fill the paragraph, so Word centres them."""
    canvas = WriterCanvasView(doc=read_docx(MATH_NARY))
    col = canvas.pagination.pages[0].regions[0].columns[0]
    line = col.fragments[0].lines[0]
    width = sum(pt.width for pt in line.portions)
    assert abs(line.indent_left - (col.width - width) / 2.0) < 1.0


def test_integral_limits_sit_beside_the_operator_without_overlap(qapp) -> None:
    """Word sets integral limits beside the sign (m:intLim) and ∏/∑ limits under/over it."""
    from atboffice.modules.writer.layout.math_layout import layout_math_item
    from atboffice.modules.writer.layout.portions import measure_text_width
    from atboffice.modules.writer.models.omml import OfficeMathItem

    doc = read_docx(MATH_NARY)
    items = [it for it in doc.main.blocks[0].runs if isinstance(it, OfficeMathItem)]
    assert [it.nodes[0].lim_loc for it in items] == ["subSup", "undOvr", "undOvr"]
    item = items[0]
    layout_math_item(item, 12.0, "Liberation Serif")
    op, sub_sup = _text_ops(item)[0], _text_ops(item)[1:3]
    op_right = op.x + measure_text_width(op.text, op.font_size, op.font_family)
    assert all(t.x >= op_right for t in sub_sup)


def test_math_operators_get_word_spacing_and_glyphs_do_not_overlap(qapp) -> None:
    """stress007.docx: relations and binary signs get space; no two glyph runs overlap."""
    from atboffice.modules.writer.layout.math_layout import layout_math_item
    from atboffice.modules.writer.layout.portions import measure_text_width
    from atboffice.modules.writer.models.omml import MathRun, OfficeMathItem

    doc = read_docx(STRESS007)
    item = next(
        it
        for b in doc.main.blocks
        for it in getattr(b, "runs", [])
        if isinstance(it, OfficeMathItem)
    )
    layout_math_item(item, 12.0, "Liberation Serif")
    ops = sorted(_text_ops(item), key=lambda o: o.x)
    on_baseline = [o for o in ops if o.font_size == 12.0]
    for a, b in zip(on_baseline, on_baseline[1:], strict=False):
        assert a.x + measure_text_width(a.text, a.font_size, a.font_family) <= b.x + 0.01
    eq = next(o for o in ops if o.text == "=")
    before = max(
        o.x + measure_text_width(o.text, o.font_size, o.font_family) for o in ops if o.x < eq.x
    )
    assert eq.x - before >= 12.0 * 5 / 18 - 0.01
    lead = OfficeMathItem(nodes=[MathRun(text="-x")])
    layout_math_item(lead, 12.0, "Liberation Serif")
    assert _text_ops(lead)[0].x == 0.0  # a leading minus is unary: no space


def test_canvas_paints_math_at_the_layout_scale(qapp, monkeypatch) -> None:
    """Glyph positions use the canvas's points-to-pixels scale, as the text around them."""
    from atboffice.modules.writer.views import canvas_paint

    calls = []
    monkeypatch.setattr(canvas_paint, "paint_math", lambda *a, **k: calls.append(a))
    canvas = WriterCanvasView(doc=read_docx(MATH_NARY))
    canvas.resize(900, 700)
    image = QImage(900, 700, QImage.Format.Format_ARGB32)
    canvas.render(image)
    assert calls
    zoom, font_scale = calls[0][4], calls[0][5]
    assert abs(zoom - canvas.pt_to_px(1.0)) < 1e-6
    assert abs(zoom * font_scale - canvas._font_point_size(1.0)) < 1e-3
