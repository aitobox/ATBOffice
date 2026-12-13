# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Row, column, comment, hyperlink and format commands of the spreadsheet grid."""

from __future__ import annotations

import functools
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
    QFontMetricsF,
)
from PySide6.QtWidgets import (
    QDialog,
    QInputDialog,
    QMessageBox,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import (
    cell_name,
)
from atboffice.modules.spreadsheet.models.excel_units import (
    DEFAULT_MDW,
    chars_to_px,
    px_to_chars,
    width_to_px,
)
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionRange,
)
from atboffice.modules.spreadsheet.views.autofill import AutoFillEngine
from atboffice.ui.components.undo_history import entry_label

if TYPE_CHECKING:
    pass


def _undoable(action: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Run the decorated grid command as one undo step (marks the document dirty)."""

    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            with self.undoable_edit(action):
                return fn(self, *args, **kwargs)

        return wrapper

    return deco


def open_url(url: str) -> bool:
    """Open an external hyperlink target with the system handler."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    return bool(QDesktopServices.openUrl(QUrl.fromUserInput(url)))


class GridCellCommandsMixin:
    """Insert/delete/resize/hide rows and columns, comments, hyperlinks and format dialogs."""

    def fill_down(self) -> bool:
        """Ctrl+D: copy the selection's top row into the rows below it, like Excel.

        With a single row selected, the row above the selection is copied into it.
        Relative references in formulas are adjusted.
        """
        return self._fill_from_edge(vertical=True)

    def fill_right(self) -> bool:
        """Ctrl+R: copy the selection's left column into the columns to its right."""
        return self._fill_from_edge(vertical=False)

    def _fill_from_edge(self, vertical: bool) -> bool:
        if len(self.selection.ranges) != 1:
            return False
        if self.guard_protect(cell_edit=True):
            return False
        rng = self.selection.primary_range
        if vertical:
            if rng.min_r == rng.max_r:
                if rng.min_r == 0:
                    return False
                src_row = rng.min_r - 1
                dest = SelectionRange(src_row, rng.min_c, rng.max_r, rng.max_c)
            else:
                src_row = rng.min_r
                dest = rng
            src = SelectionRange(src_row, rng.min_c, src_row, rng.max_c)
        else:
            if rng.min_c == rng.max_c:
                if rng.min_c == 0:
                    return False
                src_col = rng.min_c - 1
                dest = SelectionRange(rng.min_r, src_col, rng.max_r, rng.max_c)
            else:
                src_col = rng.min_c
                dest = rng
            src = SelectionRange(rng.min_r, src_col, rng.max_r, src_col)

        with self.undoable_edit("fill_down" if vertical else "fill_right", scope=[dest]):
            AutoFillEngine.auto_fill(self.model, src, dest, mode="copy", ctrl_pressed=False)
            self.mark_dirty()
        wb = getattr(self, "workbook", None)
        if wb is not None and hasattr(wb, "recalculate"):
            wb.recalculate()
        self.viewport().update()
        return True

    def fill_down_to_data(self) -> None:
        """Double click on fill handle: fill down as far as the adjacent column has data."""
        if len(self.selection.ranges) != 1:
            return
        if self.guard_protect(cell_edit=True):
            return

        src = self.selection.primary_range
        max_rows = self.geometry_mapper.max_rows

        def has_data(r: int, c: int) -> bool:
            cl = self.model.get_cell(r, c)
            return cl is not None and (cl.value is not None or cl.formula is not None)

        last = src.max_r
        # Probe left column first, then right column
        probe = -1
        if src.min_c > 0 and has_data(src.max_r + 1, src.min_c - 1):
            probe = src.min_c - 1
        elif has_data(src.max_r + 1, src.max_c + 1):
            probe = src.max_c + 1

        if probe < 0:
            return

        while (
            last + 1 < max_rows and has_data(last + 1, probe) and not has_data(last + 1, src.min_c)
        ):
            last += 1

        if last == src.max_r:
            return

        dest = SelectionRange(src.min_r, src.min_c, last, src.max_c)
        ctrl = False
        fill_mode = "copy" if ctrl else "auto"

        affected_coords = [
            (r, c) for r in range(src.min_r, last + 1) for c in range(src.min_c, src.max_c + 1)
        ]
        before_delta = {
            (r, c): (self.model.get_cell(r, c).clone() if self.model.get_cell(r, c) else None)
            for (r, c) in affected_coords
        }
        before_sel = self.selection.snapshot()
        before_merges = list(self.model.merges)

        AutoFillEngine.auto_fill(
            self.model,
            src,
            dest,
            mode=fill_mode,
            ctrl_pressed=ctrl,
        )
        self.selection.select_cell(dest.min_r, dest.min_c)
        self.selection.extend_to(dest.max_r, dest.max_c)

        after_delta = {
            (r, c): (self.model.get_cell(r, c).clone() if self.model.get_cell(r, c) else None)
            for (r, c) in affected_coords
        }
        after_sel = self.selection.snapshot()
        after_merges = list(self.model.merges)

        self._record_entry(
            {
                "action": "autofill",
                "affected_coords": affected_coords,
                "before_delta_cells": before_delta,
                "after_delta_cells": after_delta,
                "before_merges": before_merges,
                "after_merges": after_merges,
                "before_sel": before_sel,
                "after_sel": after_sel,
            }
        )
        self.mark_dirty()
        if hasattr(self.model, "recalculate"):
            self.model.recalculate()
        elif hasattr(self, "workbook") and self.workbook and hasattr(self.workbook, "recalculate"):
            self.workbook.recalculate()
        self.viewport().update()

    def structural_edit(
        self, action: str, mutate: Callable[[Any], Any], *, cells: bool = True
    ) -> bool:
        """Run ``mutate(workbook)`` (a :mod:`models.structure` edit) as one undo step.

        The whole structural state of every sheet is captured, because formulas
        on other sheets and defined names move too; ``cells=False`` leaves cell
        content out, for commands that change only sheet settings, outlines,
        filters, drawings or the sheet list. Returns False when the edit was
        refused (it would split a merged range or table) or ``mutate`` returned
        False.
        """
        from atboffice.modules.spreadsheet.models import structure

        wb = self._resolve_workbook()
        before = self.capture_structure(cells=cells)
        try:
            result = mutate(wb)
        except structure.StructureError:
            structure.restore(wb, before["snap"])
            QMessageBox.warning(
                self,
                safe_tr("Ledger 电子表格"),
                safe_tr("无法对合并单元格或表格的一部分进行此操作。"),
            )
            return False
        if result is False:
            return False
        self.commit_structure(action, before, skip_unchanged=False)
        return True

    def capture_structure(self, *, cells: bool = True) -> dict[str, Any]:
        """State for :meth:`commit_structure`, taken before a structural change."""
        from atboffice.modules.spreadsheet.models import structure

        wb = self._resolve_workbook()
        sheets = list(getattr(wb, "sheets", None) or [self.model])
        if self.model not in sheets:
            sheets.append(self.model)
        return {
            "snap": structure.capture(wb, sheets, cells=cells),
            "sheets": sheets,
            "cells": cells,
            "sheet": self.model,
            "sel": self.selection.snapshot(),
        }

    def commit_structure(
        self, action: str, before: dict[str, Any], *, skip_unchanged: bool = True
    ) -> bool:
        """Record the change since :meth:`capture_structure` as one undo step.

        Returns False, recording nothing, when nothing changed (unless
        ``skip_unchanged`` is False).
        """
        from atboffice.modules.spreadsheet.models import structure

        wb = self._resolve_workbook()
        sheets = list(before["sheets"])
        sheets += [sh for sh in getattr(wb, "sheets", []) if sh not in sheets]
        snap_before = before["snap"]
        snap_after = structure.capture(wb, sheets, cells=before["cells"])
        if skip_unchanged and repr(snap_after) == repr(snap_before):
            return False
        sel_before, sel_after = before["sel"], self.selection.snapshot()
        entry: dict[str, Any] = {"action": action, "sheet": before["sheet"]}

        def apply(snap: dict[str, Any], sel: Any) -> None:
            structure.restore(wb, snap)
            if entry["sheet"] in getattr(wb, "sheets", [entry["sheet"]]):
                self._activate_sheet(entry["sheet"])
            if sel:
                self.selection.restore_snapshot(sel)
            layer = getattr(self, "object_layer", None)
            if layer is not None and hasattr(layer, "set_model"):
                layer.set_model(self.model)
            relayout = getattr(self, "_relayout_outline_gutter", None)
            if relayout is not None:
                relayout()
            self._after_structural_edit()

        self.history.record(
            entry_label(entry),
            lambda: apply(snap_before, sel_before),
            lambda: apply(snap_after, sel_after),
            data=entry,
        )
        self._after_structural_edit()
        return True

    def _after_structural_edit(self) -> None:
        self._recalculate_workbook()
        self.mark_dirty()
        self._update_scrollbars()
        self.viewport().update()

    def _recalculate_workbook(self) -> None:
        wb = self._resolve_workbook()
        if wb is not None and hasattr(wb, "recalculate"):
            wb.recalculate()
        else:
            self._recalculate()

    def _shift_lines(self, axis: str, insert: bool) -> bool:
        from atboffice.modules.spreadsheet.models import structure

        key = ("insert" if insert else "delete") + ("Rows" if axis == "r" else "Columns")
        if self.guard_protect(key):
            return False
        pr = self.selection.primary_range
        lo, hi = (pr.min_r, pr.max_r) if axis == "r" else (pr.min_c, pr.max_c)
        n = hi - lo + 1
        fn = structure.shift_rows if axis == "r" else structure.shift_cols
        action = ("insert_" if insert else "delete_") + ("rows" if axis == "r" else "cols")
        return self.structural_edit(action, lambda wb: fn(wb, self.model, lo, n if insert else -n))

    def insert_selected_cols(self) -> bool:
        """Insert columns to the left of the current selection."""
        return self._shift_lines("c", True)

    def delete_selected_cols(self) -> bool:
        """Delete columns in the current selection."""
        return self._shift_lines("c", False)

    def insert_selected_rows(self) -> bool:
        """Insert rows above the current selection."""
        return self._shift_lines("r", True)

    def delete_selected_rows(self) -> bool:
        """Delete rows in the current selection."""
        return self._shift_lines("r", False)

    def shift_selected_cells(self, mode: str) -> bool:
        """Insert (``down``/``right``) or delete (``up``/``left``) the selected cells."""
        from atboffice.modules.spreadsheet.models import structure

        insert = mode in ("down", "right")
        axis = "Columns" if mode in ("left", "right") else "Rows"
        if self.guard_protect(("insert" if insert else "delete") + axis):
            return False
        pr = self.selection.primary_range
        rect = (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
        action = "insert_cells" if insert else "delete_cells"
        return self.structural_edit(
            action, lambda wb: structure.shift_cells(wb, self.model, rect, mode)
        )

    def insert_cells_dialog(self) -> bool:
        """Insert > Cells...: ask which way the neighbours move, then insert."""
        from atboffice.modules.writer.dialogs.table_dialogs import InsertCellsDialog

        dlg = InsertCellsDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        choice = dlg.get_action()
        if choice == "row":
            return self._shift_lines("r", True)
        if choice == "col":
            return self._shift_lines("c", True)
        return self.shift_selected_cells(choice)

    def delete_cells_dialog(self) -> bool:
        """Edit > Delete...: ask which way the neighbours move, then delete."""
        from atboffice.modules.writer.dialogs.table_dialogs import DeleteCellsDialog

        dlg = DeleteCellsDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        choice = dlg.get_action()
        if choice == "row":
            return self._shift_lines("r", False)
        if choice == "col":
            return self._shift_lines("c", False)
        return self.shift_selected_cells(choice)

    def sheet_mdw(self) -> int:
        """Maximum digit width of the workbook's Normal font: the unit of column widths.

        The same value the file's ``<col width>`` values are read and written with.
        """
        return int(self.model.extra.get("excel_mdw") or DEFAULT_MDW)

    @_undoable("col_width")
    def set_col_width_dialog(self) -> None:
        """Format > Column > Width, in characters like Excel (issue 605, L29)."""
        if self.guard_protect("formatColumns"):
            return
        pr = self.selection.primary_range
        mdw = self.sheet_mdw()
        curr = px_to_chars(self.geometry_mapper.col_size(pr.min_c), mdw)
        val, ok = QInputDialog.getDouble(
            self, safe_tr("列宽"), safe_tr("列宽(&C):"), round(curr, 2), 0, 255, 2
        )
        if ok:
            px = chars_to_px(val, mdw)
            for c in (
                self.cols_for_resize(pr.min_c)
                if pr.min_c == pr.max_c
                else range(pr.min_c, pr.max_c + 1)
            ):
                self.geometry_mapper.set_col_width(c, px)
            self._update_scrollbars()
            self.viewport().update()

    @_undoable("row_height")
    def set_row_height_dialog(self) -> None:
        """Format > Row > Height, in points like Excel (issue 605, L29)."""
        if self.guard_protect("formatRows"):
            return
        pr = self.selection.primary_range
        curr_pt = self.geometry_mapper.row_size(pr.min_r) * 0.75
        val, ok = QInputDialog.getDouble(
            self, safe_tr("行高"), safe_tr("行高(&R):"), round(curr_pt, 2), 0, 409, 2
        )
        if ok:
            px = int(round(val / 0.75))
            auto: set[int] = self.model.extra.setdefault("auto_height_rows", set())
            for r in range(pr.min_r, pr.max_r + 1):
                self.geometry_mapper.set_row_height(r, px)
                auto.discard(r)
            self._update_scrollbars()
            self.viewport().update()

    def fit_row_height(self, r: int) -> int:
        """Height that shows every used cell of row ``r`` with its font and wrapping."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont

        geo = self.geometry_mapper
        best = geo.default_row_height
        for (cr, c), cell in self.model.cells.items():
            if cr != r:
                continue
            text = self.model.get_formatted_text(r, c)
            if not text:
                continue
            font = QFont(cell.font_family or "Arial")
            font.setPointSizeF(float(cell.font_size or 10))
            font.setBold(cell.bold)
            font.setItalic(cell.italic)
            fm = QFontMetrics(font)
            if cell.wrap_text:
                m = self.merge_rect(r, c)
                c2 = m[3] if m is not None else c
                width = max(1, geo.col_pos(c2 + 1) - geo.col_pos(c) - 6)
                h = fm.boundingRect(
                    QRect(0, 0, width, 100_000), int(Qt.TextFlag.TextWordWrap), text
                ).height()
            else:
                h = fm.lineSpacing() * (text.count("\n") + 1)
            best = max(best, h + 6)
        return min(best, 546)  # Excel's 409 pt ceiling

    def autofit_rows(self, rows: list[int], *, only_auto: bool = False) -> bool:
        """AutoFit ``rows`` as one undo step; ``only_auto`` skips rows given a fixed height."""
        geo = self.geometry_mapper
        auto: set[int] = self.model.extra.setdefault("auto_height_rows", set())
        before: dict[int, int] = {}
        after: dict[int, int] = {}
        for r in rows:
            if only_auto and r in geo.custom_row_heights and r not in auto:
                continue
            h = self.fit_row_height(r)
            if geo.row_size(r) != h:
                before[r] = geo.row_size(r)
                after[r] = h
        if not after:
            return False
        for r, h in after.items():
            geo.set_row_height(r, h)
            auto.add(r)
        self._record_entry({"action": "row_resize", "before_sizes": before, "after_sizes": after})
        self.mark_dirty()
        self._update_scrollbars()
        self.viewport().update()
        return True

    def autofit_selected_rows(self) -> None:
        """Format > Row > AutoFit for the selected rows."""
        if self.guard_protect("formatRows"):
            return
        pr = self.selection.primary_range
        used = {r for (r, _c) in self.model.cells}
        rows = [r for r in range(pr.min_r, pr.max_r + 1) if r in used]
        if pr.max_r - pr.min_r < 10_000:
            rows = list(range(pr.min_r, pr.max_r + 1))
        self.autofit_rows(rows)

    @_undoable("col_width")
    def autofit_selected_cols(self) -> None:
        """Format > Column > AutoFit Selection for the selected columns."""
        if self.guard_protect("formatColumns"):
            return
        pr = self.selection.primary_range
        self.autofit_columns(range(pr.min_c, pr.max_c + 1))

    def autofit_columns(self, cols: Any) -> None:
        """Fit each column to its widest used cell, measured as displayed with its font.

        Only stored cells are visited (one pass for all columns); there is no pixel
        cap other than Excel's 255 characters (issue 605, L29).
        """
        wanted = set(cols)
        if not wanted:
            return
        widest: dict[int, float] = {}
        merged = {
            (r, c)
            for m in self.model.merges
            for r in range(m[0], m[2] + 1)
            for c in range(m[1], m[3] + 1)
            if m[1] != m[3]
        }
        fonts: dict[tuple[str, float, bool, bool], QFontMetricsF] = {}
        for (r, c), cell in self.model.cells.items():
            if c not in wanted or (r, c) in merged:
                continue
            text = self.model.get_formatted_text(r, c)
            if not text:
                continue
            key = (cell.font_family or "Arial", float(cell.font_size or 10), cell.bold, cell.italic)
            fm = fonts.get(key)
            if fm is None:
                font = QFont(key[0])
                font.setPointSizeF(key[1])
                font.setBold(key[2])
                font.setItalic(key[3])
                fm = fonts[key] = QFontMetricsF(font)
            w = max(fm.horizontalAdvance(line) for line in text.split("\n")) + 7
            widest[c] = max(widest.get(c, 0.0), w)
        cap = width_to_px(255, self.sheet_mdw())
        for c, w in widest.items():
            self.geometry_mapper.set_col_width(c, min(cap, int(math.ceil(w))))
        self._update_scrollbars()
        self.viewport().update()

    @_undoable("col_width")
    def set_standard_col_width_dialog(self) -> None:
        """Format > Column > Standard Width: the sheet's default column width (characters)."""
        if self.guard_protect("formatColumns"):
            return
        geo = self.geometry_mapper
        mdw = self.sheet_mdw()
        curr = px_to_chars(geo.default_col_width, mdw)
        val, ok = QInputDialog.getDouble(
            self, safe_tr("标准列宽"), safe_tr("标准列宽(&S):"), round(curr, 2), 0, 255, 2
        )
        if ok:
            geo.default_col_width = chars_to_px(val, mdw)
            self._update_scrollbars()
            self.viewport().update()

    @_undoable("format")
    def hide_selected_cols(self) -> None:
        """Hide columns in current selection."""
        if self.guard_protect("formatColumns"):
            return
        pr = self.selection.primary_range
        for c in range(pr.min_c, pr.max_c + 1):
            self.geometry_mapper.hidden_cols.add(c)
        self._update_scrollbars()
        self.viewport().update()

    @_undoable("format")
    def unhide_selected_cols(self) -> None:
        """Unhide columns in and around current selection."""
        if self.guard_protect("formatColumns"):
            return
        pr = self.selection.primary_range
        start = max(0, pr.min_c - 1)
        end = min(self.selection.max_cols - 1, pr.max_c + 1)
        for c in range(start, end + 1):
            self.geometry_mapper.hidden_cols.discard(c)
        self._update_scrollbars()
        self.viewport().update()

    @_undoable("format")
    def hide_selected_rows(self) -> None:
        """Hide rows in current selection."""
        if self.guard_protect("formatRows"):
            return
        pr = self.selection.primary_range
        for r in range(pr.min_r, pr.max_r + 1):
            self.geometry_mapper.hidden_rows.add(r)
        self._update_scrollbars()
        self.viewport().update()

    @_undoable("format")
    def unhide_selected_rows(self) -> None:
        """Unhide rows in and around current selection."""
        if self.guard_protect("formatRows"):
            return
        pr = self.selection.primary_range
        start = max(0, pr.min_r - 1)
        end = min(self.selection.max_rows - 1, pr.max_r + 1)
        for r in range(start, end + 1):
            self.geometry_mapper.hidden_rows.discard(r)
        self._update_scrollbars()
        self.viewport().update()

    @_undoable("comment")
    def insert_comment(self, r: int, c: int) -> None:
        """Insert a comment on cell (r, c) (hidden until hovered, like Excel)."""
        self._edit_comment_dialog(r, c, safe_tr("插入批注"))

    @_undoable("comment")
    def edit_comment(self, r: int, c: int) -> None:
        """Edit the comment on cell (r, c); clearing its text deletes it."""
        self._edit_comment_dialog(r, c, safe_tr("编辑批注"))

    def _edit_comment_dialog(self, r: int, c: int, title: str) -> None:
        """Comment editor with the Options user name as author (issue 604, L41)."""
        if self.guard_protect(cell_edit=True):
            return
        from atboffice.modules.spreadsheet.dialogs.comment_dialog import CommentDialog

        cm = self.model.get_comment(r, c)
        user = getattr(self.window(), "ledger_user_name", None)
        author = cm.author if cm is not None and cm.author else (user() if user else "")
        dlg = CommentDialog(
            existing_text=cm.text if cm else "",
            author=author,
            cell_ref=cell_name(r, c),
            parent=self,
        )
        dlg.setWindowTitle(title)
        if not dlg.exec():
            return
        text = dlg.get_text()
        if text.strip():
            visible = cm.visible if cm is not None else False
            self.model.set_comment(r, c, text, dlg.get_author(), visible)
        elif cm is not None:
            self.model.delete_comment(r, c)
        self.viewport().update()

    @_undoable("comment")
    def delete_comment(self, r: int, c: int) -> None:
        """Delete comment on cell (r, c)."""
        if self.guard_protect(cell_edit=True):
            return
        self.model.delete_comment(r, c)
        self.viewport().update()

    @_undoable("comment")
    def toggle_comment_visibility(self, r: int, c: int) -> None:
        """Toggle comment visibility on cell (r, c)."""
        cm = self.model.get_comment(r, c)
        if cm:
            cm.visible = not cm.visible
            self.viewport().update()

    def _has_hyperlink(self, r: int, c: int) -> bool:
        """Check whether cell (r, c) contains a hyperlink."""
        links = getattr(self.model, "links", [])

        cname = cell_name(r, c)
        for link_item in links:
            if isinstance(link_item, dict) and (
                link_item.get("ref") == cname
                or (link_item.get("r") == r and link_item.get("c") == c)
            ):
                return True
        return False

    @_undoable("hyperlink")
    def insert_hyperlink(self, r: int, c: int) -> None:
        """Insert hyperlink into cell (r, c)."""
        win = self.window()
        if hasattr(win, "insert_hyperlink"):
            win.insert_hyperlink()
        else:
            url, ok = QInputDialog.getText(self, safe_tr("插入超链接"), safe_tr("地址(&E):"))
            if ok and url:
                links = getattr(self.model, "links", [])
                links.append({"r": r, "c": c, "target": url})
                self.viewport().update()

    def edit_hyperlink(self, r: int, c: int) -> None:
        """Edit hyperlink in cell (r, c)."""
        self.insert_hyperlink(r, c)

    def link_at(self, r: int, c: int) -> dict[str, Any] | None:
        """The hyperlink of cell (r, c), if any."""
        cname = cell_name(r, c)
        for link_item in getattr(self.model, "links", []):
            if isinstance(link_item, dict) and (
                link_item.get("ref") == cname
                or (link_item.get("r") == r and link_item.get("c") == c)
            ):
                return link_item
        return None

    def open_hyperlink(self, r: int, c: int) -> bool:
        """Follow the hyperlink of cell (r, c): a web/file target or a place in the workbook."""
        link = self.link_at(r, c)
        if link is None:
            return False
        target = str(link.get("target") or "")
        location = str(link.get("location") or "")
        if target.startswith("#") and not location:
            target, location = "", target[1:]
        if target:
            if not self._safe_link_target(target):
                answer = QMessageBox.question(
                    self,
                    safe_tr("打开超链接"),
                    safe_tr("此链接指向本机文件或不常见的地址：\n{0}\n\n确实要打开吗？").format(
                        target
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return False
            return open_url(target)
        if location:
            return self.go_to_location(location)
        return False

    @staticmethod
    def _safe_link_target(target: str) -> bool:
        """Web and mail links open directly; local files and other schemes ask first (L36)."""
        low = target.strip().lower()
        return low.startswith(("http://", "https://", "mailto:"))

    def go_to_location(self, location: str) -> bool:
        """Select a ``Sheet!A1`` / ``'My Sheet'!B2:C4`` / defined-name location."""
        from atboffice.modules.spreadsheet.calc.references import parse_range
        from atboffice.modules.spreadsheet.models import defined_names
        from atboffice.modules.spreadsheet.tools.chart_builder import split_sheet_ref

        wb = self._resolve_workbook()
        sheet_name, local = split_sheet_ref(location)
        rng = parse_range(local) if local else None
        if rng is None and wb is not None:
            dn = defined_names.lookup(wb, local, self.model.name)
            target = defined_names.target_range(dn) if dn is not None else None
            if target is None:
                return False
            sheet_name = target[0] or sheet_name
            rng = {"r1": target[1], "c1": target[2], "r2": target[3], "c2": target[4]}
        if rng is None:
            return False
        if sheet_name and wb is not None and sheet_name.lower() != self.model.name.lower():
            sheet = wb.get_sheet_by_name(sheet_name)
            if sheet is None:
                return False
            wb.set_active_sheet_index(wb.sheet_index(sheet))
        self.selection.select_cell(rng["r1"], rng["c1"])
        if (rng["r2"], rng["c2"]) != (rng["r1"], rng["c1"]):
            self.selection.extend_to(rng["r2"], rng["c2"])
        self.reveal(rng["r1"], rng["c1"])
        self.viewport().update()
        return True

    def hyperlink_color(self) -> str:
        """The theme's hyperlink colour (Hyperlink cell style)."""
        wb = self._resolve_workbook()
        colors = getattr(wb, "theme_colors", None) or []
        return str(colors[10]) if len(colors) > 10 else "#0000FF"

    @_undoable("hyperlink")
    def apply_hyperlink(self, data: dict[str, Any]) -> int:
        """Link every selected cell (one undo step) and give it the Hyperlink style.

        ``data`` holds ``target`` / ``location`` / ``tooltip`` and an optional
        ``display`` text for cells that are empty or for a single cell.
        """
        pr = self.selection.primary_range
        if (pr.max_r - pr.min_r + 1) * (pr.max_c - pr.min_c + 1) > 10_000:
            return 0
        color = self.hyperlink_color()
        single = (pr.min_r, pr.min_c) == (pr.max_r, pr.max_c)
        keep = [
            lk
            for lk in getattr(self.model, "links", [])
            if not (isinstance(lk, dict) and self._link_in(lk, pr))
        ]
        count = 0
        for r in range(pr.min_r, pr.max_r + 1):
            for c in range(pr.min_c, pr.max_c + 1):
                cell = self.model.ensure_cell(r, c)
                display = data.get("display")
                if display and (single or cell.value in (None, "")):
                    cell.value = display
                styled = cell.fg_color in (None, color)
                if styled:
                    cell.fg_color = color
                    cell.underline = True
                keep.append(
                    {
                        "r": r,
                        "c": c,
                        "ref": cell_name(r, c),
                        "target": data.get("target", ""),
                        "location": data.get("location", ""),
                        "display": display or "",
                        "tooltip": data.get("tooltip", ""),
                        "styled": styled,
                    }
                )
                count += 1
        self.model.links = keep
        self.mark_dirty()
        self.viewport().update()
        return count

    @staticmethod
    def _link_in(link: dict[str, Any], rg: Any) -> bool:
        from atboffice.modules.spreadsheet.calc.references import parse_cell

        if link.get("r") is not None and link.get("c") is not None:
            r, c = int(link["r"]), int(link["c"])
        else:
            ref = parse_cell(str(link.get("ref") or "").split(":")[0].replace("$", ""))
            if ref is None:
                return False
            r, c = ref["r"], ref["c"]
        return rg.min_r <= r <= rg.max_r and rg.min_c <= c <= rg.max_c

    @_undoable("hyperlink")
    def remove_hyperlink(self, r: int, c: int) -> None:
        """Remove the hyperlink of (r, c), or of every selected cell when (r, c) is in it.

        The Hyperlink style goes too, unless the person recoloured the cell since.
        """
        pr = self.selection.primary_range
        rg = pr if pr.contains(r, c) else SelectionRange(r, c, r, c)
        color = self.hyperlink_color()
        links = getattr(self.model, "links", [])
        removed = [lk for lk in links if isinstance(lk, dict) and self._link_in(lk, rg)]
        self.model.links = [
            lk for lk in links if not (isinstance(lk, dict) and self._link_in(lk, rg))
        ]
        for lk in removed:
            cell = self.model.get_cell(int(lk.get("r", r)), int(lk.get("c", c)))
            if cell is not None and cell.fg_color in (color, "#0000FF"):
                cell.fg_color = None
                cell.underline = False
        self.viewport().update()

    def open_format_object_dialog(self, obj: Any) -> None:
        """Open formatting dialog for the selected floating object."""
        if self.object_layer is not None:
            if obj is not None:
                self.object_layer.select_object(obj)
            self.object_layer.open_format_dialog(obj)

    def open_format_cells_dialog(self, initial_tab: int = 0) -> None:
        """Open the classic 6-tab Format Cells dialog for the active selection."""
        from atboffice.modules.spreadsheet.dialogs.format_cells import (
            FormatCellsDialog,
        )

        if self.guard_protect("formatCells", cell_edit=True):
            return
        r, c = self.selection.active_cell
        target = self.model.get_cell(r, c)
        dlg = FormatCellsDialog(
            target_cell=target,
            model=self.model,
            selection=self.selection,
            initial_tab=initial_tab,
            parent=self,
        )
        pr = self.selection.primary_range
        with self.undoable_edit("format", scope="selection"):
            accepted = dlg.exec()
            if accepted:
                # Wrapped text grows rows that have no fixed height.
                rows = sorted(
                    {
                        r
                        for (r, c), cell in self.model.cells.items()
                        if cell.wrap_text
                        and pr.min_r <= r <= pr.max_r
                        and pr.min_c <= c <= pr.max_c
                    }
                )
                if rows:
                    self.autofit_rows(rows, only_auto=True)
        if accepted:
            self.viewport().update()
            # If top-level window has set_modified, flag it
            top = self.window()
            if hasattr(top, "set_modified"):
                top.set_modified(True)
