# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Endnotes are laid out at the end of the document, painted and editable (#519)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import endnote_order, paginate_document
from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.views import doc_actions
from atboffice.ui.shell.quire_window import QuireWindow

LOREM = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor. " * 6


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _note_doc(body_paras: int = 2) -> Document:
    doc = Document()
    paras = [Paragraph(runs=[TextItem(f"P{i} " + LOREM)]) for i in range(body_paras)]
    paras[0].runs.append(NoteRefItem(kind="en", note_id="2"))
    paras[-1].runs.append(NoteRefItem(kind="en", note_id="1"))
    doc.main.blocks = paras
    doc.en["1"] = Story(kind="endnote", blocks=[Paragraph(runs=[TextItem("Second note")])])
    doc.en["2"] = Story(kind="endnote", blocks=[Paragraph(runs=[TextItem("First note")])])
    doc.en["9"] = Story(kind="endnote", blocks=[Paragraph(runs=[TextItem("Unreferenced")])])
    reindex(doc)
    return doc


def _frag_texts(page) -> list[str]:
    return [
        plain_text(f.paragraph)
        for reg in page.regions
        for col in reg.columns
        for f in col.fragments
        if f.paragraph is not None
    ]


def test_endnotes_follow_the_body_in_reference_order() -> None:
    doc = _note_doc()
    assert endnote_order(doc) == ["2", "1"]
    res = paginate_document(doc)
    last = res.pages[-1]
    texts = _frag_texts(last)
    assert texts[-2:] == ["First note", "Second note"]
    assert "Unreferenced" not in " ".join(t for p in res.pages for t in _frag_texts(p))
    assert len(last.endnote_separators) == 1
    sep_y = last.endnote_separators[0][1]
    body_bottom = max(
        last.body_top + col.top + f.top
        for col in last.regions[0].columns
        for f in col.fragments
        if f.paragraph is not None and plain_text(f.paragraph).startswith("P")
    )
    assert sep_y > body_bottom


def test_endnotes_go_to_the_last_page_of_a_long_document() -> None:
    doc = _note_doc(body_paras=30)
    res = paginate_document(doc)
    assert res.total_pages > 1
    assert "First note" not in " ".join(_frag_texts(res.pages[0]))
    assert "Second note" in " ".join(_frag_texts(res.pages[-1]))
    assert sum(len(p.endnote_separators) for p in res.pages) == 1


def test_inserted_endnote_is_editable_and_painted(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body text")
    quire._apply_dialog(lambda: doc_actions.insert_footnote(canvas, {"type": "endnote"}))
    assert len(canvas.doc.en) == 1
    story = next(iter(canvas.doc.en.values()))
    assert canvas.controller.pos.para_id == story.blocks[0].id
    QTest.keyClicks(canvas, "Endnote text")
    assert "Endnote text" in plain_text(story.blocks[0])
    assert "Endnote text" not in plain_text(canvas.doc.main.blocks[0])

    page_idx, pt, _h = canvas.controller.pos_to_canvas(canvas.controller.pos)
    page = canvas.pagination.pages[page_idx]
    assert page.endnote_separators and pt.y() > page.endnote_separators[0][1]
    assert any("Endnote text" in t for t in _frag_texts(page))
    pos = canvas.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + 2))
    assert pos.para_id == story.blocks[0].id
    canvas.grab()


def test_endnotes_survive_save_and_reopen(tmp_path: Path) -> None:
    doc = _note_doc()
    path = tmp_path / "endnotes.docx"
    write_docx(doc, str(path))
    back = read_docx(str(path))
    res = paginate_document(back)
    texts = " ".join(t for p in res.pages for t in _frag_texts(p))
    assert "First note" in texts and "Second note" in texts
