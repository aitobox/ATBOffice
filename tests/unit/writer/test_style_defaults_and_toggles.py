# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Default style canonicalization, explicit-off toggles, snapToGrid and char spacing (#478)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.table_layout import resolve_table_style_props
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import (
    DocGridProperties,
    ParagraphProperties,
    RunProperties,
    SectionProperties,
    TableProperties,
)
from atboffice.modules.writer.models.styles import (
    Style,
    canonical_style_id,
    resolve_p_props_readonly,
    resolve_r_props_readonly,
)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
    'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.styles+xml"/></Types>'
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
)
_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/styles" Target="styles.xml"/></Relationships>'
)
# WPS-style defaults: styleId "1" (Normal), "2" (Normal Table), "3" (Default Paragraph Font)
_STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W}">
  <w:style w:type="paragraph" w:default="1" w:styleId="1">
    <w:name w:val="Normal"/>
    <w:pPr><w:jc w:val="center"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="20"/></w:rPr>
  </w:style>
  <w:style w:type="character" w:default="1" w:styleId="3">
    <w:name w:val="Default Paragraph Font"/>
  </w:style>
  <w:style w:type="table" w:default="1" w:styleId="2">
    <w:name w:val="Normal Table"/>
    <w:tblPr><w:tblInd w:w="144" w:type="dxa"/></w:tblPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="5">
    <w:name w:val="Body"/><w:basedOn w:val="1"/>
    <w:rPr><w:i/></w:rPr>
  </w:style>
</w:styles>"""


def _docx(body: str, styles: str = _STYLES) -> bytes:
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _RELS)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", styles)
    return out.getvalue()


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name).decode("utf-8")


# --- 1. default style canonicalization -------------------------------------------------


def test_paragraph_without_pstyle_uses_documents_default_style() -> None:
    doc = read_docx(_docx("<w:p><w:r><w:t>x</w:t></w:r></w:p>"))
    para = doc.main.blocks[0]
    assert resolve_p_props_readonly(doc, para).jc == "center"
    r_pr = resolve_r_props_readonly(doc, para, para.runs[0])
    assert r_pr.b is True
    assert r_pr.sz == 10.0


def test_style_based_on_custom_default_inherits_it() -> None:
    doc = read_docx(_docx('<w:p><w:pPr><w:pStyle w:val="5"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'))
    para = doc.main.blocks[0]
    r_pr = resolve_r_props_readonly(doc, para, para.runs[0])
    assert r_pr.i is True and r_pr.b is True
    assert resolve_p_props_readonly(doc, para).jc == "center"


def test_builtin_default_ids_map_to_document_defaults() -> None:
    doc = read_docx(_docx("<w:p/>"))
    assert canonical_style_id(doc, "Normal") == "1"
    assert canonical_style_id(doc, "TableNormal") == "2"
    assert canonical_style_id(doc, "DefaultParagraphFont") == "3"
    assert canonical_style_id(doc, "5") == "5"


def test_document_defined_normal_is_not_remapped() -> None:
    doc = Document()
    doc.styles["Normal"] = Style(id="Normal", name="Normal", builtin=False, is_default=False)
    doc.styles["1"] = Style(id="1", name="Normal", builtin=False, is_default=True)
    assert canonical_style_id(doc, "Normal") == "Normal"


def test_table_normal_resolves_to_document_default_table_style() -> None:
    doc = read_docx(_docx("<w:p/>"))
    table = Table(tbl_pr=TableProperties(style="TableNormal"))
    assert resolve_table_style_props(doc, table)["ind"] == pytest.approx(7.2)


def test_default_style_ids_survive_round_trip() -> None:
    src = _docx("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    out = write_docx(read_docx(src))
    styles_xml = _part(out, "word/styles.xml")
    assert 'w:styleId="1"' in styles_xml and 'w:styleId="2"' in styles_xml
    doc2 = read_docx(out)
    para = doc2.main.blocks[0]
    assert resolve_p_props_readonly(doc2, para).jc == "center"
    assert "<w:pStyle" not in _part(out, "word/document.xml")


# --- 2. explicit false toggle overrides -------------------------------------------------


@pytest.mark.parametrize(
    ("tag", "attr"),
    [("b", "b"), ("i", "i"), ("caps", "caps"), ("smallCaps", "small_caps")],
)
def test_explicit_false_run_toggle_overrides_style(tag: str, attr: str) -> None:
    styles = _STYLES.replace(
        "<w:rPr><w:b/><w:sz", "<w:rPr><w:b/><w:i/><w:caps/><w:smallCaps/><w:sz"
    )
    body = f'<w:p><w:r><w:rPr><w:{tag} w:val="0"/></w:rPr><w:t>x</w:t></w:r></w:p>'
    doc = read_docx(_docx(body, styles))
    para = doc.main.blocks[0]
    assert getattr(resolve_r_props_readonly(doc, para, para.runs[0]), attr) is False
    # And the off value is written back.
    out = _part(write_docx(doc), "word/document.xml")
    assert f'<w:{tag} w:val="0"/>' in out


def test_child_style_turns_off_inherited_bold() -> None:
    styles = _STYLES.replace("<w:rPr><w:i/></w:rPr>", '<w:rPr><w:b w:val="0"/></w:rPr>')
    doc = read_docx(
        _docx('<w:p><w:pPr><w:pStyle w:val="5"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>', styles)
    )
    para = doc.main.blocks[0]
    assert resolve_r_props_readonly(doc, para, para.runs[0]).b is False


def test_bold_on_overrides_inherited_off() -> None:
    styles = _STYLES.replace("<w:rPr><w:i/></w:rPr>", '<w:rPr><w:b w:val="0"/></w:rPr>')
    doc = read_docx(
        _docx(
            '<w:p><w:pPr><w:pStyle w:val="5"/></w:pPr>'
            "<w:r><w:rPr><w:b/></w:rPr><w:t>x</w:t></w:r></w:p>",
            styles,
        )
    )
    para = doc.main.blocks[0]
    assert resolve_r_props_readonly(doc, para, para.runs[0]).b is True


# --- 3. snapToGrid ----------------------------------------------------------------------


def _grid_sect() -> SectionProperties:
    sect = SectionProperties()
    sect.doc_grid = DocGridProperties(type="lines", line_pitch=40.0)
    return sect


def test_snap_to_grid_off_skips_doc_grid() -> None:
    doc = Document()
    snapped = Paragraph(runs=[TextItem(text="x")])
    free = Paragraph(runs=[TextItem(text="x")], p_pr=ParagraphProperties(snap_to_grid=False))
    h_snapped = layout_paragraph(snapped, 400.0, section_props=_grid_sect(), doc=doc).height
    h_free = layout_paragraph(free, 400.0, section_props=_grid_sect(), doc=doc).height
    assert h_snapped >= 40.0
    assert h_free < 40.0


def test_snap_to_grid_inherits_from_style() -> None:
    doc = Document()
    doc.styles["NoGrid"] = Style(
        id="NoGrid", name="NoGrid", p_pr=ParagraphProperties(snap_to_grid=False), builtin=False
    )
    para = Paragraph(runs=[TextItem(text="x")], p_pr=ParagraphProperties(style="NoGrid"))
    assert resolve_p_props_readonly(doc, para).snap_to_grid is False
    assert layout_paragraph(para, 400.0, section_props=_grid_sect(), doc=doc).height < 40.0


def test_snap_to_grid_round_trip() -> None:
    src = _docx(
        '<w:p><w:pPr><w:snapToGrid w:val="0"/><w:spacing w:after="200"/></w:pPr>'
        "<w:r><w:t>x</w:t></w:r></w:p>"
    )
    doc = read_docx(src)
    assert doc.main.blocks[0].p_pr.snap_to_grid is False
    out = _part(write_docx(doc), "word/document.xml")
    assert '<w:snapToGrid w:val="0"/>' in out
    assert out.index("snapToGrid") < out.index("<w:spacing")


# --- 4. character spacing ---------------------------------------------------------------


def _line_width(spacing: float) -> tuple[float, list]:
    doc = Document()
    para = Paragraph(runs=[TextItem(text="abcd efg", r_pr=RunProperties(spacing=spacing))])
    reindex(doc)
    pl = layout_paragraph(para, 400.0, doc=doc)
    portions = pl.lines[0].portions
    return sum(po.width for po in portions), portions


def test_char_spacing_widens_layout() -> None:
    base, _ = _line_width(0.0)
    spaced, portions = _line_width(2.0)
    # 8 characters (7 letters + 1 blank), 2pt after each
    assert spaced - base == pytest.approx(16.0, abs=0.01)
    assert all(po.letter_spacing == 2.0 for po in portions if po.text)


def test_char_spacing_condensed_narrows_layout() -> None:
    base, _ = _line_width(0.0)
    condensed, _ = _line_width(-0.5)
    assert base - condensed == pytest.approx(4.0, abs=0.01)


def test_char_spacing_painted_advance_matches_layout(qapp) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    doc = Document()
    doc.main.blocks = [
        Paragraph(runs=[TextItem(text="abcdefgh", r_pr=RunProperties(spacing=3.0))]),
        Paragraph(runs=[TextItem(text="abcdefgh")]),
    ]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    frags = canvas.pagination.pages[0].regions[0].columns[0].fragments
    spaced_line, plain_line = frags[0].lines[0], frags[1].lines[0]
    k = canvas.pt_to_px(1.0)
    spaced = sum(s.advance for s in canvas._line_geometry(spaced_line).slots) / k
    plain = sum(s.advance for s in canvas._line_geometry(plain_line).slots) / k
    assert spaced - plain == pytest.approx(24.0, abs=1.0)


def test_char_spacing_round_trip() -> None:
    src = _docx('<w:p><w:r><w:rPr><w:spacing w:val="40"/></w:rPr><w:t>x</w:t></w:r></w:p>')
    doc = read_docx(src)
    assert doc.main.blocks[0].runs[0].r_pr.spacing == pytest.approx(2.0)
    assert '<w:spacing w:val="40"/>' in _part(write_docx(doc), "word/document.xml")


def test_toggle_bold_off_sticks_over_bold_paragraph_style(qtbot) -> None:
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    doc = read_docx(_docx("<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>hello</w:t></w:r></w:p>"))
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    canvas.controller.select_all()
    canvas.toggle_character_format("bold")
    para = doc.main.blocks[0]
    # Style "1" is bold, so turning bold off must write an explicit off.
    assert para.runs[0].r_pr.b_off is True
    assert resolve_r_props_readonly(doc, para, para.runs[0]).b is False
