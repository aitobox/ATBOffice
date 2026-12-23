# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Fonts inherited through docDefaults and styles, and the hyphen tab leader (#869)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import all_paragraphs, plain_text
from atboffice.modules.writer.views.canvas_paint import CanvasPaintMixin

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "docs/word/craft/openxml-sdk__c2b7024786e1__complex2010.docx"
)
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _docx(normal_fonts: str = "", body_fonts: str = "", run_fonts: str = "") -> bytes:
    def fonts(face: str) -> str:
        return f'<w:rPr><w:rFonts w:ascii="{face}" w:hAnsi="{face}"/></w:rPr>' if face else ""

    styles = (
        f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault>{fonts("Times New Roman")}'
        '</w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" '
        f'w:styleId="Normal"><w:name w:val="Normal"/>{fonts(normal_fonts)}</w:style>'
        '<w:style w:type="paragraph" w:styleId="BodyText"><w:name w:val="Body Text"/>'
        f'<w:basedOn w:val="Normal"/>{fonts(body_fonts)}</w:style></w:styles>'
    )
    document = (
        f'<w:document xmlns:w="{W}"><w:body><w:p><w:pPr><w:pStyle w:val="BodyText"/></w:pPr>'
        f"<w:r>{fonts(run_fonts)}<w:t>body</w:t></w:r></w:p></w:body></w:document>"
    )
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    ct = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{pkg}/content-types"><Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{ct}.document.main+xml"/>'
            f'<Override PartName="/word/styles.xml" ContentType="{ct}.styles+xml"/></Types>',
        )
        z.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
            f'Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        z.writestr(
            "word/_rels/document.xml.rels",
            f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
            f'Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        )
        z.writestr("word/styles.xml", styles)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


def _faces(doc, para) -> set[str]:
    layout = layout_paragraph(p=para, container_width=450.0, section_props=doc.sect, doc=doc)
    return {po.font_family for ln in layout.lines for po in ln.portions if po.text.strip()}


@pytest.mark.parametrize(
    ("normal", "body", "run", "expected"),
    [
        ("", "", "", "Times New Roman"),
        ("Arial", "", "", "Arial"),
        ("Arial", "Tahoma", "", "Tahoma"),
        ("Arial", "Tahoma", "Verdana", "Verdana"),
    ],
)
def test_font_inheritance_from_doc_defaults_to_run(qapp, normal, body, run, expected):
    doc = read_docx(_docx(normal, body, run))
    assert _faces(doc, doc.main.blocks[0]) == {expected}


def test_complex2010_body_text_uses_the_face_its_style_names(qapp):
    # docDefaults say Times New Roman, but Body Text sets Tahoma, which is what Word shows.
    doc = read_docx(FIXTURE)
    para = next(p for p in all_paragraphs(doc) if "formatted using Times" in plain_text(p))
    assert _faces(doc, para) == {"Tahoma"}


class _Canvas(CanvasPaintMixin):
    def pt_to_px(self, pt: float) -> float:
        return pt * 96.0 / 72.0


def _dash_runs(x1: float = 5.0, x2: float = 195.0) -> tuple[list[tuple[int, int]], set[int]]:
    """Ink runs (first, last column) and inked rows of a hyphen leader on a baseline of 30."""
    image = QImage(200, 40, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    fm = QFontMetricsF(QFont("Arial", 12))
    _Canvas()._paint_tab_leader(painter, "hyphen", x1, x2, 30.0, fm, QColor("black"))
    painter.end()
    ink = {
        (x, y) for x in range(200) for y in range(40) if image.pixelColor(x, y).lightness() < 128
    }
    cols = sorted({x for x, _y in ink})
    runs: list[tuple[int, int]] = []
    for x in cols:
        if runs and x == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], x)
        else:
            runs.append((x, x))
    return runs, {y for _x, y in ink}


def test_tab_leader_hyphens_sit_at_mid_x_height(qapp):
    runs, rows = _dash_runs()
    fm = QFontMetricsF(QFont("Arial", 12))
    assert all(30 - fm.xHeight() < y < 30 - 1 for y in rows)
    expected = 190.0 / fm.horizontalAdvance("-")
    assert expected - 2 <= len(runs) <= expected + 1
    assert all(last > first for first, last in runs)  # dashes, not dots


def test_tab_leader_shorter_than_a_hyphen_draws_nothing(qapp):
    assert _dash_runs(5.0, 7.0) == ([], set())
