# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Citations, sources, bibliography, index, merge record, labels, errors, toolbar (#986)."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox, QSpinBox

from atboffice.modules.writer.dialogs import reference_forms
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.io.drawing_patch import PICTURE, RAW_EDITS_KEY
from atboffice.modules.writer.io.sources_part import NS_B
from atboffice.modules.writer.layout.index import entry_code, escaped
from atboffice.modules.writer.layout.pagination import get_hf_story
from atboffice.modules.writer.models.bibliography import (
    citation_code,
    citation_text,
    cited_tags,
    entry_parts,
)
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    NoteRefItem,
    Paragraph,
    Story,
    Table,
    TextItem,
    plain_text,
    reindex,
    sections,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.mailmerge import MailMergeDataSource, MailMergeEngine
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.properties import SectionProperties
from atboffice.modules.writer.models.sources import Bibliography, Source, new_tag
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.ui.shell import quire_citation_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs import etree as ET

ACCEPT = QDialog.DialogCode.Accepted
B = f"{{{NS_B}}}"
KNUTH = {
    "title": "The Art of Computer Programming",
    "author": "Knuth, Donald E.",
    "year": "1997",
    "city": "Reading",
    "container": "Addison-Wesley",
}


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _canvas(win):
    return win.writer_view.canvas_view


def _fill(win, *texts: str) -> list[Paragraph]:
    canvas = _canvas(win)
    canvas.doc.main.blocks = [Paragraph(runs=[TextItem(t)] if t else []) for t in texts]
    reindex(canvas.doc)
    canvas.refresh_layout()
    _select(win, 0, 0, 0)
    return list(canvas.doc.main.paras)


def _select(win, para: int, start: int, end: int) -> None:
    ctrl = _canvas(win).controller
    p = _canvas(win).doc.main.paras[para]
    ctrl.pos = DocPos(p.id, end)
    ctrl.selection = Selection(DocPos(p.id, start), ctrl.pos)


def _text(win) -> list[str]:
    return [plain_text(p) for p in _canvas(win).doc.main.paras]


def _codes(doc: Document) -> list[str]:
    reindex(doc)
    return [r.instr.strip() for p in doc.main.paras for r in p.runs if r.t == "fb"]


def _run(win, name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    result = win.run_command(name, params)
    assert result.ok, result.error
    return result.data


def _accept(monkeypatch, dialog_type, fill=None) -> list:
    shown = []

    def run(self):
        shown.append(self)
        if fill is not None:
            fill(self)
        return ACCEPT

    monkeypatch.setattr(dialog_type, "exec", run)
    return shown


def _part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name)


# -- the text of citations ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("author", "code", "text"),
    [
        ("Knuth, Donald E.", citation_code("T1"), "(Knuth, 1997)"),
        ("Knuth, D; Doe, J", citation_code("T1"), "(Knuth & Doe, 1997)"),
        ("A, B; C, D; E, F", citation_code("T1", "12"), "(A et al., 1997, p. 12)"),
        ("王, 伟", citation_code("T1", "12-14"), "(王, 1997, pp. 12-14)"),
        ("", citation_code("T1"), "(Title, 1997)"),
        ("Knuth, D", "CITATION T1 \\n", "(1997)"),
        ("Knuth, D", "CITATION T1 \\y \\l 2052", "(Knuth)"),
        ("Knuth, D", "CITATION T1 \\l 1033 \\m T2", "(Knuth, 1997; Other, n.d.)"),
        ("Knuth, D", "CITATION gone", None),
    ],
)
def test_citation_text(author: str, code: str, text: str | None) -> None:
    found = Bibliography([Source("T1", author=author, title="Title", year="1997")])
    found.sources.append(Source("T2", title="Other"))
    assert citation_text(found, code) == text


def test_citation_tags() -> None:
    assert cited_tags("CITATION T1 \\l 1033 \\m T2") == ["T1", "T2"]
    assert cited_tags("REF T1") == []
    source = Source("", author="Knuth, D", title="x", year="1997")
    assert new_tag(source, []) == "Knu97"
    assert new_tag(source, ["knu97"]) == "Knu971"


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (
            Source("a", "Book", "Knuth, Donald E.; Doe, Jane", "Art", "1997", "Reading", "AW"),
            "Knuth, D. E., & Doe, J. (1997). Art. Reading: AW.",
        ),
        (
            Source("a", "JournalArticle", "王, 伟", "On X", "", "", "Nature"),
            "王伟. (n.d.). On X. Nature.",
        ),
        (
            Source("a", "InternetSite", "", "Home", "2020", "", "https://example.com"),
            "Home. (2020). Retrieved from https://example.com",
        ),
    ],
)
def test_bibliography_entry(source: Source, text: str) -> None:
    assert "".join(part for part, _italic in entry_parts(source)) == text


# -- citations and sources in a window ---------------------------------------------------


def test_citation_and_bibliography_follow_their_source(quire):
    _fill(quire, "As shown ", "")
    data = _run(quire, "quire.reference.set_sources", {"sources": [KNUTH]})
    assert data["tags"] == ["Knu97"]
    _select(quire, 0, 9, 9)
    _run(quire, "quire.reference.insert_citation", {"tag": "Knu97"})
    _select(quire, 1, 0, 0)
    assert quire.action_registry.trigger_action("insertBibliography")
    entry = "Knuth, D. E. (1997). The Art of Computer Programming. Reading: Addison-Wesley."
    assert _text(quire) == ["As shown (Knuth, 1997)", "", entry]

    changed = {**KNUTH, "tag": "Knu97", "year": "2011"}
    _run(quire, "quire.reference.set_sources", {"sources": [changed]})
    assert _text(quire) == ["As shown (Knuth, 2011)", "", entry.replace("1997", "2011")]
    canvas = _canvas(quire)
    canvas.undo()
    assert _text(quire)[0] == "As shown (Knuth, 1997)"
    assert canvas.doc.bibliography.sources[0].year == "1997"
    canvas.redo()
    assert canvas.doc.bibliography.sources[0].year == "2011"


def test_citation_of_a_new_source_is_one_undo_step(quire, monkeypatch):
    _fill(quire, "x")
    _select(quire, 0, 1, 1)
    _accept(
        monkeypatch,
        reference_forms.SourceDialog,
        lambda d: (d.edit_author.setText("Doe, Jane"), d.edit_title.setText("Notes")),
    )
    result = tools.cite_new_source(quire)
    assert result.ok and _text(quire) == ["x(Doe, n.d.)"]
    entries = [a.text() for a in tools.citation_menu(quire)().actions() if a.text()]
    assert entries[0].startswith("Doe, J. (n.d.). Notes")
    _canvas(quire).undo()
    assert _text(quire) == ["x"] and not _canvas(quire).doc.bibliography.sources


@pytest.mark.parametrize(
    "sources",
    [
        [{"title": " "}],
        [{"title": "a", "tag": "x y"}],
        [{"title": "a", "tag": "T"}, {"title": "b", "tag": "t"}],
        [{"title": "a", "kind": "Song"}],
    ],
)
def test_bibliography_refuses_bad_sources(quire, sources):
    result = quire.run_command("quire.reference.set_sources", {"sources": sources})
    assert not result.ok and result.error.message
    assert not _canvas(quire).doc.bibliography.sources


def test_citation_needs_a_known_source(quire):
    assert not quire.run_command("quire.reference.insert_citation", {"tag": "nope"}).ok


def test_manage_sources_dialog(qtbot, monkeypatch):
    sources = [Source("A1", title="Cited"), Source("B2", title="Free")]
    dialog = reference_forms.ManageSourcesDialog(sources, {"a1"})
    qtbot.addWidget(dialog)
    dialog.list.setCurrentRow(0)
    assert not dialog.btn_delete.isEnabled()  # its citation would show nothing
    dialog.list.setCurrentRow(1)
    dialog.btn_delete.click()
    _accept(monkeypatch, reference_forms.SourceDialog, lambda d: d.edit_title.setText("New"))
    dialog.btn_new.click()
    dialog.list.setCurrentRow(0)
    dialog.btn_edit.click()
    dialog.retranslate_ui()
    assert [(s["tag"], s["title"]) for s in dialog.params()["sources"]] == [
        ("A1", "New"),
        ("New", "New"),
    ]


def test_manage_sources_command(quire, monkeypatch):
    _fill(quire, "x")
    _run(quire, "quire.reference.set_sources", {"sources": [KNUTH]})
    shown = _accept(monkeypatch, reference_forms.ManageSourcesDialog)
    assert quire.action_registry.trigger_action("manageSources")
    assert shown[0].list.count() == 1
    assert _canvas(quire).doc.bibliography.sources[0].tag == "Knu97"


# -- the sources part --------------------------------------------------------------------


def _with_sources(sources: list[Source]) -> bytes:
    doc = Document()
    doc.bibliography.sources = sources
    return write_docx(doc)


def test_bibliography_part_of_a_new_document() -> None:
    source = Source("T1", "Book", "Doe, Jane; ACME", "T", "2001", "C", "P")
    data = _with_sources([source])
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert {"customXml/item1.xml", "customXml/itemProps1.xml"} <= set(names)
    assert b"customXml/item1.xml" in _part(data, "word/_rels/document.xml.rels")
    assert b"itemProps1.xml" in _part(data, "[Content_Types].xml")
    back = read_docx(data)
    assert back.bibliography.sources == [source]
    assert _part(write_docx(back), "customXml/item1.xml") == _part(data, "customXml/item1.xml")
    assert (
        "customXml/item1.xml" not in zipfile.ZipFile(io.BytesIO(write_docx(Document()))).namelist()
    )


def test_bibliography_part_keeps_what_the_dialog_does_not_show() -> None:
    data = _with_sources([Source("T1", title="Old"), Source("T2", title="Same")])
    root = ET.fromstring(_part(data, "customXml/item1.xml"))
    root.set("StyleName", "IEEE")
    for el in root:
        ET.SubElement(el, f"{B}Edition").text = "3"
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            new = ET.tostring(root) if name == "customXml/item1.xml" else src.read(name)
            z.writestr(name, new)
    doc = read_docx(out.getvalue())
    assert not doc.bibliography.is_ours
    first, second = doc.bibliography.sources
    doc.bibliography.sources = [Source("T1", title="New", xml=first.xml), second]
    saved = write_docx(doc)
    after = ET.fromstring(_part(saved, "customXml/item1.xml"))
    assert after.get("StyleName") == "IEEE"
    assert [el.findtext(f"{B}Title") for el in after] == ["New", "Same"]
    assert [el.findtext(f"{B}Edition") for el in after] == ["3", "3"]
    assert "customXml/item2.xml" not in zipfile.ZipFile(io.BytesIO(saved)).namelist()


def test_bibliography_sources_of_the_file_never_block_an_edit(quire):
    """Word's placeholders have no title, and a file may repeat a tag or leave it out."""
    _fill(quire, "x")
    doc = _canvas(quire).doc
    odd = [Source("Placeholder1", kind="Misc"), Source("T", title="a"), Source("T", title="b")]
    odd.append(Source("", title="no tag"))
    doc.bibliography.sources = list(odd)
    listed = _run(quire, "quire.reference.list_sources")["sources"]
    _run(quire, "quire.reference.set_sources", {"sources": [*listed, KNUTH]})
    assert _canvas(quire).doc.bibliography.sources[:4] == odd
    assert citation_text(doc.bibliography, "CITATION Placeholder1") == "(Placeholder1, n.d.)"


def test_citation_of_an_untouched_source_keeps_its_text(quire):
    from atboffice.modules.writer.commands.insert import field_items
    from atboffice.modules.writer.models.properties import RunProperties

    p = _fill(quire, "")[0]
    p.runs = field_items("CITATION Lost", "(As Word wrote it)", RunProperties())
    reindex(_canvas(quire).doc)
    _run(quire, "quire.reference.set_sources", {"sources": [KNUTH]})
    assert _text(quire) == ["(As Word wrote it)"]


def test_bibliography_part_of_a_strict_file() -> None:
    from atboffice.modules.writer.io.sources_part import NS_B_STRICT

    data = _with_sources([Source("T1", title="Old")])
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            z.writestr(name, src.read(name).replace(NS_B.encode(), NS_B_STRICT.encode()))
    doc = read_docx(out.getvalue())
    assert [s.title for s in doc.bibliography.sources] == ["Old"]
    doc.bibliography.sources = [*doc.bibliography.sources, Source("T2", title="New")]
    saved = write_docx(doc)
    assert "customXml/item2.xml" not in zipfile.ZipFile(io.BytesIO(saved)).namelist()
    assert [s.title for s in read_docx(saved).bibliography.sources] == ["Old", "New"]


# -- the index ---------------------------------------------------------------------------


def test_index_keeps_the_sections_word_puts_it_in(quire):
    from atboffice.modules.writer.models.document import (
        FieldBeginItem,
        FieldEndItem,
        FieldSeparateItem,
    )
    from atboffice.modules.writer.models.properties import SectionProperties

    _fill(quire, "apple", "")
    _run(quire, "quire.reference.mark_index_entry", {"text": "apple", "range": {"start": [0, 5]}})
    doc = _canvas(quire).doc
    before = SectionProperties(sect_type="oddPage")
    columns = SectionProperties(sect_type="continuous")
    columns.cols.num = 2
    begin = FieldBeginItem(field_type="INDEX", instr=' INDEX \\e "\t" \\c "2" ')
    doc.main.blocks[1:] = [
        Paragraph(runs=[begin, FieldSeparateItem()], sect=before),
        Paragraph(runs=[TextItem("old, 1")]),
        Paragraph(runs=[TextItem("older, 1")], sect=columns),
        Paragraph(runs=[FieldEndItem(), TextItem("after")]),
    ]
    reindex(doc)
    for _ in range(2):  # a second update finds the same places
        _run(quire, "quire.reference.update_index")
        doc = _canvas(quire).doc
        assert _text(quire) == ["apple", "", "apple\t1", "after"]
        kinds = [p.sect.sect_type if p.sect else None for p in doc.main.paras]
        assert kinds == [None, "oddPage", "continuous", None]
    width = columns.pg_w - columns.ml - columns.mr
    assert doc.main.paras[2].p_pr.tabs[0].pos == pytest.approx((width - 36) / 2, abs=0.1)
    sections = _part(write_docx(doc), "word/document.xml").count(b"<w:sectPr")
    assert sections == 3


def test_index_entry_code() -> None:
    assert entry_code("a") == 'XE "a"'
    assert entry_code('say "hi"', bold=True, italic=True) == 'XE "say \\"hi\\"" \\b \\i'
    assert entry_code(escaped("10:30") + ":sub", see="See b") == 'XE "10\\:30:sub" \\t "See b"'


def _break_pages(win) -> None:
    doc = _canvas(win).doc
    for p in doc.main.paras[1:]:
        p.runs.insert(0, BreakItem("page"))
    reindex(doc)
    _canvas(win).refresh_layout()


def test_index_lists_the_marked_text_with_its_pages(quire):
    _fill(quire, "pear and apple", "apple", "zebra 10:30", "")
    _break_pages(quire)
    mark = "quire.reference.mark_index_entry"
    assert _run(quire, mark, {"text": "apple", "mark_all": True})["marked"] == 2
    _run(
        quire, mark, {"text": "apple", "subentry": "red", "bold": True, "range": {"start": [2, 1]}}
    )
    _run(quire, mark, {"text": "10:30", "range": {"start": [2, 1]}})
    _run(quire, mark, {"text": "pear", "see": "See apple", "range": {"start": [0, 4]}})
    _select(quire, 3, 0, 0)
    _run(quire, "quire.reference.insert_index")
    index = ["10:30, 3", "apple, 1, 2", "red, 3", "pear. See apple"]
    assert _text(quire)[-4:] == index
    doc = _canvas(quire).doc
    styles = [p.p_pr.style for p in doc.main.paras[-4:]]
    assert styles == ["Index1", "Index1", "Index2", "Index1"]
    bold = [r.text for r in doc.main.paras[-2].runs if r.t == "text" and r.r_pr.b]
    assert bold == ["3"]

    _run(quire, mark, {"text": "zebra", "range": {"start": [2, 6]}})
    assert _text(quire)[-4:] == index
    assert quire.action_registry.trigger_action("updateIndex")
    assert _text(quire)[-5:] == [*index, "zebra, 3"]
    _canvas(quire).undo()
    assert _text(quire)[-4:] == index


def test_index_survives_a_save(quire):
    _fill(quire, "apple", "")
    _run(quire, "quire.reference.mark_index_entry", {"text": "apple", "range": {"start": [0, 5]}})
    _select(quire, 1, 0, 0)
    _run(quire, "quire.reference.insert_index", {"right_align": True})
    data = write_docx(_canvas(quire).doc)
    back = read_docx(data)
    assert _codes(back) == ['XE "apple"', 'INDEX \\e "\t" \\z "1033"']
    assert plain_text(back.main.paras[-1]) == "apple\t1"
    xml = _part(data, "word/document.xml").decode()
    assert xml.index("XE") < xml.index("INDEX") and 'w:val="Index1"' in xml


def test_index_styles_are_added_to_a_file_without_them(quire):
    from atboffice.modules.writer.models.styles import ensure_builtin_style

    data = write_docx(Document())
    styles = ET.fromstring(_part(data, "word/styles.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for el in list(styles):
        if (el.get(f"{w}styleId") or "").startswith("Index"):
            styles.remove(el)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            new = ET.tostring(styles) if name == "word/styles.xml" else src.read(name)
            z.writestr(name, new)
    doc = read_docx(out.getvalue())
    ensure_builtin_style(doc, "Index1")
    assert b'w:styleId="Index1"' in _part(write_docx(doc), "word/styles.xml")


def test_index_with_unknown_options_is_left_alone(quire):
    _fill(quire, "apple", "")
    _run(quire, "quire.reference.mark_index_entry", {"text": "apple", "range": {"start": [0, 5]}})
    _select(quire, 1, 0, 0)
    _run(quire, "quire.reference.insert_index")
    doc = _canvas(quire).doc
    begin = next(r for p in doc.main.paras for r in p.runs if r.t == "fb" and "INDEX" in r.instr)
    begin.instr = ' INDEX \\p "a-m" '
    result = quire.run_command("quire.reference.update_index")
    assert not result.ok and result.error.message
    assert _text(quire)[-1] == "apple, 1"


def test_index_commands_say_why_they_do_nothing(quire):
    _fill(quire, "apple")
    for name, params in (
        ("update_index", {}),
        ("mark_index_entry", {"text": " "}),
        ("mark_index_entry", {"text": "pear", "mark_all": True}),
    ):
        assert not quire.run_command(f"quire.reference.{name}", params).ok
    _run(quire, "quire.reference.insert_index")
    assert len(_text(quire)) == 2  # says that there are no entries


def test_mark_index_entry_from_the_selection(quire, monkeypatch):
    _fill(quire, "one apple")
    _select(quire, 0, 4, 9)
    shown = _accept(monkeypatch, reference_forms.MarkEntryDialog, lambda d: d.check_bold.click())
    assert quire.action_registry.trigger_action("markIndexEntry")
    assert shown[0].edit_text.text() == "apple"
    assert _codes(_canvas(quire).doc) == ['XE "apple" \\b']
    assert _text(quire) == ["one apple"]
    shown[0].edit_see.setText("See x")
    assert not shown[0].params()["bold"]


def test_update_fields_leaves_citations_and_indexes_alone(quire):
    from atboffice.modules.writer.views import doc_actions

    _fill(quire, "apple", "")
    _run(quire, "quire.reference.set_sources", {"sources": [KNUTH]})
    _run(quire, "quire.reference.insert_citation", {"tag": "Knu97"})
    _run(quire, "quire.reference.mark_index_entry", {"text": "apple"})
    _select(quire, 1, 0, 0)
    _run(quire, "quire.reference.insert_bibliography")
    before = _text(quire)
    updates = [n for n in dir(doc_actions) if n.startswith("update") and "field" in n]
    assert updates
    for name in updates:
        getattr(doc_actions, name)(_canvas(quire))
    assert _text(quire) == before


# -- mailings ----------------------------------------------------------------------------


def _engine(win, *names: str) -> MailMergeEngine:
    engine = win.writer_view.mailmerge_engine
    engine.set_data_source(
        MailMergeDataSource(name="people", fields=["Name"], rows=[[n] for n in names])
    )
    win._refresh_mm_record_combo()
    return engine


def _field(name: str = "Name") -> list[Any]:
    from atboffice.modules.writer.commands.insert import field_items
    from atboffice.modules.writer.models.properties import RunProperties

    return field_items(f"MERGEFIELD {name}", f"«{name}»", RunProperties())


def test_merge_record_box(quire, monkeypatch):
    p = _fill(quire, "")[0]
    p.runs = _field()
    box = tools.record_box(quire)(quire)
    assert isinstance(box, QSpinBox) and not box.isEnabled()
    assert tools.ask_record(quire) is None  # no data source yet
    engine = _engine(quire, "Ann", "Bob", "Cy")
    assert box.isEnabled() and box.maximum() == 3
    engine.preview = True
    box.setValue(2)
    assert engine.current_record == 1 and _text(quire) == ["Bob"]
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a, **k: (3, True))
    assert quire.action_registry.trigger_action("mmRecord")
    assert box.value() == 3 and _text(quire) == ["Cy"]
    assert not quire.run_command("quire.mailings.go_to_record", {"record": 4}).ok


def _labels(win, cols: int = 2) -> Table:
    table = create_simple_table(2, cols)
    doc = _canvas(win).doc
    table.rows[0].cells[0].blocks = [
        Paragraph(runs=[TextItem("To: "), *_field()]),
        Paragraph(runs=[TextItem("Street")]),
    ]
    doc.main.blocks = [table, Paragraph()]
    reindex(doc)
    _canvas(win).refresh_layout()
    return table


def _cells(doc: Document) -> list[list[str]]:
    return [
        [plain_text(p) for p in cell.blocks]
        for block in doc.main.blocks
        if isinstance(block, Table)
        for row in block.rows
        for cell in row.cells
    ]


def test_update_labels_and_mail_merge(quire):
    _fill(quire, "")
    _labels(quire)
    assert quire.action_registry.trigger_action("mmUpdateLabels")
    doc = _canvas(quire).doc
    other = ["«Next Record»To: «Name»", "Street"]
    assert _cells(doc) == [["To: «Name»", "Street"], other, other, other]
    assert quire.action_registry.trigger_action("mmUpdateLabels")  # again: no second NEXT
    assert _cells(doc)[1] == other

    engine = _engine(quire, "Ann", "Bob", "Cy", "Di", "Ed")
    merged = engine.build_merged_document(doc)
    assert _cells(merged) == [
        *([f"To: {n}", "Street"] for n in ("Ann", "Bob", "Cy", "Di", "Ed")),
        [""],
        [""],
        [""],
    ]
    _canvas(quire).undo()
    _canvas(quire).undo()
    assert _cells(_canvas(quire).doc)[1] == [""]


def test_update_labels_skips_the_gaps_between_labels(quire):
    _fill(quire, "")
    table = _labels(quire, 3)
    for row in table.rows:
        row.cells[1].tc_pr.w = 8.0
    assert _run(quire, "quire.mailings.update_labels")["labels"] == 4
    assert _cells(_canvas(quire).doc)[1] == [""]


def test_update_labels_needs_a_table(quire):
    _fill(quire, "no table")
    assert not quire.run_command("quire.mailings.update_labels").ok


def test_mail_merge_result_has_its_text_and_tables(quire):
    """The merged document came out empty: only its list of paragraphs was filled in."""
    _fill(quire, "")
    doc = _canvas(quire).doc
    note = Paragraph(runs=[TextItem("note")])
    doc.fn = {"1": Story(kind="footnote", blocks=[note])}
    table = create_simple_table(1, 1)
    table.rows[0].cells[0].blocks = [Paragraph(runs=_field())]
    first = Paragraph(runs=[TextItem("Hi "), *_field(), NoteRefItem(kind="fn", note_id="1")])
    doc.main.blocks = [first, table]
    reindex(doc)
    merged = _engine(quire, "Ann", "Bob").build_merged_document(doc)
    back = read_docx(write_docx(merged))
    reindex(back)
    assert [plain_text(p) for p in back.main.paras][:2] == ["Hi Ann", "Ann"]
    assert "Hi Bob" in [plain_text(p) for p in back.main.paras]
    assert _cells(back) == [["Ann"], ["Bob"]]
    assert sorted(back.fn) == ["1", "2"]
    ids = [p.id for p in merged.main.paras]
    assert len(ids) == len(set(ids))
    assert _cells(doc) == [["«Name»"]]  # the letter itself is as it was


def _headers(doc: Document, kind: str = "hdr", page_type: str = "default") -> list[str | None]:
    """The text of the header each section shows, as Word and the layout look it up."""
    sects = sections(doc)
    found = [get_hf_story(sects, i, kind, page_type, doc.hf) for i in range(len(sects))]
    return [plain_text(s.blocks[0]) if s is not None else None for s in found]


def _letter(sect: SectionProperties | None = None, **stories: Story) -> Document:
    """A letter with stories named ``hdr_default``, ``ftr_first`` ... for its last section."""
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Hi "), *_field()])]
    for name, story in stories.items():
        kind, page_type = name.split("_")
        doc.hf[name] = story
        doc.sect.refs[kind][page_type] = name
    if sect is not None:
        doc.main.blocks[0].sect = sect
        doc.main.blocks.append(Paragraph(runs=[TextItem("page two")]))
    reindex(doc)
    return doc


def _story(*runs, kind: str = "header") -> Story:
    return Story(kind=kind, blocks=[Paragraph(runs=list(runs))])


def _merge(doc: Document, *names: str, doc_type: str = "letters") -> Document:
    source = MailMergeDataSource(name="people", fields=["Name"], rows=[[n] for n in names])
    merged = MailMergeEngine(data_source=source, doc_type=doc_type).build_merged_document(doc)
    assert merged is not None
    return merged


def _names(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert len(z.namelist()) == len(set(z.namelist()))
        return z.namelist()


def _png(color: str) -> bytes:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(out, "PNG")
    return bytes(out.data().data())


def _pictures(doc: Document) -> list[bytes | None]:
    """What the picture in each header shows, found through the relationships of its part."""
    package = doc._source_pkg
    main = {r.id: r for r in package.get_relationships("word/document.xml")}
    out: list[bytes | None] = []
    for entry in sections(doc):
        part = main[entry["sect"].refs["hdr"]["default"]].resolve_target("word/document.xml")
        rels = {r.id: r for r in package.get_relationships(part)}
        blip = next(ET.fromstring(package.read_part(part)).iter("{*}blip"))
        rel = rels.get(next(v for k, v in blip.attrib.items() if k.endswith("}embed")))
        out.append(package.read_part(rel.resolve_target(part)) if rel is not None else None)
    return out


def test_mail_merge_gives_each_letter_its_own_header_and_footer():
    table = create_simple_table(1, 1)
    table.rows[0].cells[0].blocks = [Paragraph(runs=_field())]
    doc = _letter(
        hdr_default=_story(TextItem("To "), *_field()),
        hdr_first=_story(TextItem("Letterhead")),
        ftr_default=Story(kind="footer", blocks=[table, Paragraph()]),
    )
    merged = _merge(doc, "Ann", "Bob", "Cy")
    assert _headers(doc) == ["To «Name»"]  # the letter itself is as it was
    back = read_docx(write_docx(merged))
    for result in (merged, back):
        assert _headers(result) == ["To Ann", "To Bob", "To Cy"]
        assert _headers(result, page_type="first") == ["Letterhead"] * 3
        refs = [entry["sect"].refs for entry in sections(result)]
        assert len({r["hdr"]["first"] for r in refs}) == 1  # nothing to merge: shared
        footers = [result.hf[r["ftr"]["default"]].blocks[0] for r in refs]
        texts = [plain_text(t.rows[0].cells[0].blocks[0]) for t in footers]
        assert texts == ["Ann", "Bob", "Cy"]
        assert len(result.hf) == 7


def test_mail_merge_shares_headers_without_merge_fields():
    doc = _letter(hdr_default=_story(TextItem("Letterhead")))
    merged = _merge(doc, "Ann", "Bob")
    assert list(merged.hf) == ["hdr_default"]
    assert _headers(merged) == ["Letterhead"] * 2


def test_a_directory_keeps_its_one_header():
    doc = _letter(hdr_default=_story(*_field()))
    merged = _merge(doc, "Ann", "Bob", doc_type="directory")
    assert list(merged.hf) == ["hdr_default"] and len(sections(merged)) == 1


def test_a_merged_header_does_not_go_on_into_the_next_letter():
    doc = _letter(SectionProperties(), hdr_default=_story(*_field()))  # none on page one
    merged = _merge(doc, "Ann", "Bob")
    assert _headers(merged) == [None, "Ann", "", "Bob"]
    assert _headers(read_docx(write_docx(merged))) == [None, "Ann", "", "Bob"]

    first = SectionProperties()
    first.refs["hdr"]["default"] = "hdr_default"
    doc = _letter(first, hdr_default=_story(*_field()))
    doc.sect.refs["hdr"].clear()  # page two goes on with the header of page one
    assert _headers(_merge(doc, "Ann", "Bob")) == ["Ann", "Ann", "Bob", "Bob"]


def test_a_rule_in_the_header_does_not_move_the_letter_on():
    next_rule = [FieldBeginItem(field_type="NEXT", instr="NEXT"), FieldEndItem()]
    doc = _letter(hdr_default=_story(*_field(), *next_rule))
    merged = _merge(doc, "Ann", "Bob")
    assert _headers(merged) == ["Ann", "Bob"]
    assert [plain_text(p) for p in merged.main.paras] == ["Hi Ann", "Hi Bob"]


@pytest.mark.parametrize("absolute", [False, True])
def test_merged_headers_of_a_file_keep_their_pictures_and_links(qapp, absolute):
    logo = _png("red")
    picture = PictureItem(name="logo", width=20, height=20, raw_data={"bytes": logo, "ext": "png"})
    link = TextItem("site")
    link.r_pr.link = {"url": "https://example.com/", "anchor": ""}
    data = write_docx(_letter(hdr_default=_story(*_field(), picture, link)))
    assert _pictures(read_docx(data)) == [logo]  # also the first time a header is saved
    if absolute:  # as some programs name their parts
        data = _with_part(data, "word/_rels/document.xml.rels", b'"header1', b'"/word/header1')
    source = read_docx(data)
    merged = _merge(source, "Ann", "Bob")
    used = {r.id for r in source._source_pkg.get_relationships("word/document.xml")}
    assert len(merged.hf) == 2 and not used & set(merged.hf)

    saved = write_docx(merged)
    back = read_docx(saved)
    assert [t[:3] for t in _headers(back)] == ["Ann", "Bob"]
    assert _pictures(back) == [logo, logo]
    assert len([n for n in _names(saved) if n.startswith("word/media/")]) == 1
    for story in back.hf.values():
        links = [r.r_pr.link for r in story.blocks[0].runs if isinstance(r, TextItem)]
        assert [link["url"] for link in links if link] == ["https://example.com/"]
    assert _part(saved, "word/header1.xml") == _part(data, "word/header1.xml")

    # A picture changed after the merge is related to the header it is in.
    last = back.hf[back.sect.refs["hdr"]["default"]]
    item = next(r for r in last.blocks[0].runs if isinstance(r, PictureItem))
    item.raw_data = {"bytes": _png("blue"), "ext": "png", RAW_EDITS_KEY: {PICTURE}}
    assert _pictures(read_docx(write_docx(back))) == [logo, _png("blue")]


def _with_part(data: bytes, name: str, old: bytes, new: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as target:
        for entry in z.namelist():
            part = z.read(entry)
            if entry == name:
                assert old in part
                part = part.replace(old, new)
            target.writestr(entry, part)
    return out.getvalue()


def test_mail_merge_starts_only_the_letters_on_new_pages(quire):
    first = _fill(quire, "", "two columns")[0]
    first.runs = _field()
    first.r_pr.sz = 30.0
    first.sect = SectionProperties()
    doc = _canvas(quire).doc
    doc.sect.sect_type = "continuous"
    merged = _engine(quire, "Ann", "Bob", "Cy").build_merged_document(doc)
    kinds = [p.sect.sect_type for p in merged.main.paras if p.sect] + [merged.sect.sect_type]
    assert kinds == ["nextPage", "continuous"] * 3
    assert merged.main.paras[0].r_pr.sz == 30.0

    first.sect = None  # one continuous section: each letter still gets its page
    merged = quire.writer_view.mailmerge_engine.build_merged_document(doc)
    kinds = [p.sect.sect_type for p in merged.main.paras if p.sect] + [merged.sect.sect_type]
    assert kinds == ["continuous", "nextPage", "nextPage"]


def test_mail_merge_check_errors(quire, monkeypatch):
    p = _fill(quire, "")[0]
    p.runs = [*_field(), *_field("Shoe"), *_field("Shoe")]
    reindex(_canvas(quire).doc)
    said: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _w, _t, text, *a: said.append(text))
    monkeypatch.setattr(QMessageBox, "information", lambda _w, _t, text, *a: said.append(text))
    assert tools.check_errors(quire) is None  # no data source yet
    _engine(quire, "Ann")
    _accept(monkeypatch, reference_forms.CheckErrorsDialog)
    assert quire.action_registry.trigger_action("mmCheckErrors")
    assert len(said) == 1 and said[0].count("Shoe") == 1
    p.runs = _field()
    merged = []
    quire.action_registry.set_handler("mmMergeNew", lambda: merged.append(True))
    tools.check_errors(quire)
    assert len(said) == 2 and not merged
    _accept(
        monkeypatch, reference_forms.CheckErrorsDialog, lambda d: d.radio_merge.setChecked(True)
    )
    tools.check_errors(quire)
    assert merged == [True] and len(said) == 2


# -- the ribbon and the toolbar ----------------------------------------------------------


def _ribbon_commands(items) -> set[str]:
    out: set[str] = set()
    for item in items:
        out |= (
            {item} if isinstance(item, str) else {item.cmd or ""} | _ribbon_commands(item.row or ())
        )
    return out


def test_quire_ribbon_has_the_commands(quire):
    from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec

    spec = build_quire_ribbon_spec(quire)
    shown = {
        tab.tab_id: set().union(*(_ribbon_commands(g.items) for g in tab.groups))
        for tab in spec.tabs
    }
    assert {
        "insertCitation",
        "manageSources",
        "insertBibliography",
        "markIndexEntry",
        "updateIndex",
    } <= shown["references"]
    assert {"mmUpdateLabels", "mmCheckErrors"} <= shown["mailings"]
    assert "customizeToolbar" in spec.file_actions
    for aid in (
        "insertCitation",
        "manageSources",
        "insertBibliography",
        "markIndexEntry",
        "updateIndex",
        "mmUpdateLabels",
        "mmCheckErrors",
        "mmRecord",
        "customizeToolbar",
    ):
        action = quire.action_registry.get_action(aid)
        assert quire.action_registry.has_command(aid) and not action.icon().isNull(), aid


def test_customize_qat_of_quire(quire, monkeypatch):
    from atboffice.ui.dialogs.customize_toolbar_dialog import CustomizeToolbarDialog

    quire.set_theme("blue", style="ribbon")
    bar = quire.ribbon_bar
    before = bar.quick_access()
    try:
        monkeypatch.setattr(CustomizeToolbarDialog, "exec", lambda self: ACCEPT)
        monkeypatch.setattr(CustomizeToolbarDialog, "selected", lambda self: ["save", "bold"])
        assert quire.action_registry.trigger_action("customizeToolbar")
        assert bar.quick_access() == ["save", "bold"]
    finally:
        bar.set_quick_access(before)
        quire.set_theme("blue", style="classic")
