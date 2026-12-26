# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger window: data commands, rows and columns, and the Data menu dialogs."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QDialog, QMessageBox

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.models.sheet_model import (
    BorderStyle,
    CellData,
)
from atboffice.modules.spreadsheet.views.editor_controller import EditorMode


class LedgerDataMixin:
    """AutoSum, sort, rows and columns, filters, tables, PivotTables and the Data menu dialogs."""

    def auto_sum(self, fn: str = "SUM") -> None:
        """AutoSum (issue 604, L34).

        One cell: the editor opens with the proposed formula (numbers above, else to the
        left) for the person to confirm with Enter. A selection: a total goes below each
        selected column (or right of a one-row selection) as one undo step.
        """
        view = self.spreadsheet_view
        sel = view.selection
        pr = sel.primary_range
        if (pr.min_r, pr.min_c) == (pr.max_r, pr.max_c) or len(sel.ranges) != 1:
            r, c = sel.active_cell
            rng = self._auto_sum_range(r, c)
            text = f"={fn}({rng})" if rng else f"={fn}()"
            ctrl = view.editor_controller
            ctrl.begin_edit(r, c, mode=EditorMode.ENTER, initial_text=text)
            ed = ctrl.in_cell_editor
            ed.setCursorPosition(len(text) if rng else len(text) - 1)
            ctrl.update_highlights(text)
            return
        self.run_cell_edit(
            lambda: self._auto_sum_block(fn, pr.min_r, pr.min_c, pr.max_r, pr.max_c), "auto_sum"
        )

    def _auto_sum_range(self, r: int, c: int) -> str:
        model = self.spreadsheet_view.model

        def is_num(rr: int, cc: int) -> bool:
            v = model.get_cell_value(rr, cc)
            return isinstance(v, (int, float)) and not isinstance(v, bool)

        top = r
        while top > 0 and is_num(top - 1, c):
            top -= 1
        if top < r:
            return f"{cell_name(top, c)}:{cell_name(r - 1, c)}"
        left = c
        while left > 0 and is_num(r, left - 1):
            left -= 1
        if left < c:
            return f"{cell_name(r, left)}:{cell_name(r, c - 1)}"
        return ""

    def _auto_sum_block(self, fn: str, r1: int, c1: int, r2: int, c2: int) -> bool:
        model = self.spreadsheet_view.model

        def empty(r: int, c: int) -> bool:
            cell = model.get_cell(r, c)
            return cell is None or (cell.value in (None, "") and not cell.formula)

        wrote = False
        if r1 == r2:  # one row: totals to its right
            target = c2 if empty(r1, c2) and c2 > c1 else c2 + 1
            last = target - 1
            if last >= c1:
                cell = model.ensure_cell(r1, target)
                cell.formula, cell.value = f"{fn}({cell_name(r1, c1)}:{cell_name(r1, last)})", None
                wrote = True
            return wrote
        bottom_free = all(empty(r2, c) for c in range(c1, c2 + 1))
        target_r = r2 if bottom_free else r2 + 1
        for c in range(c1, c2 + 1):
            last = target_r - 1
            if last < r1:
                continue
            cell = model.ensure_cell(target_r, c)
            cell.formula, cell.value = f"{fn}({cell_name(r1, c)}:{cell_name(last, c)})", None
            wrote = True
        return wrote

    def quick_sort(self, desc: bool = False) -> None:
        """Sort selection or surrounding contiguous data table by the active column."""
        pr = self.spreadsheet_view.selection.primary_range
        if pr is not None:
            r1, c1, r2, c2 = pr.min_r, pr.min_c, pr.max_r, pr.max_c
        else:
            r1 = c1 = r2 = c2 = 0

        target_col = self.spreadsheet_view.selection.active_cell[1]

        if r1 == r2 and c1 == c2:
            r1, c1, r2, c2 = self.spreadsheet_view.model.current_region(r1, c1)

        has_header = False
        if r1 < r2:
            val0 = self.spreadsheet_view.model.get_cell_value(r1, target_col)
            if not isinstance(val0, (int, float)):
                for r in range(r1 + 1, r2 + 1):
                    v = self.spreadsheet_view.model.get_cell_value(r, target_col)
                    if isinstance(v, (int, float)):
                        has_header = True
                        break

        self.spreadsheet_view.grid.sort_range(
            r1, c1, r2, c2, [(target_col, desc)], has_header=has_header
        )

    def remove_duplicates(self, cols: list[int] | None = None, has_header: bool = True) -> int:
        """Data > Remove Duplicates (one undo step); returns the rows removed."""
        from atboffice.modules.spreadsheet.tools.data_tools import remove_duplicates

        grid = self.spreadsheet_view.grid
        if grid.guard_protect(cell_edit=True):
            return 0
        sheet = self.spreadsheet_view.model
        rect = self._selection_or_region()
        if cols is None:
            from atboffice.modules.spreadsheet.dialogs.remove_duplicates_dialog import (
                RemoveDuplicatesDialog,
            )

            dlg = RemoveDuplicatesDialog(sheet, rect, has_header, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return 0
            cols, has_header = dlg.columns(), dlg.has_header()
        if not cols:
            return 0
        removed = [0]

        def mutate() -> bool:
            removed[0] = remove_duplicates(sheet, rect, cols, has_header)
            return removed[0] > 0

        self.run_cell_edit(mutate, "remove_duplicates")
        QMessageBox.information(
            self,
            safe_tr("删除重复项"),
            safe_tr("删除了 {0} 个重复行。").format(removed[0]),
        )
        return removed[0]

    def _grid_structural(self, method: str) -> None:
        """Run a grid row/column command; it records its own undo step."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is not None and getattr(grid, method)():
            self._refresh_after_cell_edit()

    def _line_command(self, name: str, *, rows: bool) -> None:
        """Run a ``ledger.row.*`` / ``ledger.col.*`` command on the selected rows or columns."""
        from atboffice.modules.spreadsheet.calc.references import col_name

        r1, c1, r2, c2 = self._get_selected_cell_range()
        params: dict[str, Any] = {"sheet": self.spreadsheet_view.model.name}
        if rows:
            params.update(row=r1 + 1, count=r2 - r1 + 1)
        else:
            params.update(column=col_name(c1), count=c2 - c1 + 1)
        self.run_ledger_command(name, params)

    def insert_rows(self) -> None:
        """Insert rows above current selection, shifting cells down."""
        self._line_command("ledger.row.insert", rows=True)

    def insert_columns(self) -> None:
        """Insert columns to the left of current selection, shifting cells right."""
        self._line_command("ledger.col.insert", rows=False)

    def delete_rows(self) -> None:
        """Delete rows in current selection, shifting remaining cells up."""
        self._line_command("ledger.row.delete", rows=True)

    def delete_columns(self) -> None:
        """Delete columns in current selection, shifting remaining cells left."""
        self._line_command("ledger.col.delete", rows=False)

    def toggle_auto_filter(self) -> None:
        """Toggle AutoFilter for the active worksheet."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is None or not hasattr(grid, "toggle_auto_filter"):
            return
        before = grid.capture_structure(cells=False)
        grid.toggle_auto_filter()
        is_active = getattr(self.spreadsheet_view.model, "auto_filter", None) is not None
        self.action_registry.set_checked("autoFilter", is_active)
        if grid.commit_structure("auto_filter", before):
            self.set_modified(True)

    def convert_table_to_range(self) -> None:
        """Table > Convert to Range: the table at the active cell becomes plain cells.

        The table (and its AutoFilter and total row) is removed as one undo step; the
        cell contents stay (issue 604, L34).
        """
        model = self.spreadsheet_view.model
        r, c = self.spreadsheet_view.selection.active_cell
        table = model.table_at(r, c) if hasattr(model, "table_at") else None
        if table is not None:
            grid = self.spreadsheet_view.grid

            def mutate(_wb: Any) -> None:
                model.tables = [t for t in model.tables if t is not table]
                model.dirty = True

            grid.structural_edit("convert_to_range", mutate)
            self._total_row_active = False
            self.action_registry.set_checked("totalRow", False)
            self.action_registry.set_checked("autoFilter", False)
            self.set_modified(True)
            self.spreadsheet_view.grid.viewport().update()
            return
        if getattr(model, "auto_filter", None) is not None:
            self.toggle_auto_filter()
        if hasattr(self, "_total_row_active") and self._total_row_active:
            self.toggle_total_row()
        self.action_registry.set_checked("totalRow", False)
        self.action_registry.set_checked("autoFilter", False)
        self.set_modified(True)

    def open_pivot_wizard(self) -> None:
        """Launch the PivotTable and PivotChart report wizard dialog."""
        from atboffice.modules.spreadsheet.dialogs.pivot_dialog import (
            PivotTableWizardDialog,
        )

        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        pr = sel.primary_range

        if pr.min_r == pr.max_r and pr.min_c == pr.max_c:
            init_range = sheet.current_region(pr.min_r, pr.min_c)
        else:
            init_range = (pr.min_r, pr.min_c, pr.max_r, pr.max_c)

        dlg = PivotTableWizardDialog(
            workbook=self.workbook,
            initial_sheet_name=sheet.name,
            initial_range=init_range,
            parent=self,
        )
        grid = self.spreadsheet_view.grid
        before = grid.capture_structure()
        if dlg.exec():
            grid.commit_structure("pivot_table", before)
            if getattr(dlg, "created_report", None) is not None:
                self.open_pivot_fields_pane(dlg.created_report)
            self.set_modified(True)
            self.spreadsheet_view.grid.viewport().update()
            self.statusBar().showMessage(safe_tr("数据透视表报表已成功生成。"), 4000)

    @staticmethod
    def _current_region(sheet: object, r: int, c: int) -> tuple[int, int, int, int]:
        """Expand a single cell to its contiguous non-empty block (Excel CurrentRegion)."""
        return sheet.current_region(r, c)

    # ------------------------------------------------------------------
    # Undoable cell edits shared by the Data / Tools dialogs
    # ------------------------------------------------------------------
    def _refresh_after_cell_edit(self) -> None:
        self.check_circular_references()
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is not None:
            if hasattr(grid, "_update_scrollbars"):
                grid._update_scrollbars()
            grid.viewport().update()
        layer = getattr(self.spreadsheet_view, "object_layer", None)
        if layer is not None:
            layer.update()
        from atboffice.ui.shell.ledger_window_ops import repaint_others

        repaint_others(self)

    def run_ledger_command(self, name: str, params: dict[str, Any]) -> Any | None:
        """Run the ``ledger.*`` command ``name`` on this workbook as the person's own edit.

        The command records one undo step through the grid. Protection and any
        other refusal is shown in a message box; returns the result when the
        command succeeded, else None.
        """
        from atboffice.control.commands import ERROR_PROTECTED, get_command_bus
        from atboffice.modules.spreadsheet.commands.protection import (
            PROTECTED_TITLE,
            refusal_text,
        )

        session = self.ensure_session()
        if session is None:
            return None
        result = get_command_bus().execute(session.session_id, name, params, origin="ui")
        if not result.ok:
            error = result.error
            if error is not None:
                title = PROTECTED_TITLE if error.code == ERROR_PROTECTED else "Ledger 电子表格"
                text = refusal_text(error, ribbon=self.is_ribbon_mode())
                QMessageBox.warning(self, safe_tr(title), text)
            return None
        self._refresh_after_cell_edit()
        self.set_modified(True)
        return result

    def run_cell_edit(
        self,
        mutate: Any,
        action: str = "edit",
        *,
        scope: str = "sheet",
        recalc: bool = True,
    ) -> Any:
        """Run ``mutate()`` as one undoable worksheet edit and recalculate formulas.

        ``scope`` is ``"sheet"`` when any cell may change, or ``"selection"``
        for edits limited to the selected cells (formatting): only those cells
        are copied for undo. ``mutate`` may return ``False`` when nothing changed.
        """
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is None or not hasattr(grid, "undoable_edit"):
            return mutate()
        with grid.undoable_edit(action, scope=scope):
            result = mutate()
            if result is not False and recalc:
                workbook = getattr(self.spreadsheet_view, "workbook", None)
                if workbook is not None and hasattr(workbook, "recalculate"):
                    workbook.recalculate()
        if result is False:
            return result
        self._refresh_after_cell_edit()
        self.set_modified(True)
        return result

    def _exec_cell_dialog(self, dlg: Any, action: str) -> bool:
        """Exec a dialog that edits cells itself; record one undo step when accepted."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        before = grid._snapshot_state() if grid is not None else None
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        if accepted and before is not None and before["sheet"] is self.spreadsheet_view.model:
            # Recalculate first so that undo also restores the cached values.
            workbook = getattr(self.spreadsheet_view, "workbook", None)
            if workbook is not None and hasattr(workbook, "recalculate"):
                workbook.recalculate()
            if grid._commit_undo(before, action):
                self.set_modified(True)
        self._refresh_after_cell_edit()
        return accepted

    def _selection_or_region(self) -> tuple[int, int, int, int]:
        """Selected range, or the current region around a single selected cell."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        sheet = getattr(self.spreadsheet_view, "model", None)
        if (r1, c1) == (r2, c2) and sheet is not None:
            return self._current_region(sheet, r1, c1)
        return r1, c1, r2, c2

    def _show_tool_error(self, title: str, exc: Exception) -> None:
        QMessageBox.warning(self, title, str(exc))

    def open_text_to_columns_wizard(self) -> None:
        """Open Excel 2003 classic Convert Text to Columns Wizard (文本分列向导)."""
        from atboffice.modules.spreadsheet.dialogs.text_to_columns_wizard import TextToColumnsWizard

        sheet = getattr(self.spreadsheet_view, "model", None)
        r1, c1, r2, _c2 = self._get_selected_cell_range()
        # Excel converts one column at a time.
        dlg = TextToColumnsWizard(sheet_model=sheet, selected_range=(r1, c1, r2, c1), parent=self)
        self._exec_cell_dialog(dlg, "text_to_columns")

    def open_subtotal_dialog(self) -> None:
        """Open Excel 2003 classic Subtotal Calculation (分类汇总) dialog."""
        from atboffice.modules.spreadsheet.dialogs.subtotal_dialog import SubtotalDialog
        from atboffice.modules.spreadsheet.tools import data_tools

        sheet = getattr(self.spreadsheet_view, "model", None)
        if sheet is None:
            return
        sel_range = self._selection_or_region()
        if sel_range[2] <= sel_range[0]:
            QMessageBox.information(
                self,
                safe_tr("分类汇总"),
                safe_tr("请选择包含标题行的数据列表，再执行分类汇总。"),
            )
            return
        dlg = SubtotalDialog(sheet_model=sheet, selected_range=sel_range, parent=self)
        dlg.subtotal_applied.connect(
            lambda cfg: self.run_cell_edit(
                lambda: data_tools.apply_subtotals(sheet, sel_range, cfg), "subtotal"
            )
        )
        dlg.subtotal_removed.connect(
            lambda: self.run_cell_edit(
                lambda: data_tools.remove_subtotals(sheet, sel_range), "subtotal_remove"
            )
        )
        dlg.exec()

    def open_consolidate_dialog(self) -> None:
        """Open Excel 2003 classic Consolidate (合并计算) dialog."""
        from atboffice.modules.spreadsheet.dialogs.consolidate_dialog import ConsolidateDialog
        from atboffice.modules.spreadsheet.tools import data_tools

        sheet = getattr(self.spreadsheet_view, "model", None)
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        dest = self.spreadsheet_view.selection.active_cell
        dlg = ConsolidateDialog(sheet_model=sheet, workbook_model=workbook, parent=self)

        def apply(cfg: dict) -> None:
            if not cfg.get("references"):
                QMessageBox.information(
                    self, safe_tr("合并计算"), safe_tr("请至少添加一个引用位置。")
                )
                return
            result = self.run_cell_edit(
                lambda: data_tools.consolidate(workbook, sheet, dest, cfg) or False,
                "consolidate",
            )
            if result is False:
                QMessageBox.warning(
                    self, safe_tr("合并计算"), safe_tr("引用位置无效，未能合并任何数据。")
                )

        dlg.consolidate_applied.connect(apply)
        dlg.exec()

    def open_scenario_manager(self) -> None:
        """Open Excel 2003 classic Scenario Manager (方案管理器) dialog."""
        from atboffice.modules.spreadsheet.dialogs.scenario_manager_dialog import (
            ScenarioManagerDialog,
        )

        sheet = getattr(self.spreadsheet_view, "model", None)
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        stored = sheet.extra.get("scenarios") if sheet is not None else None
        dlg = ScenarioManagerDialog(
            sheet_model=sheet,
            initial_scenarios=stored,
            parent=self,
            workbook_model=workbook,
        )
        if sheet is not None:

            def _store(items: list[Any]) -> None:
                sheet.extra["scenarios"] = list(items)
                sheet.dirty = True  # so a saved source sheet rewrites <scenarios>
                self.set_modified(True)

            dlg.scenarios_updated.connect(_store)
        created: list[Any] = []
        dlg.summary_created.connect(created.append)
        self._exec_cell_dialog(dlg, "scenario_show")
        if sheet is not None:
            sheet.extra["scenarios"] = list(dlg.scenarios)
        if created and workbook is not None:
            idx = workbook.sheet_index(created[0])
            if idx >= 0 and hasattr(self.spreadsheet_view, "set_active_sheet_index"):
                self.spreadsheet_view.set_active_sheet_index(idx)
            self.set_modified(True)

    def open_data_table_dialog(self) -> None:
        """Open Excel 2003 classic Data Table (模拟运算表) dialog."""
        from atboffice.modules.spreadsheet.dialogs.data_table_dialog import DataTableDialog

        sheet = getattr(self.spreadsheet_view, "model", None)
        sel_range = self._get_selected_cell_range()
        if sel_range[0] == sel_range[2] or sel_range[1] == sel_range[3]:
            QMessageBox.information(
                self,
                safe_tr("模拟运算表"),
                safe_tr("请先选定包含公式和输入值的单元格区域。"),
            )
            return
        dlg = DataTableDialog(
            sheet_model=sheet,
            selected_range=sel_range,
            parent=self,
            workbook_model=getattr(self.spreadsheet_view, "workbook", None),
        )
        self._exec_cell_dialog(dlg, "data_table")

    def open_protect_sheet_dialog(self) -> None:
        """Open Excel 2003 classic Protect/Unprotect Sheet dialog."""
        from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
            ProtectSheetDialog,
            UnprotectSheetDialog,
        )

        sheet = getattr(self.spreadsheet_view, "model", None)
        if sheet and getattr(sheet, "protection", None):
            dlg: Any = UnprotectSheetDialog(sheet_model=sheet, parent=self, apply_on_accept=False)
            name = "ledger.protect.unprotect_sheet"
        else:
            dlg = ProtectSheetDialog(sheet_model=sheet, parent=self, apply_on_accept=False)
            name = "ledger.protect.sheet"
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.run_ledger_command(name, dlg.command_params())

    def open_protect_workbook_dialog(self) -> None:
        """Open Excel 2003 classic Protect Workbook dialog."""
        from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
            ProtectWorkbookDialog,
            UnprotectWorkbookDialog,
            workbook_is_protected,
        )

        workbook = getattr(self.spreadsheet_view, "workbook", None)
        if workbook is not None and workbook_is_protected(workbook):
            dlg: Any = UnprotectWorkbookDialog(workbook, parent=self, apply_on_accept=False)
            name = "ledger.protect.unprotect_workbook"
        else:
            dlg = ProtectWorkbookDialog(workbook_model=workbook, parent=self, apply_on_accept=False)
            name = "ledger.protect.workbook"
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.run_ledger_command(name, dlg.command_params())

    def open_advanced_filter_dialog(self) -> None:
        """Open Excel 2003 classic Advanced Filter (高级筛选) dialog."""
        from atboffice.modules.spreadsheet.calc.references import abs_range_name
        from atboffice.modules.spreadsheet.dialogs.advanced_filter_dialog import (
            AdvancedFilterDialog,
        )
        from atboffice.modules.spreadsheet.tools import data_tools

        sheet = getattr(self.spreadsheet_view, "model", None)
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        r1, c1, r2, c2 = self._selection_or_region()
        list_range = abs_range_name({"r1": r1, "c1": c1, "r2": r2, "c2": c2})
        dlg = AdvancedFilterDialog(sheet_model=sheet, initial_list_range=list_range, parent=self)

        def apply(params: dict) -> None:
            try:
                self.run_cell_edit(
                    lambda: data_tools.advanced_filter(workbook, sheet, params),
                    "advanced_filter",
                )
            except ValueError as exc:
                self._show_tool_error(safe_tr("高级筛选"), exc)

        dlg.filter_applied.connect(apply)
        dlg.exec()

    def show_all_filtered_rows(self) -> None:
        """Data > Filter > Show All after an in-place advanced filter."""
        from atboffice.modules.spreadsheet.tools import data_tools

        sheet = getattr(self.spreadsheet_view, "model", None)
        if sheet is not None and data_tools.show_all_after_filter(sheet):
            self._refresh_after_cell_edit()
            self.set_modified(True)

    # The Total Row belongs to the sheet it was added to, not to the window.
    def _total_row_state(self) -> dict[str, Any]:
        return self.spreadsheet_view.model.extra.setdefault("total_row", {})

    @property
    def _total_row_active(self) -> bool:
        return bool(self.spreadsheet_view.model.extra.get("total_row", {}).get("active"))

    @_total_row_active.setter
    def _total_row_active(self, value: bool) -> None:
        self._total_row_state()["active"] = bool(value)

    @property
    def _total_row_r(self) -> int | None:
        return self.spreadsheet_view.model.extra.get("total_row", {}).get("r")

    @_total_row_r.setter
    def _total_row_r(self, value: int | None) -> None:
        self._total_row_state()["r"] = value

    @property
    def _total_row_cols(self) -> tuple[int, int]:
        cols = self.spreadsheet_view.model.extra.get("total_row", {}).get("cols", (0, 0))
        return (int(cols[0]), int(cols[1]))

    @_total_row_cols.setter
    def _total_row_cols(self, value: tuple[int, int]) -> None:
        self._total_row_state()["cols"] = tuple(value)

    def toggle_total_row(self) -> None:
        """Toggle table total calculation summary row."""
        model = self.spreadsheet_view.model
        grid = getattr(self.spreadsheet_view, "grid", None)

        if getattr(self, "_total_row_active", False):
            # Deactivate total row
            r_total = getattr(self, "_total_row_r", None)
            if r_total is not None:
                before_cells = {k: v.clone() for k, v in model.cells.items()}
                c1, c2 = getattr(self, "_total_row_cols", (0, 0))
                for c in range(c1, c2 + 1):
                    if (r_total, c) in model.cells:
                        del model.cells[(r_total, c)]
                after_cells = {k: v.clone() for k, v in model.cells.items()}
                if grid and hasattr(grid, "_record_entry"):
                    grid._record_entry(
                        {
                            "action": "total_row",
                            "before_cells": before_cells,
                            "after_cells": after_cells,
                            "before_merges": list(model.merges),
                            "after_merges": list(model.merges),
                            "before_sel": grid.selection.snapshot(),
                            "after_sel": grid.selection.snapshot(),
                            "active": False,
                        }
                    )
                    grid._recalculate_after(())  # the recorded cells
            self._total_row_active = False  # the row position stays for redo
            self.action_registry.set_checked("totalRow", False)
            if grid:
                grid._update_scrollbars()
                grid.viewport().update()
            self.set_modified(True)
            return

        # Determine target data range
        af = getattr(model, "auto_filter", None)
        if af is not None:
            r1, c1, r2, c2 = af.r1, af.c1, af.r2, af.c2
        else:
            pr = self.spreadsheet_view.selection.primary_range
            r1, c1, r2, c2 = pr.min_r, pr.min_c, pr.max_r, pr.max_c
            if r1 == r2 and c1 == c2:
                # Expand to bounding box of populated cells
                min_r, min_c, max_r, max_c = r1, c1, r2, c2
                has_data = False
                for (cr, cc), cell in model.cells.items():
                    if cell.value is not None and str(cell.value) != "":
                        min_r = min(min_r, cr)
                        max_r = max(max_r, cr)
                        min_c = min(min_c, cc)
                        max_c = max(max_c, cc)
                        has_data = True
                if not has_data:
                    self.action_registry.set_checked("totalRow", False)
                    return
                r1, c1, r2, c2 = min_r, min_c, max_r, max_c

        r_total = r2 + 1
        before_cells = {k: v.clone() for k, v in model.cells.items()}

        lbl_cell = CellData(
            value=safe_tr("汇总"),
            bold=True,
            border_top=BorderStyle(style="thin", color="#000000"),
            border_bottom=BorderStyle(style="double", color="#000000"),
        )
        model.set_cell(r_total, c1, lbl_cell)

        for c in range(c1 + 1, c2 + 1):
            has_num = False
            for r in range(r1, r2 + 1):
                val = model.get_cell_value(r, c)
                if isinstance(val, (int, float)):
                    has_num = True
                    break
            if has_num or c == c2:
                rng_str = f"{cell_name(r1, c)}:{cell_name(r2, c)}"
                total_val = 0.0
                for r in range(r1, r2 + 1):
                    v = model.get_cell_value(r, c)
                    if isinstance(v, (int, float)):
                        total_val += v
                tot_cell = CellData(
                    value=total_val,
                    formula=f"SUBTOTAL(109,{rng_str})",
                    bold=True,
                    border_top=BorderStyle(style="thin", color="#000000"),
                    border_bottom=BorderStyle(style="double", color="#000000"),
                )
                model.set_cell(r_total, c, tot_cell)
            else:
                empty_tot = CellData(
                    bold=True,
                    border_top=BorderStyle(style="thin", color="#000000"),
                    border_bottom=BorderStyle(style="double", color="#000000"),
                )
                model.set_cell(r_total, c, empty_tot)

        self._total_row_active = True
        self._total_row_r = r_total
        self._total_row_cols = (c1, c2)
        self.action_registry.set_checked("totalRow", True)

        if grid and hasattr(grid, "_record_entry"):
            grid._record_entry(
                {
                    "action": "total_row",
                    "before_cells": before_cells,
                    "after_cells": {k: v.clone() for k, v in model.cells.items()},
                    "before_merges": list(model.merges),
                    "after_merges": list(model.merges),
                    "before_sel": grid.selection.snapshot(),
                    "after_sel": grid.selection.snapshot(),
                    "active": True,
                    "r_total": r_total,
                    "cols": (c1, c2),
                }
            )
            grid._recalculate_after(())

        if grid:
            grid._update_scrollbars()
            grid.viewport().update()
        self.set_modified(True)

    def paste_special(self) -> None:
        """Launch Paste Special dialog and dispatch to spreadsheet view."""
        grid = getattr(getattr(self, "spreadsheet_view", None), "grid", None)
        if grid and hasattr(grid, "paste_special"):
            grid.paste_special()

    def open_function_wizard(self, default_fn: str | None = None) -> None:
        """Open formula function wizard dialog."""
        from atboffice.modules.spreadsheet.dialogs.function_wizard import (
            launch_function_wizard,
        )

        active_sheet = getattr(self.spreadsheet_view, "model", None)
        active_sel = getattr(self.spreadsheet_view, "selection", None)
        r, c = active_sel.active_cell if active_sel else (0, 0)
        launch_function_wizard(
            parent=self,
            workbook=getattr(self.spreadsheet_view, "workbook", None),
            sheet=active_sheet,
            active_r=r,
            active_c=c,
            editor_controller=getattr(self.spreadsheet_view, "editor_controller", None),
            default_fn=default_fn,
        )
