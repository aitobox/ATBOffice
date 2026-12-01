# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for #486: nested complex field stack, TOC HYPERLINK conversion,
w:pgNum / w:ptab / w:ffData parsing, and page-aware STYLEREF."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Story,
    TabItem,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.field import update_fields
from atboffice.modules.writer.models.properties import (
    ParagraphProperties,
    SectionProperties,
)

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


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


def test_nested_toc_hyperlink_pageref_and_roundtrip(tmp_path: Path) -> None:
    """Complex TOC -> HYPERLINK -> PAGEREF converts link runs and preserves field XML on save."""
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        f"  <w:p>"
        f'    <w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'    <w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" </w:instrText></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'    <w:r><w:instrText xml:space="preserve"> HYPERLINK \\l "_Toc101" </w:instrText></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"    <w:r><w:t>Chapter One</w:t></w:r>"
        f"    <w:r><w:tab/></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'    <w:r><w:instrText xml:space="preserve"> PAGEREF _Toc101 \\h </w:instrText></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"    <w:r><w:t>99</w:t></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f"  </w:p>"
        f'  <w:p><w:r><w:br w:type="page"/></w:r></w:p>'
        f"  <w:p>"
        f'    <w:bookmarkStart w:id="1" w:name="_Toc101"/>'
        f"    <w:r><w:t>Chapter One Target</w:t></w:r>"
        f'    <w:bookmarkEnd w:id="1"/>'
        f"  </w:p>"
        f"</w:body></w:document>"
    )
    in_path = tmp_path / "toc.docx"
    out_path = tmp_path / "toc_out.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml))

    doc = read_docx(str(in_path))
    p0 = doc.main.blocks[0]
    assert isinstance(p0, Paragraph)
    # Visible text has no leaked instrText
    txt = plain_text(p0)
    assert "HYPERLINK" not in txt
    assert "PAGEREF" not in txt
    assert "Chapter One" in txt

    # Display run inside HYPERLINK has clickable r_pr.link with anchor
    ch_run = next(r for r in p0.runs if isinstance(r, TextItem) and r.text == "Chapter One")
    assert ch_run.r_pr.link is not None
    assert ch_run.r_pr.link["anchor"] == "_Toc101"
    assert ch_run.r_pr.link["from_field"] is True

    # Paginate & update fields: inner PAGEREF resolves to page 2 without wiping Chapter One
    res = paginate_document(doc)
    update_fields(doc, res)
    assert "Chapter One" in plain_text(p0)
    assert any(isinstance(r, TextItem) and r.text == "2" for r in p0.runs)

    # Save & verify original complex field structure is preserved (no duplicate <w:hyperlink>)
    write_docx(doc, str(out_path))
    with ZipFile(out_path) as zf:
        out_xml = zf.read("word/document.xml").decode("utf-8")
    assert "HYPERLINK" in out_xml
    assert "<w:hyperlink" not in out_xml

    doc2 = read_docx(str(out_path))
    p0_rt = doc2.main.blocks[0]
    assert isinstance(p0_rt, Paragraph)
    ch_rt = next(r for r in p0_rt.runs if isinstance(r, TextItem) and r.text == "Chapter One")
    assert ch_rt.r_pr.link["anchor"] == "_Toc101"


def test_nested_field_in_instr_does_not_leak_instr_text(tmp_path: Path) -> None:
    """Nested field inside an outer instruction (e.g. IF { PAGE } ...) never leaks instrText."""
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        f"  <w:p>"
        f'    <w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'    <w:r><w:instrText xml:space="preserve"> IF </w:instrText></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f"    <w:r><w:instrText>PAGE</w:instrText></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"    <w:r><w:t>1</w:t></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f'    <w:r><w:instrText xml:space="preserve"> = 1 "Yes" "No" </w:instrText></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"    <w:r><w:t>Yes</w:t></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f"  </w:p>"
        f"</w:body></w:document>"
    )
    in_path = tmp_path / "nested_instr.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml))
    doc = read_docx(str(in_path))
    p0 = doc.main.blocks[0]
    assert isinstance(p0, Paragraph)
    assert plain_text(p0).strip() == "Yes"


def test_pgnum_ptab_and_ffdata_roundtrip(tmp_path: Path) -> None:
    """Parse and round-trip w:pgNum, w:ptab, and w:ffData (checkbox & dropdown)."""
    document_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        f"  <w:p>"
        f"    <w:r><w:t>Page </w:t></w:r>"
        f"    <w:r><w:pgNum/></w:r>"
        f'    <w:r><w:ptab w:alignment="right" w:relativeTo="margin" w:leader="dot"/></w:r>'
        f"    <w:r><w:t>Right</w:t></w:r>"
        f"  </w:p>"
        f"  <w:p>"
        f'    <w:r><w:fldChar w:fldCharType="begin">'
        f"      <w:ffData>"
        f'        <w:name w:val="Check1"/>'
        f"        <w:checkBox>"
        f'<w:size w:val="24"/><w:default w:val="0"/><w:checked w:val="1"/>'
        f"</w:checkBox>"
        f"      </w:ffData>"
        f"    </w:fldChar></w:r>"
        f"    <w:r><w:instrText> FORMCHECKBOX </w:instrText></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f'    <w:r><w:fldChar w:fldCharType="begin">'
        f"      <w:ffData>"
        f'        <w:name w:val="Drop1"/>'
        f"        <w:ddList>"
        f'          <w:result w:val="1"/>'
        f'          <w:listEntry w:val="Alpha"/>'
        f'          <w:listEntry w:val="Beta"/>'
        f"        </w:ddList>"
        f"      </w:ffData>"
        f"    </w:fldChar></w:r>"
        f"    <w:r><w:instrText> FORMDROPDOWN </w:instrText></w:r>"
        f'    <w:r><w:fldChar w:fldCharType="end"/></w:r>'
        f"  </w:p>"
        f"</w:body></w:document>"
    )
    in_path = tmp_path / "forms.docx"
    out_path = tmp_path / "forms_out.docx"
    in_path.write_bytes(_build_minimal_docx(document_xml))

    doc = read_docx(str(in_path))
    p0, p1 = doc.main.blocks[0], doc.main.blocks[1]
    assert isinstance(p0, Paragraph) and isinstance(p1, Paragraph)
    assert any(isinstance(r, FieldBeginItem) and "PAGE" in r.instr for r in p0.runs)
    ptab_item = next(r for r in p0.runs if isinstance(r, TabItem) and r.ptab is not None)
    assert ptab_item.ptab == {"alignment": "right", "relativeTo": "margin", "leader": "dot"}

    fbs = [r for r in p1.runs if isinstance(r, FieldBeginItem)]
    assert len(fbs) == 2
    assert fbs[0].ff_data is not None
    assert fbs[0].ff_data["type"] == "checkbox"
    assert fbs[0].ff_data["name"] == "Check1"
    assert fbs[0].ff_data["checked"] is True
    assert fbs[0].ff_data["size"] == 12.0
    assert fbs[1].ff_data is not None
    assert fbs[1].ff_data["type"] == "dropdown"
    assert fbs[1].ff_data["entries"] == ["Alpha", "Beta"]
    assert fbs[1].ff_data["result"] == 1

    write_docx(doc, str(out_path))
    doc2 = read_docx(str(out_path))
    p0_rt, p1_rt = doc2.main.blocks[0], doc2.main.blocks[1]
    assert isinstance(p0_rt, Paragraph) and isinstance(p1_rt, Paragraph)
    ptab_rt = next(r for r in p0_rt.runs if isinstance(r, TabItem) and r.ptab is not None)
    assert ptab_rt.ptab["alignment"] == "right"
    assert ptab_rt.ptab["leader"] == "dot"
    fbs_rt = [r for r in p1_rt.runs if isinstance(r, FieldBeginItem)]
    assert fbs_rt[0].ff_data["checked"] is True
    assert fbs_rt[1].ff_data["entries"] == ["Alpha", "Beta"]
    assert fbs_rt[1].ff_data["result"] == 1


def _header_text(page) -> str:
    if not page.header:
        return ""
    return "".join(
        po.text
        for frag in page.header.fragments
        for ln in frag.lines
        for po in ln.portions
        if getattr(po, "text", None)
    ).strip()


def test_multipage_styleref_current_backward_forward_and_last_switch() -> None:
    """STYLEREF resolves current page (first or \\l last), else backward, else forward."""
    doc = Document()
    doc.sect = SectionProperties(pg_w=400.0, pg_h=240.0, mt=40.0, mb=40.0, ml=40.0, mr=40.0)
    hdr_id = "h1"
    doc.sect.refs = {"hdr": {"default": hdr_id}, "ftr": {}}
    doc.hf[hdr_id] = Story(
        blocks=[
            Paragraph(
                runs=[
                    FieldBeginItem(instr=' STYLEREF "Heading 1" '),
                    FieldSeparateItem(),
                    TextItem("placeholder"),
                    FieldEndItem(),
                ]
            )
        ]
    )

    # Page 1: Intro body text BEFORE any Heading1 -> forward search finds "Chapter A"
    # Page 2: Two Heading1s ("Chapter A", "Chapter B") -> default picks A, \l picks B
    # Page 3: Body text only -> backward search finds "Chapter B"
    doc.main.blocks = [
        Paragraph(runs=[TextItem("Preface without heading")]),
        Paragraph(runs=[BreakItem("page")]),
        Paragraph(p_pr=ParagraphProperties(style="Heading1"), runs=[TextItem("Chapter A")]),
        Paragraph(runs=[TextItem("Body A")]),
        Paragraph(p_pr=ParagraphProperties(style="Heading1"), runs=[TextItem("Chapter B")]),
        Paragraph(runs=[BreakItem("page")]),
        Paragraph(runs=[TextItem("Continuation on page 3")]),
    ]

    res = paginate_document(doc)
    assert len(res.pages) == 3
    assert _header_text(res.pages[0]) == "Chapter A"  # forward search
    assert _header_text(res.pages[1]) == "Chapter A"  # first on page 2
    assert _header_text(res.pages[2]) == "Chapter B"  # backward search from page 3

    # Switch to \l (last on page): page 2 should now report "Chapter B"
    doc.hf[hdr_id].blocks[0].runs[0].instr = ' STYLEREF "Heading 1" \\l '
    res_last = paginate_document(doc)
    assert len(res_last.pages) == 3
    assert _header_text(res_last.pages[0]) == "Chapter A"
    assert _header_text(res_last.pages[1]) == "Chapter B"
    assert _header_text(res_last.pages[2]) == "Chapter B"
