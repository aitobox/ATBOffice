# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's document session: workbook, selection and changed-cell undo (#689).

A :class:`LedgerSession` is the one place a Ledger edit is recorded, whether a
person made it in a window or an agent made it through the
:class:`~atboffice.control.commands.CommandBus`. It holds:

* the :class:`WorkbookModel`;
* a :class:`SpreadsheetSelection`, plain data that mirrors the grid's
  :class:`SelectionModel` while a window shows the workbook;
* the :class:`SpreadsheetDiffRecorder`, which turns "the sheet before" and
  "the sheet after" into one sparse undo step holding only the cells and
  sheet parts that changed. ``GridViewport.undoable_edit`` uses the same
  recorder, so a drag in the grid and a command produce identical steps.

Nothing here imports ``PySide6.QtWidgets`` or a view.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from atboffice.control.session import DocumentSession
from atboffice.core.undo import UndoService
from atboffice.modules.spreadsheet.models import cell_diff
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

SPREADSHEET = "spreadsheet"

#: What an edit may touch: the whole sheet, or explicit ranges.
Scope = str | SelectionRange | list[SelectionRange] | None

#: Receives a finished undo entry and records it (the grid's own recorder, while
#: a window shows the session).
EntrySink = Callable[[dict[str, Any]], None]

#: ``(capture, commit)`` of a window's grid for structural edits: ``capture()``
#: returns the state before, ``commit(action, before)`` records the undo step.
StructureSink = tuple[Callable[[], Any], Callable[[str, Any], Any]]


class SpreadsheetSelection:
    """Where the person (or agent) is in the workbook, as plain data.

    Headless, it keeps its own active cell, anchor and ranges. While a window
    shows the workbook it is bound to the grid's :class:`SelectionModel`, and
    reads and writes go straight through to it, so the two never disagree.
    """

    def __init__(
        self,
        *,
        active_cell: tuple[int, int] = (0, 0),
        anchor_cell: tuple[int, int] | None = None,
        ranges: list[SelectionRange] | None = None,
    ) -> None:
        self._active_cell = active_cell
        self._anchor_cell = anchor_cell if anchor_cell is not None else active_cell
        self._ranges = list(ranges) if ranges else [SelectionRange(*active_cell, *active_cell)]
        self._source: Callable[[], Any] | None = None

    # -- binding ------------------------------------------------------------------

    def bind(self, model: Any = None, *, provider: Callable[[], Any] | None = None) -> None:
        """Mirror a :class:`SelectionModel`, or stop mirroring when given neither.

        ``provider`` returns the selection model to mirror each time it is
        asked, for a window whose grid keeps one selection per sheet. On
        unbinding the last state seen is kept, so a session whose window closes
        still knows where the cursor was.
        """
        if model is None and provider is None and self._source is not None:
            current = self.bound
            if current is not None:
                snap = current.snapshot()
                self._active_cell = snap["active_cell"]
                self._anchor_cell = snap["anchor_cell"]
                self._ranges = list(snap["ranges"])
        if provider is not None:
            self._source = provider
        elif model is not None:
            self._source = lambda: model
        else:
            self._source = None

    @property
    def _bound(self) -> Any:
        source = self._source
        return source() if source is not None else None

    @property
    def bound(self) -> Any:
        """The SelectionModel being mirrored, or None while headless."""
        return self._bound

    # -- state --------------------------------------------------------------------

    @property
    def active_cell(self) -> tuple[int, int]:
        if self._bound is not None:
            return tuple(self._bound.active_cell)  # type: ignore[return-value]
        return self._active_cell

    @property
    def anchor_cell(self) -> tuple[int, int]:
        if self._bound is not None:
            return tuple(self._bound.anchor_cell)  # type: ignore[return-value]
        return self._anchor_cell

    @property
    def ranges(self) -> list[SelectionRange]:
        if self._bound is not None:
            return list(self._bound.ranges)
        return list(self._ranges)

    @property
    def primary_range(self) -> SelectionRange:
        ranges = self.ranges
        return ranges[-1] if ranges else SelectionRange(*self.active_cell, *self.active_cell)

    def select(self, r1: int, c1: int, r2: int | None = None, c2: int | None = None) -> None:
        """Select one cell, or the block from (r1, c1) to (r2, c2)."""
        r2 = r1 if r2 is None else r2
        c2 = c1 if c2 is None else c2
        if self._bound is not None:
            if (r1, c1) == (r2, c2):
                self._bound.select_cell(r1, c1)
            else:
                self._bound.select_block(r1, c1, r2, c2)
            return
        self._active_cell = (r1, c1)
        self._anchor_cell = (r1, c1)
        self._ranges = [SelectionRange(r1, c1, r2, c2)]

    def snapshot(self) -> dict[str, Any]:
        """The selection in the shape :meth:`SelectionModel.snapshot` uses."""
        if self._bound is not None:
            return dict(self._bound.snapshot())
        return {
            "active_cell": self._active_cell,
            "anchor_cell": self._anchor_cell,
            "ranges": [SelectionRange(rg.r1, rg.c1, rg.r2, rg.c2) for rg in self._ranges],
        }

    def restore_snapshot(self, snap: dict[str, Any] | None) -> None:
        """Go back to a selection captured by :meth:`snapshot`."""
        if not snap:
            return
        if self._bound is not None:
            self._bound.restore_snapshot(snap)
            return
        self._active_cell = tuple(snap.get("active_cell", (0, 0)))  # type: ignore[assignment]
        self._anchor_cell = tuple(snap.get("anchor_cell", self._active_cell))  # type: ignore[assignment]
        self._ranges = [SelectionRange(rg.r1, rg.c1, rg.r2, rg.c2) for rg in snap.get("ranges", [])]


class SpreadsheetDiffRecorder:
    """Turns a sheet's state before and after an edit into one sparse undo entry.

    The entry is the dictionary Ledger's history has always stored: the
    changed cells as ``before_delta_cells`` / ``after_delta_cells`` plus a
    ``before_<part>`` / ``after_<part>`` pair for each whole-sheet part
    (:data:`cell_diff.SHEET_PARTS`) that changed.
    """

    @staticmethod
    def normalize_scope(scope: Scope) -> list[SelectionRange] | None:
        """``scope`` as a list of ranges, or None for the whole sheet."""
        if scope is None or isinstance(scope, str):
            return None
        if isinstance(scope, SelectionRange):
            scope = [scope]
        ranges = [SelectionRange(rg.r1, rg.c1, rg.r2, rg.c2) for rg in scope]
        return ranges or None

    def snapshot(
        self,
        sheet: Any,
        scope: Scope = None,
        selection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Capture what an edit of ``sheet`` may change.

        ``scope`` limits the cells copied to the ranges the edit touches; with
        None every cell of the sheet is copied. The whole-sheet parts are small
        and always copied.
        """
        ranges = self.normalize_scope(scope)
        state: dict[str, Any] = {
            "sheet": sheet,
            "scope": ranges,
            "before_cells": cell_diff.clone_cells(sheet, ranges),
        }
        for key, value in cell_diff.sheet_parts(sheet).items():
            state[f"before_{key}"] = value
        state["before_sel"] = selection
        return state

    def diff(
        self,
        before_state: dict[str, Any],
        action: str = "edit",
        label: str | None = None,
        selection: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """The undo entry for everything that changed since ``before_state``.

        Returns None when nothing changed, so nothing is recorded.
        """
        sheet = before_state["sheet"]
        after_cells = cell_diff.clone_cells(sheet, before_state.get("scope"))
        entry: dict[str, Any] = {"action": action, "sheet": sheet}
        if label:
            entry["label"] = label
        delta_before, delta_after = cell_diff.cell_delta(before_state["before_cells"], after_cells)
        changed = bool(delta_before or delta_after)
        if changed:
            entry["before_delta_cells"] = delta_before
            entry["after_delta_cells"] = delta_after
        for key, now in cell_diff.sheet_parts(sheet).items():
            was = before_state.get(f"before_{key}")
            if was is not None and was != now:
                entry[f"before_{key}"] = was
                entry[f"after_{key}"] = now
                changed = True
        if not changed:
            return None
        entry["before_sel"] = before_state.get("before_sel")
        entry["after_sel"] = selection
        return entry

    @staticmethod
    def compact(entry: dict[str, Any]) -> dict[str, Any]:
        """Reduce whole-sheet ``before_cells`` / ``after_cells`` copies to the changes.

        Older call sites build entries by copying every cell; they are stored
        as the cells that changed, and parts that did not change are dropped.
        """
        if "before_cells" in entry and "after_cells" in entry:
            delta_before, delta_after = cell_diff.cell_delta(
                entry.pop("before_cells"), entry.pop("after_cells")
            )
            entry["before_delta_cells"] = delta_before
            entry["after_delta_cells"] = delta_after
            for key in cell_diff.SHEET_PARTS:
                if entry.get(f"before_{key}") == entry.get(f"after_{key}"):
                    entry.pop(f"before_{key}", None)
                    entry.pop(f"after_{key}", None)
        return entry

    @staticmethod
    def apply(sheet: Any, entry: dict[str, Any], *, undo: bool) -> set[str]:
        """Put ``sheet`` on the before (undo) or after (redo) side of ``entry``."""
        return cell_diff.apply_side(sheet, entry, undo=undo)

    @staticmethod
    def changed_cells(entry: dict[str, Any]) -> list[tuple[int, int]]:
        """The cells an entry changes, for a targeted recalculation."""
        keys = set(entry.get("before_delta_cells") or {}) | set(
            entry.get("after_delta_cells") or {}
        )
        return sorted(keys)


class LedgerSession(DocumentSession):
    """A Ledger workbook open for editing, with or without a window.

    Args:
        model: The workbook; an empty one when omitted.
        selection: A :class:`SpreadsheetSelection`; a fresh one when omitted.
        Other arguments are :class:`DocumentSession`'s.
    """

    def __init__(
        self,
        *,
        kind: str = SPREADSHEET,
        model: Any = None,
        path: Path | None = None,
        session_id: str | None = None,
        history: UndoService | None = None,
        selection: Any = None,
    ) -> None:
        if not isinstance(selection, SpreadsheetSelection):
            selection = SpreadsheetSelection()
        super().__init__(
            kind=kind,
            model=model if model is not None else WorkbookModel(),
            path=path,
            session_id=session_id,
            history=history,
            selection=selection,
        )
        self.selection: SpreadsheetSelection = selection
        self.recorder = SpreadsheetDiffRecorder()
        # A workbook with a password to modify opens read-only until it is given (#782).
        from atboffice.modules.spreadsheet.models.file_sharing import has_write_password

        self.write_reserved: bool = has_write_password(self.model)
        if self.write_reserved:
            self.read_only = True
        self._entry_sink: EntrySink | None = None
        self._structure_sink: StructureSink | None = None
        self._edit_depth = 0

    # -- the workbook ---------------------------------------------------------------

    @property
    def workbook(self) -> WorkbookModel:
        """The workbook this session edits."""
        return self.model  # type: ignore[no-any-return]

    def sheet(self, name: str | None = None) -> SheetDataModel:
        """The sheet called ``name`` (any case), or the active sheet when None.

        Raises:
            LookupError: No sheet has that name.
        """
        workbook = self.workbook
        if not name:
            return workbook.active_sheet
        found = workbook.get_sheet_by_name(name)
        if found is None:
            raise LookupError(name)
        return found

    # -- the window ---------------------------------------------------------------------

    def bind_view(
        self,
        *,
        selection: Callable[[], Any] | None = None,
        entry_sink: EntrySink | None = None,
        structure_sink: StructureSink | None = None,
    ) -> None:
        """Let a window show this session: mirror its selection, record through its grid.

        ``selection`` returns the grid's current :class:`SelectionModel`.
        ``entry_sink`` receives each finished undo entry and records it, so the
        step undoes through the grid and the window repaints; ``structure_sink``
        does the same for structural edits (rows, columns, sheets). Pass
        nothing to go back to headless.
        """
        self.selection.bind(provider=selection)
        self._entry_sink = entry_sink
        self._structure_sink = structure_sink

    def detach_window(self, window: Any | None = None) -> None:
        if window is None or self.window is window:
            self.bind_view()
        super().detach_window(window)

    # -- recording edits --------------------------------------------------------------

    @contextmanager
    def undoable_edit(
        self,
        action: str = "edit",
        *,
        sheet: str | SheetDataModel | None = None,
        scope: Scope = None,
        label: str | None = None,
    ) -> Iterator[SheetDataModel]:
        """Record every change made to one sheet inside the block as one undo step.

        Yields the sheet to edit. ``scope`` limits the cells compared to the
        ranges the edit touches (whole sheet when None). Edits nest: an inner
        edit is part of the outer step. Nothing is recorded when nothing changed.
        """
        target = sheet if isinstance(sheet, SheetDataModel) else self.sheet(sheet)
        history = self.history
        if self._edit_depth or not history.is_recording:
            self._edit_depth += 1
            try:
                yield target
            finally:
                self._edit_depth -= 1
            return
        before = self.recorder.snapshot(target, scope, self.selection.snapshot())
        self._edit_depth += 1
        try:
            with history.paused():
                yield target
        finally:
            self._edit_depth -= 1
        entry = self.recorder.diff(before, action, label, self.selection.snapshot())
        if entry is not None:
            self.record_entry(entry)

    @contextmanager
    def structure_edit(self, action: str, *, label: str | None = None) -> Iterator[WorkbookModel]:
        """Record a structural edit of the workbook made inside the block as one undo step.

        Rows, columns, sheets, defined names and everything that moves with them
        are captured for the whole workbook (see :mod:`models.structure`), so
        formulas on other sheets undo too. Yields the workbook. Nothing is
        recorded when nothing changed; a :class:`~models.structure.StructureError`
        raised inside the block puts everything back before it propagates.
        """
        from atboffice.modules.spreadsheet.models import structure

        workbook = self.workbook
        history = self.history
        if self._edit_depth or not history.is_recording:
            self._edit_depth += 1
            try:
                yield workbook
            finally:
                self._edit_depth -= 1
            return
        sink = self._structure_sink
        sheets = list(workbook.sheets)
        grid_before = sink[0]() if sink is not None else None
        if isinstance(grid_before, dict) and "snap" in grid_before:
            snap_before = grid_before["snap"]
        else:
            snap_before = structure.capture(workbook, sheets)
        sel_before = self.selection.snapshot()
        self._edit_depth += 1
        try:
            with history.paused():
                yield workbook
        except structure.StructureError:
            structure.restore(workbook, snap_before)
            raise
        finally:
            self._edit_depth -= 1
        if sink is not None:
            sink[1](action, grid_before)  # the grid recalculates and repaints
            return
        if hasattr(workbook, "recalculate"):
            workbook.recalculate()
        sheets += [sh for sh in workbook.sheets if sh not in sheets]
        snap_after = structure.capture(workbook, sheets)
        if repr(snap_after) == repr(snap_before):
            return
        sel_after = self.selection.snapshot()
        workbook.dirty = True
        from atboffice.core.i18n import safe_tr

        def apply(snap: dict[str, Any], sel: dict[str, Any], undo: bool) -> None:
            structure.restore(workbook, snap)
            self.selection.restore_snapshot(sel)
            if hasattr(workbook, "recalculate"):
                workbook.recalculate()
            workbook.dirty = True
            self.commit(
                "sheet",
                detail={"undo" if undo else "redo": action},
                origin=history.current_origin,
            )

        history.record(
            label or safe_tr("编辑"),
            lambda: apply(snap_before, sel_before, True),
            lambda: apply(snap_after, sel_after, False),
            data={"action": action},
        )

    def record_change(
        self,
        action: str,
        undo: Callable[[], Any],
        redo: Callable[[], Any],
        *,
        label: str | None = None,
        scope: str = "sheet",
    ) -> None:
        """Record an already-made change that ``undo`` / ``redo`` put back and redo.

        For changes neither the cell recorder nor :meth:`structure_edit` sees,
        such as sheet protection or a tab colour.
        """
        from atboffice.core.i18n import safe_tr

        history = self.history
        self.workbook.dirty = True
        if not history.is_recording or self._edit_depth:
            return

        def apply(fn: Callable[[], Any], is_undo: bool) -> None:
            fn()
            self.workbook.dirty = True
            self.commit(
                scope,
                detail={"undo" if is_undo else "redo": action},
                origin=history.current_origin,
            )

        history.record(
            label or safe_tr("编辑"),
            lambda: apply(undo, True),
            lambda: apply(redo, False),
            data={"action": action},
        )

    def record_entry(self, entry: dict[str, Any]) -> None:
        """Push an already-applied change onto the history."""
        entry = self.recorder.compact(entry)
        sink = self._entry_sink
        if sink is not None:
            sink(entry)
            return
        self.workbook.dirty = True
        sheet = entry.get("sheet")
        if isinstance(sheet, SheetDataModel):
            sheet.dirty = True
        from atboffice.core.i18n import safe_tr

        label = entry.get("label") or safe_tr("编辑")
        self.workbook.note_changes(
            getattr(entry.get("sheet") or self.workbook.active_sheet, "name", ""),
            self.recorder.changed_cells(entry),
        )
        self.history.record(
            str(label),
            lambda: self._apply(entry, undo=True),
            lambda: self._apply(entry, undo=False),
            data=entry,
        )

    def _apply(self, entry: dict[str, Any], *, undo: bool) -> None:
        sheet = entry.get("sheet") or self.workbook.active_sheet
        restored = self.recorder.apply(sheet, entry, undo=undo)
        self.selection.restore_snapshot(entry.get("before_sel" if undo else "after_sel"))
        if "cells" in restored:
            self.recalculate(sheet, self.recorder.changed_cells(entry))
        self.workbook.dirty = True
        self.commit(
            "cells" if restored <= {"cells"} else "sheet",
            detail={"undo" if undo else "redo": entry.get("action", "edit")},
            origin=self.history.current_origin,
        )

    def recalculate(self, sheet: SheetDataModel, cells: list[tuple[int, int]]) -> None:
        """Bring formulas that depend on ``cells`` of ``sheet`` up to date."""
        workbook = self.workbook
        if cells and hasattr(workbook, "recalculate_cells"):
            workbook.recalculate_cells(sheet.name, cells)
        elif hasattr(workbook, "recalculate"):
            workbook.recalculate()
