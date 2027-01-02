# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Spreadsheet view component containing the FormulaBar, GridViewport, and EditorController."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from atboffice.core.diagnostics import record_action
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionModel,
    SelectionRange,
)
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.editor_controller import (
    EditorController,
)
from atboffice.modules.spreadsheet.views.formula_bar import FormulaBar
from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport
from atboffice.modules.spreadsheet.views.object_layer import (
    SpreadsheetObjectLayer,
)
from atboffice.modules.spreadsheet.views.sheet_tab_bar import SheetTabBar

# A large workbook's dependency graph is built in slices this long, this far apart.
_PREPARE_SLICE_S = 0.012
_PREPARE_PAUSE_MS = 5


class SpreadsheetView(QWidget):
    """Top-level view for ATBOffice Ledger spreadsheet editing."""

    workbook_changed = Signal(object)
    # Re-emitted from whichever sheet's SelectionModel is active, so listeners stay
    # connected across workbook loads and sheet switches.
    selection_changed = Signal()
    active_cell_changed = Signal(int, int)

    def __init__(
        self,
        workbook: WorkbookModel | None = None,
        model: SheetDataModel | None = None,
        selection: SelectionModel | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._read_only: bool = False
        self._prepare_timer = QTimer(self)
        self._prepare_timer.setSingleShot(True)
        self._prepare_timer.timeout.connect(self._prepare_recalculation)

        # 1. Manage WorkbookModel and per-sheet selections
        if workbook is not None:
            self._workbook = workbook
        elif model is not None:
            self._workbook = WorkbookModel(sheets=[model])
        else:
            self._workbook = WorkbookModel()

        self._sheet_selections: dict[SheetDataModel, SelectionModel] = {}
        self._forwarded_selection: SelectionModel | None = None
        active_sheet = self._workbook.active_sheet
        if selection is not None:
            self._sheet_selections[active_sheet] = selection
        else:
            self._sheet_selections[active_sheet] = self._create_selection(active_sheet)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 2. Top Formula Bar
        self.formula_bar = FormulaBar(self)
        layout.addWidget(self.formula_bar)

        # 3. Virtualized Grid Viewport
        active_sel = self._sheet_selections[active_sheet]
        self.grid = GridViewport(model=active_sheet, selection=active_sel, parent=self)
        self.grid.workbook = self._workbook
        layout.addWidget(self.grid)

        # 4. In-cell editor & formula controller
        self.editor_controller = EditorController(
            viewport=self.grid,
            model=active_sheet,
            selection=active_sel,
            formula_bar=self.formula_bar,
            parent=self,
        )
        self.grid.editor_controller = self.editor_controller

        # Connect navigation requests from NameBox
        self.formula_bar.navigate_requested.connect(self._on_navigate_requested)
        self.formula_bar.range_navigate_requested.connect(self._on_range_navigate_requested)
        self.formula_bar.name_requested.connect(self.go_to_name)
        self.formula_bar.names_provider = self.defined_name_list

        # Connect workbook signals for active sheet synchronization and cleanup
        self._workbook.active_sheet_changed.connect(self._on_active_sheet_changed)
        self._workbook.sheet_removed.connect(self._on_sheet_removed)

        # 5. Bottom SheetTabBar embedded in grid viewport scrollbar
        self.sheet_tab_bar = SheetTabBar(workbook=self._workbook, parent=self)
        self.editor_controller.group_provider = self.sheet_tab_bar.grouped_sheets
        self.grid.addScrollBarWidget(self.sheet_tab_bar, Qt.AlignmentFlag.AlignLeft)
        # The tabs share the scroll bar's row, which is only as tall as the scroll
        # bar itself; keep the row at least as tall as the tab strip.
        self.grid.horizontalScrollBar().setMinimumHeight(self.sheet_tab_bar.height())
        self._sync_sheet_tab_bar_width()

        # 6. Floating Object Layer overlay
        self.object_layer = SpreadsheetObjectLayer(model=active_sheet, parent=self.grid.viewport())
        self.grid.object_layer = self.object_layer
        self.object_layer.set_zoom(self.grid.zoom)
        self.object_layer.set_header_dimensions(
            self.grid.row_header_width, self.grid.col_header_height
        )
        self.grid.horizontalScrollBar().valueChanged.connect(self._sync_object_layer_scroll)
        self.grid.verticalScrollBar().valueChanged.connect(self._sync_object_layer_scroll)
        self.grid.header_dimensions_changed.connect(self.object_layer.set_header_dimensions)
        self.grid.history.changed.connect(self.object_layer.drop_hidden_selection)

        # 7. View > Ruler: the rulers of Page Layout view, in the grid's viewport margins.
        from atboffice.modules.spreadsheet.views.page_ruler import PageRuler

        self._show_ruler = True
        self.page_ruler = PageRuler(self.grid)
        self.page_ruler_v = PageRuler(self.grid, orientation=Qt.Orientation.Vertical)
        self.grid.view_mode_changed.connect(lambda *_: self._sync_page_ruler())
        for changed in (
            self.grid.zoom_changed,
            self.grid.horizontalScrollBar().valueChanged,
            self.grid.verticalScrollBar().valueChanged,
            self.grid.header_dimensions_changed,
            self.selection_changed,
            self.active_cell_changed,
        ):
            changed.connect(lambda *_: self._update_page_rulers())
        self._sync_page_ruler()

        self._forward_selection_signals(active_sel)
        self.retranslate_ui()

    def set_read_only(self, enabled: bool) -> None:
        """Show the workbook without letting anything change it (#1348).

        Selecting, copying, scrolling, zooming and switching sheets go on working, and the
        formula bar still shows what the active cell holds.
        """
        self._read_only = bool(enabled)
        self.editor_controller.set_read_only(self._read_only)
        self.formula_bar.set_read_only(self._read_only)
        self.sheet_tab_bar.set_read_only(self._read_only)
        self.object_layer.set_read_only(self._read_only)
        self.grid.set_read_only(self._read_only)
        if self.split_grid is not None:
            self._set_pane_read_only(self.split_grid)

    def _set_pane_read_only(self, pane: GridViewport) -> None:
        pane.editor_controller.set_read_only(self._read_only)
        pane.object_layer.set_read_only(self._read_only)
        pane.set_read_only(self._read_only)

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    @property
    def show_ruler(self) -> bool:
        """View > Ruler: whether Page Layout view shows the ruler (on, as in Excel).

        A sheet may come from its file with the ruler hidden (``showRuler="0"``).
        """
        return self._show_ruler and self.grid.model.view_state.show_ruler

    def set_show_ruler(self, on: bool) -> None:
        self._show_ruler = bool(on)
        if on:
            self.grid.model.view_state.source_attrs.pop("showRuler", None)
        self._sync_page_ruler()

    def _sync_page_ruler(self) -> None:
        ruler = getattr(self, "page_ruler", None)
        if ruler is None:
            return
        from atboffice.modules.spreadsheet.views.page_ruler import RULER_HEIGHT

        on = self.show_ruler and self.grid.view_mode == "page_layout"
        self.grid.set_ruler_margins(RULER_HEIGHT if on else 0)
        self.object_layer.setGeometry(self.grid.viewport().rect())
        for bar in (ruler, self.page_ruler_v):
            bar.place()
            bar.setVisible(on)
        self._update_page_rulers()

    def _update_page_rulers(self) -> None:
        for bar in (self.page_ruler, self.page_ruler_v):
            bar.update()

    def _forward_selection_signals(self, selection: SelectionModel) -> None:
        """Route the active sheet's selection signals through this view (exactly once)."""
        previous = self._forwarded_selection
        if previous is selection:
            return
        if previous is not None:
            try:
                previous.selection_changed.disconnect(self.selection_changed)
                previous.active_cell_changed.disconnect(self.active_cell_changed)
            except (RuntimeError, TypeError):
                pass  # Never connected, or the sender is already deleted.
        selection.selection_changed.connect(self.selection_changed)
        selection.active_cell_changed.connect(self.active_cell_changed)
        self._forwarded_selection = selection

    def _sync_object_layer_scroll(self, _: int = 0) -> None:
        """Synchronize object layer scroll coordinates with grid viewport."""
        if hasattr(self, "object_layer") and hasattr(self, "grid"):
            self.object_layer.set_scroll_offset(
                self.grid.horizontalScrollBar().value(),
                self.grid.verticalScrollBar().value(),
            )

    def _sync_sheet_tab_bar_width(self) -> None:
        """Keep the tab strip proportional so the horizontal scrollbar spans the right edge."""
        if not hasattr(self, "sheet_tab_bar") or not hasattr(self, "grid"):
            return
        grid_w = self.grid.width()
        if grid_w >= 320:
            self.sheet_tab_bar.setFixedWidth(max(200, int(grid_w * 0.65)))
        elif grid_w > 0 and self.isVisible():
            self.sheet_tab_bar.setFixedWidth(max(120, min(200, int(grid_w * 0.65))))

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._sync_sheet_tab_bar_width()
        if hasattr(self, "object_layer") and hasattr(self, "grid"):
            self.object_layer.setGeometry(self.grid.viewport().rect())
            self.object_layer.set_header_dimensions(
                self.grid.row_header_width, self.grid.col_header_height
            )
            self._sync_object_layer_scroll()
        pane = getattr(self, "split_grid", None)
        if pane is not None and getattr(pane, "object_layer", None) is not None:
            pane.object_layer.setGeometry(pane.viewport().rect())

    @property
    def workbook(self) -> WorkbookModel:
        """Return the bound WorkbookModel."""
        return self._workbook

    @workbook.setter
    def workbook(self, value: WorkbookModel) -> None:
        """Bind a new WorkbookModel and reinitialize views."""
        if hasattr(self, "grid") and self.grid is not None:
            self.grid.cancel_drag(why="api")
            self.grid.clear_undo_stack()
            self.grid.horizontalScrollBar().setValue(0)
            self.grid.verticalScrollBar().setValue(0)
        if hasattr(self, "editor_controller") and self.editor_controller is not None:
            if hasattr(self.editor_controller, "cancel_editing"):
                self.editor_controller.cancel_editing()
            elif hasattr(self.editor_controller, "cancel"):
                self.editor_controller.cancel()

        if hasattr(self, "_workbook") and self._workbook is not None:
            try:
                self._workbook.active_sheet_changed.disconnect(self._on_active_sheet_changed)
            except Exception:
                pass  # Never connected, or the sender is already deleted.
            try:
                self._workbook.sheet_removed.disconnect(self._on_sheet_removed)
            except Exception:
                pass  # Never connected, or the sender is already deleted.
        self._workbook = value
        if hasattr(self, "grid") and self.grid is not None:
            self.grid.workbook = value
        if getattr(self, "split_grid", None) is not None:
            self.split_grid.workbook = value  # the split pane edits the new workbook too
        record_action("bind_workbook", "spreadsheet_view", {"sheet_count": len(value.sheets)})
        self._sheet_selections.clear()
        if hasattr(self, "sheet_tab_bar") and self.sheet_tab_bar is not None:
            self.sheet_tab_bar.set_workbook(value)
        self._workbook.active_sheet_changed.connect(self._on_active_sheet_changed)
        self._workbook.sheet_removed.connect(self._on_sheet_removed)
        self._on_active_sheet_changed(self._workbook.active_sheet_index)
        self.workbook_changed.emit(value)
        self._prepare_recalculation()

    def _prepare_recalculation(self) -> None:
        """Build a just-opened workbook's dependency graph while the window is idle.

        The first edit then costs what it changes. An edit made before this is done
        finishes the graph itself.
        """
        if not self._workbook.prepare_recalculation(_PREPARE_SLICE_S):
            self._prepare_timer.start(_PREPARE_PAUSE_MS)

    def stop_preparing(self) -> None:
        """Leave the rest of the dependency graph to the first edit (the view is closing)."""
        self._prepare_timer.stop()

    @property
    def model(self) -> SheetDataModel:
        """Return the active SheetDataModel for backward compatibility."""
        return self._workbook.active_sheet

    @model.setter
    def model(self, value: SheetDataModel) -> None:
        idx = self._workbook.sheet_index(value)
        if idx != -1:
            self.set_active_sheet_index(idx)
        else:
            self._workbook.add_sheet(sheet=value)
            self.set_active_sheet_index(len(self._workbook) - 1)

    @property
    def selection(self) -> SelectionModel:
        """Return the active SelectionModel for the current worksheet."""
        return self._get_selection_for_sheet(self._workbook.active_sheet)

    def _get_selection_for_sheet(self, sheet: SheetDataModel) -> SelectionModel:
        if sheet not in self._sheet_selections:
            self._sheet_selections[sheet] = self._create_selection(sheet)
        return self._sheet_selections[sheet]

    @staticmethod
    def _create_selection(sheet: SheetDataModel) -> SelectionModel:
        """Create a SelectionModel seeded from the sheet's saved view state.

        Later selection changes are written back to ``sheet.view_state`` so that
        saving keeps the current active cell and selection.
        """
        sel = SelectionModel()
        vs = getattr(sheet, "view_state", None)
        if vs is None:
            return sel
        ranges = vs.selection_ranges()
        active = vs.active_cell_rc()
        if active is not None or ranges:
            if active is None:
                active = (ranges[0][0], ranges[0][1])
            sel_ranges = [SelectionRange(*rg) for rg in ranges] or [
                SelectionRange(active[0], active[1], active[0], active[1])
            ]
            # The range holding the active cell is the primary (last) range.
            sel_ranges.sort(key=lambda rg: rg.contains(*active))
            sel.restore_snapshot(
                {"active_cell": active, "anchor_cell": active, "ranges": sel_ranges}
            )

        def _sync() -> None:
            vs = sheet.view_state
            r, c = sel.active_cell
            vs.active_cell = cell_name(r, c)
            parts = [
                cell_name(rg.min_r, rg.min_c)
                if (rg.min_r, rg.min_c) == (rg.max_r, rg.max_c)
                else f"{cell_name(rg.min_r, rg.min_c)}:{cell_name(rg.max_r, rg.max_c)}"
                for rg in sel.ranges
            ]
            vs.sqref = " ".join(parts) or vs.active_cell

        sel.selection_changed.connect(_sync)
        return sel

    def set_active_sheet_index(self, index: int) -> None:
        """Switch active worksheet by index."""
        self._workbook.set_active_sheet_index(index)

    @property
    def view_mode(self) -> str:
        """Current view mode of the grid viewport ('normal' or 'page_break')."""
        return self.grid.view_mode

    def set_view_mode(self, mode: str, prompt_welcome: bool = True) -> None:
        """Set grid viewport view mode ('normal' or 'page_break')."""
        if hasattr(self, "grid") and self.grid is not None:
            self.grid.cancel_drag(why="api")
        record_action("set_view_mode", "spreadsheet_view", {"mode": mode})
        self.grid.set_view_mode(mode, prompt_welcome=prompt_welcome)

    # ---- Window > Split --------------------------------------------------------
    split_grid: GridViewport | None = None

    def is_split(self) -> bool:
        return self.split_grid is not None

    def toggle_split(self, orientation: Qt.Orientation = Qt.Orientation.Vertical) -> bool:
        """Window > Split: a second, independently scrolling pane beside the grid.

        ``Vertical`` stacks the panes (one above the other), ``Horizontal`` puts them
        side by side. Both panes show the active sheet and share its selection; edits
        made in one repaint the other. Returns the new split state.
        """
        from PySide6.QtWidgets import QSplitter

        layout = self.layout()
        if self.split_grid is None:
            splitter = QSplitter(orientation, self)
            splitter.setObjectName("windowSplitter")
            idx = layout.indexOf(self.grid)
            layout.insertWidget(idx, splitter, 1)
            pane = GridViewport(
                model=self.grid.model, selection=self.grid.selection, parent=splitter
            )
            pane.workbook = self._workbook
            pane.setObjectName("splitPane")
            # The pane edits like the main grid: its own in-cell editor, one shared
            # undo history, and the sheet's floating objects drawn over it too.
            pane.history = self.grid.history
            pane.editor_controller = EditorController(
                viewport=pane,
                model=self.grid.model,
                selection=self.grid.selection,
                formula_bar=None,
                parent=pane,
            )
            pane.editor_controller.cell_committed.connect(lambda *_: self.grid.viewport().update())
            layer = SpreadsheetObjectLayer(model=self.grid.model, parent=pane.viewport())
            layer.set_zoom(pane.zoom)
            layer.set_header_dimensions(pane.row_header_width, pane.col_header_height)
            pane.object_layer = layer

            def _sync_layer(_v: int = 0, p: Any = pane, ly: Any = layer) -> None:
                ly.set_scroll_offset(p.horizontalScrollBar().value(), p.verticalScrollBar().value())

            pane.horizontalScrollBar().valueChanged.connect(_sync_layer)
            pane.verticalScrollBar().valueChanged.connect(_sync_layer)
            pane.header_dimensions_changed.connect(layer.set_header_dimensions)
            pane.history.changed.connect(layer.drop_hidden_selection)
            layer.object_modified.connect(lambda *_: self.object_layer.update())
            self.object_layer.object_modified.connect(lambda *_: layer.update())
            self._set_pane_read_only(pane)
            layer.show()
            splitter.addWidget(pane)
            splitter.splitterMoved.connect(lambda *_: layer.setGeometry(pane.viewport().rect()))
            splitter.addWidget(self.grid)
            splitter.setSizes([1, 1])
            layer.setGeometry(pane.viewport().rect())
            self.split_grid = pane
            self._split_splitter = splitter
            for a, b in ((self.grid, pane), (pane, self.grid)):
                a.cell_selected.connect(lambda *_x, other=b: other.viewport().update())
            self.editor_controller.cell_committed.connect(self._repaint_split)
            return True
        splitter = self._split_splitter
        idx = layout.indexOf(splitter)
        layout.insertWidget(idx, self.grid, 1)
        try:
            self.editor_controller.cell_committed.disconnect(self._repaint_split)
        except (RuntimeError, TypeError):
            pass  # Never connected, or the sender is already deleted.
        self.split_grid.setParent(None)
        self.split_grid.deleteLater()
        splitter.setParent(None)
        splitter.deleteLater()
        self.split_grid = None
        self._split_splitter = None
        self.grid.setFocus()
        return False

    def _repaint_split(self, *_args: Any) -> None:
        if self.split_grid is not None:
            self.split_grid.viewport().update()

    def _on_active_sheet_changed(self, index: int) -> None:
        """Synchronize viewport and editor with newly activated worksheet.

        A formula being typed keeps going on its own sheet while another sheet is
        shown, so clicking cells there inserts cross-sheet references; any other
        entry is committed first (issue 599, L24).
        """
        if hasattr(self, "grid") and self.grid is not None:
            self.grid.cancel_drag(why="api")
        ctl = getattr(self, "editor_controller", None)
        crossing = ctl is not None and hasattr(ctl, "edits_formula") and ctl.edits_formula()
        if ctl is not None and not crossing and ctl.is_active:
            if not ctl.commit():
                ctl.cancel()

        record_action("active_sheet_changed", "spreadsheet_view", {"index": index})
        active_sheet = self._workbook.active_sheet
        active_sel = self._get_selection_for_sheet(active_sheet)

        self.grid.set_model_and_selection(active_sheet, active_sel)
        pane = getattr(self, "split_grid", None)
        if pane is not None:
            pane.set_model_and_selection(active_sheet, active_sel)
            if pane.editor_controller is not None:
                pane.editor_controller.set_model_and_selection(active_sheet, active_sel)
            if getattr(pane, "object_layer", None) is not None:
                pane.object_layer.select_object(None)
                pane.object_layer.set_model(active_sheet)
        if crossing:
            ctl.show_sheet_while_editing(active_sheet)
        else:
            self.editor_controller.set_model_and_selection(active_sheet, active_sel)
        if hasattr(self, "object_layer") and self.object_layer is not None:
            self.object_layer.select_object(None)
            self.object_layer.set_model(active_sheet)
            self._sync_object_layer_scroll()
        self._sync_page_ruler()  # each sheet has its own showRuler
        self._forward_selection_signals(active_sel)
        self.grid.viewport().update()
        # The visible selection changed with the sheet: refresh listeners once.
        self.selection_changed.emit()

    def _on_sheet_removed(self, index: int, name: str) -> None:
        """Clean up cached selections for removed worksheets."""
        current_sheets = set(self._workbook.sheets)
        dead_keys = [s for s in self._sheet_selections if s not in current_sheets]
        for s in dead_keys:
            self._sheet_selections.pop(s, None)

    def _on_navigate_requested(self, r: int, c: int) -> None:
        """Handle single cell navigation requested from NameBox."""
        self.selection.select_cell(r, c)
        self.grid.reveal(r, c)
        self.grid.viewport().update()

    def _on_range_navigate_requested(self, r1: int, c1: int, r2: int, c2: int) -> None:
        """Handle range navigation requested from NameBox."""
        self.selection.clear()
        self.selection.add_range(SelectionRange(r1, c1, r2, c2))
        self.selection.set_active_cell(r1, c1)
        self.grid.reveal(r1, c1)
        self.grid.viewport().update()

    def defined_name_list(self) -> list[str]:
        """Names usable on the active sheet, for the Name Box dropdown."""
        from atboffice.modules.spreadsheet.models import defined_names

        idx = self._workbook.active_sheet_index
        names = {
            dn.name
            for dn in defined_names.visible(self._workbook)
            if dn.local_sheet_id in (None, idx)
        }
        return sorted(names, key=str.lower)

    def go_to_name(self, name: str) -> bool:
        """Select the range a defined name refers to; an unknown valid name names the selection."""
        from atboffice.modules.spreadsheet.models import defined_names

        wb = self._workbook
        dn = defined_names.lookup(wb, name, self.model.name)
        if dn is None:
            if not defined_names.is_valid_name(name):
                return False
            pr = self.selection.primary_range
            from atboffice.modules.spreadsheet.calc.references import abs_range_name, quote_sheet

            ref = (
                quote_sheet(self.model.name)
                + "!"
                + abs_range_name({"r1": pr.min_r, "c1": pr.min_c, "r2": pr.max_r, "c2": pr.max_c})
            )
            return self.grid.structural_edit(
                "define_name", lambda book: defined_names.set_name(book, name, ref)
            )
        target = defined_names.target_range(dn, *self.selection.active_cell)
        if target is None:
            return False
        sheet_name, r1, c1, r2, c2 = target
        if sheet_name and sheet_name.lower() != self.model.name.lower():
            sheet = wb.get_sheet_by_name(sheet_name)
            if sheet is None:
                return False
            self.set_active_sheet_index(wb.sheet_index(sheet))
        self._on_range_navigate_requested(r1, c1, r2, c2)
        self.formula_bar.name_box.setText(dn.name)
        return True

    # View > Zoom steps, as in Excel 2003's zoom list.
    ZOOM_STEPS = (0.1, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)

    def zoom_in(self) -> None:
        """Next larger zoom step (status bar and ribbon follow grid.zoom_changed)."""
        z = self.grid.zoom
        self.grid.set_zoom(next((s for s in self.ZOOM_STEPS if s > z + 1e-6), self.ZOOM_STEPS[-1]))

    def zoom_out(self) -> None:
        z = self.grid.zoom
        smaller = [s for s in self.ZOOM_STEPS if s < z - 1e-6]
        self.grid.set_zoom(smaller[-1] if smaller else self.ZOOM_STEPS[0])

    def zoom_reset(self) -> None:
        self.grid.set_zoom(1.0)

    def retranslate_ui(self) -> None:
        """Retranslate all UI strings in this view."""
        self.formula_bar.retranslate_ui()
        self.grid.retranslate_ui()
        if hasattr(self, "sheet_tab_bar") and self.sheet_tab_bar is not None:
            self.sheet_tab_bar.retranslate_ui()
        if hasattr(self, "object_layer") and self.object_layer is not None:
            self.object_layer.retranslate_ui()

    # -- clipboard (window Edit commands and the Office Clipboard pane land here) --

    def cut(self) -> None:
        """Cut the selected object or cells."""
        self.grid.cut()

    def copy(self) -> None:
        """Copy the selected object or cells."""
        self.grid.copy()

    def paste(self) -> None:
        """Paste into the selected object or at the active cell."""
        self.grid.paste()
