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
from atboffice.modules.writer.models.protection import edit_refusal
from atboffice.modules.writer.models.snapshot import (
    SNAPSHOT_PARTS,
    restore_document,
    snapshot_document,
)

WRITER = "writer"

#: ``ChangeEvent.detail`` key: the bound canvas has already relaid out for this
#: change, so the window need not do it again.
SHOWN = "shown"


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
        self._host: Any | None = None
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
        self._selection: Selection = selection
        self._pos: DocPos = selection.focus
        self.recorder = TextEditRecorder(self)
        self.layout = LayoutService(self)

    # -- the document ----------------------------------------------------------

    @property
    def document(self) -> Document:
        """The document this session edits (the canvas's, while a window shows it)."""
        host = self._host
        if host is not None:
            self.model = host.doc
        return self.model  # type: ignore[no-any-return]

    @property
    def doc(self) -> Document:
        """The document, under the name the text recorder expects."""
        return self.document

    # -- the window ---------------------------------------------------------------

    @property
    def view_host(self) -> Any | None:
        """The canvas this session is bound to, or None while headless."""
        return self._host

    def bind_view(self, host: Any | None = None) -> None:
        """Let a window's canvas show this session, or go back to headless with None.

        While bound, the caret and selection are the canvas's own, text edits
        are recorded by the canvas's recorder and snapshot edits run through
        ``host.run_undoable``, so the window relays out and its undo steps are
        the ones a person's edit makes. The layout service reads the canvas's
        live pagination. On unbinding the last caret is kept. A host with an
        ``attach_session(session | None)`` method is told when it is bound and
        unbound, so it can send typing through ``quire.text.insert``.
        """
        old = self._host
        if old is not None and old is not host:
            caret = old.text_caret()
            self._selection = Selection(caret.anchor, caret.focus)
            self._pos = caret.pos
            notify = getattr(old, "attach_session", None)
            if notify is not None:
                notify(None)
        self._host = host
        if host is not None:
            notify = getattr(host, "attach_session", None)
            if notify is not None:
                notify(self)
            self.model = host.doc
            self.layout.set_provider(lambda: getattr(host, "pagination", None))
        else:
            self.layout.set_provider(None)

    def detach_window(self, window: Any | None = None) -> None:
        if window is None or self.window is window:
            self.bind_view(None)
        super().detach_window(window)

    def paragraph(self, para_id: int) -> Paragraph | None:
        """The paragraph with ``para_id`` in any story, or None."""
        if not isinstance(self.model, Document):
            return None
        inf = info(self.document, para_id)
        return inf.get("p") if inf else None

    # -- caret and selection -----------------------------------------------------

    @property
    def selection(self) -> Selection:  # type: ignore[override]
        """The selection (anchor to focus); the canvas's while one is bound."""
        host = self._host
        if host is not None:
            return host.text_caret().selection
        return self._selection

    @selection.setter
    def selection(self, value: Any) -> None:
        if not isinstance(value, Selection):
            return  # the base class stores whatever it is given; Quire keeps its own
        host = self._host
        if host is not None:
            caret = host.text_caret()
            host.show_text_caret(Caret(value.anchor, value.focus, caret.pos))
            return
        self._selection = value

    @property
    def pos(self) -> DocPos:
        """Where the caret is; the canvas's while one is bound."""
        host = self._host
        if host is not None:
            return host.text_caret().pos
        return self._pos

    @pos.setter
    def pos(self, value: DocPos) -> None:
        host = self._host
        if host is not None:
            caret = host.text_caret()
            host.show_text_caret(Caret(caret.anchor, caret.focus, value))
            return
        self._pos = value

    def set_selection(self, anchor: DocPos, focus: DocPos | None = None) -> None:
        """Select from ``anchor`` to ``focus`` (a caret at ``anchor`` when omitted)."""
        focus = anchor if focus is None else focus
        caret = Caret(self._clamp(anchor), self._clamp(focus), self._clamp(focus))
        host = self._host
        if host is not None:
            host.show_text_caret(caret)
            return
        self._selection = Selection(caret.anchor, caret.focus)
        self._pos = caret.pos

    def clamp_selection(self) -> None:
        """Move a caret that points past the end of, or at a vanished, paragraph."""
        caret = self.text_caret()
        clamped = Caret(self._clamp(caret.anchor), self._clamp(caret.focus), self._clamp(caret.pos))
        if clamped == caret:
            return
        host = self._host
        if host is not None:
            host.show_text_caret(clamped)
            return
        self._selection = Selection(clamped.anchor, clamped.focus)
        self._pos = clamped.pos

    def _clamp(self, pos: DocPos) -> DocPos:
        if not isinstance(self.model, Document):
            return pos
        p = self.paragraph(pos.para_id)
        if p is None:
            return DocPos(_first_paragraph_id(self.document), 0)
        return DocPos(p.id, max(0, min(pos.offset, plen(p))))

    # -- TextEditHost --------------------------------------------------------------

    def text_caret(self) -> Caret:
        host = self._host
        if host is not None:
            return host.text_caret()  # type: ignore[no-any-return]
        return Caret(self._selection.anchor, self._selection.focus, self._pos)

    def snapshot_doc(self) -> dict[str, Any]:
        return snapshot_document(self.document, SNAPSHOT_PARTS)

    def apply_text_caret(
        self,
        caret: Caret,
        *,
        dirty_para_ids: set[int] | None = None,
        structural: bool = True,
    ) -> None:
        self._selection = Selection(caret.anchor, caret.focus)
        self._pos = caret.pos
        self.clamp_selection()
        self.layout.invalidate()
        detail: dict[str, Any] = {"structural": structural}
        if dirty_para_ids:
            detail["paragraphs"] = sorted(dirty_para_ids)
        self.commit("blocks", detail=detail, origin=self.history.current_origin or ORIGIN_UI)

    def edit_refusal(self) -> str | None:
        return edit_refusal(self.document)

    # -- recording edits --------------------------------------------------------------

    @contextmanager
    def record_text(
        self, label: str = "键入", parts: tuple[str, ...] = (), *, in_place: bool = False
    ) -> Iterator[Document]:
        """Record the text edit made inside the block as one sliced undo step, quietly.

        For command bodies, which the bus commits: observers are not told and
        the layout is not refreshed. Steps labelled "键入" merge by word, as
        typing in the canvas does. Use :meth:`text_edit` elsewhere.
        """
        host = self._host
        recorder = host.controller.edit_recorder if host is not None else self.recorder
        if recorder is None:
            recorder = self.recorder
        recorder.begin(label, parts, in_place=in_place)
        try:
            yield self.document
        finally:
            recorder.end()
            self.layout.invalidate()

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
        with self.record_text(label, parts, in_place=in_place) as doc:
            yield doc
        detail: dict[str, Any] = {"label": label}
        host = self._host
        if host is not None:
            host.refresh_layout()
            detail[SHOWN] = True
        self.commit("blocks", detail=detail, origin=origin)

    def edit(
        self,
        mutate: Callable[[], Any],
        label: str | None = None,
        *,
        scope: str = "document",
    ) -> Any:
        """Run ``mutate()`` as one undo step without telling observers.

        For command bodies: the :class:`~atboffice.control.commands.CommandBus`
        wraps them in a macro and commits the change once they return. Use
        :meth:`run_undoable` elsewhere.
        """
        return self._record(mutate, label, scope, self.history.current_origin or ORIGIN_UI)[0]

    def run_undoable(
        self,
        mutate: Callable[[], Any],
        label: str | None = None,
        *,
        scope: str = "document",
        origin: str = ORIGIN_UI,
        detail: dict[str, Any] | None = None,
    ) -> Any:
        """Run ``mutate()`` on the document as one undoable step and tell observers.

        Like the canvas's ``run_undoable``: the whole document is snapshotted
        before and after, and nothing is recorded when ``mutate`` returns
        ``False`` or changed nothing.
        """
        result, changed, shown = self._record(mutate, label, scope, origin)
        if changed:
            info_detail = dict(detail or {})
            if shown:
                info_detail[SHOWN] = True
            self._changed(scope, info_detail or None, origin)
        return result

    def _record(
        self, mutate: Callable[[], Any], label: str | None, scope: str, origin: str
    ) -> tuple[Any, bool, bool]:
        """Run and record ``mutate``; returns (result, whether it changed, shown by a canvas)."""
        history = self.history
        host = self._host
        if host is not None:
            steps = history.stack.count(), history.stack.index()
            result = host.run_undoable(mutate, label, checked=True)
            changed = not history.is_recording or (
                (history.stack.count(), history.stack.index()) != steps
            )
            return result, result is not False and changed, True
        if not history.is_recording:
            result = mutate()
            if result is not False:
                self.clamp_selection()
                self.layout.invalidate()
            return result, result is not False, False
        before = self.snapshot_doc()
        caret_before = self.text_caret()
        with history.paused():
            result = mutate()
        if result is False:
            return result, False, False
        after = self.snapshot_doc()
        if after == before:
            return result, False, False
        self.clamp_selection()
        self.layout.invalidate()
        caret_after = self.text_caret()
        history.record(
            label or safe_tr("编辑"),
            lambda: self._restore(before, caret_before, scope),
            lambda: self._restore(after, caret_after, scope),
            origin=origin,
        )
        return result, True, False

    def _restore(self, state: dict[str, Any], caret: Caret, scope: str) -> None:
        restore_document(self.document, state)
        self._selection = Selection(caret.anchor, caret.focus)
        self._pos = caret.pos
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
