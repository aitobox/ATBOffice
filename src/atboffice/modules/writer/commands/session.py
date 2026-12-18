# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's document session: document, caret, undo and layout without a window (#697).

A :class:`QuireSession` is where a Quire edit is recorded, whether a person made
it in a window or an agent made it through the
:class:`~atboffice.control.commands.CommandBus`. It holds:

* the :class:`Document`;
* a :class:`Selection` and caret position, plain data that a window's caret
  controller mirrors while it shows the document;
* a :class:`TextEditRecorder`, the same slice recorder the canvas uses for
  typing, so a keystroke and an agent's insert produce identical undo steps;
* whole-document snapshots (:mod:`models.snapshot`) for edits that touch
  arbitrary parts, as the canvas's ``run_undoable`` does;
* a :class:`LayoutService` that paginates the document on demand and answers
  layout questions such as "which page is this paragraph on".

Nothing here imports ``PySide6.QtWidgets`` or a view.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from atboffice.control.session import ORIGIN_UI, DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.core.undo import UndoService
from atboffice.modules.writer.commands.text_history import Caret, TextEditRecorder
from atboffice.modules.writer.models.document import Document, Paragraph, all_paragraphs, info, plen
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.snapshot import (
    SNAPSHOT_PARTS,
    restore_document,
    snapshot_document,
)

WRITER = "writer"


class LayoutService:
    """Pagination of a session's document, computed when first asked for.

    The result is kept until the session's revision moves (or :meth:`invalidate`
    is called), so several questions about one state paginate once. A window
    that already holds a live pagination can hand it over with :meth:`adopt`.
    """

    def __init__(self, session: QuireSession) -> None:
        self._session = session
        self._result: Any | None = None
        self._revision: int | None = None
        self._provider: Callable[[], Any] | None = None

    def set_provider(self, provider: Callable[[], Any] | None) -> None:
        """Read the pagination from ``provider`` (a window's live layout), or stop."""
        self._provider = provider
        self.invalidate()

    def invalidate(self) -> None:
        """Forget the cached pagination."""
        self._result = None
        self._revision = None

    def adopt(self, result: Any) -> None:
        """Use ``result`` as the pagination of the current state."""
        self._result = result
        self._revision = self._session.revision

    @property
    def pagination(self) -> Any:
        """The :class:`PaginationResult` of the document as it stands."""
        provider = self._provider
        if provider is not None:
            live = provider()
            if live is not None:
                return live
        if self._result is None or self._revision != self._session.revision:
            from atboffice.modules.writer.layout.pagination import paginate_document

            self._result = paginate_document(self._session.document)
            self._revision = self._session.revision
        return self._result

    @property
    def page_count(self) -> int:
        """How many pages the document lays out to."""
        result = self.pagination
        return int(getattr(result, "total_pages", 0) or len(getattr(result, "pages", [])))

    def pages_of(self, para: Paragraph | int) -> list[int]:
        """Printed page numbers of the pages ``para`` (or its id) appears on."""
        pid = para if isinstance(para, int) else para.id
        result = self.pagination
        pages = getattr(result, "pages", [])
        found: list[int] = []
        finder = getattr(result, "find_para_pages", None)
        indices = finder(pid) if finder is not None else []
        for idx in indices:
            if 0 <= idx < len(pages):
                found.append(int(pages[idx].page_number))
        return found

    def page_of(self, para: Paragraph | int) -> str:
        """The printed page number of the first page ``para`` is on, as text ("1" if unknown)."""
        pages = self.pages_of(para)
        return str(pages[0]) if pages else "1"


class QuireSession(DocumentSession):
    """A Quire document open for editing, with or without a window.

    Args:
        model: The :class:`Document`; an empty one when omitted. Another
            model is kept as given, for callers that only need a plain
            session, but the caret, recorder and layout then do nothing useful.
        selection: A :class:`Selection`; the start of the document when omitted.
        Other arguments are :class:`DocumentSession`'s.
    """

    def __init__(
        self,
        *,
        kind: str = WRITER,
        model: Any = None,
        path: Path | None = None,
        session_id: str | None = None,
        history: UndoService | None = None,
        selection: Any = None,
    ) -> None:
        doc = model if model is not None else Document()
        if not isinstance(selection, Selection):
            start = DocPos(_first_paragraph_id(doc), 0)
            selection = Selection(start, start)
        super().__init__(
            kind=kind,
            model=doc,
            path=path,
            session_id=session_id,
            history=history,
            selection=selection,
        )
        self.selection: Selection = selection
        self.pos: DocPos = selection.focus
        self.recorder = TextEditRecorder(self)
        self.layout = LayoutService(self)

    # -- the document ----------------------------------------------------------

    @property
    def document(self) -> Document:
        """The document this session edits."""
        return self.model  # type: ignore[no-any-return]

    @property
    def doc(self) -> Document:
        """The document, under the name the text recorder expects."""
        return self.model  # type: ignore[no-any-return]

    def paragraph(self, para_id: int) -> Paragraph | None:
        """The paragraph with ``para_id`` in any story, or None."""
        if not isinstance(self.model, Document):
            return None
        inf = info(self.document, para_id)
        return inf.get("p") if inf else None

    # -- caret and selection -----------------------------------------------------

    def set_selection(self, anchor: DocPos, focus: DocPos | None = None) -> None:
        """Select from ``anchor`` to ``focus`` (a caret at ``anchor`` when omitted)."""
        focus = anchor if focus is None else focus
        self.selection = Selection(anchor, focus)
        self.pos = focus
        self.clamp_selection()

    def clamp_selection(self) -> None:
        """Move a caret that points past the end of, or at a vanished, paragraph."""
        self.selection = Selection(
            self._clamp(self.selection.anchor), self._clamp(self.selection.focus)
        )
        self.pos = self._clamp(self.pos)

    def _clamp(self, pos: DocPos) -> DocPos:
        if not isinstance(self.model, Document):
            return pos
        p = self.paragraph(pos.para_id)
        if p is None:
            return DocPos(_first_paragraph_id(self.document), 0)
        return DocPos(p.id, max(0, min(pos.offset, plen(p))))

    # -- TextEditHost --------------------------------------------------------------

    def text_caret(self) -> Caret:
        return Caret(self.selection.anchor, self.selection.focus, self.pos)

    def snapshot_doc(self) -> dict[str, Any]:
        return snapshot_document(self.document, SNAPSHOT_PARTS)

    def apply_text_caret(
        self,
        caret: Caret,
        *,
        dirty_para_ids: set[int] | None = None,
        structural: bool = True,
    ) -> None:
        self.selection = Selection(caret.anchor, caret.focus)
        self.pos = caret.pos
        self.clamp_selection()
        self.layout.invalidate()
        detail: dict[str, Any] = {"structural": structural}
        if dirty_para_ids:
            detail["paragraphs"] = sorted(dirty_para_ids)
        self.commit("blocks", detail=detail, origin=self.history.current_origin or ORIGIN_UI)

    # -- recording edits --------------------------------------------------------------

    @contextmanager
    def text_edit(
        self,
        label: str = "键入",
        parts: tuple[str, ...] = (),
        *,
        in_place: bool = False,
        origin: str = ORIGIN_UI,
    ) -> Iterator[Document]:
        """Record the text edit made inside the block as one sliced undo step.

        Uses the same recorder as typing in the canvas: only the blocks around
        the caret and selection are copied. ``parts`` names whole document
        parts (such as ``"numbering"``) the edit may also change. Move the caret
        to where the edit leaves it before the block ends.
        """
        self.recorder.begin(label, parts, in_place=in_place)
        try:
            yield self.document
        finally:
            self.recorder.end()
        self.layout.invalidate()
        self.commit("blocks", detail={"label": label}, origin=origin)

    def run_undoable(
        self,
        mutate: Callable[[], Any],
        label: str | None = None,
        *,
        scope: str = "document",
        origin: str = ORIGIN_UI,
        detail: dict[str, Any] | None = None,
    ) -> Any:
        """Run ``mutate()`` on the document as one undoable step.

        Like the canvas's ``run_undoable``: the whole document is snapshotted
        before and after, and nothing is recorded when ``mutate`` returns
        ``False`` or changed nothing.
        """
        history = self.history
        if not history.is_recording:
            result = mutate()
            if result is not False:
                self._changed(scope, detail, origin)
            return result
        before = self.snapshot_doc()
        with history.paused():
            result = mutate()
        if result is False:
            return result
        after = self.snapshot_doc()
        if after != before:
            caret_before = self.text_caret()
            self.clamp_selection()
            caret_after = self.text_caret()
            history.record(
                label or safe_tr("编辑"),
                lambda: self._restore(before, caret_before, scope),
                lambda: self._restore(after, caret_after, scope),
                origin=origin,
            )
            self._changed(scope, detail, origin)
        return result

    def _restore(self, state: dict[str, Any], caret: Caret, scope: str) -> None:
        restore_document(self.document, state)
        self.selection = Selection(caret.anchor, caret.focus)
        self.pos = caret.pos
        self.clamp_selection()
        self._changed(scope, None, self.history.current_origin or ORIGIN_UI)

    def _changed(self, scope: str, detail: dict[str, Any] | None, origin: str) -> None:
        self.clamp_selection()
        self.layout.invalidate()
        self.commit(scope, detail=detail, origin=origin)


def _first_paragraph_id(doc: Any) -> int:
    if not isinstance(doc, Document):
        return 0
    paras = all_paragraphs(doc)
    return paras[0].id if paras else 0
