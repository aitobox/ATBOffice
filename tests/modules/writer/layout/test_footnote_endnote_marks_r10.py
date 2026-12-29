# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Note marks: endnotes count i, ii, iii, and the text of a note starts with its mark (#1089)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    plain_text,
    plen,
    reindex,
)
from atboffice.modules.writer.models.mailmerge import MailMergeDataSource, MailMergeEngine
from atboffice.modules.writer.models.properties import RunProperties, SectionProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.vfs import etree as ET

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NOTES = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__1ac0a2887ad2__inline-endnote-and-footnote.docx"
)


def _note_pr(kind: str, fmt: str) -> str:
    return f'<w:{kind}Pr xmlns:w="{W}"><w:numFmt w:val="{fmt}"/></w:{kind}Pr>'


def _shown(frag: Any) -> str:
    return "".join(po.text for line in frag.lines for po in line.portions)


def _body(doc: Document) -> list[str]:
    return [
        _shown(f)
        for page in paginate_document(doc).pages
        for region in page.regions
        for col in region.columns
        for f in col.fragments
    ]


def _footnotes(doc: Document) -> list[str]:
    areas = [page.footnote_area for page in paginate_document(doc).pages]
    return [_shown(f) for area in areas if area is not None for f in area.fragments]


def _doc(kind: str, *ids: str, mark: RunProperties | bool | None = None) -> Document:
    doc = Document()
    notes = doc.en if kind == "en" else doc.fn
    runs: list[Any] = [TextItem("Text")]
    for nid in ids:
        runs.append(NoteRefItem(kind=kind, note_id=nid))
        notes[nid] = Story(blocks=[Paragraph(runs=[TextItem(" note")])], number_mark=mark)
    doc.main.blocks = [Paragraph(runs=runs)]
    reindex(doc)
    return doc


def test_marks_of_the_file_and_its_notes(tmp_path: Path) -> None:
    doc = read_docx(NOTES)
    texts = _body(doc)
    assert "Table1 of contents:i" in texts
    assert texts[-1] == "i This is an endnote"
    assert _footnotes(doc) == ["1 This is a footnote"]

    # Only shown: the text of the notes is as it was, and saved with one mark each.
    assert plain_text(doc.fn["1"].blocks[0]) == " This is a footnote"
    write_docx(doc, str(tmp_path / "notes.docx"))
    with zipfile.ZipFile(tmp_path / "notes.docx") as z:
        for part, tag in (("footnotes", "footnoteRef"), ("endnotes", "endnoteRef")):
            root = ET.fromstring(z.read(f"word/{part}.xml"))
            assert len(list(root.iter(f"{{{W}}}{tag}"))) == 1
    assert _footnotes(read_docx(tmp_path / "notes.docx")) == ["1 This is a footnote"]


def test_the_mark_of_a_note_is_raised_and_small() -> None:
    page = paginate_document(read_docx(NOTES)).pages[0]
    mark, *text = page.footnote_area.fragments[0].lines[0].portions
    assert (mark.text, mark.length, mark.char_offset) == ("1", 0, 0)
    assert mark.baseline_shift > 0 and mark.font_size < text[-1].font_size
    assert text[0].char_offset == 0


@pytest.mark.parametrize(
    ("kind", "fmt", "want"),
    [("en", None, "iii"), ("fn", None, "3"), ("en", "decimal", "3"), ("fn", "upperLetter", "C")],
)
def test_formats_of_the_document_and_the_section(kind: str, fmt: str | None, want: str) -> None:
    tag = "endnote" if kind == "en" else "footnote"
    by_section, by_settings = (_doc(kind, "3") for _ in range(2))
    for doc in (by_section, by_settings):  # the third note of the document (#1198)
        doc.keep["note_counting"] = {kind: {"start": 3}}
    if fmt is not None:
        by_section.sect.kept_xml[f"{tag}Pr"] = _note_pr(tag, fmt)
        by_settings.keep["note_formats"] = {kind: fmt}
    for doc in (by_section, by_settings):
        assert _body(doc)[0] == f"Text{want}"
        assert (_body(doc)[-1] if kind == "en" else _footnotes(doc)[0]) == f"{want} note"


def test_each_section_has_its_own_format() -> None:
    doc = _doc("fn", "1")
    doc.main.blocks[0].sect = SectionProperties(
        kept_xml={"footnotePr": _note_pr("footnote", "lowerLetter")}
    )
    doc.main.blocks.append(Paragraph(runs=[NoteRefItem(kind="fn", note_id="2")]))
    doc.fn["2"] = Story(blocks=[Paragraph(runs=[TextItem(" two")])])
    reindex(doc)
    assert _body(doc) == ["Texta", "2"]
    assert _footnotes(doc) == ["a note", "2 two"]


def test_settings_format_is_read_and_kept(tmp_path: Path) -> None:
    changed = tmp_path / "changed.docx"
    with zipfile.ZipFile(NOTES) as src, zipfile.ZipFile(changed, "w") as out:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/settings.xml":
                data = data.replace(b"<w:endnotePr>", b'<w:endnotePr><w:numFmt w:val="decimal"/>')
            out.writestr(name, data)
    doc = read_docx(changed)
    assert _body(doc)[-1] == "1 This is an endnote"
    write_docx(doc, str(tmp_path / "saved.docx"))
    assert _body(read_docx(tmp_path / "saved.docx"))[-1] == "1 This is an endnote"


def test_notes_without_a_mark_stay_without_one() -> None:
    assert _footnotes(_doc("fn", "1", mark=False)) == [" note"]
    doc = _doc("fn", "1")
    doc.main.blocks[0].runs[1].custom_mark = "*"
    assert _body(doc) == ["Text*"]
    assert _footnotes(doc) == [" note"]


def test_a_mark_that_is_not_raised_in_the_file_is_as_large_as_the_text() -> None:
    doc = _doc("fn", "1", mark=RunProperties(sz=9.0, sz_explicit=True))
    mark = paginate_document(doc).pages[0].footnote_area.fragments[0].lines[0].portions[0]
    assert (mark.text, mark.baseline_shift, mark.font_size) == ("1", 0.0, 9.0)


def test_only_the_first_part_of_a_broken_paragraph_has_the_mark() -> None:
    doc = _doc("en", "1")
    doc.en["1"].blocks[0].runs += [BreakItem(break_type="page"), TextItem("rest")]
    assert [t for t in _body(doc) if t][-2:] == ["i note", "rest"]


@pytest.mark.parametrize("bidi", [False, True])
def test_a_long_mark_is_one_character_to_the_caret(qtbot: Any, bidi: bool) -> None:
    doc = _doc("en", "8")
    doc.keep["note_counting"] = {"en": {"start": 8}}  # viii
    para = doc.main.blocks[0]
    para.p_pr.bidi = bidi
    para.runs.append(TextItem(" after"))
    if bidi:
        para.runs[0].text, para.runs[-1].text = "שלום", " עולם"
        for run in para.runs:
            run.r_pr.rtl = True
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    line = view.pagination.pages[0].regions[0].columns[0].fragments[0].lines[0]
    last = line.portions[-1]
    assert last.char_offset + last.length == plen(para) == 11 - bidi
    geometry = view.controller.line_geometry(line)
    xs = [geometry.offset_to_x(i) for i in range(plen(para) + 1)]
    assert xs == sorted(xs, reverse=bidi) and len(set(xs)) == len(xs)
    # Where right-to-left text meets the Latin mark, a place belongs to two offsets.
    shared = {4, 5} if bidi else set()
    for offset, x in enumerate(xs):
        if offset not in shared:
            assert geometry.x_to_offset(x) == offset


def test_the_caret_of_a_note_starts_after_its_mark(qtbot: Any) -> None:
    doc = _doc("en", "1")
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    note = doc.en["1"].blocks[0]
    page = view.pagination.pages[0]
    _page, point, _height = view.controller.pos_to_canvas(DocPos(note.id, 0))
    assert point.x() > page.body_left + 1.0


def test_marks_follow_the_paragraphs_when_they_are_reordered() -> None:
    doc = _doc("en", "1")
    doc.en["1"].blocks.append(Paragraph(runs=[TextItem(" second")]))
    reindex(doc)
    assert _body(doc)[-2:] == ["i note", " second"]
    doc.en["1"].blocks.reverse()
    reindex(doc)
    assert _body(doc)[-2:] == ["i second", " note"]


def test_a_reference_takes_the_format_of_the_section_it_moves_to() -> None:
    doc = _doc("fn", "1")
    para = doc.main.blocks[0]
    para.sect = SectionProperties(kept_xml={"footnotePr": _note_pr("footnote", "lowerLetter")})
    doc.main.blocks.append(Paragraph(runs=[TextItem("end")]))
    reindex(doc)
    assert _body(doc) == ["Texta", "end"]
    para.sect = None
    reindex(doc)
    assert _body(doc) == ["Text1", "end"]
    assert _footnotes(doc) == ["1 note"]


def test_unchanged_marks_keep_the_laid_out_paragraphs() -> None:
    doc = _doc("en", "1")
    paginate_document(doc)
    cache = doc._layout_cache
    paginate_document(doc)
    assert doc._layout_cache is cache


@pytest.mark.parametrize("kind", ["fn", "en"])
def test_each_merged_letter_has_its_own_mark(kind: str) -> None:
    source = MailMergeDataSource(fields=["Name"], rows=[["a"], ["b"], ["c"]])
    merged = MailMergeEngine(data_source=source).build_merged_document(_doc(kind, "1"))
    assert merged is not None
    shown = _footnotes(merged) if kind == "fn" else _body(merged)[-3:]
    want = "123" if kind == "fn" else ("i", "ii", "iii")
    assert shown == [f"{mark} note" for mark in want]


def test_marks_are_not_spell_checked(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    view = WriterCanvasView(_doc("en", "44"))  # xliv
    qtbot.addWidget(view)
    checked: list[str] = []
    monkeypatch.setattr(
        view, "_draw_spellcheck_for_text", lambda _p, _f, text, *_a, **_k: checked.append(text)
    )
    page = view.pagination.pages[0]
    image = QImage(900, 1200, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    view._paint_page_content(painter, QRectF(0, 0, 816, 1056), page)
    painter.end()
    assert "Text" in checked and "xliv" not in checked
