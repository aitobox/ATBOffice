# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edge cases of linked text boxes, tables of figures and fonts (Epic #892 review)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.commands import references
from atboffice.modules.writer.commands.insert import field_items
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.figures import figures_fields
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import (
    CommentRangeEnd,
    Document,
    FieldEndItem,
    Paragraph,
    Story,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    LinkedTextBoxChain,
    PictureItem,
    ShapeItem,
)
from atboffice.modules.writer.models.picture_style import saved_luminance
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties
from atboffice.modules.writer.models.text_links import chain_of, linked_boxes, relink_copies
from atboffice.modules.writer.views import doc_actions
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.ui.shell import quire_object_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.utils import font_registry


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main = Story(kind="main", blocks=[*blocks, Paragraph()])
    reindex(doc)
    return doc


def _box(n: int, text: str | None, seq: int, chain: str = "1") -> ShapeItem:
    story = Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text)])]) if text else None
    return ShapeItem(
        id=n,
        name=f"box{n}",
        width=120.0,
        height=50.0,
        story=story,
        chain=LinkedTextBoxChain(chain, seq),
        float_pr=FloatProperties(),
    )


def _texts(doc: Document) -> dict[str, str]:
    reindex(doc)
    boxes = [r for p in doc.main.paras for r in p.runs if isinstance(r, ShapeItem)]
    return {
        b.name: "".join(plain_text(p) for p in b.story.blocks) if b.story else "" for b in boxes
    }


# -- linked text boxes ---------------------------------------------------------------------


def test_boxes_that_share_an_id_keep_their_text(qapp):
    doc = _doc(Paragraph(runs=[_box(1, "ONE", 0), _box(2, "TWO", 0)]))
    paginate_document(doc)
    saved = read_docx(write_docx(read_docx(write_docx(doc))))
    assert _texts(saved) == {"box1": "ONE", "box2": "TWO"}


def test_two_chains_that_share_an_id_stay_apart(qapp):
    boxes = [_box(1, "ONE", 0), _box(2, None, 1), _box(3, "TWO", 0), _box(4, None, 1)]
    doc = _doc(Paragraph(runs=boxes))
    assert [[b.id for b in c] for c in linked_boxes(doc)] == [[1, 2], [3, 4]]
    again = read_docx(write_docx(doc))
    assert _texts(again) == {"box1": "ONE", "box2": "", "box3": "TWO", "box4": ""}


def test_a_numbered_box_with_text_of_its_own_is_no_continuation(qapp):
    doc = _doc(Paragraph(runs=[_box(1, "ONE", 0), _box(2, "OWN", 1)]))
    assert _texts(read_docx(write_docx(doc))) == {"box1": "ONE", "box2": "OWN"}


def test_copied_text_with_linked_boxes_is_linked_among_itself():
    doc = _doc(Paragraph(runs=[_box(1, "ONE", 0), _box(2, None, 1)]))
    whole = [Paragraph(runs=[_box(3, "ONE", 0), _box(4, None, 1)])]
    relink_copies(doc, whole)
    assert [(b.chain.chain_id, b.chain.seq) for b in whole[0].runs] == [("2", 0), ("2", 1)]
    part = [Paragraph(runs=[_box(5, None, 1)])]
    relink_copies(doc, part)
    assert part[0].runs[0].chain is None and part[0].runs[0].story is not None


def test_deleting_the_first_box_hands_its_text_on(qapp):
    doc = read_docx(
        write_docx(_doc(Paragraph(runs=[_box(1, "ONE", 0), _box(2, None, 1), _box(3, None, 2)])))
    )
    canvas = WriterCanvasView(doc=doc)
    first = linked_boxes(canvas.doc)[0][0]
    canvas._select_many([(0, first)])
    assert canvas.delete_selected_float()
    assert _texts(canvas.doc) == {"box2": "ONE", "box3": ""}
    assert [b.name for b in linked_boxes(canvas.doc)[0]] == ["box2", "box3"]
    assert _texts(read_docx(write_docx(canvas.doc))) == {"box2": "ONE", "box3": ""}
    canvas.history.undo()
    assert _texts(canvas.doc) == {"box1": "ONE", "box2": "", "box3": ""}


def test_saving_comments_kept_as_dictionaries():
    doc = _doc(Paragraph(runs=[TextItem("x")]))
    doc.comments["0"] = {"text": "a note", "author": "A"}
    doc._idx_dirty = True
    assert write_docx(doc)


# -- tables of figures ---------------------------------------------------------------------


def _caption(text: str, label: str = "Figure") -> Paragraph:
    runs = [TextItem(f"{label} "), *field_items(f"SEQ {label}", "1", RunProperties())]
    p = Paragraph(runs=[*runs, TextItem(text)])
    p.p_pr.style = "Caption"
    return p


def _entries(doc: Document) -> list[str]:
    return [plain_text(p) for p in doc.main.paras if p.p_pr.style == "TableofFigures"]


def _insert(session: QuireSession, label: str = "Figure") -> None:
    references.insert_figures(session, references.FiguresTableParams(label=label))


def test_a_second_table_goes_after_the_first():
    doc = _doc(Paragraph(), _caption("a"), _caption("b"), _caption("c", "Table"))
    session = QuireSession(model=doc)
    _insert(session)
    _insert(session, "Table")  # the caret is in the first entry of the first table
    assert _entries(doc) == ["Figure 1a\t1", "Figure 1b\t1", "Table 1c\t1"]
    references.update_figures(session, references.UpdateFiguresParams())
    assert len(figures_fields(doc)) == 2 and len(_entries(doc)) == 3


def test_a_field_closed_after_a_comment_mark():
    doc = _doc(Paragraph(), _caption("a"), _caption("b", "Table"))
    session = QuireSession(model=doc)
    _insert(session)
    _insert(session, "Table")
    first, second = doc.main.blocks[1], doc.main.blocks[2]
    end = first.runs.pop()
    assert isinstance(end, FieldEndItem)
    second.runs[0:0] = [CommentRangeEnd("0"), end]
    reindex(doc)
    for _ in range(2):
        references.update_figures(session, references.UpdateFiguresParams())
        assert _entries(doc) == ["Figure 1a\t1", "Table 1b\t1"]
    marks = [r for p in doc.main.paras for r in p.runs if isinstance(r, CommentRangeEnd)]
    assert len(marks) == 1


@pytest.mark.parametrize("own_paragraph", [False, True])
def test_a_content_control_ends_where_the_table_does(own_paragraph):
    doc = _doc(Paragraph(), _caption("a"), _caption("b"), Paragraph(runs=[TextItem("rest")]))
    session = QuireSession(model=doc)
    _insert(session)
    head, last = doc.main.blocks[1:3]
    head.p_pr.sdts = [{"key": "k"}]
    last.p_pr.sdte = ["k"]
    if own_paragraph:
        doc.main.blocks.insert(3, Paragraph(runs=[last.runs.pop()]))
    reindex(doc)
    references.update_figures(session, references.UpdateFiguresParams())
    blocks = doc.main.blocks
    assert [bool(b.p_pr.sdts) for b in blocks[1:4]] == [True, False, False]
    assert [b.p_pr.sdte for b in blocks[1:4]] == [[], ["k"], []]


def test_captions_are_numbered_past_a_table_of_figures(qapp):
    canvas = WriterCanvasView(doc=_doc(Paragraph(runs=[TextItem("t")])))
    data = {"label": "Figure", "caption": " x", "position": "below"}
    doc_actions.insert_caption(canvas, data)
    doc_actions.insert_caption(canvas, data)
    session = QuireSession(model=canvas.doc)
    session.set_selection(DocPos(canvas.doc.main.blocks[0].id, 0))
    _insert(session)
    doc_actions.insert_caption(canvas, data)
    captions = [plain_text(p) for p in canvas.doc.main.paras if p.p_pr.style == "Caption"]
    assert sorted(captions) == ["Figure 1 x", "Figure 2 x", "Figure 3 x"]


def test_a_caption_deleted_with_track_changes_is_not_listed():
    gone = _caption("gone")
    for run in gone.runs:
        run.r_pr.del_rev = RevisionStamp(id=1, author="A", date="")
    doc = _doc(Paragraph(), gone, _caption("kept"))
    _insert(QuireSession(model=doc))
    assert _entries(doc) == ["Figure 1kept\t1"]


# -- objects, pictures, fonts ----------------------------------------------------------------


def test_objects_in_a_header_can_be_aligned(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    shapes = [_box(1, "a", 0), _box(2, "b", 0)]
    for shape, x in zip(shapes, (100.0, 220.0), strict=True):
        shape.chain = None
        shape.float_pr.pos_h.rel, shape.float_pr.pos_h.offset = "page", x
    canvas.doc.hf["h"] = Story(kind="header", blocks=[Paragraph(runs=list(shapes))])
    canvas.doc.sect.refs.setdefault("hdr", {})["default"] = "h"
    reindex(canvas.doc)
    canvas.refresh_layout()
    try:
        canvas._selected_boxes = lambda: [
            (0, b) for b in canvas.pagination.pages[0].header.float_boxes
        ]
        canvas.selected_floats = lambda: list(shapes)
        assert tools.create_link(win) is None  # says to select two text boxes, does not fail
        win.align_selected_objects("left")
        assert [round(s.float_pr.pos_h.offset) for s in shapes] == [100, 100]
    finally:
        win.set_modified(False)
        win.close()


def test_washout_with_corrections_stays_in_range():
    item = PictureItem(brightness=0.4, contrast=-0.4, washout=True)
    assert saved_luminance(item) == (1.0, -1.0)


def test_the_latest_document_decides_about_a_font(monkeypatch):
    monkeypatch.setattr(font_registry, "_DECLARED_DESIGNS", {})
    assert font_registry.declare_font_classes({"Aptos": "roman"}) == ["Aptos"]
    assert font_registry.document_font_design("Aptos") == "serif"
    assert font_registry.declare_font_classes({"Aptos": "swiss"}) == ["Aptos"]
    assert font_registry.document_font_design("Aptos") == "sans"


def test_chain_of_a_box_without_links():
    box = _box(1, "a", 0)
    box.chain = None
    assert chain_of(_doc(Paragraph(runs=[box])), box) == []
