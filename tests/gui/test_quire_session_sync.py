"""The Quire canvas follows its document session (#698)."""

from __future__ import annotations

import pytest

from atboffice.control.session import ORIGIN_AGENT
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def _doc(*lines: str) -> Document:
    doc = Document()
    doc.main.blocks = []
    for line in lines:
        paragraph = Paragraph()
        paragraph.runs.append(TextItem(text=line))
        doc.main.blocks.append(paragraph)
    return doc


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _session(win: QuireWindow, *lines: str) -> QuireSession:
    canvas = win.writer_view.canvas_view
    canvas.set_document(_doc(*lines))
    session = win.ensure_session()
    assert isinstance(session, QuireSession)
    assert session.view_host is canvas
    assert session.document is canvas.doc
    return session


def test_the_window_binds_its_canvas(quire: QuireWindow) -> None:
    session = _session(quire, "alpha", "beta")
    canvas = quire.writer_view.canvas_view
    second = canvas.doc.main.blocks[1]
    session.set_selection(DocPos(second.id, 1), DocPos(second.id, 3))
    assert canvas.controller.selection == Selection(DocPos(second.id, 1), DocPos(second.id, 3))
    assert canvas.controller.pos == DocPos(second.id, 3)
    canvas.controller.pos = DocPos(second.id, 0)
    assert session.pos == DocPos(second.id, 0)


def test_an_agent_edit_relays_out_and_undoes_in_the_window(quire: QuireWindow) -> None:
    session = _session(quire, "alpha")
    canvas = quire.writer_view.canvas_view
    pages_before = canvas.pagination.total_pages

    def add_pages() -> None:
        for i in range(120):
            p = Paragraph()
            p.runs.append(TextItem(text=f"line {i}"))
            session.document.main.blocks.append(p)

    events = []
    session.add_observer(events.append)
    session.run_undoable(add_pages, "插入", origin=ORIGIN_AGENT)
    assert canvas.pagination.total_pages > pages_before
    assert session.layout.page_count == canvas.pagination.total_pages
    assert events and events[-1].origin == ORIGIN_AGENT
    assert canvas.history.can_undo()

    canvas.history.undo()
    assert [plain_text(b) for b in canvas.doc.main.blocks] == ["alpha"]
    assert canvas.pagination.total_pages == pages_before


def test_a_direct_agent_change_clamps_a_stale_caret(quire: QuireWindow, qtbot) -> None:
    session = _session(quire, "alpha", "beta gamma")
    canvas = quire.writer_view.canvas_view
    second = canvas.doc.main.blocks[1]
    canvas.controller.pos = DocPos(second.id, 8)
    canvas.controller.selection = Selection(DocPos(second.id, 2), DocPos(second.id, 8))

    # An agent drops the paragraph the caret is in and says so.
    del session.document.main.blocks[1]
    session.commit("blocks", origin=ORIGIN_AGENT)

    first = canvas.doc.main.blocks[0]
    assert canvas.controller.pos.para_id == first.id
    assert canvas.controller.selection.anchor.para_id == first.id
    assert canvas.controller.selection.focus.para_id == first.id
    canvas.grab()  # paints without meeting the removed paragraph


def test_a_shortened_paragraph_clamps_the_offset(quire: QuireWindow) -> None:
    session = _session(quire, "alpha beta")
    canvas = quire.writer_view.canvas_view
    para = canvas.doc.main.blocks[0]
    canvas.controller.pos = DocPos(para.id, 10)
    canvas.controller.selection = Selection(DocPos(para.id, 10), DocPos(para.id, 10))

    para.runs[0].text = "al"
    session.commit("blocks", origin=ORIGIN_AGENT)
    assert canvas.controller.pos == DocPos(para.id, 2)


def test_a_session_text_edit_goes_through_the_canvas_recorder(quire: QuireWindow) -> None:
    session = _session(quire, "ab")
    canvas = quire.writer_view.canvas_view
    para = canvas.doc.main.blocks[0]
    session.set_selection(DocPos(para.id, 2))
    with session.text_edit("键入", origin=ORIGIN_AGENT):
        para.runs[0].text = "abc"
        session.set_selection(DocPos(para.id, 3))
    assert canvas.history.can_undo()
    canvas.history.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == "ab"
    assert canvas.controller.pos == DocPos(para.id, 2)


def test_closing_the_window_leaves_a_headless_session(quire: QuireWindow) -> None:
    session = _session(quire, "alpha")
    para = quire.writer_view.canvas_view.doc.main.blocks[0]
    session.set_selection(DocPos(para.id, 3))
    session.detach_window()
    assert session.view_host is None
    assert session.pos == DocPos(para.id, 3)


def test_a_command_through_the_bus_edits_the_open_window(quire: QuireWindow) -> None:
    from atboffice.control.commands import get_command_bus

    session = _session(quire, "Hello world")
    canvas = quire.writer_view.canvas_view
    bus = get_command_bus()
    result = bus.execute(
        session.session_id,
        "quire.insert.text",
        {"text": "there", "range": {"start": [0, 6], "end": [0, 11]}},
        origin=ORIGIN_AGENT,
    )
    assert result.ok, result.error
    assert plain_text(canvas.doc.main.blocks[0]) == "Hello there"
    assert session.revision == 1
    result = bus.execute(
        session.session_id,
        "quire.format.run",
        {"bold": True, "range": {"start": [0, 0], "end": [0, 5]}},
        origin=ORIGIN_AGENT,
    )
    assert result.ok, result.error
    canvas.grab()
    session.history.undo()
    session.history.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == "Hello world"
    assert not any(getattr(r.r_pr, "b", False) for r in canvas.doc.main.blocks[0].runs)
