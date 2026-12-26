# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger dedicated spreadsheet window with Excel 2003 Luna menus, formula bar, and status bar."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QComboBox, QDialog, QMessageBox, QWidget

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.core.search import SearchController, SpreadsheetSearchAdapter
from atboffice.modules.spreadsheet.models.excel_units import set_screen_scale
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.fullscreen_bar import CloseFullScreenBar
from atboffice.ui.components.status_bar import StatusBar
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.dialogs.find_replace_dialog import FindReplaceDialog
from atboffice.ui.shell.base_window import BaseOfficeWindow, UnsupportedSaveFormatError
from atboffice.ui.shell.ledger_auditing import LedgerAuditingMixin
from atboffice.ui.shell.ledger_common import (  # noqa: F401  re-exported
    _cell_edit,
)
from atboffice.ui.shell.ledger_data import LedgerDataMixin
from atboffice.ui.shell.ledger_formatting import LedgerFormattingMixin, locale_currency_format
from atboffice.ui.shell.ledger_objects import LedgerObjectsMixin
from atboffice.ui.shell.ledger_options import LedgerOptionsMixin, saved_ledger_options
from atboffice.ui.shell.ledger_ribbon_tools import style_objects
from atboffice.ui.shell.ledger_toolbars import (
    build_ledger_toolbars,
    retranslate_ledger_toolbars,
)
from atboffice.ui.shell.mac_menu import MacMenuBar, setup_mac_menu

logger = logging.getLogger(__name__)


class LedgerWindow(
    LedgerOptionsMixin,
    LedgerFormattingMixin,
    LedgerAuditingMixin,
    LedgerDataMixin,
    LedgerObjectsMixin,
    BaseOfficeWindow,
):
    """Dedicated spreadsheet window embedding SpreadsheetView with Excel 2003 styling."""

    recovery_suffix = ".xlsx"

    def __init__(
        self,
        file_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self.app_name = "ATBOffice Ledger"
        self.app_type = "ledger"
        super().__init__(parent)
        self.resize(1360, 840)
        set_screen_scale(self.devicePixelRatioF())  # columns are sized as Excel's here

        # 1. Action Registry command bus
        self.action_registry = ActionRegistry(self)
        self._bind_action_handlers()

        # 2. Embed SpreadsheetView
        self.spreadsheet_view = SpreadsheetView(parent=self)
        self.setCentralWidget(self.spreadsheet_view)
        self.formula_bar = self.spreadsheet_view.formula_bar

        # Search Controller & Adapter
        self.search_controller = SearchController(self)
        self.search_adapter = SpreadsheetSearchAdapter(
            model=self.spreadsheet_view.model,
            selection=self.spreadsheet_view.selection,
            spreadsheet_view=self.spreadsheet_view,
            edit_runner=lambda mutate, action: self.run_cell_edit(mutate, action),
        )
        self.search_controller.set_adapter(self.search_adapter)
        self._find_replace_dialog: FindReplaceDialog | None = None
        self._watch_window: Any | None = None

        # 3. Setup native macOS menu bar
        self.menu_bar: MacMenuBar = setup_mac_menu(self)

        # 4. Initialize universal TaskPaneDock
        self.init_task_pane_dock(safe_tr("工作簿"))
        self._setup_ledger_task_panes()

        # 5. Setup Office 2003 Luna toolbars
        self._setup_toolbars()

        # 5.1 Full Screen Bar and View Mode State
        self.is_read_only_import: bool = False
        #: Opened read-only because the person did not give the password to modify (#782).
        self.write_reserved_read_only: bool = False
        self._is_fullscreen_mode: bool = False
        self._prev_view_mode: str = "normal"
        self._saved_toolbars_visible: list[tuple[Any, bool]] = []
        self._saved_formula_bar_visible: bool = True
        self.fullscreen_bar = CloseFullScreenBar(parent=self)
        self.fullscreen_bar.close_full_screen_requested.connect(self.exit_full_screen)

        # 5.2 Setup AutoCalculate status bar, view buttons, and zoom slider
        self.status_bar = StatusBar(self)
        self.setStatusBar(self.status_bar)
        self.status_bar.add_view_buttons(
            [
                ("normal", "normalGrid", "普通视图", self.set_normal_view, True),
                ("page_layout", "printView", "页面布局", self.set_page_layout_view, True),
                ("page_break", "pageBreakView", "分页预览", self.set_page_break_view, True),
            ]
        )
        grid = getattr(self.spreadsheet_view, "grid", None)
        zc = self.status_bar.add_zoom_control(min_pct=10, max_pct=400, step_pct=10)
        if grid is not None:
            if hasattr(grid, "set_zoom"):
                zc.zoom_changed.connect(grid.set_zoom)
            if hasattr(grid, "zoom_changed"):
                grid.zoom_changed.connect(zc.set_zoom)
            zc.set_zoom(float(getattr(grid, "zoom", 1.0) or 1.0))
        zc.zoom_dialog_requested.connect(self.show_zoom_dialog)
        self._sync_status_view_buttons(getattr(grid, "view_mode", "normal"))

        # 6. Connect spreadsheet selection and mode signals to status bar & dirty hook
        self.spreadsheet_view.selection_changed.connect(self._update_spreadsheet_status)
        self.spreadsheet_view.active_cell_changed.connect(self._update_spreadsheet_status)
        self.spreadsheet_view.editor_controller.mode_changed.connect(self.status_bar.set_mode)
        self.spreadsheet_view.editor_controller.cell_committed.connect(
            lambda *_: self.set_modified(True)
        )
        self.spreadsheet_view.editor_controller.cell_committed.connect(
            lambda *_: self.check_circular_references()
        )

        # 7. Load file or set initial document title
        if file_path is not None:
            p = Path(file_path)
            if p.exists() or p.is_symlink():
                self.open_file(p)
            else:
                self.current_file_path = p.resolve()
                self.update_window_title()
        else:
            from atboffice.core.settings import get_app_settings

            settings = get_app_settings()
            def_family, def_size = settings.get_default_font()
            show_grid = bool(settings.get_value("edit/show_gridlines", True))
            wb = self.spreadsheet_view.workbook
            sheets = wb.sheets if wb is not None else [self.spreadsheet_view.model]
            for sh in sheets:
                sh.default_font_family = def_family
                sh.default_font_size = def_size
                sh.view_state.show_grid_lines = show_grid
            if wb is not None:
                self.apply_new_workbook_options(wb, saved_ledger_options())
            self.spreadsheet_view.grid.viewport().update()
            self.update_window_title()

        # 8. Ledger menu/toolbar commands (menu ID reconciliation, Clear, Name, ...)
        from atboffice.ui.shell.ledger_commands import bind_ledger_commands

        self.ledger_commands = bind_ledger_commands(self)
        # Excel-shaped menus, Borders pen/eraser/line style and Chart toolbar (issue 606).
        from atboffice.ui.shell.ledger_menus import install_ledger_menus

        self.ledger_menus = install_ledger_menus(self)
        from atboffice.ui.shell.ledger_ribbon_commands import install_ledger_ribbon_commands

        self.side_by_side = install_ledger_ribbon_commands(self)
        from atboffice.ui.shell.ledger_ribbon_tools import install_ledger_ribbon_tools

        install_ledger_ribbon_tools(self)
        from atboffice.ui.shell.ledger_object_tools import install_ledger_object_tools

        install_ledger_object_tools(self)
        from atboffice.ui.shell.ledger_content_tools import install_ledger_content_tools

        install_ledger_content_tools(self)
        from atboffice.ui.shell.ledger_design_tools import install_ledger_design_tools
        from atboffice.ui.shell.ledger_workbook_tools import install_ledger_workbook_tools

        install_ledger_design_tools(self)
        install_ledger_workbook_tools(self)
        self.action_registry.set_session_provider(self._command_session_id)
        self.action_registry.action_triggered.connect(self._after_command_action)
        # Tools > Options re-apply in every new window (issue 603).
        self.apply_ledger_options(saved_ledger_options(), startup=True)
        for aid, shortcut in (
            ("data_filter", "Ctrl+Shift+L"),
            ("insertWorksheet", "Shift+F11"),
        ):
            act = self.action_registry.get_action(aid)
            if act is not None:
                act.setShortcut(shortcut)
                self.addAction(act)
        self._sync_view_option_actions()
        self._setup_ledger_context_pane()
        self.attach_undo_history()
        self.bind_undo_service()
        from atboffice.ui.shell.ledger_protection import bind_protected_commands

        bind_protected_commands(self)

        self.set_modified(False)
        self.menu_bar.retranslate_ui()
        # Menus and toolbars offer only the commands this window implements.
        self.action_registry.hide_unhandled_actions()
        if self.is_ribbon_mode():
            self._sync_theme_chrome(self.current_theme, self.current_style)

    def build_ribbon_spec(self) -> Any:
        """Lazily build the declarative Paper 2016 Ribbon specification for Ledger."""
        from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec

        return build_ledger_ribbon_spec(self)

    def _setup_ledger_context_pane(self) -> None:
        """Register RB.follow contextual tool panes for charts, pictures, and drawings."""
        from atboffice.ui.panes.context_tools_pane import ContextToolSection, ContextToolSet

        sets = [
            ContextToolSet(
                set_id="chart",
                title="图表工具",
                sections=(
                    ContextToolSection(
                        "图表类型",
                        (
                            "chart_type_column",
                            "chart_type_line",
                            "chart_type_pie",
                            "chart_type_bar",
                        ),
                    ),
                    ContextToolSection(
                        "设计与格式",
                        ("chartWizard", "formatObject", "bringToFront", "sendToBack"),
                    ),
                ),
            ),
            ContextToolSet(
                set_id="picture",
                title="图片工具",
                sections=(
                    ContextToolSection(
                        "对象与排列",
                        ("formatObject", "bringToFront", "sendToBack", "insertPicture"),
                    ),
                ),
            ),
            ContextToolSet(
                set_id="drawing",
                title="绘图工具",
                sections=(
                    ContextToolSection("插入形状", ("insertShape", "insertTextBox")),
                    ContextToolSection(
                        "格式与排列",
                        ("formatObject", "bringToFront", "sendToBack"),
                    ),
                ),
            ),
        ]
        self.init_context_pane_follow(sets)

    def _bind_action_handlers(self) -> None:
        """Bind window callbacks to core action IDs in ActionRegistry."""
        self.action_registry.set_handler("new", self.new_file)
        self.action_registry.set_handler("open", self.open_file_dialog)
        self.action_registry.set_handler("save", self.save_file)
        self.action_registry.set_handler("properties", self.show_document_properties_dialog)
        self.action_registry.set_handler("taskPane", self.toggle_task_pane)
        self.action_registry.set_handler("watchPane", self.open_watch_pane)
        self.action_registry.set_handler("watch_window_pane", self.open_watch_pane)
        self.action_registry.set_handler("cut", self.cut)
        self.action_registry.set_handler("copy", self.copy)
        self.action_registry.set_handler("paste", self.paste)
        self.action_registry.set_handler("pasteSpecial", self.paste_special)
        self.action_registry.set_handler("undo", self.undo)
        self.action_registry.set_handler("redo", self.redo)
        self.action_registry.set_handler("bold", self._toggle_bold)
        self.action_registry.set_handler("italic", self._toggle_italic)
        self.action_registry.set_handler("underline", self._toggle_underline)
        self.action_registry.set_handler("format_cells", self.format_cells)
        self.action_registry.set_handler("find", self.open_find_dialog)
        self.action_registry.set_handler("replace", self.open_replace_dialog)
        self.action_registry.set_handler("view_normal", self.set_normal_view)
        self.action_registry.set_handler("view_page_break", self.set_page_break_view)
        self.action_registry.set_handler("view_fullscreen", self.toggle_fullscreen)

        # Standard toolbar actions
        self.action_registry.set_handler("autoSum", self.auto_sum)
        self.action_registry.set_handler("autoSum_sum", lambda: self.auto_sum("SUM"))
        self.action_registry.set_handler("autoSum_average", lambda: self.auto_sum("AVERAGE"))
        self.action_registry.set_handler("autoSum_count", lambda: self.auto_sum("COUNT"))
        self.action_registry.set_handler("autoSum_max", lambda: self.auto_sum("MAX"))
        self.action_registry.set_handler("autoSum_min", lambda: self.auto_sum("MIN"))
        self.action_registry.set_handler("autoSum_more", self.open_function_wizard)
        self.action_registry.set_handler("sortAsc", lambda: self.quick_sort(desc=False))
        self.action_registry.set_handler("sortDesc", lambda: self.quick_sort(desc=True))
        self.action_registry.set_handler("tb_drawing", self.toggle_drawing_toolbar)
        self.action_registry.set_handler("chartWizard", self.chart_wizard)
        self.action_registry.set_handler("formatPainter", self.toggle_format_painter)
        self.action_registry.set_handler("hyperlink", self.insert_hyperlink)
        self.action_registry.set_handler("print", self.print_workbook)
        self.action_registry.set_handler("printPreview", self.print_preview)
        self.action_registry.set_handler("spelling", self.check_spelling)
        self.action_registry.set_handler("research", lambda: self.open_research())
        self.action_registry.set_handler("thesaurus", lambda: self.open_research("thesaurus"))
        self.action_registry.set_handler("help", self.show_about)

        # Formatting toolbar actions
        self.action_registry.set_handler("alignLeft", lambda: self.set_horizontal_alignment("left"))
        self.action_registry.set_handler(
            "alignCenter", lambda: self.set_horizontal_alignment("center")
        )
        self.action_registry.set_handler(
            "alignRight", lambda: self.set_horizontal_alignment("right")
        )
        self.action_registry.set_handler("mergeCenter", self.toggle_merge_and_center)
        self.action_registry.set_handler(
            "currencyStyle", lambda: self.apply_number_format(locale_currency_format())
        )
        self.action_registry.set_handler("percentStyle", lambda: self.apply_number_format("0%"))
        self.action_registry.set_handler("commaStyle", lambda: self.apply_number_format("#,##0.00"))
        self.action_registry.set_handler("incDecimal", lambda: self.change_decimal_places(1))
        self.action_registry.set_handler("decDecimal", lambda: self.change_decimal_places(-1))
        self.action_registry.set_handler("incIndent", lambda: self.change_cell_indent(1))
        self.action_registry.set_handler("decIndent", lambda: self.change_cell_indent(-1))
        self.action_registry.set_handler("bordersApply", lambda: self.apply_border_preset("all"))
        self.action_registry.set_handler(
            "border_bottom", lambda: self.apply_border_preset("bottom")
        )
        self.action_registry.set_handler("border_top", lambda: self.apply_border_preset("top"))
        self.action_registry.set_handler("border_left", lambda: self.apply_border_preset("left"))
        self.action_registry.set_handler("border_right", lambda: self.apply_border_preset("right"))
        self.action_registry.set_handler("border_none", lambda: self.apply_border_preset("none"))
        self.action_registry.set_handler("border_all", lambda: self.apply_border_preset("all"))
        self.action_registry.set_handler(
            "border_thick_box", lambda: self.apply_border_preset("thickOutline")
        )
        self.action_registry.set_handler(
            "border_bottom_double", lambda: self.apply_border_preset("bottomDouble")
        )

        # Borders toolbar actions
        self.action_registry.set_handler(
            "bordersPalette", lambda: self.apply_border_preset("outline")
        )
        self.action_registry.set_handler(
            "border_pal_none", lambda: self.apply_border_preset("none")
        )
        self.action_registry.set_handler(
            "border_pal_bottom", lambda: self.apply_border_preset("bottom")
        )
        self.action_registry.set_handler("border_pal_top", lambda: self.apply_border_preset("top"))
        self.action_registry.set_handler("border_pal_all", lambda: self.apply_border_preset("all"))
        self.action_registry.set_handler(
            "border_pal_outside", lambda: self.apply_border_preset("outline")
        )
        self.action_registry.set_handler(
            "border_pal_thick", lambda: self.apply_border_preset("thickOutline")
        )
        self.action_registry.set_handler("borderNone", lambda: self.apply_border_preset("none"))
        self.action_registry.set_handler(
            "borderOutline", lambda: self.apply_border_preset("outline")
        )
        self.action_registry.set_handler(
            "borderThickOutline", lambda: self.apply_border_preset("thickOutline")
        )
        self.action_registry.set_handler("border_color_auto", lambda: self.apply_border_color(None))
        self.action_registry.set_handler(
            "border_color_black", lambda: self.apply_border_color("#000000")
        )
        self.action_registry.set_handler(
            "border_color_red", lambda: self.apply_border_color("#FF0000")
        )
        self.action_registry.set_handler(
            "border_color_blue", lambda: self.apply_border_color("#0000FF")
        )
        self.action_registry.set_handler(
            "border_color_gray", lambda: self.apply_border_color("#808080")
        )

        # Auditing & Reviewing toolbar actions
        self.action_registry.set_handler("traceError", self.trace_error)
        self.action_registry.set_handler("tracePrecedents", self.trace_precedents)
        self.action_registry.set_handler("traceDependents", self.trace_dependents)
        self.action_registry.set_handler("removeArrows", self.remove_arrows)
        self.action_registry.set_handler("insertComment", self.insert_comment)
        self.action_registry.set_handler("validation", self.data_validation)
        self.action_registry.set_handler("validation_dlg", self.data_validation)
        self.action_registry.set_handler("circleInvalid", self.circle_invalid)
        self.action_registry.set_handler("clearCircles", self.clear_circles)
        self.action_registry.set_handler("watchWindow", self.watch_window)
        self.action_registry.set_handler("evaluateFormula", self.evaluate_formula)
        self.action_registry.set_handler("goalSeek", self.open_goal_seek)
        self.action_registry.set_handler("tools_goal_seek", self.open_goal_seek)
        self.action_registry.set_handler("solver", self.open_solver)
        self.action_registry.set_handler("tools_solver", self.open_solver)
        self.action_registry.set_handler("rev_insertComment", self.insert_comment)
        self.action_registry.set_handler("showHideComment", self.show_hide_comment)
        self.action_registry.set_handler("deleteComment", self.delete_comment)
        self.action_registry.set_handler("showComments", self.toggle_show_all_comments)

        # List & Chart actions
        self.action_registry.set_handler("insertRows", self.insert_rows)
        self.action_registry.set_handler("insertCols", self.insert_columns)
        self.action_registry.set_handler("deleteRows", self.delete_rows)
        self.action_registry.set_handler("deleteCols", self.delete_columns)
        self.action_registry.set_handler(
            "sortDlg", lambda: self.spreadsheet_view.grid.open_sort_dialog()
        )
        self.action_registry.set_handler("autoFilter", self.toggle_auto_filter)
        self.action_registry.set_handler("convertToRange", self.convert_table_to_range)
        self.action_registry.set_handler("totalRow", self.toggle_total_row)
        self.action_registry.set_handler("formatObject", self.format_selected_object)
        self.action_registry.set_handler("chart_type_column", lambda: self.set_chart_type("column"))
        self.action_registry.set_handler("chart_type_line", lambda: self.set_chart_type("line"))
        self.action_registry.set_handler("chart_type_pie", lambda: self.set_chart_type("pie"))
        self.action_registry.set_handler("chart_type_bar", lambda: self.set_chart_type("bar"))
        self.action_registry.set_handler("chart_type_area", lambda: self.set_chart_type("area"))
        self.action_registry.set_handler(
            "chart_type_scatter", lambda: self.set_chart_type("scatter")
        )
        self.action_registry.set_handler("chart_type_radar", lambda: self.set_chart_type("radar"))
        self.action_registry.set_handler("data_pivottable", self.open_pivot_wizard)
        self.action_registry.set_handler("pivotTable", self.open_pivot_wizard)
        self.action_registry.set_handler("pivot_fields_pane", self.open_pivot_fields_pane)

        from atboffice.ui.icons import get_office_icon

        self.action_registry.register_action(
            ActionSpec(
                id="insertPivotChart",
                label="插入数据透视图",
                icon=get_office_icon("chart"),
                tip="根据当前数据透视表创建链接的数据透视图",
                handler=self.insert_pivot_chart,
            ),
            parent=self,
        )

        if self.action_registry.get_spec("goTo") is None:
            self.action_registry.register_action(
                ActionSpec(id="goTo", label="定位(&G)...", tip="定位到单元格或名称"), parent=self
            )
        self.action_registry.set_handler("goTo", self.open_goto_dialog)

        self.action_registry.register_action(
            ActionSpec(
                id="sheet_zoom",
                label="显示比例",
                icon=get_office_icon("zoom"),
                tip="设置工作表的显示比例",
                handler=self.show_zoom_dialog,
            ),
            parent=self,
        )

        for aid, label, tip, icon, handler, checkable in (
            (
                "increaseFont",
                "增大字号",
                "增大选定单元格的字体大小",
                "growFont",
                lambda: self.step_font_size(1),
                False,
            ),
            (
                "decreaseFont",
                "减小字号",
                "减小选定单元格的字体大小",
                "shrinkFont",
                lambda: self.step_font_size(-1),
                False,
            ),
            (
                "alignTop",
                "顶端对齐",
                "将文本对齐到单元格顶部",
                "alignTop",
                lambda: self.set_vertical_alignment("top"),
                True,
            ),
            (
                "alignMiddle",
                "垂直居中",
                "将文本垂直居中于单元格",
                "alignMiddle",
                lambda: self.set_vertical_alignment("center"),
                True,
            ),
            (
                "alignBottom",
                "底端对齐",
                "将文本对齐到单元格底部",
                "alignBottom",
                lambda: self.set_vertical_alignment("bottom"),
                True,
            ),
            (
                "wrapText",
                "自动换行",
                "将过长文本自动换到下一行显示",
                "wrapText",
                self.toggle_wrap_text,
                True,
            ),
            (
                "deleteCellsMenu",
                "删除",
                "删除单元格、行或列",
                "delete",
                lambda: self.spreadsheet_view.grid.delete_cells_dialog(),
                False,
            ),
            (
                "view_page_layout",
                "页面布局",
                "切换到页面布局视图",
                "printView",
                self.set_page_layout_view,
                True,
            ),
            (
                "view_gridlines",
                "网格线",
                "显示或隐藏单元格网格线",
                "grid",
                self.toggle_gridlines,
                True,
            ),
            (
                "view_formula_bar",
                "编辑栏",
                "显示或隐藏编辑栏",
                "fx",
                self.toggle_formula_bar,
                True,
            ),
            (
                "view_headers",
                "标题",
                "显示或隐藏行号和列标",
                "headingRows",
                self.toggle_headers,
                True,
            ),
            (
                "zoom100",
                "100%",
                "将工作表显示比例重置为 100%",
                "zoom",
                lambda: self._apply_zoom("100%"),
                False,
            ),
            (
                "zoomSelection",
                "缩放到选定区域",
                "缩放工作表以使当前选定区域充满整个窗口",
                "autofit",
                lambda: self._apply_zoom("选定区域"),
                False,
            ),
            (
                "chart_title",
                "图表标题",
                "编辑所选图表的标题文本",
                "textbox",
                lambda: self.ledger_menus.edit_chart_title(),
                False,
            ),
            (
                "chart_axis_titles",
                "坐标轴标题",
                "编辑分类轴和数值轴标题",
                "editText",
                lambda: self.ledger_menus.edit_axis_titles(),
                False,
            ),
            (
                "chart_data_labels",
                "数据标签",
                "显示或隐藏图表系列数据标签",
                "labels",
                lambda: self.ledger_menus.toggle_data_labels(),
                True,
            ),
            (
                "chart_gridlines",
                "网格线",
                "显示或隐藏图表主要网格线",
                "grid",
                lambda: self.ledger_menus.toggle_gridlines(),
                True,
            ),
            (
                "formula_cat_financial",
                "财务",
                "浏览并插入财务函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
            (
                "formula_cat_logical",
                "逻辑",
                "浏览并插入逻辑函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
            (
                "formula_cat_text",
                "文本",
                "浏览并插入文本函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
            (
                "formula_cat_datetime",
                "日期和时间",
                "浏览并插入日期和时间函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
            (
                "formula_cat_lookup",
                "查找与引用",
                "浏览并插入查找与引用函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
            (
                "formula_cat_math",
                "数学和三角函数",
                "浏览并插入数学和三角函数",
                "fx",
                self.open_function_wizard,
                False,
            ),
        ):
            if self.action_registry.get_spec(aid) is None:
                self.action_registry.register_action(
                    ActionSpec(
                        id=aid,
                        label=label,
                        tip=tip,
                        checkable=checkable,
                        icon=get_office_icon(icon),
                    ),
                    parent=self,
                )
            self.action_registry.set_handler(aid, handler)

        # Drawing toolbar actions
        self.action_registry.set_handler("bringToFront", self.bring_to_front)
        self.action_registry.set_handler("sendToBack", self.send_to_back)
        self.action_registry.set_handler("insertShape", self.choose_shape)
        self.action_registry.set_handler("insertTextBox", lambda: self.insert_textbox(draw=True))
        self.action_registry.set_handler("insertPicture", self.insert_picture)
        self.action_registry.set_handler("insertWordArt", self.open_wordart_gallery)
        self.action_registry.set_handler("wordartGallery", self.open_wordart_gallery)

        # Phase 6 dialog actions
        self.action_registry.set_handler("insertChart", self.open_chart_wizard)
        self.action_registry.set_handler("insert_chart", self.open_chart_wizard)
        self.action_registry.set_handler("textToColumns", self.open_text_to_columns_wizard)
        self.action_registry.set_handler("removeDuplicates", self.remove_duplicates)
        self.action_registry.set_handler("data_text_to_columns", self.open_text_to_columns_wizard)
        self.action_registry.set_handler("subtotals", self.open_subtotal_dialog)
        self.action_registry.set_handler("data_subtotals", self.open_subtotal_dialog)
        self.action_registry.set_handler("consolidate", self.open_consolidate_dialog)
        self.action_registry.set_handler("data_consolidate", self.open_consolidate_dialog)
        self.action_registry.set_handler("scenarios", self.open_scenario_manager)
        self.action_registry.set_handler("tools_scenarios", self.open_scenario_manager)
        self.action_registry.set_handler("dataTable", self.open_data_table_dialog)
        self.action_registry.set_handler("data_table", self.open_data_table_dialog)
        self.action_registry.set_handler("protectSheet", self.open_protect_sheet_dialog)
        self.action_registry.set_handler("tools_protect_sheet", self.open_protect_sheet_dialog)
        self.action_registry.set_handler("protectWorkbook", self.open_protect_workbook_dialog)
        self.action_registry.set_handler(
            "tools_protect_workbook", self.open_protect_workbook_dialog
        )
        self.action_registry.set_handler("advancedFilter", self.open_advanced_filter_dialog)
        self.action_registry.set_handler("data_advanced_filter", self.open_advanced_filter_dialog)
        self.action_registry.set_handler("options", self.open_options_dialog)
        self.action_registry.set_handler("tools_options", self.open_options_dialog)

    def _ensure_find_replace_dialog(self) -> FindReplaceDialog:
        """Create or return existing FindReplaceDialog instance."""
        if self._find_replace_dialog is None:
            self._find_replace_dialog = FindReplaceDialog(
                controller=self.search_controller, parent=self
            )
            self._find_replace_dialog.set_sheet_options_visible(True)
        return self._find_replace_dialog

    def open_goto_dialog(self) -> bool:
        """Edit > Go To (F5): select a typed reference or a defined name."""
        from atboffice.modules.spreadsheet.dialogs import goto_dialog
        from atboffice.modules.spreadsheet.models import defined_names

        grid = self.spreadsheet_view.grid
        wb = grid._resolve_workbook()
        names = [dn.name for dn in defined_names.visible(wb)] if wb is not None else []
        ref = goto_dialog.ask_goto_reference(names, self)
        if not ref:
            return False
        if not grid.go_to_location(ref):
            QMessageBox.warning(self, safe_tr("定位"), safe_tr("引用无效。"))
            return False
        return True

    def open_find_dialog(self) -> None:
        """Display the Find and Replace dialog on Find tab."""
        # Ensure adapter is pointing to the current active sheet
        self.search_adapter.model = self.spreadsheet_view.model
        self.search_adapter.selection = self.spreadsheet_view.selection
        dlg = self._ensure_find_replace_dialog()
        dlg.show_find()

    def open_replace_dialog(self) -> None:
        """Display the Find and Replace dialog on Replace tab."""
        self.search_adapter.model = self.spreadsheet_view.model
        self.search_adapter.selection = self.spreadsheet_view.selection
        dlg = self._ensure_find_replace_dialog()
        dlg.show_replace()

    def _update_spreadsheet_status(self, *_: Any) -> None:
        """Forward spreadsheet selection updates to the status bar and context toolbars."""
        self.status_bar.update_calculation(
            self.spreadsheet_view.model, self.spreadsheet_view.selection
        )
        self._sync_formatting_toolbar_states()
        sheet = self.spreadsheet_view.model
        r, c = self.spreadsheet_view.selection.active_cell
        af = getattr(sheet, "auto_filter", None)
        in_table = sheet.table_at(r, c) is not None or (
            af is not None and af.r1 <= r <= af.r2 and af.c1 <= c <= af.c2
        )
        self.update_context_toolbars({"in_table": in_table})
        self.action_registry.set_checked("totalRow", self._total_row_active)

    @property
    def workbook(self) -> Any:
        """Access the active WorkbookModel bound to SpreadsheetView."""
        return getattr(self.spreadsheet_view, "workbook", None)

    def document_model(self) -> Any | None:
        """The WorkbookModel this window edits, for its document session."""
        return self.workbook

    def adopt_document_model(self, model: Any) -> bool:
        """Show a workbook opened elsewhere — by an agent, headlessly — in this window."""
        view = getattr(self, "spreadsheet_view", None)
        if view is None or model is None:
            return False
        try:
            view.workbook = model
        except Exception:
            logger.exception("Could not show the session's workbook in this window")
            return False
        tabs = self.sheet_tab_bar
        if tabs is not None and hasattr(tabs, "set_workbook"):
            try:
                tabs.set_workbook(model)
            except Exception:
                logger.exception("Could not refresh the sheet tabs for the session's workbook")
        self.refresh_after_external_change()
        return True

    def refresh_after_external_change(self) -> None:
        """Repaint the grid after something other than this window edited the model."""
        viewport = getattr(self.spreadsheet_view, "grid_viewport", None)
        for target in (viewport, self.spreadsheet_view):
            if target is not None and hasattr(target, "update"):
                try:
                    target.update()
                except Exception:
                    logger.debug("Could not repaint %r", target, exc_info=True)

    @property
    def sheet_tab_bar(self) -> Any:
        """Access the bottom SheetTabBar embedded in SpreadsheetView."""
        return getattr(self.spreadsheet_view, "sheet_tab_bar", None)

    @property
    def default_doc_name(self) -> str:
        """Default document name for Ledger workbooks."""
        return safe_tr("未命名工作簿")

    def update_window_title(self) -> None:
        """Set window title according to active workbook and dirty flag."""
        if self.current_file_path is not None:
            doc_name = self.current_file_path.name
        elif getattr(self, "active_template", None) is not None:
            tag = safe_tr("基于模板")
            doc_name = f"{self.default_doc_name} [{tag}: {safe_tr(self.active_template.name)}]"
        else:
            doc_name = self.default_doc_name
        from atboffice.ui.shell.ledger_window_ops import window_number

        number = window_number(self) if hasattr(self, "spreadsheet_view") else None
        if number is not None:
            doc_name = f"{doc_name}:{number}"  # View > New Window, as Excel titles it
        self.setWindowTitle(f"{doc_name} — {self.app_name} [*]")

    def maybe_save_prompt(self) -> bool:
        """Ask to save, unless another window still shows this workbook (New Window)."""
        from atboffice.ui.shell.ledger_window_ops import other_windows

        if hasattr(self, "spreadsheet_view") and other_windows(self):
            return True
        return super().maybe_save_prompt()

    def set_modified(self, modified: bool) -> None:
        """Mark the workbook changed or saved, in every window that shows it."""
        super().set_modified(modified)
        if getattr(self, "_syncing_modified", False) or not hasattr(self, "spreadsheet_view"):
            return
        from atboffice.ui.shell.ledger_window_ops import other_windows

        for other in other_windows(self):
            if other.is_modified == modified:
                continue
            other._syncing_modified = True
            try:
                other.set_modified(modified)
            finally:
                other._syncing_modified = False

    def get_file_filter(self) -> str:
        """Return file filter pattern for Ledger save/open dialogs."""
        return safe_tr(
            "所有支持的格式 (*.xlsx *.xlsm *.xls *.xlt *.csv *.tsv *.xml *.xmlss *.html *.htm);;"
            "Excel 工作簿 (*.xlsx *.xlsm);;"
            "网页 (*.html *.htm);;"
            "CSV 逗号分隔文本 (*.csv);;"
            "TSV 制表符分隔文本 (*.tsv);;"
            "XML 电子表格 (*.xml *.xmlss);;"
            "Excel 97-2003 工作簿 (*.xls *.xlt);;"
            "ATBOffice 工作区 (*.atbw);;"
            "所有文件 (*.*)"
        )

    def open_file(self, file_path: str | Path) -> bool:
        """Open a workbook, or reopen the workbooks of a workspace file (.atbw)."""
        if Path(file_path).suffix.lower() == ".atbw":
            from atboffice.ui.shell.ledger_window_ops import open_workspace

            try:
                return bool(open_workspace(file_path))
            except ValueError:
                logger.warning("Not an ATBOffice workspace: %s", file_path, exc_info=True)
                self._show_unreadable_file_error(Path(file_path))
                return False
        return super().open_file(file_path)

    def _apply_template_result(self, result: Any) -> None:
        """Apply generated template WorkbookModel to Ledger spreadsheet view."""
        if result is not None:
            from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

            if isinstance(result, WorkbookModel):
                self.spreadsheet_view.workbook = result

    def new_file(self) -> bool:
        """Create a new blank workbook document."""
        if not super().new_file():
            return False
        from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

        self.is_read_only_import = False
        self.set_write_reserved_read_only(False)
        wb = WorkbookModel()
        self.apply_new_workbook_options(wb, saved_ledger_options())
        self.spreadsheet_view.workbook = wb
        self.apply_ledger_options(saved_ledger_options(), startup=True)
        return True

    def document_statistics(self) -> dict[str, int]:
        """Sheet count for File > Properties."""
        workbook = getattr(self.spreadsheet_view, "workbook", None)
        return {"sheets": len(getattr(workbook, "sheets", []) or [])}

    def save_file(
        self,
        file_path: str | Path | None = None,
        confirm_overwrite: bool = True,
    ) -> bool:
        """Save workbook while enforcing read-only constraint on imported .xls/.xlt files."""
        if isinstance(file_path, bool):
            file_path = None
        if file_path is None and self._saves_under_another_name():
            return self.save_file_as()

        target = Path(file_path).resolve() if file_path is not None else self.current_file_path
        if target is not None and target.suffix.lower() in {".xls", ".xlt"}:
            QMessageBox.warning(
                self,
                safe_tr("只读导入格式"),
                safe_tr(
                    "“{name}”是旧版 Excel 97–2003 (.xls) 格式，仅支持只读导入，"
                    "不支持直接覆盖保存。\n请使用“另存为”将其保存为现代 .xlsx 格式。"
                ).format(name=target.name),
            )
            return False

        if self.write_reserved_read_only and (target is None or target == self.current_file_path):
            # Opened read-only without the password to modify: only a copy may be saved.
            name = target.name if target is not None else ""
            self._show_warning_dialog(
                safe_tr("只读文件"),
                safe_tr(
                    "“{name}”以只读方式打开，不能覆盖保存。\n请使用“另存为”以新名称保存副本。"
                ).format(name=name),
            )
            return False

        self.recalc_before_save()
        saved = super().save_file(file_path, confirm_overwrite=confirm_overwrite)
        if saved:
            self.is_read_only_import = False
            self.set_write_reserved_read_only(False)
        return saved

    def set_write_reserved_read_only(self, value: bool) -> None:
        """Mark the workbook as opened read-only for want of its password to modify."""
        self.write_reserved_read_only = bool(value)
        session = getattr(self, "_session", None)
        if session is not None and not session.closed:
            session.read_only = self.write_reserved_read_only

    def prompt_for_write_password(self, workbook: Any, file_name: str) -> str | None:
        """Ask for the password to modify a workbook, as Excel does on open (#782).

        Returns:
            ``"write"`` when the right password was given, ``"read_only"`` when the
            person chose Read Only (or no dialog can be shown), None on Cancel.
        """
        import inspect
        import types

        from PySide6.QtWidgets import QApplication

        from atboffice.modules.spreadsheet.dialogs.write_password_dialog import (
            CHOICE_READ_ONLY,
            CHOICE_WRITE,
            WritePasswordDialog,
        )
        from atboffice.modules.spreadsheet.models.file_sharing import (
            reserved_by,
            verify_write_password,
        )

        app = QApplication.instance()
        offscreen = app is not None and app.platformName() == "offscreen"
        dialog_patched = isinstance(
            inspect.getattr_static(WritePasswordDialog, "exec", None), types.FunctionType
        )
        if offscreen and not dialog_patched:
            # A modal dialog would block an offscreen run; open as Excel's Read Only does.
            logger.info("Opening %s read-only: no password to modify can be asked", file_name)
            return CHOICE_READ_ONLY

        while True:
            dialog = WritePasswordDialog(file_name, reserved_by(workbook), self)
            choice = dialog.exec_choice()
            if choice != CHOICE_WRITE:
                return choice
            if verify_write_password(workbook, dialog.password()):
                return CHOICE_WRITE
            self._show_warning_dialog(
                safe_tr("密码"),
                safe_tr("您提供的密码不正确。请确认未按下 Caps Lock 键，并使用正确的大小写。"),
            )

    def recovery_snapshot(self) -> Callable[[Path], None] | None:
        """Copy the workbook so its autosave draft is written off the UI thread."""
        from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

        workbook = copy.deepcopy(self.spreadsheet_view.workbook)

        def write(path: Path) -> None:
            write_xlsx(workbook, path)

        return write

    def do_save(self, path: Path) -> bool:
        """Serialize the workbook through the Ledger format adapter for ``path``."""
        from atboffice.model.formats import WriteOptions
        from atboffice.modules.spreadsheet.io.adapters import (
            CsvFormatAdapter,
            XlsxFormatAdapter,
            writer_for,
        )

        path.parent.mkdir(parents=True, exist_ok=True)
        ext = path.suffix.lower()
        if ext in {".xls", ".xlt"}:
            return False
        adapter = writer_for(path)
        if adapter is None:
            raise UnsupportedSaveFormatError(ext)
        workbook = self.spreadsheet_view.workbook
        options = WriteOptions()
        if isinstance(adapter, XlsxFormatAdapter):
            if not self.confirm_compatibility_losses(getattr(workbook, "losses", None)):
                return False
        elif isinstance(adapter, CsvFormatAdapter):
            from atboffice.core.settings import get_app_settings

            # UTF-8 with BOM keeps Chinese readable in Excel; default on Windows.
            bom = get_app_settings().get_value("ledger/csv_utf8_bom", None)
            options.extras["bom"] = None if bom in (None, "") else str(bom).lower() in ("1", "true")
            options.extras["sheet"] = self.spreadsheet_view.model
        adapter.write(workbook, path, options)
        return True

    def _xls_password_provider(self) -> Any:
        """The ``.xls`` password prompt, or None when no dialog can be shown."""
        if not self._can_prompt_password_interactively():
            return None
        return self.prompt_for_package_password

    def do_open(self, path: Path) -> bool:
        """Parse and load a workbook through the Ledger format adapters, with rollback.

        The adapters do the reading; this window supplies what only a window
        can: the legacy-format and password dialogs, and binding the result.
        """
        from atboffice.model.content_type import mismatched_extension
        from atboffice.model.crypto import PasswordCancelled
        from atboffice.model.formats import ReadOptions, UnsupportedFormatError
        from atboffice.modules.spreadsheet.io.adapters import XlsFormatAdapter, read_workbook
        from atboffice.modules.spreadsheet.io.xls_reader import is_xls_supported
        from atboffice.ui.shell.base_window import FileOpenCancelled, FileOpenWarningHandled

        is_empty = path.stat().st_size == 0
        ext = mismatched_extension(path) or path.suffix.lower()
        is_xml_markup = False
        if not is_empty:
            try:
                with open(path, "rb") as f:
                    from atboffice.model.formats import looks_like_markup

                    is_xml_markup = looks_like_markup(f.read(64))
            except OSError:
                logger.debug("Could not read %s to detect XML markup", path, exc_info=True)

        is_binary_xls = ext in {".xls", ".xlt"} and not is_xml_markup and not is_empty
        decrypted_bytes: bytes | None = None
        if not is_empty:
            allow_excel97 = is_binary_xls and is_xls_supported()
            # 1. Legacy or disguised binary workbook
            self.check_legacy_or_disguised_file(path, "ledger", allow_excel97=allow_excel97)
            # 2. Encrypted package
            decrypted, is_enc = self.try_decrypt_if_encrypted(path)
            decrypted_bytes = decrypted if is_enc else None
            if is_binary_xls and not is_xls_supported():
                self.check_legacy_or_disguised_file(path, "ledger", allow_excel97=False)
                return False

        # 3. Parse into a candidate workbook
        prompted: list[str] = []
        provider = self._xls_password_provider()

        def ask(name: str) -> str | None:
            prompted.append(name)
            return provider(name) if provider is not None else None

        options = ReadOptions(path=path)
        if provider is not None:
            options.extras["password_provider"] = ask
        try:
            result = read_workbook(path, options, source=decrypted_bytes)
        except UnsupportedFormatError:
            return False
        except InterruptedError:
            self.status_bar.showMessage(safe_tr("已取消打开工作簿。"), 5000)
            return False
        except PasswordCancelled as err:
            raise FileOpenCancelled("User cancelled password prompt") from err
        except PermissionError as p_err:
            if not prompted:
                self._show_warning_dialog(
                    safe_tr("打开失败"),
                    safe_tr("此文档受密码保护，需要输入密码才能打开。"),
                )
            else:
                self._show_warning_dialog(
                    safe_tr("打开失败"),
                    safe_tr("密码不正确，无法打开文档。"),
                )
            raise FileOpenWarningHandled(f"Encrypted XLS workbook: {path.name}") from p_err
        except Exception as exc:
            if is_binary_xls:
                raise ValueError(f"Corrupt or unreadable XLS workbook: {exc}") from exc
            raise

        candidate_wb = result.model
        if candidate_wb is None:
            return False
        read_only_import = result.metadata.get("adapter") == XlsFormatAdapter.id

        # 3b. Password to modify (<fileSharing>): ask before showing the workbook (#782)
        from atboffice.modules.spreadsheet.models.file_sharing import has_write_password

        write_reserved = False
        if has_write_password(candidate_wb):
            choice = self.prompt_for_write_password(candidate_wb, path.name)
            if choice is None:
                raise FileOpenCancelled("User cancelled the password to modify prompt")
            write_reserved = choice == "read_only"

        # 4. Transactional UI binding with rollback
        old_wb = self.spreadsheet_view.workbook
        try:
            self.spreadsheet_view.workbook = candidate_wb
            self.spreadsheet_view.grid.viewport().update()
        except Exception as bind_err:
            try:
                self.spreadsheet_view.workbook = old_wb
                self.spreadsheet_view.grid.viewport().update()
            except Exception:
                logger.debug(
                    "Could not restore the previous workbook after a failed load", exc_info=True
                )
            raise bind_err

        self.is_read_only_import = read_only_import
        self.set_write_reserved_read_only(write_reserved)
        if write_reserved:
            self.status_bar.showMessage(safe_tr("已以只读方式打开工作簿。"), 10000)
        if read_only_import:
            self.status_bar.showMessage(
                safe_tr(
                    "已成功导入 Excel 97–2003 (.xls) 工作簿（只读导入模式）。"
                    "旧版格式不支持直接覆盖保存，建议另存为 .xlsx 格式。"
                ),
                10000,
            )

        return True

    def _setup_toolbars(self) -> None:
        """Initialize Excel 2003 Luna 8 toolbars cluster."""
        self.toolbars: dict[str, OfficeToolBar] = build_ledger_toolbars(self, self.action_registry)

        # Row 1: Standard toolbar
        if "standard" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["standard"])

        # Row 2: Formatting toolbar
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        if "formatting" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["formatting"])

        # Row 3: Drawing and other contextual toolbars
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        for name in [
            "drawing",
            "borders",
            "auditing",
            "reviewing",
            "list",
            "chart",
        ]:
            if name in self.toolbars:
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars[name])

        # Backward compatibility aliases
        self.toolbar_standard = self.toolbars["standard"]
        self.toolbar_formatting = self.toolbars["formatting"]
        self.act_bold = self.action_registry.get_action("bold")
        self.act_italic = self.action_registry.get_action("italic")
        self.act_underline = self.action_registry.get_action("underline")

        # Color picker compatibility references
        for cp in self.toolbars["formatting"].findChildren(ColorPickerButton):
            if cp.mode == "font":
                self.btn_font_color = cp
                self.btn_font_color.color_applied.connect(self._apply_font_color)
            elif cp.mode == "fill":
                self.btn_fill_color = cp
                self.btn_fill_color.color_applied.connect(self._apply_fill_color)

        from atboffice.ui.components.toolbar_buttons import wire_toolbar_combo

        # Connect combos on formatting toolbar
        fmt_tb = self.toolbars.get("formatting")
        if fmt_tb:
            font_combo = fmt_tb.findChild(QComboBox, "Ledger_FontCombo")
            if font_combo:
                self.font_combo = font_combo
                wire_toolbar_combo(
                    font_combo, self._apply_font_family, refocus_cb=self.focus_document
                )
            size_combo = fmt_tb.findChild(QComboBox, "Ledger_SizeCombo")
            if size_combo:
                self.size_combo = size_combo
                wire_toolbar_combo(
                    size_combo, self._apply_font_size, refocus_cb=self.focus_document
                )

        from atboffice.ui.shell.ledger_formatting import NUMBER_FORMAT_PRESETS

        self.num_format_combo = QComboBox(self)
        self.num_format_combo.setObjectName("Ledger_NumberFormatSourceCombo")
        self.num_format_combo.hide()
        self.num_format_combo.addItems([safe_tr(label) for label, _ in NUMBER_FORMAT_PRESETS])

        # Connect zoom combo on standard toolbar
        std_tb = self.toolbars.get("standard")
        if std_tb:
            zoom_combo = std_tb.findChild(QComboBox, "Ledger_ZoomCombo")
            if zoom_combo:
                self.zoom_combo = zoom_combo
                wire_toolbar_combo(zoom_combo, self._apply_zoom, refocus_cb=self.focus_document)
                grid = getattr(self.spreadsheet_view, "grid", None)
                if grid is not None and hasattr(grid, "zoom_changed"):
                    # Show the active sheet's zoom (a file may open at 75%).
                    grid.zoom_changed.connect(
                        lambda z, combo=zoom_combo: self._sync_zoom_combo(combo, z)
                    )
                    self._sync_zoom_combo(zoom_combo, grid.zoom)

        # Connect drawing toolbar fill color and z-order drop actions
        draw_tb = self.toolbars.get("drawing")
        if draw_tb:
            draw_fill = draw_tb.findChild(ColorPickerButton, "Ledger_DrawFillColor")
            if draw_fill:
                draw_fill.color_applied.connect(lambda c: style_objects(self, fill=c))
            draw_line = draw_tb.findChild(ColorPickerButton, "Ledger_DrawLineColor")
            if draw_line:
                draw_line.color_applied.connect(
                    lambda c: style_objects(self, line="#000000" if c == "auto" else c)
                )

        # Connect object layer selection to context toolbars
        if hasattr(self.spreadsheet_view, "object_layer") and self.spreadsheet_view.object_layer:
            self.spreadsheet_view.object_layer.object_selected.connect(self._on_object_selected)

        # Default display modes for all 8 toolbars
        self.toolbar_modes: dict[str, bool | str] = {
            "standard": True,
            "formatting": True,
            "drawing": False,
            "borders": False,
            "auditing": False,
            "reviewing": False,
            "list": "auto",
            "chart": "auto",
        }

        # Apply initial contextual visibility
        self.update_context_toolbars({})
        self.connect_toolbar_toggle_actions()
        act_format_obj = self.action_registry.get_action("formatObject")
        if act_format_obj:
            act_format_obj.setEnabled(False)

    def set_toolbar_mode(self, name: str, mode: bool | str) -> None:
        """Set toolbar visibility mode: True, False, or 'auto'."""
        self.toolbar_modes[name] = mode
        if isinstance(mode, bool) and name in self.toolbars:
            if self.is_ribbon_mode():
                self._classic_toolbar_visibility[name] = mode
                self.toolbars[name].setVisible(False)
            else:
                self.toolbars[name].setVisible(mode)

    def update_context_toolbars(self, context: dict[str, Any] | None = None) -> None:
        """Update contextual toolbar visibility based on selection and document state."""
        ctx = {**getattr(self, "_toolbar_context", {}), **(context or {})}
        self._toolbar_context = ctx
        for name, mode in self.toolbar_modes.items():
            tb = self.toolbars.get(name)
            if tb is None:
                continue

            if mode is True:
                target_visible = True
            elif mode is False:
                target_visible = False
            else:  # "auto"
                if name == "chart":
                    target_visible = bool(ctx.get("is_chart"))
                elif name == "list":
                    target_visible = bool(ctx.get("in_table"))
                else:
                    target_visible = False

            if self.is_ribbon_mode():
                self._classic_toolbar_visibility[name] = target_visible
                if not tb.isHidden():
                    tb.setVisible(False)
            elif tb.isHidden() == target_visible:
                tb.setVisible(target_visible)

        ribbon = getattr(self, "_ribbon_bar", None)
        if ribbon is not None:
            ribbon.refresh_context()

    def _on_workbook_changed(self, wb: Any) -> None:
        """Reset or rebind Ledger task panes when workbook instance changes."""
        if hasattr(self, "watch_pane") and self.watch_pane:
            self.watch_pane.workbook = wb
            self.watch_pane.refresh_watches()
        if hasattr(self, "pivot_fields_pane") and self.pivot_fields_pane:
            self.pivot_fields_pane.bind_pivot_report(None, wb)

    def print_workbook(self) -> None:
        """File > Print > Entire workbook: every sheet, in tab order, as one job."""
        self._print_all_sheets = True
        try:
            self.print_document()
        finally:
            self._print_all_sheets = False

    def print_preview(self, printer: QPrinter | None = None) -> bool:
        """Open print preview window (margin guides are drawn only here)."""
        self._in_print_preview = True
        try:
            return super().print_preview(printer)
        finally:
            self._in_print_preview = False

    def render_to_printer(
        self,
        printer: QPrinter,
        repeat_header_rows: int | None = None,
        show_gridlines: bool | None = None,
    ) -> None:
        """Print / preview / PDF the active sheet using its File > Page Setup settings."""
        import dataclasses

        from atboffice.modules.spreadsheet.printing.render import (
            _selected_page_indices,
            render_sheet,
        )
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        grid = self.spreadsheet_view.grid
        path = self.current_file_path
        # Margin guides belong to Print Preview only, never to paper or PDF.
        show_margins = bool(getattr(self, "_in_print_preview", False)) and bool(
            getattr(self, "_preview_show_margins", False)
        )
        sel = self.spreadsheet_view.selection
        active_cell = getattr(sel, "active_cell", None)
        sel_area: tuple[int, int, int, int] | None = None
        if printer.printRange() == QPrinter.PrintRange.Selection:
            rg = getattr(sel, "primary_range", None)
            if rg is not None:
                sel_area = (rg.min_r, rg.min_c, rg.max_r, rg.max_c)
            elif active_cell is not None:
                sel_area = (active_cell[0], active_cell[1], active_cell[0], active_cell[1])

        def setup_for(sheet: Any) -> Any:
            setup = dataclasses.replace(get_print_setup(sheet))
            if sel_area is not None and sheet is grid.model:
                setup.print_area = sel_area
            if repeat_header_rows:
                setup.title_rows = (0, repeat_header_rows - 1)
            if show_gridlines is not None:
                setup.gridlines = show_gridlines
            return setup

        kwargs = {
            "file_name": path.name if path else self.default_doc_name,
            "file_path": str(path) if path else "",
            "show_margins": show_margins,
        }
        wb = self.spreadsheet_view.workbook
        if not getattr(self, "_print_all_sheets", False) or wb is None or len(wb.sheets) < 2:
            render_sheet(
                printer,
                grid,
                grid.model,
                setup_for(grid.model),
                active_cell=active_cell if sel is not None else None,
                **kwargs,
            )
            return

        from atboffice.modules.spreadsheet.printing.render import (
            begin_points_painter,
            configure_page,
        )

        active = wb.active_sheet_index
        configure_page(printer, *setup_for(wb.sheets[0]).paper_size())
        painter = begin_points_painter(printer)
        global_page = 1
        printed_any = False
        try:
            for idx, sheet in enumerate(list(wb.sheets)):
                if printer.printRange() == QPrinter.PrintRange.CurrentPage and idx != active:
                    continue
                wb.set_active_sheet_index(idx)  # the grid paints the active sheet
                st = setup_for(sheet)
                cell_arg = active_cell if idx == active else None
                layout = render_sheet(
                    printer,
                    grid,
                    sheet,
                    st,
                    painter=painter,
                    first_on_new_page=printed_any,
                    active_cell=cell_arg,
                    start_global_page=global_page,
                    **kwargs,
                )
                if layout is not None:
                    if _selected_page_indices(
                        printer,
                        layout.pages,
                        active_cell=cell_arg,
                        start_global_page=global_page,
                    ):
                        printed_any = True
                    global_page += len(layout.pages)
        finally:
            painter.end()
            wb.set_active_sheet_index(active)

    def open_page_setup(self, tab: int | None = None) -> bool:
        """File > Page Setup for the active sheet; returns True when settings changed.

        ``tab`` opens the dialog on that page (3 is Sheet, for Print Titles).
        """
        from atboffice.modules.spreadsheet.dialogs.page_setup_dialog import (
            LedgerPageSetupDialog,
        )
        from atboffice.modules.spreadsheet.printing.setup import (
            get_print_setup,
            set_print_setup,
        )

        sheet = self.spreadsheet_view.grid.model
        before = get_print_setup(sheet)
        dlg = LedgerPageSetupDialog(before, parent=self)
        if tab is not None and 0 <= tab < dlg.tabs.count():
            dlg.tabs.setCurrentIndex(tab)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        if dlg.setup == before:
            return False
        self.spreadsheet_view.grid.structural_edit(
            "page_setup", lambda _wb: set_print_setup(sheet, dlg.setup), cells=False
        )
        self.set_modified(True)
        self.spreadsheet_view.grid.viewport().update()
        return True

    def print_preview_extras(self, panel: Any) -> None:
        """Excel 2003 preview buttons: Margins and Page Break Preview."""
        from PySide6.QtWidgets import QToolButton

        margins = QToolButton()
        margins.setObjectName("previewMarginsButton")
        margins.setCheckable(True)
        margins.setChecked(bool(getattr(self, "_preview_show_margins", False)))
        margins.setText(safe_tr("页边距(&M)"))
        margins.setToolTip(safe_tr("显示或隐藏页边距线"))

        def toggle_margins(checked: bool) -> None:
            self._preview_show_margins = checked
            panel.refresh()

        margins.toggled.connect(toggle_margins)
        page_break = QToolButton()
        page_break.setObjectName("previewPageBreakButton")
        page_break.setText(safe_tr("分页预览(&V)"))
        page_break.setToolTip(safe_tr("关闭打印预览并切换到分页预览"))

        def to_page_break() -> None:
            panel.close_preview()
            self.set_view_mode("page_break")

        page_break.clicked.connect(lambda _c=False: to_page_break())
        panel.add_extra_widget(margins)
        panel.add_extra_widget(page_break)

    def check_spelling(self) -> None:
        """Tools > Spelling: check worksheet text cells with the offline SpellEngine."""
        commands = getattr(self, "ledger_commands", None)
        if commands is not None:
            commands.check_spelling()

    def document_widget(self) -> QWidget | None:
        return self.spreadsheet_view.grid

    def undo_service(self) -> Any | None:
        view = getattr(self, "spreadsheet_view", None)
        grid = getattr(view, "grid", None)
        return getattr(grid, "history", None)

    def _command_session_id(self) -> str | None:
        """The session that actions bound to a command run on."""
        session = self.ensure_session()
        return session.session_id if session is not None else None

    def _after_command_action(self, action_id: str) -> None:
        """Follow a command-bound action: show what it changed, as run_ledger_command does."""
        spec = self.action_registry.get_spec(action_id)
        if spec is not None and spec.command is not None:
            self._refresh_after_cell_edit()

    def ensure_session(self) -> Any | None:
        """The document session, with the grid's selection and undo recorder bound to it.

        A Ledger command then sees the cell the person has selected, and its
        undo step goes through the grid like a step the person made, so the
        window repaints on undo and redo. The session is read-only while the
        workbook's password to modify is withheld (#782).
        """
        session = super().ensure_session()
        if session is not None:
            session.read_only = self.write_reserved_read_only
        bind = getattr(session, "bind_view", None)
        if bind is not None and getattr(self, "spreadsheet_view", None) is not None:
            bind(
                selection=self._current_grid_selection,
                entry_sink=self._record_session_entry,
                structure_sink=(self._capture_grid_structure, self._commit_grid_structure),
            )
        return session

    def _capture_grid_structure(self) -> Any:
        return self.spreadsheet_view.grid.capture_structure()

    def _commit_grid_structure(self, action: str, before: Any) -> bool:
        """Record a structural command's change through the grid, as its own edits are."""
        return bool(self.spreadsheet_view.grid.commit_structure(action, before))

    def _current_grid_selection(self) -> Any | None:
        grid = getattr(getattr(self, "spreadsheet_view", None), "grid", None)
        return getattr(grid, "selection", None)

    def _record_session_entry(self, entry: dict[str, Any]) -> None:
        """Record an edit a command made through the session, as the grid records its own."""
        grid = self.spreadsheet_view.grid
        grid._record_entry(entry)
        grid.mark_dirty()
        grid.viewport().update()

    def flush_pending_edits(self) -> None:
        """Commit a half-typed cell before a command reads or changes the workbook."""
        controller = getattr(getattr(self, "spreadsheet_view", None), "editor_controller", None)
        if controller is not None and getattr(controller, "is_active", False):
            controller.commit()

    def after_undo_redo(self) -> None:
        super().after_undo_redo()
        self._refresh_after_cell_edit()

    def compat_model_losses(self) -> list[Any]:
        return list(getattr(self.spreadsheet_view.workbook, "losses", None) or [])

    def save_losses(self, target: Path) -> list[Any]:
        from atboffice.core.compat import ledger_losses

        return ledger_losses(
            self.spreadsheet_view.workbook, self.spreadsheet_view.grid.model, target
        )

    def render_thumbnail(self, width: int = 240) -> Any:
        """Top-left of the active sheet (cells, fills, borders) as printed."""
        from PySide6.QtGui import QColor, QImage, QPainter

        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is None:
            return None
        geo = grid.model.geometry
        rows, cols = 24, 8
        w_px = geo.col_pos(cols) - geo.col_pos(0)
        h_px = geo.row_pos(rows) - geo.row_pos(0)
        scale = width / max(1.0, float(w_px))
        img = QImage(width, max(1, int(h_px * scale)), QImage.Format.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        painter = QPainter(img)
        painter.scale(scale, scale)
        grid.paint_print_region(painter, 0, rows - 1, 0, cols - 1, gridlines=True)
        painter.end()
        return img

    def set_view_mode(self, mode: str, prompt_welcome: bool = False) -> None:
        """Switch spreadsheet view mode ('normal', 'page_break', or 'page_layout')."""
        if hasattr(self, "spreadsheet_view") and hasattr(self.spreadsheet_view, "grid"):
            self.spreadsheet_view.grid.set_view_mode(mode, prompt_welcome=prompt_welcome)
        if hasattr(self, "action_registry") and self.action_registry:
            self.action_registry.set_checked("view_normal", mode == "normal")
            self.action_registry.set_checked("view_page_break", mode == "page_break")
            self.action_registry.set_checked("view_page_layout", mode == "page_layout")
        self._sync_status_view_buttons(mode)

    def _sync_status_view_buttons(self, mode: str) -> None:
        sb = getattr(self, "status_bar", None)
        if sb is None:
            return
        for key in ("normal", "page_break", "page_layout"):
            btn = sb.view_buttons.get(key)
            if btn is not None:
                btn.setChecked(mode == key)

    def _sync_view_option_actions(self) -> None:
        """Keep View tab checkable actions synced with active sheet and formula bar state."""
        reg = getattr(self, "action_registry", None)
        sv = getattr(self, "spreadsheet_view", None)
        if reg is None or sv is None:
            return
        grid = getattr(sv, "grid", None)
        if grid is not None:
            reg.set_checked("view_gridlines", bool(grid.show_grid_lines))
            reg.set_checked("view_headers", bool(grid.show_headers))
            mode = getattr(grid, "view_mode", "normal")
            reg.set_checked("view_normal", mode == "normal")
            reg.set_checked("view_page_break", mode == "page_break")
            reg.set_checked("view_page_layout", mode == "page_layout")
            self._sync_status_view_buttons(mode)
        fb = getattr(sv, "formula_bar", None)
        if fb is not None:
            reg.set_checked("view_formula_bar", not fb.isHidden())

    def set_normal_view(self) -> None:
        """Switch to Normal grid view."""
        self.set_view_mode("normal")

    def set_page_break_view(self) -> None:
        """Switch to Page Break Preview mode."""
        self.set_view_mode("page_break")

    def set_page_layout_view(self) -> None:
        """Switch to Page Layout view mode."""
        self.set_view_mode("page_layout")

    def toggle_gridlines(self) -> None:
        """Toggle cell gridline visibility for the active worksheet."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is None:
            return
        vs = getattr(grid.model, "view_state", None)
        if vs is not None:
            vs.show_grid_lines = not bool(vs.show_grid_lines)
        grid.viewport().update()
        self._sync_view_option_actions()

    def toggle_formula_bar(self) -> None:
        """Toggle formula bar visibility."""
        fb = getattr(self.spreadsheet_view, "formula_bar", None)
        if fb is None:
            return
        fb.setVisible(fb.isHidden())
        self._sync_view_option_actions()

    def toggle_headers(self) -> None:
        """Toggle row and column header visibility for the active worksheet."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid is None:
            return
        vs = getattr(grid.model, "view_state", None)
        if vs is not None:
            vs.show_headers = not bool(vs.show_headers)
        if hasattr(grid, "_update_scrollbars"):
            grid._update_scrollbars()
        grid.viewport().update()
        self._sync_view_option_actions()

    def toggle_fullscreen(self) -> None:
        """Toggle Full Screen mode."""
        if self._is_fullscreen_mode:
            self.exit_full_screen()
        else:
            self.enter_full_screen()

    def enter_full_screen(self) -> None:
        """Enter full screen view: hide chrome and show floating toolbar."""
        if self._is_fullscreen_mode:
            return
        self._is_fullscreen_mode = True
        self._prev_view_mode = getattr(self.spreadsheet_view, "view_mode", "normal")

        self._saved_toolbars_visible = []
        for tb in self.findChildren(OfficeToolBar):
            self._saved_toolbars_visible.append((tb, tb.isVisible()))
            tb.hide()

        if self.menuBar():
            self.menuBar().hide()
        if self.statusBar():
            self.statusBar().hide()

        if hasattr(self, "spreadsheet_view") and hasattr(self.spreadsheet_view, "formula_bar"):
            self._saved_formula_bar_visible = self.spreadsheet_view.formula_bar.isVisible()
            self.spreadsheet_view.formula_bar.hide()

        self.showFullScreen()

        self.fullscreen_bar.show()
        self.fullscreen_bar.raise_()
        self._reposition_fullscreen_bar()

    def exit_full_screen(self) -> None:
        """Exit full screen mode and restore menus and toolbars."""
        if not self._is_fullscreen_mode:
            return
        self._is_fullscreen_mode = False
        self.fullscreen_bar.hide()

        if self.menuBar():
            self.menuBar().show()
        if self.statusBar():
            self.statusBar().show()

        for tb, was_vis in self._saved_toolbars_visible:
            tb.setVisible(was_vis)
        self._saved_toolbars_visible.clear()

        if hasattr(self, "spreadsheet_view") and hasattr(self.spreadsheet_view, "formula_bar"):
            self.spreadsheet_view.formula_bar.setVisible(self._saved_formula_bar_visible)

        self.showNormal()

    def _reposition_fullscreen_bar(self) -> None:
        if hasattr(self, "fullscreen_bar") and self.fullscreen_bar.isVisible():
            geo = self.geometry()
            self.fullscreen_bar.move(
                geo.right() - self.fullscreen_bar.width() - 40,
                geo.top() + 40,
            )

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_is_fullscreen_mode") and self._is_fullscreen_mode:
            self._reposition_fullscreen_bar()

    def keyPressEvent(self, event: Any) -> None:
        if getattr(self, "_is_fullscreen_mode", False) and event.key() == Qt.Key.Key_Escape:
            self.exit_full_screen()
            event.accept()
            return
        super().keyPressEvent(event)

    def retranslate_ui(self) -> None:
        """Update localized UI strings when application language changes."""
        super().retranslate_ui()
        if hasattr(self, "action_registry") and self.action_registry:
            self.action_registry.retranslate_ui(safe_tr)
        if hasattr(self, "toolbars") and self.toolbars:
            retranslate_ledger_toolbars(self.toolbars, safe_tr)
        if hasattr(self, "btn_font_color") and self.btn_font_color:
            self.btn_font_color.setToolTip(safe_tr("字体颜色"))
            self.btn_font_color.setStatusTip(safe_tr("更改文本字体颜色"))
        if hasattr(self, "btn_fill_color") and self.btn_fill_color:
            self.btn_fill_color.setToolTip(safe_tr("填充颜色"))
            self.btn_fill_color.setStatusTip(safe_tr("更改单元格背景颜色"))
        if hasattr(self, "spreadsheet_view") and self.spreadsheet_view:
            self.spreadsheet_view.retranslate_ui()
        if hasattr(self, "menu_bar") and self.menu_bar:
            self.menu_bar.retranslate_ui()
        if hasattr(self, "status_bar") and hasattr(self.status_bar, "retranslate_ui"):
            self.status_bar.retranslate_ui()
        if hasattr(self, "num_format_combo") and self.num_format_combo is not None:
            from atboffice.ui.shell.ledger_formatting import NUMBER_FORMAT_PRESETS

            self.num_format_combo.blockSignals(True)
            for idx, (raw_label, _) in enumerate(NUMBER_FORMAT_PRESETS):
                if idx < self.num_format_combo.count():
                    self.num_format_combo.setItemText(idx, safe_tr(raw_label))
            self.num_format_combo.blockSignals(False)
        if hasattr(self, "fullscreen_bar") and self.fullscreen_bar:
            self.fullscreen_bar.retranslate_ui()
        if hasattr(self, "watch_pane") and self.watch_pane:
            self.watch_pane.retranslate_ui()
        if hasattr(self, "pivot_fields_pane") and self.pivot_fields_pane:
            self.pivot_fields_pane.retranslate_ui()
        if hasattr(self, "research_pane") and self.research_pane:
            reg_dock = getattr(self.task_pane_dock, "_registry", {})
            if "research" in reg_dock:
                reg_dock["research"].title = safe_tr("信息检索")
            self.research_pane.retranslate_ui()
