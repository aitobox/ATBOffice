# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger window: formula auditing, comments, validation, Watch Window and task panes."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QMessageBox

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.errors import is_error
from atboffice.modules.spreadsheet.calc.references import cell_name


class LedgerAuditingMixin:
    """Formula auditing, comments, data validation, the Watch Window and task panes."""

    def check_circular_references(self) -> None:
        """Warn once about a new circular reference and show it in the status bar (L39)."""
        from atboffice.modules.spreadsheet.calc.references import cell_name, quote_sheet

        wb = self.spreadsheet_view.workbook
        cells = wb.circular_cells
        ref = None
        if cells:
            sheet, r, c = cells[0]
            ref = cell_name(r, c)
            if sheet != self.spreadsheet_view.model.name:
                ref = f"{quote_sheet(sheet)}!{ref}"
        status = getattr(self, "status_bar", None)
        if status is not None and hasattr(status, "set_circular"):
            status.set_circular(ref)
        key = tuple(cells)
        if cells and key != getattr(self, "_warned_cycles", ()):
            QMessageBox.warning(
                self,
                safe_tr("循环引用警告"),
                safe_tr(
                    "一个或多个公式包含循环引用，可能无法正确计算。"
                    "循环引用是指公式直接或间接引用了自身的值。"
                ),
            )
        self._warned_cycles = key

    def trace_error(self) -> None:
        """Check worksheet for formula calculation errors and trace error source."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        cell = sheet.get_cell(r, c)
        # A real error value only: typed text such as "#hashtag" is not an error (L41).
        is_cell_err = (
            cell is not None and not cell.quote_prefix and is_error(cell.get_display_value())
        )

        if not is_cell_err:
            QMessageBox.information(
                self,
                safe_tr("错误检查"),
                safe_tr("活动单元格不包含错误值。"),
            )
            return

        from atboffice.modules.spreadsheet.calc.audit_tracer import AuditTracer

        workbook = getattr(self.spreadsheet_view, "workbook", None)
        arrows = AuditTracer.trace_error(workbook, sheet.name, r, c)
        if not arrows:
            QMessageBox.information(
                self,
                safe_tr("错误检查"),
                safe_tr("未找到导致该错误的单元格引用。"),
            )
            return

        # The new trace replaces earlier error arrows instead of piling up.
        existing = [
            a for a in getattr(sheet, "audit_arrows", []) if not getattr(a, "is_error", False)
        ]
        sheet.audit_arrows = existing + arrows
        self.spreadsheet_view.grid.viewport().update()
        self.statusBar().showMessage(safe_tr("已追踪公式错误源。"), 3000)

    def trace_precedents(self) -> None:
        """Trace precedent cells for the active formula."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        cell = sheet.get_cell(r, c)
        if cell is None or not cell.formula:
            QMessageBox.information(
                self,
                safe_tr("追踪前驱"),
                safe_tr("活动单元格不包含引用其他单元格的有效公式。"),
            )
            return

        from atboffice.modules.spreadsheet.calc.audit_tracer import AuditTracer

        workbook = getattr(self.spreadsheet_view, "workbook", None)
        arrows = AuditTracer.trace_precedents(workbook, sheet.name, r, c)
        if not arrows:
            QMessageBox.information(
                self,
                safe_tr("追踪前驱"),
                safe_tr("活动单元格公式不包含任何单元格或区域引用。"),
            )
            return

        existing = getattr(sheet, "audit_arrows", [])
        sheet.audit_arrows = existing + arrows
        self.spreadsheet_view.grid.viewport().update()
        self.statusBar().showMessage(safe_tr("已追踪公式前驱引用箭头。"), 3000)

    def trace_dependents(self) -> None:
        """Trace dependent cells referencing the active cell."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        workbook = getattr(self.spreadsheet_view, "workbook", None)

        from atboffice.modules.spreadsheet.calc.audit_tracer import AuditTracer

        arrows = AuditTracer.trace_dependents(workbook, sheet.name, r, c)
        if not arrows:
            QMessageBox.information(
                self,
                safe_tr("追踪从属"),
                safe_tr("未找到引用当前单元格的公式。"),
            )
            return

        existing = getattr(sheet, "audit_arrows", [])
        sheet.audit_arrows = existing + arrows
        self.spreadsheet_view.grid.viewport().update()
        self.statusBar().showMessage(safe_tr("已追踪公式从属引用箭头。"), 3000)

    def remove_arrows(self) -> None:
        """Remove all audit tracer arrows from worksheet."""
        sheet = self.spreadsheet_view.model
        sheet.audit_arrows = []
        self.spreadsheet_view.grid.viewport().update()
        self.statusBar().showMessage(safe_tr("已移去所有公式审核箭头。"), 3000)

    def _record_comment_edit(self, label: str, mutate: Any) -> Any:
        """Apply a sheet comment mutation and record an UndoService snapshot step."""
        import copy as _copy

        sheet = self.spreadsheet_view.model
        svc = self.undo_service() if hasattr(self, "undo_service") else None
        if svc is None or not svc.is_recording:
            res = mutate()
            self.spreadsheet_view.grid.viewport().update()
            return res

        before_comments = _copy.deepcopy(sheet.comments)
        with svc.paused():
            res = mutate()
        after_comments = _copy.deepcopy(sheet.comments)

        def _restore_comments(snap: dict[Any, Any]) -> None:
            sheet.comments = _copy.deepcopy(snap)
            self.spreadsheet_view.grid.viewport().update()

        if after_comments != before_comments:
            svc.record(
                safe_tr(label),
                lambda s=before_comments: _restore_comments(s),
                lambda s=after_comments: _restore_comments(s),
            )
            self.set_modified(True)
        self.spreadsheet_view.grid.viewport().update()
        return res

    def insert_comment(self) -> None:
        """Insert or edit comment for the active cell."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        cm = sheet.get_comment(r, c)
        from atboffice.modules.spreadsheet.calc.references import cell_name

        cell_ref = cell_name(r, c)
        from atboffice.modules.spreadsheet.dialogs.comment_dialog import (
            CommentDialog,
        )

        existing_text = cm.text if cm else ""
        author = cm.author if (cm and cm.author) else self.ledger_user_name()

        dlg = CommentDialog(
            existing_text=existing_text,
            author=author,
            cell_ref=cell_ref,
            parent=self,
        )
        if dlg.exec():
            new_text = dlg.get_text()
            new_author = dlg.get_author()

            def _apply_comment() -> None:
                if new_text:
                    sheet.set_comment(
                        r,
                        c,
                        text=new_text,
                        author=new_author,
                        visible=cm.visible if cm else False,
                    )
                else:
                    sheet.delete_comment(r, c)

            label = "编辑批注" if cm is not None else "插入批注"
            self._record_comment_edit(label, _apply_comment)

    def show_hide_comment(self) -> None:
        """Toggle visibility of comment for the active cell."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        cm = sheet.get_comment(r, c)
        if cm:

            def _toggle() -> None:
                cm.visible = not cm.visible

            self._record_comment_edit("显示/隐藏批注", _toggle)
        else:
            self.statusBar().showMessage(safe_tr("当前单元格没有批注。"), 3000)

    def delete_comment(self) -> None:
        """Delete comment on the active cell."""
        sheet = self.spreadsheet_view.model
        r, c = self.spreadsheet_view.selection.active_cell
        if sheet.get_comment(r, c) is None:
            self.statusBar().showMessage(safe_tr("当前单元格没有批注。"), 3000)
            return
        result = self.run_ledger_command(
            "ledger.comment.delete", {"sheet": sheet.name, "range": cell_name(r, c)}
        )
        if result is not None and result.data.get("deleted"):
            self.statusBar().showMessage(safe_tr("已删除单元格批注。"), 3000)
        else:
            self.statusBar().showMessage(safe_tr("当前单元格没有批注。"), 3000)

    def toggle_show_all_comments(self) -> None:
        """Toggle visibility of all worksheet comments."""
        sheet = self.spreadsheet_view.model
        sheet.show_all_comments = not getattr(sheet, "show_all_comments", False)
        self.spreadsheet_view.grid.viewport().update()
        msg = (
            safe_tr("已显示所有批注。") if sheet.show_all_comments else safe_tr("已隐藏所有批注。")
        )
        self.statusBar().showMessage(msg, 3000)

    def data_validation(self) -> None:
        """Open data validation rule configuration dialog."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        ar, ac = sel.active_cell
        existing_dv = sheet.get_validation_at(ar, ac)
        pr = sel.primary_range
        from atboffice.modules.spreadsheet.calc.references import cell_name

        if pr.min_r == pr.max_r and pr.min_c == pr.max_c:
            sqref = cell_name(pr.min_r, pr.min_c)
        else:
            sqref = f"{cell_name(pr.min_r, pr.min_c)}:{cell_name(pr.max_r, pr.max_c)}"
        ranges = [(rg.min_r, rg.min_c, rg.max_r, rg.max_c) for rg in sel.ranges]

        from atboffice.modules.spreadsheet.dialogs.data_validation_dialog import (
            DataValidationDialog,
        )

        dlg = DataValidationDialog(
            existing_dv=existing_dv,
            sqref=sqref,
            ranges=ranges,
            parent=self,
        )
        if dlg.exec():
            from atboffice.modules.spreadsheet.models.validation import set_rule

            dv = dlg.get_data_validation()
            self.run_cell_edit(lambda: set_rule(sheet, ranges, dv), "data_validation")
            self.spreadsheet_view.grid.viewport().update()

    def circle_invalid(self) -> None:
        """Circle invalid data in worksheet according to validation rules."""
        sheet = self.spreadsheet_view.model
        if not sheet.data_validations:
            self.statusBar().showMessage(safe_tr("当前工作表没有数据有效性规则。"), 3000)
            return

        from atboffice.modules.spreadsheet.models.validation import (
            validate_cell_value,
        )

        invalid_cells: list[tuple[int, int]] = []
        more = False
        workbook = getattr(self.spreadsheet_view, "workbook", None)

        # Only stored cells inside a rule are checked (a whole-column rule does not
        # expand to a million cells), in row order, with the workbook for list rules
        # that point at other sheets (L40).
        rects = [rect for dv in sheet.data_validations for rect in dv.ranges]
        checked_cells = sorted(
            (r, c)
            for (r, c) in sheet.cells
            if any(r1 <= r <= r2 and c1 <= c <= c2 for r1, c1, r2, c2 in rects)
        )

        for r, c in checked_cells:
            val = sheet.get_cell_value(r, c)
            if val is None or val == "":
                continue
            is_valid, _ = validate_cell_value(sheet, r, c, val, workbook)
            if not is_valid:
                if len(invalid_cells) < 255:
                    invalid_cells.append((r, c))
                else:
                    more = True
                    break

        sheet.invalid_circles = invalid_cells
        self.spreadsheet_view.grid.viewport().update()

        if more:
            QMessageBox.warning(
                self,
                safe_tr("数据有效性"),
                safe_tr("此工作表包含超过 255 个无效单元格，仅圈释前 255 个。"),
            )
        elif not invalid_cells:
            self.statusBar().showMessage(safe_tr("当前工作表中没有无效数据。"), 3000)
        else:
            self.statusBar().showMessage(
                safe_tr("已圈释 {count} 个无效数据单元格。").format(count=len(invalid_cells)),
                3000,
            )

    def clear_circles(self) -> None:
        """Clear all invalid data validation circles."""
        sheet = self.spreadsheet_view.model
        sheet.invalid_circles = []
        self.spreadsheet_view.grid.viewport().update()
        self.statusBar().showMessage(safe_tr("已清除所有无效数据圈释。"), 3000)

    def watch_window(self) -> None:
        """Open or activate watch window for inspecting formula values."""
        current = getattr(self.spreadsheet_view, "workbook", None)
        if self._watch_window is not None and self._watch_window.workbook is not current:
            # Another document is loaded in this window: watch the new workbook.
            self._watch_window.workbook = current
            if getattr(self, "current_file_path", None):
                self._watch_window.book_name = self.current_file_path.name
        if self._watch_window is None:
            from atboffice.modules.spreadsheet.dialogs.watch_window_dialog import (
                WatchWindowDialog,
            )

            workbook = getattr(self.spreadsheet_view, "workbook", None)
            book_name = (
                self.current_file_path.name
                if getattr(self, "current_file_path", None)
                else getattr(self, "default_doc_name", "Book1")
            )
            self._watch_window = WatchWindowDialog(
                workbook=workbook,
                book_name=book_name,
                parent=self,
            )
            self._watch_window.navigate_requested.connect(self._on_watch_navigate)
            self._watch_window.add_watch_requested.connect(self._on_watch_add_current)
            self.spreadsheet_view.editor_controller.cell_committed.connect(
                lambda *_: (
                    self._watch_window.refresh_watches()
                    if self._watch_window and self._watch_window.isVisible()
                    else None
                )
            )

        self._watch_window.refresh_watches()
        self._watch_window.show()
        self._watch_window.raise_()
        self._watch_window.activateWindow()
        self.statusBar().showMessage(safe_tr("已打开公式监视窗口。"), 3000)

    def _on_watch_navigate(self, sheet_name: str, r: int, c: int) -> None:
        """Navigate to sheet and cell selected in Watch Window."""
        wb = getattr(self.spreadsheet_view, "workbook", None)
        if wb:
            for idx, s in enumerate(wb.sheets):
                if s.name == sheet_name:
                    if wb.active_sheet_index != idx:
                        wb.set_active_sheet_index(idx)
                    break
        self.spreadsheet_view.selection.set_active_cell(r, c)
        self.spreadsheet_view.grid.reveal(r, c)
        self.spreadsheet_view.grid.viewport().update()

    def _on_watch_add_current(self) -> None:
        """Add current active cell to Watch Window."""
        if not self._watch_window:
            return
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        self._watch_window.add_watch(sheet.name, r, c)

    def _setup_ledger_task_panes(self) -> None:
        """Register Ledger specific task panes (Watch Window)."""
        if not self.task_pane_dock:
            return

        from atboffice.modules.spreadsheet.panes import (
            PivotFieldsTaskPane,
            WatchWindowPane,
        )

        wb = getattr(self.spreadsheet_view, "workbook", None)
        book_name = (
            self.current_file_path.name
            if getattr(self, "current_file_path", None)
            else getattr(self, "default_doc_name", "Book1")
        )

        self.watch_pane = WatchWindowPane(
            workbook=wb,
            book_name=book_name,
            parent=self.task_pane_dock,
        )
        self.watch_pane.navigate_requested.connect(self._on_watch_navigate)
        self.watch_pane.add_watch_requested.connect(self._on_watch_pane_add_current)

        self.spreadsheet_view.editor_controller.cell_committed.connect(
            lambda *_: self.watch_pane.refresh_watches() if hasattr(self, "watch_pane") else None
        )

        self.task_pane_dock.register_pane(
            "watch_window",
            safe_tr("监视窗口"),
            self.watch_pane,
        )

        self.pivot_fields_pane = PivotFieldsTaskPane(
            workbook=wb,
            parent=self.task_pane_dock,
        )
        self.pivot_fields_pane.report_refreshed.connect(self._on_pivot_report_refreshed)
        self.pivot_fields_pane.pivot_chart_requested.connect(
            lambda rpt: self.insert_pivot_chart(target_pivot=rpt)
        )
        self.task_pane_dock.register_pane(
            "pivot_fields",
            safe_tr("数据透视表字段列表"),
            self.pivot_fields_pane,
        )

        self.spreadsheet_view.grid.pivot_selection_changed.connect(self._on_pivot_selection_changed)
        self.spreadsheet_view.grid.pivot_refresh_requested.connect(self._on_pivot_report_refreshed)
        self.spreadsheet_view.workbook_changed.connect(self._on_workbook_changed)

        from atboffice.modules.common.research_pane import (
            ResearchHostAdapter,
            SuiteResearchPane,
        )
        from atboffice.ui.icons import get_office_icon, has_office_icon

        self.research_pane = SuiteResearchPane(
            adapter=ResearchHostAdapter(
                get_selection_text=self._current_research_query,
                insert_text=self._insert_research_word,
                search_items=self._search_workbook_items,
                scope_label="搜索此工作簿",
                scope_heading="此工作簿",
                no_matches_label="在此工作簿中未找到该文字。",
            ),
            parent=self.task_pane_dock,
        )
        self.task_pane_dock.register_pane(
            "research",
            safe_tr("信息检索"),
            self.research_pane,
        )
        reg = getattr(self, "action_registry", None)
        if reg is not None:
            for aid in ("research", "thesaurus"):
                act = reg.get_action(aid)
                if act is not None and act.icon().isNull() and has_office_icon(aid):
                    act.setIcon(get_office_icon(aid))

    def _current_research_query(self) -> str:
        """Extract current cell or inline-editor text for Research/Thesaurus lookup."""
        view = getattr(self, "spreadsheet_view", None)
        if view is None:
            return ""
        ed_ctl = getattr(view, "editor_controller", None)
        if ed_ctl is not None and getattr(ed_ctl, "is_active", False):
            in_ed = getattr(ed_ctl, "in_cell_editor", None)
            if in_ed is not None:
                sel_txt = in_ed.selectedText().strip()
                if sel_txt:
                    return sel_txt
                txt = in_ed.text().strip()
                if txt:
                    return txt
        sheet = getattr(view, "model", None)
        sel = getattr(view, "selection", None)
        if sheet is None or sel is None:
            return ""
        r, c = sel.active_cell
        cell = sheet.get_cell(r, c)
        if cell is None or cell.value is None:
            return ""
        text = str(cell.value).strip()
        return text.splitlines()[0].strip() if text else ""

    def _insert_research_word(self, word: str) -> bool:
        """Undoably insert or replace the active cell's text with ``word``."""
        view = getattr(self, "spreadsheet_view", None)
        if view is None:
            return False
        ed_ctl = getattr(view, "editor_controller", None)
        if ed_ctl is not None and getattr(ed_ctl, "is_active", False):
            in_ed = getattr(ed_ctl, "in_cell_editor", None)
            if in_ed is not None and in_ed.hasSelectedText():
                in_ed.insert(word)
                ed_ctl.commit()
                self.set_modified(True)
                if hasattr(self, "_update_spreadsheet_status"):
                    self._update_spreadsheet_status()
                return True
            ed_ctl.cancel()

        sheet = getattr(view, "model", None)
        sel = getattr(view, "selection", None)
        if sheet is None or sel is None:
            return False
        r, c = sel.active_cell

        def _mutate() -> bool:
            cell = sheet.ensure_cell(r, c)
            if cell.value == word and not cell.formula:
                return False
            cell.formula = None
            cell.value = word
            cell.cached_value = None
            sheet.dirty = True
            return True

        res = self.run_cell_edit(_mutate, "edit")
        if res is False:
            return False
        if ed_ctl is not None and hasattr(ed_ctl, "_update_formula_bar_from_model"):
            ed_ctl._update_formula_bar_from_model()
        if hasattr(self, "_update_spreadsheet_status"):
            self._update_spreadsheet_status()
        return True

    def _navigate_research_cell(self, sheet_name: str, r: int, c: int) -> None:
        """Navigate to hit sheet and cell from the Research task pane."""
        view = getattr(self, "spreadsheet_view", None)
        if view is None:
            return
        wb = getattr(view, "workbook", None)
        if wb is not None:
            for idx, s in enumerate(wb.sheets):
                if s.name == sheet_name:
                    if wb.active_sheet_index != idx:
                        wb.set_active_sheet_index(idx)
                    break
        view.selection.select_cell(r, c)
        view.grid.reveal(r, c)
        view.grid.viewport().update()
        if hasattr(self, "_update_spreadsheet_status"):
            self._update_spreadsheet_status()

    def _search_workbook_items(self, query: str, limit: int) -> list[Any]:
        """Search non-empty cells across every sheet in the active workbook."""
        from atboffice.modules.common.research_pane import ResearchSearchHit

        view = getattr(self, "spreadsheet_view", None)
        if view is None:
            return []
        wb = getattr(view, "workbook", None)
        sheets = list(wb.sheets) if wb is not None else [view.model]
        needle = query.lower()
        hits: list[ResearchSearchHit] = []
        for sheet in sheets:
            if sheet is None:
                continue
            for r, c in sorted(sheet.cells.keys()):
                cell = sheet.cells[(r, c)]
                val_str = "" if cell.value is None else str(cell.value)
                formula_str = f"={cell.formula}" if cell.formula else ""
                if not val_str and not formula_str:
                    continue
                if needle in val_str.lower():
                    matched_text = val_str
                elif formula_str and needle in formula_str.lower():
                    matched_text = formula_str
                else:
                    continue
                ref = f"{sheet.name}!{cell_name(r, c)}"
                preview = matched_text if len(matched_text) <= 60 else matched_text[:57] + "…"
                hits.append(
                    ResearchSearchHit(
                        label=f"[{ref}] {preview}",
                        navigate=lambda s_name=sheet.name, rr=r, cc=c: self._navigate_research_cell(
                            s_name, rr, cc
                        ),
                    )
                )
                if len(hits) >= limit:
                    return hits
        return hits

    def open_research(self, service: str | None = None) -> None:
        """Open Research task pane, optionally pre-selecting a service and looking up cell text."""
        if not hasattr(self, "task_pane_dock") or self.task_pane_dock is None:
            return
        if not hasattr(self, "research_pane"):
            self._setup_ledger_task_panes()
        self.task_pane_dock.show()
        self.task_pane_dock.show_pane("research")
        if hasattr(self, "research_pane"):
            self.research_pane.open_with_query(self._current_research_query(), service=service)

    def _on_watch_pane_add_current(self) -> None:
        """Add current active cell to Watch Window task pane."""
        if not hasattr(self, "watch_pane"):
            return
        sheet = self.spreadsheet_view.model
        if not sheet:
            return
        r, c = self.spreadsheet_view.selection.active_cell
        self.watch_pane.add_watch(sheet.name, r, c)
        cname = f"{sheet.name}!${cell_name(r, c)}"
        self.statusBar().showMessage(safe_tr("已添加到监视窗口: {0}", cname), 3000)

    def open_watch_pane(self) -> None:
        """Open or activate Watch Window task pane."""
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("watch_window")
        self.statusBar().showMessage(safe_tr("已打开公式监视任务窗格。"), 3000)

    def open_pivot_fields_pane(self, target_pivot: Any | None = None) -> None:
        """Open and bind the PivotTable Field List task pane."""
        if not hasattr(self, "pivot_fields_pane") or self.task_pane_dock is None:
            return
        from atboffice.modules.spreadsheet.calc.pivots import PivotReport

        if target_pivot is None:
            ar, ac = self.spreadsheet_view.selection.active_cell
            target_pivot = self.spreadsheet_view.grid.pivot_table_at(ar, ac)

        if isinstance(target_pivot, PivotReport):
            self.pivot_fields_pane.bind_pivot_report(target_pivot, self.workbook)

        self.task_pane_dock.show()
        self.task_pane_dock.show_pane("pivot_fields")
        self.statusBar().showMessage(safe_tr("已打开数据透视表字段列表任务窗格。"), 3000)

    def _on_pivot_selection_changed(self, report: Any | None) -> None:
        """Keep PivotFieldsTaskPane synchronized when active cell moves onto a PivotTable."""
        if not hasattr(self, "pivot_fields_pane"):
            return
        from atboffice.modules.spreadsheet.calc.pivots import PivotReport

        if isinstance(report, PivotReport):
            self.pivot_fields_pane.bind_pivot_report(report, self.workbook)

    def _on_pivot_report_refreshed(self, report: Any | None = None) -> None:
        """Update viewport, object layer, and dirty state after PivotTable recalculation."""
        self.set_modified(True)
        self.spreadsheet_view.grid.viewport().update()
        layer = getattr(self.spreadsheet_view, "object_layer", None)
        if layer is not None:
            layer.update()

    def evaluate_formula(self) -> None:
        """Step-by-step formula evaluation dialog."""
        sheet = self.spreadsheet_view.model
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        cell = sheet.get_cell(r, c)
        if cell is None or not cell.formula:
            QMessageBox.information(
                self,
                safe_tr("公式求值"),
                safe_tr("活动单元格不包含公式。"),
            )
            return

        from atboffice.modules.spreadsheet.dialogs.evaluate_formula_dialog import (
            EvaluateFormulaDialog,
        )

        workbook = getattr(self.spreadsheet_view, "workbook", None)
        dlg = EvaluateFormulaDialog(
            workbook=workbook,
            sheet=sheet,
            r=r,
            c=c,
            parent=self,
        )
        dlg.exec()

    def open_goal_seek(self) -> None:
        """Open Excel 2003 classic Goal Seek (单变量求解) dialog."""
        from atboffice.modules.spreadsheet.dialogs.goal_seek_dlg import GoalSeekDialog

        if self.spreadsheet_view.grid.guard_protect(cell_edit=True):
            return

        sheet = getattr(self.spreadsheet_view, "model", None)
        sel = getattr(self.spreadsheet_view, "selection", None)
        r, c = sel.active_cell if sel else (0, 0)
        workbook = getattr(self.spreadsheet_view, "workbook", None)

        dlg = GoalSeekDialog(
            workbook=workbook,
            current_sheet=sheet,
            initial_r=r,
            initial_c=c,
            parent=self,
        )
        # One undo step, dirty flag and recalculation come with _exec_cell_dialog.
        if self._exec_cell_dialog(dlg, "goal_seek"):
            self.spreadsheet_view.grid.viewport().update()

    def _refresh_solver_views(self, report_sheet_name: str | None = None) -> None:
        """Refresh grid viewport, status bar, and sheet tab bar after Solver execution."""
        if hasattr(self, "_refresh_after_cell_edit"):
            self._refresh_after_cell_edit()
        if hasattr(self, "_update_spreadsheet_status"):
            self._update_spreadsheet_status()
        view = getattr(self, "spreadsheet_view", None)
        if view is not None:
            if hasattr(view, "_sync_sheet_tab_bar_width"):
                view._sync_sheet_tab_bar_width()
            tab_bar = getattr(view, "sheet_tab_bar", None)
            if tab_bar is not None:
                strip = getattr(tab_bar, "_strip", None)
                if strip is not None:
                    strip.update()
                tab_bar.update()
        if report_sheet_name:
            self.set_modified(True)

    def open_solver(self) -> None:
        """Open Excel 2003 classic Solver Parameters (规划求解参数) dialog."""
        import copy

        from atboffice.modules.spreadsheet.calc.solver import (
            apply_solver_solution,
            parse_cell_list,
            save_solver_model,
        )
        from atboffice.modules.spreadsheet.dialogs.solver_dialog import (
            SolverParametersDialog,
        )
        from atboffice.modules.spreadsheet.models.sheet_model import CellData

        sheet = getattr(self.spreadsheet_view, "model", None)
        if sheet is None:
            return
        sel = getattr(self.spreadsheet_view, "selection", None)
        r, c = sel.active_cell if sel else (0, 0)
        workbook = getattr(self.spreadsheet_view, "workbook", None)

        def _capture_cells() -> dict[str, dict[tuple[int, int], Any]]:
            if workbook is None:
                return {sheet.name: {k: v.clone() for k, v in sheet.cells.items()}}
            return {s.name: {k: v.clone() for k, v in s.cells.items()} for s in workbook.sheets}

        initial_snapshot = _capture_cells()
        initial_model_snapshot = copy.deepcopy(sheet.extra.get("solver_model"))

        def _resolve_sheet(sheet_name: str) -> Any:
            if workbook is not None and hasattr(workbook, "get_sheet_by_name"):
                found = workbook.get_sheet_by_name(sheet_name)
                if found is not None:
                    return found
            return sheet

        def _restore_snapshot_cells(entries: list[tuple[Any, int, int, Any]]) -> None:
            for target_sh, cr, cc, cell_snap in entries:
                if cell_snap is None:
                    target_sh.cells.pop((cr, cc), None)
                else:
                    target_sh.set_cell(cr, cc, cell_snap.clone())
            if workbook is not None and hasattr(workbook, "recalculate"):
                workbook.recalculate()
            elif hasattr(sheet, "recalculate"):
                sheet.recalculate()
            grid = getattr(self.spreadsheet_view, "grid", None)
            if grid is not None and hasattr(grid, "_activate_sheet"):
                grid._activate_sheet(sheet)
            self._refresh_solver_views()

        def _apply_callback(params: Any, result: Any, keep_solution: bool) -> None:
            nonlocal initial_model_snapshot
            default_sheet = getattr(params, "default_sheet", None) or sheet.name
            sol_values: dict[str, float] = dict(getattr(result, "solution_values", None) or {})
            init_values: dict[str, float] = dict(getattr(result, "initial_values", None) or {})

            if not keep_solution:
                restore_entries: list[tuple[Any, int, int, Any]] = []
                for ref in set(sol_values) | set(init_values):
                    sh_name, cr, cc = parse_cell_list(ref, default_sheet=default_sheet)[0]
                    target_sh = _resolve_sheet(sh_name)
                    orig = initial_snapshot.get(target_sh.name, {}).get((cr, cc))
                    restore_entries.append((target_sh, cr, cc, orig))
                _restore_snapshot_cells(restore_entries)
                return

            before_entries: list[tuple[Any, int, int, Any]] = []
            for ref in sol_values:
                sh_name, cr, cc = parse_cell_list(ref, default_sheet=default_sheet)[0]
                target_sh = _resolve_sheet(sh_name)
                orig = initial_snapshot.get(target_sh.name, {}).get((cr, cc))
                before_entries.append(
                    (target_sh, cr, cc, orig.clone() if orig is not None else None)
                )

            if workbook is not None:
                apply_solver_solution(workbook, sol_values)
            else:
                for ref, val in sol_values.items():
                    _sh_name, cr, cc = parse_cell_list(ref, default_sheet=default_sheet)[0]
                    cell = sheet.get_cell(cr, cc)
                    if cell is None:
                        sheet.set_cell(cr, cc, CellData(value=val))
                    else:
                        cell.value = val
                if hasattr(sheet, "recalculate"):
                    sheet.recalculate()

            after_entries: list[tuple[Any, int, int, Any]] = []
            for target_sh, cr, cc, _orig in before_entries:
                now_cell = target_sh.get_cell(cr, cc)
                after_entries.append(
                    (target_sh, cr, cc, now_cell.clone() if now_cell is not None else None)
                )

            before_model = copy.deepcopy(initial_model_snapshot)
            save_solver_model(sheet, params)
            after_model = copy.deepcopy(sheet.extra.get("solver_model"))

            def _apply_step(entries: list[tuple[Any, int, int, Any]], model_snap: Any) -> None:
                if model_snap is None:
                    sheet.extra.pop("solver_model", None)
                else:
                    sheet.extra["solver_model"] = copy.deepcopy(model_snap)
                _restore_snapshot_cells(entries)

            changed = any(
                b != a
                for (_, _, _, b), (_, _, _, a) in zip(before_entries, after_entries, strict=True)
            )
            svc = self.undo_service() if hasattr(self, "undo_service") else None
            if (changed or before_model != after_model) and svc is not None and svc.is_recording:
                svc.record(
                    safe_tr("规划求解"),
                    lambda b=before_entries, bm=before_model: _apply_step(b, bm),
                    lambda a=after_entries, am=after_model: _apply_step(a, am),
                )

            self.set_modified(True)
            initial_snapshot.clear()
            initial_snapshot.update(_capture_cells())
            initial_model_snapshot = copy.deepcopy(after_model)
            self._refresh_solver_views()

        dlg = SolverParametersDialog(
            workbook=workbook,
            current_sheet=sheet,
            initial_r=r,
            initial_c=c,
            apply_callback=_apply_callback,
            parent=self,
        )
        dlg.exec()
        created_report = getattr(dlg, "created_report_sheet", None)
        self._refresh_solver_views(report_sheet_name=created_report)
