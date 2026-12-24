# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression, parity, and performance tests for the optimized DOCX reader."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import (
    NS_W,
    W_NAMESPACES,
    _bool_val,
    _elem_ns,
    _find_elem,
    _get_attr,
    _local_attrs,
    _local_tag,
    _new_r_pr,
    _parse_border_set,
    _parse_cell_mar,
    _twips_to_pt,
    read_docx,
)
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Paragraph, Table, plain_text
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.vfs import etree as ET

_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_W_STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _make_docx(parts: dict[str, str | bytes]) -> bytes:
    """Create a minimal in-memory DOCX archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if "[Content_Types].xml" not in parts:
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
        if "_rels/.rels" not in parts:
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{_NS_REL}/officeDocument" '
                'Target="word/document.xml"/>'
                "</Relationships>",
            )
        for name, data in parts.items():
            zf.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return buf.getvalue()


def test_tag_ns_and_attr_helpers_cover_transitional_strict_and_bare() -> None:
    """Cached tag/ns/attr helpers handle Transitional, Strict, prefixed, bare, and comment nodes."""
    el_trans = ET.Element(f"{{{NS_W}}}pPr")
    el_strict = ET.Element(f"{{{_NS_W_STRICT}}}pPr")
    el_bare = ET.Element("pPr")
    comment = ET.Comment("ignored")

    assert _local_tag(el_trans) == "pPr"
    assert _local_tag(el_strict) == "pPr"
    assert _local_tag(el_bare) == "pPr"
    assert _local_tag("w:pPr") == "pPr"
    assert _local_tag(f"{{{NS_W}}}rPr") == "rPr"
    assert _local_tag(comment) == ""

    assert _elem_ns(el_trans) == NS_W
    assert _elem_ns(el_strict) == _NS_W_STRICT
    assert _elem_ns(el_bare) == ""
    assert _elem_ns(comment) == ""

    # Bare attribute wins over namespaced attribute when both exist; Strict and W both resolve
    el = ET.Element(
        f"{{{NS_W}}}rFonts",
        {
            f"{{{NS_W}}}ascii": "Times New Roman",
            f"{{{_NS_W_STRICT}}}eastAsia": "SimSun",
            "hAnsi": "Calibri",
            f"{{{NS_W}}}hAnsi": "Arial",
        },
    )
    assert _get_attr(el, "ascii") == "Times New Roman"
    assert _get_attr(el, "eastAsia") == "SimSun"
    assert _get_attr(el, "hAnsi") == "Calibri"
    assert _get_attr(el, "missing", "fallback") == "fallback"

    attrs = _local_attrs(el)
    assert attrs["ascii"] == "Times New Roman"
    assert attrs["eastAsia"] == "SimSun"
    assert attrs["hAnsi"] == "Calibri"


def test_bool_val_and_twips_to_pt_edge_cases() -> None:
    """Fast _bool_val and _twips_to_pt preserve exact OOXML edge-case semantics."""
    assert _bool_val(None, False) is False
    assert _bool_val(None, True) is True
    assert _bool_val(ET.Element(f"{{{NS_W}}}b")) is True
    assert _bool_val(ET.Element(f"{{{NS_W}}}b", {f"{{{NS_W}}}val": "0"})) is False
    assert _bool_val(ET.Element(f"{{{NS_W}}}b", {f"{{{NS_W}}}val": "1"})) is True
    assert _bool_val(ET.Element(f"{{{NS_W}}}b", {f"{{{NS_W}}}val": " False "})) is False
    assert _bool_val(ET.Element(f"{{{NS_W}}}b", {f"{{{_NS_W_STRICT}}}val": "off"})) is False
    assert _bool_val(ET.Element(f"{{{NS_W}}}b", {"val": "true"})) is True

    assert _twips_to_pt(None, 5.0) == 5.0
    assert _twips_to_pt("", 5.0) == 5.0
    assert _twips_to_pt("720") == 36.0
    assert _twips_to_pt("-360") == -18.0
    assert _twips_to_pt(240) == 12.0
    assert _twips_to_pt("14pt") == 14.0
    assert _twips_to_pt("1in") == 72.0
    assert _twips_to_pt("1cm") == pytest.approx(28.3465)
    assert _twips_to_pt("10mm") == pytest.approx(28.3465)
    assert _twips_to_pt("2pi") == 24.0
    assert _twips_to_pt("not-a-number", 3.5) == 3.5


def test_fast_run_properties_matches_dataclass_init_and_sz_tracking() -> None:
    """_new_r_pr produces instances indistinguishable from RunProperties() including sz_explicit."""
    a = _new_r_pr()
    b = RunProperties()
    assert a == b
    assert a.__dict__ == b.__dict__
    assert a.sz_explicit is False

    a.sz = 12.0
    assert a.sz_explicit is True
    assert b.sz_explicit is False


def test_single_pass_border_and_margin_precedence() -> None:
    """Single-pass border and margin helpers respect left/right precedence over start/end."""
    bds = ET.fromstring(
        f'<w:tblBorders xmlns:w="{NS_W}">'
        '<w:start w:val="dotted" w:sz="4" w:color="111111"/>'
        '<w:left w:val="single" w:sz="8" w:color="222222"/>'
        '<w:end w:val="double" w:sz="12" w:color="333333"/>'
        '<w:top w:val="single" w:sz="6" w:color="auto"/>'
        "</w:tblBorders>"
    )
    parsed = _parse_border_set(bds, ("top", "left", "bottom", "right"))
    assert set(parsed) == {"top", "left", "right"}
    assert parsed["left"].val == "single"
    assert parsed["left"].color == "222222"
    assert parsed["right"].val == "double"
    assert parsed["right"].sz == 1.5
    assert parsed["top"].sz == 0.75

    mar = ET.fromstring(
        f'<w:tblCellMar xmlns:w="{NS_W}">'
        '<w:start w:w="200" w:type="dxa"/>'
        '<w:left w:w="100" w:type="dxa"/>'
        '<w:end w:w="160" w:type="dxa"/>'
        '<w:top w:w="40" w:type="dxa"/>'
        "</w:tblCellMar>"
    )
    margins = _parse_cell_mar(mar)
    assert margins == {"t": 2.0, "l": 5.0, "r": 8.0}


def test_paragraph_table_strict_and_deduped_hf_parsing_fidelity() -> None:
    """Single-pass paragraph, table, and duplicate header/footer refs parse accurately."""
    doc_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{NS_W}" xmlns:r="{_NS_R}">
  <w:body>
    <w:p>
      <w:r>
        <w:t>Hello </w:t>
        <w:rPr><w:b/><w:sz w:val="24"/><w:rFonts w:ascii="Arial" w:eastAsia="SimHei"/></w:rPr>
      </w:r>
      <w:pPr>
        <w:jc w:val="start"/>
        <w:bidi/>
        <w:spacing w:before="120" w:after="60" w:line="360" w:lineRule="auto"/>
        <w:ind w:left="720" w:hanging="360"/>
        <w:rPr>
          <w:sz w:val="20"/>
          <w:ins w:id="7" w:author="Alice" w:date="2026-01-01T00:00:00Z"/>
        </w:rPr>
        <w:sectPr>
          <w:headerReference w:type="default" r:id="rIdH1"/>
        </w:sectPr>
      </w:pPr>
    </w:p>
    <w:tbl>
      <w:tblPr>
        <w:tblStyle w:val="TableGrid"/>
        <w:tblW w:w="5000" w:type="dxa"/>
        <w:tblInd w:w="240" w:type="dxa"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="8" w:color="FF0000"/>
        </w:tblBorders>
      </w:tblPr>
      <w:tblGrid><w:gridCol w:w="2500"/><w:gridCol w:w="2500"/></w:tblGrid>
      <w:tr>
        <w:trPr><w:trHeight w:val="400"/><w:tblHeader/><w:cantSplit/></w:trPr>
        <w:tc>
          <w:tcPr>
            <w:tcW w:w="2500" w:type="dxa"/>
            <w:gridSpan w:val="2"/>
            <w:vAlign w:val="center"/>
            <w:shd w:val="clear" w:color="auto" w:fill="DDEEFF"/>
            <w:tcMar><w:top w:w="60"/><w:left w:w="120"/></w:tcMar>
          </w:tcPr>
          <w:p><w:r><w:t>Merged cell</w:t></w:r></w:p>
        </w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:tcPr><w:vMerge/></w:tcPr></w:tc>
      </w:tr>
    </w:tbl>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:headerReference w:type="default" r:id="rIdH1"/>
    </w:sectPr>
  </w:body>
</w:document>"""

    header_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr xmlns:w="{NS_W}"><w:p><w:r><w:t>Shared Header</w:t></w:r></w:p></w:hdr>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdH1" Type="{_NS_REL}/header" Target="header1.xml"/>'
        "</Relationships>"
    )

    data = _make_docx(
        {
            "word/document.xml": doc_xml,
            "word/header1.xml": header_xml,
            "word/_rels/document.xml.rels": rels_xml,
        }
    )
    doc = read_docx(data)

    assert len(doc.main.blocks) == 3  # and the paragraph after the last table (#933)
    p0 = doc.main.blocks[0]
    assert isinstance(p0, Paragraph)
    assert plain_text(p0) == "Hello "
    # Out-of-order w:rPr was still picked up, and sz_explicit is True for explicit 12pt
    assert p0.runs[0].r_pr.b is True
    assert p0.runs[0].r_pr.sz == 12.0
    assert p0.runs[0].r_pr.sz_explicit is True
    assert p0.runs[0].r_pr.font == "Arial"
    assert p0.runs[0].r_pr.font_ea == "SimHei"
    # Out-of-order w:pPr with bidi + jc="start" resolves to "right"
    assert p0.p_pr.bidi is True
    assert p0.p_pr.jc == "right"
    assert p0.p_pr.sp.before == 6.0
    assert p0.p_pr.sp.after == 3.0
    assert p0.p_pr.sp.line == pytest.approx(1.5)
    assert p0.p_pr.ind.left == 36.0
    assert p0.p_pr.ind.first_line == -18.0
    assert p0.r_pr.sz == 10.0
    assert p0.r_pr.sz_explicit is True
    assert p0.mark_ins is not None
    assert p0.mark_ins.author == "Alice"
    assert p0.sect is not None
    assert p0.sect.refs["hdr"]["default"] == "rIdH1"

    tbl = doc.main.blocks[1]
    assert isinstance(tbl, Table)
    assert tbl.tbl_pr.style == "TableGrid"
    assert tbl.tbl_pr.w == 250.0
    assert tbl.tbl_pr.ind == 12.0
    assert tbl.tbl_pr.borders["top"].color == "FF0000"
    assert tbl.grid == [125.0, 125.0]
    assert tbl.rows[0].tr_pr.h == 20.0
    assert tbl.rows[0].tr_pr.h_rule == "atLeast"
    assert tbl.rows[0].tr_pr.tbl_header is True
    assert tbl.rows[0].tr_pr.cant_split is True
    c0 = tbl.rows[0].cells[0]
    assert c0.tc_pr.grid_span == 2
    assert c0.tc_pr.v_align == "center"
    assert c0.tc_pr.shd.fill == "#DDEEFF"
    assert c0.tc_pr.tc_mar == {"t": 3.0, "l": 6.0}
    assert plain_text(c0.blocks[0]) == "Merged cell"
    # Empty cell still receives fallback Paragraph
    c1 = tbl.rows[1].cells[0]
    assert c1.tc_pr.v_merge == "continue"
    assert len(c1.blocks) == 1
    assert isinstance(c1.blocks[0], Paragraph)

    # Deduplicated shared header parsed cleanly
    assert "rIdH1" in doc.hf
    assert plain_text(doc.hf["rIdH1"].blocks[0]) == "Shared Header"

    # Round-trip write & re-read preserves text and table structure
    rt_bytes = write_docx(doc)
    rt_doc = read_docx(rt_bytes)
    assert plain_text(rt_doc.main.blocks[0]) == "Hello "
    assert isinstance(rt_doc.main.blocks[1], Table)
    assert plain_text(rt_doc.main.blocks[1].rows[0].cells[0].blocks[0]) == "Merged cell"


def test_strict_ooxml_cached_lookup_fidelity() -> None:
    """Strict OOXML namespace elements and attributes parse identically through fast caches."""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_NS_W_STRICT}">'
        "<w:body>"
        "<w:p>"
        '<w:pPr><w:jc w:val="center"/>'
        '<w:spacing w:before="12pt" w:line="18pt" w:lineRule="exact"/></w:pPr>'
        '<w:r><w:rPr><w:b w:val="true"/><w:sz w:val="28"/><w:color w:val="112233"/></w:rPr>'
        "<w:t>Strict Paragraph</w:t></w:r>"
        "</w:p>"
        "</w:body></w:document>"
    )
    doc = read_docx(_make_docx({"word/document.xml": doc_xml}))
    p = doc.main.blocks[0]
    assert isinstance(p, Paragraph)
    assert plain_text(p) == "Strict Paragraph"
    assert p.p_pr.jc == "center"
    assert p.p_pr.sp.before == 12.0
    assert p.p_pr.sp.line == 18.0
    assert p.runs[0].r_pr.b is True
    assert p.runs[0].r_pr.sz == 14.0
    assert p.runs[0].r_pr.color == "#112233"
    assert _find_elem(ET.fromstring(doc_xml), "body", W_NAMESPACES) is not None


def test_large_synthetic_docx_read_performance() -> None:
    """Reading a synthetic large DOCX (1000 paragraphs + 20 10x5 tables) stays well under budget."""
    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<w:document xmlns:w="{NS_W}"><w:body>',
    ]
    for i in range(1000):
        parts.append(
            "<w:p>"
            '<w:pPr><w:pStyle w:val="Normal"/><w:jc w:val="both"/>'
            '<w:spacing w:before="60" w:after="60" w:line="276" w:lineRule="auto"/>'
            '<w:ind w:firstLine="420"/></w:pPr>'
            '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="SimSun"/>'
            '<w:sz w:val="21"/><w:color w:val="222222"/></w:rPr>'
            f"<w:t>Paragraph {i} content with styled text.</w:t></w:r>"
            "</w:p>"
        )
    for t in range(20):
        parts.append(
            "<w:tbl><w:tblPr><w:tblW w:w='8000' w:type='dxa'/>"
            "<w:tblBorders><w:top w:val='single' w:sz='4' w:color='CCCCCC'/>"
            "<w:bottom w:val='single' w:sz='4' w:color='CCCCCC'/></w:tblBorders></w:tblPr>"
            "<w:tblGrid>" + "<w:gridCol w:w='1600'/>" * 5 + "</w:tblGrid>"
        )
        for r in range(10):
            parts.append("<w:tr><w:trPr><w:trHeight w:val='300'/></w:trPr>")
            for c in range(5):
                parts.append(
                    "<w:tc><w:tcPr><w:tcW w:w='1600' w:type='dxa'/>"
                    "<w:shd w:val='clear' w:color='auto' w:fill='F5F5F5'/>"
                    "<w:tcBorders><w:top w:val='single' w:sz='4' w:color='DDDDDD'/>"
                    "<w:bottom w:val='single' w:sz='4' w:color='DDDDDD'/></w:tcBorders></w:tcPr>"
                    f"<w:p><w:r><w:rPr><w:sz w:val='18'/></w:rPr>"
                    f"<w:t>T{t}R{r}C{c}</w:t></w:r></w:p>"
                    "</w:tc>"
                )
            parts.append("</w:tr>")
        parts.append("</w:tbl>")
    parts.append("</w:body></w:document>")

    pkg_bytes = _make_docx({"word/document.xml": "".join(parts)})

    # Warm-up caches once, then measure CPU time (immune to pytest -n auto contention)
    doc = read_docx(pkg_bytes)
    t0 = time.process_time()
    doc = read_docx(pkg_bytes)
    elapsed = time.process_time() - t0

    assert len(doc.main.blocks) == 1021  # and the paragraph after the last table (#933)
    assert isinstance(doc.main.blocks[0], Paragraph)
    assert isinstance(doc.main.blocks[-2], Table)
    assert len(doc.main.blocks[-2].rows) == 10
    assert len(doc.main.blocks[-2].rows[0].cells) == 5
    # Generous CPU ceiling for CI VMs; locally ~0.10-0.20s
    assert elapsed < 4.0, f"Large synthetic DOCX read took {elapsed:.3f}s CPU (expected < 4.0s)"


def test_real_big_docx_read_performance_if_present() -> None:
    """When the repo big DOCX fixture exists, verify parity and fast CPU read time."""
    target = Path("tests/docs/big_files/word/手把手教你读财报2021.docx")
    if not target.is_file():
        pytest.skip("Local big DOCX fixture not present")

    t0 = time.process_time()
    doc = read_docx(target)
    elapsed = time.process_time() - t0

    assert len(doc.main.blocks) == 3026
    assert elapsed < 4.0, f"read_docx on {target.name} took {elapsed:.3f}s CPU (target < 4.0s)"
