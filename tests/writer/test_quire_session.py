"""QuireSession: document, caret, undo and layout without a window (#697)."""

from __future__ import annotations

import ast
from pathlib import Path

import atboffice.modules.writer.models as writer_models
from atboffice.control.session import ORIGIN_AGENT, get_session_manager, session_class_for
from atboffice.core.undo import UndoService
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.commands.text_history import TYPING_MERGE_ID, SliceEdit
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.position import DocPos, DocRange, Selection
from atboffice.modules.writer.models.snapshot import restore_document, snapshot_document
from atboffice.modules.writer.views import caret_controller


def _doc(*lines: str) -> Document:
    doc = Document()
    doc.main.blocks = []
    for line in lines:
        paragraph = Paragraph()
        paragraph.runs.append(TextItem(text=line))
        doc.main.blocks.append(paragraph)
    return doc


def _texts(session: QuireSession) -> list[str]:
    return [plain_text(b) for b in session.document.main.blocks if isinstance(b, Paragraph)]


def _type(session: QuireSession, text: str) -> None:
    """Append ``text`` at the caret, recorded as typing (as the canvas does)."""
    pos = session.pos
    para = session.paragraph(pos.para_id)
    assert para is not None
    with session.text_edit("键入"):
        run = para.runs[0]
        run.text = run.text[: pos.offset] + text + run.text[pos.offset :]
        session.set_selection(DocPos(para.id, pos.offset + len(text)))


def test_models_import_no_qt() -> None:
    root = Path(writer_models.__file__).parent
    offenders = []
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            if any(name.startswith("PySide6") for name in names):
                offenders.append(path.name)
    assert offenders == []


def test_caret_controller_reexports_position_types() -> None:
    assert caret_controller.DocPos is DocPos
    assert caret_controller.Selection is Selection


def test_doc_range_round_trips_as_plain_data() -> None:
    rng = DocRange("main", None, (2, 0), (3, 5))
    assert DocRange.from_dict(rng.to_dict()) == rng
    assert DocRange.from_dict({"start": [1, 2]}) == DocRange("main", None, (1, 2), (1, 2))


def test_session_class_for_writer_is_quire_session() -> None:
    assert session_class_for("writer") is QuireSession
    session = get_session_manager().create(kind="writer", model=_doc("hi"))
    try:
        assert isinstance(session, QuireSession)
        assert session.selection.is_collapsed
        assert session.pos.para_id == session.document.main.blocks[0].id
    finally:
        get_session_manager().close(session.session_id)


def test_default_session_has_an_empty_document() -> None:
    session = QuireSession()
    assert isinstance(session.document, Document)
    assert session.paragraph(session.pos.para_id) is not None


def test_typing_records_slices_and_merges_by_word() -> None:
    session = QuireSession(model=_doc("ab", "cd"), history=UndoService())
    first = session.document.main.blocks[0]
    session.set_selection(DocPos(first.id, 2))
    _type(session, "x")
    _type(session, "y")
    assert _texts(session) == ["abxy", "cd"]
    history = session.history
    assert history.stack.count() == 1  # merged into one typing step
    entry = history.stack.command(0)
    assert entry.id() == TYPING_MERGE_ID
    assert isinstance(entry.data, SliceEdit)
    assert len(entry.data.before) == 1  # only the edited paragraph was copied

    history.undo()
    assert _texts(session) == ["ab", "cd"]
    assert session.pos == DocPos(first.id, 2)
    history.redo()
    assert _texts(session) == ["abxy", "cd"]
    assert session.pos.offset == 4


def test_run_undoable_snapshots_and_tells_observers() -> None:
    session = QuireSession(model=_doc("one"), history=UndoService())
    events = []
    session.add_observer(events.append)

    def add_paragraph() -> None:
        p = Paragraph()
        p.runs.append(TextItem(text="two"))
        session.document.main.blocks.append(p)

    session.run_undoable(add_paragraph, "插入段落", origin=ORIGIN_AGENT)
    assert _texts(session) == ["one", "two"]
    assert events[-1].scope == "document" and events[-1].origin == ORIGIN_AGENT
    revision = session.revision

    session.history.undo()
    assert _texts(session) == ["one"]
    assert session.revision == revision + 1
    session.history.redo()
    assert _texts(session) == ["one", "two"]


def test_run_undoable_records_nothing_when_unchanged_or_refused() -> None:
    session = QuireSession(model=_doc("one"), history=UndoService())
    session.run_undoable(lambda: None)
    session.run_undoable(lambda: False)
    assert session.history.stack.count() == 0
    assert session.revision == 0


def test_undo_clamps_a_caret_on_a_removed_paragraph() -> None:
    session = QuireSession(model=_doc("one"), history=UndoService())

    def add() -> None:
        p = Paragraph()
        p.runs.append(TextItem(text="two"))
        session.document.main.blocks.append(p)

    session.run_undoable(add)
    second = session.document.main.blocks[1]
    session.set_selection(DocPos(second.id, 3))
    session.history.undo()
    assert session.paragraph(session.pos.para_id) is not None


def test_snapshot_round_trip() -> None:
    doc = _doc("a", "b")
    state = snapshot_document(doc)
    doc.main.blocks.pop()
    restore_document(doc, state)
    assert [plain_text(b) for b in doc.main.blocks] == ["a", "b"]


def test_layout_service_pages_and_page_of() -> None:
    session = QuireSession(model=_doc("first", "second"))
    layout = session.layout
    assert layout.page_count >= 1
    first = session.document.main.blocks[0]
    assert layout.page_of(first) == "1"
    assert layout.pages_of(first.id) == [1]
    cached = layout.pagination
    assert layout.pagination is cached  # unchanged revision: not paginated again
    session.run_undoable(lambda: session.document.main.blocks.append(Paragraph()))
    assert layout.pagination is not cached
