# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Section properties nobody edited survive a save (#982)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, sections
from atboffice.vfs import etree as ET
from atboffice.vfs.order import SCHEMA_ORDERS

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def with_sect_pr(sect_pr: str) -> bytes:
    """A new document that ends with ``<w:sectPr>`` holding ``sect_pr``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(write_docx(Document()))) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = (
                    f'<w:document xmlns:w="{W[1:-1]}"><w:body><w:p/>'
                    f"<w:sectPr>{sect_pr}</w:sectPr></w:body></w:document>"
                ).encode()
            z.writestr(name, data)
    return out.getvalue()


def sect_prs(data: bytes) -> list[Any]:
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    return list(root.iter(W + "sectPr"))


def children(sect: Any) -> dict[str, dict[str, str]]:
    """The elements by name with their attributes; ``false`` reads as ``0``."""
    return {
        el.tag.replace(W, ""): {
            k.replace(W, ""): "0" if v == "false" else v for k, v in el.attrib.items()
        }
        for el in sect
    }


def in_schema_order(sect: Any) -> bool:
    order = SCHEMA_ORDERS["wordprocessingml_sectpr"]
    ranks = [order.index(el.tag.replace(W, "")) for el in sect]
    return ranks == sorted(ranks)


PAGE = '<w:pgSz w:w="11906" w:h="16838" w:code="9"/>'


@pytest.mark.parametrize(
    "xml",
    [
        '<w:pgNumType w:fmt="lowerRoman" w:start="3"/>',
        '<w:pgNumType w:fmt="decimal"/>',
        '<w:pgNumType w:start="0"/>',
        '<w:pgNumType w:fmt="upperLetter" w:start="1" w:chapStyle="1" w:chapSep="emDash"/>',
        "<w:pgNumType/>",
        '<w:type w:val="nextPage"/>',
        '<w:type w:val="oddPage"/>',
        '<w:formProt w:val="0"/>',
        "<w:formProt/>",
        '<w:textDirection w:val="lrTb"/>',
        '<w:textDirection w:val="tbRl"/>',
        '<w:vAlign w:val="top"/>',
        '<w:vAlign w:val="center"/>',
        "<w:bidi/>",
        "<w:rtlGutter/>",
        "<w:noEndnote/>",
        '<w:paperSrc w:first="7" w:other="7"/>',
        '<w:footnotePr><w:numFmt w:val="lowerRoman"/></w:footnotePr>',
    ],
)
def test_sect_pr_element_is_written_back(xml: str) -> None:
    source = with_sect_pr(PAGE + xml)
    [before] = sect_prs(source)
    [after] = sect_prs(write_docx(read_docx(source)))
    name = before[-1].tag.replace(W, "")
    assert children(after)[name] == children(before)[name]
    kept = next(el for el in after if el.tag == before[-1].tag)
    assert [el.tag for el in kept] == [el.tag for el in before[-1]]
    assert in_schema_order(after)


def test_sect_pr_gains_nothing_it_did_not_have() -> None:
    [after] = sect_prs(write_docx(read_docx(with_sect_pr('<w:pgSz w:w="11906" w:h="16838"/>'))))
    assert set(children(after)) <= {"pgSz", "pgMar", "cols", "docGrid"}
    assert "code" not in children(after)["pgSz"]


def test_sect_pr_paper_code_goes_with_the_paper() -> None:
    doc = read_docx(with_sect_pr(PAGE))
    doc.sect.pg_w, doc.sect.pg_h, doc.sect.orient = doc.sect.pg_h, doc.sect.pg_w, "landscape"
    assert children(sect_prs(write_docx(doc))[0])["pgSz"]["code"] == "9"  # A4 turned is A4
    doc.sect.pg_w, doc.sect.pg_h = 612.0, 792.0
    assert "code" not in children(sect_prs(write_docx(doc))[0])["pgSz"]


def test_sect_type_edit_is_written() -> None:
    doc = read_docx(with_sect_pr('<w:type w:val="continuous"/>' + PAGE))
    doc.sect.sect_type = "nextPage"
    assert children(sect_prs(write_docx(doc))[0])["type"] == {"val": "nextPage"}


def test_sect_pr_of_the_linked_headers_fixture() -> None:
    source = (CRAFT / "atb__linked_section_headers.docx").read_bytes()
    before, after = sect_prs(source), sect_prs(write_docx(read_docx(source)))
    types = [children(s)["type"] for s in before if "type" in children(s)]
    assert types == [{"val": "nextPage"}] * 2
    assert [children(s)["type"] for s in after if "type" in children(s)] == types


@pytest.mark.parametrize(
    "name",
    ["libreoffice__0007e985d7b0__tdf131936.docx", "libreoffice__00829d3e2d6e__tdf67207.docx"],
)
def test_sect_pr_of_libreoffice_fixtures(name: str) -> None:
    source = (CRAFT / name).read_bytes()
    before, after = sect_prs(source), sect_prs(write_docx(read_docx(source)))
    assert len(before) == len(after) > 0
    for old, new in zip(before, after):
        assert in_schema_order(new)
        for tag in ("pgNumType", "type", "formProt", "textDirection", "pgSz"):
            assert children(new).get(tag) == children(old).get(tag), tag


@pytest.mark.parametrize(
    ("label", "fmt"),
    [("1, 2, 3, ...", "decimal"), ("i, ii, iii, ...", "lowerRoman"), ("lowerRoman", "lowerRoman")],
)
def test_pg_num_type_from_the_page_numbers_dialog(qtbot: Any, label: str, fmt: str) -> None:
    from atboffice.modules.writer.views import doc_actions
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    canvas = WriterCanvasView()
    qtbot.addWidget(canvas)
    doc = Document()
    doc.main.blocks = [Paragraph()]
    canvas.set_document(doc)
    doc_actions.apply_page_numbers(
        canvas, {"number_format": label, "continue_numbering": False, "start_at": 4}
    )
    sect = sections(canvas.doc)[-1]["sect"]
    assert (sect.pg_num.fmt, sect.pg_num.start) == (fmt, 4)
    num = children(sect_prs(write_docx(canvas.doc))[-1])["pgNumType"]
    assert num == ({"start": "4"} if fmt == "decimal" else {"fmt": fmt, "start": "4"})
