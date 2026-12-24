# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Declarative Paper 2016 Ribbon specification for Lectern presentation editor."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget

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
from atboffice.ui.shell.lectern_deck_tools import (
    build_custom_show_menu,
    build_effects_menu,
    build_monitor_menu,
    build_record_menu,
    build_resolution_menu,
    build_section_menu,
)
from atboffice.ui.shell.lectern_format_tools import (
    build_add_animation_menu,
    build_artistic_menu,
    build_border_menu,
    build_corrections_menu,
    build_fill_menu,
    build_picture_layout_menu,
    build_picture_styles_menu,
    build_placeholder_menu,
    build_rotate_menu,
    build_shape_styles_menu,
    build_text_effects_menu,
    build_text_fill_menu,
    build_text_outline_menu,
    build_theme_fonts_menu,
    build_trigger_menu,
    size_box,
)
from atboffice.ui.shell.lectern_format_tools import (
    build_effects_menu as build_picture_effects_menu,
)
from atboffice.ui.shell.lectern_layout_tools import build_cell_margins_menu, cell_size_box
from atboffice.ui.shell.lectern_review_tools import (
    build_accept_menu,
    build_comment_delete_menu,
    build_convert_menu,
    build_reject_menu,
)
from atboffice.ui.shell.lectern_ribbon_actions import (
    build_align_menu,
    build_align_text_menu,
    build_arrange_menu,
    build_columns_menu,
    build_line_spacing_menu,
    build_switch_windows_menu,
)
from atboffice.ui.shell.lectern_table_tools import build_autofit_menu, build_delete_menu
from atboffice.ui.shell.lectern_timing_tools import (
    advance_after_box,
    animation_delay_box,
    animation_duration_box,
    animation_start_combo,
    transition_duration_box,
    transition_sound_combo,
)
from atboffice.ui.shell.ribbon_items import paste_item


def _lectern_selected_kind(window: Any) -> str | None:
    ws = getattr(getattr(window, "presentation_view", None), "workspace", None)
    scene = getattr(ws, "scene", None) if ws is not None else None
    if scene is None:
        return None
    selected = scene.selectedItems()
    if not selected:
        return None
    for item in selected:
        shape = getattr(item, "model", None)
        stype = getattr(shape, "type", "") if shape else ""
        if stype == "table" or (shape and getattr(shape, "tbl", None)):
            return "table"
        if (
            stype == "wordart"
            or (shape and getattr(shape, "wordart", None))
            or (shape and getattr(shape, "name", "").startswith("WordArt"))
        ):
            return "wordart"
        if stype in ("image", "picture") or (shape and getattr(shape, "media_item", None)):
            return "picture"
        if (
            stype in ("diagram", "smartart")
            or (shape and getattr(shape, "is_diagram", False))
            or (shape and getattr(shape, "sa", None))
        ):
            return "smartart"
    return "drawing"


def _lectern_in_master(window: Any) -> bool:
    return getattr(getattr(window, "presentation_view", None), "view_mode", "normal") == "master"


def _lectern_in_handout_master(window: Any) -> bool:
    return (
        getattr(getattr(window, "presentation_view", None), "view_mode", "normal")
        == "handout_master"
    )


def _lectern_in_notes_master(window: Any) -> bool:
    return (
        getattr(getattr(window, "presentation_view", None), "view_mode", "normal") == "notes_master"
    )


def build_lectern_ribbon_spec(window: Any) -> RibbonSpec:
    """Build the Paper 2016 RibbonSpec over ``LecternWindow``'s live ``ActionRegistry``."""
    icons: dict[str, str] = {
        "recent_files": "open",
        "file_exit": "exit",
        "save_as": "save",
        "tools_options": "options",
        "start_slideshow": "slideshow",
        "start_slideshow_current": "slideshow",
        "officeClipboard": "clipboard",
        "slideLayout": "layout",
        "resetSlide": "resetGraphic",
        "strikethrough": "strike",
        "changeCase": "changeCase",
        "clearFormats": "eraser",
        "lineSpacing": "lineSpacing",
        "justify": "justify",
        "textDirection": "textDir",
        "wa_spacing_normal": "charSpacing",
        "wa_align_justify": "justify",
        "format_font": "font",
        "format_paragraph": "paragraph",
        "autoshapes_menu": "autoshapes",
        "insertComment": "comment",
        "insert_date_time": "date",
        "insert_page_number": "slideNumber",
        "insert_symbol": "symbol",
        "tools_language": "language",
        "slideshow_transition": "transition",
        "transitionPreview": "preview",
        "transitionApplyAll": "transition",
        "transitionOnClick": "time",
        "transitionAutoAfter": "time",
        "animEffectOptions": "animation",
        "animMoreOptions": "animation",
        "insertObject": "object",
        "insertEquation": "fx",
        "slideOrientation": "orientation",
        "slideshow_setup": "setupShow",
        "slideshow_rehearse": "rehearse",
        "viewNormal": "normalView",
        "viewSorter": "sorterView",
        "viewNotes": "notesView",
        "viewReading": "read",
        "zoomFit": "autofit",
        "viewMaster": "master",
        "view_handout_master": "master",
        "view_notes_master": "master",
        "view_ruler": "ruler",
        "view_fullscreen": "fullScreen",
        "taskPane": "taskpane",
        "zoomDialog": "zoom",
        "zoom100": "zoom",
        "window_bring_all": "arrangeAll",
        "window_minimize": "collapse",
        "view_color": "colorPic",
        "view_grayscale": "grayscale",
        "view_black_and_white": "grayscale",
        "insertSlideMaster": "master",
        "insertLayout": "layout",
        "insertPlaceholder": "textBox",
        "preserveMaster": "protect",
        "renameMaster": "editText",
        "diagram_layout_menu": "layout",
        "diagram_colors_menu": "colorPic",
        "diagram_style_menu": "themes",
        "draw_shadow_style": "shadowStyle",
        "draw_dash_style": "dashStyle",
        "draw_arrow_style": "arrowStyle",
        "draw_align_left": "alignL",
        "draw_align_center": "alignC",
        "draw_align_right": "alignR",
        "pic_color_mode": "colorPic",
        "pic_line_style": "lineStyle",
        "tbl_shading_color": "fillColor",
        "tableBordersAll": "bordersAll",
        "tbl_select_table": "selectTable",
        "tbl_insert_row_above": "rowAbove",
        "tbl_insert_row_below": "rowBelow",
        "tbl_insert_col_left": "colLeft",
        "tbl_insert_col_right": "colRight",
        "tbl_delete_row": "deleteRow",
        "tbl_delete_col": "deleteCol",
        "tb_table_drop": "table",
        "tbl_dash_style": "dashStyle",
        "tbl_line_weight": "lineStyle",
        "tbl_line_color": "lineColor",
        "tableMergeCells": "mergeCells",
        "tableSplitCell": "splitCells",
        "wa_shape_menu": "waShape",
        "research": "research",
        "thesaurus": "thesaurus",
        # PowerPoint 2010 parity controls (#727)
        "actionSettings": "actionSettings",
        "shapeFill": "fillColor",
        "tbl_borders_and_shading": "tableBorderBtn",
        "shapeOutline": "lineColor",
        "shapeEffects": "shadowStyle",
        "objectRotate": "rotateL",
        "alignObjects": "alignL",
        "arrangeMenu": "bringFront",
        "textColumnsMenu": "columns",
        "alignTextMenu": "alignMiddle",
        "alignDistributed": "justify",
        "convertToSmartArt": "diagram",
        "formatBackground": "background",
        "slideshow_use_timings": "time",
        "slideshow_presenter_view": "slideshow",
        "window_arrange_all": "arrangeAll",
        "window_cascade": "newWindow",
        "window_switch": "arrangeAll",
        # PowerPoint 2010 P0 controls (#805-#808)
        "sectionMenu": "docMap",
        "themeEffects": "shadowStyle",
        "gridSettings": "grid",
        "newWindow": "newWindow",
        "moveSplit": "split",
        "customShows": "slideshow",
        "recordFromBeginning": "rehearse",
        "slideshow_media_controls": "movie",
        "showResolution": "setupShow",
        "showOnMonitor": "slideshow",
        # Table layout and Slide Master controls (#827)
        "tbl_view_gridlines": "grid",
        "cellMargins": "tableProps",
        "masterLayout": "layout",
        "insertContentPlaceholder": "textBox",
        "layoutTitle": "textBox",
        "hideBackgroundGraphics": "background",
        # Contextual tabs, Review and Animations (#812)
        "picRemoveBackground": "transparentColor",
        "picCorrections": "moreBright",
        "picArtistic": "colorPic",
        "picCompress": "shrink",
        "picChange": "picture",
        "picQuickStyles": "themes",
        "picBorder": "lineStyle",
        "picEffects": "shadowStyle",
        "picLayout": "layout",
        "shapeQuickStyles": "themes",
        "textFill": "fontColor",
        "textOutline": "lineColor",
        "textEffects": "shadowText",
        "themeFonts": "font",
        "slideColorSchemes": "fillColor",
        "selectionPane": "taskpane",
        "sizeAndPosition": "formatPicture",
        "animAdd": "animation",
        "animTrigger": "actionSettings",
        "animationPainter": "painter",
        "animMoveEarlier": "moveUp",
        "animMoveLater": "moveDown",
        "convertChinese": "language",
    }

    def _drop(
        cmd: str, label: str, builder: Any, size: str = "medium", compact: bool = False
    ) -> RibbonItemSpec:
        return RibbonItemSpec(
            cmd=cmd,
            size=size,
            label=label,
            drop=True,
            menu_builder=lambda: builder(window),
            compact=compact,
        )

    def _font_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "font_combo", None),
            window._on_font_combo_changed,
            106,
            "字体",
            parent,
        )

    def _size_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "size_combo", None),
            window._on_size_combo_changed,
            42,
            "字号",
            parent,
        )

    def _zoom_combo(parent: QWidget) -> QWidget:
        return make_mirrored_combo(
            getattr(window, "zoom_combo", None),
            window._on_zoom_combo_changed,
            78,
            "显示比例",
            parent,
        )

    def _font_color_btn(parent: QWidget) -> QWidget:
        return make_ribbon_color_button(
            "font", "#FF0000", "字体颜色", window._on_font_color_selected, parent
        )

    def _size_group(*first: RibbonItemSpec) -> RibbonGroupSpec:
        return RibbonGroupSpec(
            label="大小",
            icon="formatPicture",
            launcher="sizeAndPosition",
            items=(
                *first,
                RibbonItemSpec(widget_factory=size_box(window, "h")),
                RibbonItemSpec(widget_factory=size_box(window, "w")),
                "sizeAndPosition",
            ),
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
        "start_slideshow",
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
                    label="幻灯片",
                    items=(
                        RibbonItemSpec(cmd="newSlide", size="large", label="新建幻灯片"),
                        "slideLayout",
                        "resetSlide",
                        _drop("sectionMenu", "节", build_section_menu),
                        RibbonItemSpec(row=("slideDesign", "hideSlide")),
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
                                "growFont",
                                "shrinkFont",
                                "clearFormats",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "bold",
                                "italic",
                                "underline",
                                "strikethrough",
                                "shadowText",
                                "wa_spacing_normal",
                                "changeCase",
                                "|",
                                RibbonItemSpec(widget_factory=_font_color_btn),
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="段落",
                    icon="paragraph",
                    launcher="format_paragraph",
                    items=(
                        # Two rows of icon-wide buttons: a third row starts a new column
                        # and pushes Drawing and Editing into folding at the default
                        # window size.
                        RibbonItemSpec(
                            row=(
                                "bullets",
                                "numbering",
                                "|",
                                "promote",
                                "demote",
                                _drop(
                                    "lineSpacing", "行距", build_line_spacing_menu, "small", True
                                ),
                                _drop("textColumnsMenu", "分栏", build_columns_menu, "small", True),
                                "convertToSmartArt",
                            )
                        ),
                        RibbonItemSpec(
                            row=(
                                "alignLeft",
                                "alignCenter",
                                "alignRight",
                                "justify",
                                "alignDistributed",
                                "textDirection",
                                _drop(
                                    "alignTextMenu",
                                    "对齐文本",
                                    build_align_text_menu,
                                    "small",
                                    True,
                                ),
                            )
                        ),
                    ),
                ),
                RibbonGroupSpec(
                    label="绘图",
                    launcher="formatObject",
                    items=(
                        RibbonItemSpec(
                            cmd="autoshapes_menu",
                            size="large",
                            label="形状",
                            drop=True,
                            menu_builder=_menu_from(window, "drawing", tooltip_src="自选图形"),
                        ),
                        "drawRect",
                        "drawOval",
                        "textBox",
                        _drop("arrangeMenu", "排列", build_arrange_menu, "small"),
                        _drop("shapeFill", "形状填充", build_fill_menu, "small"),
                        _drop("shapeOutline", "形状轮廓", build_border_menu, "small"),
                        _drop("shapeEffects", "形状效果", build_picture_effects_menu, "small"),
                    ),
                ),
                RibbonGroupSpec(
                    label="编辑",
                    items=("find", "replace", "selectAll"),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="insert",
            label="插入",
            groups=(
                RibbonGroupSpec(
                    label="幻灯片",
                    items=(
                        RibbonItemSpec(cmd="newSlide", size="large", label="新建幻灯片"),
                        "summarySlide",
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
                    label="图像",
                    items=(
                        RibbonItemSpec(cmd="draw_insertPicture", size="large", label="图片"),
                        "insertClipArt",
                    ),
                ),
                RibbonGroupSpec(
                    label="插图",
                    items=(
                        RibbonItemSpec(
                            cmd="autoshapes_menu",
                            size="large",
                            label="形状",
                            drop=True,
                            menu_builder=_menu_from(window, "drawing", tooltip_src="自选图形"),
                        ),
                        "drawLine",
                        "drawArrow",
                        "selectObjects",
                        RibbonItemSpec(cmd="draw_insertDiagram", size="large", label="图示"),
                        RibbonItemSpec(cmd="insertChart", size="large", label="图表"),
                    ),
                ),
                RibbonGroupSpec(
                    label="链接",
                    items=(
                        RibbonItemSpec(cmd="hyperlink", size="large", label="超链接"),
                        RibbonItemSpec(cmd="actionSettings", size="large", label="动作"),
                    ),
                ),
                RibbonGroupSpec(
                    label="文本",
                    items=(
                        RibbonItemSpec(cmd="textBox", size="large", label="文本框"),
                        RibbonItemSpec(cmd="headerFooter", size="large", label="页眉和页脚"),
                        RibbonItemSpec(cmd="draw_insertWordArt", size="large", label="艺术字"),
                        "insert_date_time",
                        "insert_page_number",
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
                RibbonGroupSpec(
                    label="媒体",
                    items=(
                        RibbonItemSpec(cmd="insertVideo", size="small", label="视频"),
                        RibbonItemSpec(cmd="insertAudio", size="small", label="音频"),
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="design",
            label="设计",
            groups=(
                RibbonGroupSpec(
                    label="主题",
                    items=(
                        RibbonItemSpec(cmd="slideDesign", size="large", label="幻灯片设计"),
                        _drop("themeEffects", "效果", build_effects_menu),
                    ),
                ),
                RibbonGroupSpec(
                    label="自定义",
                    items=(
                        RibbonItemSpec(cmd="formatBackground", size="large", label="设置背景格式"),
                        "background",
                        "hideBackgroundGraphics",
                        "slideOrientation",
                        "pageSetup",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="transitions",
            label="切换",
            groups=(
                RibbonGroupSpec(
                    label="预览",
                    items=(RibbonItemSpec(cmd="transitionPreview", size="large", label="预览"),),
                ),
                RibbonGroupSpec(
                    label="切换到此幻灯片",
                    items=(RibbonItemSpec(cmd="transitionPane", size="large", label="幻灯片切换"),),
                ),
                RibbonGroupSpec(
                    label="计时",
                    items=(
                        RibbonItemSpec(cmd="transitionApplyAll", size="large", label="全部应用"),
                        RibbonItemSpec(widget_factory=transition_sound_combo(window)),
                        RibbonItemSpec(widget_factory=transition_duration_box(window)),
                        "transitionOnClick",
                        "transitionAutoAfter",
                        RibbonItemSpec(widget_factory=advance_after_box(window)),
                        "rehearse",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="animations",
            label="动画",
            groups=(
                RibbonGroupSpec(
                    label="预览",
                    items=(RibbonItemSpec(cmd="playAnimation", size="large", label="预览"),),
                ),
                RibbonGroupSpec(
                    label="动画",
                    items=(
                        RibbonItemSpec(cmd="slideAnimationSchemes", size="large", label="动画方案"),
                        "animEffectOptions",
                        "animMoreOptions",
                        RibbonItemSpec(cmd="customAnimation", size="large", label="自定义动画"),
                    ),
                ),
                RibbonGroupSpec(
                    label="高级动画",
                    items=(
                        _drop("animAdd", "添加动画", build_add_animation_menu, "large"),
                        _drop("animTrigger", "触发", build_trigger_menu),
                        "animationPainter",
                    ),
                ),
                RibbonGroupSpec(
                    label="计时",
                    items=(
                        RibbonItemSpec(widget_factory=animation_start_combo(window)),
                        RibbonItemSpec(widget_factory=animation_duration_box(window)),
                        RibbonItemSpec(widget_factory=animation_delay_box(window)),
                        "animMoveEarlier",
                        "animMoveLater",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="slideShow",
            label="幻灯片放映",
            groups=(
                RibbonGroupSpec(
                    label="开始放映幻灯片",
                    items=(
                        RibbonItemSpec(cmd="start_slideshow", size="large", label="从头开始"),
                        RibbonItemSpec(
                            cmd="start_slideshow_current", size="large", label="从当前幻灯片开始"
                        ),
                        _drop("customShows", "自定义幻灯片放映", build_custom_show_menu, "large"),
                    ),
                ),
                RibbonGroupSpec(
                    label="设置",
                    items=(
                        RibbonItemSpec(cmd="slideshow_setup", size="large", label="设置放映方式"),
                        "hideSlide",
                        "slideshow_rehearse",
                        RibbonItemSpec(
                            cmd="recordFromBeginning",
                            split=True,
                            menu_builder=lambda: build_record_menu(window),
                        ),
                        "slideshow_use_timings",
                        "slideshow_media_controls",
                    ),
                ),
                RibbonGroupSpec(
                    label="监视器",
                    items=(
                        _drop("showResolution", "分辨率:", build_resolution_menu),
                        _drop("showOnMonitor", "显示位置:", build_monitor_menu),
                        "slideshow_presenter_view",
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
                        "tools_language",
                    ),
                ),
                RibbonGroupSpec(
                    label="批注",
                    items=(
                        RibbonItemSpec(cmd="insertComment", size="large", label="批注"),
                        "showMarkup",
                        "commentEdit",
                        RibbonItemSpec(
                            cmd="commentDelete",
                            split=True,
                            menu_builder=lambda: build_comment_delete_menu(window),
                        ),
                        "commentPrevious",
                        "commentNext",
                    ),
                ),
                RibbonGroupSpec(
                    label="中文简繁转换",
                    icon="language",
                    items=(
                        "toSimplified",
                        "toTraditional",
                        _drop("convertChinese", "简繁转换", build_convert_menu),
                    ),
                ),
                RibbonGroupSpec(
                    label="比较",
                    icon="compare",
                    items=(
                        RibbonItemSpec(cmd="compareDeck", size="large", label="比较"),
                        RibbonItemSpec(
                            cmd="revAccept",
                            split=True,
                            menu_builder=lambda: build_accept_menu(window),
                        ),
                        RibbonItemSpec(
                            cmd="revReject",
                            split=True,
                            menu_builder=lambda: build_reject_menu(window),
                        ),
                        "revPrevious",
                        "revNext",
                        "revPane",
                        "revEnd",
                    ),
                ),
            ),
        ),
        RibbonTabSpec(
            tab_id="view",
            label="视图",
            groups=(
                RibbonGroupSpec(
                    label="演示文稿视图",
                    items=(
                        RibbonItemSpec(cmd="viewNormal", size="large", label="普通视图"),
                        RibbonItemSpec(cmd="viewSorter", size="large", label="幻灯片浏览"),
                        RibbonItemSpec(cmd="viewNotes", size="large", label="备注页"),
                        RibbonItemSpec(cmd="viewReading", size="large", label="阅读视图"),
                        "view_fullscreen",
                    ),
                ),
                RibbonGroupSpec(
                    label="母版视图",
                    items=(
                        RibbonItemSpec(cmd="viewMaster", size="large", label="幻灯片母版"),
                        RibbonItemSpec(cmd="view_handout_master", size="large", label="讲义母版"),
                        RibbonItemSpec(cmd="view_notes_master", size="large", label="备注母版"),
                    ),
                ),
                RibbonGroupSpec(
                    label="显示",
                    items=("view_ruler", "showGrid", "gridSettings", "speakerNotes", "taskPane"),
                ),
                RibbonGroupSpec(
                    label="显示比例",
                    items=(
                        RibbonItemSpec(cmd="zoomDialog", size="large", label="显示比例"),
                        "zoom100",
                        "zoomFit",
                        RibbonItemSpec(widget_factory=_zoom_combo),
                    ),
                ),
                RibbonGroupSpec(
                    label="颜色/灰度",
                    items=(
                        RibbonItemSpec(
                            cmd="viewGray",
                            split=True,
                            menu_builder=_menu_from(window, "standard", cmd_id="viewGray"),
                        ),
                        "view_color",
                        "view_grayscale",
                        "view_black_and_white",
                    ),
                ),
                RibbonGroupSpec(
                    label="大纲",
                    items=("moveParaUp", "moveParaDown", "expandAll"),
                ),
                RibbonGroupSpec(
                    label="窗口",
                    items=(
                        RibbonItemSpec(cmd="newWindow", size="large", label="新建窗口"),
                        "window_arrange_all",
                        "window_cascade",
                        "moveSplit",
                        _drop("window_switch", "切换窗口", build_switch_windows_menu, "large"),
                        "window_bring_all",
                        "window_minimize",
                    ),
                ),
            ),
        ),
    )

    contextual = (
        RibbonContextSetSpec(
            set_id="master",
            set_label="幻灯片母版",
            auto_open=True,
            when=lambda: _lectern_in_master(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="masterTab",
                    label="幻灯片母版",
                    groups=(
                        RibbonGroupSpec(
                            label="编辑母版",
                            items=(
                                RibbonItemSpec(
                                    cmd="insertTitleMaster", size="large", label="插入标题母版"
                                ),
                                RibbonItemSpec(cmd="insertLayout", size="large", label="插入版式"),
                                "deleteTitleMaster",
                                "insertSlideMaster",
                                "preserveMaster",
                                "renameMaster",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="母版版式",
                            items=(
                                _drop(
                                    "insertPlaceholder",
                                    "插入占位符",
                                    build_placeholder_menu,
                                    size="large",
                                ),
                                "masterLayout",
                                "insertContentPlaceholder",
                                "layoutTitle",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="编辑主题",
                            items=(
                                RibbonItemSpec(cmd="slideDesign", size="large", label="主题"),
                                RibbonItemSpec(cmd="slideColorSchemes", label="颜色"),
                                _drop("themeFonts", "字体", build_theme_fonts_menu),
                                _drop("themeEffects", "效果", build_effects_menu),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="背景",
                            items=(
                                RibbonItemSpec(
                                    cmd="formatBackground", size="large", label="背景样式"
                                ),
                                RibbonItemSpec(cmd="headerFooter", label="页脚"),
                                "hideBackgroundGraphics",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="页面设置",
                            items=("pageSetup", "slideOrientation"),
                        ),
                        RibbonGroupSpec(
                            label="关闭",
                            items=(
                                RibbonItemSpec(
                                    cmd="closeMaster", size="large", label="关闭母版视图"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="handout_master",
            set_label="讲义母版",
            auto_open=True,
            when=lambda: _lectern_in_handout_master(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="handoutMasterTab",
                    label="讲义母版",
                    groups=(
                        RibbonGroupSpec(
                            label="关闭",
                            items=(
                                RibbonItemSpec(
                                    cmd="closeMaster", size="large", label="关闭母版视图"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="notes_master",
            set_label="备注母版",
            auto_open=True,
            when=lambda: _lectern_in_notes_master(window),
            tabs=(
                RibbonTabSpec(
                    tab_id="notesMasterTab",
                    label="备注母版",
                    groups=(
                        RibbonGroupSpec(
                            label="关闭",
                            items=(
                                RibbonItemSpec(
                                    cmd="closeMaster", size="large", label="关闭母版视图"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="smartart",
            set_label="IntelliArt 工具",
            when=lambda: _lectern_selected_kind(window) == "smartart",
            tabs=(
                RibbonTabSpec(
                    tab_id="smartartDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(
                            label="创建图形",
                            items=(
                                RibbonItemSpec(
                                    cmd="diagramAddShape",
                                    size="large",
                                    label="添加形状",
                                    split=True,
                                    menu_builder=_menu_from(
                                        window, "diagram", cmd_id="diagramAddShape"
                                    ),
                                ),
                                RibbonItemSpec(row=("diagramPromote", "diagramDemote")),
                                RibbonItemSpec(row=("diagramMoveUp", "diagramMoveDown")),
                                RibbonItemSpec(cmd="diagramTextPane", size="large"),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="布局",
                            items=(
                                RibbonItemSpec(
                                    cmd="diagram_layout_menu",
                                    size="large",
                                    label="更改版式",
                                    drop=True,
                                    menu_builder=_menu_from(window, "diagram", tooltip_src="版式"),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="IntelliArt 样式",
                            items=(
                                RibbonItemSpec(
                                    cmd="diagram_colors_menu",
                                    size="large",
                                    label="更改颜色",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "diagram", tooltip_src="更改颜色"
                                    ),
                                ),
                                RibbonItemSpec(
                                    cmd="diagram_style_menu",
                                    size="large",
                                    label="样式",
                                    drop=True,
                                    menu_builder=_menu_from(window, "diagram", tooltip_src="样式"),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="重设",
                            items=(
                                RibbonItemSpec(cmd="diagramReset", size="large"),
                                "diagramToShapes",
                            ),
                        ),
                    ),
                ),
                RibbonTabSpec(
                    tab_id="smartartFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="形状样式",
                            launcher="formatObject",
                            items=(
                                _drop("shapeFill", "形状填充", build_fill_menu),
                                _drop("shapeOutline", "形状轮廓", build_border_menu),
                                _drop("shapeEffects", "形状效果", build_picture_effects_menu),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=(
                                "bringFront",
                                "bringForward",
                                "sendBackward",
                                "sendBack",
                                _drop("alignObjects", "对齐", build_align_menu),
                                _drop("objectRotate", "旋转", build_rotate_menu),
                                "selectionPane",
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="drawing",
            set_label="绘图工具",
            when=lambda: _lectern_selected_kind(window) == "drawing",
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
                                    label="形状",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "drawing", tooltip_src="自选图形"
                                    ),
                                ),
                                "drawRect",
                                "drawOval",
                                "textBox",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="形状样式",
                            launcher="formatObject",
                            items=(
                                _drop(
                                    "shapeQuickStyles",
                                    "快速样式",
                                    build_shape_styles_menu,
                                    "large",
                                ),
                                _drop("shapeFill", "形状填充", build_fill_menu),
                                _drop("shapeOutline", "形状轮廓", build_border_menu),
                                _drop("shapeEffects", "形状效果", build_picture_effects_menu),
                                RibbonItemSpec(
                                    cmd="draw_arrow_style",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "drawing", tooltip_src="箭头样式"
                                    ),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="艺术字样式",
                            icon="wordart",
                            items=(
                                _drop("textFill", "文本填充", build_text_fill_menu),
                                _drop("textOutline", "文本轮廓", build_text_outline_menu),
                                _drop("textEffects", "文本效果", build_text_effects_menu),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=(
                                "bringFront",
                                "bringForward",
                                "sendBackward",
                                "sendBack",
                                _drop("alignObjects", "对齐", build_align_menu),
                                "group",
                                "ungroup",
                                _drop("objectRotate", "旋转", build_rotate_menu),
                                "selectionPane",
                            ),
                        ),
                        _size_group(),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="picture",
            set_label="图片工具",
            when=lambda: _lectern_selected_kind(window) == "picture",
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
                                _drop("picCorrections", "更正", build_corrections_menu),
                                _drop("picArtistic", "艺术效果", build_artistic_menu),
                                "picCompress",
                                "picChange",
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
                                "picTransparent",
                                "picReset",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="图片样式",
                            launcher="formatObject",
                            items=(
                                _drop(
                                    "picQuickStyles",
                                    "快速样式",
                                    build_picture_styles_menu,
                                    "large",
                                ),
                                _drop("picBorder", "图片边框", build_border_menu),
                                _drop("picEffects", "图片效果", build_picture_effects_menu),
                                _drop("picLayout", "图片版式", build_picture_layout_menu),
                                RibbonItemSpec(
                                    cmd="pic_line_style",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "picture", tooltip_src="线条样式"
                                    ),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="排列",
                            items=(
                                "bringFront",
                                "bringForward",
                                "sendBackward",
                                "sendBack",
                                _drop("alignObjects", "对齐", build_align_menu),
                                _drop("objectRotate", "旋转", build_rotate_menu),
                                "selectionPane",
                            ),
                        ),
                        _size_group(
                            RibbonItemSpec(cmd="picCrop", size="large", label="裁剪"),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="table",
            set_label="表格工具",
            when=lambda: _lectern_selected_kind(window) == "table",
            tabs=(
                RibbonTabSpec(
                    tab_id="tableDesign",
                    label="设计",
                    groups=(
                        RibbonGroupSpec(label="表格样式选项", items=TABLE_OPTION_ORDER),
                        RibbonGroupSpec(
                            label="表格样式",
                            items=(
                                RibbonItemSpec(
                                    cmd="tbl_shading_color",
                                    size="large",
                                    label="底纹",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "tables", tooltip_src="底纹颜色"
                                    ),
                                ),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="边框",
                            launcher="tbl_borders_and_shading",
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
                                        window, "tables", tooltip_src="线条颜色"
                                    ),
                                ),
                                RibbonItemSpec(
                                    cmd="tableBordersAll",
                                    size="large",
                                    label="边框",
                                    split=True,
                                    menu_builder=_menu_from(
                                        window, "tables", cmd_id="tableBordersAll"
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
                                RibbonItemSpec(
                                    cmd="tbl_select_table", size="large", label="选择表格"
                                ),
                                "tbl_view_gridlines",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="行和列",
                            items=(
                                "tbl_insert_row_above",
                                "tbl_insert_row_below",
                                "tbl_insert_col_left",
                                "tbl_insert_col_right",
                                _drop("tableDelete", "删除", build_delete_menu),
                            ),
                        ),
                        RibbonGroupSpec(
                            label="合并",
                            items=("tableMergeCells", "tableSplitCell"),
                        ),
                        RibbonGroupSpec(
                            label="单元格大小",
                            items=(
                                _drop("tableAutofit", "自动调整", build_autofit_menu, "large"),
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
                                _drop("cellMargins", "单元格边距", build_cell_margins_menu),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        RibbonContextSetSpec(
            set_id="wordart",
            set_label="艺术字工具",
            when=lambda: _lectern_selected_kind(window) == "wordart",
            tabs=(
                RibbonTabSpec(
                    tab_id="wordartFormat",
                    label="格式",
                    groups=(
                        RibbonGroupSpec(
                            label="文字",
                            items=(
                                RibbonItemSpec(cmd="wordartEdit", size="large", label="编辑文字"),
                                "wordartGallery",
                                # WordArt justify only applies to WordArt, so it sits here
                                # rather than beside paragraph Justify on the Home tab.
                                "wa_align_justify",
                            ),
                        ),
                        RibbonGroupSpec(
                            label="艺术字样式",
                            launcher="wa_format",
                            items=(
                                RibbonItemSpec(
                                    cmd="wa_shape_menu",
                                    size="large",
                                    label="艺术字形状",
                                    drop=True,
                                    menu_builder=_menu_from(
                                        window, "wordart", tooltip_src="艺术字形状"
                                    ),
                                ),
                                "waSameHeight",
                                "waVertical",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    return RibbonSpec(
        app_id="lectern",
        qat=qat,
        file_actions=file_actions,
        tabs=tabs,
        contextual=contextual,
        icons=icons,
    )
