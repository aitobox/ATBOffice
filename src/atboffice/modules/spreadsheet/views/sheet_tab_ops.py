# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sheet tab commands: hide/unhide, drag reorder, Ctrl/Shift grouping (issue 602, L31/L32)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QWidget

from atboffice.core.i18n import safe_tr

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

_HIDDEN = ("hidden", "veryHidden")


def is_hidden(sheet: Any) -> bool:
    return (getattr(sheet, "extra", {}) or {}).get("sheet_state") in _HIDDEN


def ask_unhide_sheet(names: list[str], parent: QWidget | None = None) -> str | None:
    """Format > Sheet > Unhide: pick one hidden sheet; None when cancelled."""
    name, ok = QInputDialog.getItem(
        parent, safe_tr("取消隐藏"), safe_tr("取消隐藏工作表(&U):"), names, 0, False
    )
    return name if ok and name else None


class SheetTabOpsMixin:
    """Mixed into ``SheetTabBar``; uses its workbook, selection set and undo hook."""

    _workbook: WorkbookModel
    _selected_sheet_indices: set[int]

    # -- visibility -----------------------------------------------------------

    def visible_indices(self) -> list[int]:
        return [i for i, s in enumerate(self._workbook.sheets) if not is_hidden(s)]

    def hidden_sheet_names(self) -> list[str]:
        """Sheets Unhide can show (very hidden ones only come back through code)."""
        return [
            s.name for s in self._workbook.sheets if (s.extra or {}).get("sheet_state") == "hidden"
        ]

    def _set_sheet_state(self, sheet: Any, state: str | None) -> None:
        if state:
            sheet.extra["sheet_state"] = state
        else:
            sheet.extra.pop("sheet_state", None)
        sheet.dirty = True
        self._workbook.dirty = True
        self._strip.update()  # type: ignore[attr-defined]

    def hide_sheet(self, index: int) -> bool:
        """Hide the sheet (and its grouped sheets); one sheet must stay visible."""
        if self.structure_locked():  # type: ignore[attr-defined]
            return False
        wb = self._workbook
        sel = self._selected_sheet_indices
        group = sorted(sel) if index in sel else [index]
        targets = [
            wb.sheets[i] for i in group if 0 <= i < len(wb.sheets) and not is_hidden(wb.sheets[i])
        ]
        if not targets or len(self.visible_indices()) - len(targets) < 1:
            return False
        old = {id(s): (s, s.extra.get("sheet_state")) for s in targets}
        for s in targets:
            self._set_sheet_state(s, "hidden")
        self._activate_visible_near(index)

        def restore(hidden: bool) -> None:
            for s, prev in old.values():
                self._set_sheet_state(s, "hidden" if hidden else prev)

        self._record(safe_tr("隐藏工作表"), lambda: restore(False), lambda: restore(True))  # type: ignore[attr-defined]
        self.mark_dirty()  # type: ignore[attr-defined]
        return True

    def unhide_sheet(self, name: str | None = None) -> bool:
        """Show a hidden sheet (asks which one when ``name`` is None) and activate it."""
        if self.structure_locked():  # type: ignore[attr-defined]
            return False
        names = self.hidden_sheet_names()
        if not names:
            return False
        if name is None:
            name = ask_unhide_sheet(names, self)  # type: ignore[arg-type]
        sheet = self._workbook.get_sheet_by_name(name) if name else None
        if sheet is None or not is_hidden(sheet):
            return False
        prev = sheet.extra.get("sheet_state")
        self._set_sheet_state(sheet, None)
        self.set_active_index(self._workbook.sheet_index(sheet))  # type: ignore[attr-defined]
        self._record(  # type: ignore[attr-defined]
            safe_tr("取消隐藏工作表"),
            lambda: self._set_sheet_state(sheet, prev),
            lambda: self._set_sheet_state(sheet, None),
        )
        self.mark_dirty()  # type: ignore[attr-defined]
        return True

    def _activate_visible_near(self, index: int) -> None:
        visible = self.visible_indices()
        if not visible:
            return
        if self._workbook.active_sheet_index in visible:
            self._selected_sheet_indices = {self._workbook.active_sheet_index}
            return
        after = [i for i in visible if i > index]
        self._selected_sheet_indices = set()
        self.set_active_index(after[0] if after else visible[-1])  # type: ignore[attr-defined]

    # -- grouping -------------------------------------------------------------

    def click_tab(self, index: int, modifiers: Qt.KeyboardModifier) -> None:
        """Click, Ctrl+click (add/remove from the group) or Shift+click (a run of tabs)."""
        ctrl = bool(
            modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        active = self._workbook.active_sheet_index
        if shift:
            lo, hi = sorted((active, index))
            self._selected_sheet_indices = {i for i in self.visible_indices() if lo <= i <= hi}
            self.set_active_index(index, keep_selection=True)  # type: ignore[attr-defined]
            return
        if ctrl:
            sel = set(self._selected_sheet_indices) | {active}
            if index in sel and index != active:
                sel.discard(index)
                self._selected_sheet_indices = sel
                self._strip.update()  # type: ignore[attr-defined]
                return
            sel.add(index)
            self._selected_sheet_indices = sel
            self.set_active_index(index, keep_selection=True)  # type: ignore[attr-defined]
            return
        self.set_active_index(index)  # type: ignore[attr-defined]

    def grouped_sheets(self) -> list[Any]:
        """The other sheets grouped with the active one (edits go to all of them)."""
        wb = self._workbook
        active = wb.active_sheet_index
        return [
            wb.sheets[i]
            for i in sorted(self._selected_sheet_indices)
            if i != active and 0 <= i < len(wb.sheets)
        ]

    # -- move / copy ----------------------------------------------------------

    def move_sheet_to(self, index: int, dest: int) -> bool:
        """Move sheet ``index`` to position ``dest`` as one undo step."""
        wb = self._workbook
        if dest == index or not (0 <= index < len(wb.sheets)) or not (0 <= dest < len(wb.sheets)):
            return False
        if self.structure_locked():  # type: ignore[attr-defined]
            return False
        wb.move_sheet(index, dest)
        self._selected_sheet_indices = {dest}
        self.set_active_index(dest)  # type: ignore[attr-defined]
        self._record(  # type: ignore[attr-defined]
            safe_tr("移动工作表"),
            lambda: wb.move_sheet(dest, index),
            lambda: wb.move_sheet(index, dest),
        )
        self.mark_dirty()  # type: ignore[attr-defined]
        return True

    def finish_tab_drag(self, index: int, insert_pos: int, copy: bool = False) -> bool:
        """Drop a dragged tab before position ``insert_pos`` (Ctrl+drag copies)."""
        n = len(self._workbook.sheets)
        insert_pos = max(0, min(n, insert_pos))
        if copy:
            return self.copy_sheet(index, insert_pos) is not None  # type: ignore[attr-defined]
        dest = insert_pos - 1 if insert_pos > index else insert_pos
        return self.move_sheet_to(index, dest)
