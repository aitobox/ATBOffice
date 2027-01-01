# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data commands of the spreadsheet grid: filters, sort, tables, pivots, charts, lists."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QPoint,
)
from PySide6.QtWidgets import (
    QMenu,
    QMessageBox,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.core.read_only import edits
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.models.sheet_model import CellData

if TYPE_CHECKING:
    pass


class GridDataMixin:
    """AutoFilter, sort, tables, PivotTables, charts and validation drop-downs."""

    # Total row functions Excel offers, by SUBTOTAL code (None clears the cell).
    TOTAL_FUNCTIONS: tuple[tuple[str, int | None], ...] = (
        ("无", None),
        ("平均值", 101),
        ("计数", 103),
        ("数值计数", 102),
        ("最大值", 104),
        ("最小值 (Min)", 105),
        ("求和", 109),
        ("标准偏差", 107),
        ("方差", 110),
    )

    def totals_row_table(self, r: int, c: int) -> Any | None:
        """The table whose shown total row holds cell (r, c), or None."""
        for tbl in getattr(self.model, "tables", None) or ():
            if getattr(tbl, "totals_row_count", 0) > 0 and r == tbl.r2 and tbl.c1 <= c <= tbl.c2:
                return tbl
        return None

    @edits()
    def _open_totals_dropdown(self, tbl: Any, ar: int, ac: int) -> None:
        """Excel's total row menu: put a SUBTOTAL of the column's data in the cell."""
        menu = self._totals_menu(tbl, ar, ac)
        if self._dv_dropdown_rect is not None:
            menu.exec(self._global_pos(self._dv_dropdown_rect.bottomLeft()))

    def _totals_menu(self, tbl: Any, ar: int, ac: int) -> QMenu:
        """The total functions for total row cell (ar, ac) of ``tbl``."""
        first = tbl.r1 + tbl.header_row_count
        last = tbl.r2 - 1
        menu = QMenu(self)
        for label, code in self.TOTAL_FUNCTIONS:
            action = menu.addAction(safe_tr(label))

            def on_triggered(checked: bool = False, code: int | None = code) -> None:
                formula = (
                    f"SUBTOTAL({code},{cell_name(first, ac)}:{cell_name(last, ac)})"
                    if code is not None and last >= first
                    else None
                )
                with self.undoable_edit("edit"):
                    cell = self.model.get_cell(ar, ac)
                    cell = cell.clone() if cell is not None else CellData()
                    cell.formula = formula
                    cell.value = None
                    self.model.set_cell(ar, ac, cell)
                    self._recalculate_workbook()
                if hasattr(self, "mark_dirty"):
                    self.mark_dirty()
                self.viewport().update()

            action.triggered.connect(on_triggered)
        return menu

    @edits()
    def _open_dv_dropdown(self) -> None:
        """Open the List Data Validation dropdown popup for the active cell, or the
        total row menu when the active cell sits in a table's total row."""
        ar, ac = self.selection.active_cell
        dv = self.model.get_validation_at(ar, ac)
        if dv is None or dv.type != "list":
            tbl = self.totals_row_table(ar, ac)
            if tbl is not None:
                self._open_totals_dropdown(tbl, ar, ac)
            return
        from atboffice.modules.spreadsheet.models.validation import get_list_items

        items = get_list_items(self.model, dv, ar, ac, self._resolve_workbook())
        if not items:
            return

        menu = QMenu(self)
        for item in items:
            action = menu.addAction(str(item))

            def on_triggered(checked: bool = False, val=item) -> None:
                if hasattr(self, "undoable_edit"):
                    with self.undoable_edit("edit"):
                        self.model.set_cell_value(ar, ac, val)
                        self._recalculate_after([(ar, ac)])
                else:
                    self.model.set_cell_value(ar, ac, val)
                if (
                    self.editor_controller is not None
                    and self.editor_controller.formula_bar is not None
                ):
                    self.editor_controller.formula_bar.set_text(str(val) if val is not None else "")
                if hasattr(self, "mark_dirty"):
                    self.mark_dirty()
                self.viewport().update()

            action.triggered.connect(on_triggered)

        if self._dv_dropdown_rect is not None:
            pt = self._global_pos(self._dv_dropdown_rect.bottomLeft())
            menu.exec(pt)

    def table_at(self, r: int, c: int) -> Any | None:
        """Check if cell (r, c) is part of a list/table."""
        for t in getattr(self.model, "tables", []):
            if isinstance(t, dict):
                r1, c1 = t.get("r1", 0), t.get("c1", 0)
                r2, c2 = t.get("r2", 0), t.get("c2", 0)
            elif all(hasattr(t, k) for k in ("r1", "c1", "r2", "c2")):
                r1, c1, r2, c2 = t.r1, t.c1, t.r2, t.c2
            else:
                continue
            if r1 <= r <= r2 and c1 <= c <= c2:
                return t

        af = getattr(self.model, "auto_filter", None)
        if af is not None:
            r1, c1 = getattr(af, "r1", 0), getattr(af, "c1", 0)
            r2, c2 = getattr(af, "r2", 0), getattr(af, "c2", 0)
            if r1 <= r <= r2 and c1 <= c <= c2:
                return af

        win = editor_window(self)
        if getattr(win, "_total_row_active", False):
            total_r = getattr(win, "_total_row_r", None)
            c1, c2 = getattr(win, "_total_row_cols", (0, 0))
            if total_r is not None and r <= total_r and c1 <= c <= c2:
                return {"r1": 0, "c1": c1, "r2": total_r, "c2": c2}

        return None

    def create_list(self) -> None:
        """Insert > Table: make the selection, or the data round the cell, a table."""
        from atboffice.modules.spreadsheet.tools import tables

        if self.guard_protect(cell_edit=self.model.is_chartsheet):
            return
        pr = self.selection.primary_range
        rect = (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
        if self.model.table_at(pr.min_r, pr.min_c) is not None:
            return
        try:
            self.structural_edit(
                "create_list",
                lambda wb: tables.format_range(wb, self.model, rect) is not None,
            )
        except tables.TableOverlapError:
            QMessageBox.warning(
                self, safe_tr("表格"), safe_tr("表格不能与其他表格或合并单元格重叠。")
            )

    @edits()
    def toggle_total_row(self, target_table: dict | None = None) -> None:
        """Toggle total row on the active table/list."""
        win = editor_window(self)
        if win is not self and hasattr(win, "toggle_total_row"):
            win.toggle_total_row()
        active_pos = self.selection.active_cell
        tbl = target_table or (self.table_at(*active_pos) if hasattr(self, "table_at") else None)
        if isinstance(tbl, dict):
            tbl["totalRow"] = not tbl.get("totalRow", False)
        elif tbl is not None and hasattr(tbl, "totals_row_count"):
            tbl.totals_row_count = 0 if tbl.totals_row_count else 1
        self.mark_dirty()
        self.viewport().update()

    @edits()
    def convert_table_to_range(self, target_table: Any | None = None) -> None:
        """Convert list/table back to normal range (and drop the list's AutoFilter)."""
        win = editor_window(self)
        if win is not self and hasattr(win, "convert_table_to_range"):
            win.convert_table_to_range()

        def bounds(t: Any) -> tuple[int, int, int, int]:
            if isinstance(t, dict):
                return (t.get("r1", 0), t.get("c1", 0), t.get("r2", 0), t.get("c2", 0))
            return (t.r1, t.c1, t.r2, t.c2)

        removed: list[tuple[int, int, int, int]] = []
        if hasattr(self.model, "tables"):
            if target_table is not None and target_table in self.model.tables:
                self.model.tables.remove(target_table)
                removed.append(bounds(target_table))
            else:
                pr = self.selection.primary_range
                keep = []
                for t in self.model.tables:
                    r1, c1, r2, c2 = bounds(t)
                    if r1 <= pr.min_r and r2 >= pr.max_r and c1 <= pr.min_c and c2 >= pr.max_c:
                        removed.append((r1, c1, r2, c2))
                    else:
                        keep.append(t)
                self.model.tables = keep
        af = getattr(self.model, "auto_filter", None)
        if af is not None and (af.r1, af.c1, af.r2, af.c2) in removed:
            self.model.auto_filter = None
        self.mark_dirty()
        self.viewport().update()

    def _resolve_workbook(self) -> Any | None:
        """Resolve owning WorkbookModel from self, parent SpreadsheetView, or window."""
        wb = getattr(self, "workbook", None)
        if wb is not None:
            return wb
        parent = self.parent()
        if parent is not None and getattr(parent, "workbook", None) is not None:
            return parent.workbook
        win = editor_window(self)
        if win is not self and getattr(win, "workbook", None) is not None:
            return win.workbook
        return None

    def pivot_table_at(self, r: int, c: int) -> Any | None:
        """Return the PivotReport (or OOXML PivotTable) containing cell (r, c), or None."""
        for report in getattr(self.model, "pivot_reports", []):
            if hasattr(report, "contains_cell") and report.contains_cell(r, c):
                return report

        wb = self._resolve_workbook()
        if wb is not None:
            pivots = getattr(wb, "extra", {}).get("pivots")
            sheet_name = getattr(self.model, "name", "")
            if pivots is not None:
                for tbl in getattr(pivots, "tables", []):
                    if (
                        not getattr(tbl, "drop", None)
                        and getattr(tbl, "sheet_name", "").lower() == sheet_name.lower()
                        and getattr(tbl, "location_ref", None) is not None
                    ):
                        r1, c1, r2, c2 = tbl.location_ref
                        if r1 <= r <= r2 and c1 <= c <= c2:
                            return tbl
        return None

    @edits(False)
    def refresh_pivot_table(self, target_pivot: Any | None = None) -> bool:
        """Recalculate and refresh the active or specified PivotTable."""
        pvt = target_pivot or self.pivot_table_at(*self.selection.active_cell)
        if pvt is None:
            return False

        wb = self._resolve_workbook()
        from atboffice.modules.spreadsheet.calc.pivots import (
            PivotReport,
            refresh_pivot_report,
        )

        if isinstance(pvt, PivotReport):
            if wb is None:
                return False
            ok = refresh_pivot_report(wb, pvt)
            if ok:
                from atboffice.modules.spreadsheet.tools.chart_builder import sync_pivot_charts

                self._recalculate_after(())  # formulas reading the report
                sync_pivot_charts(wb, pvt)
                self.last_status_message = safe_tr("数据透视表数据已刷新。")
                self.mark_dirty()
                self.viewport().update()
                if getattr(self, "object_layer", None) is not None:
                    self.object_layer.update()
                self.pivot_refresh_requested.emit(pvt)
                win = editor_window(self)
                if win is not self and hasattr(win, "statusBar"):
                    win.statusBar().showMessage(self.last_status_message, 3000)
            return ok

        # OOXML preserved PivotTable fallback
        if wb is not None:
            pivots = getattr(wb, "extra", {}).get("pivots")
            if pivots is not None and hasattr(pivots, "find_cache"):
                cache = pivots.find_cache(getattr(pvt, "cache_id", -1))
                if cache is not None:
                    cache.refresh = False
            self.last_status_message = safe_tr("已标记刷新数据透视表缓存。")
            self.mark_dirty()
            self.viewport().update()
            self.pivot_refresh_requested.emit(pvt)
            return True
        return False

    def show_pivot_field_list(self, target_pivot: Any | None = None) -> None:
        """Request displaying the PivotTable Field List task pane for target_pivot."""
        pvt = target_pivot or self.pivot_table_at(*self.selection.active_cell)
        self.pivot_field_list_requested.emit(pvt)
        win = editor_window(self)
        if win is not self and hasattr(win, "open_pivot_fields_pane"):
            win.open_pivot_fields_pane(pvt)

    def open_pivot_wizard_for(self, target_pivot: Any | None = None) -> None:
        """Open PivotTable Wizard dialog for the sheet or active pivot."""
        win = editor_window(self)
        if win is not self and hasattr(win, "open_pivot_wizard"):
            win.open_pivot_wizard()

    def insert_pivot_chart_for(self, target_pivot: Any | None = None) -> None:
        """Insert a linked PivotChart for the active or specified PivotTable."""
        pvt = target_pivot or self.pivot_table_at(*self.selection.active_cell)
        win = editor_window(self)
        if win is not self and hasattr(win, "insert_pivot_chart"):
            win.insert_pivot_chart(target_pivot=pvt)

    @edits()
    def _apply_pivot_field_filter(
        self,
        report: Any,
        col_idx: int,
        selected_values: set[str] | None,
    ) -> None:
        """Apply filter criteria on a PivotReport field and refresh in place."""
        layout = getattr(report, "layout", None)
        if layout is None:
            return
        for f_list in (layout.filters, layout.rows, layout.columns):
            for fs in f_list:
                if fs.col_idx == col_idx:
                    fs.selected_values = (
                        set(selected_values) if selected_values is not None else None
                    )
        self.refresh_pivot_table(report)

    @edits()
    def _open_pivot_filter_dropdown(self, r: int, c: int) -> None:
        """Show filter selection popup menu for a PivotTable dropdown button cell."""
        report = self.pivot_table_at(r, c)
        if report is None:
            return
        entry = report.meta.filter_dropdown_cells.get((r, c))
        if not entry:
            return
        _zone_type, col_idx = entry
        wb = self._resolve_workbook()
        if wb is None:
            return

        from atboffice.modules.spreadsheet.calc.pivots import get_unique_field_values

        unique_vals = get_unique_field_values(
            wb,
            report.layout.source_sheet,
            report.layout.source_range,
            col_idx,
        )

        # Find current selection state
        cur_sel: set[str] | None = None
        for f_list in (report.layout.filters, report.layout.rows, report.layout.columns):
            for fs in f_list:
                if fs.col_idx == col_idx:
                    cur_sel = fs.selected_values
                    break

        menu = QMenu(self)
        act_all = menu.addAction(safe_tr("(全部)"))
        act_all.setCheckable(True)
        act_all.setChecked(cur_sel is None)
        act_all.triggered.connect(lambda: self._apply_pivot_field_filter(report, col_idx, None))
        menu.addSeparator()

        for val in unique_vals:
            act = menu.addAction(val)
            act.setCheckable(True)
            act.setChecked(cur_sel is not None and val in cur_sel)
            act.triggered.connect(
                lambda _checked=False, v=val: self._apply_pivot_field_filter(report, col_idx, {v})
            )

        c_rect = self.cell_rect(r, c)
        pt = self._global_pos(c_rect.bottomLeft())
        menu.exec(pt)

    def open_chart_type_dialog(self, obj: Any) -> None:
        """Chart Type for an existing chart: edited in place by the object layer."""
        if self.object_layer is not None:
            self.object_layer.open_chart_type_dialog(obj)

    def open_chart_source_dialog(self, obj: Any) -> None:
        if self.object_layer is not None:
            self.object_layer.open_chart_source_dialog(obj)

    def open_chart_options_dialog(self, obj: Any) -> None:
        """Chart Options for an existing chart: edited in place by the object layer."""
        if self.object_layer is not None:
            self.object_layer.open_chart_options_dialog(obj)

    def edit_object_text(self, obj: Any) -> None:
        """Begin editing text inside shape/textbox."""
        if self.object_layer is not None and hasattr(self.object_layer, "start_text_editing"):
            self.object_layer.start_text_editing(obj)

    @edits()
    def pick_list(self) -> None:
        """Show dropdown validation or distinct column items for active cell."""
        if self._dv_dropdown_rect is not None:
            self._open_dv_dropdown()
            return

        ar, ac = self.selection.active_cell
        distinct_vals: list[str] = []
        seen: set[str] = set()
        for r in range(max(0, ar - 100), min(self.selection.max_rows, ar + 100)):
            if r == ar:
                continue
            v = self.model.get_cell_value(r, ac)
            if v is not None and str(v).strip() and str(v) not in seen:
                seen.add(str(v))
                distinct_vals.append(str(v))
        distinct_vals.sort()
        if distinct_vals:
            menu = QMenu(self)
            for item in distinct_vals:

                def on_sel(val=item) -> None:
                    with self.undoable_edit("edit"):
                        self.model.set_cell_value(ar, ac, val)
                        self._recalculate_after([(ar, ac)])
                    self.viewport().update()

                menu.addAction(item, on_sel)
            rect = self.cell_rect(ar, ac)
            menu.exec(self._global_pos(rect.bottomLeft()))

    def add_watch(self, r: int, c: int) -> None:
        """Context menu > Add Watch: open the Watch Window with this cell in it."""
        win = editor_window(self)
        if not hasattr(win, "watch_window"):
            return
        win.watch_window()
        dlg = getattr(win, "_watch_window", None)
        if dlg is not None:
            dlg.add_watch(self.model.name, r, c)
            dlg.refresh_watches()

    def _update_filter_status(self, af: Any) -> None:
        """Calculate visible vs total records and show in status bar."""
        if not af or not getattr(af, "cols", None):
            msg = ""
        else:
            has_active = any(crit.has_criteria() for crit in af.cols.values())
            if not has_active:
                msg = ""
            else:
                total = max(0, af.r2 - af.r1)
                vis = sum(
                    1
                    for r in range(af.r1 + 1, af.r2 + 1)
                    if r not in self.model.geometry.hidden_rows
                )
                msg = f"{vis} of {total} records found"

        self.last_status_message = msg
        win = editor_window(self)
        if hasattr(win, "statusBar") and win.statusBar():
            if msg:
                win.statusBar().showMessage(msg, 5000)
            else:
                win.statusBar().clearMessage()

    @edits()
    def _apply_column_filter(self, af: Any, col: int, crit: Any) -> None:
        """Apply column filter criteria, record undo snapshot, and update status bar."""
        from atboffice.modules.spreadsheet.models.filter_model import (
            ColumnFilter,
            apply_auto_filter,
        )

        before_cols = {
            c: ColumnFilter(**(vars(cf) if hasattr(cf, "__dict__") else cf))
            if isinstance(cf, ColumnFilter)
            else cf
            for c, cf in af.cols.items()
        }

        col_offset = col - af.c1
        af.cols[col_offset] = crit
        apply_auto_filter(self.model, af)

        after_cols = {
            c: ColumnFilter(**(vars(cf) if hasattr(cf, "__dict__") else cf))
            if isinstance(cf, ColumnFilter)
            else cf
            for c, cf in af.cols.items()
        }

        self._record_entry(
            {
                "action": "filter",
                "af": af,
                "col": col,
                "before_cols": before_cols,
                "after_cols": after_cols,
            }
        )

        self._update_filter_status(af)
        self._update_scrollbars()
        self.viewport().update()

    @edits()
    def _clear_column_filter(self, af: Any, col: int) -> None:
        """Clear filter for a column, record undo snapshot, and update status bar."""
        from atboffice.modules.spreadsheet.models.filter_model import (
            ColumnFilter,
            clear_auto_filter,
        )

        before_cols = {
            c: ColumnFilter(**(vars(cf) if hasattr(cf, "__dict__") else cf))
            if isinstance(cf, ColumnFilter)
            else cf
            for c, cf in af.cols.items()
        }

        col_offset = col - af.c1
        clear_auto_filter(self.model, af, col_offset)

        after_cols = {
            c: ColumnFilter(**(vars(cf) if hasattr(cf, "__dict__") else cf))
            if isinstance(cf, ColumnFilter)
            else cf
            for c, cf in af.cols.items()
        }

        self._record_entry(
            {
                "action": "filter",
                "af": af,
                "col": col,
                "before_cols": before_cols,
                "after_cols": after_cols,
            }
        )

        self._update_filter_status(af)
        self._update_scrollbars()
        self.viewport().update()

    def filter_at(self, row: int | None, col: int) -> Any:
        """The AutoFilter whose arrow is at (row, col): the sheet's or a table's."""
        af = getattr(self.model, "auto_filter", None)
        if af is not None and af.c1 <= col <= af.c2 and row in (None, af.r1):
            return af
        from atboffice.modules.spreadsheet.models.filter_model import AutoFilter

        for tbl in getattr(self.model, "tables", None) or ():
            if tbl.has_auto_filter and tbl.r1 == row and tbl.c1 <= col <= tbl.c2:
                t_af = getattr(tbl, "auto_filter", None)
                if t_af is None:
                    t_af = AutoFilter(tbl.r1, tbl.c1, tbl.r2, tbl.c2)
                    tbl.auto_filter = t_af  # type: ignore[attr-defined]
                return t_af
        return None

    @edits()
    def _open_filter_dropdown(self, col: int, row: int | None = None) -> None:
        """Open the AutoFilter dropdown popup for the specified column."""
        af = self.filter_at(row, col)
        if af is None or not hasattr(af, "r1") or not hasattr(af, "c1") or not hasattr(af, "c2"):
            return
        from atboffice.modules.spreadsheet.views.filter_dropdown import (
            FilterDropdownPopup,
        )

        dropdown = FilterDropdownPopup(self.model, af, col, self.viewport())

        def on_sort(desc: bool) -> None:
            self.sort_range(af.r1, af.c1, af.r2, af.c2, [(col, desc)], has_header=True)

        dropdown.filter_applied.connect(lambda crit: self._apply_column_filter(af, col, crit))
        dropdown.filter_cleared.connect(lambda: self._clear_column_filter(af, col))
        dropdown.sort_requested.connect(on_sort)

        # Position popup directly under the cell
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        col_x = self.row_header_width + self.geometry_mapper.col_pos(col) - scroll_x
        row_y = self.col_header_height + self.geometry_mapper.row_pos(af.r1) - scroll_y
        row_h = self.geometry_mapper.row_size(af.r1)
        global_pos = self._global_pos(QPoint(col_x, row_y + row_h))
        dropdown.move(global_pos)
        dropdown.show()

    def _filter_over(self, r: int, c: int) -> Any:
        """The AutoFilter (the sheet's or a table's) whose range holds cell (r, c)."""
        sheet_af = getattr(self.model, "auto_filter", None)
        for af in (sheet_af, getattr(self.table_at(r, c), "auto_filter", None)):
            if hasattr(af, "r1") and af.r1 <= r <= af.r2 and af.c1 <= c <= af.c2:
                return af
        return None

    def has_filter_criteria(self, r: int, c: int) -> bool:
        """Whether the column of cell (r, c) is filtered."""
        af = self._filter_over(r, c)
        crit = af.cols.get(c - af.c1) if af is not None else None
        return crit is not None and crit.has_criteria()

    def can_filter_by_cell_value(self, r: int, c: int) -> bool:
        """Whether cell (r, c) is a data cell AutoFilter can filter by."""
        af = self._filter_over(r, c)
        if af is not None:
            return bool(r > af.r1)
        if getattr(self.model, "auto_filter", None) is not None:
            return False  # one AutoFilter per sheet, and it is elsewhere
        r1, c1, r2, c2 = self.model.current_region(r, c)
        return bool(r1 < r <= r2 and c1 <= c <= c2)

    def filter_by_cell_value(self, r: int, c: int) -> bool:
        """Filter > Filter by Selected Cell's Value, turning AutoFilter on when needed."""
        from atboffice.modules.spreadsheet.models.filter_model import ColumnFilter

        if not self.can_filter_by_cell_value(r, c) or self.guard_protect("autoFilter"):
            return False
        with self.history.macro(safe_tr("筛选")):
            af = self._filter_over(r, c)
            if af is None:
                from atboffice.modules.spreadsheet.models.filter_model import AutoFilter

                before = self.capture_structure(cells=False)
                af = AutoFilter(*self.model.current_region(r, c))
                self.model.auto_filter = af
                self.commit_structure("auto_filter", before)
            text = self.model.get_formatted_text(r, c)
            crit = ColumnFilter(values={text}) if text else ColumnFilter(blank=True)
            self._apply_column_filter(af, c, crit)
        self.mark_dirty()
        return True

    def clear_filter_at(self, r: int, c: int) -> None:
        """Filter > Clear Filter for the column of cell (r, c)."""
        af = self._filter_over(r, c)
        if af is not None and not self.guard_protect("autoFilter"):
            self._clear_column_filter(af, c)
            self.mark_dirty()

    @edits()
    def toggle_auto_filter(self) -> None:
        """Toggle AutoFilter on current selection or surrounding data range."""
        from atboffice.modules.spreadsheet.models.filter_model import (
            AutoFilter,
            clear_auto_filter,
        )

        if getattr(self.model, "auto_filter", None) is not None:
            af = self.model.auto_filter
            if hasattr(af, "r1"):
                clear_auto_filter(self.model, af)
            self.model.auto_filter = None
            self.last_status_message = ""
            win = editor_window(self)
            if hasattr(win, "statusBar") and win.statusBar():
                win.statusBar().clearMessage()
            self._update_scrollbars()
            self.viewport().update()
            return

        # Determine range from current selection
        pr = self.selection.primary_range
        r1, c1, r2, c2 = pr.min_r, pr.min_c, pr.max_r, pr.max_c
        if r1 == r2 and c1 == c2:
            r1, c1, r2, c2 = self.model.current_region(r1, c1)

        af = AutoFilter(r1=r1, c1=c1, r2=r2, c2=c2)
        self.model.auto_filter = af
        self.viewport().update()

    def sort_range(
        self,
        r1: int,
        c1: int,
        r2: int,
        c2: int,
        keys: list[tuple[int, bool]],
        has_header: bool = True,
        case_sensitive: bool = False,
        *,
        left_to_right: bool = False,
        custom_order: list[str] | None = None,
    ) -> bool:
        """Sort rows (or columns) as one undo step: protection checked, formulas recalculated."""
        from atboffice.modules.spreadsheet.models.filter_model import (
            SortMergeError,
            sort_sheet_columns,
            sort_sheet_range,
        )

        if self.guard_protect("sort"):
            return False
        sort = sort_sheet_columns if left_to_right else sort_sheet_range
        try:
            with self.undoable_edit("sort"):
                sort(self.model, r1, c1, r2, c2, keys, has_header, case_sensitive, custom_order)
                self._recalculate_workbook()
        except SortMergeError:
            QMessageBox.warning(
                self, safe_tr("排序"), safe_tr("此操作要求合并单元格都具有相同大小。")
            )
            return False
        self.mark_dirty()
        self.viewport().update()
        return True

    @edits()
    def open_sort_dialog(self) -> None:
        """Open SortDialog for current selection or surrounding data range."""
        pr = self.selection.primary_range
        r1, c1, r2, c2 = pr.min_r, pr.min_c, pr.max_r, pr.max_c
        if r1 == r2 and c1 == c2:
            r1, c1, r2, c2 = self.model.current_region(r1, c1)

        try:
            from atboffice.modules.spreadsheet.dialogs.sort_dialog import SortDialog
        except ImportError as exc:
            log_unavailable(exc)
            return

        dlg = SortDialog(self.model, r1, c1, r2, c2, self)
        if dlg.exec() == SortDialog.DialogCode.Accepted:
            keys = dlg.get_sort_keys()
            if keys:
                self.sort_range(
                    r1,
                    c1,
                    r2,
                    c2,
                    keys,
                    has_header=dlg.has_header(),
                    case_sensitive=dlg.is_case_sensitive(),
                    left_to_right=dlg.is_left_to_right(),
                    custom_order=dlg.custom_order(),
                )
