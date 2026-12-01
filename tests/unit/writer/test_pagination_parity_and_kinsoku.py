# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for pagination bottom-margin slack, blank-page suppression, keepNext guard,
and CJK Kinsoku FORBIDDEN_LINE_ENDS line breaking (#483).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from atboffice.modules.writer.io import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import (
    FORBIDDEN_LINE_ENDS,
    layout_paragraph,
)
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TextItem,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.properties import (
    DocGridProperties,
    ParagraphProperties,
    RunProperties,
    SectionProperties,
    SpacingProperties,
)


def _page_texts(page) -> list[str]:
    out: list[str] = []
    for reg in page.regions:
        for col in reg.columns:
            for frag in col.fragments:
                if frag.lines:
                    out.append("".join(po.text or "" for ln in frag.lines for po in ln.portions))
    return out


def _page_line_count(page) -> int:
    return sum(
        len(frag.lines)
        for reg in page.regions
        for col in reg.columns
        for frag in col.fragments
        if frag.lines
    )


def test_multiple_line_spacing_bottom_margin_slack() -> None:
    """Last line with multiple spacing fits when its single-spaced height fits the body."""
    no_grid = DocGridProperties(type="default", line_pitch=0.0)
    sect = SectionProperties(
        pg_w=400.0, pg_h=200.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=no_grid
    )
    sp_double = SpacingProperties(
        line=2.0,
        line_rule="auto",
        line_explicit=True,
        line_rule_explicit=True,
        after=0.0,
        after_explicit=True,
    )
    # Measure one line at 2.0x spacing so we can set an exact body height.
    probe = Paragraph(
        runs=[TextItem("Line text")],
        p_pr=ParagraphProperties(sp=sp_double, widow_control=False),
    )
    pl = layout_paragraph(probe, container_width=360.0, section_props=sect)
    line_h = pl.lines[0].height  # 2.0 * single_h
    single_h = line_h / 2.0

    # Set body height = 2 * line_h + single_h + 1.0:
    # 3 lines full height = 3 * line_h > body_h, but 3rd line needs only single_h -> fits!
    body_h = 2.0 * line_h + single_h + 1.0
    doc = Document()
    doc.sect = SectionProperties(
        pg_w=400.0, pg_h=body_h + 40.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=no_grid
    )
    doc.main.blocks = [
        Paragraph(
            runs=[TextItem(f"Row {i}")],
            p_pr=ParagraphProperties(
                sp=SpacingProperties(
                    line=2.0,
                    line_rule="auto",
                    line_explicit=True,
                    line_rule_explicit=True,
                    after=0.0,
                    after_explicit=True,
                ),
                widow_control=False,
            ),
        )
        for i in range(3)
    ]

    res = paginate_document(doc)
    assert res.total_pages == 1
    assert _page_line_count(res.pages[0]) == 3

    # With exact line spacing of the same height, no slack is granted -> 3rd line overflows.
    for b in doc.main.blocks:
        b.p_pr.sp = SpacingProperties(
            line=line_h,
            line_rule="exact",
            line_explicit=True,
            line_rule_explicit=True,
            after=0.0,
            after_explicit=True,
        )
    res_exact = paginate_document(doc)
    assert res_exact.total_pages == 2


def test_multiple_line_spacing_slack_never_clips_inline_picture() -> None:
    """Bottom-margin slack must not allow an inline graphic to extend into the margin."""
    no_grid = DocGridProperties(type="default", line_pitch=0.0)
    doc = Document()
    pic = PictureItem(width=40.0, height=50.0)
    sp_double = SpacingProperties(
        line=2.0,
        line_rule="auto",
        line_explicit=True,
        line_rule_explicit=True,
        after=0.0,
        after_explicit=True,
    )
    p1 = Paragraph(
        runs=[TextItem("Header line")],
        p_pr=ParagraphProperties(sp=sp_double, widow_control=False),
    )
    p2 = Paragraph(
        runs=[pic],
        p_pr=ParagraphProperties(sp=sp_double, widow_control=False),
    )
    probe_sect = SectionProperties(
        pg_w=400.0, pg_h=300.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=no_grid
    )
    h1 = layout_paragraph(p1, 360.0, probe_sect).lines[0].height
    pl2 = layout_paragraph(p2, 360.0, probe_sect)
    pic_line = pl2.lines[0]
    # Picture sits on baseline (baseline == height for picture-only line); give less room than pic.
    body_h = h1 + pic_line.height - 10.0
    doc.sect = SectionProperties(
        pg_w=400.0, pg_h=body_h + 40.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=no_grid
    )
    doc.main.blocks = [p1, p2]

    res = paginate_document(doc)
    assert res.total_pages == 2


def test_docgrid_bottom_margin_slack() -> None:
    """On a document line grid, space below the centered text may extend into the bottom margin."""
    grid = DocGridProperties(type="lines", line_pitch=24.0)
    probe_sect = SectionProperties(
        pg_w=400.0, pg_h=200.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=grid
    )
    probe = Paragraph(
        runs=[TextItem("Grid line")],
        p_pr=ParagraphProperties(
            sp=SpacingProperties(line=1.0, line_rule="auto", after=0.0, after_explicit=True),
            widow_control=False,
        ),
    )
    ln = layout_paragraph(probe, 360.0, probe_sect).lines[0]
    text_bottom = (ln.baseline - ln.top) + ln.descent
    slack = ln.height - text_bottom
    assert slack > 1.0  # 24pt grid pitch around ~12pt text leaves real bottom slack

    # 3 lines take 72pt total, but 2*24 + text_bottom < 72pt. Set body_h slightly below 72pt.
    body_h = 2.0 * ln.height + text_bottom + 0.5
    assert body_h < 3.0 * ln.height - 0.5

    doc = Document()
    doc.sect = SectionProperties(
        pg_w=400.0, pg_h=body_h + 40.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, doc_grid=grid
    )
    doc.main.blocks = [
        Paragraph(
            runs=[TextItem(f"Grid {i}")],
            p_pr=ParagraphProperties(
                sp=SpacingProperties(line=1.0, line_rule="auto", after=0.0, after_explicit=True),
                widow_control=False,
            ),
        )
        for i in range(3)
    ]

    res = paginate_document(doc)
    assert res.total_pages == 1
    assert _page_line_count(res.pages[0]) == 3


def test_trailing_empty_section_break_paragraph_suppresses_blank_page() -> None:
    """An empty section-break paragraph overflowing a full page does not create a blank page."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=120.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    # Body height = 80pt. Fill page 1 with 5 lines (~78pt) so a 6th empty paragraph overflows.
    fillers = [
        Paragraph(
            runs=[TextItem(f"Fill {i}")],
            p_pr=ParagraphProperties(
                sp=SpacingProperties(line=16.0, line_rule="exact", after=0.0, after_explicit=True)
            ),
        )
        for i in range(5)
    ]
    # Section 0 ends on an empty paragraph with sect_type="nextPage" for section 1.
    empty_sect_end = Paragraph(
        runs=[],
        sect=SectionProperties(
            pg_w=400.0, pg_h=120.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0, sect_type="nextPage"
        ),
        p_pr=ParagraphProperties(
            sp=SpacingProperties(line=16.0, line_rule="exact", after=0.0, after_explicit=True),
            # Word also ignores pageBreakBefore on an empty section-break paragraph.
            page_break_before=True,
        ),
    )
    sec1_para = Paragraph(runs=[TextItem("Chapter 1")])
    doc.main.blocks = [*fillers, empty_sect_end, sec1_para]

    res = paginate_document(doc)
    assert res.total_pages == 2
    assert "Chapter 1" in "".join(_page_texts(res.pages[1]))


def test_word_2010_compat_trailing_hard_page_break_suppressed_and_parsed(tmp_path: Path) -> None:
    """Word 2010+ (compat >= 14) suppresses blank page from trailing hard page break."""
    doc = Document()
    doc.settings["compat"] = 15
    doc.main.blocks = [
        Paragraph(runs=[TextItem("End of section 1"), BreakItem("page")]),
    ]
    res_modern = paginate_document(doc)
    assert res_modern.total_pages == 1

    # Before a nextPage section, trailing page break in section 0 makes 2 pages (not 3).
    p_end = Paragraph(
        runs=[TextItem("End of section 1"), BreakItem("page")],
        sect=SectionProperties(sect_type="nextPage"),
    )
    doc.main.blocks = [p_end, Paragraph(runs=[TextItem("Section 2")])]
    res_two_sect = paginate_document(doc)
    assert res_two_sect.total_pages == 2

    # Legacy compat mode (< 14) keeps the extra page from trailing page break.
    doc.settings["compat"] = 12
    doc.main.blocks = [Paragraph(runs=[TextItem("End"), BreakItem("page")])]
    res_legacy = paginate_document(doc)
    assert res_legacy.total_pages == 2

    # Verify DocxReader parses w:compatSetting[@w:name="compatibilityMode"] as int.
    docx_path = tmp_path / "compat15.docx"
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(docx_path, "w") as zf:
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
            '<Override PartName="/word/settings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.settings+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" '
            'Target="settings.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="{w_ns}"><w:body>'
            f'<w:p><w:r><w:t>Hello</w:t><w:br w:type="page"/></w:r></w:p>'
            f"</w:body></w:document>",
        )
        zf.writestr(
            "word/settings.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:settings xmlns:w="{w_ns}"><w:compat>'
            f'<w:compatSetting w:name="compatibilityMode" '
            f'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'
            f"</w:compat></w:settings>",
        )
    loaded = read_docx(docx_path)
    assert loaded.settings.get("compat") == 15
    assert paginate_document(loaded).total_pages == 1


def test_keep_next_rollback_never_empties_first_page() -> None:
    """When keep_chain[0] is already first on a page, rollback must not empty that page."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=120.0, mt=20.0, mb=20.0, ml=20.0, mr=20.0)
    # Body height = 80pt. Heading is first on page 1 (20pt, keep_next=True), followed by a
    # 4-line keep_lines paragraph (80pt) that cannot fit in the remaining 60pt.
    heading = Paragraph(
        runs=[TextItem("Standalone Top Heading")],
        p_pr=ParagraphProperties(
            keep_next=True,
            sp=SpacingProperties(line=20.0, line_rule="exact", after=0.0, after_explicit=True),
        ),
    )
    tall_body = Paragraph(
        runs=[
            TextItem("Line A"),
            BreakItem("textWrapping"),
            TextItem("Line B"),
            BreakItem("textWrapping"),
            TextItem("Line C"),
            BreakItem("textWrapping"),
            TextItem("Line D"),
        ],
        p_pr=ParagraphProperties(
            keep_lines=True,
            sp=SpacingProperties(line=20.0, line_rule="exact", after=0.0, after_explicit=True),
        ),
    )
    doc.main.blocks = [heading, tall_body]

    res = paginate_document(doc)
    assert res.total_pages == 2
    # Page 1 must NOT be emptied!
    assert len(res.pages[0].regions[0].columns[0].fragments) == 1
    assert "Standalone Top Heading" in "".join(_page_texts(res.pages[0]))
    assert "Line A" in "".join(_page_texts(res.pages[1]))


def test_kinsoku_forbidden_line_ends_pulled_to_next_line() -> None:
    """FORBIDDEN_LINE_ENDS characters (e.g. “ （ 《) must not sit stranded at a wrapped line end."""
    doc = Document()
    # 10pt CJK ideographs are 10pt each. Width=55pt fits 5 CJK chars, so in "一二三四（五六）"
    # char index 4 is "（" which would otherwise sit at the end of line 1.
    p = Paragraph(
        runs=[TextItem("一二三四（五六）", r_pr=RunProperties(sz=10.0, font="SimSun"))],
    )
    pl = layout_paragraph(p, container_width=55.0, section_props=doc.sect, doc=doc)
    assert len(pl.lines) >= 2
    line1_text = "".join(po.text for po in pl.lines[0].portions)
    line2_text = "".join(po.text for po in pl.lines[1].portions)
    assert line1_text[-1] not in FORBIDDEN_LINE_ENDS
    assert line1_text == "一二三四"
    assert line2_text.startswith("（五")

    # Consecutive forbidden line-end punctuation ("“《") are pulled together to line 2.
    # Width=50pt fits "一二三“《" (~44.4pt) while "财" (+10pt) overflows, triggering rollback.
    p2 = Paragraph(
        runs=[TextItem("一二三“《财报》”", r_pr=RunProperties(sz=10.0, font="SimSun"))],
    )
    pl2 = layout_paragraph(p2, container_width=50.0, section_props=doc.sect, doc=doc)
    assert len(pl2.lines) >= 2
    l1 = "".join(po.text for po in pl2.lines[0].portions)
    l2 = "".join(po.text for po in pl2.lines[1].portions)
    assert l1[-1] not in FORBIDDEN_LINE_ENDS
    assert l1 == "一二三"
    assert l2.startswith("“《财")

    # Narrow container with only a forbidden line-end char must still terminate without looping.
    p_narrow = Paragraph(
        runs=[TextItem("（中）", r_pr=RunProperties(sz=10.0, font="SimSun"))],
    )
    pl_narrow = layout_paragraph(p_narrow, container_width=10.0, section_props=doc.sect, doc=doc)
    assert "".join(po.text for ln in pl_narrow.lines for po in ln.portions) == "（中）"
