# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The shortcuts that keep large files fast change nothing in the result (#960)."""

from __future__ import annotations

import gc
import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.deep_tables import flatten_deep_tables, might_be_too_deep
from atboffice.modules.writer.io.docx_reader import _copy_styles, read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.utils.gc_pause import paused_gc
from atboffice.vfs import etree as ET
from atboffice.vfs.order import SCHEMA_ORDERS, enforce_schema_order

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _nested(depth: int, siblings: int = 0) -> bytes:
    flat = "<w:tbl><w:tblPr/><w:tr><w:tc/></w:tr></w:tbl>" * siblings
    return (
        f"<w:body>{flat}{'<w:tbl ><w:tr><w:tc>' * depth}<w:p/>"
        f"{'</w:tc></w:tr></w:tbl>' * depth}</w:body>"
    ).encode()


@pytest.mark.parametrize("depth", [1, 32, 33, 60])
@pytest.mark.parametrize("siblings", [0, 50])
def test_deep_table_check_follows_the_nesting_not_the_number(depth: int, siblings: int) -> None:
    xml = _nested(depth, siblings)
    assert might_be_too_deep(xml) == (flatten_deep_tables(xml) != xml) == (depth > 32)


def test_deep_table_check_is_not_fooled() -> None:
    assert might_be_too_deep(_nested(1, 50) + b"<!-- </w:tbl> -->")  # looks closer
    others = b"<w:body>" + b"<w:mytbl>tbl </w:mytbl><w:tbl/>" * 50 + b"</w:body>"
    assert not might_be_too_deep(others)


def test_hoisting_declares_what_each_fragment_brought() -> None:
    root = ET.fromstring(
        '<a:r xmlns:a="u:a"><a:x xmlns:b="u:b" Requires="b"/><a:y xmlns:b="u:other" xmlns:c="u:c">'
        "<b:z/></a:y></a:r>"
    )
    ET.hoist_namespaces(root)
    assert root.nsmap == {"a": "u:a", "b": "u:b", "c": "u:c"}  # the first binding of b wins
    assert root[1][0].tag == "{u:other}z"


def test_schema_order_is_stable_and_leaves_unknown_tags_last() -> None:
    root = ET.Element(W + "rPr")
    for name in ("sz", "zzz", "b", "rFonts", "yyy", "b"):
        ET.SubElement(root, W + name).set("n", str(len(root)))
    enforce_schema_order(root, "wordprocessingml_rpr")
    assert [(ET.QName(e.tag).localname, e.get("n")) for e in root] == [
        ("rFonts", "4"),
        ("b", "3"),
        ("b", "6"),
        ("sz", "1"),
        ("zzz", "2"),
        ("yyy", "5"),
    ]
    assert all(len(set(names)) == len(names) for names in SCHEMA_ORDERS.values())


def test_style_snapshot_is_independent() -> None:
    doc = read_docx((CRAFT / "openxml-sdk__c2b7024786e1__complex2010.docx").read_bytes())
    copied = _copy_styles(doc.styles)
    assert copied == doc.styles
    copied["Normal"].r_pr.sz = 99.0
    assert doc.styles["Normal"].r_pr.sz != 99.0
    doc.styles["Normal"].r_pr.w14 = {"x": lambda: None}  # not plain data
    assert _copy_styles(doc.styles)["Normal"] is not doc.styles["Normal"]


def _body(doc: Document) -> ET.Element:
    return ET.fromstring(zipfile.ZipFile(io.BytesIO(write_docx(doc))).read("word/document.xml"))


def test_runs_read_from_equal_xml_do_not_share_their_formatting() -> None:
    doc = Document()
    runs = [TextItem("one", RunProperties(b=True)), TextItem("two", RunProperties(i=True))]
    doc.main.blocks = [Paragraph(runs=[r]) for r in (runs[0], TextItem("x"), runs[1], runs[0])]
    again = read_docx(write_docx(doc))
    first, _plain, _italic, last = (p.runs[0].r_pr for p in again.main.blocks)
    assert first == last and first is not last
    first.b = False
    first.sz = 30.0
    assert last.b and last.sz == 12.0
    sizes = [el.get(W + "val") for el in _body(again).iter(W + "sz")]
    assert sizes == ["60"]


def test_cells_read_from_equal_xml_do_not_share_their_borders() -> None:
    doc = Document()
    table = create_simple_table(1, 2)
    for cell in table.rows[0].cells:
        cell.tc_pr.borders = dict(table.tbl_pr.borders)
    doc.main.blocks = [table, Paragraph()]
    again = read_docx(write_docx(doc))
    one, two = (c.tc_pr.borders for c in again.main.blocks[0].rows[0].cells)
    assert one == two
    one["top"].val = "double"
    assert two["top"].val == "single"
    tops = [el.find(W + "top").get(W + "val") for el in _body(again).iter(W + "tcBorders")]
    assert tops == ["double", "single"]


def test_gc_is_paused_and_comes_back_after_an_error() -> None:
    assert gc.isenabled()
    with pytest.raises(ValueError), paused_gc():
        assert not gc.isenabled()
        with paused_gc():
            pass
        assert not gc.isenabled()  # an inner pause does not end the outer one
        raise ValueError
    assert gc.isenabled()
