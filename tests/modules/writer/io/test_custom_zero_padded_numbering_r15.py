# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""List numbers with leading zeros, a format Word 2010 writes as custom (#1201)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import format_number, paginate_document
from atboffice.modules.writer.models.document import Document

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__038cc85e7ec2__arabic-zero4-numbering.docx"
)
FOUR = "0001, 0002, 0003, ..."
CUSTOM = f'<w:numFmt w:val="custom" w:format="{FOUR}"/>'


def _changed(path: Path, old: str, new: str) -> Path:
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(path, "w") as out:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/numbering.xml":
                assert old.encode() in data
                data = data.replace(old.encode(), new.encode())
            out.writestr(name, data)
    return path


def _first_line(doc: Document) -> str:
    frag = paginate_document(doc).pages[0].regions[0].columns[0].fragments[0]
    return "".join(po.text for po in frag.lines[0].portions)


def test_the_file_shows_four_digits_and_keeps_its_numbering(tmp_path: Path) -> None:
    doc = read_docx(FIXTURE)
    assert _first_line(doc) == "0001.\tA"
    write_docx(doc, str(tmp_path / "saved.docx"))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(tmp_path / "saved.docx") as b:
        assert set(a.namelist()) <= set(b.namelist())
        assert a.read("word/numbering.xml") == b.read("word/numbering.xml")
    assert _first_line(read_docx(tmp_path / "saved.docx")) == "0001.\tA"


@pytest.mark.parametrize(
    ("pattern", "want"),
    [
        ("001, 002, 003, ...", "001."),
        ("00001, 00002, 00003, ...", "00001."),
        ("a, ç, ĝ, ...", "1."),  # not known here: the fallback
    ],
)
def test_other_custom_formats(tmp_path: Path, pattern: str, want: str) -> None:
    path = _changed(tmp_path / "changed.docx", FOUR, pattern)
    assert _first_line(read_docx(path)) == f"{want}\tA"


def test_a_custom_format_without_alternate_content(tmp_path: Path) -> None:
    xml = zipfile.ZipFile(FIXTURE).read("word/numbering.xml").decode()
    start = xml.index("<mc:AlternateContent>")
    end = xml.index("</mc:AlternateContent>") + len("</mc:AlternateContent>")
    path = _changed(tmp_path / "plain.docx", xml[start:end], CUSTOM)
    assert _first_line(read_docx(path)) == "0001.\tA"


def test_a_level_a_list_overrides(tmp_path: Path) -> None:
    doc = read_docx(FIXTURE)
    num_id = str(doc.main.blocks[0].p_pr.num.id)
    override = doc.numbering["nums"][num_id]["ov"]
    override[0] = {"fmt": "upperRoman"}
    assert _first_line(doc) == "I.\tA"
    override[0] = {"fmt": "custom", "format": "001, 002, 003, ..."}
    assert _first_line(doc) == "001.\tA"


def test_a_numbering_part_written_anew_has_the_format(tmp_path: Path) -> None:
    doc = read_docx(FIXTURE)
    fresh = Document(main=doc.main, numbering=doc.numbering, styles=doc.styles)
    write_docx(fresh, str(tmp_path / "fresh.docx"))
    with zipfile.ZipFile(tmp_path / "fresh.docx") as z:
        xml = z.read("word/numbering.xml").decode()
    assert f'<mc:Choice Requires="w14">{CUSTOM}</mc:Choice>' in xml
    assert "xmlns:w14=" in xml  # which Requires names
    assert _first_line(read_docx(tmp_path / "fresh.docx")) == "0001.\tA"


@pytest.mark.parametrize(
    ("number", "fmt", "pattern", "want"),
    [
        (12, "custom", "001, 002, 003, ...", "012"),
        (12345, "custom", FOUR, "12345"),
        (7, "custom", None, "7"),
        (7, "custom", "1, 2, 3, ...", "7"),
        (7, "decimal", FOUR, "7"),
        (7, "decimalZero", None, "07"),
        (12, "decimalZero", None, "12"),
    ],
)
def test_format_number(number: int, fmt: str, pattern: str | None, want: str) -> None:
    assert format_number(number, fmt, pattern) == want
