# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Declarative Paper 2016 Ribbon specification for Quire word processor."""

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
from atboffice.ui.components.table_tools import CELL_ALIGNMENTS, TABLE_OPTION_ORDER
from atboffice.ui.shell.quire_citation_tools import citation_menu, record_box
from atboffice.ui.shell.quire_comment_tools import delete_menu as comment_delete_menu
from atboffice.ui.shell.quire_document_tools import cover_menu, quick_parts_menu, rules_menu
from atboffice.ui.shell.quire_layout_tools import (
    group_menu,
    page_color_menu,
    theme_effects_menu,
)
from atboffice.ui.shell.quire_object_tools import (
    align_menu,
    align_text_menu,
    artistic_menu,
    corrections_menu,
    effects_menu,
    fill_menu,
    object_size_box,
    outline_menu,
    picture_layout_menu,
    picture_styles_menu,
    rotate_menu,
    shape_styles_menu,
    text_link_menu,
)
from atboffice.ui.shell.quire_reference_tools import add_text_menu, next_note_menu
from atboffice.ui.shell.quire_ribbon_commands import (
    LINE_NUMBER_CHOICES,
    multilevel_list_menu,
    text_effects_menu,
)
from atboffice.ui.shell.quire_table_tools import autofit_menu, cell_size_box, delete_menu
from atboffice.ui.shell.quire_text_tools import (
    asian_layout_menu,
    text_fill_menu,
    text_outline_menu,
)
from atboffice.ui.shell.ribbon_items import paste_item
from atboffice.ui.shell.window_arrange import switch_windows_menu


def _quire_is_picture(window: Any) -> bool:
    ctx = getattr(window, "_toolbar_context", {})
    if ctx.get("is_picture"):
        return True
    from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem

    canvas = window.writer_view.canvas_view
    item = canvas.selected_float()
    if item is None or isinstance(item, ShapeItem):
        return False
    return isinstance(item, PictureItem) or getattr(item, "t", "") in ("picture", "img")


def _quire_is_drawing(window: Any) -> bool:
    ctx = getattr(window, "_toolbar_context", {})
    if ctx.get("is_drawing"):
        return True
    canvas = window.writer_view.canvas_view
    item = canvas.selected_float()
    return item is not None and not _quire_is_picture(window)


def _quire_in_table(window: Any) -> bool:
    return window.writer_view.canvas_view.get_current_table_context() is not None


def _quire_in_header_footer(window: Any) -> bool:
    return bool(getattr(window, "_toolbar_context", {}).get("hf_edit"))


def _quire_in_outline(window: Any) -> bool:
    from atboffice.modules.writer.views.view_modes import ViewMode

    return getattr(window.writer_view, "view_mode", None) == ViewMode.OUTLINE


def build_quire_ribbon_spec(window: Any) -> RibbonSpec:
    """Build the Paper 2016 RibbonSpec over ``QuireWindow``'s live ``ActionRegistry``."""
    canvas = window.writer_view.canvas_view

    icons: dict[str, str] = {
        "recent_files": "open",
        "file_exit": "exit",
        "save_as": "save",
        "tools_options": "options",
        "tools_mcp_console": "options",
        "officeClipboard": "clipboard",
        "format_font": "font",
        "wsFontLarger": "growFont",
        "wsFontSmaller": "shrinkFont",
        "changeCase": "changeCase",
        "phoneticGuide": "phoneticGuide",
        "encloseCharacters": "encloseCharacters",
        "convertChinese": "language",
        "compareDocuments": "compare",
        "clearFormats": "eraser",
        "wsSubscript": "subscript",
        "superscript": "superscript",
        "strikethrough": "strike",
        "insert_blank_page": "new",
        "view_gridlines": "grid",
        "zoom100": "zoom",
        "zoomOnePage": "onePage",
        "zoomTwoPages": "multiPage",
        "zoomPageWidth": "autofit",
        "tbl_shade_yellow": "fillColor",
        "bookmark": "bookmark",
        "crossReference": "crossRef",
        "dropCap": "dropCap",
        "theme_selector": "themes",
        "hyphenation": "hyphenation",
        "watermark": "watermark",
        "footnote": "footnote",
        "caption": "caption",
        "indexTables": "toc",
        "envelopes": "envelope",
        "insertCells": "insertCells",
        "format_paragraph": "paragraph",
        "format_borders": "tablesBorders",
        "format_tabs": "tabStops",
        "insert_page_break": "pageBreak",
        "table_insert": "table",
        "tb_table_drop": "table",
        "tableHeaderRow": "table",
        "tableTotalRow": "table",
        "tableBandedRows": "table",
        "tableFirstColumn": "table",
        "tableLastColumn": "table",
        "tableBandedColumns": "table",
        "autoshapes_menu": "autoshapes",
        "insertComment": "comment",
        "insert_page_number": "pageNum",
        "insert_date_time": "date",
        "insert_symbol": "symbol",
        "insertEquation": "fx",
        "columns_menu": "columns",
        "lineSpacing_menu": "lineSpacing",
        "draw_order_front": "bringFront",
        "draw_order_back": "sendBack",
        "draw_order_forward": "bringForward",
        "draw_order_backward": "sendBackward",
        "draw_shadow_style": "shadowStyle",
        "tools_word_count": "wordCount",
        "tools_language": "language",
        "rev_delete_all_comments": "delete",
        "rev_display_mode": "reveal",
        "rev_show_menu": "comment",
        "view_reading": "read",
        "view_print": "printView",
        "view_web": "webView",
        "view_outline": "outlineView",
        "view_normal": "normalView",
        "view_ruler": "ruler",
        "view_doc_map": "docMap",
        "view_thumbnails": "thumbnails",
        "taskPane": "taskpane",
        "zoomDialog": "zoom",
        "view_fullscreen": "fullScreen",
        "window_bring_all": "arrangeAll",
        "windowSplit": "split",
        "window_minimize": "collapse",
        "tbl_dash_style": "dashStyle",
        "tbl_line_weight": "lineStyle",
        "tbl_line_color": "lineColor",
        "tableSplit": "splitTable",
        "tableRepeatHeader": "table",
        "convertTableToText": "table",
        "tableFormula": "fx",
        "table_select": "selectTable",
        "table_properties": "tableProps",
        "tbl_insert_row_above": "rowAbove",
        "tbl_insert_row_below": "rowBelow",
        "tbl_insert_col_left": "colLeft",
        "tbl_insert_col_right": "colRight",
        "table_delete": "deleteTable",
        "pic_color_mode": "colorPic",
        "pic_wrap_mode": "textWrap",
    }

    def _font_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "font_combo", None),
            window._on_font_combo_changed,
            126,
            "字体",
            parent,
        )

    def _size_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "size_combo", None),
            window._on_size_combo_changed,
            52,
            "字号",
            parent,
        )

    def _style_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "style_combo", None),
            window._on_style_combo_changed,
            128,
            "样式",
            parent,
        )

    def _zoom_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "zoom_combo", None),
            window._on_zoom_combo_changed,
            84,
            "显示比例",
            parent,
        )

    def _highlight_btn(parent: QWidget) -> QWidget:
        return make_ribbon_color_button(
            "highlight", "#FFFF00", "突出显示", canvas.set_highlight_color, parent
        )

    def _font_color_btn(parent: QWidget) -> QWidget:
        return make_ribbon_color_button(
            "font", "#FF0000", "字体颜色", canvas.set_font_color, parent
        )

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
        "protectDocument",
        "security_options",
        "properties",
        "-",
        "customizeToolbar",
        "tools_mcp_console",
        "tools_options",
        "help",
        "about",
        "-",
        "close",
        "file_exit",
    )

    def _line_numbers_menu() -> QMenu:
        from atboffice.ui.shell.quire_ribbon_commands import sync_line_number_checks

        menu = QMenu(window)
        sync_line_number_checks(window)
        for aid, _label, _restart in LINE_NUMBER_CHOICES:
            act = window.action_registry.get_action(aid)
            if act is not None:
                menu.addAction(act)
        return menu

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
                        "painter",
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
                                "wsFontLarger",
                                "wsFontSmaller",
                                "changeCase",
                                "clearFormats",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "bold",
                                "italic",
                                "underline",
                                "strikethrough",
                                "wsSubscript",
                                "superscript",
                                "|",
                                RibbonItemSpec(
                                    cmd="textEffects",
                                    size="small",
                                    drop=True,
                                    menu_builder=text_effects_menu(window),
                                ),
                                RibbonItemSpec(widget_factory=_highlight_btn),
                                RibbonItemSpec(widget_factory=_font_color_btn),
                                "charShading",
                                "charBorder",
                                "phoneticGuide",
                                "encloseCharacters",
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="段落",
                    icon="paragraph",
                    launcher="format_paragraph",
                    items=(
                        RibbonItemSpec(
                            row=(
                                "bullets",
                                "numbering",
                                RibbonItemSpec(
                                    cmd="multilevelList",
                                    size="small",
                                    drop=True,
                                    menu_builder=multilevel_list_menu(window),
                                ),
                                "decIndent",
                                "incIndent",
                                "|",
                                RibbonItemSpec(
                                    cmd="asianLayout",
                                    size="small",
                                    drop=True,
                                    menu_builder=asian_layout_menu(window),
                                ),
                                "showMarks",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "alignLeft",
                                "alignCenter",
                                "alignRight",
                                "justify",
                                "alignDistribute",
                                "|",
                                RibbonItemSpec(
                                    cmd="lineSpacing_menu",
                                    size="small",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "formatting", tooltip_src="行距"
                                    ),
                                ),
                                RibbonItemSpec(cmd="tbl_shade_yellow", label="底纹"),
                                RibbonItemSpec(
                                    cmd="borderBtn",
                                    size="small",
                                    split=True,
                                    menu_builder=_menu_from(
                                        window, "formatting", cmd_id="borderBtn"
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="样式",
                    en_label="Styles",
                    launcher="stylesPane",
                    items=(
                        RibbonItemSpec(widget_factory=_style_combo),
                        "stylesPane",
                    ),
                ),
                RibbonGroupSpec(
                    label="编辑",
                    en_label="Editing",
                    items=("find", "replace", "selectAll"),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="insert",
            label="插入",
            groups=(
                RibbonGroupSpec(
                    label="页",
                    items=(
                        RibbonItemSpec(
                            cmd="coverPage",
                            size="large",
                            label="封面",
                            drop=True,
                            menu_builder=cover_menu(window),
                        ),
                        RibbonItemSpec(cmd="insert_blank_page", size="large", label="空白页"),
                        RibbonItemSpec(cmd="insert_page_break", size="large", label="分页符"),
                    ),
                ),
                RibbonGroupSpec(
                    label="表格",
                    items=(
                        RibbonItemSpec(
                            cmd="tb_table_drop",
                            size="large",
                            label="表格",
                            drop=True,
                            menu_builder=_menu_from(window, "standard", tooltip_src="插入表格"),
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="插图",
                    items=(
                        RibbonItemSpec(cmd="insertPicture", size="large", label="图片"),
                        "insertClipArt",
                        RibbonItemSpec(cmd="insertChart", size="large", label="图表"),
                        RibbonItemSpec(
                            cmd="autoshapes_menu",
                            drop=True,
                            menu_builder=_menu_from(window, "drawing", tooltip_src="自选图形"),
                        ),
                        "drawLine",
                        "drawArrow",
                        "selectObjects",
                    ),
                ),
                RibbonGroupSpec(
                    label="链接",
                    items=(
                        RibbonItemSpec(cmd="hyperlink", size="large", label="超链接"),
                        "bookmark",
                        "crossReference",
                    ),
                ),
                RibbonGroupSpec(
                    label="批注",
                    items=(RibbonItemSpec(cmd="insertComment", size="large", label="批注"),),
                ),
                RibbonGroupSpec(
                    label="页眉和页脚",
                    items=("headerFooter", "insert_page_number"),
                ),
                RibbonGroupSpec(
                    label="文本",
                    items=(
                        RibbonItemSpec(cmd="textBox", size="large", label="文本框"),
                        RibbonItemSpec(
                            cmd="quickParts",
                            label="文档部件",
                            drop=True,
                            menu_builder=quick_parts_menu(window),
                        ),
                        "dropCap",
                        "insertWordArt",
                        RibbonItemSpec(cmd="signatureLine", label="签名行"),
                        "insert_date_time",
                        "insertObject",
                    ),
                ),
                RibbonGroupSpec(
                    label="符号",
                    items=(
                        RibbonItemSpec(cmd="insertEquation", size="large", label="公式(&Q)..."),
                        RibbonItemSpec(cmd="insert_symbol", size="large", label="符号"),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="layout",
            label="页面布局",
            groups=(
                RibbonGroupSpec(
                    label="主题",
                    items=(
                        RibbonItemSpec(cmd="theme_selector", size="large", label="主题"),
                        RibbonItemSpec(
                            cmd="themeEffects",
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
                        RibbonItemSpec(
                            cmd="columns_menu",
                            size="large",
                            label="分栏",
                            drop=True,
                            menu_builder=_menu_from(window, "standard", tooltip_src="分栏"),
                        ),
                        "insert_page_break",
                        RibbonItemSpec(
                            cmd="lineNumbers",
                            drop=True,
                            menu_builder=_line_numbers_menu,
                        ),
                        "hyphenation",
                        "textDirection",
                    ),
                ),
                RibbonGroupSpec(
                    label="段落",
                    icon="paragraph",
                    launcher="format_paragraph",
                    items=("incIndent", "decIndent", "format_tabs"),
                ),
                RibbonGroupSpec(
                    label="页面背景",
                    items=(
                        RibbonItemSpec(cmd="watermark", size="large", label="水印"),
                        RibbonItemSpec(
                            cmd="pageColor",
                            size="large",
                            label="页面颜色",
                            drop=True,
                            menu_builder=page_color_menu(window),
                        ),
                        RibbonItemSpec(cmd="format_borders", size="large", label="边框和底纹"),
                    ),
                ),
                RibbonGroupSpec(
                    label="排列",
                    items=(
                        "draw_order_front",
                        "draw_order_forward",
                        "draw_order_backward",
                        "draw_order_back",
                        RibbonItemSpec(
                            cmd="alignObjects",
                            label="对齐",
                            drop=True,
                            menu_builder=align_menu(window),
                        ),
                        "selectionPane",
                        RibbonItemSpec(
                            cmd="objectGroup",
                            drop=True,
                            menu_builder=group_menu(window),
                        ),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="references",
            label="引用",
            groups=(
                RibbonGroupSpec(
                    label="目录",
                    items=(
                        RibbonItemSpec(cmd="indexTables", size="large", label="目录"),
                        RibbonItemSpec(
                            cmd="addText",
                            label="添加文字",
                            drop=True,
                            menu_builder=add_text_menu(window),
                        ),
                        "updateTOC",
                        "gotoTOC",
                    ),
                ),
                RibbonGroupSpec(
                    label="脚注",
                    items=(
                        RibbonItemSpec(cmd="footnote", size="large", label="插入脚注"),
                        RibbonItemSpec(
                            cmd="nextFootnote",
                            label="下一条脚注",
                            split=True,
                            menu_builder=next_note_menu(window),
                        ),
                        "showNotes",
                    ),
                ),
                RibbonGroupSpec(
                    label="引文与书目",
                    items=(
                        RibbonItemSpec(
                            cmd="insertCitation",
                            size="large",
                            label="插入引文",
                            drop=True,
                            menu_builder=citation_menu(window),
                        ),
                        "manageSources",
                        "insertBibliography",
                    ),
                ),
                RibbonGroupSpec(
                    label="题注",
                    items=(
                        RibbonItemSpec(cmd="caption", size="large", label="插入题注"),
                        RibbonItemSpec(cmd="insertTableOfFigures", label="插入表目录"),
                        "updateTableOfFigures",
                        "crossReference",
                    ),
                ),
                RibbonGroupSpec(
                    label="索引",
                    items=(
                        RibbonItemSpec(cmd="markIndexEntry", size="large", label="标记索引项"),
                        "updateIndex",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="mailings",
            label="邮件",
            groups=(
                RibbonGroupSpec(
                    label="创建",
                    items=(RibbonItemSpec(cmd="envelopes", size="large", label="信封和标签"),),
                ),
                RibbonGroupSpec(
                    label="开始邮件合并",
                    items=(
                        RibbonItemSpec(cmd="mmMainDoc", size="large", label="主文档设置"),
                        "mmOpenSource",
                        "mmRecipients",
                    ),
                ),
                RibbonGroupSpec(
                    label="编写和插入域",
                    items=(
                        "mmHighlight",
                        "mmAddress",
                        "mmGreeting",
                        "mmInsertField",
                        RibbonItemSpec(
                            cmd="mmRules",
                            label="规则",
                            drop=True,
                            menu_builder=rules_menu(window),
                        ),
                        "mmMatchFields",
                        "mmUpdateLabels",
                    ),
                ),
                RibbonGroupSpec(
                    label="预览结果",
                    items=(
                        RibbonItemSpec(cmd="mmViewData", size="large", label="查看合并数据"),
                        RibbonItemSpec(row=("mmFirst", "mmPrev", "mmNext", "mmLast")),
                        RibbonItemSpec(
                            row=(RibbonItemSpec(cmd="mmRecord", widget_factory=record_box(window)),)
                        ),
                        "mmFindRecipient",
                        "mmCheckErrors",
                    ),
                ),
                RibbonGroupSpec(
                    label="完成",
                    items=(
                        RibbonItemSpec(cmd="mmMergeNew", size="large", label="合并到新文档"),
                        "mmMergePrint",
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
                        RibbonItemSpec(cmd="spelling", size="large", label="拼写和语法"),
                        "thesaurus",
                        "tools_word_count",
                        "research",
                    ),
                ),
                RibbonGroupSpec(
                    label="语言",
                    items=(
                        RibbonItemSpec(cmd="translate", size="large", label="翻译"),
                        RibbonItemSpec(cmd="tools_language", size="large", label="语言"),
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
                        RibbonItemSpec(cmd="insertComment", size="large", label="新建批注"),
                        RibbonItemSpec(
                            cmd="commentDelete",
                            split=True,
                            menu_builder=lambda: comment_delete_menu(window),
                        ),
                        "commentPrevious",
                        "commentNext",
                    ),
                ),
                RibbonGroupSpec(
                    label="修订",
                    items=(
                        RibbonItemSpec(cmd="trackChanges", size="large", label="修订"),
                        RibbonItemSpec(
                            cmd="rev_display_mode",
                            drop=True,
                            menu_builder=_menu_from(
                                window, "reviewing", tooltip_src="显示以供审阅"
                            ),
                        ),
                        RibbonItemSpec(
                            cmd="rev_show_menu",
                            drop=True,
                            menu_builder=_menu_from(window, "reviewing", tooltip_src="显示"),
                        ),
                        "reviewingPane",
                    ),
                ),
                RibbonGroupSpec(
                    label="更改",
                    items=(
                        RibbonItemSpec(
                            cmd="acceptChange",
                            size="large",
                            label="接受",
                            split=True,
                            menu_builder=_menu_from(window, "reviewing", cmd_id="acceptChange"),
                        ),
                        RibbonItemSpec(
                            cmd="rejectChange",
                            label="拒绝",
                            split=True,
                            menu_builder=_menu_from(window, "reviewing", cmd_id="rejectChange"),
                        ),
                        "prevChange",
                        "nextChange",
                    ),
                ),
                RibbonGroupSpec(
                    label="比较",
                    items=(RibbonItemSpec(cmd="compareDocuments", size="large", label="比较"),),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="view",
            label="视图",
            groups=(
                RibbonGroupSpec(
                    label="文档视图",
                    items=(
                        RibbonItemSpec(cmd="view_reading", size="large", label="阅读版式"),
                        RibbonItemSpec(cmd="view_print", size="large", label="页面视图"),
                        RibbonItemSpec(cmd="view_web", size="large", label="Web 版式"),
                        "view_outline",
                        "view_normal",
                    ),
                ),
                RibbonGroupSpec(
                    label="显示",
                    items=(
                        "view_ruler",
                        "view_gridlines",
                        "view_doc_map",
                        "view_thumbnails",
                        "taskPane",
                    ),
                ),
                RibbonGroupSpec(
                    label="显示比例",
                    items=(
                        RibbonItemSpec(cmd="zoomDialog", size="large", label="显示比例"),
                        "zoom100",
                        "zoomOnePage",
                        "zoomTwoPages",
                        "zoomPageWidth",
                        RibbonItemSpec(widget_factory=_zoom_combo),
                        "view_fullscreen",
                    ),
                ),
                RibbonGroupSpec(
                    label="窗口",
                    items=(
                        RibbonItemSpec(cmd="newWindow", size="large", label="新建窗口"),
                        "arrangeAll",
                        "windowSplit",
                        "window_bring_all",
                        "window_minimize",
                        "viewSideBySide",
                        "synchronousScrolling",
                        "resetWindowPosition",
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
            set_id="table",
            set_label="表格工具",
            when=lambda: _quire_in_table(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="tableDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(
                            label="表格样式选项",
                            items=TABLE_OPTION_ORDER,
                        ),
                        RibbonGroupSpec(
                            label="表格样式",
                            items=(
                                RibbonItemSpec(
                                    cmd="tableAutoFormat", size="large", label="表格自动套用格式"
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="边框",
                            launcher="format_borders",
                            items=(
                                RibbonItemSpec(
                                    cmd="tbl_dash_style",
                                    label="笔样式",
                                    drop=True,
                                    menu_builder=_menu_from(window, "tables", tooltip_src="线型"),
                                ),
                                RibbonItemSpec(
                                    cmd="tbl_line_weight",
                                    label="笔划粗细",
                                    drop=True,
                                    menu_builder=_menu_from(window, "tables", tooltip_src="粗细"),
                                ),
                                RibbonItemSpec(
                                    cmd="tbl_line_color",
                                    label="笔颜色",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "tables", tooltip_src="边框颜色"
                                    ),
                                ),
                                RibbonItemSpec(
                                    cmd="tableBorderBtn",
                                    size="large",
                                    label="边框",
                                    split=True,
                                    menu_builder=_menu_from(
                                        window, "tables", cmd_id="tableBorderBtn"
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                RibbonTabSpec(
                    tab_id="tableLayout",
                    label="布局",
                    groups=(
                        RibbonGroupSpec(
                            label="表",
                            items=(
                                "table_select",
                                RibbonItemSpec(cmd="view_gridlines", label="查看网格线"),
                                RibbonItemSpec(
                                    cmd="table_properties", size="large", label="表格属性"
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="绘图",
                            items=(
                                RibbonItemSpec(cmd="drawTable", size="large", label="绘制表格"),
                                RibbonItemSpec(cmd="eraser", size="large", label="擦除"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="行和列",
                            items=(
                                "tbl_insert_row_above",
                                "tbl_insert_row_below",
                                "tbl_insert_col_left",
                                "tbl_insert_col_right",
                                "insertCells",
                                RibbonItemSpec(
                                    cmd="tableDelete",
                                    label="删除",
                                    drop=True,
                                    menu_builder=delete_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="合并",
                            items=("mergeCells", "splitCells", "tableSplit"),
                        ),
                        RibbonGroupSpec(
                            label="单元格大小",
                            items=(
                                RibbonItemSpec(
                                    cmd="tableAutofit",
                                    size="large",
                                    label="自动调整",
                                    drop=True,
                                    menu_builder=autofit_menu(window),
                                ),
                                RibbonItemSpec(
                                    row=(
                                        RibbonItemSpec(
                                            widget_factory=cell_size_box(window, "height")
                                        ),
                                        "distRows",
                                    )
                                ),
                                RibbonItemSpec(
                                    row=(
                                        RibbonItemSpec(
                                            widget_factory=cell_size_box(window, "width")
                                        ),
                                        "distCols",
                                    )
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="对齐方式",
                            items=(
                                *(
                                    RibbonItemSpec(
                                        row=tuple(row[0] for row in CELL_ALIGNMENTS[i : i + 3])
                                    )
                                    for i in (0, 3, 6)
                                ),
                                "textDirection",
                                "tableCellMargins",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="数据",
                            items=(
                                "sortAsc",
                                "sortDesc",
                                "autoSum",
                                "tableRepeatHeader",
                                RibbonItemSpec(cmd="convertTableToText", label="转换为文本"),
                                RibbonItemSpec(cmd="tableFormula", label="公式"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="picture",
            set_label="图片工具",
            when=lambda: _quire_is_picture(window),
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
                                    label="更正",
                                    drop=True,
                                    menu_builder=corrections_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="picArtistic",
                                    label="艺术效果",
                                    drop=True,
                                    menu_builder=artistic_menu(window),
                                ),
                                RibbonItemSpec(
                                    row=(
                                        "picMoreBright",
                                        "picLessBright",
                                        "picMoreContrast",
                                        "picLessContrast",
                                    )
                                ),
                                RibbonItemSpec(
                                    cmd="pic_color_mode",
                                    drop=True,
                                    menu_builder=_menu_from(window, "picture", tooltip_src="颜色"),
                                ),
                                "changePicture",
                                "compressPictures",
                                "picReset",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="图片样式",
                            launcher="formatObject",
                            items=(
                                RibbonItemSpec(
                                    cmd="pictureQuickStyles",
                                    size="large",
                                    label="快速样式",
                                    drop=True,
                                    menu_builder=picture_styles_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="pictureBorder",
                                    label="图片边框",
                                    drop=True,
                                    menu_builder=outline_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="pictureEffects",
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
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=(
                                RibbonItemSpec(
                                    cmd="pic_wrap_mode",
                                    size="large",
                                    label="文字环绕",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "picture", tooltip_src="文字环绕"
                                    ),
                                ),
                                "draw_order_front",
                                "draw_order_forward",
                                "draw_order_backward",
                                "draw_order_back",
                                RibbonItemSpec(
                                    cmd="alignObjects",
                                    label="对齐",
                                    drop=True,
                                    menu_builder=align_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="objectRotate",
                                    label="旋转",
                                    drop=True,
                                    menu_builder=rotate_menu(window),
                                ),
                                "selectionPane",
                                RibbonItemSpec(
                                    cmd="objectGroup",
                                    label="组合",
                                    drop=True,
                                    menu_builder=group_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="大小",
                            launcher="formatObject",
                            items=(
                                RibbonItemSpec(cmd="picCrop", size="large", label="裁剪"),
                                RibbonItemSpec(widget_factory=object_size_box(window, "height")),
                                RibbonItemSpec(widget_factory=object_size_box(window, "width")),
                                "objectSizePosition",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="drawing",
            set_label="绘图工具",
            when=lambda: _quire_is_drawing(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="drawingFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="插入形状",
                            items=(
                                RibbonItemSpec(
                                    cmd="autoshapes_menu",
                                    size="large",
                                    label="自选图形",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "drawing", tooltip_src="自选图形"
                                    ),
                                ),
                                "drawRect",
                                "drawOval",
                                "drawLine",
                                "drawArrow",
                                "selectObjects",
                                RibbonItemSpec(cmd="textBox", label="绘制文本框"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="形状样式",
                            launcher="formatObject",
                            items=(
                                RibbonItemSpec(
                                    cmd="shapeQuickStyles",
                                    size="large",
                                    label="快速样式",
                                    drop=True,
                                    menu_builder=shape_styles_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="shapeFill",
                                    label="形状填充",
                                    drop=True,
                                    menu_builder=fill_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="shapeOutline",
                                    label="形状轮廓",
                                    drop=True,
                                    menu_builder=outline_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="shapeEffects",
                                    label="形状效果",
                                    drop=True,
                                    menu_builder=effects_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="艺术字样式",
                            launcher="wa_format",
                            items=(
                                RibbonItemSpec(
                                    cmd="wordartGallery", size="large", label="艺术字库"
                                ),
                                "wordartEdit",
                                "wa_format",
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
                                "formatTextEffects",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="文本",
                            items=(
                                RibbonItemSpec(
                                    cmd="alignObjectText",
                                    label="对齐文本",
                                    drop=True,
                                    menu_builder=align_text_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="createLink",
                                    label="创建链接",
                                    split=True,
                                    menu_builder=text_link_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=(
                                "draw_order_front",
                                "draw_order_forward",
                                "draw_order_backward",
                                "draw_order_back",
                                RibbonItemSpec(
                                    cmd="alignObjects",
                                    label="对齐",
                                    drop=True,
                                    menu_builder=align_menu(window),
                                ),
                                RibbonItemSpec(
                                    cmd="objectRotate",
                                    label="旋转",
                                    drop=True,
                                    menu_builder=rotate_menu(window),
                                ),
                                "selectionPane",
                                RibbonItemSpec(
                                    cmd="objectGroup",
                                    label="组合",
                                    drop=True,
                                    menu_builder=group_menu(window),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="大小",
                            launcher="formatObject",
                            items=(
                                RibbonItemSpec(
                                    cmd="objectSizePosition", size="large", label="大小"
                                ),
                                RibbonItemSpec(widget_factory=object_size_box(window, "height")),
                                RibbonItemSpec(widget_factory=object_size_box(window, "width")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="headerFooter",
            set_label="页眉和页脚工具",
            auto_open=True,
            when=lambda: _quire_in_header_footer(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="hfDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(
                            label="页眉和页脚",
                            items=(
                                RibbonItemSpec(cmd="hfPageNum", size="large", label="页码"),
                                "hfNumPages",
                                "hfFormatPageNum",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="插入",
                            items=(
                                RibbonItemSpec(cmd="hfDate", size="large", label="日期"),
                                "hfTime",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="导航",
                            items=(
                                RibbonItemSpec(cmd="hfSwitch", size="large", label="转到页脚"),
                                "hfPrev",
                                "hfNext",
                                "hfLinkPrev",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="选项",
                            items=("hfShowText", "pageSetup"),
                        ),
                        RibbonGroupSpec(
                            label="关闭",
                            items=(
                                RibbonItemSpec(cmd="hfClose", size="large", label="关闭页眉和页脚"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="outlining",
            set_label="大纲",
            auto_open=True,
            when=lambda: _quire_in_outline(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="outlining",
                    label="大纲",
                    groups=(
                        RibbonGroupSpec(
                            label="大纲工具",
                            items=(
                                RibbonItemSpec(
                                    row=("promoteH1", "promote", "demote", "demoteBody")
                                ),
                                RibbonItemSpec(row=("moveUp", "moveDown", "expand", "collapse")),
                                "olFirstLine",
                                "olFormatting",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="目录",
                            items=("updateTOC", "gotoTOC"),
                        ),
                        RibbonGroupSpec(
                            label="关闭",
                            items=(
                                RibbonItemSpec(
                                    cmd="view_print", size="large", label="关闭大纲视图"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    return RibbonSpec(
        app_id="quire",
        qat=qat,
        file_actions=file_actions,
        tabs=tabs,
        contextual=contextual,
        icons=icons,
    )
