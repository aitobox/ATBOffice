# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``mc:Ignorable`` survives a save, so Word 2010 opens newer markup (#867)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.io.markup_compat import (
    IGNORABLE,
    apply_ignorable,
    is_extension_namespace,
)
from atboffice.modules.writer.models.document import Document, Paragraph, Story, TextItem
from atboffice.vfs import etree as ET

DOCS = Path(__file__).resolve().parents[3] / "docs" / "word"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
W16SE = "http://schemas.microsoft.com/office/word/2015/wordml/symex"
STORIES = ("document", "header", "footer", "footnotes", "endnotes", "comments")


def _story_roots(data: bytes) -> dict[str, ET.Element]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {
            n: ET.fromstring(z.read(n))
            for n in z.namelist()
            if n.startswith("word/") and n.count("/") == 1 and n[5:].startswith(STORIES)
            if n.endswith(".xml")
        }


def _listed(root: ET.Element) -> list[str]:
    return (root.get(IGNORABLE) or "").split()


def _assert_word_2010_can_read(root: ET.Element) -> None:
    """Every listed prefix is declared, and every later-version namespace used is listed."""
    listed = _listed(root)
    assert set(listed) <= set(root.nsmap)
    ignorable = {root.nsmap[p] for p in listed}
    for el in root.iter():
        for name in (el.tag, *el.attrib):
            uri = ET.QName(name).namespace
            if uri and is_extension_namespace(uri):
                assert uri in ignorable, name


@pytest.mark.parametrize(
    "name", ["docx/poi__60316.docx", "craft/libreoffice__022c7f947eb9__tdf154478.docx"]
)
def test_ignorable_round_trip(name):
    source = (DOCS / name).read_bytes()
    before = _story_roots(source)
    doc = read_docx(source)
    doc.main.blocks.append(Paragraph(runs=[TextItem("edited")]))
    saved = write_docx(doc)
    after = _story_roots(saved)
    assert set(before) <= set(after)
    for part, root in before.items():
        assert set(_listed(root)) <= set(_listed(after[part])), part
    for root in after.values():
        _assert_word_2010_can_read(root)
    # A second pass neither loses nor repeats a prefix.
    again = _story_roots(write_docx(read_docx(saved)))
    assert {p: _listed(r) for p, r in again.items()} == {p: _listed(r) for p, r in after.items()}


def test_ignorable_w15_content_is_kept():
    doc = read_docx(DOCS / "docx/poi__60316.docx")
    root = _story_roots(write_docx(doc))["word/document.xml"]
    assert any(ET.QName(el).namespace == W15 for el in root.iter())
    assert "w15" in _listed(root)


def test_ignorable_edited_comments_and_notes():
    doc = read_docx(DOCS / "docx/poi__60316.docx")
    doc.fn["1"] = Story(kind="footnote", blocks=[Paragraph(runs=[TextItem("note")])])
    doc.comments["9"] = {"author": "A", "text": "hello"}
    for root in _story_roots(write_docx(doc)).values():
        _assert_word_2010_can_read(root)


def test_ignorable_added_for_markup_the_source_did_not_list():
    root = ET.fromstring(
        f'<w:document xmlns:w="{W}"><w:body><w:sdtPr>'
        f'<a:appearance xmlns:a="{W15}"/><s:symEx xmlns:s="{W16SE}"/>'
        "</w:sdtPr></w:body></w:document>"
    )
    apply_ignorable(root, None)
    assert sorted(_listed(root)) == ["a", "s"]
    _assert_word_2010_can_read(root)


def test_ignorable_absent_from_a_plain_new_document():
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("plain")])]
    root = _story_roots(write_docx(doc))["word/document.xml"]
    assert _listed(root) == []


def test_ignorable_prefix_the_source_never_declared_is_dropped():
    root = ET.fromstring(f'<w:document xmlns:w="{W}"/>')
    apply_ignorable(root, {"w15": W15})
    assert root.get(IGNORABLE) is None
