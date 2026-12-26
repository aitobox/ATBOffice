# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Declarative Paper 2016 Ribbon specification for Ledger spreadsheet."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QMenu, QWidget

from atboffice.ui.components.ribbon_bar import (
    RibbonContextSetSpec,
    RibbonGroupSpec,
    RibbonItemSpec,
    RibbonSpec,
    RibbonTabSpec,
    make_mirrored_combo,
    make_ribbon_color_button,
)
from atboffice.ui.components.ribbon_bar import (
    toolbar_menu_builder as _menu_from,
)
from atboffice.ui.shell.ledger_design_tools import (
    chart_floor_menu,
    chart_wall_menu,
    error_bars_menu,
    picture_layout_menu,
    trendline_menu,
    use_in_formula_menu,
)
from atboffice.ui.shell.ledger_object_tools import (
    artistic_menu,
    axes_menu,
    chart_elements_menu,
    color_menu,
    corrections_menu,
    picture_styles_menu,
    plot_area_menu,
    quick_layout_menu,
    table_styles_menu,
)
from atboffice.ui.shell.ledger_protection import track_format_widget
from atboffice.ui.shell.ledger_ribbon_commands import (
    cell_styles_menu,
    open_function,
    orientation_menu,
    recent_functions_menu,
)
from atboffice.ui.shell.ledger_ribbon_tools import (
    align_menu,
    calc_options_menu,
    effects_menu,
    fill_menu,
    fit_height_combo,
    fit_scale_spin,
    fit_width_combo,
    other_charts_menu,
    outline_menu,
    quick_styles_menu,
    rotate_menu,
    shape_height_box,
    shape_width_box,
    text_effects_menu,
    text_fill_menu,
    text_outline_menu,
)
from atboffice.ui.shell.ledger_workbook_tools import (
    chart_lines_menu,
    edit_shape_menu,
    theme_effects_menu,
    track_changes_menu,
    up_down_bars_menu,
)
from atboffice.ui.shell.ribbon_items import paste_item
from atboffice.ui.shell.window_arrange import switch_windows_menu


def _menu_actions(window: Any, action_ids: tuple[str, ...]):
    def _build() -> QMenu:
        menu = QMenu(window)
        reg = window.action_registry
        for aid in action_ids:
            if aid == "-":
                menu.addSeparator()
                continue
            act = reg.get_action(aid)
            if act is not None and act.isVisible():
                menu.addAction(act)
        return menu

    return _build


def _ledger_selected_kind(window: Any) -> str | None:
    layer = getattr(getattr(window, "spreadsheet_view", None), "object_layer", None)
    obj = getattr(layer, "selected_object", None) if layer is not None else None
    if obj is None:
        return None
    kind = getattr(obj, "kind", None)
    if kind == "chart":
        return "chart"
    if kind in ("image", "picture"):
        return "picture"
    return "drawing"


def _ledger_in_list(window: Any) -> bool:
    return bool(getattr(window, "_toolbar_context", {}).get("in_table"))


def build_ledger_ribbon_spec(window: Any) -> RibbonSpec:
    """Build the Paper 2016 RibbonSpec over ``LedgerWindow``'s live ``ActionRegistry``."""
    icons: dict[str, str] = {
        "recent_files": "open",
        "file_exit": "exit",
        "save_as": "save",
        "tools_options": "options",
        "officeClipboard": "clipboard",
        "format_font": "font",
        "format_cells": "formatCells",
        "autoFormat": "tableAutoFormat",
        "clearAll": "eraser",
        "clearFormats": "eraser",
        "clearContents": "eraser",
        "clearComments": "comment",
        "increaseFont": "growFont",
        "decreaseFont": "shrinkFont",
        "alignTop": "alignTop",
        "alignMiddle": "alignMiddle",
        "alignBottom": "alignBottom",
        "wrapText": "wrapText",
        "insertCellsMenu": "insertCells",
        "deleteCellsMenu": "delete",
        "fillDown": "arrowStyle",
        "theme_selector": "themes",
        "setPrintArea": "print",
        "removeDuplicates": "deleteTable",
        "rowHide": "collapse",
        "rowUnhide": "expand",
        "chart_legend": "labels",
        "data_pivottable": "pivot",
        "chart_by_row": "distRows",
        "chart_by_col": "distCols",
        "draw_group": "group",
        "insertPivotChart": "chart",
        "insert_clipart": "clipart",
        "insert_wordart": "wordart",
        "insert_symbol": "symbol",
        "insert_page_break": "pageBreak",
        "bringToFront": "bringFront",
        "sendToBack": "sendBack",
        "insert_function": "fx",
        "defineName": "nameBox",
        "importHtml": "webPage",
        "showAllFilter": "filter",
        "advancedFilter": "filterOn",
        "textToColumns": "textToCols",
        "consolidate": "subtotal",
        "scenarios": "goalSeek",
        "tools_goal_seek": "goalSeek",
        "tools_solver": "goalSeek",
        "solver": "goalSeek",
        "dataTable": "table",
        "outlineGroup": "group",
        "outlineUngroup": "ungroup",
        "data_subtotals": "subtotal",
        "outlineShowDetail": "expand",
        "outlineHideDetail": "collapse",
        "outlineClear": "ungroup",
        "rev_insertComment": "comment",
        "showComments": "comment",
        "research": "research",
        "thesaurus": "thesaurus",
        "protectSheet": "protect",
        "protectWorkbook": "protect",
        "view_normal": "normalGrid",
        "view_page_break": "pageBreakView",
        "view_page_layout": "printView",
        "view_gridlines": "grid",
        "view_formula_bar": "fx",
        "view_headers": "headingRows",
        "view_fullscreen": "fullScreen",
        "taskPane": "taskpane",
        "window_zoom": "zoom",
        "sheet_zoom": "zoom",
        "zoom100": "zoom",
        "zoomSelection": "autofit",
        "windowSplit": "split",
        "freezePanes": "split",
        "freezeTopRow": "split",
        "freezeFirstCol": "split",
        "unfreezePanes": "split",
        "window_bring_all": "arrangeAll",
        "window_minimize": "collapse",
        "chart_type_menu": "chart",
        "chart_type_column": "chart",
        "chart_type_line": "chart",
        "chart_type_pie": "chart",
        "chart_type_bar": "chart",
        "chart_title": "textbox",
        "chart_axis_titles": "editText",
        "chart_data_labels": "labels",
        "chart_data_table": "table",
        "chart_gridlines": "grid",
        "formula_cat_financial": "fx",
        "formula_cat_logical": "fx",
        "formula_cat_text": "fx",
        "formula_cat_datetime": "fx",
        "formula_cat_lookup": "fx",
        "formula_cat_math": "fx",
        "draw_ungroup": "ungroup",
        "eraseBorder": "eraser",
    }

    def _font_combo(parent: QWidget) -> QWidget:
        combo = make_mirrored_combo(
            getattr(window, "font_combo", None),
            window._apply_font_family,
            108,
            "字体",
            parent,
        )
        return track_format_widget(window, combo)

    def _size_combo(parent: QWidget) -> QWidget:
        combo = make_mirrored_combo(
            getattr(window, "size_combo", None),
            window._apply_font_size,
            42,
            "字号",
            parent,
        )
        return track_format_widget(window, combo)

    def _zoom_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "zoom_combo", None),
            window._apply_zoom,
            78,
            "显示比例",
            parent,
        )

    def _number_format_combo(parent: QWidget) -> QWidget:
        combo = make_mirrored_combo(
            getattr(window, "num_format_combo", None),
            window._apply_number_format_label,
            92,
            "数字格式",
            parent,
        )
        combo.setObjectName("Ledger_NumberFormatCombo")
        return track_format_widget(window, combo)

    def _fill_color_btn(parent: QWidget) -> QWidget:
        button = make_ribbon_color_button(
            "fill", "#FFFF00", "填充颜色", window._apply_fill_color, parent
        )
        return track_format_widget(window, button)

    def _font_color_btn(parent: QWidget) -> QWidget:
        button = make_ribbon_color_button(
            "font", "#FF0000", "字体颜色", window._apply_font_color, parent
        )
        return track_format_widget(window, button)

    def _object_arrange_items() -> tuple[RibbonItemSpec | str, ...]:
        return (
            "bringToFront",
            "bringForward",
            "sendBackward",
            "sendToBack",
            RibbonItemSpec(cmd="selectionPane", label="选择窗格..."),
            RibbonItemSpec(
                cmd="objAlignMenu", label="对齐", drop=True, menu_builder=align_menu(window)
            ),
            "draw_group",
            "draw_ungroup",
            RibbonItemSpec(
                cmd="objRotateMenu", label="旋转", drop=True, menu_builder=rotate_menu(window)
            ),
        )

    def _chart_selection_items() -> tuple[RibbonItemSpec, ...]:
        return (
            RibbonItemSpec(
                cmd="chartElements",
                label="图表元素",
                drop=True,
                menu_builder=chart_elements_menu(window),
            ),
            RibbonItemSpec(cmd="chartFormatSelection", label="设置所选内容格式"),
            RibbonItemSpec(cmd="chartResetStyle", label="重设以匹配样式"),
        )

    def _object_size_group(*first: RibbonItemSpec) -> RibbonGroupSpec:
        return RibbonGroupSpec(
            label="大小",
            launcher="objSizeProps",
            items=(
                *first,
                RibbonItemSpec(widget_factory=shape_height_box(window), label="形状高度"),
                RibbonItemSpec(widget_factory=shape_width_box(window), label="形状宽度"),
                "objSizeProps",
            ),
        )

    def _shape_style_items() -> tuple[RibbonItemSpec | str, ...]:
        return (
            RibbonItemSpec(
                cmd="shapeQuickStyles",
                size="large",
                label="快速样式",
                drop=True,
                menu_builder=quick_styles_menu(window),
            ),
            RibbonItemSpec(
                cmd="shapeFill", label="形状填充", drop=True, menu_builder=fill_menu(window)
            ),
            RibbonItemSpec(
                cmd="shapeOutline", label="形状轮廓", drop=True, menu_builder=outline_menu(window)
            ),
            RibbonItemSpec(
                cmd="shapeEffects", label="形状效果", drop=True, menu_builder=effects_menu(window)
            ),
        )

    def _formula_category_menu(category: str):
        def _build() -> QMenu:
            from atboffice.modules.spreadsheet.calc.fn_info import ALL_FUNCTIONS_CATALOG

            menu = QMenu(window)
            names = sorted(
                name
                for name, info in ALL_FUNCTIONS_CATALOG.items()
                if (getattr(info, "category", None) or "") == category
            )
            for fn_name in names:
                act = menu.addAction(fn_name)
                info = ALL_FUNCTIONS_CATALOG.get(fn_name)
                desc = getattr(info, "description", "") if info is not None else ""
                if desc:
                    act.setToolTip(desc)
                act.triggered.connect(lambda _c=False, n=fn_name: open_function(window, n))
            return menu

        return _build

    qat = (
        "new",
        "open",
        "save",
        "printPreview",
        RibbonItemSpec(
            cmd="undo",
            size="small",
            split=True,
            menu_builder=_menu_from(window, "standard", "undo"),
        ),
        RibbonItemSpec(
            cmd="redo",
            size="small",
            split=True,
            menu_builder=_menu_from(window, "standard", "redo"),
        ),
    )

    file_actions = (
        "new",
        "open",
        "recent_files",
        "-",
        "save",
        "save_as",
        "-",
        "pageSetup",
        "printPreview",
        "print",
        "export_pdf",
        "saveAndSend",
        "-",
        "security_options",
        "properties",
        "-",
        "customizeToolbar",
        "tools_options",
        "help",
        "about",
        "-",
        "close",
        "file_exit",
    )

    tabs = (
        RibbonTabSpec(
            tab_id="home",
            label="开始",
            groups=(
                RibbonGroupSpec(
                    label="剪贴板",
                    launcher="officeClipboard",
                    items=(
                        paste_item(window),
                        "cut",
                        "copy",
                        "formatPainter",
                    ),
                ),
                RibbonGroupSpec(
                    label="字体",
                    icon="font",
                    launcher="format_font",
                    items=(
                        RibbonItemSpec(
                            row=(
                                RibbonItemSpec(widget_factory=_font_combo),
                                RibbonItemSpec(widget_factory=_size_combo),
                                "increaseFont",
                                "decreaseFont",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "bold",
                                "italic",
                                "underline",
                                "|",
                                RibbonItemSpec(
                                    cmd="bordersApply",
                                    size="small",
                                    split=True,
                                    menu_builder=_menu_from(
                                        window, "formatting", cmd_id="bordersApply"
                                    ),
                                ),
                                RibbonItemSpec(widget_factory=_fill_color_btn),
                                RibbonItemSpec(widget_factory=_font_color_btn),
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="对齐方式",
                    launcher="format_cells",
                    items=(
                        RibbonItemSpec(
                            row=(
                                "alignTop",
                                "alignMiddle",
                                "alignBottom",
                                "|",
                                "wrapText",
                                "decIndent",
                                "incIndent",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "alignLeft",
                                "alignCenter",
                                "alignRight",
                                "|",
                                "mergeCenter",
                                RibbonItemSpec(
                                    cmd="orientationMenu",
                                    size="small",
                                    drop=True,
                                    menu_builder=orientation_menu(window),
                                ),
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="数字",
                    launcher="format_cells",
                    items=(
                        RibbonItemSpec(row=(RibbonItemSpec(widget_factory=_number_format_combo),)),
                        RibbonItemSpec(
                            row=(
                                "currencyStyle",
                                "percentStyle",
                                "commaStyle",
                                "|",
                                "incDecimal",
                                "decDecimal",
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="样式",
                    en_label="Styles",
                    items=(
                        RibbonItemSpec(cmd="condFormat", size="large", label="条件格式"),
                        RibbonItemSpec(
                            cmd="formatAsTable",
                            label="套用表格格式",
                            drop=True,
                            menu_builder=table_styles_menu(window),
                        ),
                        RibbonItemSpec(
                            cmd="cellStylesMenu",
                            label="单元格样式",
                            drop=True,
                            menu_builder=cell_styles_menu(window),
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="单元格",
                    en_label="Cells",
                    items=(
                        "insertCellsMenu",
                        "deleteCellsMenu",
                        RibbonItemSpec(cmd="format_cells", label="格式"),
                    ),
                ),
                RibbonGroupSpec(
                    label="编辑",
                    en_label="Editing",
                    items=(
                        RibbonItemSpec(
                            row=(
                                RibbonItemSpec(
                                    cmd="autoSum",
                                    size="small",
                                    label="求和",
                                    split=True,
                                    menu_builder=_menu_from(window, "standard", cmd_id="autoSum"),
                                ),
                                RibbonItemSpec(cmd="fillDown", size="small", label="填充"),
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                RibbonItemSpec(
                                    label="清除",
                                    icon="eraser",
                                    size="small",
                                    drop=True,
                                    menu_builder=_menu_actions(
                                        window,
                                        (
                                            "clearAll",
                                            "clearFormats",
                                            "clearContents",
                                            "clearComments",
                                        ),
                                    ),
                                ),
                            )
                        ),
                        RibbonItemSpec(
                            label="排序和筛选",
                            icon="sortAsc",
                            drop=True,
                            menu_builder=_menu_actions(
                                window,
                                (
                                    "sortAsc",
                                    "sortDesc",
                                    "sortDlg",
                                    "-",
                                    "autoFilter",
                                    "showAllFilter",
                                    "advancedFilter",
                                ),
                            ),
                        ),
                        RibbonItemSpec(
                            label="查找和选择",
                            icon="find",
                            drop=True,
                            menu_builder=_menu_actions(window, ("find", "replace", "selectAll")),
                        ),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="insert",
            label="插入",
            groups=(
                RibbonGroupSpec(
                    label="表格",
                    items=(
                        RibbonItemSpec(cmd="data_pivottable", size="large", label="数据透视表"),
                        RibbonItemSpec(cmd="insertTable", size="large", label="表格"),
                    ),
                ),
                RibbonGroupSpec(
                    label="插图",
                    items=(
                        RibbonItemSpec(cmd="insertPicture", size="large", label="图片"),
                        "insert_clipart",
                        RibbonItemSpec(
                            cmd="insertShape",
                            size="large",
                            label="形状",
                            drop=True,
                            menu_builder=window.shape_gallery_menu,
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="图表",
                    items=(
                        RibbonItemSpec(cmd="chartWizard", size="large", label="图表向导"),
                        "chart_type_column",
                        "chart_type_line",
                        "chart_type_pie",
                        "chart_type_bar",
                        "insertChart",
                        "insertPivotChart",
                        RibbonItemSpec(
                            cmd="otherCharts",
                            label="其他图表",
                            drop=True,
                            menu_builder=other_charts_menu(window),
                        ),
                        "allChartTypes",
                    ),
                ),
                RibbonGroupSpec(
                    label="迷你图",
                    icon="chart",
                    items=(
                        RibbonItemSpec(cmd="sparklineLine", label="折线图"),
                        RibbonItemSpec(cmd="sparklineColumn", label="柱形图"),
                        RibbonItemSpec(cmd="sparklineWinLoss", label="盈亏"),
                        RibbonItemSpec(cmd="sparklineClear", label="清除迷你图"),
                    ),
                ),
                RibbonGroupSpec(
                    label="链接",
                    items=(RibbonItemSpec(cmd="hyperlink", size="large", label="超链接"),),
                ),
                RibbonGroupSpec(
                    label="文本",
                    items=(
                        RibbonItemSpec(cmd="insertTextBox", size="large", label="文本框"),
                        "headerFooter",
                        "insert_wordart",
                    ),
                ),
                RibbonGroupSpec(
                    label="符号",
                    items=(RibbonItemSpec(cmd="insert_symbol", size="large", label="符号"),),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="pageLayout",
            label="页面布局",
            groups=(
                RibbonGroupSpec(
                    label="主题",
                    items=(
                        RibbonItemSpec(cmd="theme_selector", size="large", label="主题"),
                        RibbonItemSpec(
                            cmd="themeEffects",
                            label="效果",
                            drop=True,
                            menu_builder=theme_effects_menu(window),
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="页面设置",
                    launcher="pageSetup",
                    items=(
                        RibbonItemSpec(cmd="pageSetup", size="large", label="页面设置"),
                        "setPrintArea",
                        RibbonItemSpec(cmd="insert_page_break", size="large", label="分页符"),
                        RibbonItemSpec(cmd="sheetBackground", size="large", label="背景..."),
                        "printTitles",
                    ),
                ),
                RibbonGroupSpec(
                    label="调整为合适大小",
                    launcher="pageSetup",
                    items=(
                        RibbonItemSpec(widget_factory=fit_width_combo(window), label="宽度:"),
                        RibbonItemSpec(widget_factory=fit_height_combo(window), label="高度:"),
                        RibbonItemSpec(widget_factory=fit_scale_spin(window), label="缩放比例:"),
                    ),
                ),
                RibbonGroupSpec(
                    label="排列",
                    items=_object_arrange_items(),
                ),
                RibbonGroupSpec(
                    label="边框",
                    items=("drawBorder", "eraseBorder"),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="formulas",
            label="公式",
            groups=(
                RibbonGroupSpec(
                    label="函数库",
                    items=(
                        RibbonItemSpec(cmd="insert_function", size="large", label="插入函数"),
                        RibbonItemSpec(
                            cmd="recentFunctions",
                            label="最近使用的函数",
                            drop=True,
                            menu_builder=recent_functions_menu(window),
                        ),
                        RibbonItemSpec(
                            cmd="autoSum",
                            size="large",
                            label="自动求和",
                            split=True,
                            menu_builder=_menu_from(window, "standard", cmd_id="autoSum"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_financial",
                            label="财务",
                            drop=True,
                            menu_builder=_formula_category_menu("Financial"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_logical",
                            label="逻辑",
                            drop=True,
                            menu_builder=_formula_category_menu("Logical"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_text",
                            label="文本",
                            drop=True,
                            menu_builder=_formula_category_menu("Text"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_datetime",
                            label="日期和时间",
                            drop=True,
                            menu_builder=_formula_category_menu("Date & Time"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_lookup",
                            label="查找与引用",
                            drop=True,
                            menu_builder=_formula_category_menu("Lookup & Reference"),
                        ),
                        RibbonItemSpec(
                            cmd="formula_cat_math",
                            label="数学和三角函数",
                            drop=True,
                            menu_builder=_formula_category_menu("Math & Trig"),
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="定义的名称",
                    items=(
                        RibbonItemSpec(cmd="defineName", size="large", label="定义名称"),
                        RibbonItemSpec(
                            cmd="useInFormula",
                            label="用于公式",
                            drop=True,
                            menu_builder=use_in_formula_menu(window),
                        ),
                        RibbonItemSpec(cmd="createNames", label="根据所选内容创建..."),
                    ),
                ),
                RibbonGroupSpec(
                    label="公式审核",
                    items=(
                        "tracePrecedents",
                        "traceDependents",
                        "removeArrows",
                        "traceError",
                        "evaluateFormula",
                        "showFormulas",
                        RibbonItemSpec(cmd="watchWindow", size="large", label="监视窗口"),
                    ),
                ),
                RibbonGroupSpec(
                    label="计算",
                    items=(
                        RibbonItemSpec(
                            cmd="calcOptionsMenu",
                            size="large",
                            label="计算选项",
                            drop=True,
                            menu_builder=calc_options_menu(window),
                        ),
                        "calcNow",
                        "calcSheet",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="data",
            label="数据",
            groups=(
                RibbonGroupSpec(
                    label="获取外部数据",
                    items=(RibbonItemSpec(cmd="importHtml", size="large", label="导入网页表格"),),
                ),
                RibbonGroupSpec(
                    label="连接",
                    items=(
                        RibbonItemSpec(cmd="refreshAll", size="large", label="全部刷新"),
                        "dataConnections",
                        "editLinks",
                    ),
                ),
                RibbonGroupSpec(
                    label="排序和筛选",
                    items=(
                        RibbonItemSpec(row=("sortAsc", "sortDesc")),
                        RibbonItemSpec(cmd="sortDlg", size="large", label="排序"),
                        RibbonItemSpec(cmd="autoFilter", size="large", label="筛选"),
                        "showAllFilter",
                        "advancedFilter",
                    ),
                ),
                RibbonGroupSpec(
                    label="数据工具",
                    items=(
                        RibbonItemSpec(cmd="textToColumns", size="large", label="分列"),
                        "removeDuplicates",
                        RibbonItemSpec(
                            cmd="validation",
                            split=True,
                            menu_builder=_menu_from(window, "auditing", cmd_id="validation"),
                        ),
                        "circleInvalid",
                        "clearCircles",
                        "consolidate",
                    ),
                ),
                RibbonGroupSpec(
                    label="预测",
                    items=("scenarios", "tools_goal_seek", "dataTable", "tools_solver"),
                ),
                RibbonGroupSpec(
                    label="分级显示",
                    launcher="outlineSettings",
                    items=(
                        RibbonItemSpec(cmd="outlineGroup", size="large", label="创建组"),
                        RibbonItemSpec(cmd="outlineUngroup", size="large", label="取消组合"),
                        RibbonItemSpec(cmd="data_subtotals", size="large", label="分类汇总"),
                        "outlineShowDetail",
                        "outlineHideDetail",
                        "outlineClear",
                        RibbonItemSpec(cmd="outlineSettings", label="分组和分级显示设置"),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="review",
            label="审阅",
            groups=(
                RibbonGroupSpec(
                    label="校对",
                    items=(
                        RibbonItemSpec(cmd="spelling", size="large", label="拼写检查"),
                        "research",
                        "thesaurus",
                    ),
                ),
                RibbonGroupSpec(
                    label="中文简繁转换",
                    icon="language",
                    items=("toSimplified", "toTraditional", "convertChinese"),
                ),
                RibbonGroupSpec(
                    label="批注",
                    items=(
                        RibbonItemSpec(cmd="rev_insertComment", size="large", label="新建批注"),
                        "deleteComment",
                        "prevComment",
                        "nextComment",
                        "showHideComment",
                        "showComments",
                    ),
                ),
                RibbonGroupSpec(
                    label="更改",
                    items=(
                        RibbonItemSpec(cmd="protectSheet", size="large", label="保护工作表"),
                        RibbonItemSpec(cmd="protectWorkbook", size="large", label="保护工作簿"),
                        "shareWorkbook",
                        "protectShareWorkbook",
                        "allowEditRanges",
                        RibbonItemSpec(
                            cmd="trackChangesMenu",
                            label="修订",
                            drop=True,
                            menu_builder=track_changes_menu(window),
                        ),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="view",
            label="视图",
            groups=(
                RibbonGroupSpec(
                    label="工作簿视图",
                    items=(
                        RibbonItemSpec(cmd="view_normal", size="large", label="普通"),
                        RibbonItemSpec(cmd="view_page_layout", size="large", label="页面布局"),
                        RibbonItemSpec(cmd="view_page_break", size="large", label="分页预览"),
                        RibbonItemSpec(cmd="customViews", size="large", label="自定义视图..."),
                        "view_fullscreen",
                    ),
                ),
                RibbonGroupSpec(
                    label="显示",
                    items=(
                        "viewRuler",
                        "view_gridlines",
                        "view_formula_bar",
                        "view_headers",
                        "taskPane",
                    ),
                ),
                RibbonGroupSpec(
                    label="显示比例",
                    items=(
                        RibbonItemSpec(cmd="sheet_zoom", size="large", label="显示比例"),
                        "zoom100",
                        "zoomSelection",
                        RibbonItemSpec(widget_factory=_zoom_combo),
                    ),
                ),
                RibbonGroupSpec(
                    label="窗口",
                    items=(
                        RibbonItemSpec(cmd="newWindow", size="large", label="新建窗口"),
                        "windowSplit",
                        "freezePanes",
                        "freezeTopRow",
                        "freezeFirstCol",
                        "unfreezePanes",
                        "rowHide",
                        "rowUnhide",
                        "window_bring_all",
                        "window_minimize",
                        "arrangeAll",
                        "viewSideBySide",
                        "synchronousScrolling",
                        "resetWindowPosition",
                        RibbonItemSpec(cmd="saveWorkspace", size="large", label="保存工作区..."),
                        RibbonItemSpec(
                            cmd="switchWindows",
                            drop=True,
                            menu_builder=switch_windows_menu(window),
                        ),
                    ),
                ),
            ),
        ),
    )

    contextual = (
        RibbonContextSetSpec(
            set_id="chart",
            set_label="图表工具",
            when=lambda: _ledger_selected_kind(window) == "chart",
            tabs=(
                RibbonTabSpec(
                    tab_id="chartDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(
                            label="类型",
                            items=(
                                RibbonItemSpec(
                                    cmd="chart_type_menu",
                                    size="large",
                                    label="更改图表类型",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "chart", tooltip_src="图表类型(&T)"
                                    ),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="数据",
                            items=(
                                RibbonItemSpec(cmd="chartWizard", size="large", label="图表向导"),
                                RibbonItemSpec(
                                    cmd="chartSwitchRowCol", size="large", label="切换行/列"
                                ),
                                RibbonItemSpec(cmd="chartSelectData", label="选择数据..."),
                                "chartSaveTemplate",
                                "chartApplyTemplate",
                                "chart_by_row",
                                "chart_by_col",
                                "chart_legend",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="图表布局",
                            items=(
                                RibbonItemSpec(
                                    cmd="chartQuickLayout",
                                    size="large",
                                    label="快速布局",
                                    drop=True,
                                    menu_builder=quick_layout_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="位置",
                            items=(
                                RibbonItemSpec(cmd="chartMove", size="large", label="移动图表..."),
                            ),
                        ),
                    ),
                ),
                RibbonTabSpec(
                    tab_id="chartLayout",
                    label="布局",
                    groups=(
                        RibbonGroupSpec(label="当前所选内容", items=_chart_selection_items()),
                        RibbonGroupSpec(
                            label="标签",
                            items=(
                                RibbonItemSpec(cmd="chart_title", size="large", label="图表标题"),
                                RibbonItemSpec(
                                    cmd="chart_axis_titles", size="large", label="坐标轴标题"
                                ),
                                "chart_legend",
                                "chart_data_labels",
                                "chart_data_table",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="坐标轴",
                            items=(
                                RibbonItemSpec(
                                    cmd="chartAxes",
                                    size="large",
                                    label="坐标轴",
                                    drop=True,
                                    menu_builder=axes_menu(window),
                                ),
                                RibbonItemSpec(cmd="chart_gridlines", size="large", label="网格线"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="背景",
                            items=(
                                RibbonItemSpec(
                                    cmd="chartPlotArea",
                                    size="large",
                                    label="绘图区",
                                    drop=True,
                                    menu_builder=plot_area_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="chartWall",
                                    label="图表背景墙",
                                    drop=True,
                                    menu_builder=chart_wall_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="chartFloor",
                                    label="图表基底",
                                    drop=True,
                                    menu_builder=chart_floor_menu(window),
                                ),
                                RibbonItemSpec(cmd="chartRotation", label="三维旋转..."),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="分析",
                            items=(
                                RibbonItemSpec(
                                    cmd="chartTrendline",
                                    size="large",
                                    label="趋势线",
                                    drop=True,
                                    menu_builder=trendline_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="chartErrorBars",
                                    size="large",
                                    label="误差线",
                                    drop=True,
                                    menu_builder=error_bars_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="chartLines",
                                    label="折线",
                                    drop=True,
                                    menu_builder=chart_lines_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="chartUpDownBars",
                                    label="涨/跌柱线",
                                    drop=True,
                                    menu_builder=up_down_bars_menu(window),
                                ),
                            ),
                        ),
                    ),
                ),
                RibbonTabSpec(
                    tab_id="chartFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="当前所选内容",
                            items=(
                                *_chart_selection_items(),
                                RibbonItemSpec(cmd="formatObject", label="设置对象格式"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=_object_arrange_items(),
                        ),
                        RibbonGroupSpec(label="形状样式", items=_shape_style_items()),
                        RibbonGroupSpec(
                            label="艺术字样式",
                            icon="wordart",
                            items=(
                                RibbonItemSpec(
                                    cmd="formatTextEffects", label="设置文字效果格式..."
                                ),
                            ),
                        ),
                        _object_size_group(),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="picture",
            set_label="图片工具",
            when=lambda: _ledger_selected_kind(window) == "picture",
            tabs=(
                RibbonTabSpec(
                    tab_id="pictureFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="调整",
                            items=(
                                RibbonItemSpec(
                                    cmd="picRemoveBackground", size="large", label="删除背景"
                                ),
                                RibbonItemSpec(
                                    cmd="picCorrections",
                                    size="large",
                                    label="更正",
                                    drop=True,
                                    menu_builder=corrections_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picColor",
                                    label="颜色",
                                    drop=True,
                                    menu_builder=color_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picArtistic",
                                    label="艺术效果",
                                    drop=True,
                                    menu_builder=artistic_menu(window),
                                ),
                                RibbonItemSpec(cmd="picCompress", label="压缩图片..."),
                                RibbonItemSpec(cmd="picChange", label="更改图片..."),
                                RibbonItemSpec(cmd="picReset", label="重设图片"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="图片样式",
                            launcher="formatObject",
                            items=(
                                RibbonItemSpec(
                                    cmd="picStyles",
                                    size="large",
                                    label="快速样式",
                                    drop=True,
                                    menu_builder=picture_styles_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picBorder",
                                    label="图片边框",
                                    drop=True,
                                    menu_builder=outline_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picEffects",
                                    label="图片效果",
                                    drop=True,
                                    menu_builder=effects_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picLayout",
                                    label="图片版式",
                                    drop=True,
                                    menu_builder=picture_layout_menu(window),
                                ),
                                RibbonItemSpec(cmd="formatObject", label="设置对象格式"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=_object_arrange_items(),
                        ),
                        _object_size_group(
                            RibbonItemSpec(cmd="picCrop", size="large", label="裁剪")
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="drawing",
            set_label="绘图工具",
            when=lambda: _ledger_selected_kind(window) == "drawing",
            tabs=(
                RibbonTabSpec(
                    tab_id="drawingFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="插入形状",
                            items=(
                                RibbonItemSpec(
                                    cmd="insertShape",
                                    size="large",
                                    label="自选图形",
                                    drop=True,
                                    menu_builder=window.shape_gallery_menu,
                                ),
                                RibbonItemSpec(
                                    cmd="editShape",
                                    label="编辑形状",
                                    drop=True,
                                    menu_builder=edit_shape_menu(window),
                                ),
                                "insertTextBox",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="形状样式",
                            launcher="formatObject",
                            items=_shape_style_items(),
                        ),
                        RibbonGroupSpec(
                            label="艺术字样式",
                            icon="wordart",
                            items=(
                                RibbonItemSpec(
                                    cmd="textFill",
                                    label="文本填充",
                                    drop=True,
                                    menu_builder=text_fill_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="textOutline",
                                    label="文本轮廓",
                                    drop=True,
                                    menu_builder=text_outline_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="textEffects",
                                    label="文本效果",
                                    drop=True,
                                    menu_builder=text_effects_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="formatTextEffects", label="设置文字效果格式..."
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=_object_arrange_items(),
                        ),
                        _object_size_group(),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="list",
            set_label="表格工具",
            when=lambda: _ledger_in_list(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="listDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(
                            label="属性",
                            items=(
                                RibbonItemSpec(cmd="tableRename", label="表名称:"),
                                RibbonItemSpec(cmd="tableResize", label="调整表格大小"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="工具",
                            items=(
                                RibbonItemSpec(
                                    cmd="convertToRange", size="large", label="转换为区域"
                                ),
                                RibbonItemSpec(cmd="data_pivottable", label="通过数据透视表汇总"),
                                "removeDuplicates",
                                "sortDlg",
                                "autoFilter",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="表格样式选项",
                            items=(
                                "tableHeaderRow",
                                "totalRow",
                                "tableBandedRows",
                                "tableFirstColumn",
                                "tableLastColumn",
                                "tableBandedColumns",
                                "insertRows",
                                "insertCols",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    return RibbonSpec(
        app_id="ledger",
        qat=qat,
        file_actions=file_actions,
        tabs=tabs,
        contextual=contextual,
        icons=icons,
    )
