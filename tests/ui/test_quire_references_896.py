# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""References: Add Text, Next Footnote, Show Notes and tables of figures (#896)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog

from atboffice.modules.writer.commands import references
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.dialogs.table_of_figures import TableOfFiguresDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.figures import (
    caption_labels,
    figures_fields,
    figures_instruction,
)
from atboffice.modules.writer.layout.toc import get_paragraph_heading_level
from atboffice.modules.writer.models.document import (
    FieldEndItem,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views import doc_actions
from atboffice.ui.shell import quire_reference_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow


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


def _fill(win, *blocks) -> list[Paragraph]:
    canvas = _canvas(win)
    canvas.doc.main.blocks = [b if not isinstance(b, str) else _para(b) for b in blocks]
    reindex(canvas.doc)
    canvas.refresh_layout()
    paras = list(canvas.doc.main.paras)
    _caret(win, paras[0])
    return paras


def _para(text: str, *items) -> Paragraph:
    return Paragraph(runs=[TextItem(text), *items])


def _caret(win, para: Paragraph, offset: int = 0) -> None:
    canvas = _canvas(win)
    canvas.controller.set_pos(DocPos(para.id, offset))
    canvas.controller.selection = type(canvas.controller.selection)(
        DocPos(para.id, offset), DocPos(para.id, offset)
    )


def _at(win) -> tuple[int, int]:
    pos = _canvas(win).controller.pos
    return pos.para_id, pos.offset


def _caption(text: str, label: str = "Figure", page_break: bool = False) -> Paragraph:
    from atboffice.modules.writer.commands.insert import field_items
    from atboffice.modules.writer.models.properties import RunProperties

    runs = [TextItem(f"{label} "), *field_items(f"SEQ {label} \\* ARABIC", "1", RunProperties())]
    p = Paragraph(runs=[*runs, TextItem(text)])
    p.p_pr.style = "Caption"
    p.p_pr.page_break_before = page_break
    return p


def _entry(menu, text: str):
    return next(a for a in menu.actions() if a.text() == text)


def test_references_tab_offers_words_controls(quire):
    quire.set_theme("blue", style="ribbon")
    tab = next(t for t in quire.ribbon_bar.spec.tabs if t.tab_id == "references")
    ids = {getattr(i, "cmd", i) for g in tab.groups for i in g.items}
    new = {"addText", "nextFootnote", "showNotes", "insertTableOfFigures", "updateTableOfFigures"}
    assert new <= ids
    assert all(quire.action_registry.has_command(aid) for aid in new)


# -- Add Text ----------------------------------------------------------------------------


def test_add_text_sets_the_level_and_undoes(quire):
    first, _second = _fill(quire, "one", "two")
    menu = tools.add_text_menu(quire)()
    assert [a.text() for a in menu.actions()] == ["不在目录中显示", "1 级", "2 级", "3 级"]
    assert [a.isChecked() for a in menu.actions()] == [True, False, False, False]
    _entry(menu, "2 级").trigger()
    doc = _canvas(quire).doc
    assert get_paragraph_heading_level(doc, doc.main.paras[0]) == 2
    assert doc.main.paras[0].p_pr.style == "Heading2" and "Heading2" in doc.styles
    assert get_paragraph_heading_level(doc, doc.main.paras[1]) is None
    assert _entry(tools.add_text_menu(quire)(), "2 级").isChecked()
    quire.undo()
    assert get_paragraph_heading_level(doc, doc.main.paras[0]) is None
    quire.redo()
    assert get_paragraph_heading_level(doc, doc.main.paras[0]) == 2


@pytest.mark.parametrize("style", ["Heading1", "Title", "Normal"])
def test_text_can_be_left_out_of_the_contents(quire, style):
    first, *_ = _fill(quire, "one", "two")
    first.p_pr.style = style
    from atboffice.modules.writer.models.styles import ensure_builtin_style

    ensure_builtin_style(_canvas(quire).doc, style)
    _entry(tools.add_text_menu(quire)(), "不在目录中显示").trigger()
    doc = read_docx(write_docx(_canvas(quire).doc))
    para = doc.main.paras[0] if doc.main.paras else doc.main.blocks[0]
    assert get_paragraph_heading_level(doc, para) is None
    assert para.p_pr.style == ("Title" if style == "Title" else "Normal")


def test_a_level_is_kept_in_the_file(quire):
    _fill(quire, "one", "two")
    assert quire.run_command("quire.reference.set_toc_level", {"level": 3}).ok
    doc = read_docx(write_docx(_canvas(quire).doc))
    assert get_paragraph_heading_level(doc, doc.main.blocks[0]) == 3
    assert not quire.run_command("quire.reference.set_toc_level", {"level": 10}).ok


# -- notes -------------------------------------------------------------------------------


def _with_notes(win) -> list[Paragraph]:
    paras = _fill(
        win,
        _para("alpha", NoteRefItem("fn", "1"), TextItem(" beta", None)),
        _para("gamma", NoteRefItem("en", "1")),
        _para("delta", NoteRefItem("fn", "2")),
        "last",
    )
    doc = _canvas(win).doc
    for notes, kind, ids in ((doc.fn, "footnote", "12"), (doc.en, "endnote", "1")):
        for i in ids:
            notes[i] = Story(kind=kind, blocks=[_para(f"{kind} {i}")])
    reindex(doc)
    _canvas(win).refresh_layout()
    win.set_modified(False)
    return paras


def test_next_and_previous_note(quire):
    a, b, c, last = _with_notes(quire)
    tools.go_to_note(quire)
    assert _at(quire) == (a.id, 5)
    tools.go_to_note(quire)
    assert _at(quire) == (c.id, 5)
    tools.go_to_note(quire)  # no more: the caret stays and the status bar says so
    assert _at(quire) == (c.id, 5)
    assert quire.statusBar().currentMessage() == "这个方向上没有其他脚注或尾注"
    menu = tools.next_note_menu(quire)()
    _entry(menu, "上一条脚注").trigger()
    assert _at(quire) == (a.id, 5)
    _entry(menu, "下一条尾注").trigger()
    assert _at(quire) == (b.id, 5)
    _caret(quire, last)
    _entry(menu, "上一条尾注").trigger()
    assert _at(quire) == (b.id, 5)
    assert not quire.is_modified and not _canvas(quire).history.can_undo()


def test_next_note_without_notes(quire):
    _fill(quire, "one")
    tools.go_to_note(quire)
    assert quire.statusBar().currentMessage() == "文档中没有脚注或尾注"
    assert not any(a.isEnabled() for a in tools.next_note_menu(quire)().actions())
    tools.show_notes(quire)
    assert quire.statusBar().currentMessage() == "文档中没有脚注或尾注"


def test_show_notes_goes_there_and_back(quire, monkeypatch):
    _a, _b, c, _last = _with_notes(quire)
    doc = _canvas(quire).doc
    _caret(quire, c)
    asked = []

    def choose(_parent, _title, _label, items, *_rest):
        asked.append(items)
        return items[0], True

    monkeypatch.setattr(QInputDialog, "getItem", choose)
    tools.show_notes(quire)
    assert _at(quire)[0] == doc.fn["2"].blocks[0].id
    tools.show_notes(quire)
    assert _at(quire) == (c.id, 5) and len(asked) == 1
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (a[3][1], True))
    tools.show_notes(quire)
    assert _at(quire)[0] == doc.en["1"].blocks[0].id
    # From inside a note, "next" counts from that note's mark.
    tools.go_to_note(quire, "footnote", "next")
    assert _at(quire) == (c.id, 5)
    before = _at(quire)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("", False))
    assert tools.show_notes(quire) is None and _at(quire) == before


# -- tables of figures -------------------------------------------------------------------


def _figures(doc) -> list[str]:
    return [plain_text(p) for p in doc.main.paras if p.p_pr.style == "TableofFigures"]


def _insert(win, monkeypatch, **boxes) -> None:
    def accept(dialog):
        for name, on in boxes.items():
            getattr(dialog, name).setChecked(on)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TableOfFiguresDialog, "exec", accept)
    assert tools.insert_table_of_figures(win).ok


def test_table_of_figures_lists_captions_with_pages(quire, monkeypatch):
    _fill(
        quire,
        "List",
        _caption(": cat"),
        _caption(" chart", "Table"),
        _caption(": dog", "Figure", True),
    )
    _insert(quire, monkeypatch)
    doc = _canvas(quire).doc
    assert _figures(doc) == ["Figure 1: cat\t1", "Figure 1: dog\t2"]
    first = doc.main.paras[1]
    assert first.runs[0].instr.strip() == 'TOC \\h \\z \\c "Figure"'
    assert first.p_pr.tabs[0].leader == "dot"
    quire.undo()
    assert _figures(doc) == []
    quire.redo()
    assert len(_figures(doc)) == 2


def test_update_table_collects_again(quire, monkeypatch):
    _fill(quire, "List", _caption(": cat"), "end")
    _insert(quire, monkeypatch)
    doc = _canvas(quire).doc
    doc.main.blocks.append(_caption(": dog", "Figure", True))
    reindex(doc)
    _canvas(quire).refresh_layout()
    tools.update_tables_of_figures(quire)
    assert _figures(doc) == ["Figure 1: cat\t1", "Figure 1: dog\t2"]
    tools.update_tables_of_figures(quire)
    assert _figures(doc) == ["Figure 1: cat\t1", "Figure 1: dog\t2"]
    begins = sum(1 for p in doc.main.paras for r in p.runs if r.t == "fb")
    ends = sum(1 for p in doc.main.paras for r in p.runs if r.t == "fe")
    assert begins == ends


def test_update_table_without_one(quire):
    _fill(quire, "one")
    assert tools.update_tables_of_figures(quire) is None
    assert quire.statusBar().currentMessage() == "文档中没有图表目录"
    assert not quire.run_command("quire.reference.update_tables_of_figures").ok


def test_table_of_figures_options(quire, monkeypatch):
    _fill(quire, "List", _caption(": cat"))
    _insert(quire, monkeypatch, check_include=False, check_pages=False)
    assert _figures(_canvas(quire).doc) == ["cat"]
    quire.undo()
    _insert(quire, monkeypatch, check_right=False)
    assert _figures(_canvas(quire).doc) == ["Figure 1: cat 1"]
    assert figures_instruction("My Label", include_label=False) == 'TOC \\h \\z \\a "My_Label"'


def test_empty_table_of_figures_says_so(quire, monkeypatch):
    _fill(quire, "List")
    _insert(quire, monkeypatch)
    assert _figures(_canvas(quire).doc) == ["未找到图形项目表。"]
    _canvas(quire).doc.main.blocks.append(_caption(": cat", "图表"))
    tools.update_tables_of_figures(quire)
    assert _figures(_canvas(quire).doc) == ["图表 1: cat\t1"]


def test_caption_dialog_writes_a_seq_field(quire):
    _fill(quire, "text")
    canvas = _canvas(quire)
    for text in (": cat", ": dog"):
        doc_actions.insert_caption(
            canvas, {"label": "Figure", "caption": text, "position": "below"}
        )
    captions = [p for p in canvas.doc.main.blocks if p.p_pr.style == "Caption"]
    assert [plain_text(p) for p in captions] == ["Figure 1: cat", "Figure 2: dog"]
    assert all("SEQ Figure" in p.runs[1].instr for p in captions)
    assert caption_labels(canvas.doc) == ["Figure"]


def test_captions_typed_by_older_versions_are_listed(quire, monkeypatch):
    old = _para("Figure 3: old")
    old.p_pr.style = "Caption"
    _fill(quire, "List", old)
    _insert(quire, monkeypatch)
    assert _figures(_canvas(quire).doc) == ["Figure 3: old\t1"]


def test_contents_and_figures_do_not_mix(quire, monkeypatch):
    head, *_ = _fill(quire, "Chapter", "List", _caption(": cat"))
    head.p_pr.style = "Heading1"
    _insert(quire, monkeypatch)
    canvas = _canvas(quire)
    assert doc_actions.toc_paragraph(canvas.doc) is None
    doc_actions.insert_table_of_contents(canvas, {"toc_levels": 3})
    assert doc_actions.update_table_of_contents(canvas)
    assert _figures(canvas.doc) == ["Figure 1: cat\t1"]
    toc = [plain_text(p) for p in canvas.doc.main.paras if p.p_pr.style == "TOC1"]
    assert toc == ["Chapter\t1"]


def test_table_of_figures_survives_saving(quire, monkeypatch):
    _fill(quire, "List", _caption(": cat"), _caption(": dog"))
    _insert(quire, monkeypatch)
    data = write_docx(_canvas(quire).doc)
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    assert xml.count('w:fldCharType="begin"') == xml.count('w:fldCharType="end"')
    session = QuireSession(model=read_docx(data))
    assert references.update_figures(session, references.UpdateFiguresParams()) == {"tables": 1}
    assert _figures(session.document) == ["Figure 1: cat\t1", "Figure 1: dog\t1"]


def test_figures_in_a_table_cell_and_a_field_closed_as_word_does():
    """Word closes the field in a paragraph of its own; text there is not lost."""
    table = create_simple_table(1, 1)
    session = QuireSession(model=read_docx(write_docx(_document(table, _caption(": cat")))))
    doc = session.document
    cell = doc.main.blocks[0].rows[0].cells[0]
    reindex(doc)
    params = references.FiguresTableParams(range={"start": [0, 0]})
    params.range = references.TextRange(start=[0, 0])
    references.insert_figures(session, params)
    entry = cell.blocks[1]
    assert plain_text(entry) == "Figure 1: cat\t1"
    entry.runs.pop()
    cell.blocks.append(Paragraph(runs=[FieldEndItem(), TextItem("after")]))
    reindex(doc)
    references.update_figures(session, references.UpdateFiguresParams())
    assert [plain_text(b) for b in cell.blocks] == ["", "Figure 1: cat\t1", "after"]
    assert len(figures_fields(doc)) == 1


def _document(*blocks):
    from atboffice.modules.writer.models.document import Document

    doc = Document()
    doc.main = Story(kind="main", blocks=[*blocks, Paragraph()])
    reindex(doc)
    return doc


def test_dialog_retranslates(qtbot):
    dialog = TableOfFiguresDialog(_document(_caption(": x", "Photo")))
    qtbot.addWidget(dialog)
    assert dialog.combo_label.itemText(0) == "Photo" and dialog.combo_label.count() == 4
    dialog.check_pages.setChecked(False)
    assert not dialog.check_right.isEnabled() and not dialog.combo_leader.isEnabled()
    dialog.retranslate_ui()
    assert dialog.params()["show_pages"] is False
