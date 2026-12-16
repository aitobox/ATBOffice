# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel-shaped Ledger menus (issue 606, L19/L20).

Ledger shares the menu bar with Quire, whose Format menu lists Word commands. This
module hides those in Ledger and adds Excel's Format > Row / Column / Sheet,
Edit > Fill / Go To / Go To Special / Delete Sheet / Move or Copy Sheet,
Insert > Rows / Columns / Worksheet / Cells and File > Print Area, plus the
Borders toolbar pen, eraser and line style and the Chart toolbar commands.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QColorDialog, QComboBox, QMenu, QMessageBox

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

# Word commands of the shared Format menu that Excel has no use for.
WORD_FORMAT_ITEMS = (
    "format_paragraph",
    "bullets",
    "numbering",
    "format_tabs",
    "stylesPane",
    "format_borders",
)

BORDER_STYLES = {
    "border_style_thin": "thin",
    "border_style_medium": "medium",
    "border_style_thick": "thick",
    "border_style_dashed": "dashed",
    "border_style_dotted": "dotted",
    "border_style_double": "double",
}


class LedgerMenus:
    """Handlers for the Excel menu commands; built by :func:`install_ledger_menus`."""

    def __init__(self, window: LedgerWindow) -> None:
        self.w = window

    @property
    def grid(self) -> Any:
        return self.w.spreadsheet_view.grid

    @property
    def tabs(self) -> Any:
        return self.w.spreadsheet_view.sheet_tab_bar

    # -- Edit -------------------------------------------------------------------
    def fill_series(self) -> bool:
        from atboffice.modules.spreadsheet.dialogs import special_dialogs
        from atboffice.modules.spreadsheet.models.special_cells import fill_series

        pr = self.grid.selection.primary_range
        rect = (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
        opts = special_dialogs.ask_series(pr.max_c - pr.min_c >= pr.max_r - pr.min_r, self.w)
        if opts is None:
            return False
        return bool(
            self.w.run_cell_edit(
                lambda: fill_series(self.w.spreadsheet_view.model, rect, **opts) > 0, "fill_series"
            )
        )

    def go_to_special(self) -> bool:
        from atboffice.modules.spreadsheet.dialogs import special_dialogs
        from atboffice.modules.spreadsheet.models.selection_model import SelectionRange
        from atboffice.modules.spreadsheet.models.special_cells import special_cells

        kind = special_dialogs.ask_goto_special(self.w)
        if kind is None:
            return False
        sel = self.grid.selection
        pr = sel.primary_range
        scope = (
            None
            if (pr.min_r, pr.min_c) == (pr.max_r, pr.max_c)
            else (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
        )
        found = special_cells(self.w.spreadsheet_view.model, kind, sel.active_cell, scope)
        if not found:
            QMessageBox.information(self.w, safe_tr("定位条件"), safe_tr("未找到单元格。"))
            return False
        r1, c1, r2, c2 = found[0]
        sel.select_cell(r1, c1)
        if (r2, c2) != (r1, c1):
            sel.extend_to(r2, c2)
            sel.set_active_cell(r1, c1)
        for rect in found[1:]:
            sel.add_range(SelectionRange(*rect))
        sel.set_active_cell(r1, c1)
        self.grid.reveal(r1, c1)
        self.grid.viewport().update()
        return True

    # -- Sheets -----------------------------------------------------------------
    def _active(self) -> int:
        return int(self.w.spreadsheet_view.workbook.active_sheet_index)

    def delete_sheet(self) -> bool:
        return bool(self.tabs.delete_sheet(self._active()))

    def move_copy_sheet(self) -> bool:
        return bool(self.tabs.open_move_copy_dialog(self._active()))

    def rename_sheet(self) -> None:
        self.tabs.start_rename(self._active())

    def tab_color(self) -> None:
        idx = self._active()
        color = QColorDialog.getColor(parent=self.w, title=safe_tr("选择标签颜色"))
        if color.isValid():
            self.tabs.set_tab_color(idx, color)

    # -- Print area -------------------------------------------------------------
    def set_print_area(self, clear: bool = False) -> None:
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup, set_print_setup

        sheet = self.w.spreadsheet_view.model
        pr = self.grid.selection.primary_range

        def mutate(_wb: Any) -> None:
            setup = get_print_setup(sheet)
            setup.print_area = None if clear else (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
            set_print_setup(sheet, setup)

        self.grid.structural_edit("print_area", mutate, cells=False)
        self.w.set_modified(True)

    # -- Text boxes (issue 607, L35) ---------------------------------------------
    def _text_object(self) -> Any:
        layer = self.w.spreadsheet_view.object_layer
        obj = getattr(layer, "selected_object", None)
        return obj if obj is not None and obj.kind in layer.TEXT_KINDS else None

    def format_text_or_cells(self, attr: str, value: Any, cells: Callable[[], Any]) -> Any:
        """B / I / alignment format the selected text box, else the selected cells."""
        obj = self._text_object()
        if obj is None:
            return cells()
        new = (not getattr(obj, attr)) if value is None else value

        def mutate() -> None:
            setattr(obj, attr, new)

        self.w._record_drawing_edit("设置文字格式", mutate)
        return True

    # -- Borders toolbar --------------------------------------------------------
    def set_border_style(self, style: str) -> None:
        self.w.last_border_style = style

    # -- Chart toolbar ----------------------------------------------------------
    def _chart(self) -> Any:
        layer = self.w.spreadsheet_view.object_layer
        obj = getattr(layer, "selected_object", None)
        return obj if obj is not None and obj.kind == "chart" else None

    def _edit_chart(self, label: str, change: Callable[[dict[str, Any]], None]) -> bool:
        chart = self._chart()
        if chart is None:
            QMessageBox.information(self.w, safe_tr("图表"), safe_tr("请先选择一个图表。"))
            return False

        def mutate() -> None:
            data = dict(chart.chart_data or {})
            change(data)
            chart.chart_data = data
            self.w.spreadsheet_view.object_layer.update()

        self.w._record_drawing_edit(label, mutate)
        self.sync_chart_toolbar()
        return True

    def toggle_legend(self) -> bool:
        return self._edit_chart(
            "图例",
            lambda d: d.__setitem__("legend", "r" if d.get("legend", "r") == "none" else "none"),
        )

    def edit_chart_title(self) -> bool:
        """Chart Tools > Layout > Chart Title: edit the selected chart's title undoably."""
        from PySide6.QtWidgets import QInputDialog

        chart = self._chart()
        if chart is None:
            QMessageBox.information(self.w, safe_tr("图表"), safe_tr("请先选择一个图表。"))
            return False
        cur = str((chart.chart_data or {}).get("title") or "")
        text, ok = QInputDialog.getText(self.w, safe_tr("图表标题"), safe_tr("图表标题:"), text=cur)
        if not ok:
            return False
        new_title = text.strip()

        def mutate(d: dict[str, Any]) -> None:
            d["title"] = new_title
            if new_title:
                chart.name = new_title

        return self._edit_chart("图表标题", mutate)

    def edit_axis_titles(self) -> bool:
        """Chart Tools > Layout > Axis Titles: set category (X) and value (Y) axis titles."""
        from PySide6.QtWidgets import QInputDialog

        chart = self._chart()
        if chart is None:
            QMessageBox.information(self.w, safe_tr("图表"), safe_tr("请先选择一个图表。"))
            return False
        ax = dict((chart.chart_data or {}).get("ax") or {})
        x_cur = str((ax.get("c") or {}).get("title") or "")
        y_cur = str((ax.get("v") or {}).get("title") or "")
        x_txt, ok_x = QInputDialog.getText(
            self.w, safe_tr("坐标轴标题"), safe_tr("分类(X)轴标题:"), text=x_cur
        )
        if not ok_x:
            return False
        y_txt, ok_y = QInputDialog.getText(
            self.w, safe_tr("坐标轴标题"), safe_tr("数值(Y)轴标题:"), text=y_cur
        )
        if not ok_y:
            return False

        def mutate(d: dict[str, Any]) -> None:
            new_ax = dict(d.get("ax") or {})
            cx = dict(new_ax.get("c") or {})
            vx = dict(new_ax.get("v") or {})
            cx["title"] = x_txt.strip()
            vx["title"] = y_txt.strip()
            new_ax["c"] = cx
            new_ax["v"] = vx
            d["ax"] = new_ax

        return self._edit_chart("坐标轴标题", mutate)

    def toggle_data_labels(self) -> bool:
        """Chart Tools > Layout > Data Labels: toggle value data labels undoably."""

        def mutate(d: dict[str, Any]) -> None:
            new_val = not bool(d.get("labels", False))
            d["labels"] = new_val
            if new_val and not d.get("lblKind"):
                d["lblKind"] = "value"

        return self._edit_chart("数据标签", mutate)

    def toggle_gridlines(self) -> bool:
        """Chart Tools > Layout > Gridlines: toggle major Y gridlines undoably."""

        def mutate(d: dict[str, Any]) -> None:
            new_val = not bool(d.get("gridY", True))
            d["gridY"] = new_val
            new_ax = dict(d.get("ax") or {})
            vx = dict(new_ax.get("v") or {})
            if new_val:
                vx["grid"] = {"c": "#D9D9D9", "w": 0.75}
            else:
                vx.pop("grid", None)
            new_ax["v"] = vx
            d["ax"] = new_ax

        return self._edit_chart("网格线", mutate)

    def toggle_data_table(self) -> bool:
        return self._edit_chart(
            "数据表", lambda d: d.__setitem__("dataTable", not d.get("dataTable", False))
        )

    def plot_by(self, rows: bool) -> bool:
        from atboffice.modules.spreadsheet.tools.chart_builder import refresh_chart_data

        view = self.w.spreadsheet_view

        def change(data: dict[str, Any]) -> None:
            source = dict(data.get("source") or {})
            if not source:
                return
            source["series_in"] = "rows" if rows else "columns"
            data["source"] = source
            data["series"] = []
            refresh_chart_data(data, view.workbook, view.model)

        return self._edit_chart("按行" if rows else "按列", change)

    def sync_chart_toolbar(self, *_args: Any) -> None:
        """Check states and the object list of the Chart toolbar."""
        reg = self.w.action_registry
        chart = self._chart()
        data = (chart.chart_data or {}) if chart is not None else {}
        source = data.get("source") or {}
        reg.set_checked("chart_legend", chart is not None and data.get("legend", "r") != "none")
        reg.set_checked("chart_data_labels", chart is not None and bool(data.get("labels", False)))
        reg.set_checked("chart_gridlines", chart is not None and bool(data.get("gridY", True)))
        reg.set_checked("chart_data_table", bool(data.get("dataTable")))
        reg.set_checked("chart_by_row", source.get("series_in") == "rows")
        reg.set_checked("chart_by_col", bool(source) and source.get("series_in") != "rows")
        combo = self._objects_combo()
        if combo is None:
            return
        charts = [o for o in self.w.spreadsheet_view.model.drawings if o.kind == "chart"]
        combo.blockSignals(True)
        combo.clear()
        for obj in charts:
            combo.addItem(obj.name, obj.id)
        if chart is not None:
            combo.setCurrentIndex(combo.findData(chart.id))
        combo.blockSignals(False)

    def _objects_combo(self) -> QComboBox | None:
        tb = self.w.toolbars.get("chart")
        return tb.findChild(QComboBox, "Ledger_ChartObjects") if tb is not None else None

    def select_chart_object(self, index: int) -> None:
        combo = self._objects_combo()
        if combo is None or index < 0:
            return
        oid = combo.itemData(index)
        layer = self.w.spreadsheet_view.object_layer
        for obj in self.w.spreadsheet_view.model.drawings:
            if obj.id == oid:
                layer.select_object(obj)
                break


def _ensure(reg: Any, window: Any, aid: str, label: str, tip: str = "", **kw: Any) -> Any:
    if reg.get_spec(aid) is None:
        reg.register_action(ActionSpec(id=aid, label=label, tip=tip, **kw), parent=window)
    return reg.get_action(aid)


def install_ledger_menus(window: LedgerWindow) -> LedgerMenus:
    """Add the Excel menu entries and toolbar commands to ``window``."""
    lm = LedgerMenus(window)
    reg = window.action_registry
    grid = window.spreadsheet_view.grid
    tabs = window.spreadsheet_view.sheet_tab_bar
    menus = getattr(window.menu_bar, "menu_map", {})

    for aid in WORD_FORMAT_ITEMS:
        act = reg.get_action(aid)
        if act is not None:
            act.setVisible(False)

    handlers: dict[str, Callable[[], Any]] = {
        "fillDown": grid.fill_down,
        "fillRight": grid.fill_right,
        "fillSeries": lm.fill_series,
        "goToSpecial": lm.go_to_special,
        "deleteSheet": lm.delete_sheet,
        "moveCopySheet": lm.move_copy_sheet,
        "insertRowsMenu": grid.insert_selected_rows,
        "insertColsMenu": grid.insert_selected_cols,
        "insertWorksheet": tabs.insert_sheet,
        "insertCellsMenu": grid.insert_cells_dialog,
        "rowHeight": grid.set_row_height_dialog,
        "rowAutoFit": grid.autofit_selected_rows,
        "rowHide": grid.hide_selected_rows,
        "rowUnhide": grid.unhide_selected_rows,
        "colWidth": grid.set_col_width_dialog,
        "colAutoFit": grid.autofit_selected_cols,
        "colHide": grid.hide_selected_cols,
        "colUnhide": grid.unhide_selected_cols,
        "colStandardWidth": grid.set_standard_col_width_dialog,
        "sheetRename": lm.rename_sheet,
        "sheetHide": lambda: tabs.hide_sheet(lm._active()),
        "sheetUnhide": tabs.unhide_sheet,
        "sheetTabColor": lm.tab_color,
        "setPrintArea": lm.set_print_area,
        "clearPrintArea": lambda: lm.set_print_area(clear=True),
        "chart_title": lm.edit_chart_title,
        "chart_axis_titles": lm.edit_axis_titles,
        "chart_legend": lm.toggle_legend,
        "chart_data_labels": lm.toggle_data_labels,
        "chart_data_table": lm.toggle_data_table,
        "chart_gridlines": lm.toggle_gridlines,
        "chart_by_row": lambda: lm.plot_by(True),
        "chart_by_col": lambda: lm.plot_by(False),
        "drawBorder": lambda: window.set_border_pen("draw"),
        "eraseBorder": lambda: window.set_border_pen("erase"),
    }
    handlers.update(
        {
            "bold": lambda: lm.format_text_or_cells("text_bold", None, window._toggle_bold),
            "italic": lambda: lm.format_text_or_cells("text_italic", None, window._toggle_italic),
            "alignLeft": lambda: lm.format_text_or_cells(
                "text_align", "left", lambda: window.set_horizontal_alignment("left")
            ),
            "alignCenter": lambda: lm.format_text_or_cells(
                "text_align", "center", lambda: window.set_horizontal_alignment("center")
            ),
            "alignRight": lambda: lm.format_text_or_cells(
                "text_align", "right", lambda: window.set_horizontal_alignment("right")
            ),
        }
    )
    for aid, style in BORDER_STYLES.items():
        handlers[aid] = lambda s=style: lm.set_border_style(s)

    layout: list[tuple[str, str | None, list[tuple[str, str, str]]]] = [
        (
            "edit",
            "填充(&I)",
            [
                ("fillDown", "向下填充(&D)", ""),
                ("fillRight", "向右填充(&R)", ""),
                ("fillSeries", "序列(&S)...", ""),
            ],
        ),
        (
            "edit",
            None,
            [
                ("goTo", "定位(&G)...", "Ctrl+G"),
                ("goToSpecial", "定位条件(&S)...", ""),
                ("deleteSheet", "删除工作表(&L)", ""),
                ("moveCopySheet", "移动或复制工作表(&M)...", ""),
            ],
        ),
        (
            "insert",
            None,
            [
                ("insertCellsMenu", "单元格(&E)...", ""),
                ("insertRowsMenu", "行(&R)", ""),
                ("insertColsMenu", "列(&C)", ""),
                ("insertWorksheet", "工作表(&W)", ""),
            ],
        ),
        (
            "format",
            "行(&R)",
            [
                ("rowHeight", "行高(&E)...", ""),
                ("rowAutoFit", "最适合的行高(&A)", ""),
                ("rowHide", "隐藏(&H)", ""),
                ("rowUnhide", "取消隐藏(&U)", ""),
            ],
        ),
        (
            "format",
            "列(&C)",
            [
                ("colWidth", "列宽(&W)...", ""),
                ("colAutoFit", "最适合的列宽(&A)", ""),
                ("colHide", "隐藏(&H)", ""),
                ("colUnhide", "取消隐藏(&U)", ""),
                ("colStandardWidth", "标准列宽(&S)...", ""),
            ],
        ),
        (
            "format",
            "工作表(&H)",
            [
                ("sheetRename", "重命名(&R)", ""),
                ("sheetHide", "隐藏(&H)", ""),
                ("sheetUnhide", "取消隐藏(&U)...", ""),
                ("sheetTabColor", "工作表标签颜色(&T)...", ""),
            ],
        ),
        (
            "file",
            "打印区域(&T)",
            [("setPrintArea", "设置打印区域(&S)", ""), ("clearPrintArea", "取消打印区域(&C)", "")],
        ),
    ]
    submenus: list[tuple[QMenu, str]] = []
    for menu_key, sub_label, items in layout:
        menu = menus.get(menu_key)
        if menu is None:
            continue
        target = menu
        if sub_label is not None:
            target = QMenu(safe_tr(sub_label), menu)
            submenus.append((target, sub_label))
            first = menu.actions()[0] if menu_key == "format" and menu.actions() else None
            if first is not None:
                menu.insertMenu(first, target)
            else:
                menu.addSeparator()
                menu.addMenu(target)
        else:
            target.addSeparator()
        for aid, label, keys in items:
            act = _ensure(reg, window, aid, label)
            if act is None:
                continue
            if keys and act.shortcut().isEmpty():
                act.setShortcut(keys)
                window.addAction(act)
            target.addAction(act)
    for aid, handler in handlers.items():
        _ensure(reg, window, aid, aid)
        reg.set_handler(aid, handler)
    group = reg.get_action("draw_group")
    if group is not None:
        group.setEnabled(False)  # needs two selected shapes
    for aid in ("drawBorder", "eraseBorder"):
        act = reg.get_action(aid)
        if act is not None:
            act.setCheckable(True)
    combo = lm._objects_combo()
    if combo is not None:
        combo.activated.connect(lm.select_chart_object)
    window.spreadsheet_view.object_layer.object_selected.connect(lm.sync_chart_toolbar)
    lm.submenus = submenus  # type: ignore[attr-defined]
    return lm
