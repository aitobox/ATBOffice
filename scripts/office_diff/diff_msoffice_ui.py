#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Compare live Microsoft Office 2010 UI trees against ATBOffice Ribbon, Classic, and ActionRegistry."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

CLASSIFICATION_CREDITS: dict[str, float] = {
    "MATCH": 1.0,
    "PARTIAL": 0.5,
    "CLASSIC_ONLY": 0.5,
    "STUB_OR_BROKEN": 0.0,
    "MISSING": 0.0,
}

PRIORITY_WEIGHTS: dict[str, int] = {
    "must": 3,
    "should": 2,
    "could": 1,
}

# Core Office 2010 keyboard shortcuts not always exposed via Ribbon UIA tooltips.
CURATED_SHORTCUTS: dict[str, list[dict[str, str]]] = {
    "word": [
        {"shortcut": "Ctrl+B", "meaning": "Bold", "aliases": "bold"},
        {"shortcut": "Ctrl+I", "meaning": "Italic", "aliases": "italic"},
        {"shortcut": "Ctrl+U", "meaning": "Underline", "aliases": "underline"},
        {"shortcut": "Ctrl+L", "meaning": "Align Left", "aliases": "alignLeft"},
        {"shortcut": "Ctrl+E", "meaning": "Center", "aliases": "alignCenter"},
        {"shortcut": "Ctrl+R", "meaning": "Align Right", "aliases": "alignRight"},
        {"shortcut": "Ctrl+J", "meaning": "Justify", "aliases": "justify"},
        {"shortcut": "Ctrl+Z", "meaning": "Undo", "aliases": "undo"},
        {"shortcut": "Ctrl+Y", "meaning": "Redo", "aliases": "redo"},
        {"shortcut": "Ctrl+F", "meaning": "Find", "aliases": "find"},
        {"shortcut": "Ctrl+H", "meaning": "Replace", "aliases": "replace"},
        {"shortcut": "Ctrl+G", "meaning": "Go To", "aliases": "goTo"},
        {"shortcut": "Ctrl+K", "meaning": "Insert Hyperlink", "aliases": "hyperlink"},
        {"shortcut": "Ctrl+Enter", "meaning": "Page Break", "aliases": "insert_page_break"},
        {"shortcut": "Ctrl+Shift+C", "meaning": "Copy Formatting", "aliases": "wsCopyFormat"},
        {"shortcut": "Ctrl+Shift+V", "meaning": "Paste Formatting", "aliases": "wsPasteFormat"},
        {
            "shortcut": "Ctrl+Space",
            "meaning": "Clear Character Formatting",
            "aliases": "wsClearCharFormat",
        },
        {"shortcut": "F7", "meaning": "Spelling & Grammar", "aliases": "spelling"},
        {"shortcut": "Alt+Ctrl+M", "meaning": "Insert Comment", "aliases": "insertComment"},
        {"shortcut": "Ctrl+Shift+E", "meaning": "Track Changes", "aliases": "trackChanges"},
    ],
    "excel": [
        {"shortcut": "F2", "meaning": "Edit Active Cell", "aliases": ""},
        {"shortcut": "Ctrl+1", "meaning": "Format Cells Dialog", "aliases": "format_cells"},
        {"shortcut": "Alt+=", "meaning": "AutoSum", "aliases": "autoSum"},
        {"shortcut": "Ctrl+Shift+L", "meaning": "Toggle AutoFilter", "aliases": "data_filter"},
        {"shortcut": "Ctrl+;", "meaning": "Insert Current Date", "aliases": ""},
        {"shortcut": "Ctrl+Shift+:", "meaning": "Insert Current Time", "aliases": ""},
        {"shortcut": "Alt+Enter", "meaning": "New Line in Cell", "aliases": ""},
        {"shortcut": "F4", "meaning": "Toggle Absolute Ref / Repeat", "aliases": ""},
        {"shortcut": "Ctrl+D", "meaning": "Fill Down", "aliases": "fillDown"},
        {"shortcut": "Ctrl+R", "meaning": "Fill Right", "aliases": "fillRight"},
        {"shortcut": "Ctrl+K", "meaning": "Insert Hyperlink", "aliases": "hyperlink"},
        {"shortcut": "Ctrl+F", "meaning": "Find", "aliases": "find"},
        {"shortcut": "Ctrl+H", "meaning": "Replace", "aliases": "replace"},
        {"shortcut": "Shift+F11", "meaning": "Insert New Worksheet", "aliases": "insertWorksheet"},
        {"shortcut": "Ctrl+B", "meaning": "Bold", "aliases": "bold"},
        {"shortcut": "Ctrl+Z", "meaning": "Undo", "aliases": "undo"},
    ],
    "powerpoint": [
        {"shortcut": "Ctrl+M", "meaning": "New Slide", "aliases": "newSlide"},
        {"shortcut": "Ctrl+D", "meaning": "Duplicate Slide / Object", "aliases": "duplicateSlide"},
        {
            "shortcut": "F5",
            "meaning": "Start Slide Show from Beginning",
            "aliases": "view_slideshow,start_slideshow",
        },
        {
            "shortcut": "Shift+F5",
            "meaning": "Start Slide Show from Current Slide",
            "aliases": "start_slideshow_current",
        },
        {"shortcut": "Ctrl+G", "meaning": "Group Objects", "aliases": "group,draw_group"},
        {
            "shortcut": "Ctrl+Shift+G",
            "meaning": "Ungroup Objects",
            "aliases": "ungroup,draw_ungroup",
        },
        {"shortcut": "Ctrl+K", "meaning": "Insert Hyperlink", "aliases": "hyperlink"},
        {"shortcut": "Ctrl+F", "meaning": "Find", "aliases": "find"},
        {"shortcut": "Ctrl+H", "meaning": "Replace", "aliases": "replace"},
        {"shortcut": "F7", "meaning": "Spelling", "aliases": "spelling"},
        {"shortcut": "Alt+Shift+Left", "meaning": "Promote Outline / List", "aliases": "promote"},
        {"shortcut": "Alt+Shift+Right", "meaning": "Demote Outline / List", "aliases": "demote"},
        {"shortcut": "Ctrl+B", "meaning": "Bold", "aliases": "bold"},
        {"shortcut": "Ctrl+Z", "meaning": "Undo", "aliases": "undo"},
    ],
}

# Semantic alias map: normalized MS Office label -> candidate ATBOffice action IDs / normalized labels.
SEMANTIC_ALIASES: dict[str, list[str]] = {
    # Shared File / QAT / Clipboard / Editing
    "保存": ["save"],
    "另存为": ["save_as"],
    "打开": ["open"],
    "关闭": ["close"],
    "关闭演示文稿": ["close"],
    "新建空白文档": ["new"],
    "新建": ["new"],
    "打印预览和打印": ["printPreview", "print"],
    "打印": ["print"],
    "打印预览": ["printPreview"],
    "撤消": ["undo"],
    "无法撤消": ["undo"],
    "撤消最后一个": ["undo"],
    "恢复": ["redo"],
    "重复": ["redo"],
    "重复新建": ["redo"],
    "无法重复": ["redo"],
    "剪切": ["cut"],
    "复制": ["copy"],
    "粘贴": ["paste"],
    "选择性粘贴": ["pasteSpecial"],
    "格式刷": ["painter", "formatPainter"],
    "office 剪贴板": ["officeClipboard"],
    "剪贴板": ["officeClipboard"],
    "查找": ["find"],
    "查找和选择": ["find"],
    "替换": ["replace"],
    "全选": ["selectAll"],
    "选择": ["selectObjects", "selectAll"],
    "选项": ["tools_options"],
    # File tab pages: ATBOffice has the first as a submenu and the second as a dialog.
    "最近所用文件": ["recent_files"],
    "信息": ["properties"],
    "退出": ["exit", "file_exit"],
    "帮助": ["help"],
    # Font & Text
    "字体": ["format_font", "Quire_FontCombo", "Ledger_FontCombo", "Lectern_FontCombo", "font"],
    "字号": ["Quire_SizeCombo", "Ledger_SizeCombo", "Lectern_SizeCombo", "fontSize"],
    "增大字体": ["wsFontLarger", "growFont"],
    "增大字号": ["growFont", "wsFontLarger"],
    "缩小字体": ["wsFontSmaller", "shrinkFont"],
    "减小字号": ["shrinkFont", "wsFontSmaller"],
    "加粗": ["bold"],
    "倾斜": ["italic"],
    "下划线": ["underline"],
    "删除线": ["strikethrough"],
    "下标": ["wsSubscript", "subscript"],
    "上标": ["superscript", "wsSuperscript"],
    "更改大小写": ["changeCase", "format_change_case"],
    "清除格式": ["clearFormats", "wsClearCharFormat"],
    "清除所有格式": ["clearFormats", "wsClearCharFormat"],
    "以不同颜色突出显示文本": ["highlight", "highlightColor"],
    "文本突出显示颜色": ["highlight", "highlightColor"],
    "突出显示": ["highlight", "highlightColor"],
    "字体颜色": ["fontColor", "textColor"],
    "阴影": ["shadowText"],
    "字符间距": ["charSpacing", "wa_spacing_normal"],
    # Paragraph & Alignment
    "左对齐": ["alignLeft"],
    "文本左对齐": ["alignLeft"],
    "居中": ["alignCenter"],
    "右对齐": ["alignRight"],
    "文本右对齐": ["alignRight"],
    "两端对齐": ["justify"],
    "分散对齐": ["distribute"],
    "项目符号": ["bullets"],
    "编号": ["numbering", "insert_page_number"],
    "减少缩进量": ["decIndent", "promote"],
    "增加缩进量": ["incIndent", "demote"],
    "行距": ["lineSpacing_menu", "lineSpacing"],
    "行和段落间距": ["lineSpacing_menu", "lineSpacing"],
    # Ledger's fill colour picker is a widget (_fill_color_btn) labelled 填充颜色.
    "底纹": ["tbl_shade_yellow", "fillColor", "shading", "填充颜色", "Fill Color"],
    "边框": ["borderBtn", "bordersApply", "bordersPalette", "tableBordersAll", "format_borders"],
    "下框线": ["border_bottom", "tbl_border_bottom"],
    "显示/隐藏编辑标记": ["showMarks"],
    "段落": ["format_paragraph"],
    "样式": ["stylesPane", "Quire_StyleCombo", "diagram_style_menu"],
    "快速样式": ["stylesPane"],
    "更改样式": ["stylesPane"],
    "排序": ["tableSort", "sortDlg", "sortAsc"],
    # Insert
    "分页": ["insert_page_break", "pageBreak"],
    "分页符": ["insert_page_break", "pageBreak"],
    "表格": ["table_insert", "tb_table_drop", "insertTable", "tbl_insert_table"],
    "绘制表格": ["drawTable"],
    "图片": ["insert_picture", "insertPicture", "pic_insert", "draw_insertPicture"],
    "剪贴画": ["insert_clipart", "insertClipArt"],
    "形状": ["autoshapes_menu", "insert_shape", "insertShape", "autoShapes"],
    "smartart": ["insertSmartArt", "draw_insertDiagram", "insert_diagram", "insertDiagram"],
    "图表": ["insertChart", "chartWizard", "insert_chart"],
    "超链接": ["hyperlink"],
    "书签": ["bookmark", "insert_bookmark"],
    "交叉引用": ["crossReference", "insert_cross_ref"],
    "页眉": ["headerFooter", "insertHeader"],
    "页脚": ["headerFooter", "insertFooter", "hfPageNum"],
    "页眉和页脚": ["headerFooter"],
    "页码": ["insert_page_number", "hfPageNum"],
    "文本框": ["textBox", "insertTextBox", "drawTextBox"],
    "横排文本框": ["textBox", "insertTextBox"],
    "艺术字": ["insert_wordart", "insertWordArt", "wordartGallery", "wa_insert"],
    "首字下沉": ["dropCap", "format_drop_cap"],
    "日期和时间": ["insert_date_time", "hfDate"],
    "公式": ["insertEquation", "insert_function"],
    "符号": ["insert_symbol", "insertSymbol"],
    # Word Page Layout & References & Mailings & Review & View
    "主题": ["theme_selector", "slideDesign"],
    "页边距": ["pageSetup"],
    "纸张方向": ["pageSetup"],
    "纸张大小": ["pageSetup"],
    "页面设置": ["pageSetup"],
    "分栏": ["columns_menu", "columns"],
    "分隔符": ["break", "insert_page_break"],
    "断字": ["hyphenation"],
    "水印": ["watermark", "format_watermark"],
    "页面颜色": ["background", "format_background"],
    "页面边框": ["format_borders"],
    "左缩进": ["format_paragraph"],
    "右缩进": ["format_paragraph"],
    "段前间距": ["format_paragraph"],
    "段后间距": ["format_paragraph"],
    "文字方向": ["textDirection"],
    "自动换行": ["pic_wrap_mode", "wa_wrap_mode", "wrap_square", "wrapText"],
    "位置": ["formatObject"],
    "置于顶层": ["draw_order_front", "bringToFront", "bringFront"],
    "上移一层": ["bringForward", "draw_order_front", "bringToFront"],
    "置于底层": ["draw_order_back", "sendToBack", "sendBack"],
    "下移一层": ["sendBackward", "draw_order_back", "sendToBack"],
    "对齐": ["alignObjects", "draw_align_menu", "draw_align_left"],
    "组合": ["group", "draw_group", "outlineGroup"],
    "旋转": ["picRotate", "rotateLeft", "draw_rotate_right"],
    "目录": ["indexTables", "updateTOC"],
    "更新目录": ["updateTOC"],
    "插入脚注": ["footnote"],
    "插入尾注": ["footnote"],
    "脚注和尾注对话框": ["footnote"],
    "插入题注": ["caption"],
    "插入索引": ["indexTables"],
    "信封": ["envelopes"],
    "标签": ["envelopes"],
    "开始邮件合并": ["mmMainDoc"],
    "选择收件人": ["mmOpenSource"],
    "编辑收件人列表": ["mmRecipients"],
    "地址块": ["mmAddress"],
    "问候语": ["mmGreeting"],
    "插入合并域": ["mmInsertField"],
    "预览结果": ["mmViewData"],
    "首记录": ["mmFirst"],
    "上一条记录": ["mmPrev"],
    "下一条记录": ["mmNext"],
    "尾记录": ["mmLast"],
    "完成并合并": ["mmMergeNew", "mmMergePrint"],
    "拼写和语法": ["spelling"],
    "拼写检查": ["spelling"],
    "信息检索": ["research"],
    "同义词库": ["thesaurus"],
    "字数统计": ["tools_word_count"],
    "语言": ["tools_language"],
    "新建批注": ["insertComment", "rev_insertComment"],
    "删除": ["rev_delete_all_comments", "deleteComment", "deleteSlide", "deleteTitleMaster"],
    "上一条": ["prevChange"],
    "下一条": ["nextChange"],
    "修订": ["trackChanges"],
    "显示以供审阅": ["rev_display_mode"],
    "显示标记": ["rev_show_menu"],
    "审阅窗格": ["reviewingPane"],
    "接受": ["acceptChange", "rev_accept_selected"],
    "接受并移到下一条": ["acceptChange", "rev_accept_selected"],
    "拒绝": ["rejectChange", "rev_reject_selected"],
    "拒绝并移到下一条": ["rejectChange", "rev_reject_selected"],
    "页面视图": ["view_print"],
    "阅读版式视图": ["view_reading"],
    "web 版式视图": ["view_web"],
    "大纲视图": ["view_outline"],
    "草稿": ["view_normal"],
    "标尺": ["view_ruler"],
    "文档结构图": ["view_doc_map", "docMap"],
    "导航窗格": ["view_doc_map", "docMap"],
    "显示比例": ["window_zoom", "Quire_ZoomCombo", "Ledger_ZoomCombo", "Lectern_ZoomCombo"],
    # Excel specific
    "设置单元格字体格式": ["format_cells", "format_font"],
    "设置单元格对齐方式": ["format_cells"],
    "设置单元格数字格式": ["format_cells"],
    "设置对象格式": ["formatObject"],
    "会计数字格式": ["currencyStyle"],
    "货币样式": ["currencyStyle"],
    "百分比样式": ["percentStyle"],
    "千位分隔样式": ["commaStyle"],
    "增加小数位数": ["incDecimal"],
    "减少小数位数": ["decDecimal"],
    "合并后居中": ["mergeCenter"],
    "合并单元格": ["mergeCells", "tableMergeCells"],
    "拆分单元格": ["splitCells", "tableSplitCell"],
    "数字格式": ["Ledger_NumberFormatCombo", "format_cells"],
    "条件格式": ["condFormat"],
    "套用表格格式": ["autoFormat"],
    "格式": ["format_cells", "tableAutoFormat"],
    "插入": ["insertCellsMenu", "insertRowsMenu", "insertColsMenu"],
    "插入单元格": ["insertCellsMenu"],
    "删除单元格": ["deleteCellsMenu", "table_delete"],
    "清除": ["clearAll", "clearFormats", "clearContents", "clearComments"],
    "自动求和": ["autoSum"],
    "求和": ["autoSum_sum"],
    "填充": ["fillDown", "fillRight", "fillSeries"],
    "排序和筛选": ["sortDlg", "data_filter"],
    "筛选": ["data_filter", "autoFilter"],
    "重新应用": ["showAllFilter"],
    "高级": ["advancedFilter"],
    "升序": ["sortAsc"],
    "降序": ["sortDesc"],
    "数据透视表": ["data_pivottable"],
    "名称管理器": ["defineName"],
    "定义名称": ["defineName"],
    "插入函数": ["insert_function"],
    "追踪引用单元格": ["tracePrecedents"],
    "追踪从属单元格": ["traceDependents"],
    "移去箭头": ["removeArrows"],
    "错误检查": ["traceError"],
    "公式求值": ["evaluateFormula"],
    "监视窗口": ["watchWindow"],
    "分列": ["textToColumns"],
    "删除重复项": ["removeDuplicates"],
    "数据有效性": ["data_validation", "validation", "validation_dlg"],
    "合并计算": ["consolidate"],
    "模拟分析": ["scenarios", "tools_goal_seek"],
    "模拟运算表": ["dataTable"],
    "创建组": ["outlineGroup"],
    "取消组合": ["outlineUngroup"],
    "分类汇总": ["data_subtotals"],
    "显示明细数据": ["outlineShowDetail"],
    "隐藏明细数据": ["outlineHideDetail"],
    "冻结窗格": ["freezePanes"],
    "分页预览": ["view_page_break"],
    "普通": ["view_normal", "viewNormal"],
    "全屏显示": ["view_fullscreen"],
    "显示/隐藏批注": ["showHideComment"],
    "显示所有批注": ["showComments"],
    "保护工作表": ["protectSheet"],
    "保护工作簿": ["protectWorkbook"],
    "打印区域": ["setPrintArea"],
    "拆": ["windowSplit"],
    "拆分": ["windowSplit"],
    "转换为区域": ["convertToRange"],
    "汇总行": ["totalRow"],
    "柱形图": ["chart_type_column"],
    "折线图": ["chart_type_line"],
    "饼图": ["chart_type_pie"],
    "条形图": ["chart_type_bar"],
    "面积图": ["chart_type_area"],
    "散点图": ["chart_type_scatter"],
    "图表标题": ["chart_title"],
    "坐标轴标题": ["chart_axis_titles"],
    "数据标签": ["chart_data_labels"],
    "图例": ["chart_legend"],
    "裁剪": ["picCrop"],
    "重设图片": ["picReset"],
    # PowerPoint specific
    "新建幻灯片": ["newSlide", "sorter_newSlide"],
    "重置": ["resetSlide"],
    "重设": ["resetSlide"],
    "版式": ["slideLayout", "diagram_layout_menu"],
    "幻灯片方向": ["slideOrientation"],
    "阅读视图": ["viewReading"],
    "适应窗口大小": ["zoomFit"],
    "形状填充": ["fillColor"],
    "形状轮廓": ["lineColor"],
    "排列": ["drawMenu"],
    "切换方案": ["slideshow_transition", "transitionPane"],
    "动画样式": ["slideAnimationSchemes", "customAnimation"],
    "动画窗格": ["customAnimation"],
    "播放": ["playAnimation"],
    "从头开始": ["start_slideshow", "view_slideshow"],
    "从当前幻灯片开始": ["start_slideshow_current"],
    "设置幻灯片放映": ["slideshow_setup"],
    "排练计时": ["slideshow_rehearse", "rehearse"],
    "隐藏幻灯片": ["hideSlide"],
    "幻灯片浏览": ["viewSorter"],
    "备注页": ["viewNotesPage", "viewNotes"],
    "幻灯片母版": ["viewMaster"],
    "讲义母版": ["view_handout_master"],
    "备注母版": ["view_notes_master"],
    "普通视图": ["viewNormal", "view_normal"],
    "灰度": ["view_grayscale", "viewGray", "pic_color_gray"],
    "黑白模式": ["view_black_and_white"],
    "颜色": ["view_color", "colorSchemes", "pic_color_mode", "diagram_colors_menu"],
    "网格线": ["showGrid"],
    "参考线": ["showGrid"],
    "背景样式": ["background", "slideDesign"],
    "幻灯片编号": ["insert_page_number"],
    "音频": ["insertAudio"],
    "插入音频": ["insertAudio"],
    "视频": ["insertVideo"],
    "插入视频": ["insertVideo"],
    "在上方插入": ["tbl_insert_row_above"],
    "在下方插入": ["tbl_insert_row_below"],
    "在左侧插入": ["tbl_insert_col_left"],
    "在右侧插入": ["tbl_insert_col_right"],
    "分布行": ["distRows"],
    "分布列": ["distCols"],
    "顶端对齐": ["cellTop", "draw_align_top", "alignTop"],
    "垂直居中": ["cellMiddle", "draw_align_middle", "alignMiddle"],
    "底端对齐": ["cellBottom", "draw_align_bottom", "alignBottom"],
    "插入幻灯片母版": ["insertSlideMaster"],
    "重命名": ["renameMaster", "sheetRename"],
    "保留": ["preserveMaster"],
    "关闭母版视图": ["closeMaster"],
    "内容": ["insertContentPlaceholder"],
    "标题": ["layoutTitle"],
    "编辑形状": ["autoshapes_menu"],
}

# UIA tree artifacts to ignore when collecting MS Office controls.
_UIA_NOISE_NAMES: set[str] = {
    "上移行",
    "下移行",
    "其他",
    "向左翻页",
    "向右翻页",
    "位置",
    "调整框大小",
    "缩小",
    "放大",
}

_UIA_GALLERY_DUPLICATE_GROUPS: set[str] = {
    "快速样式",
    "切换方案",
    "动画样式",
    "表格样式",
    "工作表选项",
    "网格线",
    "标题",
}

_UIA_FOLDED_GROUP_PLACEHOLDERS: set[tuple[str, str]] = {
    ("编辑", "编辑"),
    ("插入", "插入"),
    ("属性", "属性"),
    ("表格尺寸", "表格尺寸"),
    ("排列", "排列"),
}


def normalize_control_label(text: str | None) -> str:
    """Normalize Office/ATBOffice control text by stripping mnemonics, colons, shortcuts, and ellipsis."""
    if not text:
        return ""
    cleaned = re.sub(r"\s*\(&[A-Za-z0-9]\)", "", str(text))
    cleaned = re.sub(r"\([A-Za-z0-9]\)\s*(\.\.\.|…)?$", "", cleaned)
    cleaned = re.sub(r"\s*\((?:Ctrl|Alt|Shift|Cmd)[^)]*\)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?<!&)&(?!&)", "", cleaned).replace("&&", "&")
    cleaned = re.sub(r"(\.\.\.|…|:|：)$", "", cleaned.strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def _is_out_of_scope(app: str, section: str, tab: str, group: str, control_name: str) -> bool:
    t = normalize_control_label(tab)
    g = normalize_control_label(group)
    c = normalize_control_label(control_name)
    if t in {
        "开发工具",
        "developer",
        "加载项",
        "add-ins",
        "团队",
        "team",
        "情节提要",
        "storyboarding",
    }:
        return True
    oos_tokens = (
        "visual basic",
        "宏",
        "macro",
        "activex",
        "xml",
        "sharepoint",
        "skydrive",
        "文档检查器",
        "检查问题",
        "管理版本",
        "阻止作者",
        "限制编辑",
        "权限",
        "数字签名",
        "广播幻灯片",
        "获取外部数据",
        "外部表数据",
        "自 access",
        "自网站",
        "现有连接",
        "sql",
        "com 加载项",
        "录制宏",
        "联机演示",
        "英语助手",
        "更新输入法词典",
    )
    for tok in oos_tokens:
        if tok in c or tok in g:
            return True
    return False


def assign_priority(app: str, section: str, tab: str, group: str, control_name: str) -> str:
    """Assign must / should / could / OUT_OF_SCOPE priority rubric for an Office 2010 control."""
    if _is_out_of_scope(app, section, tab, group, control_name):
        return "OUT_OF_SCOPE"
    t = normalize_control_label(tab)
    g = normalize_control_label(group)
    c = normalize_control_label(control_name)

    if section in {"qat", "status_bar", "chrome"}:
        return "must"
    if section == "backstage":
        if any(k in c for k in ("保存", "另存为", "打开", "关闭", "新建", "打印", "选项", "退出")):
            return "must"
        return "could"
    if section == "contextual":
        if any(k in t or k in g for k in ("smartart", "艺术字")):
            return "could"
        return "should"

    # Standard Ribbon tabs
    if t in {"开始", "home", "视图", "view"}:
        if any(
            k in c
            for k in (
                "更改样式",
                "快速样式",
                "语音",
                "中文简繁",
                "双行合一",
                "拼音指南",
                "带圈字符",
                "显示拼音字段",
                "中文版式",
            )
        ):
            return "could"
        return "must"
    if t in {"插入", "insert", "页面布局", "page layout", "公式", "formulas", "数据", "data"}:
        if any(
            k in c or k in g
            for k in (
                "迷你图",
                "sparkline",
                "切片器",
                "slicer",
                "smartart",
                "屏幕截图",
                "签名行",
                "文档部件",
                "封面",
                "模拟运算",
                "方案管理器",
                "合并计算",
                "监视窗口",
                "中文版式",
                "相册",
            )
        ):
            return "could"
        if g in {
            "剪贴板",
            "页",
            "表格",
            "插图",
            "链接",
            "页面设置",
            "函数库",
            "排序和筛选",
            "数据工具",
        }:
            return "must"
        return "should"
    if t in {"设计", "design", "幻灯片放映", "slide show"}:
        if any(k in c for k in ("录制幻灯片", "广播", "旁白")):
            return "could"
        return "must" if t == "幻灯片放映" or "主题" in g or "页面设置" in g else "should"
    if t in {"切换", "transitions", "动画", "animations", "审阅", "review", "引用", "references"}:
        if any(
            k in c or k in g
            for k in ("引文", "书目", "索引", "引文目录", "比较", "合并", "中文简繁", "翻译")
        ):
            return "could"
        return "should"
    if t in {"邮件", "mailings"}:
        return "could"
    return "should"


def _index_atb(atb_data: dict[str, Any]) -> dict[str, Any]:
    reg_actions = atb_data.get("action_registry", {}).get("actions", {})
    ribbon = atb_data.get("ribbon", {})

    ribbon_cmds: set[str] = set()
    ribbon_drop_containers: set[str] = set()
    ribbon_labels: dict[str, str] = {}
    classic_cmds: set[str] = set()
    classic_labels: dict[str, str] = {}
    menu_cmds: set[str] = set()
    menu_labels: dict[str, str] = {}

    def _walk_ribbon_items(items: list[dict[str, Any]]) -> None:
        for it in items:
            if it.get("kind") == "row":
                _walk_ribbon_items(it.get("items", []))
                continue
            cmd = it.get("canonical_id") or it.get("cmd")
            menu_items = it.get("menu_items", [])
            if cmd:
                ribbon_cmds.add(cmd)
                if (it.get("drop") or it.get("split")) and (
                    menu_items or it.get("has_menu_builder")
                ):
                    ribbon_drop_containers.add(cmd)
            for lbl in (it.get("label"), it.get("label_en")):
                n = normalize_control_label(lbl)
                if n:
                    ribbon_labels[n] = cmd or n
            for sub in menu_items:
                scmd = sub.get("action_id")
                if scmd:
                    ribbon_cmds.add(scmd)
                for lbl in (sub.get("text"), sub.get("text_en")):
                    n = normalize_control_label(lbl)
                    if n:
                        ribbon_labels[n] = scmd or n

    _walk_ribbon_items(ribbon.get("qat", []))
    for fa in ribbon.get("file_actions", []):
        cmd = fa.get("canonical_id") or fa.get("cmd")
        if cmd:
            ribbon_cmds.add(cmd)
        for lbl in (fa.get("label"), fa.get("label_en")):
            n = normalize_control_label(lbl)
            if n:
                ribbon_labels[n] = cmd or n
    for tab in ribbon.get("tabs", []):
        for grp in tab.get("groups", []):
            if grp.get("launcher"):
                ribbon_cmds.add(grp["launcher"])
            _walk_ribbon_items(grp.get("items", []))
    for ctx in ribbon.get("contextual", []):
        for tab in ctx.get("tabs", []):
            for grp in tab.get("groups", []):
                if grp.get("launcher"):
                    ribbon_cmds.add(grp["launcher"])
                _walk_ribbon_items(grp.get("items", []))

    for tb in atb_data.get("classic_toolbars", []):
        for it in tb.get("items", []):
            aid = it.get("action_id")
            if aid:
                classic_cmds.add(aid)
            for lbl in (it.get("label"), it.get("label_en")):
                n = normalize_control_label(lbl)
                if n:
                    classic_labels[n] = aid or n
            for sub in it.get("menu_items", []):
                scmd = sub.get("action_id")
                if scmd:
                    classic_cmds.add(scmd)
                for lbl in (sub.get("text"), sub.get("text_en")):
                    n = normalize_control_label(lbl)
                    if n:
                        classic_labels[n] = scmd or n

    def _walk_menu(items: list[dict[str, Any]]) -> None:
        for it in items:
            aid = it.get("action_id")
            if aid:
                menu_cmds.add(aid)
            for lbl in (it.get("text"), it.get("text_en")):
                n = normalize_control_label(lbl)
                if n:
                    menu_labels[n] = aid or n
            if "submenu" in it:
                _walk_menu(it["submenu"])

    for m in atb_data.get("menubar", []):
        _walk_menu(m.get("items", []))

    reg_labels: dict[str, str] = {}
    for aid, info in reg_actions.items():
        if not info.get("visible", True):
            continue
        for lbl in (info.get("label"), info.get("label_en")):
            n = normalize_control_label(lbl)
            if n:
                reg_labels[n] = info.get("canonical_id") or aid

    return {
        "reg_actions": reg_actions,
        "ribbon_cmds": ribbon_cmds,
        "ribbon_drop_containers": ribbon_drop_containers,
        "ribbon_labels": ribbon_labels,
        "classic_cmds": classic_cmds,
        "classic_labels": classic_labels,
        "menu_cmds": menu_cmds,
        "menu_labels": menu_labels,
        "reg_labels": reg_labels,
    }


def _match_status_bar_item(
    norm: str,
    atb_data: dict[str, Any],
    base_row: dict[str, Any],
) -> dict[str, Any] | None:
    sb = atb_data.get("chrome_and_shortcuts", {}).get("chrome", {}).get("status_bar", {})
    fields = {f.get("key", ""): f.get("text", "") for f in sb.get("fields", [])}
    btn_tips = [normalize_control_label(b.get("tip", "")) for b in sb.get("buttons", [])]
    has_slider = bool(sb.get("has_zoom_slider"))

    if norm.startswith("页码") and "page_of" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:page_of",
            "surface": "status_bar",
        }
    if norm.startswith("字数统计"):
        if "words" in fields:
            return {
                **base_row,
                "status": "MATCH",
                "credit": 1.0,
                "matched_action_id": "status:words",
                "surface": "status_bar",
            }
        return {
            **base_row,
            "status": "PARTIAL",
            "credit": 0.5,
            "matched_action_id": "tools_word_count",
            "surface": "ribbon_only_not_statusbar",
        }
    if norm.startswith("语言") and "lang" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:lang",
            "surface": "status_bar",
        }
    if norm.startswith(("拼写检查", "spelling")) and "spelling" in fields:
        # Office's name carries the result ("拼写检查 无错误", "Spelling No Errors").
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:spelling",
            "surface": "status_bar",
        }
    if norm.startswith("改写") and "ovr" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:ovr",
            "surface": "status_bar",
        }
    if norm.startswith("改写") and "trk" in fields:
        return {
            **base_row,
            "status": "PARTIAL",
            "credit": 0.5,
            "matched_action_id": "status:trk",
            "surface": "status_bar",
        }
    if norm.startswith("单元格模式") and "lbl_mode" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:lbl_mode",
            "surface": "status_bar",
        }
    if norm.startswith("视图指示器") and "slide" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:slide",
            "surface": "status_bar",
        }
    if norm.startswith("主题") and "design" in fields:
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": "status:design",
            "surface": "status_bar",
        }
    if norm in set(btn_tips):
        return {
            **base_row,
            "status": "MATCH",
            "credit": 1.0,
            "matched_action_id": f"status:{norm}",
            "surface": "status_bar",
        }
    if norm == "缩放幻灯片" or norm.startswith("显示比例"):
        if has_slider:
            return {
                **base_row,
                "status": "MATCH",
                "credit": 1.0,
                "matched_action_id": "status:zoom_slider",
                "surface": "status_bar",
            }
        return {
            **base_row,
            "status": "MISSING",
            "credit": 0.0,
            "notes": "no_status_bar_zoom_slider",
        }
    return None


def match_control(
    *,
    app: str,
    section: str,
    tab: str,
    group: str,
    control_name: str,
    atb_data: dict[str, Any],
    runtime_failed_actions: set[str] | None = None,
    atb_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify one MS Office 2010 control against ATBOffice."""
    priority = assign_priority(app, section, tab, group, control_name)
    norm = normalize_control_label(control_name)
    base_row = {
        "app": app,
        "section": section,
        "tab": tab,
        "group": group,
        "control_name": control_name,
        "normalized_name": norm,
        "priority": priority,
        "weight": PRIORITY_WEIGHTS.get(priority, 0),
        "matched_action_id": "",
        "surface": "",
        "status": "OUT_OF_SCOPE",
        "credit": 0.0,
        "notes": "",
    }
    if priority == "OUT_OF_SCOPE":
        return base_row

    if section == "status_bar":
        sb_match = _match_status_bar_item(norm, atb_data, base_row)
        if sb_match is not None:
            return sb_match

    idx = atb_index or _index_atb(atb_data)
    reg_actions = idx["reg_actions"]
    failed = runtime_failed_actions or set()

    candidates: list[str] = []
    if norm in SEMANTIC_ALIASES:
        candidates.extend(SEMANTIC_ALIASES[norm])
    candidates.append(norm)

    matched_id: str | None = None
    surface = ""

    def _is_usable_cmd(cmd_id: str) -> bool:
        entry = reg_actions.get(cmd_id)
        if entry is None:
            for _k, v in reg_actions.items():
                if v.get("canonical_id") == cmd_id:
                    entry = v
                    break
        if entry is None:
            return True
        if entry.get("visible", True):
            return True
        return cmd_id in idx["ribbon_cmds"] or cmd_id in idx["classic_cmds"]

    # 1. Search Ribbon first
    for cand in candidates:
        if cand in idx["ribbon_cmds"] and _is_usable_cmd(cand):
            matched_id = cand
            surface = "ribbon"
            break
        cn = normalize_control_label(cand)
        if cn in idx["ribbon_labels"] and _is_usable_cmd(idx["ribbon_labels"][cn]):
            matched_id = idx["ribbon_labels"][cn]
            surface = "ribbon"
            break

    # 2. Search Classic toolbars / Menu bar / visible ActionRegistry
    if matched_id is None:
        for cand in candidates:
            if (cand in idx["classic_cmds"] or cand in idx["menu_cmds"]) and _is_usable_cmd(cand):
                matched_id = cand
                surface = "classic_or_menu"
                break
            cn = normalize_control_label(cand)
            if cn in idx["classic_labels"] and _is_usable_cmd(idx["classic_labels"][cn]):
                matched_id = idx["classic_labels"][cn]
                surface = "classic_or_menu"
                break
            if cn in idx["menu_labels"] and _is_usable_cmd(idx["menu_labels"][cn]):
                matched_id = idx["menu_labels"][cn]
                surface = "classic_or_menu"
                break
            if cn in idx["reg_labels"]:
                matched_id = idx["reg_labels"][cn]
                surface = "registry_only"
                break
            if cand in reg_actions and reg_actions[cand].get("visible", True):
                matched_id = cand
                surface = "registry_only"
                break

    if matched_id is None:
        base_row["status"] = "MISSING"
        base_row["credit"] = 0.0
        return base_row

    base_row["matched_action_id"] = matched_id
    base_row["surface"] = surface

    reg_entry = reg_actions.get(matched_id)
    if reg_entry is None:
        for _k, v in reg_actions.items():
            if v.get("canonical_id") == matched_id:
                reg_entry = v
                break

    is_broken = False
    broken_note = ""
    if matched_id in failed:
        is_broken = True
        broken_note = "runtime_failed_or_toast"
    elif matched_id in idx["ribbon_drop_containers"]:
        is_broken = False
    elif reg_entry is not None:
        if not reg_entry.get("has_handler") and not reg_entry.get("is_whitelisted"):
            is_broken = True
            broken_note = "no_handler"
        elif reg_entry.get("ast", {}).get("is_stub"):
            is_broken = True
            broken_note = reg_entry["ast"].get("stub_reason", "ast_stub")

    if is_broken:
        base_row["status"] = "STUB_OR_BROKEN"
        base_row["credit"] = 0.0
        base_row["notes"] = broken_note
        return base_row

    if surface == "ribbon":
        base_row["status"] = "MATCH"
        base_row["credit"] = 1.0
    else:
        base_row["status"] = "CLASSIC_ONLY"
        base_row["credit"] = 0.5
    return base_row


def compute_scorecard(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute weighted parity score, status breakdown, and shippability verdict."""
    scored = [r for r in rows if r.get("status") != "OUT_OF_SCOPE"]
    total_w = sum(int(r.get("weight", 0)) for r in scored)
    earned_w = sum(float(r.get("weight", 0)) * float(r.get("credit", 0.0)) for r in scored)
    score_pct = round((100.0 * earned_w / total_w) if total_w > 0 else 100.0, 2)

    by_status: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status", "MISSING"))
        by_status[st] = by_status.get(st, 0) + 1

    p0_blockers = [
        r
        for r in scored
        if r.get("priority") == "must" and r.get("status") in {"MISSING", "STUB_OR_BROKEN"}
    ]
    p0_ribbon_gaps = [
        r
        for r in scored
        if r.get("priority") == "must" and r.get("status") in {"CLASSIC_ONLY", "PARTIAL"}
    ]
    verdict = "NOT SHIPPABLE" if (p0_blockers or score_pct < 80.0) else "SHIPPABLE"

    return {
        "total_extracted": len(rows),
        "scored_controls": len(scored),
        "out_of_scope": by_status.get("OUT_OF_SCOPE", 0),
        "score_pct": score_pct,
        "verdict": verdict,
        "by_status": by_status,
        "p0_blockers": p0_blockers,
        "p0_ribbon_gaps": p0_ribbon_gaps,
    }


def _norm_shortcut(seq: str) -> str:
    """``seq`` in one spelling: Office writes Alt+Ctrl+M, Qt writes Ctrl+Alt+M (#797)."""
    text = re.sub(r"\s+", "", seq).lower().replace("return", "enter")
    mods, key = [], text
    while (m := re.match(r"(ctrl|alt|shift|meta)\+(?=.)", key)) is not None:
        mods.append(m.group(1))
        key = key[m.end() :]
    order = ("ctrl", "alt", "shift", "meta")
    return "+".join([*sorted(mods, key=order.index), key])


def audit_shortcuts(app: str, atb_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare curated core Office 2010 shortcuts against ATBOffice ActionRegistry, QShortcuts, and code."""
    reg_actions = atb_data.get("action_registry", {}).get("actions", {})
    chrome_sc = atb_data.get("chrome_and_shortcuts", {})
    qshortcuts = {_norm_shortcut(s) for s in chrome_sc.get("qshortcuts", [])}
    code_keys = {_norm_shortcut(s) for s in chrome_sc.get("code_key_bindings", [])}
    code_key_tails = {k.split(".")[-1] for k in code_keys}

    reg_by_sc: dict[str, str] = {}
    for aid, info in reg_actions.items():
        sc = _norm_shortcut(info.get("shortcut", ""))
        if sc and info.get("visible", True):
            reg_by_sc[sc] = aid

    _KEY_ALIASES: dict[str, tuple[str, ...]] = {
        "alt+=": ("key_equal",),
        "ctrl+;": ("key_semicolon",),
        "ctrl+shift+:": ("key_colon",),
        "alt+enter": ("key_return", "key_enter"),
        "ctrl+d": ("key_d",),
        "ctrl+r": ("key_r",),
        "f4": ("key_f4",),
        "f2": ("key_f2",),
    }

    results: list[dict[str, Any]] = []
    for item in CURATED_SHORTCUTS.get(app, []):
        sc_raw = item["shortcut"]
        sc_norm = _norm_shortcut(sc_raw)
        qt_key_tail = f"key_{sc_norm}"
        present = False
        source = "missing"
        if sc_norm in reg_by_sc:
            present = True
            source = f"action_registry:{reg_by_sc[sc_norm]}"
        elif sc_norm in qshortcuts:
            present = True
            source = "qshortcut"
        elif (
            sc_norm in code_keys
            or qt_key_tail in code_key_tails
            or any(t in code_key_tails for t in _KEY_ALIASES.get(sc_norm, ()))
        ):
            present = True
            source = "widget_key_handler"
        else:
            for alias_id in [a.strip() for a in item.get("aliases", "").split(",") if a.strip()]:
                if alias_id in reg_actions and reg_actions[alias_id].get("has_handler"):
                    reg_sc = _norm_shortcut(reg_actions[alias_id].get("shortcut", ""))
                    if reg_sc == sc_norm:
                        present = True
                        source = f"action_registry:{alias_id}"
                        break
        results.append(
            {
                "app": app,
                "shortcut": sc_raw,
                "meaning": item["meaning"],
                "present": present,
                "source": source,
            }
        )
    return results


def _collect_ms_controls(ms_data: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(section: str, tab: str, group: str, name: str) -> None:
        clean = str(name or "").strip()
        if not clean or clean in _UIA_NOISE_NAMES:
            return
        if (group, clean) in _UIA_FOLDED_GROUP_PLACEHOLDERS:
            return
        norm = normalize_control_label(clean)
        if not norm:
            return
        # Deduplicate per (section, tab, normalized_name) so UIA sub-container duplicates don't double-count
        key = (section, tab, norm)
        if key not in seen:
            seen.add(key)
            items.append({"section": section, "tab": tab, "group": group, "control_name": clean})

    for q in ms_data.get("qat", []):
        nm = str(q.get("name", ""))
        if nm and nm not in ("自定义工具栏", "Customize Quick Access Toolbar"):
            _add("qat", "QAT", "QAT", nm)

    for tab in ms_data.get("tabs", []):
        t_name = str(tab.get("name", ""))
        for grp in tab.get("groups", []):
            g_name = str(grp.get("name", ""))
            if g_name in _UIA_GALLERY_DUPLICATE_GROUPS:
                continue
            for ctrl in grp.get("controls", []):
                _add("ribbon", t_name, g_name, str(ctrl.get("name", "")))

    for ctx in ms_data.get("contextual", []):
        ctx_lbl = f"{ctx.get('context_label', '')} / {ctx.get('tab_name', '')}".strip(" /")
        for grp in ctx.get("groups", []):
            g_name = str(grp.get("name", ""))
            if g_name in _UIA_GALLERY_DUPLICATE_GROUPS:
                continue
            for ctrl in grp.get("controls", []):
                _add("contextual", ctx_lbl, g_name, str(ctrl.get("name", "")))

    for bs in ms_data.get("backstage", []):
        if bs.get("control_type") in ("MenuItem", "TabItem"):
            _add("backstage", "File", "Backstage", str(bs.get("name", "")))

    for sb in ms_data.get("status_bar", []):
        nm = str(sb.get("name", ""))
        if nm and sb.get("control_type") in ("Button", "Slider"):
            _add("status_bar", "StatusBar", "StatusBar", nm)

    return items


def run_diff(evidence_dir: Path, out_summary: Path, out_csv: Path) -> dict[str, Any]:
    """Run UI & action diff across Word/Quire, Excel/Ledger, PowerPoint/Lectern."""
    runtime_path = evidence_dir / "action_suites_report.json"
    runtime_by_doc: dict[str, set[str]] = {}
    runtime_stats: dict[str, Any] = {}
    if runtime_path.is_file():
        rt = json.loads(runtime_path.read_text(encoding="utf-8"))
        for suite in rt.get("suites", []):
            dt = str(suite.get("doc_type", ""))
            failed_ids: set[str] = set()
            for toast in suite.get("fallback_toasts", []):
                if isinstance(toast, dict) and toast.get("action_id"):
                    failed_ids.add(str(toast["action_id"]))
            runtime_by_doc[dt] = failed_ids
            runtime_stats[dt] = {
                "ok": suite.get("ok"),
                "steps_passed": len(suite.get("steps", [])) - int(suite.get("failed_steps", 0)),
                "steps_total": len(suite.get("steps", [])),
                "roundtrip_passed": len(suite.get("roundtrip_checks", []))
                - int(suite.get("failed_roundtrip", 0)),
                "roundtrip_total": len(suite.get("roundtrip_checks", [])),
                "covered_actions": len(suite.get("covered_actions", [])),
                "total_bound_actions": suite.get("total_bound_actions", 0),
                "fallback_toasts": len(suite.get("fallback_toasts", [])),
                "exceptions": len(suite.get("exceptions", [])),
            }

    pairs = [
        ("word", "quire", "docx"),
        ("excel", "ledger", "xlsx"),
        ("powerpoint", "lectern", "pptx"),
    ]

    all_rows: list[dict[str, Any]] = []
    per_app_summary: dict[str, Any] = {}
    shortcuts_summary: dict[str, Any] = {}
    app_stubs_summary: dict[str, Any] = {}

    for ms_app, atb_app, doc_type in pairs:
        ms_data = json.loads((evidence_dir / f"msoffice_{ms_app}.json").read_text(encoding="utf-8"))
        atb_data = json.loads(
            (evidence_dir / f"atboffice_{atb_app}.json").read_text(encoding="utf-8")
        )
        atb_idx = _index_atb(atb_data)
        failed_ids = runtime_by_doc.get(doc_type, set())

        app_rows: list[dict[str, Any]] = []
        for item in _collect_ms_controls(ms_data):
            row = match_control(
                app=ms_app,
                section=item["section"],
                tab=item["tab"],
                group=item["group"],
                control_name=item["control_name"],
                atb_data=atb_data,
                runtime_failed_actions=failed_ids,
                atb_index=atb_idx,
            )
            app_rows.append(row)
        all_rows.extend(app_rows)
        per_app_summary[ms_app] = compute_scorecard(app_rows)

        sc_rows = audit_shortcuts(ms_app, atb_data)
        shortcuts_summary[ms_app] = {
            "total": len(sc_rows),
            "present": sum(1 for r in sc_rows if r["present"]),
            "items": sc_rows,
        }

        reg_actions = atb_data.get("action_registry", {}).get("actions", {})
        relevant_stubs: list[dict[str, str]] = []
        for aid, info in sorted(reg_actions.items()):
            if info.get("is_whitelisted"):
                continue
            in_ui = aid in atb_idx["ribbon_cmds"] or aid in atb_idx["classic_cmds"]
            if not info.get("visible", True) and not in_ui:
                continue
            if not info.get("has_handler") or info.get("ast", {}).get("is_stub"):
                relevant_stubs.append(
                    {
                        "action_id": aid,
                        "label": info.get("label", ""),
                        "in_ribbon": str(aid in atb_idx["ribbon_cmds"]),
                        "in_classic": str(aid in atb_idx["classic_cmds"]),
                        "reason": "no_handler"
                        if not info.get("has_handler")
                        else info.get("ast", {}).get("stub_reason", "ast_stub"),
                    }
                )
        app_stubs_summary[atb_app] = relevant_stubs

    overall = compute_scorecard(all_rows)
    summary = {
        "overall": overall,
        "apps": per_app_summary,
        "shortcuts": shortcuts_summary,
        "runtime_suites": runtime_stats,
        "atb_relevant_stubs": app_stubs_summary,
    }

    out_summary.parent.mkdir(parents=True, exist_ok=True)
    out_summary.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "app",
        "section",
        "tab",
        "group",
        "control_name",
        "normalized_name",
        "priority",
        "weight",
        "status",
        "credit",
        "matched_action_id",
        "surface",
        "notes",
    ]
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in all_rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Diff MS Office 2010 UI against ATBOffice")
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "clone" / "evidence" / "msoffice2010_ui",
    )
    parser.add_argument(
        "--out-summary",
        type=Path,
        default=REPO_ROOT / "docs" / "clone" / "msoffice2010_ui_summary.json",
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        default=REPO_ROOT / "docs" / "clone" / "msoffice2010_ui_matrix.csv",
    )
    args = parser.parse_args()
    summary = run_diff(args.evidence_dir, args.out_summary, args.out_csv)
    ov = summary["overall"]
    print(
        f"Overall: {ov['score_pct']}% | Verdict: {ov['verdict']} | "
        f"Scored: {ov['scored_controls']} (OOS: {ov['out_of_scope']}) | "
        f"P0 blockers: {len(ov['p0_blockers'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
