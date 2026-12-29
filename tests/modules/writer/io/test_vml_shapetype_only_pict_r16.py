# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A w:pict that only declares a shape type draws nothing (#1224)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.drawing import PictureItem

FIXTURE = (
    Path(__file__).parents[3] / "docs/word/craft/libreoffice__58bda86cda29__activex_textbox.docx"
)


def test_the_declaration_takes_no_room() -> None:
    doc = read_docx(FIXTURE)
    pics = [r for b in doc.main.blocks for r in b.runs if isinstance(r, PictureItem)]
    assert [p.empty_container for p in pics] == [True, False, False]
    fragments = paginate_document(doc).pages[0].regions[0].columns[0].fragments
    first, second = (f.lines[0] for f in fragments[:2])
    assert [round(p.width, 1) for p in first.portions if p.data is pics[0]] == [0.0]
    # Both text boxes start at the left margin.
    for line, pic in ((first, pics[1]), (second, pics[2])):
        at = next(i for i, p in enumerate(line.portions) if p.data is pic)
        assert line.indent_left + sum(p.width for p in line.portions[:at]) == pytest.approx(0.0)


def test_the_declaration_is_saved(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    write_docx(read_docx(FIXTURE), str(out))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) <= set(b.namelist())
        xml = b.read("word/document.xml").decode()
    assert 'id="shapetype_75"' in xml
    assert read_docx(out).main.blocks[0].runs[0].empty_container


def test_other_unread_content_still_shows_a_placeholder(tmp_path: Path) -> None:
    path = tmp_path / "unknown.docx"
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(path, "w") as out:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                assert b"</v:shapetype></w:pict>" in data
                data = data.replace(
                    b"</v:shapetype></w:pict>",
                    b'</v:shapetype><x:thing xmlns:x="urn:x"/></w:pict>',
                    1,
                )
            out.writestr(name, data)
    assert not read_docx(path).main.blocks[0].runs[0].empty_container
