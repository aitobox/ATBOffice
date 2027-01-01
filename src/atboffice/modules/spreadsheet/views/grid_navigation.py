# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel grid keyboard navigation for the Ledger grid (issue 597, L16/L18).

Ctrl+Arrow, Home, Ctrl+Home/End, PageUp/PageDown, Ctrl+PageUp/PageDown, Shift/Ctrl+Space,
Ctrl+; and Ctrl+Shift+:, F4/F5/F9/F11 and Alt+=, plus Enter/Tab cycling inside a
selection and Tab-then-Enter returning to the starting column.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

from atboffice.core.editor_window import editor_window
from atboffice.modules.spreadsheet.models.selection_model import SelectionRange

_CTRL = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier

# Keys that run a window command (action registry id).
_WINDOW_KEYS: dict[Any, str] = {
    Qt.Key.Key_F4: "redo",  # Excel F4 repeats the last action
    Qt.Key.Key_F5: "goTo",
    Qt.Key.Key_F11: "chartWizard",
}


def today_entry_text() -> str:
    """Ctrl+; text: today's date as a typed entry."""
    d = datetime.date.today()
    return f"{d.year}/{d.month}/{d.day}"


def now_entry_text() -> str:
    """Ctrl+Shift+: text: the current time as a typed entry."""
    t = datetime.datetime.now()
    return f"{t.hour}:{t.minute:02d}"


class GridNavigationMixin:
    """Keyboard navigation commands mixed into ``GridViewport``."""

    # The cell a Tab chain started in and the cell the last Tab moved to (L18).
    _tab_chain: tuple[int, tuple[int, int]] | None = None
    # Tools > Options > Edit: "Move selection after Enter" and its direction (issue 603).
    enter_moves: bool = True
    enter_direction: str = "down"

    # -- key dispatch ---------------------------------------------------------

    def navigation_key_command(self, event: QKeyEvent) -> Callable[[], Any] | None:
        """Return the navigation command for ``event`` (grid not editing), or None."""
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & _CTRL)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key
        if alt and not ctrl and key == K.Key_Equal:
            return lambda: self._trigger_window_action("autoSum")
        if alt:
            return None
        if not ctrl and not shift and key in _WINDOW_KEYS:
            aid = _WINDOW_KEYS[key]
            return lambda: self._trigger_window_action(aid)
        if not ctrl and key == K.Key_F9:
            return self.recalculate_now
        arrows = {K.Key_Up: (-1, 0), K.Key_Down: (1, 0), K.Key_Left: (0, -1), K.Key_Right: (0, 1)}
        if ctrl and key in arrows:
            dr, dc = arrows[key]
            return lambda: self.jump_to_edge(dr, dc, extend=shift)
        if key == K.Key_Home:
            return (
                (lambda: self.jump_to(0, 0, extend=shift))
                if ctrl
                else (lambda: self.jump_to(self.selection.active_cell[0], 0, extend=shift))
            )
        if key == K.Key_End and ctrl:
            return lambda: self.jump_to(*self.last_used_cell(), extend=shift)
        if key in (K.Key_PageDown, K.Key_PageUp):
            step = 1 if key == K.Key_PageDown else -1
            if ctrl:
                return lambda: self.switch_sheet(step)
            return lambda: self.page_move(step, extend=shift)
        if key == K.Key_Space and (ctrl or shift):
            if ctrl and shift:
                return self.selection.select_all
            return self.select_active_column if ctrl else self.select_active_row
        if ctrl and (key == K.Key_Colon or (shift and key == K.Key_Semicolon)):
            return lambda: self._begin_entry(now_entry_text())
        if ctrl and key == K.Key_Semicolon:
            return lambda: self._begin_entry(today_entry_text())
        return None

    def _trigger_window_action(self, action_id: str) -> None:
        win = editor_window(self)  # type: ignore[attr-defined]
        reg = getattr(win, "action_registry", None)
        if reg is not None:
            reg.trigger_action(action_id)

    def _after_move(self) -> None:
        r, c = self.selection.active_cell
        self.reveal(r, c)  # type: ignore[attr-defined]
        self.cell_selected.emit(r, c)  # type: ignore[attr-defined]
        self.viewport().update()  # type: ignore[attr-defined]

    # -- moves ----------------------------------------------------------------

    def jump_to(self, r: int, c: int, *, extend: bool = False) -> None:
        if extend:
            self.extend_selection_to(r, c)  # type: ignore[attr-defined]
        else:
            self.select_at(r, c)  # type: ignore[attr-defined]
        self._after_move()

    def _has_data(self, r: int, c: int) -> bool:
        cell = self.model.get_cell(r, c)  # type: ignore[attr-defined]
        return cell is not None and (cell.value is not None or cell.formula is not None)

    def edge_target(self, r: int, c: int, dr: int, dc: int) -> tuple[int, int]:
        """Where Ctrl+Arrow from (r, c) lands: the edge of the data region."""
        max_r = self.geometry_mapper.max_rows - 1  # type: ignore[attr-defined]
        max_c = self.geometry_mapper.max_cols - 1  # type: ignore[attr-defined]
        curr = self._has_data(r, c)
        nr, nc = r, c
        if (
            curr
            and 0 <= r + dr <= max_r
            and 0 <= c + dc <= max_c
            and not self._has_data(r + dr, c + dc)
        ):
            # At the end of a block: skip the gap to the next block (or the sheet edge).
            curr = False
        cells = getattr(self.model, "cells", {})  # type: ignore[attr-defined]
        if not curr:
            # Look for the next data cell along the line without walking empty space.
            if dr:
                ahead = [
                    k[0] for k in cells if k[1] == c and (k[0] - r) * dr > 0 and self._has_data(*k)
                ]
                if not ahead:
                    return (max_r if dr > 0 else 0, c)
                return (min(ahead) if dr > 0 else max(ahead), c)
            ahead = [
                k[1] for k in cells if k[0] == r and (k[1] - c) * dc > 0 and self._has_data(*k)
            ]
            if not ahead:
                return (r, max_c if dc > 0 else 0)
            return (r, min(ahead) if dc > 0 else max(ahead))
        while 0 <= nr + dr <= max_r and 0 <= nc + dc <= max_c and self._has_data(nr + dr, nc + dc):
            nr += dr
            nc += dc
        return nr, nc

    def jump_to_edge(self, dr: int, dc: int, *, extend: bool = False) -> None:
        r, c = self.selection.active_cell  # type: ignore[attr-defined]
        self.jump_to(*self.edge_target(r, c, dr, dc), extend=extend)

    def last_used_cell(self) -> tuple[int, int]:
        """Ctrl+End target: the last used row and last used column."""
        keys = list(getattr(self.model, "cells", {}))  # type: ignore[attr-defined]
        if not keys:
            return (0, 0)
        return (max(k[0] for k in keys), max(k[1] for k in keys))

    def page_move(self, step: int, *, extend: bool = False) -> None:
        """PageUp/PageDown: move the active cell by one screen of rows."""
        gm = self.geometry_mapper  # type: ignore[attr-defined]
        r, c = self.selection.active_cell  # type: ignore[attr-defined]
        _w, view_h = self._view_size()  # type: ignore[attr-defined]
        page = max(1, view_h - self.col_header_height)  # type: ignore[attr-defined]
        y = gm.row_pos(r) + step * page
        target = 0 if y <= 0 else min(gm.max_rows - 1, gm.find_row_at(y))
        if target == r:
            target = max(0, min(gm.max_rows - 1, r + step))
        bar = self.verticalScrollBar()  # type: ignore[attr-defined]
        bar.setValue(max(0, bar.value() + step * page))
        self.jump_to(target, c, extend=extend)

    def switch_sheet(self, step: int) -> None:
        """Ctrl+PageDown/PageUp: next or previous visible sheet (no wrap)."""
        wb = self._resolve_workbook()  # type: ignore[attr-defined]
        if wb is None:
            return
        i = wb.active_sheet_index + step
        while 0 <= i < len(wb.sheets):
            if wb.sheets[i].extra.get("sheet_state") not in ("hidden", "veryHidden"):
                wb.set_active_sheet_index(i)
                return
            i += step

    def select_active_row(self) -> None:
        r = self.selection.active_cell[0]  # type: ignore[attr-defined]
        self.selection.select_rows(r, r)  # type: ignore[attr-defined]
        self.viewport().update()  # type: ignore[attr-defined]

    def select_active_column(self) -> None:
        c = self.selection.active_cell[1]  # type: ignore[attr-defined]
        self.selection.select_cols(c, c)  # type: ignore[attr-defined]
        self.viewport().update()  # type: ignore[attr-defined]

    def recalculate_now(self) -> None:
        """F9: recalculate the workbook."""
        wb = self._resolve_workbook()  # type: ignore[attr-defined]
        if wb is not None and hasattr(wb, "recalculate"):
            wb.recalculate(force=True)
        self.viewport().update()  # type: ignore[attr-defined]

    def _begin_entry(self, text: str) -> None:
        ctl = self.editor_controller  # type: ignore[attr-defined]
        if ctl is None or self.guard_protect(cell_edit=True):  # type: ignore[attr-defined]
            return
        from atboffice.modules.spreadsheet.views.editor_controller import EditorMode

        r, c = self.selection.active_cell  # type: ignore[attr-defined]
        ctl.begin_edit(r, c, mode=EditorMode.ENTER, initial_text=text)

    # -- Enter / Tab ----------------------------------------------------------

    def _cycle_range(self) -> SelectionRange | None:
        """The selection Enter/Tab cycles in: one range bigger than a cell or merge."""
        sel = self.selection  # type: ignore[attr-defined]
        if len(sel.ranges) != 1:
            return None
        rg = sel.ranges[0]
        r, c = sel.active_cell
        if not rg.contains(r, c) or (rg.min_r == rg.max_r and rg.min_c == rg.max_c):
            return None
        m = self.merge_rect(r, c)  # type: ignore[attr-defined]
        if m is not None and m == (rg.min_r, rg.min_c, rg.max_r, rg.max_c):
            return None
        return rg

    def entry_move_target(self, dr: int, dc: int) -> tuple[int, int, bool]:
        """Where Enter (dr) / Tab (dc) goes next; the flag says the selection is kept."""
        r, c = self.selection.active_cell  # type: ignore[attr-defined]
        rg = self._cycle_range()
        if rg is not None:
            self._tab_chain = None
            rows = rg.max_r - rg.min_r + 1
            cols = rg.max_c - rg.min_c + 1
            if dr:
                # Down each column, then on to the next column (Excel's order).
                idx = (c - rg.min_c) * rows + (r - rg.min_r)
                idx = (idx + dr) % (rows * cols)
                return rg.min_r + idx % rows, rg.min_c + idx // rows, True
            idx = (r - rg.min_r) * cols + (c - rg.min_c)
            idx = (idx + dc) % (rows * cols)
            return rg.min_r + idx // cols, rg.min_c + idx % cols, True
        gm = self.geometry_mapper  # type: ignore[attr-defined]
        m = self.merge_rect(r, c)  # type: ignore[attr-defined]
        if m is not None:
            r = m[2] if dr > 0 else m[0] if dr < 0 else r
            c = m[3] if dc > 0 else m[1] if dc < 0 else c
        start_c = None
        chain = self._tab_chain
        if chain is not None and chain[1] == self.selection.active_cell:  # type: ignore[attr-defined]
            start_c = chain[0]
        if dc:
            origin = start_c if start_c is not None else self.selection.active_cell[1]  # type: ignore[attr-defined]
            tr, tc = r, max(0, min(gm.max_cols - 1, c + dc))
            self._tab_chain = (origin, (tr, tc)) if dc > 0 else None
            return tr, tc, False
        self._tab_chain = None
        tr = max(0, min(gm.max_rows - 1, r + dr))
        return tr, (start_c if start_c is not None and dr > 0 else c), False

    def advance_entry(self, dr: int, dc: int) -> None:
        """Move after Enter/Tab, cycling inside a selection (L18)."""
        if dr and not dc and self._cycle_range() is None:
            if not self.enter_moves:
                self._after_move()
                return
            step = {"down": (1, 0), "up": (-1, 0), "right": (0, 1), "left": (0, -1)}.get(
                self.enter_direction, (1, 0)
            )
            if step != (1, 0):  # Enter goes another way: no Tab-chain return
                self._tab_chain = None
                gm = self.geometry_mapper  # type: ignore[attr-defined]
                r, c = self.selection.active_cell  # type: ignore[attr-defined]
                self.select_at(  # type: ignore[attr-defined]
                    max(0, min(gm.max_rows - 1, r + step[0] * dr)),
                    max(0, min(gm.max_cols - 1, c + step[1] * dr)),
                )
                self._after_move()
                return
        tr, tc, keep = self.entry_move_target(dr, dc)
        chain = self._tab_chain
        if keep:
            self.selection.set_active_cell(tr, tc)  # type: ignore[attr-defined]
        else:
            self.select_at(tr, tc)  # type: ignore[attr-defined]
            if chain is not None:  # select_at may snap into a merge
                self._tab_chain = (chain[0], self.selection.active_cell)  # type: ignore[attr-defined]
        self._after_move()
