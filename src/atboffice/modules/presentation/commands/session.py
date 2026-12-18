# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's document session: the deck, its selection and its undo without a window (#707).

A :class:`LecternSession` is where a Lectern edit is recorded, whether a person
made it in a window or an agent made it through the
:class:`~atboffice.control.commands.CommandBus`. It holds:

* the :class:`Presentation` (the window's own deck while one shows it);
* a :class:`PresentationSelection`, plain data naming the current slide and the
  selected shapes;
* a :class:`~atboffice.modules.presentation.commands.history.DeckRecorder` that
  turns each command into one undo step the moment it returns. While a window
  shows the deck the session uses the window history's recorder, so a command's
  step and a person's step share one baseline and one stack.

Nothing here imports ``PySide6.QtWidgets`` or a view.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atboffice.control.session import DocumentSession
from atboffice.core.undo import UndoService
from atboffice.modules.presentation.commands.history import DeckRecorder, snapshot_presentation
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import ensure_unique_shape_ids

PRESENTATION = "presentation"

#: ``ChangeEvent.scope`` values a Lectern command reports.
SCOPE_SLIDES = "slides"
SCOPE_SHAPES = "shapes"
SCOPE_SLIDE_ORDER = "slide_order"
SCOPE_THEME = "theme"
SCOPE_ANIMATIONS = "animations"
SCOPE_NOTES = "notes"
SCOPES = (SCOPE_SLIDES, SCOPE_SHAPES, SCOPE_SLIDE_ORDER, SCOPE_THEME, SCOPE_ANIMATIONS, SCOPE_NOTES)


@dataclass
class PresentationSelection:
    """Which slide is current and which of its shapes are selected."""

    slide_index: int = 0
    shape_ids: list[str] = field(default_factory=list)


class LecternSession(DocumentSession):
    """A Lectern deck open for editing, with or without a window.

    Args:
        model: The :class:`Presentation`; a new deck with one title slide when omitted.
        selection: A :class:`PresentationSelection`; the first slide when omitted.
        Other arguments are :class:`DocumentSession`'s.
    """

    def __init__(
        self,
        *,
        kind: str = PRESENTATION,
        model: Any = None,
        path: Path | None = None,
        session_id: str | None = None,
        history: UndoService | None = None,
        selection: Any = None,
    ) -> None:
        pres = model if model is not None else Presentation.create_new()
        if not isinstance(selection, PresentationSelection):
            selection = PresentationSelection()
        super().__init__(
            kind=kind,
            model=pres,
            path=path,
            session_id=session_id,
            history=history,
            selection=selection,
        )
        self._host: Any | None = None
        self._own_recorder = DeckRecorder(self._restore_headless)
        self._own_recorder.reset(pres)

    # -- the deck ------------------------------------------------------------------

    @property
    def presentation(self) -> Presentation:
        """The deck this session edits (the window's own while one shows it)."""
        host = self._host
        if host is not None:
            self.model = host.presentation
        return self.model  # type: ignore[no-any-return]

    def slide(self, index: int) -> Any:
        """The slide at ``index`` (0-based); raises ``IndexError`` when out of range."""
        slides = self.presentation.slides
        if not 0 <= index < len(slides):
            raise IndexError(index)
        return slides[index]

    @property
    def current_slide(self) -> Any | None:
        """The current slide, or None for a deck without slides."""
        slides = self.presentation.slides
        if not slides:
            return None
        index = max(0, min(self.selection.slide_index, len(slides) - 1))
        return slides[index]

    # -- the window ------------------------------------------------------------------

    @property
    def view_host(self) -> Any | None:
        """The window history this session is bound to, or None while headless."""
        return self._host

    @property
    def recorder(self) -> DeckRecorder:
        """The recorder that turns a change into an undo step (the window's while bound)."""
        host = self._host
        if host is not None:
            return host.recorder  # type: ignore[no-any-return]
        return self._own_recorder

    def bind_view(self, host: Any | None = None) -> None:
        """Let a window show this session, or go back to headless with None.

        ``host`` has a ``presentation`` (the deck the window shows) and a
        ``recorder`` (the window history's :class:`DeckRecorder`). While bound,
        commands record into that recorder, and undoing a step reloads the
        window. On unbinding the session keeps the deck last shown.
        """
        if host is self._host:
            return
        self._host = host
        if host is None:
            self._own_recorder.reset(self.model)
        else:
            self.model = host.presentation

    def detach_window(self, window: Any | None = None) -> None:
        if window is None or self.window is window:
            self.bind_view(None)
        super().detach_window(window)

    # -- recording -------------------------------------------------------------------

    def record_step(self, *, kind: str | None = None, label: str | None = None) -> bool:
        """Record what changed since the last step as one undo step; True if one was made."""
        return self.recorder.record(self.history, self.presentation, kind=kind, label=label)

    @contextmanager
    def edit(self, *, kind: str | None = None, label: str | None = None) -> Iterator[Presentation]:
        """Change the deck inside the block; it becomes one undo step when the block ends.

        A block that raises records nothing: when it changed the deck, the deck
        is put back as it was before the block, so a failed command leaves no
        half-made change. A block that raises before changing anything leaves
        the deck object alone.
        """
        recorder = self.recorder
        pres = self.presentation
        if pres is not recorder.source:
            recorder.reset(pres)
        try:
            yield pres
        except BaseException:
            baseline = recorder.baseline
            if baseline is not None and not recorder.restoring:
                if snapshot_presentation(pres) != baseline:
                    recorder.restore(baseline)
            raise
        for slide in pres.slides:
            ensure_unique_shape_ids(slide.shapes)
        self.record_step(kind=kind, label=label)

    def _restore_headless(self, state: Any) -> Any:
        live = snapshot_presentation(state)
        self.model = live
        slides = getattr(live, "slides", [])
        if isinstance(self.selection, PresentationSelection) and slides:
            self.selection.slide_index = max(0, min(self.selection.slide_index, len(slides) - 1))
        return live
