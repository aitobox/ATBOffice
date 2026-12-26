# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The undo history of a Lectern window: end-of-turn recording of interactive edits.

The diff recording itself lives in
:mod:`atboffice.modules.presentation.commands.history` (#707), shared with the
document session so a command run through the bus and an interactive edit land
in one history. This class adds what only a window needs: it collects edit
reports during an event-loop turn and records them once at its end, merging
consecutive typing in the notes and outline panes.

Edits are reported by:

* every command run through the action registry,
* ``set_modified(True)``,
* the workspace's ``content_edited`` signal (canvas moves, notes, outline).
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, QTimer

from atboffice.core.fault_guard import is_alive, safe_single_shot
from atboffice.core.undo import UndoService
from atboffice.modules.presentation.commands.history import DeckRecorder
from atboffice.modules.presentation.commands.history import (
    snapshot_presentation as snapshot_presentation,
)

logger = logging.getLogger(__name__)


class PresentationHistory(QObject):
    """Checkpoint-based undo history of a Lectern window."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        #: Every window on this deck (View > New Window), in the order they opened.
        self.windows: list[Any] = [window]
        self.service = UndoService(self)
        self.recorder = DeckRecorder(self._restore)
        self._pending = False
        self._origin: Any | None = None
        self._label: str | None = None
        self._kind: str | None = None
        self._flush_timer: QTimer | None = None
        self._undo_limit: int | None = None
        self.reset()

    # -- state -----------------------------------------------------------------

    @property
    def _restoring(self) -> bool:
        return self.recorder.restoring

    def _presentation(self) -> Any:
        return self.window.presentation_view.presentation

    @property
    def presentation(self) -> Any:
        """The deck the window shows (what a bound document session edits)."""
        return self._presentation()

    def cancel_pending(self) -> None:
        """Cancel any scheduled end-of-turn flush safely."""
        self._pending = False
        self._label = self._kind = None
        timer = getattr(self, "_flush_timer", None)
        self._flush_timer = None
        if timer is not None and is_alive(timer):
            try:
                timer.stop()
            except Exception:
                logger.debug("Failed to stop pending flush timer", exc_info=True)

    def reset(self) -> None:
        """Start a new history for the presentation now shown (it was loaded)."""
        self.cancel_pending()
        if self._restoring:
            return
        self.recorder.reset(self._presentation())
        self.service.clear()
        if self._undo_limit is not None:
            self.service.stack.setUndoLimit(self._undo_limit)

    # -- several windows on one deck (#806) -------------------------------------------

    def join(self, window: Any) -> None:
        """Let ``window`` edit this deck too, with this undo history."""
        if window not in self.windows:
            self.windows.append(window)

    def leave(self, window: Any) -> None:
        """``window`` closes or opens another deck; the others keep this history."""
        if window not in self.windows or len(self.windows) < 2:
            return
        self.flush()
        self.windows.remove(window)
        if self.window is window:
            self.window = self.windows[0]
        if self.parent() is window:
            self.setParent(self.window)

    def refresh_others(self, window: Any) -> None:
        """Redraw the other windows after ``window`` changed the deck."""
        for other in self.windows:
            if other is not window and is_alive(other):
                other.presentation_view.workspace.refresh_from_model()

    def set_undo_limit(self, limit: int) -> None:
        """Keep at most ``limit`` steps. Qt fixes a stack's limit once it has steps, so a
        new limit applies now when the history is empty, else from the next history."""
        self._undo_limit = max(0, int(limit))
        if self.service.stack.count() == 0:
            self.service.stack.setUndoLimit(self._undo_limit)

    # -- recording -------------------------------------------------------------

    def note_edit(
        self, kind: str = "edit", label: str | None = None, origin: Any | None = None
    ) -> None:
        """Something may have changed the deck: record it at the end of this turn.

        ``origin`` is the window it was changed in, which is up to date already.
        """
        self._origin = origin or self._origin
        if (
            self._restoring
            or not self.service.is_recording
            or not is_alive(self)
            or not is_alive(self.window)
        ):
            return
        if label and not self._label:
            self._label = label
        # A plain "edit" (from set_modified) does not hide a more specific kind
        # reported in the same turn; two different specific kinds give "mixed".
        if self._kind in (None, "edit"):
            self._kind = kind
        elif kind not in ("edit", self._kind):
            self._kind = "mixed"
        if not self._pending:
            self._pending = True
            self._flush_timer = safe_single_shot(0, self, self.flush)

    def flush(self) -> None:
        """Record the pending change now (before an undo, or at the end of the turn)."""
        self._flush_timer = None
        if not self._pending or not is_alive(self) or not is_alive(self.window):
            self._pending = False
            return
        self._pending = False
        label, kind = self._label, self._kind
        self._label = self._kind = None
        pres = self._presentation()
        if pres is not self.recorder.source:
            self.reset()
            return
        origin = self._origin or self.window
        if is_alive(origin) and origin.presentation_view.master_view is not None:
            origin.presentation_view.master_view.commit_layout()
        changed = self.recorder.record(self.service, pres, kind=kind, label=label)
        self._origin = None
        if changed:
            self.refresh_others(origin)

    def settle(self) -> None:
        """Count what drawing the deck filled in as part of the step just recorded.

        Showing a slide writes the styles its text inherits into the deck. After
        a command, which records its step before the window is redrawn, that
        would look like an edit of its own and take the person's next Ctrl+Z.
        The person's own edits were recorded before the command ran. Only call
        this after a command: an edit made directly on the deck is still waiting
        to be recorded when the window is redrawn, and would be lost.
        """
        pres = self._presentation()
        if not self._restoring and pres is self.recorder.source:
            self.recorder.baseline = snapshot_presentation(pres)

    # -- replay ----------------------------------------------------------------

    def _restore(self, state: Any) -> Any:
        pres = snapshot_presentation(state)
        for window in self.windows:
            view = window.presentation_view
            index = view.workspace.current_slide_index
            view.load_presentation(pres)
            if pres.slides:
                view.workspace.set_current_slide_index(max(0, min(index, len(pres.slides) - 1)))
        return pres
