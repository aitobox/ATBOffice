# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Notes are numbered by their place, restarting where the document says (#1198)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.note_marks import note_marks
from atboffice.modules.writer.layout.pagination import PaginationResult, paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import SectionProperties

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__020e5142eded__tdf92470_footnoteRestart.docx"
)


def _marks(result: PaginationResult) -> list[tuple[list[str], list[str]]]:
    """The marks in the text and before the notes, page by page."""
    out = []
    for page in result.pages:
        body = [
            po.text
            for region in page.regions
            for col in region.columns
            for frag in col.fragments
            for line in frag.lines
            for po in line.portions
            if isinstance(po.data, NoteRefItem) and po.length
        ]
        area = page.footnote_area
        notes = [f.lines[0].portions[0].text for f in area.fragments] if area else []
        out.append((body, notes))
    return out


def _doc(*paras: list[str], kind: str = "fn") -> Document:
    """One paragraph per list of note ids; ``"|"`` is a page break."""
    doc = Document()
    notes = doc.en if kind == "en" else doc.fn
    blocks = []
    for ids in paras:
        runs: list[Any] = [TextItem("Text")]
        for nid in ids:
            if nid == "|":
                runs.append(BreakItem(break_type="page"))
                continue
            runs.append(NoteRefItem(kind=kind, note_id=nid))
            notes[nid] = Story(blocks=[Paragraph(runs=[TextItem(" note")])])
        blocks.append(Paragraph(runs=runs))
    doc.main.blocks = blocks
    reindex(doc)
    return doc


def _pr(inner: str, kind: str = "footnote") -> dict[str, str]:
    return {f"{kind}Pr": f'<w:{kind}Pr xmlns:w="{W}">{inner}</w:{kind}Pr>'}


def _body(doc: Document) -> list[str]:
    return [mark for body, _notes in _marks(paginate_document(doc)) for mark in body]


def test_each_page_of_the_file_starts_at_one() -> None:
    page = (["1", "2"], ["1", "2"])
    assert _marks(paginate_document(read_docx(FIXTURE))) == [page, page]


def test_saving_keeps_the_ids_and_the_rules(tmp_path: Path) -> None:
    doc = read_docx(FIXTURE)
    paginate_document(doc)
    write_docx(doc, str(tmp_path / "saved.docx"))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(tmp_path / "saved.docx") as b:
        assert set(a.namelist()) <= set(b.namelist())
        for part in ("word/document.xml", "word/footnotes.xml"):
            for nid in "2345":
                assert f'w:id="{nid}"'.encode() in b.read(part)
        for part in ("word/document.xml", "word/settings.xml"):
            assert b'<w:numRestart w:val="eachPage"/>' in b.read(part)
    page = (["1", "2"], ["1", "2"])
    assert _marks(paginate_document(read_docx(tmp_path / "saved.docx"))) == [page, page]


@pytest.mark.parametrize("kind", ["fn", "en"])
def test_notes_count_in_reading_order_whatever_their_ids(kind: str) -> None:
    doc = _doc(["7"], ["2", "9"], kind=kind)
    assert _body(doc) == (["1", "2", "3"] if kind == "fn" else ["i", "ii", "iii"])


def test_a_note_put_before_the_others_moves_them_on() -> None:
    doc = _doc(["1"], ["2"])
    assert _body(doc) == ["1", "2"]
    doc.main.blocks[0].runs.insert(0, NoteRefItem(kind="fn", note_id="3"))
    doc.fn["3"] = Story(blocks=[Paragraph(runs=[TextItem(" new")])])
    reindex(doc)
    assert _body(doc) == ["1", "2", "3"]


def test_a_mark_of_its_own_is_not_counted() -> None:
    doc = _doc(["1", "2", "3"])
    doc.main.blocks[0].runs[2].custom_mark = "*"
    assert _body(doc) == ["1", "*", "2"]


@pytest.mark.parametrize("kind", ["fn", "en"])
@pytest.mark.parametrize(
    ("inner", "want"),
    [
        ("", [1, 2, 3]),
        ('<w:numRestart w:val="continuous"/>', [1, 2, 3]),
        ('<w:numRestart w:val="eachSect"/>', [1, 2, 1]),
        ('<w:numStart w:val="5"/>', [5, 6, 7]),
        ('<w:numStart w:val="5"/><w:numRestart w:val="eachSect"/>', [5, 6, 5]),
        ('<w:numStart w:val="x"/><w:numRestart w:val="other"/>', [1, 2, 3]),
    ],
)
def test_rules_of_the_sections(kind: str, inner: str, want: list[int]) -> None:
    doc = _doc(["3", "4"], ["5"], kind=kind)
    name = "endnote" if kind == "en" else "footnote"
    kept = _pr('<w:numFmt w:val="decimal"/>' + inner, name)
    doc.main.blocks[0].sect = SectionProperties(kept_xml=dict(kept))
    doc.sect.kept_xml.update(kept)
    reindex(doc)
    assert _body(doc) == [str(n) for n in want]


def test_a_section_goes_before_the_settings() -> None:
    doc = _doc(["1", "|", "2"])
    doc.keep["note_counting"] = {"fn": {"start": 4, "restart": "eachPage"}}
    assert _body(doc) == ["4", "4"]
    doc.sect.kept_xml.update(_pr('<w:numRestart w:val="continuous"/>'))
    assert _body(doc) == ["4", "5"]


def test_endnotes_do_not_restart_on_a_page() -> None:
    doc = _doc(["1", "|", "2"], kind="en")
    doc.keep["note_counting"] = {"en": {"restart": "eachPage"}}
    assert _body(doc) == ["i", "ii"]


def test_a_note_that_moves_to_another_page_is_counted_there() -> None:
    doc = _doc(["1"], ["2"])
    doc.keep["note_counting"] = {"fn": {"restart": "eachPage"}}
    first = paginate_document(doc)
    assert _marks(first) == [(["1", "2"], ["1", "2"])]
    second = doc.main.blocks[1]
    second.runs.insert(0, BreakItem(break_type="page"))
    reindex(doc)
    moved = paginate_document(doc, prev_result=first, dirty_para_ids={second.id})
    assert _marks(moved) == [(["1"], ["1"]), (["1"], ["1"])]
    del second.runs[0]
    reindex(doc)
    assert _body(doc) == ["1", "2"]


def test_numbers_settle_without_laying_out_again() -> None:
    doc = read_docx(FIXTURE)
    paginate_document(doc)
    cache, numbers = doc._layout_cache, dict(note_marks(doc).numbers)
    paginate_document(doc)
    assert doc._layout_cache is cache
    assert note_marks(doc).numbers == numbers
