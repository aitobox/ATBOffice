# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# ruff: noqa: E501
"""Regression tests for TASK-BFC-03: Quire page background, wpg:wgp spacing, subscript & symbols."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFontInfo, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import (
    PortionType,
    decompose_paragraph_to_portions,
    layout_paragraph,
    map_symbol_char,
)
from atboffice.modules.writer.models.document import Paragraph, SymbolItem
from atboffice.modules.writer.models.styles import resolve_r_props_readonly
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.shape_painter import layout_shape_text


def _build_docx_bytes(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/settings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
            '<Override PartName="/word/header1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        for name, content in parts.items():
            zf.writestr(name, content.encode("utf-8"))
    return buf.getvalue()


def _full_corpus_word_dir() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        cand = parent / "tests" / "docs" / "full_corpus" / "word"
        if cand.is_dir():
            return cand
        git_marker = parent / ".git"
        if git_marker.is_file():
            txt = git_marker.read_text(encoding="utf-8", errors="ignore").strip()
            if txt.lower().startswith("gitdir:"):
                gitdir = Path(txt.split(":", 1)[1].strip())
                # <main_repo>/.git/worktrees/<name> -> <main_repo>
                for gp in gitdir.parents:
                    if gp.name == ".git":
                        cand2 = gp.parent / "tests" / "docs" / "full_corpus" / "word"
                        if cand2.is_dir():
                            return cand2
    return None


# ---------------------------------------------------------------------------
# 1. w:background solid & VML gradient page fills
# ---------------------------------------------------------------------------


def test_w_background_vml_gradient_parsed_and_painted(qapp) -> None:
    """w:background + v:background/v:fill gradient parses into DmlFill and paints non-white page."""
    docx_bytes = _build_docx_bytes(
        {
            "word/_rels/document.xml.rels": (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
                "</Relationships>"
            ),
            "word/settings.xml": (
                '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:displayBackgroundShape/>"
                "</w:settings>"
            ),
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:v="urn:schemas-microsoft-com:vml" '
                'xmlns:o="urn:schemas-microsoft-com:office:office">'
                '<w:background w:color="B6DDE8">'
                '<v:background id="_x0000_s1025" fillcolor="#b6dde8">'
                '<v:fill color2="fill darken(118)" angle="-45" method="linear sigma" type="gradient"/>'
                "</v:background>"
                "</w:background>"
                "<w:body><w:p><w:r><w:t>Aqua gradient</w:t></w:r></w:p>"
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
                "</w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    assert "background" in doc.keep
    assert doc.background is not None
    assert doc.background.kind == "gradient"
    assert len(doc.background.stops) == 2
    assert doc.background.stops[0][1] == "#B6DDE8"
    assert doc.background.stops[1][1] == "#54666B"
    assert doc.background.angle == pytest.approx(315.0)

    view = WriterCanvasView()
    view.set_document(doc)
    page = view.pagination.pages[0]
    img = QImage(300, 400, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    painter.scale(300.0 / page.width, 400.0 / page.height)
    view.render_page_to_painter(painter, page)
    painter.end()

    c_bl = img.pixelColor(20, 380)
    c_tr = img.pixelColor(280, 20)
    # Bottom-left should be light aqua (#B6DDE8-ish), top-right darker aqua (#54666B-ish), neither white
    assert c_bl.blue() > c_bl.red() + 20
    assert c_tr.red() < 140
    assert c_bl.red() > c_tr.red() + 40


def test_w_background_solid_and_display_toggle(qapp) -> None:
    """Solid w:background paints page fill, and displayBackgroundShape=False suppresses it."""
    docx_bytes = _build_docx_bytes(
        {
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:background w:color="92D050"/>'
                "<w:body><w:p><w:r><w:t>Green page</w:t></w:r></w:p>"
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
                "</w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    assert doc.background is not None
    assert doc.background.kind == "solid"
    assert doc.background.color == "#92D050"

    view = WriterCanvasView()
    view.set_document(doc)
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    view._paint_page_background(p, QRectF(0, 0, 200, 200))
    p.end()
    assert img.pixelColor(100, 100).name().upper() == "#92D050"

    doc.settings["displayBackgroundShape"] = False
    img2 = QImage(200, 200, QImage.Format.Format_ARGB32)
    p2 = QPainter(img2)
    view._paint_page_background(p2, QRectF(0, 0, 200, 200))
    p2.end()
    assert img2.pixelColor(100, 100).name().upper() == "#FFFFFF"


def test_w_background_vml_radial(qapp) -> None:
    """VML gradientRadial parses center focusposition and outer/inner stops."""
    docx_bytes = _build_docx_bytes(
        {
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:v="urn:schemas-microsoft-com:vml">'
                '<w:background w:color="FFFF00">'
                '<v:background id="_x0000_s1025" fillcolor="yellow">'
                '<v:fill color2="#00b050" focusposition=".5,.5" type="gradientRadial"/>'
                "</v:background>"
                "</w:background>"
                "<w:body><w:p><w:r><w:t>Radial</w:t></w:r></w:p></w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    assert doc.background is not None
    assert doc.background.kind == "gradient"
    assert doc.background.grad_type == "circle"
    assert doc.background.stops[0][1] == "#00B050"
    assert doc.background.stops[1][1] == "#FFFF00"


# ---------------------------------------------------------------------------
# 2. wpg:wgp group shape paragraph spacing & grid snapping
# ---------------------------------------------------------------------------


def test_wpg_groupshape_paragraphs_fit_without_double_spacing_or_grid_snap(qapp) -> None:
    """Text box inside wpg:wgp must not double-count space_after or snap to 15.6pt docGrid."""
    paras_xml = "".join(
        f'<w:p><w:pPr><w:jc w:val="{jc}"/><w:rPr><w:sz w:val="32"/></w:rPr></w:pPr>'
        f'<w:r><w:rPr><w:sz w:val="32"/></w:rPr><w:t>{txt}</w:t></w:r></w:p>'
        for jc, txt in [
            ("left", "Para adjustments:"),
            ("right", "Right"),
            ("left", "No adjastment"),
            ("center", "Center"),
            ("left", "No adjastment"),
            (
                "both",
                "Justified Justified Justified Justified Justified Justified Justified Justified Justified",
            ),
            ("left", "No adjastment"),
        ]
    )
    docx_bytes = _build_docx_bytes(
        {
            "word/_rels/document.xml.rels": (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                "</Relationships>"
            ),
            "word/styles.xml": (
                '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:docDefaults>"
                '<w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>'
                '<w:pPrDefault><w:pPr><w:spacing w:after="200" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
                "</w:docDefaults>"
                '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
                "</w:styles>"
            ),
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
                'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
                "<w:body><w:p><w:r><w:drawing>"
                '<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
                '<wp:simplePos x="0" y="0"/>'
                '<wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH>'
                '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
                '<wp:extent cx="6298388" cy="3942893"/>'
                '<wp:docPr id="3" name="Group 3"/>'
                '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">'
                "<wpg:wgp><wpg:cNvGrpSpPr/><wpg:grpSpPr><a:xfrm>"
                '<a:off x="0" y="0"/><a:ext cx="6298388" cy="3942893"/>'
                '<a:chOff x="0" y="0"/><a:chExt cx="6298388" cy="3291840"/>'
                "</a:xfrm></wpg:grpSpPr>"
                '<wps:wsp><wps:cNvPr id="1" name="Rectangle 1"/><wps:cNvSpPr/>'
                '<wps:spPr><a:xfrm><a:off x="307217" y="321869"/><a:ext cx="5391302" cy="2779776"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
                f"<wps:txbx><w:txbxContent>{paras_xml}</w:txbxContent></wps:txbx>"
                '<wps:bodyPr lIns="91440" tIns="45720" rIns="91440" bIns="45720" anchor="t"/>'
                "</wps:wsp></wpg:wgp></a:graphicData></a:graphic>"
                "</wp:anchor></w:drawing></w:r></w:p>"
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:docGrid w:linePitch="360"/></w:sectPr>'
                "</w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    group = doc.main.blocks[0].runs[0]
    rect1 = group.children[0].item
    tbs = layout_shape_text(rect1, doc)
    avail_h = rect1.height - rect1.insets[1] - rect1.insets[3]
    content_h = getattr(rect1, "_text_content_height", 9999.0)
    assert content_h <= avail_h
    assert tbs[-1].y + tbs[-1].layout.height <= rect1.height - rect1.insets[3]
    # Gap between P0 and P1 must be 10pt (collapsed), NOT 20pt (double-counted)
    p0_bottom = tbs[0].y + tbs[0].layout.height
    assert tbs[1].y - p0_bottom == pytest.approx(10.0, abs=0.1)


# ---------------------------------------------------------------------------
# 3. Subscript character-style sizing/position, symbol fallback, header framePr
# ---------------------------------------------------------------------------


def test_symbol_mapping_and_portions_fallback() -> None:
    """Symbol PUA codes F0B7 (•), F0D3 (©), F062 (β) map cleanly without PUA or □ tofu."""
    assert map_symbol_char("\uf0b7", "Symbol") == "•"
    assert map_symbol_char("\uf0d3", "Symbol") == "©"
    assert map_symbol_char("\uf062", "Symbol") == "β"
    assert map_symbol_char("\uf0d2", "Symbol") == "®"
    assert map_symbol_char("\uf0d4", "Symbol") == "™"

    p = Paragraph(
        runs=[
            SymbolItem(font="Symbol", char="\uf0b7"),
            SymbolItem(font="Symbol", char="\uf0d3"),
            SymbolItem(font="Symbol", char="\uf062"),
        ]
    )
    portions = [po for po in decompose_paragraph_to_portions(p) if po.type is PortionType.TEXT]
    assert [po.text for po in portions] == ["•", "©", "β"]
    for po in portions:
        assert "symbol" not in po.font_family.lower()


def test_char_style_subscript_size_position_and_sans_font(qapp) -> None:
    """CharSize48 style resolves 48pt size, -12pt shift, and sans-serif font (not Tinos)."""
    docx_bytes = _build_docx_bytes(
        {
            "word/_rels/document.xml.rels": (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                "</Relationships>"
            ),
            "word/styles.xml": (
                '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
                '<w:rPr><w:rFonts w:ascii="Liberation Sans" w:hAnsi="Liberation Sans" w:cs="Arial"/><w:sz w:val="24"/></w:rPr>'
                "</w:style>"
                '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/></w:style>'
                '<w:style w:type="character" w:customStyle="1" w:styleId="CharSize48"><w:name w:val="CharSize48"/>'
                '<w:basedOn w:val="DefaultParagraphFont"/>'
                '<w:rPr><w:rFonts w:cs="Times New Roman"/><w:position w:val="0"/><w:sz w:val="96"/></w:rPr>'
                "</w:style>"
                '<w:style w:type="character" w:customStyle="1" w:styleId="SubStyle"><w:name w:val="SubStyle"/>'
                '<w:basedOn w:val="DefaultParagraphFont"/>'
                '<w:rPr><w:position w:val="-16"/><w:sz w:val="24"/></w:rPr>'
                "</w:style>"
                "</w:styles>"
            ),
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p>"
                "<w:r><w:t>Base</w:t></w:r>"
                '<w:r><w:rPr><w:rStyle w:val="CharSize48"/><w:position w:val="-24"/></w:rPr><w:t>Subscript</w:t></w:r>'
                '<w:r><w:rPr><w:rStyle w:val="SubStyle"/><w:position w:val="0"/></w:rPr><w:t>Reset</w:t></w:r>'
                "</w:p></w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    p = doc.main.blocks[0]
    rp_sub = resolve_r_props_readonly(doc, p, p.runs[1])
    assert rp_sub.sz == pytest.approx(48.0)
    assert rp_sub.position == pytest.approx(-12.0)
    assert rp_sub.font == "Liberation Sans"

    # Explicit w:position="0" must override inherited -8pt from SubStyle
    rp_reset = resolve_r_props_readonly(doc, p, p.runs[2])
    assert rp_reset.position == pytest.approx(0.0)

    pl = layout_paragraph(p, container_width=500.0, doc=doc, is_page_top=True)
    sub_po = [po for po in pl.lines[0].portions if po.text == "Subscript"][0]
    assert sub_po.font_size == pytest.approx(48.0)
    assert sub_po.baseline_shift == pytest.approx(-12.0)

    view = WriterCanvasView()
    view.set_document(doc)
    font, _fm = view._get_font_and_metrics("Liberation Sans", 48.0)
    resolved_fam = QFontInfo(font).family()
    assert resolved_fam in ("Liberation Sans", "Arial", "Carlito", "Arimo", "Helvetica")
    assert resolved_fam != "Tinos"


def test_header_frame_pr_positions_banner_on_page(qapp) -> None:
    """Header paragraph with w:framePr vAnchor='page' y='10081' lays out at y=504.05pt, not header top."""
    docx_bytes = _build_docx_bytes(
        {
            "word/_rels/document.xml.rels": (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
                "</Relationships>"
            ),
            "word/header1.xml": (
                '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:p><w:pPr>"
                '<w:framePr w:wrap="none" w:vAnchor="page" w:hAnchor="page" w:xAlign="center" w:y="10081"/>'
                '<w:jc w:val="center"/>'
                "</w:pPr><w:r><w:t>T3 Print Test Suite:</w:t></w:r></w:p>"
                "</w:hdr>"
            ),
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                "<w:body><w:p><w:r><w:t>Body text</w:t></w:r></w:p>"
                '<w:sectPr><w:headerReference w:type="default" r:id="rId7"/>'
                '<w:pgSz w:w="12240" w:h="15840"/>'
                '<w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:header="720" w:footer="720"/>'
                "</w:sectPr></w:body></w:document>"
            ),
        }
    )
    doc = read_docx(docx_bytes)
    res = paginate_document(doc)
    hdr = res.pages[0].header
    assert hdr is not None
    assert len(hdr.fragments) == 0
    assert len(hdr.float_boxes) == 1
    fb = hdr.float_boxes[0]
    assert fb.y == pytest.approx(10081.0 / 20.0, abs=0.1)
    assert fb.x == pytest.approx((612.0 - fb.w) / 2.0, abs=0.5)


# ---------------------------------------------------------------------------
# 4. Real full_corpus documents (skipped when gitignored corpus isn't present)
# ---------------------------------------------------------------------------


def test_full_corpus_bfc03_documents(qapp) -> None:
    """Verify the 4 real full_corpus Word documents when available locally."""
    corpus = _full_corpus_word_dir()
    if corpus is None:
        pytest.skip("full_corpus word directory not present")

    # 1. Aqua diagonal gradient background
    doc_bg = read_docx(corpus / "openxml-sdk__9bf2e1cea171__background - aqua diagonal.docx")
    assert doc_bg.background is not None
    assert doc_bg.background.kind == "gradient"

    # 2. wpg:wgp group shape fits all 7 visible paragraphs inside Rectangle 1
    doc_grp = read_docx(corpus / "libreoffice__079acb5bac80__dml-groupshape-paraadjust.docx")
    rect1 = doc_grp.main.blocks[0].runs[0].children[1].item
    tbs = layout_shape_text(rect1, doc_grp)
    # 7 visible paragraphs (8th is empty), P6 "No adjastment" must be inside bottom inset
    no_adj_tb = tbs[-2]
    assert no_adj_tb.y + no_adj_tb.layout.height <= rect1.height - rect1.insets[3]

    # 3. Subscript char style size & position
    doc_sub = read_docx(corpus / "libreoffice__0f00bf3cd83c__tdf99602_subscript_charStyleSize.docx")
    p_sub = doc_sub.main.blocks[0]
    rp_sub = resolve_r_props_readonly(doc_sub, p_sub, p_sub.runs[1])
    assert rp_sub.sz == pytest.approx(48.0)
    assert rp_sub.position == pytest.approx(-12.0)

    # 4. Complex2010 symbols (•, ©, β) and header framePr banner position
    doc_c = read_docx(corpus / "openxml-sdk__c2b7024786e1__complex2010.docx")
    sym_chars: list[str] = []
    for b in doc_c.main.blocks:
        if isinstance(b, Paragraph):
            for po in decompose_paragraph_to_portions(b, doc_c):
                if po.type is PortionType.TEXT and isinstance(po.data, SymbolItem):
                    sym_chars.append(po.text)
    assert "•" in sym_chars
    assert "©" in sym_chars
    assert "β" in sym_chars

    res_c = paginate_document(doc_c)
    hdr1 = res_c.pages[0].header
    assert hdr1 is not None and len(hdr1.float_boxes) == 1
    assert hdr1.float_boxes[0].y == pytest.approx(504.05, abs=0.5)
