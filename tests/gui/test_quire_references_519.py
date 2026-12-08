# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Multi-column hit-testing, editable footnotes, TOC page numbers, cross-references and
field updates (#519)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from atboffice.modules.writer.dialogs.reference_dialogs import CrossRefDialog
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.field import add_bookmark, find_bookmarks
from atboffice.modules.writer.models.properties import ColumnsProperties
from atboffice.modules.writer.views import doc_actions
from atboffice.modules.writer.views.caret_controller import DocPos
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


def _load(quire: QuireWindow, doc: Document) -> Any:
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    return canvas


def test_clicks_in_the_second_column_hit_that_column(quire) -> None:
    doc = Document()
    doc.sect.cols = ColumnsProperties(num=2, space=36.0)
    doc.main.blocks = [Paragraph(runs=[TextItem(f"P{i} " + LOREM)]) for i in range(8)]
    canvas = _load(quire, doc)
    page = canvas.pagination.pages[0]
    cols = page.regions[0].columns
    assert len(cols) == 2 and cols[1].fragments
    col2 = cols[1]
    frag = col2.fragments[0]
    y = page.body_top + col2.top + frag.top + 5
    x = page.body_left + col2.left + 10
    pos = canvas.controller.canvas_to_pos(0, QPointF(x, y))
    assert pos.para_id == frag.paragraph.id
    pos1 = canvas.controller.canvas_to_pos(0, QPointF(page.body_left + 10, y))
    assert pos1.para_id in {f.paragraph.id for f in cols[0].fragments if f.paragraph}


def test_inserted_footnote_is_editable_in_the_footnote_area(quire) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body text")
    quire._apply_dialog(lambda: doc_actions.insert_footnote(canvas, {"type": "footnote"}))
    story = canvas.controller.note_story()
    assert story is not None
    QTest.keyClicks(canvas, "Note")
    assert "Note" in plain_text(story.blocks[0])
    assert "Note" not in plain_text(canvas.doc.main.blocks[0])
    page_idx, pt, _h = canvas.controller.pos_to_canvas(canvas.controller.pos)
    area = canvas.pagination.pages[page_idx].footnote_area
    assert area is not None and pt.y() >= area.y
    # Clicking in the footnote area places the caret in the footnote.
    canvas.controller.set_pos(DocPos(canvas.doc.main.blocks[0].id, 0))
    pos = canvas.controller.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + 2))
    assert canvas.controller.note_story(pos) is story
    canvas.grab()


def _heading(text: str, level: int = 1) -> Paragraph:
    p = Paragraph(runs=[TextItem(text)])
    p.p_pr.style = f"Heading{level}"
    return p


def _page_break() -> Paragraph:
    return Paragraph(runs=[BreakItem(break_type="page")])


def test_toc_uses_real_page_numbers_bookmarks_and_updates(quire) -> None:
    doc = Document()
    doc.main.blocks = [
        Paragraph(),
        _heading("Alpha"),
        Paragraph(runs=[TextItem("a")]),
        _page_break(),
        _heading("Beta"),
        _page_break(),
        _heading("Gamma", 2),
    ]
    canvas = _load(quire, doc)
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 0))
    quire._apply_dialog(lambda: doc_actions.insert_table_of_contents(canvas, {"toc_levels": 3}))

    def entries() -> dict[str, str]:
        out = {}
        for p in canvas.doc.main.paras:
            if (p.p_pr.style or "").startswith("TOC") and p.p_pr.style != "TOCHeading":
                runs = [r for r in p.runs if getattr(r, "t", "") == "text"]
                if len(runs) >= 2:
                    out[runs[0].text] = runs[-1].text
        return out

    def page_of(title: str) -> str:
        for page in canvas.pagination.pages:
            for f in page.regions[0].columns[0].fragments:
                if f.paragraph is not None and plain_text(f.paragraph) == title:
                    return str(page.page_number)
        return "?"

    got = entries()
    assert set(got) == {"Alpha", "Beta", "Gamma"}
    for title, page in got.items():
        assert page == page_of(title)
    assert any(name.startswith("_Toc") for name in find_bookmarks(canvas.doc))

    canvas.doc.main.blocks.append(_page_break())
    canvas.doc.main.blocks.append(_heading("Delta"))
    canvas.refresh_layout()
    quire._apply_dialog(lambda: doc_actions.update_table_of_contents(canvas))
    got = entries()
    assert got["Delta"] == page_of("Delta")
    tocs = [p for p in canvas.doc.main.paras if (p.p_pr.style or "") == "TOCHeading"]
    assert len(tocs) == 1  # updating does not duplicate the table


def test_cross_reference_dialog_lists_live_targets_and_inserts_pageref(quire) -> None:
    doc = Document()
    target = _heading("Results")
    mark = Paragraph(runs=[TextItem("Keep")])
    doc.main.blocks = [Paragraph(), _page_break(), target, mark]
    canvas = _load(quire, doc)
    add_bookmark(canvas.doc, "KeepMark", mark, 0, mark, 4)

    dlg = CrossRefDialog(quire, doc=canvas.doc)
    dlg.combo_ref_type.setCurrentIndex(1)  # headings
    labels = [dlg.list_items.item(i).text() for i in range(dlg.list_items.count())]
    assert labels == ["Results"]
    dlg.combo_ref_type.setCurrentIndex(2)  # bookmarks
    assert [dlg.list_items.item(i).text() for i in range(dlg.list_items.count())] == ["KeepMark"]

    dlg.combo_ref_type.setCurrentIndex(1)
    dlg.combo_insert_as.setCurrentIndex(0)  # page number
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 0))
    quire._apply_dialog(
        lambda: doc_actions.insert_cross_reference(canvas, dlg.get_cross_ref_data())
    )
    first = canvas.doc.main.blocks[0]
    begin = next(r for r in first.runs if isinstance(r, FieldBeginItem))
    assert begin.instr.strip().startswith("PAGEREF _Ref")
    assert "2" in plain_text(first)


def _field(instr: str, stale: str) -> list[Any]:
    return [
        FieldBeginItem(instr=f" {instr} "),
        FieldSeparateItem(),
        TextItem(stale),
        FieldEndItem(),
    ]


def test_f9_updates_body_fields(quire) -> None:
    doc = Document()
    p1 = Paragraph(runs=[TextItem("Date "), *_field("DATE \\@ yyyy", "1999")])
    p2 = Paragraph(
        runs=[TextItem("Page "), *_field("PAGE", "9"), TextItem(" of "), *_field("NUMPAGES", "9")]
    )
    src = Paragraph(runs=[TextItem("Answer")])
    p3 = Paragraph(runs=[TextItem("See "), *_field("REF Ans", "old")])
    doc.main.blocks = [p1, _page_break(), p2, src, p3]
    canvas = _load(quire, doc)
    add_bookmark(canvas.doc, "Ans", src, 0, src, 6)
    canvas.controller.select_all()
    QTest.keyClick(canvas, Qt.Key.Key_F9)
    import datetime

    assert plain_text(canvas.doc.main.blocks[0]).endswith(str(datetime.date.today().year))
    assert plain_text(canvas.doc.main.blocks[2]) == "Page 2 of 2"
    assert plain_text(canvas.doc.main.blocks[4]) == "See Answer"
    quire.undo()
    assert plain_text(canvas.doc.main.blocks[0]).endswith("1999")
