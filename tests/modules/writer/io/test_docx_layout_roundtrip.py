# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Layout-critical DOCX markup survives a save.

``w:docGrid`` and explicit zero ``w:spacing`` (#926); ``w:wBefore``, ``w:wAfter`` and
``w:tcW w:type="auto"`` (#927).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.commands.table_layout import _set_grid
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, Table, TextItem
from atboffice.modules.writer.models.properties import DocGridProperties
from atboffice.modules.writer.models.table import delete_cols, scale_table
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
CROSS_TABLE = CRAFT / "openxml-sdk__14121c8fe842__crossTableComment.docx"
SMART_ART = CRAFT / "libreoffice__29c21b956cb4__tdf149840_SmartArtBackground.docx"
FLOAT_TABLE = CRAFT / "libreoffice__02220d7bc652__floattable-overlap-cell.docx"
NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{NS}}}"


def _document(source: Path | bytes) -> ET.Element:
    data = source if isinstance(source, bytes) else source.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read("word/document.xml"))


def _attrs(el: ET.Element) -> dict[str, str]:
    return {k.replace(W, ""): v for k, v in el.attrib.items()}


def _all(root: ET.Element, *tags: str) -> list[tuple[str, dict[str, str]]]:
    return [(e.tag.replace(W, ""), _attrs(e)) for e in root.iter(*(W + t for t in tags))]


def _with_body(body: str) -> bytes:
    """A new document's package with ``body`` as the XML inside w:body."""
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_docx(Document()))) as src, zipfile.ZipFile(buf, "w") as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                xml = f'<w:document xmlns:w="{NS}"><w:body>{body}</w:body></w:document>'
                data = xml.encode()
            z.writestr(name, data)
    return buf.getvalue()


def _saved(body: str) -> ET.Element:
    return _document(write_docx(read_docx(io.BytesIO(_with_body(body)))))


# -- w:docGrid (#926) ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (CROSS_TABLE, {"type": "lines", "linePitch": "312"}),
        (SMART_ART, {"linePitch": "360"}),
    ],
    ids=("lines", "default"),
)
def test_doc_grid_of_fixtures_round_trips(path: Path, expected: dict[str, str]) -> None:
    assert _all(_document(path), "docGrid") == [("docGrid", expected)]
    assert _all(_document(write_docx(read_docx(path))), "docGrid") == [("docGrid", expected)]


@pytest.mark.parametrize(
    "attrs",
    [
        'w:type="linesAndChars" w:linePitch="312" w:charSpace="-2714"',
        'w:type="snapToChars" w:linePitch="600" w:charSpace="6144"',
        'w:type="default" w:linePitch="360"',
        'w:linePitch="326"',
        'w:charSpace="0"',
        "",
    ],
)
def test_doc_grid_attributes_are_written_as_read(attrs: str) -> None:
    body = f'<w:p/><w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:docGrid {attrs}/></w:sectPr>'
    source = ET.fromstring(f'<w:docGrid xmlns:w="{NS}" {attrs}/>')
    assert _all(_saved(body), "docGrid") == [("docGrid", _attrs(source))]


def test_doc_grid_char_space_is_in_4096ths_of_a_point() -> None:
    body = '<w:p/><w:sectPr><w:docGrid w:type="linesAndChars" w:charSpace="-2714"/></w:sectPr>'
    assert read_docx(io.BytesIO(_with_body(body))).sect.doc_grid.char_space == -2714


def test_sections_without_a_doc_grid_get_none() -> None:
    assert _all(_saved("<w:p/><w:sectPr/>"), "docGrid") == []
    assert _all(_document(write_docx(Document())), "docGrid") == []


def test_doc_grid_of_a_section_break_and_schema_order() -> None:
    sect = (
        '<w:sectPr><w:cols w:space="720"/><w:titlePg/>'
        '<w:docGrid w:type="lines" w:linePitch="{0}"/></w:sectPr>'
    )
    body = f"<w:p><w:pPr>{sect.format(312)}</w:pPr></w:p><w:p/>{sect.format(400)}"
    saved = _saved(body)
    assert [a["linePitch"] for _t, a in _all(saved, "docGrid")] == ["312", "400"]
    for sect_pr in saved.iter(W + "sectPr"):
        assert [c.tag.replace(W, "") for c in sect_pr][-3:] == ["cols", "titlePg", "docGrid"]


def test_edited_doc_grid_is_written_from_the_model() -> None:
    doc = read_docx(CROSS_TABLE)
    doc.sect.doc_grid.line_pitch = 20.0
    expected = {"type": "lines", "linePitch": "400"}
    assert _all(_document(write_docx(doc)), "docGrid") == [("docGrid", expected)]
    doc.sect.doc_grid = DocGridProperties(type="none")
    assert _all(_document(write_docx(doc)), "docGrid") == []


# -- w:spacing (#926) ------------------------------------------------------------------


def test_zero_spacing_of_the_smart_art_fixture_round_trips() -> None:
    before = _all(_document(SMART_ART), "spacing")
    assert ("spacing", {"after": "0"}) in before
    assert _all(_document(write_docx(read_docx(SMART_ART))), "spacing") == before


@pytest.mark.parametrize(
    "attrs",
    [
        {"before": "0", "after": "0"},
        {"after": "0"},
        {"beforeAutospacing": "0", "afterAutospacing": "0"},
        {"before": "100", "beforeAutospacing": "1"},
        {"afterAutospacing": "1"},
        {"line": "240", "lineRule": "auto"},
        {"before": "0", "after": "0", "line": "240", "lineRule": "auto"},
        {"after": "120", "line": "360", "lineRule": "exact"},
        {"lineRule": "auto"},
    ],
    ids=str,
)
def test_spacing_attributes_round_trip(attrs: dict[str, str]) -> None:
    xml = " ".join(f'w:{k}="{v}"' for k, v in attrs.items())
    body = f"<w:p><w:pPr><w:spacing {xml}/></w:pPr></w:p><w:sectPr/>"
    assert _all(_saved(body), "spacing") == [("spacing", attrs)]


def test_unset_spacing_is_not_written() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="plain")])]
    assert _all(_document(write_docx(doc)), "spacing") == []


# -- table widths (#927) ---------------------------------------------------------------


def test_floattable_keeps_skipped_and_auto_widths() -> None:
    source = _document(FLOAT_TABLE)
    before = _all(source, "gridBefore", "wBefore", "gridAfter", "wAfter", "tcW")
    widths = {(tag, a["w"]) for tag, a in before if tag in ("wBefore", "wAfter")}
    assert widths >= {("wBefore", "426"), ("wAfter", "426"), ("wAfter", "709")}
    assert ("tcW", {"w": "0", "type": "auto"}) in before
    saved = _document(write_docx(read_docx(FLOAT_TABLE)))
    for tag in ("gridBefore", "wBefore", "gridAfter", "wAfter", "tcW"):
        assert _all(saved, tag) == _all(source, tag)


def _staggered(tr_pr: str, grid: str = "400,1000,600") -> str:
    cols = "".join(f'<w:gridCol w:w="{w}"/>' for w in grid.split(","))
    return (
        f"<w:tbl><w:tblPr/><w:tblGrid>{cols}</w:tblGrid><w:tr><w:trPr>{tr_pr}</w:trPr>"
        '<w:tc><w:tcPr><w:tcW w:w="1000" w:type="dxa"/></w:tcPr><w:p/></w:tc></w:tr></w:tbl>'
        "<w:p/><w:sectPr/>"
    )


def test_w_before_and_w_after_follow_the_grid_elements_in_order() -> None:
    parts = (
        '<w:gridBefore w:val="1"/><w:gridAfter w:val="1"/><w:wBefore w:w="400" w:type="dxa"/>'
        '<w:wAfter w:w="1250" w:type="pct"/><w:trHeight w:val="300" w:hRule="exact"/>'
        "<w:tblHeader/><w:cantSplit/>"
    )
    saved = _saved(_staggered(parts))
    expected = ET.fromstring(f'<w:trPr xmlns:w="{NS}">{parts}</w:trPr>')
    (tr_pr,) = saved.iter(W + "trPr")
    assert [(c.tag, _attrs(c)) for c in tr_pr] == [(c.tag, _attrs(c)) for c in expected]


def test_rows_without_w_before_get_none() -> None:
    saved = _saved(_staggered('<w:gridBefore w:val="1"/>'))
    assert _all(saved, "wBefore", "wAfter") == []


def test_w_before_follows_resized_columns() -> None:
    row = (
        '<w:gridBefore w:val="1"/><w:gridAfter w:val="1"/>'
        '<w:wBefore w:w="400" w:type="dxa"/><w:wAfter w:w="600" w:type="dxa"/>'
    )
    doc = read_docx(io.BytesIO(_with_body(_staggered(row))))
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    pr = table.rows[0].tr_pr
    assert (pr.w_before, pr.w_after) == (20.0, 30.0)
    scale_table(table, 200.0, {})
    assert (pr.w_before, pr.w_after) == (40.0, 60.0)
    _set_grid(table, [25.0, 50.0, 35.0])
    assert (pr.w_before, pr.w_after) == (25.0, 35.0)


def test_deleting_a_skipped_column_takes_its_width_along() -> None:
    row = '<w:gridBefore w:val="2"/><w:wBefore w:w="1400" w:type="dxa"/>'
    doc = read_docx(io.BytesIO(_with_body(_staggered(row))))
    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    pr = table.rows[0].tr_pr
    delete_cols(table, 0, 0)
    assert (pr.grid_before, pr.w_before) == (1, 50.0)
    delete_cols(table, 0, 0)
    assert (pr.grid_before, pr.w_before) == (0, None)
