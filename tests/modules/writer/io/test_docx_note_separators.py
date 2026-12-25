# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The separator lines above footnotes and endnotes survive a save (#984)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    next_note_id,
)
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).resolve().parents[3] / "docs" / "word" / "craft"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def part(data: bytes, name: str) -> Any:
    return ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read(name))


def separators(root: Any) -> list[bytes]:
    return [ET.tostring(el, method="c14n", exclusive=True) for el in root if el.get(W + "type")]


def note_document(kind: str) -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x"), NoteRefItem(kind=kind, note_id="1")])]
    notes = doc.en if kind == "en" else doc.fn
    notes["1"] = Story(kind="note", blocks=[Paragraph(runs=[TextItem("note")])])
    return doc


def with_separators(kind: str, xml: str) -> bytes:
    """A document with one note whose separators are replaced with ``xml``."""
    name = "word/endnotes.xml" if kind == "en" else "word/footnotes.xml"
    out = io.BytesIO()
    source = io.BytesIO(write_docx(note_document(kind)))
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(out, "w") as z:
        for item in src.namelist():
            data = src.read(item)
            if item == name:
                root = ET.fromstring(data)
                note = ET.tostring(root[-1], encoding="unicode")
                tag = root.tag.replace(W, "")
                data = (
                    f'<w:{tag} xmlns:w="{W[1:-1]}" xmlns:w14="{W14}" xmlns:mc="{MC}" '
                    f'mc:Ignorable="w14">{xml}{note}</w:{tag}>'
                ).encode()
            z.writestr(item, data)
    return out.getvalue()


@pytest.mark.parametrize("name", ["footnotes", "endnotes"])
@pytest.mark.parametrize(
    "fixture", ["atb__footnotes_endnotes.docx", "libreoffice__0119b2a76cd3__tdf66496.docx"]
)
def test_footnote_and_endnote_separators_of_the_fixtures(fixture: str, name: str) -> None:
    source = (CRAFT / fixture).read_bytes()
    before = part(source, f"word/{name}.xml")
    after = part(write_docx(read_docx(source)), f"word/{name}.xml")
    assert len(separators(before)) >= 2
    assert separators(after) == separators(before)


@pytest.mark.parametrize("kind", ["fn", "en"])
def test_footnote_and_endnote_specials_keep_everything(kind: str) -> None:
    tag, name = ("endnote", "endnotes") if kind == "en" else ("footnote", "footnotes")
    xml = "".join(
        f'<w:{tag} w:type="{special}" w:id="{i}"><w:p w14:paraId="0000000{i + 2}"><w:pPr>'
        f'<w:pBdr><w:top w:val="single" w:sz="4" w:space="1" w:color="FF0000"/></w:pBdr>'
        f'<w:spacing w:after="0"/></w:pPr><w:r>{body}</w:r></w:p></w:{tag}>'
        for i, (special, body) in enumerate(
            [
                ("separator", "<w:separator/>"),
                ("continuationSeparator", "<w:t>continued</w:t>"),
                ("continuationNotice", "<w:t>more</w:t>"),
            ],
            start=-1,
        )
    )
    source = with_separators(kind, xml.replace('w:id="1"', 'w:id="7"'))
    doc = read_docx(source)
    assert next_note_id(doc, kind) == "8"  # 7 is the continuation notice's
    after = part(write_docx(doc), f"word/{name}.xml")
    assert separators(after) == separators(part(source, f"word/{name}.xml"))
    assert after.get(f"{{{MC}}}Ignorable") == "w14"
    assert [el.get(W + "id") for el in after] == ["-1", "0", "7", "1"]


@pytest.mark.parametrize("kind", ["fn", "en"])
def test_footnote_and_endnote_separators_are_made_for_new_notes(kind: str) -> None:
    name = "endnotes" if kind == "en" else "footnotes"
    root = part(write_docx(note_document(kind)), f"word/{name}.xml")
    assert [(el.get(W + "id"), el.get(W + "type")) for el in root] == [
        ("-1", "separator"),
        ("0", "continuationSeparator"),
        ("1", None),
    ]


def test_footnote_numbers_never_meet_a_separator() -> None:
    doc = note_document("fn")
    assert next_note_id(Document(), "fn") == "1"
    assert next_note_id(doc, "fn") == "2"
    doc.keep["fn_special"] = {"1": f'<w:footnote xmlns:w="{W[1:-1]}" w:id="1"/>'}
    root = part(write_docx(doc), "word/footnotes.xml")
    assert [el.get(W + "id") for el in root] == ["-1", "0", "1"]
