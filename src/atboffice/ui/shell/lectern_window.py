# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern dedicated presentation window with PowerPoint 2003 Luna menus and toolbar cluster."""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtGui import QFont, QResizeEvent, QShowEvent
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QToolButton,
    QWidget,
)

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.view import PresentationView
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.office_status_bar import OfficeStatusBar
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell import lectern_window_ops as window_ops
from atboffice.ui.shell.base_window import BaseOfficeWindow, UnsupportedSaveFormatError
from atboffice.ui.shell.lectern_toolbars import (
    build_lectern_toolbars,
    retranslate_lectern_toolbars,
)
from atboffice.ui.shell.mac_menu import MacMenuBar, setup_mac_menu

logger = logging.getLogger(__name__)


class LecternWindow(BaseOfficeWindow):
    """Dedicated presentation window embedding PresentationView with PowerPoint 2003 styling."""

    recovery_suffix = ".pptx"

    def __init__(
        self,
        file_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self.app_name = "ATBOffice Lectern"
        self.app_type = "lectern"
        super().__init__(parent)
        self.resize(1360, 840)

        # 1. Action Registry command bus
        self.action_registry = ActionRegistry(self)
        self._bind_action_handlers()

        # 2. Embed PresentationView
        self.presentation_view = PresentationView(parent=self)
        self.presentation_view.workspace.command_runner = self.run_command
        self.setCentralWidget(self.presentation_view)
        self._init_history()
        self.thumbnail_list = self.presentation_view.workspace.thumbnail_list

        # 3. Setup native macOS menu bar
        self.menu_bar: MacMenuBar = setup_mac_menu(self)

        # 4. Initialize universal TaskPaneDock
        self.init_task_pane_dock(safe_tr("演示文稿"))
        self._setup_lectern_task_panes()

        # 5. Setup Office 2003 Luna 10 toolbars
        self._setup_toolbars()

        # 5. Connect slide changes & selection signals
        ws = self.presentation_view.workspace
        ws.slide_changed.connect(self._on_slide_changed)
        ws.view_mode_changed.connect(self._sync_view_mode_ui)

        if hasattr(ws, "scene") and ws.scene is not None:
            ws.scene.selectionChanged.connect(self._on_scene_selection_changed)
            if hasattr(ws.scene, "shapeCreated"):
                ws.scene.shapeCreated.connect(self._on_shape_created)
            if hasattr(ws.scene, "toolChanged"):
                ws.scene.toolChanged.connect(self._update_drawing_tool_actions)

        if hasattr(ws, "left_pane") and ws.left_pane is not None:
            ws.left_pane.currentChanged.connect(self._on_left_pane_tab_changed)

        if hasattr(ws, "canvas_view") and ws.canvas_view is not None:
            if hasattr(ws.canvas_view, "zoom_changed"):
                ws.canvas_view.zoom_changed.connect(self._on_canvas_zoom_changed)
            if hasattr(ws.canvas_view, "auto_fit_changed"):
                ws.canvas_view.auto_fit_changed.connect(
                    lambda _: self._on_canvas_zoom_changed(ws.canvas_view.zoom)
                )

        # 6. Load file or set initial document title
        if file_path is not None:
            p = Path(file_path)
            if p.exists() or p.is_symlink():
                self.open_file(p)
            else:
                self.current_file_path = p.resolve()
                self.update_window_title()
        else:
            from atboffice.core.settings import get_app_settings

            def_family, _def_size = get_app_settings().get_default_font()
            self._apply_default_font(def_family)
            self.update_window_title()

        # 7. Real handlers for formerly stubbed / unbound commands (after menus & toolbars)
        from atboffice.ui.shell.lectern_commands import bind_lectern_commands

        self.lectern_commands = bind_lectern_commands(self)
        self._route_insert_commands_to_canvas()
        self._setup_lectern_context_pane()
        # The window's task pane dock replaces the workspace's embedded task pane
        ws.set_embedded_task_pane_enabled(False)
        # The Slide Show actions own F5 / Shift+F5 in this window.
        ws.set_own_shortcuts_enabled(False)
        self.attach_undo_history()
        self.bind_undo_service()

        self._purge_plaintext_option_passwords()
        self.set_modified(False)
        self._setup_status_bar_view_buttons()
        self.menu_bar.retranslate_ui()
        # Register the #727 commands before the unhandled ones are hidden and the
        # ribbon is built, or their Home tab buttons start hidden and stay so.
        self._register_ribbon_actions()
        # Menus and toolbars offer only the commands this window implements.
        self.action_registry.hide_unhandled_actions()
        if self.is_ribbon_mode():
            self._sync_theme_chrome(self.current_theme, self.current_style)
        self._apply_startup_options()
        self._sync_view_mode_ui(self.presentation_view.view_mode)
        self._sync_ruler_check()

    def _register_ribbon_actions(self) -> None:
        """PowerPoint 2010 Ribbon commands added for parity (#727)."""
        from atboffice.ui.shell.lectern_deck_tools import install_deck_tools
        from atboffice.ui.shell.lectern_format_tools import install_format_tools
        from atboffice.ui.shell.lectern_layout_tools import install_layout_tools
        from atboffice.ui.shell.lectern_review_tools import install_review_tools
        from atboffice.ui.shell.lectern_ribbon_actions import (
            register_lectern_ribbon_actions,
            sync_show_option_checks,
        )

        register_lectern_ribbon_actions(self)
        install_deck_tools(self)
        install_format_tools(self)
        install_layout_tools(self)
        install_review_tools(self)
        self.presentation_view.presentation_loaded.connect(lambda _p: sync_show_option_checks(self))

    def build_ribbon_spec(self) -> Any:
        """Lazily build the declarative Paper 2016 Ribbon specification for Lectern."""
        from atboffice.ui.shell.lectern_ribbon import build_lectern_ribbon_spec

        return build_lectern_ribbon_spec(self)

    def _setup_lectern_context_pane(self) -> None:
        """Register RB.follow contextual tool panes for pictures, shapes, tables, WordArt."""
        from atboffice.ui.panes.context_tools_pane import ContextToolSection, ContextToolSet

        sets = [
            ContextToolSet(
                set_id="picture",
                title="图片工具",
                sections=(
                    ContextToolSection(
                        "调整",
                        (
                            "picMoreContrast",
                            "picLessContrast",
                            "picMoreBright",
                            "picLessBright",
                            "picTransparent",
                            "picReset",
                        ),
                    ),
                    ContextToolSection(
                        "大小与排列",
                        ("picCrop", "rotateLeft", "formatObject", "bringFront", "sendBack"),
                    ),
                ),
            ),
            ContextToolSet(
                set_id="drawing",
                title="绘图工具",
                sections=(
                    ContextToolSection(
                        "形状与样式",
                        ("drawRect", "drawOval", "textBox", "formatObject"),
                    ),
                    ContextToolSection(
                        "排列",
                        (
                            "bringFront",
                            "sendBack",
                            "bringForward",
                            "sendBackward",
                            "group",
                            "ungroup",
                            "draw_align_left",
                            "draw_align_center",
                            "draw_align_right",
                        ),
                    ),
                ),
            ),
            ContextToolSet(
                set_id="table",
                title="表格工具",
                sections=(
                    ContextToolSection(
                        "合并与对齐",
                        (
                            "tableMergeCells",
                            "tableSplitCell",
                            "cellTop",
                            "cellMiddle",
                            "cellBottom",
                        ),
                    ),
                    ContextToolSection("分布", ("distRows", "distCols")),
                ),
            ),
            ContextToolSet(
                set_id="wordart",
                title="艺术字工具",
                sections=(
                    ContextToolSection(
                        "文字与样式",
                        (
                            "wordartEdit",
                            "wordartGallery",
                            "waSameHeight",
                            "waVertical",
                            "wa_format",
                        ),
                    ),
                ),
            ),
        ]
        self.init_context_pane_follow(sets, pane_aliases={"smartart": "smartart_pane"})

    def _setup_status_bar_view_buttons(self) -> None:
        """PowerPoint 2003 status bar: slide counter, design name and view buttons."""
        sb = OfficeStatusBar(self)
        self.setStatusBar(sb)
        self.status_bar = sb
        self.lbl_status_slide = sb.add_field("slide", min_width=90)
        self.lbl_status_design = sb.add_field("design", safe_tr("默认设计模板"), min_width=120)
        sb.removeWidget(sb.lbl_message)
        sb.addWidget(sb.lbl_message, 1)
        sb.lbl_message.show()

        # Right-aligned view mode switcher buttons
        self.status_view_group = QWidget(sb)
        vg_layout = QHBoxLayout(self.status_view_group)
        vg_layout.setContentsMargins(0, 0, 0, 0)
        vg_layout.setSpacing(2)

        def view_button(icon: str, tip: str, checkable: bool = True) -> QToolButton:
            btn = QToolButton(self.status_view_group)
            btn.setIcon(get_office_icon(icon, size=18))
            btn.setIconSize(QSize(18, 18))
            btn.setFixedSize(26, 22)
            btn.setProperty("tr_tip", tip)
            btn.setToolTip(safe_tr(tip))
            btn.setCheckable(checkable)
            btn.setAutoRaise(True)
            vg_layout.addWidget(btn)
            return btn

        self.btn_view_normal = view_button("normalView", "普通视图")
        self.btn_view_normal.setChecked(True)
        self.btn_view_normal.clicked.connect(lambda: self.set_view_mode("normal"))
        self.btn_view_sorter = view_button("sorterView", "幻灯片浏览视图")
        self.btn_view_sorter.clicked.connect(lambda: self.set_view_mode("sorter"))
        self.btn_view_notes = view_button("notesView", "备注页")
        self.btn_view_notes.clicked.connect(lambda: self.set_view_mode("notes"))
        self.btn_view_show = view_button("slideshow", "幻灯片放映", checkable=False)
        self.btn_view_show.clicked.connect(self.start_slideshow)

        sb.set_view_group(self.status_view_group)
        zc = sb.add_zoom_control(min_pct=10, max_pct=400, step_pct=10, fit_button=True)
        zc.zoom_changed.connect(self.set_zoom)
        zc.zoom_dialog_requested.connect(self.show_zoom_dialog)
        zc.fit_requested.connect(lambda: self.action_registry.trigger_action("zoomFit"))
        view = self.presentation_view
        view.presentation_loaded.connect(lambda _p: self._on_slide_changed())
        view.workspace.content_edited.connect(self._on_workspace_content_edited)
        self._on_slide_changed()

    def _bind_action_handlers(self) -> None:
        """Bind window callbacks to core action IDs in ActionRegistry."""
        # 1. File & Print
        self.action_registry.set_handler("new", self.new_file)
        self.action_registry.set_handler("file_new", self.new_file)
        self.action_registry.set_handler("open", self.open_file_dialog)
        self.action_registry.set_handler("file_open", self.open_file_dialog)
        self.action_registry.set_handler("save", self.save_file)
        self.action_registry.set_handler("file_save", self.save_file)
        self.action_registry.set_handler("save_as", self.save_as_dialog)
        self.action_registry.set_handler("file_save_as", self.save_as_dialog)
        self.action_registry.set_handler("print", self.print_document)
        self.action_registry.set_handler("file_print", self.print_document)
        self.action_registry.set_handler("printPreview", self.print_preview)
        self.action_registry.set_handler("file_print_preview", self.print_preview)
        self.action_registry.set_handler("properties", self.show_document_properties_dialog)
        self.action_registry.set_handler("file_properties", self.show_document_properties_dialog)
        self.action_registry.set_handler("taskPane", self.toggle_task_pane)
        self.action_registry.set_handler("view_task_pane", self.toggle_task_pane)
        self.action_registry.set_handler("slideLayout", self.open_slide_layout_pane)
        self.action_registry.set_handler("slide_layout", self.open_slide_layout_pane)
        self.action_registry.set_handler("format_slide_layout", self.open_slide_layout_pane)

        # 2. Edit & Clipboard
        self.action_registry.set_handler("cut", self.cut)
        self.action_registry.set_handler("edit_cut", self.cut)
        self.action_registry.set_handler("copy", self.copy)
        self.action_registry.set_handler("edit_copy", self.copy)
        self.action_registry.set_handler("paste", self.paste)
        self.action_registry.set_handler("edit_paste", self.paste)
        self.action_registry.set_handler("undo", self.undo)
        self.action_registry.set_handler("edit_undo", self.undo)
        self.action_registry.set_handler("redo", self.redo)
        self.action_registry.set_handler("edit_redo", self.redo)
        self.action_registry.set_handler("selectAll", self.select_all)
        self.action_registry.set_handler("edit_select_all", self.select_all)

        # 3. Formatting (Character & Paragraph)
        self.action_registry.set_handler("bold", self._toggle_bold)
        self.action_registry.set_handler("italic", self._toggle_italic)
        self.action_registry.set_handler("underline", self._toggle_underline)
        self.action_registry.set_handler("shadowText", self._toggle_shadow)
        self.action_registry.set_handler("growFont", lambda: self.step_font_size(1))
        self.action_registry.set_handler("shrinkFont", lambda: self.step_font_size(-1))
        self.action_registry.set_handler("numbering", self.toggle_numbering)
        self.action_registry.set_handler("format_numbering", self.toggle_numbering)
        self.action_registry.set_handler("bullets", self.toggle_bullets)
        self.action_registry.set_handler("format_bullets", self.toggle_bullets)
        self.action_registry.set_handler("promote", self.promote_indent)
        self.action_registry.set_handler("demote", self.demote_indent)
        self.action_registry.set_handler("alignLeft", self._handle_align_left)
        self.action_registry.set_handler("alignCenter", self._handle_align_center)
        self.action_registry.set_handler("alignRight", self._handle_align_right)
        self.action_registry.set_handler("clearFormats", self._clear_text_formats)
        for aid, label, tip, icon, handler, checkable in (
            (
                "resetSlide",
                "重置",
                "将当前幻灯片占位符的位置、大小和格式重置为默认设置",
                "resetGraphic",
                self.reset_current_slide,
                False,
            ),
            (
                "strikethrough",
                "删除线",
                "为选定文本添加删除线",
                "strike",
                self._toggle_strikethrough,
                True,
            ),
            (
                "changeCase",
                "更改大小写",
                "将选定文本更改为全部大写、全部小写或首字母大写",
                "changeCase",
                self._change_text_case,
                False,
            ),
            (
                "lineSpacing",
                "行距",
                "更改文本行与行之间的间距",
                "lineSpacing",
                self._change_line_spacing,
                False,
            ),
            (
                "justify",
                "两端对齐",
                "同时将段落文本向左右边距对齐",
                "justify",
                self._handle_align_justify,
                True,
            ),
            (
                "textDirection",
                "文字方向",
                "将文字方向切换为横排或竖排",
                "textDir",
                self._toggle_text_direction,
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
        self.action_registry.set_handler("slideDesign", self.open_slide_design_pane)
        self.action_registry.set_handler("slide_design", self.open_slide_design_pane)
        self.action_registry.set_handler("sorter_slideDesign", self.open_slide_design_pane)
        self.action_registry.set_handler("slideColorSchemes", self.open_color_schemes_pane)
        self.action_registry.set_handler("slide_color_schemes", self.open_color_schemes_pane)
        self.action_registry.set_handler("color_schemes", self.open_color_schemes_pane)
        self.action_registry.set_handler("slideAnimationSchemes", self.open_animation_schemes_pane)
        self.action_registry.set_handler(
            "slide_animation_schemes", self.open_animation_schemes_pane
        )
        self.action_registry.set_handler("animation_schemes", self.open_animation_schemes_pane)
        self.action_registry.set_handler("slideshow_setup", self.open_setup_show_dialog)
        self.action_registry.set_handler("setupShow", self.open_setup_show_dialog)
        self.action_registry.set_handler("slide_setup_show", self.open_setup_show_dialog)
        self.action_registry.set_handler("actionSettings", self.open_action_settings_dialog)
        self.action_registry.set_handler("slide_action_settings", self.open_action_settings_dialog)
        self.action_registry.set_handler("action_settings", self.open_action_settings_dialog)
        self.action_registry.set_handler("photoAlbum", self.open_photo_album_dialog)
        self.action_registry.set_handler("insert_photo_album", self.open_photo_album_dialog)
        self.action_registry.set_handler("lecternOptions", self.open_options_dialog)
        self.action_registry.set_handler("tools_options", self.open_options_dialog)
        self.action_registry.set_handler("options", self.open_options_dialog)
        self.action_registry.set_handler("fillEffects", self.open_fill_effects_dialog)
        self.action_registry.set_handler("fill_effects", self.open_fill_effects_dialog)
        self.action_registry.set_handler("newSlide", self.add_new_slide)
        self.action_registry.set_handler("new_slide", self.add_new_slide)
        self.action_registry.set_handler("duplicateSlide", self.duplicate_slide)
        self.action_registry.set_handler("deleteSlide", self.delete_slide)

        # 4. Standard Extras
        self.action_registry.set_handler("insertChart", self.insert_chart)
        self.action_registry.set_handler("insertTable", self.insert_table)
        for mid, mlabel, mtip, mfn in (
            ("insertAudio", "插入音频(&A)...", "从文件插入音频", self.insert_audio_from_file),
            ("insertVideo", "插入视频(&V)...", "从文件插入视频", self.insert_video_from_file),
            ("playAnimation", "预览动画(&P)", "预览当前幻灯片动画", self._on_play_slide_animation),
            (
                "customAnimation",
                "自定义动画(&C)...",
                "打开自定义动画窗格",
                self._open_custom_animation,
            ),
            (
                "slideAnimationSchemes",
                "动画方案(&A)...",
                "打开动画方案窗格",
                self.open_animation_schemes_pane,
            ),
        ):
            if not self.action_registry.has_action(mid):
                self.action_registry.register_action(
                    ActionSpec(
                        id=mid,
                        label=mlabel,
                        tip=mtip,
                        handler=mfn,
                    ),
                    parent=self,
                )
            else:
                self.action_registry.set_handler(mid, mfn)
        self.action_registry.set_handler("tb_tables", self.toggle_tables_toolbar)
        self.action_registry.set_handler("showGrid", self.toggle_grid)
        self.action_registry.set_handler("viewGray", lambda: self.set_view_color_mode("grayscale"))
        self.action_registry.set_handler("view_color", lambda: self.set_view_color_mode("color"))
        self.action_registry.set_handler(
            "view_grayscale", lambda: self.set_view_color_mode("grayscale")
        )
        self.action_registry.set_handler(
            "view_black_and_white", lambda: self.set_view_color_mode("bw")
        )

        # 5. Slideshow
        self.action_registry.set_handler("start_slideshow", self.start_slideshow)
        self.action_registry.set_handler("start_slideshow_current", self.start_slideshow_current)

        # 6. View mode switching
        self.action_registry.set_handler("viewNormal", lambda: self.set_view_mode("normal"))
        self.action_registry.set_handler("view_slideshow", self.start_slideshow)
        self.action_registry.set_handler("viewSorter", lambda: self.set_view_mode("sorter"))
        self.action_registry.set_handler("viewNotes", lambda: self.set_view_mode("notes"))
        self.action_registry.set_handler("viewNotesPage", lambda: self.set_view_mode("notes"))
        self.action_registry.set_handler("viewMaster", lambda: self.set_view_mode("master"))
        self.action_registry.set_handler(
            "view_handout_master", lambda: self.set_view_mode("handout_master")
        )
        self.action_registry.set_handler(
            "view_notes_master", lambda: self.set_view_mode("notes_master")
        )
        self.action_registry.set_handler("closeMaster", lambda: self.set_view_mode("normal"))
        for aid, label, tip, icon, handler, checkable in (
            (
                "transitionPreview",
                "预览",
                "预览应用于当前幻灯片的切换效果",
                "preview",
                self.preview_current_transition,
                False,
            ),
            (
                "transitionApplyAll",
                "全部应用",
                "将当前幻灯片的切换效果设置应用到全部幻灯片",
                "transition",
                self.apply_transition_to_all,
                False,
            ),
            (
                "transitionOnClick",
                "单击鼠标时",
                "单击鼠标时换片",
                "time",
                self.toggle_transition_on_click,
                True,
            ),
            (
                "transitionAutoAfter",
                "设置自动换片时间",
                "按指定时间间隔自动换片",
                "time",
                self.toggle_transition_auto_after,
                True,
            ),
            (
                "animEffectOptions",
                "效果选项",
                "更改当前动画效果的方向或选项",
                "animation",
                self.cycle_animation_effect_option,
                False,
            ),
            (
                "slideOrientation",
                "幻灯片方向",
                "在横向与纵向之间切换幻灯片方向",
                "orientation",
                self.toggle_slide_orientation,
                False,
            ),
            (
                "viewReading",
                "阅读视图",
                "以阅读视图模式全窗预览幻灯片",
                "read",
                lambda: self.set_view_mode("reading"),
                True,
            ),
            (
                "zoomFit",
                "适应窗口",
                "缩放幻灯片使其正好适应当前窗口大小",
                "autofit",
                self.fit_to_window,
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

        # 7. Drawing Tools & AutoShapes
        self.action_registry.set_handler(
            "drawLine", lambda: self.set_drawing_tool({"kind": "line", "geom": "line"})
        )
        self.action_registry.set_handler(
            "drawArrow", lambda: self.set_drawing_tool({"kind": "line", "geom": "rightArrow"})
        )
        self.action_registry.set_handler(
            "drawRect", lambda: self.set_drawing_tool({"kind": "shape", "geom": "rect"})
        )
        self.action_registry.set_handler(
            "drawOval", lambda: self.set_drawing_tool({"kind": "shape", "geom": "ellipse"})
        )
        self.action_registry.set_handler(
            "textBox", lambda: self.set_drawing_tool({"kind": "text", "geom": "rect"})
        )
        self.action_registry.set_handler("selectObjects", lambda: self.set_drawing_tool(None))
        self.action_registry.set_handler(
            "ashape_lines", lambda: self.set_drawing_tool({"kind": "line", "geom": "line"})
        )
        self.action_registry.set_handler(
            "ashape_line_arrow",
            lambda: self.set_drawing_tool(
                {
                    "kind": "line",
                    "geom": "line",
                    "tail": {"type": "triangle", "w": "med", "len": "med"},
                }
            ),
        )
        self.action_registry.set_handler(
            "ashape_line_double_arrow",
            lambda: self.set_drawing_tool(
                {
                    "kind": "line",
                    "geom": "line",
                    "head": {"type": "triangle", "w": "med", "len": "med"},
                    "tail": {"type": "triangle", "w": "med", "len": "med"},
                }
            ),
        )
        self.action_registry.set_handler(
            "ashape_conn_straight",
            lambda: self.set_drawing_tool({"kind": "line", "geom": "straightConnector1"}),
        )
        self.action_registry.set_handler(
            "ashape_connectors",
            lambda: self.set_drawing_tool({"kind": "line", "geom": "bentConnector2"}),
        )
        self.action_registry.set_handler(
            "ashape_conn_elbow",
            lambda: self.set_drawing_tool({"kind": "line", "geom": "bentConnector3"}),
        )
        self.action_registry.set_handler(
            "ashape_conn_curved",
            lambda: self.set_drawing_tool({"kind": "line", "geom": "curvedConnector3"}),
        )
        self.action_registry.set_handler(
            "ashape_basic", lambda: self.set_drawing_tool({"kind": "shape", "geom": "rect"})
        )
        for aid, geom in (
            ("ashape_basic_roundrect", "roundRect"),
            ("ashape_basic_oval", "ellipse"),
            ("ashape_basic_triangle", "triangle"),
            ("ashape_basic_diamond", "diamond"),
            ("ashape_basic_parallelogram", "parallelogram"),
            ("ashape_basic_trapezoid", "trapezoid"),
            ("ashape_arrow_left", "leftArrow"),
            ("ashape_arrow_up", "upArrow"),
            ("ashape_arrow_down", "downArrow"),
            ("ashape_arrow_leftright", "leftRightArrow"),
            ("ashape_flowchart", "flowChartProcess"),
            ("ashape_fc_decision", "flowChartDecision"),
            ("ashape_fc_terminator", "flowChartTerminator"),
            ("ashape_fc_data", "flowChartData"),
            ("ashape_stars", "star5"),
            ("ashape_star_4", "star4"),
            ("ashape_star_8", "star8"),
            ("ashape_callouts", "wedgeRectCallout"),
            ("ashape_callout_round", "wedgeRoundRectCallout"),
            ("ashape_callout_cloud", "cloudCallout"),
        ):
            self.action_registry.set_handler(
                aid, lambda g=geom: self.set_drawing_tool({"kind": "shape", "geom": g})
            )
        self.action_registry.set_handler(
            "ashape_arrows", lambda: self.set_drawing_tool({"kind": "line", "geom": "rightArrow"})
        )

        # 8. Shape z-order & Grouping
        self.action_registry.set_handler("bringFront", self._on_bring_to_front)
        self.action_registry.set_handler("sendBack", self._on_send_to_back)
        self.action_registry.set_handler("bringForward", self._on_bring_forward)
        self.action_registry.set_handler("sendBackward", self._on_send_backward)
        self.action_registry.set_handler("group", self._on_group_shapes)
        self.action_registry.set_handler("ungroup", self._on_ungroup_shapes)
        self.action_registry.set_handler("regroup", self._on_regroup_shapes)

        # 9. Shape Alignment & Distribution
        self.action_registry.set_handler("alignTop", lambda: self._align_shapes("T"))
        self.action_registry.set_handler("alignMiddle", lambda: self._align_shapes("M"))
        self.action_registry.set_handler("alignBottom", lambda: self._align_shapes("B"))
        self.action_registry.set_handler("distributeH", lambda: self._distribute_shapes("h"))
        self.action_registry.set_handler("distributeV", lambda: self._distribute_shapes("v"))

        # 10. SmartArt / IntelliArt Diagram
        self.action_registry.set_handler(
            "diagramAddShape", lambda: self._on_diagram_add_shape("after")
        )
        self.action_registry.set_handler(
            "diagramAddAfter", lambda: self._on_diagram_add_shape("after")
        )
        self.action_registry.set_handler(
            "diagramAddBefore", lambda: self._on_diagram_add_shape("before")
        )
        self.action_registry.set_handler(
            "diagramAddAbove", lambda: self._on_diagram_add_shape("above")
        )
        self.action_registry.set_handler(
            "diagramAddBelow", lambda: self._on_diagram_add_shape("below")
        )
        self.action_registry.set_handler("diagramPromote", self._on_diagram_promote)
        self.action_registry.set_handler("diagramDemote", self._on_diagram_demote)
        self.action_registry.set_handler("diagramMoveUp", lambda: self._on_diagram_move("up"))
        self.action_registry.set_handler("diagramMoveDown", lambda: self._on_diagram_move("down"))
        self.action_registry.set_handler("diagramReset", self._on_diagram_reset)
        self.action_registry.set_handler("diagramToShapes", self._on_diagram_to_shapes)
        self.action_registry.set_handler("diagramTextPane", self.show_smartart_pane)

        # 11. Tables and Borders Toolbar
        self.action_registry.set_handler("tbl_insert_table", self.insert_table)

        # 12. Picture Toolbar
        self.action_registry.set_handler("pic_insert", self.insert_picture_from_file)
        self.action_registry.set_handler("insert_picture", self.insert_picture_from_file)
        self.action_registry.set_handler("draw_insertPicture", self.insert_picture_from_file)
        self.action_registry.set_handler("rotateLeft", self.rotate_selected_left)
        self.action_registry.set_handler("picCrop", self.toggle_picture_crop)
        self.action_registry.set_handler("picReset", self.reset_picture)
        self.action_registry.set_handler(
            "picMoreContrast", lambda: self.adjust_picture_contrast(0.1)
        )
        self.action_registry.set_handler(
            "picLessContrast", lambda: self.adjust_picture_contrast(-0.1)
        )
        self.action_registry.set_handler(
            "picMoreBright", lambda: self.adjust_picture_brightness(0.1)
        )
        self.action_registry.set_handler(
            "picLessBright", lambda: self.adjust_picture_brightness(-0.1)
        )
        self.action_registry.set_handler(
            "pic_color_auto", lambda: self.set_picture_color_mode("auto")
        )
        self.action_registry.set_handler(
            "pic_color_gray", lambda: self.set_picture_color_mode("gray")
        )
        self.action_registry.set_handler("pic_color_bw", lambda: self.set_picture_color_mode("bw"))
        self.action_registry.set_handler(
            "pic_color_washout", lambda: self.set_picture_color_mode("washout")
        )

        # 13. WordArt Toolbar
        self.action_registry.set_handler("insertWordArt", self.open_wordart_gallery)
        self.action_registry.set_handler("draw_insertWordArt", self.open_wordart_gallery)
        self.action_registry.set_handler("wa_insert", self.open_wordart_gallery)
        self.action_registry.set_handler("wordartGallery", self.open_wordart_gallery)
        self.action_registry.set_handler("wordartEdit", self.edit_selected_wordart)
        self.action_registry.set_handler("waSameHeight", self.toggle_wordart_same_height)
        self.action_registry.set_handler("waVertical", self.toggle_wordart_vertical)
        self.action_registry.set_handler("wa_shape_plain", lambda: self.set_wordart_shape("plain"))
        self.action_registry.set_handler("wa_shape_wave", lambda: self.set_wordart_shape("wave"))
        self.action_registry.set_handler("wa_align_left", lambda: self.set_wordart_align("left"))
        self.action_registry.set_handler(
            "wa_align_center", lambda: self.set_wordart_align("center")
        )
        self.action_registry.set_handler("wa_align_right", lambda: self.set_wordart_align("right"))

        # 14. Slide Sorter Toolbar
        self.action_registry.set_handler("hideSlide", self.toggle_hide_slide)
        self.action_registry.set_handler("rehearse", self.start_rehearse)
        self.action_registry.set_handler("sorter_newSlide", self.add_new_slide)

        # 15. Master View Toolbar

        # 16. Outlining Toolbar
        self.action_registry.set_handler("outline_promote", self.promote_indent)
        self.action_registry.set_handler("outline_demote", self.demote_indent)

        # 17. Background Formatting
        self.action_registry.set_handler("background", self.open_background_dialog)
        self.action_registry.set_handler("format_background", self.open_background_dialog)

    def open_background_dialog(self) -> None:
        """Open the slide background formatting dialog."""
        from atboffice.modules.presentation.dialogs.background_dlg import BackgroundDialog

        if not self.presentation or not self.presentation.slides:
            return
        ws = getattr(self.presentation_view, "workspace", None)
        curr_slide = getattr(ws, "current_slide", None) or self.presentation.slides[0]
        dlg = BackgroundDialog(curr_slide, self.presentation, self)
        dlg.backgroundApplied.connect(self._on_background_applied)
        dlg.exec()

    def _on_background_applied(self, fill: Any, apply_to_all: bool) -> None:
        """Handle background dialog application."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            if hasattr(ws, "scene") and ws.scene is not None:
                ws.scene.update()
            if hasattr(ws, "refresh_thumbnails"):
                ws.refresh_thumbnails()
        self.set_modified(True)

    def set_drawing_tool(self, tool: dict[str, Any] | None) -> None:
        """Activate drawing tool on canvas and update drawing toolbar check states."""
        ws = self.presentation_view.workspace
        if hasattr(ws, "canvas_view") and ws.canvas_view is not None:
            ws.canvas_view.set_drawing_tool(tool)
        self._update_drawing_tool_actions(tool)

    def _update_drawing_tool_actions(self, active_tool: dict[str, Any] | None = None) -> None:
        """Update toggle check states for drawing tool actions."""
        kind = active_tool.get("kind") if active_tool else None
        geom = active_tool.get("geom") if active_tool else None

        tools_map = {
            "drawLine": kind == "line" and geom == "line",
            "drawArrow": kind == "line" and geom in ("rightArrow", "arrow"),
            "drawRect": kind == "shape" and geom == "rect",
            "drawOval": kind == "shape" and geom in ("ellipse", "oval"),
            "textBox": kind == "text",
            "selectObjects": active_tool is None,
        }

        for aid, is_active in tools_map.items():
            act = self.action_registry.get_action(aid)
            if act and act.isCheckable():
                act.blockSignals(True)
                act.setChecked(is_active)
                act.blockSignals(False)

    def _on_shape_created(self, shape: Any) -> None:
        """Mark presentation dirty and refresh contextual toolbars when a new shape is created."""
        self.set_modified(True)
        self._on_scene_selection_changed()

    def _on_bring_to_front(self) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.bring_to_front()
            self.set_modified(True)

    def _on_send_to_back(self) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.send_to_back()
            self.set_modified(True)

    def _on_bring_forward(self) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.bring_forward()
            self.set_modified(True)

    def _on_send_backward(self) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.send_backward()
            self.set_modified(True)

    def _on_group_shapes(self) -> None:
        ws = self.presentation_view.workspace
        if hasattr(ws, "scene") and ws.scene is not None:
            new_grp = ws.scene.group_selected()
            if new_grp:
                self.set_modified(True)
                self._sync_toolbar_states()

    def _on_ungroup_shapes(self) -> None:
        ws = self.presentation_view.workspace
        if hasattr(ws, "scene") and ws.scene is not None:
            ungrouped_items = ws.scene.ungroup_selected()
            self._last_ungrouped_ids = [
                item.model.id for item in ungrouped_items if hasattr(item, "model") and item.model
            ]
            self.set_modified(True)
            self._sync_toolbar_states()

    def _on_regroup_shapes(self) -> None:
        ws = self.presentation_view.workspace
        if (
            hasattr(ws, "scene")
            and ws.scene is not None
            and getattr(self, "_last_ungrouped_ids", None)
        ):
            ws.scene.clearSelection()
            for sid in self._last_ungrouped_ids:
                item = ws.scene.get_shape_item(sid)
                if item:
                    item.setSelected(True)
            self._on_group_shapes()

    def _selected_shape_items(self) -> list[Any]:
        """Shape items selected on the slide canvas (empty when there is no canvas)."""
        ws = getattr(self.presentation_view, "workspace", None)
        scene = getattr(ws, "scene", None)
        if scene is None:
            return []
        return [it for it in scene.selectedItems() if getattr(it, "model", None) is not None]

    def _align_shapes(self, mode: str) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.align_shapes(mode)
            self.set_modified(True)

    def _distribute_shapes(self, axis: str) -> None:
        ws = self.presentation_view.workspace
        if self._selected_shape_items():
            ws.scene.distribute_shapes(axis)
            self.set_modified(True)

    def _get_active_diagram_shape(self) -> Any | None:
        ws = self.presentation_view.workspace
        if not hasattr(ws, "scene") or ws.scene is None:
            return None
        for item in ws.scene.selectedItems():
            shape = getattr(item, "model", None)
            if shape and (getattr(shape, "is_diagram", False) or getattr(shape, "sa", None)):
                return shape
            parent = item.parentItem() if hasattr(item, "parentItem") else None
            p_shape = getattr(parent, "model", None) if parent else None
            if p_shape and (getattr(p_shape, "is_diagram", False) or getattr(p_shape, "sa", None)):
                return p_shape
        return None

    def _target_diagram_node_id(self, diag: Any, flat_tree: list[Any]) -> str:
        """Return currently selected SmartArt node ID from task pane, else last node."""
        pane = getattr(self, "smartart_pane", None)
        if (
            pane is not None
            and getattr(pane, "current_shape", None) is diag
            and getattr(pane, "active_item_id", None)
        ):
            tid = str(pane.active_item_id)
            if any(entry["item"].id == tid for entry in flat_tree):
                return tid
        return flat_tree[-1]["item"].id if flat_tree else ""

    def _finish_diagram_mutation(self, diag: Any, items: list[Any], select: bool = True) -> None:
        from atboffice.modules.presentation.smartart.engine import relayout

        diag.sa["items"] = [it.to_dict() if hasattr(it, "to_dict") else it for it in items]
        relayout(diag)
        ws = self.presentation_view.workspace
        if hasattr(ws, "scene") and ws.scene and hasattr(ws, "current_slide"):
            ws.scene.load_slide(ws.current_slide)
            if select and hasattr(diag, "id") and hasattr(ws.scene, "get_shape_item"):
                item = ws.scene.get_shape_item(diag.id)
                if item:
                    item.setSelected(True)
            if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                ws._refresh_current_thumbnail()
            ws.content_edited.emit("smartart")
        pane = getattr(self, "smartart_pane", None)
        if pane is not None and getattr(pane, "current_shape", None) is diag:
            pane.set_diagram(diag)
        self.set_modified(True)

    def _on_diagram_add_shape(self, pos: str = "after") -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        from atboffice.modules.presentation.smartart.engine import SmartArtEngine
        from atboffice.modules.presentation.smartart.item import SmartArtItem, outline

        eng = SmartArtEngine()
        raw_items = diag.sa.get("items", [])
        items = [SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in raw_items]
        flat_tree = outline(items)
        target_id = self._target_diagram_node_id(diag, flat_tree)

        if pos == "after":
            eng.add_after(items, target_id, safe_tr("新项目"))
        elif pos == "before":
            eng.add_before(items, target_id, safe_tr("新项目"))
        elif pos == "above":
            eng.add_above(items, target_id, safe_tr("新项目"))
        elif pos == "below":
            eng.add_below(items, target_id, safe_tr("新项目"))

        self._finish_diagram_mutation(diag, items)

    def _on_diagram_promote(self) -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        from atboffice.modules.presentation.smartart.engine import SmartArtEngine
        from atboffice.modules.presentation.smartart.item import SmartArtItem, outline

        eng = SmartArtEngine()
        raw_items = diag.sa.get("items", [])
        items = [SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in raw_items]
        flat_tree = outline(items)
        if not flat_tree:
            return
        target_id = self._target_diagram_node_id(diag, flat_tree)
        if eng.promote(items, target_id):
            self._finish_diagram_mutation(diag, items)

    def _on_diagram_demote(self) -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        from atboffice.modules.presentation.smartart.engine import SmartArtEngine
        from atboffice.modules.presentation.smartart.item import SmartArtItem, outline

        eng = SmartArtEngine()
        raw_items = diag.sa.get("items", [])
        items = [SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in raw_items]
        flat_tree = outline(items)
        if not flat_tree:
            return
        target_id = self._target_diagram_node_id(diag, flat_tree)
        if eng.demote(items, target_id):
            self._finish_diagram_mutation(diag, items)

    def _on_diagram_move(self, direction: str = "up") -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        from atboffice.modules.presentation.smartart.engine import SmartArtEngine
        from atboffice.modules.presentation.smartart.item import SmartArtItem, outline

        eng = SmartArtEngine()
        raw_items = diag.sa.get("items", [])
        items = [SmartArtItem.from_dict(it) if isinstance(it, dict) else it for it in raw_items]
        flat_tree = outline(items)
        if not flat_tree:
            return
        target_id = self._target_diagram_node_id(diag, flat_tree)
        if direction == "up":
            changed = eng.move_up(items, target_id)
        else:
            changed = eng.move_down(items, target_id)
        if changed:
            self._finish_diagram_mutation(diag, items, select=False)

    def _on_diagram_to_shapes(self) -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        diag.sa = None
        diag.name = safe_tr("已解散关系图")
        ws = self.presentation_view.workspace
        if hasattr(ws, "scene") and ws.scene and hasattr(ws, "current_slide"):
            ws.scene.load_slide(ws.current_slide)
        self.set_modified(True)

    def _on_diagram_reset(self) -> None:
        diag = self._get_active_diagram_shape()
        if not diag or not diag.sa:
            return
        from atboffice.modules.presentation.smartart.engine import relayout
        from atboffice.modules.presentation.smartart.palettes import DEFAULT_COLORS, DEFAULT_STYLE

        diag.sa["colors"] = DEFAULT_COLORS
        diag.sa["style"] = DEFAULT_STYLE
        relayout(diag)
        ws = self.presentation_view.workspace
        if hasattr(ws, "scene") and ws.scene and hasattr(ws, "current_slide"):
            ws.scene.load_slide(ws.current_slide)
        self.set_modified(True)

    @staticmethod
    def _selected_table_bodies(item: Any) -> list[Any]:
        """Return TextBody objects for selected cells in a table item (or whole table)."""
        shape = getattr(item, "model", None)
        tbl = getattr(shape, "tbl", None) if shape is not None else None
        if not isinstance(tbl, dict):
            return []
        from atboffice.modules.presentation.tools import table_ops

        table_ops.normalize(tbl)
        n_rows, n_cols = table_ops.dims(tbl)
        if not n_rows or not n_cols:
            return []
        rect = getattr(item, "table_sel", None) or (0, 0, n_rows - 1, n_cols - 1)
        rect = table_ops.expand_to_merges(tbl, rect)
        bodies: list[Any] = []
        for r, c in table_ops._origins(tbl, rect):
            cl = table_ops.cell(tbl, r, c)
            bodies.append(table_ops.ensure_tx(cl))
        return bodies

    @staticmethod
    def _ensure_body_run(body: Any) -> None:
        from atboffice.modules.presentation.models.text import Paragraph, TextRun

        if not getattr(body, "paragraphs", None):
            body.paragraphs = [Paragraph(runs=[TextRun(text="")])]
        elif not body.paragraphs[0].runs:
            body.paragraphs[0].runs = [TextRun(text="")]

    @staticmethod
    def _any_run_has(bodies: list[Any], attr: str) -> bool:
        """Whether text in ``bodies`` has ``attr``; empty runs count only when there is no text."""
        runs = [r for b in bodies for p in b.paragraphs for r in p.runs]
        return any(getattr(r, attr) for r in ([r for r in runs if r.text] or runs))

    def _selected_text_bodies(self, item: Any) -> list[Any]:
        """Return target TextBody list for either a regular shape or a selected table."""
        shape = getattr(item, "model", None)
        if shape is None:
            return []
        if getattr(shape, "tbl", None):
            return self._selected_table_bodies(item)
        if getattr(shape, "text", None) is not None:
            return [shape.text]
        return []

    def _finish_text_format(self, touched: bool) -> None:
        if touched:
            ws = getattr(self.presentation_view, "workspace", None)
            if ws and ws.scene:
                ws.scene.contentEdited.emit()
                if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                    ws._refresh_current_thumbnail()
        self.set_modified(True)
        self._sync_toolbar_states()

    def _toggle_bold(self) -> None:
        """Toggle bold formatting for active selection, table cells, or text editor."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_bold()
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    curr = self._any_run_has(bodies, "bold")
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.bold = not curr
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _toggle_italic(self) -> None:
        """Toggle italic formatting for active selection, table cells, or text editor."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_italic()
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    curr = self._any_run_has(bodies, "italic")
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.italic = not curr
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _toggle_underline(self) -> None:
        """Toggle underline formatting for active selection, table cells, or text editor."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_underline()
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    curr = self._any_run_has(bodies, "underline")
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.underline = not curr
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _toggle_shadow(self) -> None:
        """Toggle text shadow for active selection or table cells."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.toggle_text_shadow()
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    curr = any(
                        getattr(r, "shadow", False)
                        for b in bodies
                        for p in b.paragraphs
                        for r in p.runs
                    )
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.shadow = not curr
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _toggle_strikethrough(self) -> None:
        """Toggle strikethrough formatting for active selection or table cells."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    cursor = item._text_editor.textCursor()
                    fmt = cursor.charFormat()
                    f = fmt.font()
                    f.setStrikeOut(not f.strikeOut())
                    fmt.setFont(f)
                    cursor.mergeCharFormat(fmt)
                    item._text_editor.setTextCursor(cursor)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    curr = any(
                        getattr(r, "strike", False)
                        for b in bodies
                        for p in b.paragraphs
                        for r in p.runs
                    )
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.strike = not curr
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _change_text_case(self) -> None:
        """Transform text casing (UPPER, lower, Title, Sentence) on selected shapes."""
        from PySide6.QtWidgets import QInputDialog

        choices = ["全部大写", "全部小写", "每个单词首字母大写", "句首字母大写"]
        choice, ok = QInputDialog.getItem(
            self, safe_tr("更改大小写"), safe_tr("选择大小写模式:"), choices, 0, False
        )
        if not ok or not choice:
            return

        def transform(s: str) -> str:
            if choice == "全部大写":
                return s.upper()
            if choice == "全部小写":
                return s.lower()
            if choice == "每个单词首字母大写":
                return s.title()
            return s[:1].upper() + s[1:].lower() if s else s

        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        for p in b.paragraphs:
                            for r in p.runs:
                                if r.text:
                                    r.text = transform(r.text)
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _clear_text_formats(self) -> None:
        """Reset direct run formatting on selected text shapes."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.bold = False
                                r.italic = False
                                r.underline = False
                                r.strike = False
                                r.shadow = False
                                r.baseline = 0
                                r.color = None
                                r.size = None
                                r.font = None
                                r.font_ea = None
                                r.cap = None
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _change_line_spacing(self) -> None:
        """Apply line spacing multiplier preset to selected text paragraphs."""
        from PySide6.QtWidgets import QInputDialog

        presets = ["1.0", "1.15", "1.5", "2.0", "2.5", "3.0"]
        choice, ok = QInputDialog.getItem(
            self, safe_tr("行距"), safe_tr("行距倍数:"), presets, 0, True
        )
        if not ok or not choice:
            return
        try:
            factor = max(0.5, min(10.0, float(choice.strip())))
        except ValueError:
            return
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        for p in b.paragraphs:
                            p.props["lnSpc"] = {"pct": round(factor * 100.0, 1)}
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _toggle_text_direction(self) -> None:
        """Toggle text direction between horizontal and vertical on selected text shapes."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        b.vert = None if b.vert == "vert" else "vert"
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def reset_current_slide(self) -> None:
        """Reapply the active slide's layout template."""
        ws = getattr(self.presentation_view, "workspace", None)
        slide = getattr(ws, "current_slide", None) if ws is not None else None
        if slide is None:
            return
        self._on_reapply_master_layout(slide.layout or "titleContent")

    def step_font_size(self, direction: int) -> None:
        """Step font size up (+1) or down (-1)."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.step_font_size(direction)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    delta = 2.0 if direction > 0 else -2.0
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                sz = (r.size or 18.0) + delta
                                r.size = max(4.0, min(144.0, sz))
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def toggle_numbering(self) -> None:
        """Toggle numbering on active text, table cells, or selected shapes."""
        from atboffice.modules.presentation.views.text_editor import PROP_BULLET_TYPE

        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    ed = item._text_editor
                    cur = ed.textCursor().blockFormat().property(PROP_BULLET_TYPE)
                    ed.set_bullet_type("none" if cur in ("num", "auto") else "num")
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    paras = [p for b in bodies for p in b.paragraphs]
                    all_num = bool(paras) and all(
                        isinstance(p.props.get("bu"), dict)
                        and p.props["bu"].get("t") in ("num", "auto")
                        for p in paras
                    )
                    for p in paras:
                        p.props["bu"] = {"t": "none"} if all_num else {"t": "num"}
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def toggle_bullets(self) -> None:
        """Toggle bullets on active text, table cells, or selected shapes."""
        from atboffice.modules.presentation.views.text_editor import PROP_BULLET_TYPE

        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    ed = item._text_editor
                    cur = ed.textCursor().blockFormat().property(PROP_BULLET_TYPE)
                    ed.set_bullet_type("none" if cur == "char" else "char")
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    paras = [p for b in bodies for p in b.paragraphs]
                    all_char = bool(paras) and all(
                        isinstance(p.props.get("bu"), dict) and p.props["bu"].get("t") == "char"
                        for p in paras
                    )
                    for p in paras:
                        p.props["bu"] = {"t": "none"} if all_char else {"t": "char", "ch": "•"}
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _apply_default_font(self, family: str) -> None:
        """Tools > Options default font: body text of a new deck uses it.

        Body placeholders take the design's minor (body) theme font, so a new deck's
        designs get that face; titles keep the design's heading font.
        """
        if not family:
            return
        pres = self.presentation_view.presentation
        for design in pres.designs.values():
            design.fonts["minor"] = family
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and ws.current_slide is not None:
            ws.scene.load_slide(ws.current_slide)

    def promote_indent(self) -> None:
        """Promote text outline level / decrease indent."""
        self._change_outline_level(-1)

    def demote_indent(self) -> None:
        """Demote text outline level / increase indent."""
        self._change_outline_level(1)

    def _change_outline_level(self, delta: int) -> None:
        """Promote (-1) or demote (+1) the edited paragraphs, or every paragraph of the
        selected text shapes. Only a real change marks the document modified."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is None:
            return
        outline_ed = getattr(ws, "outline_editor", None)
        if outline_ed is not None and outline_ed.editor.hasFocus():
            if outline_ed.promote_demote_current(delta):
                self.set_modified(True)
            return
        if not ws.scene:
            return
        touched = False
        for item in ws.scene.selectedItems():
            editor = getattr(item, "_text_editor", None)
            if getattr(item, "is_editing_text", False) and editor is not None:
                before = editor.to_text_body()
                editor.indent(delta)
                touched = touched or editor.to_text_body() != before
                continue
            for body in self._selected_text_bodies(item):
                changed = False
                for para in body.paragraphs:
                    new_level = max(0, min(8, para.level + delta))
                    if new_level != para.level:
                        para.level = new_level
                        # Explicit indents belong to the old level; the new level's apply.
                        para.props.pop("marL", None)
                        para.props.pop("indent", None)
                        changed = True
                if changed:
                    item.update()
                    touched = True
        if touched:
            self._finish_text_format(True)

    def set_paragraph_align(self, align_str: str) -> None:
        """Set paragraph alignment on active text or selected table cells."""
        code_map = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}
        code = code_map.get(align_str, align_str)
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_alignment(code)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        for p in b.paragraphs:
                            p.props["algn"] = code
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _has_text_or_table_target(self, items: list[Any]) -> bool:
        return bool(items) and (
            getattr(items[0], "is_editing_text", False)
            or (
                len(items) == 1
                and getattr(items[0], "model", None) is not None
                and (
                    getattr(items[0].model, "text", None) is not None
                    or getattr(items[0].model, "tbl", None) is not None
                )
            )
        )

    def _handle_align_left(self) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and ws.scene and self._has_text_or_table_target(ws.scene.selectedItems()):
            self.set_paragraph_align("left")
            return
        self._align_shapes("L")

    def _handle_align_center(self) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and ws.scene and self._has_text_or_table_target(ws.scene.selectedItems()):
            self.set_paragraph_align("center")
            return
        self._align_shapes("C")

    def _handle_align_right(self) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and ws.scene and self._has_text_or_table_target(ws.scene.selectedItems()):
            self.set_paragraph_align("right")
            return
        self._align_shapes("R")

    def _handle_align_justify(self) -> None:
        self.set_paragraph_align("justify")

    def show_status_message(self, message: str, timeout: int | None = None) -> None:
        """Show temporary message on the status bar."""
        if timeout is None:
            from atboffice.core.settings import get_app_settings

            timeout = get_app_settings().get_status_bar_timeout()
        sb = self.statusBar()
        if sb:
            sb.showMessage(message, timeout)

    def insert_table(self, rows: int | None = None, cols: int | None = None) -> None:
        """Insert > Table: a new table on the active slide.

        Without ``rows``/``cols`` the Insert Table dialog asks for them first.
        """
        from atboffice.modules.presentation.models.shape import Shape
        from atboffice.modules.presentation.tools import placement, table_ops

        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.current_slide:
            return
        if rows is None or cols is None:
            from atboffice.modules.presentation.dialogs.insert_table_dialog import (
                LecternInsertTableDialog,
            )

            dlg = LecternInsertTableDialog(parent=self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            cols, rows = dlg.dimensions()
        slide = ws.current_slide
        from atboffice.modules.presentation.tools.pictures import unique_shape_id

        pres = getattr(self.presentation_view, "presentation", None)
        tid = unique_shape_id(slide, "tbl")
        x, y, w, h = placement.table_box(pres, slide, rows)
        tbl_shape = Shape(
            id=tid,
            type="table",
            name=f"Table {tid}",
            x=x,
            y=y,
            w=w,
            h=h,
            tbl=table_ops.new_table(rows, cols, w, h, pres.get_design_for_slide(slide)),
        )
        slide.shapes.append(tbl_shape)
        ws.scene.load_slide(slide)
        item = ws.scene.get_shape_item(tid)
        if item:
            ws.scene.clearSelection()
            item.setSelected(True)
        if ws.view_mode != "master" and hasattr(ws, "_refresh_current_thumbnail"):
            ws._refresh_current_thumbnail()
        ws.content_edited.emit("table")
        self.set_modified(True)
        self.show_status_message(safe_tr("已插入表格"))

    def insert_chart(self, edit_data: bool = True) -> None:
        """Insert > Chart: a sample column chart, then its datasheet (PowerPoint 2003)."""
        from atboffice.modules.presentation.chart.model import ChartData
        from atboffice.modules.presentation.models.shape import Shape
        from atboffice.modules.presentation.tools.pictures import unique_shape_id

        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.current_slide:
            return
        slide = ws.current_slide
        pres = self.presentation_view.presentation
        cid = unique_shape_id(slide, "chart")
        w, h = pres.w * 0.6, pres.h * 0.6
        chart_shape = Shape(
            id=cid,
            type="chart",
            name=f"Chart {cid.split('_')[-1]}",
            x=(pres.w - w) / 2.0,
            y=(pres.h - h) / 2.0,
            w=w,
            h=h,
            chart=ChartData.create_sample("col").to_dict(),
        )
        self.add_shape(chart_shape, message=safe_tr("已插入图表"))
        if edit_data:
            self.edit_chart_data(chart_shape)

    def edit_chart_data(self, chart_shape: Any) -> bool:
        """Open the Datasheet for ``chart_shape``; returns True when data changed."""
        from atboffice.modules.presentation.chart.model import ChartData
        from atboffice.modules.presentation.dialogs.datasheet_dialog import DatasheetDialog

        data = (
            chart_shape.chart
            if isinstance(chart_shape.chart, ChartData)
            else ChartData.from_dict(chart_shape.chart)
        )
        dlg = DatasheetDialog(chart=data, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        new_data = dlg.get_chart_data()
        slide_index = self._slide_index_holding(chart_shape)
        if slide_index is not None:
            result = self.run_command(
                "lectern.chart.update_data",
                {"slide": slide_index, "shape_id": chart_shape.id, "chart": new_data.to_dict()},
                refresh=False,
            )
            if result is None or not result.ok:
                return False
        else:
            chart_shape.chart = new_data.to_dict()
        ws = self.presentation_view.workspace
        item = ws.scene.get_shape_item(chart_shape.id) if ws and ws.scene else None
        if item is not None:
            if hasattr(item, "set_chart_data"):
                item.set_chart_data(new_data)
            else:
                item.update()
        if ws is not None:
            if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                ws._refresh_current_thumbnail()
            ws.content_edited.emit("chart")
        self.set_modified(True)
        return True

    def _insert_media_from_file(self, media_kind: str, path: str | Path | None = None) -> Any:
        import uuid

        from PySide6.QtWidgets import QFileDialog

        from atboffice.modules.presentation.models.media_item import MediaItem
        from atboffice.modules.presentation.models.shape import Shape
        from atboffice.modules.presentation.tools.pictures import unique_shape_id

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if not ws or not ws.current_slide or pres is None:
            return None
        is_audio = media_kind == "audio"
        if path is None:
            title = safe_tr("插入音频") if is_audio else safe_tr("插入视频")
            flt = (
                safe_tr("音频文件") + " (*.mp3 *.wav *.m4a *.ogg *.flac)"
                if is_audio
                else safe_tr("视频文件") + " (*.mp4 *.mov *.avi *.wmv *.mkv)"
            )
            chosen, _ = QFileDialog.getOpenFileName(
                self, title, "", flt + ";;" + safe_tr("所有文件") + " (*)"
            )
            if not chosen:
                return None
            path = chosen
        p = Path(path)
        try:
            data = p.read_bytes()
        except OSError as exc:
            QMessageBox.warning(
                self,
                safe_tr("插入媒体"),
                safe_tr("无法读取媒体文件“{0}”：{1}").format(p.name, exc.strerror or str(exc)),
            )
            return None
        ext = p.suffix.lstrip(".").lower() or ("mp3" if is_audio else "mp4")
        media_key = f"ppt/media/media_{uuid.uuid4().hex[:8]}.{ext}"
        pres.props.setdefault("_media_map", {})[media_key] = data
        w, h = (96.0, 96.0) if is_audio else (360.0, 220.0)
        x = (float(pres.w or 960.0) - w) / 2.0
        y = (float(pres.h or 540.0) - h) / 2.0
        mi = MediaItem(
            media_type="audio" if is_audio else "video",
            media_path=media_key,
            media_bytes=data,
            original_element="audioFile" if is_audio else "videoFile",
        )
        sid = unique_shape_id(ws.current_slide, "med")
        sh = Shape(
            id=sid,
            type="image",
            geom="rect",
            name=p.name,
            x=round(x, 2),
            y=round(y, 2),
            w=w,
            h=h,
            media=media_key,
            media_item=mi,
        )
        added = self.add_shape(
            sh, message=safe_tr("已插入音频") if is_audio else safe_tr("已插入视频")
        )
        if added is not None:
            ws.content_edited.emit("media")
        return added

    def insert_audio_from_file(self, path: str | Path | None = None) -> Any:
        """Insert an embedded audio clip onto the current slide."""
        return self._insert_media_from_file("audio", path)

    def insert_video_from_file(self, path: str | Path | None = None) -> Any:
        """Insert an embedded video clip onto the current slide."""
        return self._insert_media_from_file("video", path)

    def add_shape(self, shape: Any, message: str = "") -> Any:
        """Add ``shape`` to the slide being edited, select it and mark the document dirty.

        Used by Insert commands and the shared WordArt / Clip Art insertion helpers.
        """
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is None:
            return None
        slide = (
            ws.master_slide
            if ws.view_mode == "master" and ws.master_slide
            else (ws.current_slide if ws.presentation.slides else None)
        )
        if slide is None:
            return None
        slide.shapes.append(shape)
        ws.scene.load_slide(slide)
        item = ws.scene.get_shape_item(shape.id)
        if item is not None:
            ws.scene.clearSelection()
            item.setSelected(True)
        if ws.view_mode != "master" and hasattr(ws, "_refresh_current_thumbnail"):
            ws._refresh_current_thumbnail()
        self.set_modified(True)
        if message:
            self.show_status_message(message)
        return item

    def toggle_tables_toolbar(self) -> None:
        """Toggle visibility of the tables toolbar."""
        tb = self.toolbars.get("tables")
        if tb:
            self.set_toolbar_mode("tables", not tb.isVisible())

    def set_view_color_mode(self, mode: str) -> None:
        """Set presentation viewport color mode ('color', 'grayscale', 'bw')."""
        self._color_mode = mode if mode in ("color", "grayscale", "bw") else "color"
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and hasattr(ws, "set_view_color_mode"):
            ws.set_view_color_mode(self._color_mode)
        aid = {"color": "view_color", "grayscale": "view_grayscale", "bw": "view_black_and_white"}
        self.show_status_message(
            safe_tr("切换颜色模式: {0}", self._command_name(aid[self._color_mode]))
        )

    def _command_name(self, aid: str, fallback: str = "") -> str:
        """Translated menu name of command ``aid`` without its accelerator, for messages."""
        from atboffice.core.i18n import clean_amp, clean_asian_mnemonic

        act = self.action_registry.get_action(aid)
        text = act.text() if act is not None else ""
        name = clean_amp(clean_asian_mnemonic(text)).strip().rstrip(".…").strip()
        return name or fallback

    def toggle_grid(self) -> None:
        """Toggle slide alignment grid."""
        act = self.action_registry.get_action("showGrid")
        ws = getattr(self.presentation_view, "workspace", None)
        show = not bool(getattr(ws, "show_grid", False))
        if ws is not None and hasattr(ws, "set_grid_visible"):
            ws.set_grid_visible(show)
        if act is not None and act.isCheckable():
            act.setChecked(show)
        self.show_status_message(safe_tr("显示网格与参考线" if show else "隐藏网格与参考线"))

    def _get_active_picture_shape(self) -> Any | None:
        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.scene:
            return None
        for item in ws.scene.selectedItems():
            shape = getattr(item, "model", None)
            if shape and (shape.type in ("image", "picture") or getattr(shape, "media_item", None)):
                return shape
        return None

    def insert_picture_from_file(self, path: str | Path | None = None) -> Any:
        """Insert > Picture > From File: prompt for an image and embed its bytes."""
        from PySide6.QtWidgets import QFileDialog

        from atboffice.modules.presentation.tools.pictures import (
            IMAGE_EXTENSIONS,
            picture_shape_from_file,
        )

        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.current_slide:
            return None
        if path is None:
            patterns = " ".join(f"*.{ext}" for ext in IMAGE_EXTENSIONS)
            chosen, _ = QFileDialog.getOpenFileName(
                self,
                safe_tr("插入图片"),
                "",
                safe_tr("所有图片") + f" ({patterns});;" + safe_tr("所有文件") + " (*)",
            )
            if not chosen:
                return None
            path = chosen
        try:
            shape = picture_shape_from_file(
                self.presentation_view.presentation, ws.current_slide, path
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                safe_tr("插入图片"),
                safe_tr("无法插入图片“{0}”：{1}").format(
                    Path(path).name,
                    safe_tr("文件不是可识别的图片格式")
                    if isinstance(exc, ValueError)
                    else exc.strerror or str(exc),
                ),
            )
            return None
        return self.add_shape(shape, message=safe_tr("已插入图片"))

    def compat_model_losses(self) -> list[Any]:
        return list(getattr(self.presentation, "losses", None) or [])

    def render_thumbnail(self, width: int = 240) -> Any:
        """Slide 1 with its design background."""
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QPainter

        from atboffice.modules.presentation.printing import paint_slide

        pres = self.presentation_view.presentation
        if not pres.slides:
            return None
        height = max(1, int(width * float(pres.h or 540.0) / float(pres.w or 960.0)))
        img = QImage(width, height, QImage.Format.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        paint_slide(painter, pres.slides[0], pres, QRectF(0, 0, width, height))
        painter.end()
        return img

    def insert_image_bytes(self, data: bytes, ext: str = "png", name: str = "") -> bool:
        """Picture adapter used by Clip Art (and Paste of images)."""
        from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes

        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.presentation.slides:
            return False
        try:
            shape = picture_shape_from_bytes(
                self.presentation_view.presentation, ws.current_slide, data, ext=ext, name=name
            )
        except ValueError:
            return False
        return self.add_shape(shape, message=safe_tr("已插入图片")) is not None

    def insert_wordart(self, png: bytes, spec: dict[str, Any]) -> bool:
        """Insert rendered WordArt and keep its spec so toolbar changes re-render it."""
        from atboffice.modules.common.wordart_gallery import wordart_box
        from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes

        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.presentation.slides:
            return False
        pres = self.presentation_view.presentation
        w, h = wordart_box(spec)
        w, h = min(w + 12.0, pres.w * 0.9), min(h + 12.0, pres.h * 0.9)
        box = ((pres.w - w) / 2.0, (pres.h - h) / 2.0, w, h)
        shape = picture_shape_from_bytes(
            pres, ws.current_slide, png, ext="png", name=f"WordArt: {spec['text'][:20]}", box=box
        )
        shape.wordart = spec
        return self.add_shape(shape, message=safe_tr("已插入艺术字")) is not None

    def rotate_selected_left(self) -> None:
        """Rotate selected object 90 degrees counter-clockwise."""
        items = self._selected_shape_items()
        if not items:
            return
        for item in items:
            item.model.rot = (item.model.rot - 90.0) % 360.0
            item.setRotation(item.model.rot)
            item.update()
        self.set_modified(True)
        self.show_status_message(safe_tr("向左旋转 90°"))

    def _refresh_picture_or_wordart_shape(self, shape: Any, kind: str = "shape") -> None:
        """Repaint item, invalidate cached pixmap, update thumbnail and mark dirty."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and ws.scene:
            item = ws.scene.get_shape_item(shape.id)
            if item is not None:
                if hasattr(item, "_cached_media_key"):
                    item._cached_media_key = None
                item.prepareGeometryChange()
                item.update()
            if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                ws._refresh_current_thumbnail()
            ws.content_edited.emit(kind)
        self.set_modified(True)

    def toggle_picture_crop(self) -> None:
        shape = self._get_active_picture_shape()
        if not shape:
            return
        ws = getattr(self.presentation_view, "workspace", None)
        item = ws.scene.get_shape_item(shape.id) if ws and ws.scene else None
        if item is not None and hasattr(item, "set_crop_mode"):
            new_mode = not getattr(item, "crop_mode", False)
            if new_mode and not isinstance(getattr(shape, "crop", None), dict):
                shape.crop = {"l": 0.0, "t": 0.0, "r": 0.0, "b": 0.0}
            elif not new_mode and isinstance(getattr(shape, "crop", None), dict):
                if all(float(v) == 0.0 for v in shape.crop.values()):
                    shape.crop = None
            item.set_crop_mode(new_mode)
            act = self.action_registry.get_action("picCrop")
            if act is not None:
                from PySide6.QtCore import QSignalBlocker

                with QSignalBlocker(act):
                    act.setChecked(new_mode)
            self.show_status_message(safe_tr("裁剪图片"))
            return
        # Fallback if no canvas item is attached
        if isinstance(shape.crop, dict) and any(float(v) != 0.0 for v in shape.crop.values()):
            shape.crop = None
        else:
            shape.crop = {"l": 0.05, "t": 0.05, "r": 0.05, "b": 0.05}
        self._refresh_picture_or_wordart_shape(shape, "picture")
        self.show_status_message(safe_tr("裁剪图片"))

    def reset_picture(self) -> None:
        """Picture > Reset Picture: undo effects and restore 100 % size on selected pictures.

        Other selected shapes are left alone; the top-left corner stays where it is.
        """
        from atboffice.modules.presentation.tools.pictures import image_size
        from atboffice.modules.presentation.views.picture_painter import picture_bytes

        ws = getattr(self.presentation_view, "workspace", None)
        pres = self.presentation_view.presentation
        if not ws or not ws.scene:
            return
        changed = False
        for item in ws.scene.selectedItems():
            shape = getattr(item, "model", None)
            if not shape or not (
                shape.type in ("image", "picture") or getattr(shape, "media_item", None)
            ):
                continue
            shape.rot = 0.0
            shape.flip_h = False
            shape.flip_v = False
            shape.crop = None
            shape.brightness = 0.0
            shape.contrast = 0.0
            shape.color_mode = "auto"
            shape.clr_change = None
            raw = picture_bytes(shape, pres)
            dims = image_size(raw) if raw else None
            if dims is not None and dims[0] > 0 and dims[1] > 0:
                # 96 dpi pixels -> 72 dpi points: the picture's 100 % size.
                shape.w = dims[0] * 0.75
                shape.h = dims[1] * 0.75
            if hasattr(item, "set_crop_mode"):
                item.set_crop_mode(False)
            if hasattr(item, "sync_from_model"):
                item.sync_from_model()
            else:
                item.setRotation(0.0)
                item.update()
            changed = True
        if not changed:
            self.show_status_message(safe_tr("请先选择一张图片"))
            return
        if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
            ws._refresh_current_thumbnail()
        ws.content_edited.emit("picture")
        self.show_status_message(safe_tr("重设图片"))
        self.set_modified(True)

    def adjust_picture_contrast(self, delta: float) -> None:
        shape = self._get_active_picture_shape()
        if shape:
            cur = float(getattr(shape, "contrast", 0.0) or 0.0)
            shape.contrast = max(-1.0, min(1.0, round(cur + delta, 2)))
            self._refresh_picture_or_wordart_shape(shape, "picture")
            self.show_status_message(safe_tr("调整对比度"))

    def adjust_picture_brightness(self, delta: float) -> None:
        shape = self._get_active_picture_shape()
        if shape:
            cur = float(getattr(shape, "brightness", 0.0) or 0.0)
            shape.brightness = max(-1.0, min(1.0, round(cur + delta, 2)))
            self._refresh_picture_or_wordart_shape(shape, "picture")
            self.show_status_message(safe_tr("调整亮度"))

    def set_picture_color_mode(self, mode: str) -> None:
        shape = self._get_active_picture_shape()
        if shape:
            shape.color_mode = mode
            self._refresh_picture_or_wordart_shape(shape, "picture")
            self.show_status_message(
                safe_tr("图片颜色模式: {0}", self._command_name(f"pic_color_{mode}", mode))
            )

    def _get_active_wordart_shape(self) -> Any | None:
        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not ws.scene:
            return None
        for item in ws.scene.selectedItems():
            shape = getattr(item, "model", None)
            if shape and (
                shape.type == "wordart"
                or bool(getattr(shape, "wordart", None))
                or getattr(shape, "name", "").startswith("WordArt")
            ):
                return shape
        return None

    def _rerender_wordart_shape(self, shape: Any, resize: bool = False) -> None:
        from atboffice.modules.common.wordart_gallery import render_wordart_png, wordart_box

        spec = getattr(shape, "wordart", None)
        pres = self.presentation_view.presentation
        if not spec or not getattr(shape, "media", None) or pres is None:
            self._refresh_picture_or_wordart_shape(shape, "wordart")
            return
        pres.props.setdefault("_media_map", {})[shape.media] = render_wordart_png(spec)
        if resize:
            w, h = wordart_box(spec)
            shape.w = min(w + 12.0, float(pres.w or 960.0) * 0.9)
            shape.h = min(h + 12.0, float(pres.h or 540.0) * 0.9)
            ws = getattr(self.presentation_view, "workspace", None)
            if ws and ws.scene:
                item = ws.scene.get_shape_item(shape.id)
                if item is not None and hasattr(item, "sync_from_model"):
                    item.sync_from_model()
        self._refresh_picture_or_wordart_shape(shape, "wordart")

    def edit_selected_wordart(self) -> None:
        """Open EditWordArtTextDialog to edit the active WordArt shape in place."""
        from atboffice.modules.presentation.dialogs.wordart_gallery_dialog import (
            EditWordArtTextDialog,
        )

        shape = self._get_active_wordart_shape()
        if not shape:
            self.open_wordart_gallery()
            return
        spec = getattr(shape, "wordart", None) or {}
        dlg = EditWordArtTextDialog(
            initial_text=str(spec.get("text") or shape.name.removeprefix("WordArt: ")),
            initial_font=str(spec.get("font") or "Arial Black"),
            initial_size=int(spec.get("size") or 36),
            bold=bool(spec.get("bold", True)),
            italic=bool(spec.get("italic", False)),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_wordart_data()
            if isinstance(getattr(shape, "wordart", None), dict):
                shape.wordart.update(data)
            else:
                from dataclasses import asdict

                from atboffice.modules.common.wordart_gallery import WordArtStyle

                shape.wordart = {"style": asdict(WordArtStyle(id=1, name="Classic")), **data}
            shape.name = f"WordArt: {str(data.get('text', ''))[:20]}"
            self._rerender_wordart_shape(shape, resize=True)
            self.show_status_message(safe_tr("已更新艺术字内容"))

    def toggle_wordart_same_height(self) -> None:
        shape = self._get_active_wordart_shape()
        if shape:
            new_val = not getattr(shape, "same_height", False)
            shape.same_height = new_val
            if isinstance(getattr(shape, "wordart", None), dict):
                shape.wordart["same_height"] = new_val
            self._rerender_wordart_shape(shape)
            self.show_status_message(safe_tr("艺术字同样高度"))

    def toggle_wordart_vertical(self) -> None:
        shape = self._get_active_wordart_shape()
        if shape:
            new_val = not getattr(shape, "vertical", False)
            shape.vertical = new_val
            if isinstance(getattr(shape, "wordart", None), dict):
                shape.wordart["vertical"] = new_val
            self._rerender_wordart_shape(shape, resize=True)
            self.show_status_message(safe_tr("艺术字垂直文字"))

    def set_wordart_shape(self, shape_name: str) -> None:
        shape = self._get_active_wordart_shape()
        if shape:
            shape.wa_shape = shape_name
            if isinstance(getattr(shape, "wordart", None), dict):
                style = shape.wordart.setdefault("style", {})
                if isinstance(style, dict):
                    style["warp"] = shape_name
            self._rerender_wordart_shape(shape)
            self.show_status_message(
                safe_tr("艺术字形状: {0}", self._command_name(f"wa_shape_{shape_name}", shape_name))
            )

    def set_wordart_align(self, alignment: str) -> None:
        shape = self._get_active_wordart_shape()
        if shape:
            shape.wa_align = alignment
            if isinstance(getattr(shape, "wordart", None), dict):
                shape.wordart["align"] = alignment
            self._rerender_wordart_shape(shape)
            self.show_status_message(
                safe_tr("艺术字对齐: {0}", self._command_name(f"wa_align_{alignment}", alignment))
            )

    def toggle_hide_slide(self) -> None:
        """Slide Show > Hide Slide: hide the selected slides, or show them if all are hidden."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is None or not ws.presentation.slides:
            return
        hidden_now = ws.toggle_hide_selected_slides()
        self.set_modified(True)
        self.show_status_message(safe_tr("隐藏幻灯片" if hidden_now else "显示幻灯片"))

    def start_rehearse(self) -> Any:
        """Slide Show > Rehearse Timings: record each slide's time into its transition."""
        recorder = self.presentation_view.workspace.start_rehearsal(fullscreen=True)
        if recorder is not None:
            recorder.timings_saved.connect(lambda _t: self.set_modified(True))
            self.show_status_message(safe_tr("排练计时：放映结束时可保留新的计时"))
        return recorder

    def _setup_lectern_task_panes(self) -> None:
        """Register Lectern specific task panes (Layout, Design, Color, Animation)."""
        if not self.task_pane_dock:
            return

        from atboffice.modules.presentation.panes import (
            AnimationSchemesPane,
            ColorSchemesPane,
            SlideDesignPane,
            SlideLayoutPane,
            SmartArtPane,
        )

        pres = getattr(self.presentation_view, "presentation", None)

        self.slide_layout_pane = SlideLayoutPane(presentation=pres, parent=self.task_pane_dock)
        self.slide_design_pane = SlideDesignPane(presentation=pres, parent=self.task_pane_dock)
        self.color_schemes_pane = ColorSchemesPane(presentation=pres, parent=self.task_pane_dock)
        self.animation_schemes_pane = AnimationSchemesPane(
            presentation=pres, parent=self.task_pane_dock
        )
        self.smartart_pane = SmartArtPane(presentation=pres, parent=self.task_pane_dock)
        self.smartart_pane.diagram_changed.connect(self._on_smartart_diagram_changed)
        self.smartart_pane.converted_to_shapes.connect(self._on_smartart_converted)

        # Wire navigation between panes
        for pane in (self.slide_design_pane, self.color_schemes_pane, self.animation_schemes_pane):
            pane.navigate_pane.connect(self._on_task_pane_navigate)

        # Wire layout, design & scheme application
        self.slide_layout_pane.layout_applied.connect(self._on_apply_slide_layout)
        self.slide_layout_pane.reapply_master_requested.connect(self._on_reapply_master_layout)
        self.slide_layout_pane.insert_slide_requested.connect(self._on_insert_slide_with_layout)
        self.slide_design_pane.apply_design_requested.connect(self._on_apply_design_template)
        self.slide_design_pane.browse_design_requested.connect(self._on_browse_design_template)
        self.color_schemes_pane.apply_color_scheme_requested.connect(self._on_apply_color_scheme)
        self.color_schemes_pane.edit_color_scheme_requested.connect(self._on_edit_color_scheme)
        self.animation_schemes_pane.apply_animation_scheme_requested.connect(
            self._on_apply_animation_scheme
        )
        self.animation_schemes_pane.play_requested.connect(self._on_play_slide_animation)
        self.animation_schemes_pane.slide_show_requested.connect(self.start_slideshow_current)
        if hasattr(self, "presentation_view"):
            self.presentation_view.presentation_loaded.connect(self._bind_presentation_to_panes)

        self.task_pane_dock.register_pane(
            "slide_layout",
            safe_tr("幻灯片版式"),
            self.slide_layout_pane,
        )
        self.task_pane_dock.register_pane(
            "slide_design",
            safe_tr("幻灯片设计 - 设计模板"),
            self.slide_design_pane,
        )
        self.task_pane_dock.register_pane(
            "color_schemes",
            safe_tr("幻灯片设计 - 配色方案"),
            self.color_schemes_pane,
        )
        self.task_pane_dock.register_pane(
            "animation_schemes",
            safe_tr("幻灯片设计 - 动画方案"),
            self.animation_schemes_pane,
        )
        self.task_pane_dock.register_pane(
            "smartart_pane",
            safe_tr("IntelliArt 智能图示"),
            self.smartart_pane,
        )

        from atboffice.modules.common.research_pane import (
            ResearchHostAdapter,
            SuiteResearchPane,
        )
        from atboffice.ui.icons import has_office_icon

        self.research_pane = SuiteResearchPane(
            adapter=ResearchHostAdapter(
                get_selection_text=self._current_research_query,
                insert_text=self._insert_research_word,
                search_items=self._search_presentation_items,
                scope_label="搜索此演示文稿",
                scope_heading="此演示文稿",
                no_matches_label="在此演示文稿中未找到该文字。",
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
        """Extract selected text, word under cursor, or first text shape word for lookup."""
        from PySide6.QtGui import QTextCursor

        cmds = getattr(self, "lectern_commands", None)
        editor = cmds.active_editor() if cmds is not None else None
        if editor is not None:
            cursor = editor.textCursor()
            if cursor.hasSelection():
                sel_text = cursor.selectedText().replace("\u2029", " ").strip()
                if sel_text:
                    return sel_text.splitlines()[0].strip()
            word_cursor = QTextCursor(cursor)
            word_cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = word_cursor.selectedText().strip()
            if word:
                return word

        ws = getattr(self.presentation_view, "workspace", None)
        sc = getattr(ws, "scene", None) if ws is not None else None
        if sc is not None:
            for item in sc.selectedItems():
                shape = getattr(item, "model", None)
                tb = getattr(shape, "text", None) if shape is not None else None
                if tb is not None:
                    txt = tb.plain_text.strip()
                    if txt:
                        m = re.search(r"\w+", txt)
                        return m.group(0) if m is not None else txt.splitlines()[0].strip()
        return ""

    def _insert_research_word(self, word: str) -> bool:
        """Undoably insert or replace text in the active editor or selected/first text shape."""
        from PySide6.QtGui import QTextCursor

        from atboffice.modules.presentation.models.text import Paragraph, TextRun
        from atboffice.modules.presentation.tools.text_targets import replace_range

        cmds = getattr(self, "lectern_commands", None)
        editor = cmds.active_editor() if cmds is not None else None
        if editor is not None:
            cursor = editor.textCursor()
            if not cursor.hasSelection():
                cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            cursor.insertText(word)
            editor.setTextCursor(cursor)
            editor.commit_and_finish()
            history = getattr(self, "history", None)
            if history is not None:
                history.note_edit("canvas", safe_tr("插入同义词"))
                history.flush()
            self.set_modified(True)
            return True

        ws = getattr(self.presentation_view, "workspace", None)
        slide = getattr(ws, "current_slide", None) if ws is not None else None
        if slide is None:
            return False

        target_shape = None
        if cmds is not None:
            for shape in cmds.selected_shapes():
                if getattr(shape, "text", None) is not None:
                    target_shape = shape
                    break
        if target_shape is None:
            for shape in getattr(slide, "shapes", []):
                if getattr(shape, "text", None) is not None:
                    target_shape = shape
                    break
        if target_shape is None or target_shape.text is None:
            return False

        tb = target_shape.text
        last_q = getattr(getattr(self, "research_pane", None), "_last_query", "").strip()
        replaced = False
        if last_q:
            pattern = re.compile(rf"\b{re.escape(last_q)}\b", re.IGNORECASE)
            for para in tb.paragraphs:
                m = pattern.search(para.plain_text)
                if m is not None:
                    replace_range(para, m.start(), m.end(), word)
                    replaced = True
                    break
            if not replaced:
                sub_pat = re.compile(re.escape(last_q), re.IGNORECASE)
                for para in tb.paragraphs:
                    m = sub_pat.search(para.plain_text)
                    if m is not None:
                        replace_range(para, m.start(), m.end(), word)
                        replaced = True
                        break

        if not replaced:
            if not tb.paragraphs:
                tb.paragraphs.append(Paragraph(level=0, runs=[TextRun(text=word)]))
            else:
                first_para = tb.paragraphs[0]
                if first_para.runs:
                    first_run = first_para.runs[0]
                    first_run.text = word
                    first_para.runs = [first_run]
                else:
                    first_para.runs = [TextRun(text=word)]
                tb.paragraphs = [first_para]

        if cmds is not None:
            cmds.refresh([target_shape.id], safe_tr("插入同义词"))
        else:
            self.set_modified(True)
        history = getattr(self, "history", None)
        if history is not None:
            history.note_edit("canvas", safe_tr("插入同义词"))
            history.flush()
        return True

    def _search_presentation_items(self, query: str, limit: int) -> list[Any]:
        """Search text across every slide's shapes, tables and speaker notes."""
        from atboffice.modules.common.research_pane import ResearchSearchHit
        from atboffice.modules.presentation.tools.text_targets import iter_paragraphs

        pres = getattr(self.presentation_view, "presentation", None)
        if pres is None:
            return []
        cmds = getattr(self, "lectern_commands", None)
        needle = query.lower()
        hits: list[ResearchSearchHit] = []
        for ref, text in iter_paragraphs(pres, include_notes=True):
            low = text.lower()
            idx = low.find(needle)
            while idx >= 0 and len(hits) < limit:
                start_off = idx
                end_off = idx + len(needle)
                pre = ("…" if start_off > 20 else "") + text[max(0, start_off - 20) : start_off]
                post = text[end_off : end_off + 30] + ("…" if len(text) > end_off + 30 else "")
                snippet = f"{pre}[{text[start_off:end_off]}]{post}".replace("\t", " ")
                if ref.owner[0] == "notes":
                    prefix = safe_tr("幻灯片 {0} 备注").format(ref.slide_idx + 1)
                else:
                    prefix = safe_tr("幻灯片 {0}").format(ref.slide_idx + 1)

                def _nav(r=ref, a=start_off, b=end_off) -> None:
                    if cmds is not None:
                        cmds._focus_text(r, a, b)

                hits.append(ResearchSearchHit(label=f"[{prefix}] {snippet}", navigate=_nav))
                idx = low.find(needle, end_off)
            if len(hits) >= limit:
                break
        return hits

    def open_research(self, service: str | None = None) -> None:
        """Open Research task pane, optionally pre-selecting a service and looking up text."""
        if not hasattr(self, "task_pane_dock") or self.task_pane_dock is None:
            return
        if not hasattr(self, "research_pane"):
            self._setup_lectern_task_panes()
        self.task_pane_dock.show()
        self.task_pane_dock.show_pane("research")
        if hasattr(self, "research_pane"):
            self.research_pane.open_with_query(self._current_research_query(), service=service)

    def _bind_presentation_to_panes(self, pres: Any) -> None:
        """Keep all sidebar task panes pointed at the active Presentation instance."""
        for attr in (
            "slide_layout_pane",
            "slide_design_pane",
            "color_schemes_pane",
            "animation_schemes_pane",
            "smartart_pane",
        ):
            pane = getattr(self, attr, None)
            if pane is not None and hasattr(pane, "presentation"):
                pane.presentation = pres
        if hasattr(self, "slide_design_pane") and self.slide_design_pane is not None:
            self.slide_design_pane.refresh_used_designs()
        self._refresh_layout_pane()

    def _on_apply_slide_layout(self, layout_key: str) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws:
            ws.apply_layout(layout_key)
        from atboffice.modules.presentation.models.layouts import LAYOUT_MAP

        info = LAYOUT_MAP.get(layout_key)
        design = self._current_design()
        custom = design.custom_layout(layout_key) if design is not None else None
        name = safe_tr(info.name) if info is not None else layout_key
        if custom is not None:
            name = custom.name
        self.show_status_message(safe_tr("已应用版式: {0}", name))

    def _on_reapply_master_layout(self, layout_key: str) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and getattr(ws, "current_slide", None) is not None:
            ws.apply_layout(layout_key)
            if getattr(ws, "scene", None) is not None:
                ws.scene.load_slide(ws.current_slide)
            if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                ws._refresh_current_thumbnail()
            ws.content_edited.emit("layout")
            self.set_modified(True)
        self.show_status_message(safe_tr("已重新应用母版样式"))

    def _on_insert_slide_with_layout(self, layout_key: str) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is None:
            return
        ws.new_slide_after_current(layout=layout_key)
        self.show_status_message(safe_tr("已插入新幻灯片"))

    def _refresh_after_design_change(self, kind: str = "design") -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws:
            if getattr(ws, "scene", None) is not None and getattr(ws, "current_slide", None):
                ws.scene.load_slide(ws.current_slide)
            if hasattr(ws, "_refresh_thumbnails"):
                ws._refresh_thumbnails()
            elif hasattr(ws, "_refresh_current_thumbnail"):
                ws._refresh_current_thumbnail()
            ws.content_edited.emit(kind)

    def open_slide_layout_pane(self) -> None:
        """Open or activate the Slide Layout task pane."""
        self.show_status_message(safe_tr("打开幻灯片版式窗格"))
        self._refresh_layout_pane()
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("slide_layout")

    def _on_task_pane_navigate(self, target: str) -> None:
        if not self.task_pane_dock:
            return
        mapping = {
            "design": "slide_design",
            "colors": "color_schemes",
            "animations": "animation_schemes",
        }
        pane_id = mapping.get(target, target)
        self.task_pane_dock.show_pane(pane_id)

    def _on_apply_design_template(self, design_key: str, apply_to_all: bool) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if not pres:
            return
        curr = [ws.current_slide] if ws and getattr(ws, "current_slide", None) else pres.slides
        target_slides = pres.slides if apply_to_all else curr
        pres.apply_design(design_key, target_slides)
        self._refresh_after_design_change("design")
        if hasattr(self, "slide_design_pane"):
            self.slide_design_pane.refresh_used_designs()
        from atboffice.modules.presentation.models.designs import DESIGNS

        defn = next((d for d in DESIGNS if d.key == design_key), None)
        name = safe_tr(defn.name) if defn is not None else design_key
        self.show_status_message(safe_tr("已应用设计模板: {0}", name))
        self.set_modified(True)

    def _ask_design_scope(self) -> bool | None:
        """Ask whether a browsed design goes to all slides (True), the selected ones
        (False), or nowhere (None)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(safe_tr("应用设计模板"))
        box.setText(safe_tr("将此设计模板应用于哪些幻灯片？"))
        btn_all = box.addButton(safe_tr("应用于所有幻灯片(&A)"), QMessageBox.ButtonRole.YesRole)
        btn_sel = box.addButton(safe_tr("应用于选定幻灯片(&S)"), QMessageBox.ButtonRole.NoRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(btn_all)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_all:
            return True
        if clicked is btn_sel:
            return False
        return None

    def _selected_slides_for_design(self) -> list[Any]:
        ws = self.presentation_view.workspace
        pres = self.presentation_view.presentation
        if ws.view_mode == "sorter":
            picked = sorted(ws.sorter_view.get_selected_indices())
            slides = [pres.slides[i] for i in picked if 0 <= i < len(pres.slides)]
            if slides:
                return slides
        return [ws.current_slide] if pres.slides else []

    def _on_browse_design_template(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        running = getattr(self, "_design_reader", None)
        if running is not None and is_alive(running) and running.isRunning():
            # One import at a time: its result belongs to the request that started it.
            self.show_status_message(safe_tr("正在读取设计模板..."))
            return

        chosen, _ = QFileDialog.getOpenFileName(
            self,
            safe_tr("应用设计模板"),
            "",
            safe_tr("演示文稿和模板") + " (*.potx *.pptx)",
        )
        if not chosen:
            return
        if getattr(self.presentation_view, "presentation", None) is None:
            return
        apply_to_all = self._ask_design_scope()
        if apply_to_all is None:
            return
        targets = None if apply_to_all else self._selected_slides_for_design()
        self._pending_design_import = (Path(chosen), targets)
        worker = _DesignFileReader(Path(chosen), self)
        # Bound slots of the window run on the UI thread (queued from the worker).
        worker.loaded.connect(self._on_design_file_loaded)
        worker.failed.connect(self._on_design_file_failed)
        worker.finished.connect(worker.deleteLater)
        self._design_reader = worker
        self.show_status_message(safe_tr("正在读取设计模板..."))
        worker.start()

    def _on_design_file_loaded(self, src_pres: Any) -> None:
        pending = getattr(self, "_pending_design_import", None)
        self._pending_design_import = None
        if pending is not None:
            self._import_designs(src_pres, *pending)

    def _on_design_file_failed(self, message: str) -> None:
        self._pending_design_import = None
        QMessageBox.warning(self, safe_tr("设计模板"), message)

    def _import_designs(self, src_pres: Any, path: Path, targets: list[Any] | None) -> None:
        """Add every design of ``src_pres`` under new ids and apply its main design."""
        import copy
        import uuid

        pres = self.presentation_view.presentation
        if not src_pres.designs:
            QMessageBox.warning(
                self,
                safe_tr("设计模板"),
                safe_tr("“{0}”中没有可用的设计模板。").format(path.name),
            )
            return
        main_src = src_pres.get_design_for_slide(src_pres.slides[0] if src_pres.slides else None)
        applied = None
        for design in src_pres.designs.values():
            cloned = copy.deepcopy(design)
            cloned.id = f"dsn_{uuid.uuid4().hex[:8]}"
            pres.designs[cloned.id] = cloned
            if design is main_src:
                applied = cloned
        if applied is None:
            return
        live = {id(s) for s in pres.slides}
        slides = pres.slides if targets is None else [s for s in targets if id(s) in live]
        for s in slides:
            s.design_id = applied.id
        self._refresh_after_design_change("design")
        if hasattr(self, "slide_design_pane"):
            self.slide_design_pane.refresh_used_designs()
        self.show_status_message(safe_tr("已应用设计模板: {0}", path.stem))
        self.set_modified(True)

    @staticmethod
    def _clone_design_if_shared(pres: Any, target_slides: list[Any], d_id: str) -> Any:
        import copy
        import uuid

        d = pres.designs.get(d_id)
        if d is None:
            return None
        target_ids = {id(s) for s in target_slides}
        shared = any(
            (getattr(s, "design_id", "") == d_id) and (id(s) not in target_ids) for s in pres.slides
        )
        if not shared:
            return d
        cloned = copy.deepcopy(d)
        cloned.id = f"dsn_{uuid.uuid4().hex[:8]}"
        pres.designs[cloned.id] = cloned
        for s in target_slides:
            if getattr(s, "design_id", "") == d_id:
                s.design_id = cloned.id
        return cloned

    def _on_apply_color_scheme(self, scheme: Any, apply_to_all: bool) -> None:
        import copy

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if not pres:
            return
        curr = [ws.current_slide] if ws and getattr(ws, "current_slide", None) else pres.slides
        target_slides = pres.slides if apply_to_all else curr
        touched_designs: dict[str, Any] = {}
        for s in target_slides:
            did = getattr(s, "design_id", None) or getattr(s, "design", None)
            if not did or did not in pres.designs:
                continue
            d = touched_designs.get(did)
            if d is None:
                d = (
                    pres.designs[did]
                    if apply_to_all
                    else self._clone_design_if_shared(pres, target_slides, did)
                )
                if d is not None:
                    touched_designs[did] = d
                    d.colors = copy.deepcopy(scheme)
        self._refresh_after_design_change("design")
        self.show_status_message(safe_tr("已应用配色方案"))
        self.set_modified(True)

    def _on_edit_color_scheme(self) -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if pres is None:
            return
        slide = ws.current_slide if ws and getattr(ws, "current_slide", None) else None
        d = pres.get_design_for_slide(slide)
        cur_col = QColor(getattr(d.colors, "accent1", "#2B579A"))
        chosen = QColorDialog.getColor(cur_col, self, safe_tr("编辑强调色"))
        if not chosen.isValid():
            return
        target_slides = [slide] if slide is not None else pres.slides
        cloned = self._clone_design_if_shared(pres, target_slides, d.id)
        if cloned is not None:
            cloned.colors.accent1 = chosen.name().upper()
            self._refresh_after_design_change("design")
            self.set_modified(True)

    def _on_apply_animation_scheme(self, scheme_key: str, apply_to_all: bool) -> None:
        from atboffice.modules.presentation.animation_schemes import apply_animation_scheme

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if not pres:
            return

        if apply_to_all or ws is None:
            target_slides = list(pres.slides)
        else:
            target_slides = [pres.slides[i] for i in ws._selected_slide_indices()]
        for s in target_slides:
            apply_animation_scheme(s, scheme_key)

        if ws is not None:
            if hasattr(ws, "animation_pane") and ws.presentation.slides:
                selected = [
                    it.model.id
                    for it in ws.scene.selected_shape_items()
                    if hasattr(it, "model") and it.model is not None
                ]
                ws.animation_pane.set_slide(ws.current_slide, selected)
            if hasattr(ws, "transition_pane") and ws.presentation.slides:
                ws.transition_pane.set_slide(ws.current_slide)
            ws._refresh_thumbnails()
            ws.content_edited.emit("animation")
        from atboffice.modules.presentation.panes.animation_schemes_pane import (
            ANIMATION_SCHEMES_DATA,
        )

        names = {key: label for _group, items in ANIMATION_SCHEMES_DATA for key, label in items}
        self.show_status_message(
            safe_tr("已应用动画方案: {0}", safe_tr(names.get(scheme_key, scheme_key)))
        )
        self.set_modified(True)

    def _open_custom_animation(self) -> None:
        self.lectern_commands.open_custom_animation_pane()

    def _on_play_slide_animation(self) -> None:
        self.lectern_commands.play_slide_animation()

    def _active_transition(self) -> Any:
        ws = getattr(self.presentation_view, "workspace", None)
        slide = getattr(ws, "current_slide", None) if ws is not None else None
        return getattr(slide, "transition", None) if slide is not None else None

    def preview_current_transition(self) -> None:
        """Preview transition effect on the active slide."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and hasattr(ws, "preview_transition"):
            ws.preview_transition()

    def apply_transition_to_all(self) -> None:
        """Copy current slide's transition settings to all slides in the presentation."""
        import copy as _copy

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        slide = getattr(ws, "current_slide", None) if ws is not None else None
        if pres is None or slide is None:
            return
        for target in pres.slides:
            if target is not slide:
                target.transition = _copy.deepcopy(slide.transition)
        if ws is not None:
            if hasattr(ws, "_refresh_thumbnails"):
                ws._refresh_thumbnails()
            ws.content_edited.emit("transition")
        self.set_modified(True)
        self.show_status_message(safe_tr("已将切换效果应用于全部幻灯片"))

    def toggle_transition_on_click(self) -> None:
        """Toggle advance-on-mouse-click for the current slide's transition."""
        tr = self._active_transition()
        if tr is None:
            return
        tr.click = not bool(getattr(tr, "click", True))
        self.action_registry.set_checked("transitionOnClick", tr.click)
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("transition")
        self.set_modified(True)

    def toggle_transition_auto_after(self) -> None:
        """Toggle automatic advance timer for the current slide's transition."""
        tr = self._active_transition()
        if tr is None:
            return
        tr.after = None if tr.after is not None else 5.0
        self.action_registry.set_checked("transitionAutoAfter", tr.after is not None)
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("transition")
        self.set_modified(True)

    def set_transition_duration(self, seconds: float) -> None:
        """Update transition duration in seconds on the current slide."""
        tr = self._active_transition()
        if tr is None:
            return
        tr.dur = max(0.0, float(seconds))
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("transition")
        self.set_modified(True)

    def _active_animation(self) -> Any:
        ws = getattr(self.presentation_view, "workspace", None)
        slide = getattr(ws, "current_slide", None) if ws is not None else None
        anims = getattr(slide, "animations", None) if slide is not None else None
        return anims[0] if anims else None

    def cycle_animation_effect_option(self) -> None:
        """Cycle animation direction option on the active slide's animation."""
        anim = self._active_animation()
        if anim is None:
            return
        dirs = ("fromBottom", "fromLeft", "fromRight", "fromTop")
        cur = getattr(anim, "dir", None)
        nxt = dirs[(dirs.index(cur) + 1) % len(dirs)] if cur in dirs else dirs[0]
        anim.dir = nxt
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            if hasattr(ws, "animation_pane"):
                ws.animation_pane.set_slide(ws.current_slide)
            ws.content_edited.emit("animation")
        self.set_modified(True)

    def set_animation_start(self, start_mode: str) -> None:
        """Update start trigger ('onClick', 'withPrev', 'afterPrev') on active animation."""
        anim = self._active_animation()
        if anim is None:
            return
        anim.start = start_mode
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("animation")
        self.set_modified(True)

    def set_animation_duration(self, seconds: float) -> None:
        """Update duration in seconds on the active animation."""
        anim = self._active_animation()
        if anim is None:
            return
        anim.dur = max(0.0, float(seconds))
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("animation")
        self.set_modified(True)

    def set_animation_delay(self, seconds: float) -> None:
        """Update start delay in seconds on the active animation."""
        anim = self._active_animation()
        if anim is None:
            return
        anim.delay = max(0.0, float(seconds))
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None:
            ws.content_edited.emit("animation")
        self.set_modified(True)

    def toggle_slide_orientation(self) -> None:
        """Swap slide width and height between Landscape and Portrait."""
        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if pres is None:
            return
        pres.change_size(pres.h, pres.w, scale_content=True)
        if ws is not None:
            if getattr(ws, "scene", None) is not None:
                ws.scene.set_slide_size(pres.w, pres.h)
                if ws.current_slide is not None:
                    ws.scene.load_slide(ws.current_slide)
            if hasattr(ws, "_refresh_thumbnails"):
                ws._refresh_thumbnails()
            ws.fit_to_window()
        self.set_modified(True)

    def open_slide_design_pane(self) -> None:
        self.show_status_message(safe_tr("打开幻灯片设计窗格"))
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("slide_design")

    def open_color_schemes_pane(self) -> None:
        self.show_status_message(safe_tr("打开配色方案窗格"))
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("color_schemes")

    def open_animation_schemes_pane(self) -> None:
        self.show_status_message(safe_tr("打开动画方案窗格"))
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("animation_schemes")

    def show_smartart_pane(self, shape: Any = None) -> None:
        """Open or activate the IntelliArt SmartArt task pane."""
        self.show_status_message(safe_tr("打开智能图示窗格"))
        if self.task_pane_dock is not None:
            if hasattr(self, "smartart_pane") and self.smartart_pane is not None:
                diag = (
                    shape
                    if shape is not None and hasattr(shape, "sa")
                    else self._get_active_diagram_shape()
                )
                self.smartart_pane.set_diagram(diag)
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("smartart_pane")

    def _on_smartart_diagram_changed(self, shape: Any) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and hasattr(ws, "scene") and ws.scene and hasattr(ws, "current_slide"):
            ws.scene.load_slide(ws.current_slide)
            if hasattr(shape, "id") and hasattr(ws.scene, "get_shape_item"):
                item = ws.scene.get_shape_item(shape.id)
                if item:
                    item.setSelected(True)
        self.set_modified(True)

    def _on_smartart_converted(self, shape: Any) -> None:
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and hasattr(ws, "scene") and ws.scene and hasattr(ws, "current_slide"):
            ws.scene.load_slide(ws.current_slide)
        self.set_modified(True)

    def open_action_settings_dialog(self) -> None:
        from atboffice.modules.presentation.dialogs import ActionSettingsDialog

        pres = getattr(self.presentation_view, "presentation", None)
        selected = self.lectern_commands.selected_shapes()
        initial_actions = None
        if selected and isinstance(getattr(selected[0], "link", None), dict):
            initial_actions = selected[0].link.get("actions")
        dlg = ActionSettingsDialog(presentation=pres, initial_settings=initial_actions, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            settings = dlg.get_action_settings()
            if self.lectern_commands.apply_action_settings(settings):
                self.show_status_message(safe_tr("动作设置已应用"))
                self.set_modified(True)
            else:
                self.show_status_message(safe_tr("请先选择要设置动作的对象"), 3000)

    def open_setup_show_dialog(self) -> None:
        from atboffice.modules.presentation.dialogs import SetUpShowDialog

        pres = getattr(self.presentation_view, "presentation", None)
        dlg = SetUpShowDialog(presentation=pres, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.show_status_message(safe_tr("放映设置已更新"))
            self.set_modified(True)

    def open_photo_album_dialog(self) -> None:
        from atboffice.modules.presentation.dialogs import PhotoAlbumDialog

        dlg = PhotoAlbumDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            spec = dlg.get_album_spec()
            self._create_photo_album_slides(spec)
            self.show_status_message(safe_tr("相册幻灯片已创建"))
            self.set_modified(True)

    def _create_photo_album_slides(self, spec: dict[str, Any]) -> None:
        from atboffice.modules.presentation.models.shape import Fill, Line, Shadow, Shape
        from atboffice.modules.presentation.models.slide import Slide
        from atboffice.modules.presentation.models.text import TextBody
        from atboffice.modules.presentation.tools.pictures import picture_shape_from_file

        pres = getattr(self.presentation_view, "presentation", None)
        if not pres:
            return

        pics = list(spec.get("pictures", []) or [])
        if not pics:
            return
        layout_mode = str(spec.get("layout", "fit") or "fit")
        frame_mode = str(spec.get("frame", "rect") or "rect")
        with_captions = bool(spec.get("captions", False))
        has_title = layout_mode in ("1t", "2t", "4t")
        if layout_mode.startswith("4"):
            per_slide, cols, rows = 4, 2, 2
        elif layout_mode.startswith("2"):
            per_slide, cols, rows = 2, 2, 1
        else:
            per_slide, cols, rows = 1, 1, 1

        pw = float(getattr(pres, "w", 960.0) or 960.0)
        ph = float(getattr(pres, "h", 540.0) or 540.0)
        margin = 24.0 if layout_mode == "fit" else 48.0
        top_y = 92.0 if has_title else margin
        avail_w = max(80.0, pw - margin * 2.0)
        avail_h = max(80.0, ph - top_y - margin)
        gap = 18.0
        cell_w = (avail_w - gap * (cols - 1)) / cols
        cell_h = (avail_h - gap * (rows - 1)) / rows
        caption_h = 24.0 if with_captions else 0.0

        first_new_idx = len(pres.slides)
        failed: list[str] = []
        created_any = False

        for start in range(0, len(pics), per_slide):
            chunk = pics[start : start + per_slide]
            slide = Slide(id=f"sl_photo_{len(pres.slides) + 1}", layout="blank")
            if has_title:
                title_sh = Shape(
                    id=f"album_title_{len(pres.slides) + 1}",
                    type="text",
                    geom="rect",
                    name="Title",
                    x=margin,
                    y=24.0,
                    w=avail_w,
                    h=52.0,
                    text=TextBody.from_plain_text(safe_tr("相册")),
                    fill=Fill.none(),
                    line=Line.none(),
                )
                slide.shapes.append(title_sh)

            added_on_slide = False
            for slot_idx, pic_path in enumerate(chunk):
                c = slot_idx % cols
                r = slot_idx // cols
                sx = margin + c * (cell_w + gap)
                sy = top_y + r * (cell_h + gap)
                img_h = max(36.0, cell_h - caption_h)
                try:
                    shape = picture_shape_from_file(
                        pres, slide, pic_path, box=(sx, sy, cell_w, img_h)
                    )
                except (OSError, ValueError):
                    failed.append(Path(pic_path).name)
                    continue

                if frame_mode == "round_rect":
                    shape.geom = "roundRect"
                elif frame_mode == "simple_white":
                    shape.line = Line(color="#FFFFFF", width=3.0)
                elif frame_mode == "simple_black":
                    shape.line = Line(color="#000000", width=3.0)
                elif frame_mode == "soft_shadow":
                    shape.shadow = Shadow(
                        blur=6.0, dist=3.0, alpha=0.35, color="#000000", angle=45.0
                    )
                slide.shapes.append(shape)

                if with_captions:
                    cap_sh = Shape(
                        id=f"album_cap_{len(pres.slides) + 1}_{slot_idx}",
                        type="text",
                        geom="rect",
                        name="Caption",
                        x=sx,
                        y=sy + img_h + 2.0,
                        w=cell_w,
                        h=caption_h - 2.0,
                        text=TextBody.from_plain_text(Path(pic_path).stem),
                        fill=Fill.none(),
                        line=Line.none(),
                    )
                    slide.shapes.append(cap_sh)
                added_on_slide = True
                created_any = True

            if added_on_slide:
                pres.slides.append(slide)

        if failed:
            QMessageBox.warning(
                self,
                safe_tr("相册"),
                safe_tr("以下图片无法插入：\n{0}").format("\n".join(failed)),
            )

        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and created_any:
            ws._refresh_thumbnails()
            if hasattr(ws, "outline_editor"):
                ws.outline_editor.reload(pres)
            if 0 <= first_new_idx < len(pres.slides):
                ws.set_current_slide_index(first_new_idx)
            ws.content_edited.emit("photo_album")

    def _apply_startup_options(self) -> None:
        """Re-apply the saved Lectern options when the window opens."""
        from atboffice.modules.presentation.options import lectern_option, saved_lectern_options

        # App-wide choices (recent files, pane following) persist in their own settings;
        # the window-level ones are applied to each new window.
        saved = saved_lectern_options()
        window_keys = ("status_bar", "vertical_ruler", "max_undos")
        self._apply_lectern_options({k: saved[k] for k in window_keys if k in saved})
        if bool(lectern_option("startup_pane")) and self.task_pane_dock is not None:
            self.task_pane_dock.show()

    def _purge_plaintext_option_passwords(self) -> None:
        """Drop passwords that older versions saved in plaintext with the Lectern options."""
        from atboffice.core.settings import AppSettings
        from atboffice.modules.presentation.dialogs.options_dialog import (
            strip_password_options,
        )

        settings = AppSettings.get_instance()
        saved = settings.get_value("lectern/options", None)
        if isinstance(saved, dict):
            clean = strip_password_options(saved)
            if clean != saved:
                settings.set_value("lectern/options", clean)
        pres = getattr(self.presentation_view, "presentation", None)
        props = getattr(pres, "props", None)
        if isinstance(props, dict) and isinstance(props.get("options"), dict):
            props["options"] = strip_password_options(props["options"])

    def open_options_dialog(self) -> None:
        from atboffice.core.settings import AppSettings
        from atboffice.modules.presentation.dialogs import LecternOptionsDialog
        from atboffice.modules.presentation.dialogs.options_dialog import (
            strip_password_options,
        )

        self._purge_plaintext_option_passwords()
        pres = getattr(self.presentation_view, "presentation", None)
        settings = AppSettings.get_instance()
        saved = settings.get_value("lectern/options", None)
        initial: dict[str, Any] = dict(saved) if isinstance(saved, dict) else {}
        if pres is not None and isinstance(pres.props.get("options"), dict):
            initial.update(pres.props["options"])
        if hasattr(self, "_lectern_options") and isinstance(self._lectern_options, dict):
            initial.update(self._lectern_options)

        initial["pane_follows"] = bool(settings.get_value("view/pane_follows_selection", True))
        dlg = LecternOptionsDialog(options=initial, parent=self)
        dlg.security_options_requested.connect(self.show_security_options)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            opts = strip_password_options(dlg.get_options())
            self._lectern_options = opts
            settings.set_value("lectern/options", opts)
            if pres is not None:
                pres.props["options"] = dict(opts)
                if opts.get("user_name"):
                    pres.props["user_name"] = str(opts["user_name"])
                if opts.get("initials"):
                    pres.props["initials"] = str(opts["initials"])
            self._apply_lectern_options(opts)
            self.show_status_message(safe_tr("选项设置已更新"))

    def _apply_lectern_options(self, opts: dict[str, Any]) -> None:
        """Apply the window- and app-wide Lectern options present in ``opts``.

        Slide show and text-editing options are read where they act (slide show,
        in-place text editor, spelling checker) from the saved options.
        """
        from atboffice.core.settings import AppSettings
        from atboffice.core.window_manager import WindowManager

        settings = AppSettings.get_instance()
        if "status_bar" in opts:
            self.statusBar().setVisible(bool(opts["status_bar"]))
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and hasattr(ws, "canvas_view") and "vertical_ruler" in opts:
            ws.canvas_view.set_rulers_visible(bool(opts["vertical_ruler"]))
            self._sync_ruler_check()
        if "pane_follows" in opts:
            settings.set_value("view/pane_follows_selection", bool(opts["pane_follows"]))
        if "recent_count" in opts or "show_recent" in opts:
            show = bool(opts.get("show_recent", True))
            count = max(0, int(opts.get("recent_count", 4))) if show else 0
            settings.set_value("general/recent_files_limit", count)
            WindowManager.get_instance().recent_files.set_max_items(count)
        history = getattr(self, "history", None)
        if history is not None and "max_undos" in opts:
            history.set_undo_limit(int(opts["max_undos"]))

    def open_fill_effects_dialog(self) -> None:
        import copy
        import uuid

        from atboffice.modules.presentation.dialogs import FillEffectsDialog

        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        scene = getattr(ws, "scene", None) if ws is not None else None
        selected = (
            [it for it in scene.selected_shape_items()]
            if scene is not None and hasattr(scene, "selected_shape_items")
            else []
        )
        design = (
            pres.get_design_for_slide(ws.current_slide)
            if pres is not None and ws is not None and ws.current_slide is not None
            else None
        )
        initial_fill = (
            selected[0].model.fill
            if selected
            else (ws.current_slide.bg if ws and ws.current_slide else None)
        )
        dlg = FillEffectsDialog(initial_fill=initial_fill, design=design, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            fill = dlg.get_fill()
            if (
                fill is not None
                and getattr(fill, "type", "") == "img"
                and getattr(fill, "image_path", None)
                and pres is not None
            ):
                p = Path(str(fill.image_path))
                if p.is_file():
                    ext = p.suffix.lstrip(".").lower() or "png"
                    key = f"ppt/media/fill_{uuid.uuid4().hex[:8]}.{ext}"
                    try:
                        data = p.read_bytes()
                    except OSError as exc:
                        logger.warning("Cannot read fill picture %s: %s", p, exc)
                        QMessageBox.warning(
                            self,
                            safe_tr("填充效果"),
                            safe_tr("无法读取图片文件“{0}”：{1}").format(p.name, exc),
                        )
                        return
                    pres.props.setdefault("_media_map", {})[key] = data
                    fill.image_path = key
            if selected:
                for it in selected:
                    it.model.fill = copy.deepcopy(fill)
                    it.update()
            elif ws is not None and scene is not None and ws.current_slide is not None:
                scene.set_slide_background(copy.deepcopy(fill), bool(ws.current_slide.hide_master))
            if ws is not None:
                if hasattr(ws, "_refresh_current_thumbnail") and ws.view_mode != "master":
                    ws._refresh_current_thumbnail()
                ws.content_edited.emit("fill")
            self.show_status_message(safe_tr("填充效果已配置"))
            self.set_modified(True)

    def select_all(self) -> None:
        """Select all shapes on current slide or all text in active editor."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.selectAll()
                    return
            ws.scene.select_all_shapes()
        self._sync_toolbar_states()

    def save_as_dialog(self) -> bool:
        """Prompt user with Save As dialog (never silently overwrites the current file)."""
        return self.save_file_as()

    def _wire_toolbar_widgets(self) -> None:
        """Connect toolbar combo boxes, color pickers, and menus."""
        from atboffice.ui.components.toolbar_buttons import wire_toolbar_combo

        # 1. Formatting toolbar widgets
        fmt_tb = self.toolbars.get("formatting")
        if fmt_tb:
            font_combo = fmt_tb.findChild(QComboBox, "Lectern_FontCombo")
            if font_combo:
                self.font_combo = font_combo
                wire_toolbar_combo(
                    font_combo, self._on_font_combo_changed, refocus_cb=self.focus_document
                )

            size_combo = fmt_tb.findChild(QComboBox, "Lectern_SizeCombo")
            if size_combo:
                self.size_combo = size_combo
                wire_toolbar_combo(
                    size_combo, self._on_size_combo_changed, refocus_cb=self.focus_document
                )

            font_color_btn = fmt_tb.findChild(ColorPickerButton, "Lectern_FontColorBtn")
            if font_color_btn:
                self.font_color_btn = font_color_btn
                font_color_btn.color_applied.connect(self._on_font_color_selected)

        # 2. Standard toolbar zoom combo
        std_tb = self.toolbars.get("standard")
        if std_tb:
            zoom_combo = std_tb.findChild(QComboBox, "Lectern_ZoomCombo")
            if zoom_combo:
                self.zoom_combo = zoom_combo
                wire_toolbar_combo(
                    zoom_combo, self._on_zoom_combo_changed, refocus_cb=self.focus_document
                )

        # 3. Drawing toolbar color pickers
        draw_tb = self.toolbars.get("drawing")
        if draw_tb:
            draw_fill_btn = draw_tb.findChild(ColorPickerButton, "Lectern_DrawFillColor")
            if draw_fill_btn:
                self.draw_fill_btn = draw_fill_btn
                draw_fill_btn.color_applied.connect(self._on_shape_fill_color_selected)

            draw_line_btn = draw_tb.findChild(ColorPickerButton, "Lectern_DrawLineColor")
            if draw_line_btn:
                self.draw_line_btn = draw_line_btn
                draw_line_btn.color_applied.connect(self._on_shape_line_color_selected)

            draw_font_btn = draw_tb.findChild(ColorPickerButton, "Lectern_DrawFontColor")
            if draw_font_btn:
                self.draw_font_btn = draw_font_btn
                draw_font_btn.color_applied.connect(self._on_font_color_selected)

    def _on_font_combo_changed(self, font_name: str) -> None:
        """Apply font family to selected text, table cells, or active text editor."""
        if getattr(self, "_syncing_toolbars", False):
            return
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_font_family(font_name)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.font = font_name
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _on_size_combo_changed(self, size_text: str) -> None:
        """Apply font size to selected text, table cells, or active text editor."""
        if getattr(self, "_syncing_toolbars", False):
            return
        try:
            sz = float(size_text.strip().replace("pt", ""))
        except ValueError:
            return
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_font_size(sz)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.size = sz
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _on_zoom_combo_changed(self, zoom_text: str) -> None:
        """Adjust viewport zoom level based on zoom combo selection."""
        if getattr(self, "_syncing_toolbars", False):
            return
        ws = getattr(self.presentation_view, "workspace", None)
        if not ws:
            return
        clean = zoom_text.strip().replace("%", "")
        try:
            pct = float(clean)
            scale_val = pct / 100.0
            if hasattr(ws, "set_zoom"):
                ws.set_zoom(scale_val)
        except ValueError:
            if hasattr(ws, "fit_to_window"):
                ws.fit_to_window()

    def _on_canvas_zoom_changed(self, zoom: float) -> None:
        """Synchronize zoom combobox and status bar slider when canvas zoom level changes."""
        sb = getattr(self, "status_bar", None)
        if sb is not None and getattr(sb, "zoom_control", None) is not None:
            sb.zoom_control.set_zoom(zoom)
        if getattr(self, "_syncing_toolbars", False):
            return
        if not hasattr(self, "zoom_combo") or not self.zoom_combo:
            return
        ws = getattr(self.presentation_view, "workspace", None)
        is_fit = getattr(ws, "is_auto_fit", False)
        self._syncing_toolbars = True
        try:
            if is_fit:
                self.zoom_combo.setCurrentText(safe_tr("适合比例"))
            else:
                self.zoom_combo.setCurrentText(f"{int(round(zoom * 100))}%")
        finally:
            self._syncing_toolbars = False

    def fit_to_window(self) -> None:
        """Fit presentation canvas into current workspace viewport."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and hasattr(ws, "fit_to_window"):
            ws.fit_to_window()

    def set_zoom(self, zoom: float) -> None:
        """Set zoom scale on presentation canvas."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws and hasattr(ws, "set_zoom"):
            ws.set_zoom(zoom)

    def show_zoom_dialog(self) -> None:
        """Status bar % button: pick a slide zoom percentage or Fit to Window."""
        from PySide6.QtWidgets import QInputDialog

        ws = getattr(self.presentation_view, "workspace", None)
        current_zoom = float(getattr(getattr(ws, "canvas_view", None), "zoom", 1.0) or 1.0)
        presets = ["200%", "150%", "100%", "75%", "66%", "50%", "33%", safe_tr("适合比例")]
        current = f"{round(current_zoom * 100)}%"
        if current not in presets:
            presets.insert(0, current)
        text, ok = QInputDialog.getItem(
            self, safe_tr("显示比例"), safe_tr("缩放到:"), presets, presets.index(current), True
        )
        if not ok or not text:
            return
        choice = text.strip()
        if choice in ("适合比例", safe_tr("适合比例")):
            self.fit_to_window()
            return
        clean = choice.replace("%", "").strip()
        try:
            self.set_zoom(float(clean) / 100.0)
        except ValueError:
            logger.debug("Ignoring invalid zoom input: %r", choice)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._safe_fit_to_window()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._safe_fit_to_window()

    def _safe_fit_to_window(self) -> None:
        """Fit canvas to window only when visible with non-zero viewport and without re-entrancy."""
        if getattr(self, "_is_fitting_window", False) or not self.isVisible():
            return
        ws = getattr(self.presentation_view, "workspace", None)
        if not ws or not getattr(ws, "is_auto_fit", False) or not hasattr(ws, "fit_to_window"):
            return
        canvas_view = getattr(ws, "canvas_view", None)
        if canvas_view is not None:
            vp = canvas_view.viewport()
            if vp is None or vp.width() <= 0 or vp.height() <= 0:
                return
        self._is_fitting_window = True
        try:
            ws.fit_to_window()
        finally:
            self._is_fitting_window = False

    def _on_font_color_selected(self, color_hex: str) -> None:
        """Apply font color to selected text or table cells."""
        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                    item._text_editor.set_font_color(color_hex)
                    touched = True
                elif bodies := self._selected_text_bodies(item):
                    for b in bodies:
                        self._ensure_body_run(b)
                        for p in b.paragraphs:
                            for r in p.runs:
                                r.color = color_hex
                    item.update()
                    touched = True
        self._finish_text_format(touched)

    def _on_shape_fill_color_selected(self, color_hex: str) -> None:
        """Apply background fill color to selected shapes or table cell shading."""
        from atboffice.modules.presentation.tools import table_ops

        ws = getattr(self.presentation_view, "workspace", None)
        touched = False
        if ws and ws.scene:
            for item in ws.scene.selectedItems():
                if hasattr(item, "model") and item.model:
                    if item.model.tbl:
                        n_rows, n_cols = table_ops.dims(item.model.tbl)
                        rect = getattr(item, "table_sel", None) or (
                            0,
                            0,
                            max(0, n_rows - 1),
                            max(0, n_cols - 1),
                        )
                        table_ops.apply_shading(item.model.tbl, rect, color_hex)
                        item.update()
                        touched = True
                    else:
                        from atboffice.modules.presentation.models.shape import Fill

                        item.model.fill = Fill.solid(color_hex)
                        item.update()
                        touched = True
        if touched and ws and ws.scene:
            ws.scene.contentEdited.emit()
            self.set_modified(True)

    def _on_shape_line_color_selected(self, color_hex: str) -> None:
        """Apply outline color to selected shapes, or to the borders of selected table cells."""
        from atboffice.modules.presentation.models.shape import Line
        from atboffice.modules.presentation.tools import table_ops

        ws = getattr(self.presentation_view, "workspace", None)
        items = self._selected_shape_items()
        if not items:
            return
        for item in items:
            model = item.model
            if model.tbl:
                n_rows, n_cols = table_ops.dims(model.tbl)
                rect = getattr(item, "table_sel", None) or (
                    0,
                    0,
                    max(0, n_rows - 1),
                    max(0, n_cols - 1),
                )
                table_ops.apply_borders(model.tbl, rect, "all", {"w": 1.0, "c": color_hex})
            else:
                if getattr(model, "line", None) is None:
                    model.line = Line()
                if model.line.type == "none":
                    model.line.type = "solid"
                model.line.color = color_hex
            item.update()
        if ws is not None and ws.scene is not None:
            ws.scene.contentEdited.emit()
        self.set_modified(True)

    def _sync_toolbar_states(self) -> None:
        """Synchronize toolbar toggle buttons, combos, and contextual enablement
        with current selection."""
        if not hasattr(self, "presentation_view") or not hasattr(self, "action_registry"):
            return

        ws = getattr(self.presentation_view, "workspace", None)
        tr = self._active_transition()
        if tr is not None:
            self.action_registry.set_checked("transitionOnClick", bool(getattr(tr, "click", True)))
            self.action_registry.set_checked("transitionAutoAfter", tr.after is not None)

        if ws is None or not hasattr(ws, "scene") or ws.scene is None:
            return

        selected_items = ws.scene.selectedItems()
        sel_count = len(selected_items)

        is_table = False
        is_picture = False
        is_diagram = False
        is_wordart = False
        has_group = False

        active_editor = None
        target_shape = None

        for item in selected_items:
            shape = getattr(item, "model", None)
            stype = getattr(shape, "type", "") if shape else ""
            if stype in ("table",) or (shape and getattr(shape, "tbl", None)):
                is_table = True
            elif (
                stype in ("wordart",)
                or (shape and getattr(shape, "wordart", None))
                or (shape and getattr(shape, "name", "").startswith("WordArt"))
            ):
                is_wordart = True
            elif stype in ("image", "picture", "pic") or (
                shape and getattr(shape, "media_item", None)
            ):
                is_picture = True
            elif (
                stype in ("diagram", "smartart")
                or (shape and getattr(shape, "is_diagram", False))
                or (shape and getattr(shape, "sa", None))
            ):
                is_diagram = True
            elif stype == "group":
                has_group = True
            parent = item.parentItem() if hasattr(item, "parentItem") else None
            p_shape = getattr(parent, "model", None) if parent is not None else None
            if p_shape is not None and getattr(p_shape, "sa", None):
                is_diagram = True

            if getattr(item, "is_editing_text", False) and getattr(item, "_text_editor", None):
                active_editor = item._text_editor
            if target_shape is None and shape is not None:
                target_shape = shape

        # 1. Update text formatting states (bold, italic, underline, strike, shadow, alignment)
        is_bold = False
        is_italic = False
        is_underline = False
        is_strike = False
        is_shadow = False
        align_code = "left"

        if active_editor is not None:
            from atboffice.modules.presentation.views.text_editor import PROP_TEXT_SHADOW

            cursor = active_editor.textCursor()
            fmt = cursor.charFormat()
            is_bold = fmt.fontWeight() == QFont.Weight.Bold or fmt.font().bold()
            is_italic = fmt.fontItalic()
            is_underline = fmt.fontUnderline()
            is_strike = fmt.font().strikeOut()
            is_shadow = bool(fmt.property(PROP_TEXT_SHADOW))
            block_fmt = cursor.blockFormat()
            alignment = block_fmt.alignment()
            if alignment & Qt.AlignmentFlag.AlignHCenter:
                align_code = "center"
            elif alignment & Qt.AlignmentFlag.AlignRight:
                align_code = "right"
            elif alignment & Qt.AlignmentFlag.AlignJustify:
                align_code = "justify"
            else:
                align_code = "left"
        elif target_shape and (target_shape.text or getattr(target_shape, "tbl", None)):
            tb_ref = target_shape.text
            if tb_ref is None and getattr(target_shape, "tbl", None) and selected_items:
                bodies = self._selected_table_bodies(selected_items[0])
                tb_ref = bodies[0] if bodies else None
            if tb_ref is not None and tb_ref.paragraphs:
                p0 = tb_ref.paragraphs[0]
                if p0.runs:
                    r0 = p0.runs[0]
                    is_bold = bool(r0.bold)
                    is_italic = bool(r0.italic)
                    is_underline = bool(r0.underline)
                    is_strike = bool(getattr(r0, "strike", False))
                    is_shadow = bool(getattr(r0, "shadow", False))
                algn = p0.props.get("algn", "l")
                if algn in ("ctr", "center"):
                    align_code = "center"
                elif algn in ("r", "right"):
                    align_code = "right"
                elif algn in ("just", "justify"):
                    align_code = "justify"
                else:
                    align_code = "left"

        act_b = self.action_registry.get_action("bold")
        if act_b:
            act_b.setChecked(is_bold)
        act_i = self.action_registry.get_action("italic")
        if act_i:
            act_i.setChecked(is_italic)
        act_u = self.action_registry.get_action("underline")
        if act_u:
            act_u.setChecked(is_underline)
        act_st = self.action_registry.get_action("strikethrough")
        if act_st:
            act_st.setChecked(is_strike)
        act_shd = self.action_registry.get_action("shadowText")
        if act_shd:
            act_shd.setChecked(is_shadow)

        for aid, code in [
            ("alignLeft", "left"),
            ("alignCenter", "center"),
            ("alignRight", "right"),
            ("justify", "justify"),
        ]:
            act_al = self.action_registry.get_action(aid)
            if act_al:
                act_al.setChecked(align_code == code)

        # 2. Contextual enablement rules
        act_grp = self.action_registry.get_action("group")
        if act_grp:
            act_grp.setEnabled(sel_count >= 2)
        act_ungrp = self.action_registry.get_action("ungroup")
        if act_ungrp:
            act_ungrp.setEnabled(has_group)
        act_regrp = self.action_registry.get_action("regroup")
        if act_regrp:
            act_regrp.setEnabled(bool(getattr(self, "_last_ungrouped_ids", None)))

        for aid in ("bringFront", "sendBack", "bringForward", "sendBackward", "formatObject"):
            act = self.action_registry.get_action(aid)
            if act:
                act.setEnabled(sel_count >= 1)

        for aid in (
            "alignLeft",
            "alignCenter",
            "alignRight",
            "alignTop",
            "alignMiddle",
            "alignBottom",
            "distributeH",
            "distributeV",
        ):
            act = self.action_registry.get_action(aid)
            if act and not act.isCheckable():
                act.setEnabled(sel_count >= 1)

        table_actions = [
            "tableMergeCells",
            "tableSplitCell",
            "cellTop",
            "cellMiddle",
            "cellBottom",
            "distRows",
            "distCols",
            "tableBordersAll",
            "tbl_insert_col_left",
            "tbl_insert_col_right",
            "tbl_insert_row_above",
            "tbl_insert_row_below",
            "tbl_delete_col",
            "tbl_delete_row",
            "tbl_border_all",
            "tbl_border_outside",
            "tbl_border_none",
        ]
        for aid in table_actions:
            act = self.action_registry.get_action(aid)
            if act:
                act.setEnabled(is_table)

        pic_actions = [
            "picCrop",
            "rotateLeft",
            "picMoreContrast",
            "picLessContrast",
            "picMoreBright",
            "picLessBright",
            "picReset",
            "picTransparent",
            "pic_color_mode",
            "pic_color_auto",
            "pic_color_gray",
            "pic_color_bw",
            "pic_color_washout",
            "pic_weight_075",
            "pic_weight_15",
            "pic_weight_30",
            "pic_weight_45",
            "pic_weight_60",
        ]
        for aid in pic_actions:
            act = self.action_registry.get_action(aid)
            if act:
                act.setEnabled(is_picture)

        wordart_actions = [
            "wordartEdit",
            "wordartGallery",
            "wa_format",
            "waSameHeight",
            "waVertical",
            "wa_align_left",
            "wa_align_center",
            "wa_align_right",
            "wa_align_justify",
            "wa_spacing_very_tight",
            "wa_spacing_tight",
            "wa_spacing_normal",
            "wa_spacing_loose",
            "wa_spacing_very_loose",
        ]
        for aid in wordart_actions:
            act = self.action_registry.get_action(aid)
            if act:
                act.setEnabled(is_wordart)

        diag_actions = [
            "diagramAddShape",
            "diagramAddAfter",
            "diagramAddBefore",
            "diagramAddAbove",
            "diagramAddBelow",
            "diagramPromote",
            "diagramDemote",
            "diagramMoveUp",
            "diagramMoveDown",
            "diagramReset",
            "diagramToShapes",
            "diagramTextPane",
        ]
        for aid in diag_actions:
            act = self.action_registry.get_action(aid)
            if act:
                act.setEnabled(is_diagram)

        # Drop-down buttons of the contextual toolbars (layout, colours, line styles...).
        context_on = {
            "diagram": is_diagram,
            "table": is_table,
            "picture": is_picture,
            "wordart": is_wordart,
        }
        from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton

        for tb in getattr(self, "toolbars", {}).values():
            for btn in tb.findChildren(OfficeDropDownButton):
                kind = btn.property("lectern_context")
                if kind in context_on:
                    btn.setEnabled(context_on[kind])

    def _on_workspace_content_edited(self, _kind: str = "") -> None:
        """Mark the presentation dirty and refresh slide indicators on content edits."""
        self._on_slide_changed()
        if not getattr(getattr(self, "history", None), "_restoring", False):
            super().set_modified(True)

    def _on_slide_changed(self, _index: int = 0) -> None:
        """Update slide indicator on navigation without marking dirty."""
        if hasattr(self, "lbl_status_slide"):
            ws = self.presentation_view.workspace
            curr = getattr(ws, "current_slide_index", 0) + 1
            slides = getattr(ws.presentation, "slides", [])
            total = len(slides) if slides else 1
            self.lbl_status_slide.setText(safe_tr("幻灯片 {0} / {1}", curr, total))
        self._update_status_design()
        self._refresh_layout_pane()

    def _current_design(self) -> Any | None:
        ws = getattr(getattr(self, "presentation_view", None), "workspace", None)
        if ws is None or ws.presentation is None:
            return None
        return ws.presentation.get_design_for_slide(ws.current_slide)

    def _refresh_layout_pane(self) -> None:
        """Show the current design's custom layouts in the Slide Layout pane."""
        pane = getattr(self, "slide_layout_pane", None)
        if pane is not None and is_alive(pane):
            pane.refresh_custom_layouts(self._current_design())

    def _update_status_design(self) -> None:
        """Status bar: the design template name of the current slide, as in PowerPoint."""
        label = getattr(self, "lbl_status_design", None)
        ws = getattr(self.presentation_view, "workspace", None)
        pres = getattr(self.presentation_view, "presentation", None)
        if label is None or ws is None or pres is None:
            return
        design = pres.get_design_for_slide(getattr(ws, "current_slide", None))
        name = getattr(design, "name", "") or ""
        label.setText(safe_tr(name) if name else safe_tr("默认设计模板"))

    def _sync_ruler_check(self) -> None:
        """View > Ruler shows whether the slide rulers are actually visible."""
        view = getattr(self.presentation_view.workspace, "canvas_view", None)
        act = self.action_registry.get_action("view_ruler")
        if view is not None and act is not None:
            act.setCheckable(True)
            act.setChecked(bool(getattr(view, "show_rulers", False)))

    def _on_presentation_modified(self) -> None:
        """Mark presentation as modified when slide content or layout changes."""
        self.set_modified(True)
        self._on_slide_changed()

    def _on_scene_selection_changed(self) -> None:
        """Inspect selected items on the slide scene and trigger toolbar context refresh."""
        ws = self.presentation_view.workspace
        if not hasattr(ws, "scene") or ws.scene is None:
            return
        selected_items = ws.scene.selectedItems()
        is_table = False
        is_picture = False
        is_diagram = False
        is_wordart = False

        for item in selected_items:
            shape = getattr(item, "model", None)
            stype = getattr(shape, "type", "") if shape else ""
            if stype in ("table",) or (shape and getattr(shape, "tbl", None)):
                is_table = True
            elif (
                stype in ("wordart",)
                or (shape and getattr(shape, "wordart", None))
                or (shape and getattr(shape, "name", "").startswith("WordArt"))
            ):
                is_wordart = True
            elif stype in ("image", "picture") or (shape and getattr(shape, "media_item", None)):
                is_picture = True
            elif (
                stype in ("diagram", "smartart")
                or (shape and getattr(shape, "is_diagram", False))
                or (shape and getattr(shape, "sa", None))
            ):
                is_diagram = True

        self.update_context_toolbars(
            {
                "is_table": is_table,
                "is_picture": is_picture,
                "is_diagram": is_diagram,
                "is_wordart": is_wordart,
            }
        )
        if hasattr(self, "smartart_pane") and self.smartart_pane is not None:
            if is_diagram:
                diag = self._get_active_diagram_shape()
                if diag and getattr(diag, "sa", None) and self.smartart_pane.current_shape != diag:
                    self.smartart_pane.set_diagram(diag)
        if is_diagram:
            ctx_kind = "smartart"
        elif is_picture:
            ctx_kind = "picture"
        elif is_table:
            ctx_kind = "table"
        elif is_wordart:
            ctx_kind = "wordart"
        elif selected_items:
            ctx_kind = "drawing"
        else:
            ctx_kind = None
        self.notify_selection_context(ctx_kind)
        self._sync_toolbar_states()

    def _on_left_pane_tab_changed(self, index: int) -> None:
        """Handle left pane tab change between Slides (0) and Outline (1)."""
        is_outline = index == 1
        self.update_context_toolbars({"is_outline": is_outline})
        self._sync_toolbar_states()

    @property
    def default_doc_name(self) -> str:
        """Default document name for Lectern presentations."""
        return safe_tr("未命名演示文稿")

    def update_window_title(self) -> None:
        """Set window title according to active presentation and dirty flag."""
        if self.current_file_path is not None:
            doc_name = self.current_file_path.name
        elif getattr(self, "active_template", None) is not None:
            tag = safe_tr("基于模板")
            doc_name = f"{self.default_doc_name} [{tag}: {safe_tr(self.active_template.name)}]"
        else:
            doc_name = self.default_doc_name
        number = window_ops.window_number(self)
        if number is not None:
            doc_name = f"{doc_name}:{number}"  # View > New Window, as PowerPoint titles it
        self.setWindowTitle(f"{doc_name} — {self.app_name} [*]")

    def get_file_filter(self) -> str:
        """Return file filter pattern for Lectern save/open dialogs."""
        return safe_tr(
            "所有支持的格式 (*.pptx *.pptm *.ppsx *.ppsm *.potx *.potm);;"
            "PowerPoint 演示文稿 (*.pptx *.pptm *.ppsx *.ppsm *.potx *.potm);;"
            "PowerPoint 97-2003 演示文稿 (*.ppt *.pps *.pot);;"
            "所有文件 (*.*)"
        )

    def get_save_file_filter(self) -> str:
        """Save As offers only the formats Lectern writes (no PowerPoint 97-2003)."""
        return safe_tr(
            "PowerPoint 演示文稿 (*.pptx);;"
            "启用宏的 PowerPoint 演示文稿 (*.pptm);;"
            "PowerPoint 放映 (*.ppsx);;"
            "PowerPoint 模板 (*.potx)"
        )

    @property
    def presentation(self):
        """Return the bound Presentation model."""
        return self.presentation_view.presentation

    def document_model(self) -> Any | None:
        """The Presentation this window edits, for its document session."""
        return self.presentation

    # -- Undo / redo ------------------------------------------------------------

    _HISTORY_IGNORED_ACTIONS = frozenset({"undo", "redo", "edit_undo", "edit_redo"})

    def _init_history(self) -> None:
        from atboffice.ui.shell.lectern_history import PresentationHistory

        self.history = PresentationHistory(self)
        self.presentation_view.presentation_loaded.connect(
            lambda _p: window_ops.on_presentation_loaded(self)
        )
        self.presentation_view.workspace.content_edited.connect(
            lambda kind: self.history.note_edit(kind, origin=self)
        )
        self.action_registry.action_triggered.connect(self._note_action_for_history)

    def _note_action_for_history(self, action_id: str) -> None:
        if action_id in self._HISTORY_IGNORED_ACTIONS:
            return
        action = self.action_registry.get_action(action_id)
        label = ""
        if action is not None:
            label = re.sub(r"\s*\(&?\w\)", "", action.text()).replace("&", "")
            label = label.rstrip(".…").strip()
        self.history.note_edit("action", label or None, origin=self)

    def document_widget(self) -> QWidget | None:
        ws = getattr(self.presentation_view, "workspace", None)
        return getattr(ws, "canvas_view", None)

    def focus_document(self) -> None:
        """Return focus to the active shape text editor if open, else the slide canvas."""
        ws = getattr(self.presentation_view, "workspace", None)
        canvas = getattr(ws, "canvas_view", None)
        if canvas is not None and canvas.isVisible():
            ed = canvas._active_text_editor() if hasattr(canvas, "_active_text_editor") else None
            canvas.setFocus()
            if ed is not None:
                ed.setFocus()
            return
        super().focus_document()

    def document_statistics(self) -> dict[str, int]:
        """Slide, paragraph and word counts for File > Properties."""
        pres = getattr(self, "presentation", None)
        slides = list(getattr(pres, "slides", []) or [])
        paragraphs = words = chars = chars_ns = 0

        def walk(shapes: list[Any]) -> None:
            nonlocal paragraphs, words, chars, chars_ns
            for sh in shapes:
                text = getattr(sh, "text", None)
                for para in getattr(text, "paragraphs", []) or []:
                    line = "".join(getattr(r, "text", "") or "" for r in para.runs)
                    if line.strip():
                        paragraphs += 1
                    words += len(line.split())
                    chars += len(line)
                    chars_ns += len("".join(line.split()))
                walk(getattr(sh, "kids", None) or [])

        for slide in slides:
            walk(slide.shapes)
        return {
            "slides": len(slides),
            "pages": len(slides),
            "paragraphs": paragraphs,
            "words": words,
            "characters_with_spaces": chars,
            "characters_no_spaces": chars_ns,
        }

    def undo_service(self) -> Any | None:
        history = getattr(self, "history", None)
        return history.service if history is not None else None

    def flush_pending_edits(self) -> None:
        """Put text still being typed into the deck and record pending edits (#708).

        Runs before every command, so a command never overwrites or loses the
        text of a shape or table cell that is open for editing.
        """
        scene = getattr(
            getattr(getattr(self, "presentation_view", None), "workspace", None), "scene", None
        )
        editing = bool(
            scene is not None
            and hasattr(scene, "has_active_text_editing")
            and scene.has_active_text_editing()
        )
        if editing:
            try:
                scene.sync_active_text_editing()
            except Exception:
                logger.exception("Could not write in-progress shape text into the deck")
        history = getattr(self, "history", None)
        if history is not None:
            if editing and not history._pending:
                history.note_edit("canvas")
            history.flush()
        self._sync_session_selection()

    # -- Document session (#707) --------------------------------------------------

    def ensure_session(self) -> Any | None:
        """The document session, bound to this window's history.

        A Lectern command then edits the deck shown here, its undo step lands in
        this window's history next to the person's own, and undoing it reloads
        the view.
        """
        session = super().ensure_session()
        history = getattr(self, "history", None)
        bind = getattr(session, "bind_view", None)
        if (
            bind is not None
            and history is not None
            and getattr(session, "view_host", None) is not history
        ):
            bind(history)
            self._sync_session_selection()
        return session

    def _sync_session_selection(self) -> None:
        """Copy the current slide and selected shapes into the session's selection."""
        session = getattr(self, "_session", None)
        selection = getattr(session, "selection", None)
        ws = getattr(getattr(self, "presentation_view", None), "workspace", None)
        if selection is None or ws is None or not hasattr(selection, "slide_index"):
            return
        selection.slide_index = int(getattr(ws, "current_slide_index", 0) or 0)
        scene = getattr(ws, "scene", None)
        items = scene.selected_shape_items() if hasattr(scene, "selected_shape_items") else []
        selection.shape_ids = [
            str(item.model.id) for item in items if getattr(item, "model", None) is not None
        ]

    def run_command(
        self, name: str, params: dict[str, Any] | None = None, *, refresh: bool = True
    ) -> Any:
        """Run a ``lectern.*`` command on this window's deck, as the person's edit (#711).

        Dialogs and panes hand over parameters and the window sends them through
        the command bus, the path an agent's edit takes: one undo step in this
        window's history, then the panes are redrawn from the deck (a caller
        that redraws just what changed passes ``refresh=False``). A refused
        command shows its reason in the status bar. Returns the
        ``CommandResult``, or ``None`` when the window has no session.
        """
        from atboffice.control.commands import get_command_bus
        from atboffice.control.session import ORIGIN_UI

        session = self.ensure_session()
        if session is None:
            return None
        result = get_command_bus().execute(
            session.session_id, name, dict(params or {}), origin=ORIGIN_UI
        )
        if result.ok:
            if refresh:
                self.refresh_after_external_change()
            self.set_modified(True)
        elif result.error is not None:
            self.show_status_message(result.error.message)
        return result

    def _slide_index_holding(self, shape: Any) -> int | None:
        """The index of the slide whose shapes (group members included) hold ``shape``."""
        from atboffice.modules.presentation.models.shape import iter_shapes

        ws = getattr(self.presentation_view, "workspace", None)
        if ws is not None and getattr(ws, "view_mode", "normal") == "master":
            return None
        for index, slide in enumerate(self.presentation.slides):
            if any(sh is shape for sh in iter_shapes(slide.shapes)):
                return index
        return None

    def refresh_after_external_change(self) -> None:
        """Redraw every pane after an agent or script changed the deck."""
        ws = getattr(getattr(self, "presentation_view", None), "workspace", None)
        if ws is None:
            return
        selection = getattr(getattr(self, "_session", None), "selection", None)
        index = getattr(selection, "slide_index", None)
        ws.refresh_from_model(index if isinstance(index, int) else None)
        self._refresh_layout_pane()
        history = getattr(self, "history", None)
        if history is not None:
            history.refresh_others(self)

    def set_modified(self, modified: bool) -> None:
        super().set_modified(modified)
        history = getattr(self, "history", None)
        if modified and history is not None:
            history.note_edit(origin=self)
        if history is not None:
            window_ops.share_document_state(self)

    def show_modified(self, modified: bool) -> None:
        """Show the saved state another window on this deck has."""
        super().set_modified(modified)

    def maybe_save_prompt(self) -> bool:
        """Ask to save, unless another window still shows this deck (New Window)."""
        return bool(window_ops.other_windows(self)) or super().maybe_save_prompt()

    def cleanup_resources(self) -> None:
        """Cancel pending history snapshots before base window teardown."""
        window_ops.leave_deck(self)
        history = getattr(self, "history", None)
        if history is not None and hasattr(history, "cancel_pending"):
            history.cancel_pending()
        reader = getattr(self, "_design_reader", None)
        self._pending_design_import = None
        if reader is not None and is_alive(reader) and reader.isRunning():
            # Its result has nowhere to go; let the read finish before the window goes.
            reader.wait()
        super().cleanup_resources()

    def _apply_template_result(self, result: Any) -> None:
        """Apply generated template Presentation model to presentation view."""
        if result is not None:
            from atboffice.modules.presentation.models.presentation import Presentation

            if isinstance(result, Presentation):
                self.presentation_view.load_presentation(result)

    def new_file(self) -> bool:
        """Create a new blank presentation document."""
        if window_ops.other_windows(self):  # they keep the deck, unsaved changes too
            window_ops.leave_deck(self)
            self.show_modified(False)
        if not super().new_file():
            return False
        from atboffice.modules.presentation.models.presentation import Presentation

        self.presentation_view.load_presentation(Presentation.create_new())
        return True

    def recovery_snapshot(self) -> Callable[[Path], None] | None:
        """Copy the presentation so its autosave draft is written off the UI thread."""
        from atboffice.model.formats import WriteOptions, get_format_registry
        from atboffice.modules.presentation.io.adapters import PPTX_ADAPTER_ID

        adapter = get_format_registry().get(PPTX_ADAPTER_ID)
        if adapter is None:
            return None
        # Text typed into an open in-place editor belongs in the draft.
        ws = getattr(self.presentation_view, "workspace", None)
        scene = getattr(ws, "scene", None)
        if scene is not None and hasattr(scene, "sync_active_text_editing"):
            scene.sync_active_text_editing()
        self._flush_outline_edits()
        presentation = copy.deepcopy(self.presentation)

        def write(path: Path) -> None:
            # Drafts are plain .pptx packages whatever the draft file is called.
            adapter.write(presentation, path, WriteOptions(extras={"format": "pptx"}))

        return write

    def _flush_outline_edits(self) -> None:
        """Apply outline text still waiting for its typing pause before it is written."""
        ws = getattr(self.presentation_view, "workspace", None)
        outline = getattr(ws, "outline_editor", None)
        if outline is not None:
            outline.flush_pending_edits()

    def do_save(self, path: Path) -> bool:
        """Serialize Lectern presentation to destination path."""
        from atboffice.model.formats import WriteOptions
        from atboffice.modules.presentation.io.adapters import writer_for

        path.parent.mkdir(parents=True, exist_ok=True)
        ext = path.suffix.lower()
        # PowerPoint 97-2003 (.ppt/.pps/.pot) has no writer: UnsupportedSaveFormatError
        # below tells the person so and which formats to use instead.
        adapter = writer_for(path)
        if adapter is not None:
            # Text typed into an open in-place editor must reach the file (and drafts)
            # without ending the user's editing session.
            ws = getattr(self.presentation_view, "workspace", None)
            scene = getattr(ws, "scene", None)
            if scene is not None and hasattr(scene, "sync_active_text_editing"):
                scene.sync_active_text_editing()
            self._flush_outline_edits()

            if not self.confirm_compatibility_losses(getattr(self.presentation, "losses", None)):
                return False
            adapter.write(self.presentation, path, WriteOptions(extras={"format": ext}))
            return True
        raise UnsupportedSaveFormatError(ext)

    def do_open(self, path: Path) -> bool:
        """Parse and load Lectern presentation from disk with transactional rollback."""
        self._cleanup_active_editing_and_overlays()

        if path.stat().st_size == 0:
            from atboffice.modules.presentation.models.presentation import Presentation

            candidate_pres = Presentation.create_new()
            self.presentation_view.load_presentation(candidate_pres)
            return True

        # 1. Check if legacy or disguised binary presentation
        self.check_legacy_or_disguised_file(path, "lectern")

        # 2. Check for encrypted package
        decrypted_bytes, is_enc = self.try_decrypt_if_encrypted(path)

        # 3. Parse into candidate presentation
        from atboffice.modules.presentation.io.adapters import read_presentation, reader_for

        candidate_pres = None
        if is_enc or reader_for(path) is not None:
            source = decrypted_bytes if is_enc and decrypted_bytes is not None else None
            candidate_pres = read_presentation(path, source=source).model
        else:
            return False

        if candidate_pres is None:
            return False

        # 4. Transactional UI binding with rollback
        old_pres = self.presentation_view.presentation
        try:
            self.presentation_view.load_presentation(candidate_pres)
        except Exception as bind_err:
            try:
                self.presentation_view.load_presentation(old_pres)
            except Exception:
                logger.debug(
                    "Could not restore the previous presentation after a failed load", exc_info=True
                )
            raise bind_err

        return True

    def _cleanup_active_editing_and_overlays(self) -> None:
        """Close active text editor, comment cards, or running slideshow before opening."""
        ws = getattr(self.presentation_view, "workspace", None)
        if ws is None:
            return
        active_show = getattr(ws, "_active_slideshow", None)
        if active_show is not None:
            try:
                active_show.end_show(prompt_ink=False)
            except Exception:
                logger.debug("Could not end the running slide show", exc_info=True)
            ws._active_slideshow = None
        canvas_view = getattr(ws, "canvas_view", None)
        if canvas_view is not None and getattr(canvas_view, "_active_card", None) is not None:
            try:
                canvas_view._active_card.close()
            except Exception:
                logger.debug("Could not close the active card", exc_info=True)
            canvas_view._active_card = None
        scene = getattr(ws, "scene", None)
        if scene is not None and hasattr(scene, "finish_active_text_editing"):
            scene.finish_active_text_editing(commit=False)

    def _setup_toolbars(self) -> None:
        """Initialize PowerPoint 2003 Luna 10 toolbars cluster."""
        self.toolbars: dict[str, OfficeToolBar] = build_lectern_toolbars(self, self.action_registry)

        # Row 1: Standard toolbar
        if "standard" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["standard"])

        # Row 2: Formatting toolbar
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        if "formatting" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["formatting"])

        # Row 3: Drawing and presentation toolbars
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        for name in [
            "drawing",
            "outlining",
            "sorter",
            "master",
            "diagram",
            "tables",
            "picture",
            "wordart",
        ]:
            if name in self.toolbars:
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars[name])

        # Backward compatibility aliases
        self.toolbar_standard = self.toolbars["standard"]
        self.toolbar_presentation = self.toolbars["sorter"]
        self.act_bold = self.action_registry.get_action("bold")
        self.act_italic = self.action_registry.get_action("italic")
        self.act_underline = self.action_registry.get_action("underline")

        # Default display modes for all 10 toolbars
        self.toolbar_modes: dict[str, bool | str] = {
            "standard": True,
            "formatting": True,
            "drawing": True,
            "sorter": False,
            "master": False,
            "outlining": False,
            "diagram": "auto",
            "tables": "auto",
            "picture": "auto",
            "wordart": "auto",
        }

        # Apply initial contextual visibility
        self.update_context_toolbars({})
        self.connect_toolbar_toggle_actions()
        self._wire_toolbar_widgets()
        self._sync_toolbar_states()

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
        ctx = context or {}
        view_mode = ctx.get("view_mode", getattr(self.presentation_view, "view_mode", "normal"))

        for name, mode in self.toolbar_modes.items():
            tb = self.toolbars.get(name)
            if tb is None:
                continue

            if view_mode == "sorter":
                # In sorter view, only sorter and standard are visible
                target_visible = name in ("sorter", "standard")
            elif view_mode == "master":
                # In master view, master toolbar is visible along with standard, formatting, drawing
                if name == "master":
                    target_visible = True
                elif name == "sorter":
                    target_visible = False
                elif mode is True:
                    target_visible = True
                elif mode is False:
                    target_visible = False
                else:  # "auto"
                    target_visible = self._resolve_auto_context(name, ctx)
            else:
                # Normal view mode
                if name in ("sorter", "master"):
                    target_visible = False
                elif mode is True:
                    target_visible = True
                elif mode is False:
                    target_visible = bool(ctx.get("is_outline")) if name == "outlining" else False
                else:  # "auto"
                    target_visible = self._resolve_auto_context(name, ctx)

            if self.is_ribbon_mode():
                self._classic_toolbar_visibility[name] = target_visible
                if not tb.isHidden():
                    tb.setVisible(False)
            elif tb.isHidden() == target_visible:
                tb.setVisible(target_visible)

        ribbon = getattr(self, "_ribbon_bar", None)
        if ribbon is not None:
            ribbon.refresh_context()

    def _resolve_auto_context(self, name: str, ctx: dict[str, Any]) -> bool:
        if name == "tables":
            return bool(ctx.get("is_table"))
        elif name == "picture":
            return bool(ctx.get("is_picture"))
        elif name == "diagram":
            return bool(ctx.get("is_diagram"))
        elif name == "wordart":
            return bool(ctx.get("is_wordart"))
        elif name == "outlining":
            return bool(ctx.get("is_outline"))
        return False

    def add_new_slide(self) -> None:
        """Insert a slide after the current one, with its layout and design (Ctrl+M)."""
        self.presentation_view.workspace.new_slide_after_current()
        from atboffice.modules.presentation.options import lectern_option

        if bool(lectern_option("layout_pane_on_new")):
            self.open_slide_layout_pane()

    def duplicate_slide(self) -> None:
        """Insert > Duplicate Slide: copy the selected slides after the last of them."""
        self.presentation_view.workspace.duplicate_selected_slides()

    def delete_slide(self) -> None:
        """Edit > Delete Slide: delete the selected slides (one always remains)."""
        if not self.presentation_view.workspace.delete_selected_slides():
            self.show_status_message(safe_tr("演示文稿至少要保留一张幻灯片"))

    def start_slideshow(self) -> None:
        """Start presentation slideshow from the beginning."""
        self.presentation_view.start_slideshow(from_current=False, fullscreen=True)

    def start_slideshow_current(self) -> None:
        """Start presentation slideshow from the current slide."""
        self.presentation_view.start_slideshow(from_current=True, fullscreen=True)

    #: Insert commands that place an object on the slide canvas.
    _CANVAS_INSERT_ACTIONS: tuple[str, ...] = (
        "insertChart",
        "insertTable",
        "tbl_insert_table",
        "insertAudio",
        "insertVideo",
        "insert_picture",
        "pic_insert",
        "draw_insertPicture",
        "insertClipArt",
        "insert_clipart",
        "insertWordArt",
        "insert_wordart",
        "draw_insertWordArt",
        "wa_insert",
        "insertDiagram",
        "draw_insertDiagram",
        "insert_shape",
        "insert_symbol",
        "insertComment",
        "textBox",
    )

    def _route_insert_commands_to_canvas(self) -> None:
        """Insert commands in Slide Sorter or Notes Page switch to Normal view first.

        Otherwise they would act on the hidden slide canvas.
        """
        for aid in self._CANVAS_INSERT_ACTIONS:
            spec = self.action_registry.get_spec(aid)
            handler = spec.handler if spec is not None else None
            if handler is None:
                continue

            def routed(h: Callable[[], Any] = handler) -> Any:
                if self.presentation_view.view_mode in ("sorter", "notes"):
                    self.set_view_mode("normal")
                return h()

            self.action_registry.set_handler(aid, routed)

    def set_view_mode(self, mode: str) -> None:
        """Switch workspace view mode (normal, sorter, notes, master, handout/notes master)."""
        self.presentation_view.set_view_mode(mode)
        self._sync_view_mode_ui(self.presentation_view.view_mode)
        self._refresh_layout_pane()

    def _sync_view_mode_ui(self, mode: str) -> None:
        """Keep menu checks, status bar buttons, toolbars and ribbon synced to view mode."""
        for aid, target in (
            ("viewNormal", "normal"),
            ("view_normal", "normal"),
            ("viewSorter", "sorter"),
            ("viewNotesPage", "notes"),
            ("viewReading", "reading"),
            ("viewMaster", "master"),
            ("view_handout_master", "handout_master"),
            ("view_notes_master", "notes_master"),
        ):
            act = self.action_registry.get_action(aid)
            if act:
                act.setChecked(mode == target)

        if hasattr(self, "act_view_normal") and self.act_view_normal:
            self.act_view_normal.setChecked(mode == "normal")
        if hasattr(self, "act_view_sorter") and self.act_view_sorter:
            self.act_view_sorter.setChecked(mode == "sorter")
        if hasattr(self, "act_view_notes") and self.act_view_notes:
            self.act_view_notes.setChecked(mode == "notes")
        if hasattr(self, "act_view_master") and self.act_view_master:
            self.act_view_master.setChecked(mode == "master")

        # Sync status bar buttons
        if hasattr(self, "btn_view_normal") and self.btn_view_normal:
            self.btn_view_normal.setChecked(mode == "normal")
        if hasattr(self, "btn_view_sorter") and self.btn_view_sorter:
            self.btn_view_sorter.setChecked(mode == "sorter")
        if hasattr(self, "btn_view_notes") and self.btn_view_notes:
            self.btn_view_notes.setChecked(mode == "notes")

        self.update_context_toolbars({"view_mode": mode})
        self._sync_toolbar_states()

    def render_to_printer(
        self,
        printer: QPrinter,
        mode: str | None = None,
        grayscale: bool = False,
    ) -> None:
        """Print / preview / PDF using the current print options (File > Print What)."""
        import dataclasses

        from atboffice.modules.presentation.printing import render_presentation

        options = dataclasses.replace(self.print_options)
        if mode is not None:
            options.what = mode
        if grayscale:
            options.color = "grayscale"
        if not options.title:
            options.title = (
                self.current_file_path.stem if self.current_file_path else self.default_doc_name
            )
        ws = getattr(self.presentation_view, "workspace", None)
        cur_slide_idx = getattr(ws, "current_slide_index", None) if ws is not None else None
        sel_indices: list[int] | None = None
        sorter = getattr(ws, "sorter_view", None) if ws is not None else None
        if sorter is not None and hasattr(sorter, "get_selected_indices"):
            sel_indices = list(sorter.get_selected_indices())
        render_presentation(
            printer,
            self.presentation_view.presentation,
            options,
            current_slide_index=cur_slide_idx,
            selected_slide_indices=sel_indices,
        )

    @property
    def print_options(self) -> Any:
        from atboffice.modules.presentation.printing import PresentationPrintOptions

        opts = getattr(self, "_print_options", None)
        if opts is None:
            opts = self._print_options = PresentationPrintOptions()
        return opts

    def print_preview_extras(self, panel: Any) -> None:
        """PowerPoint 2003 preview controls: Print What, Color/Grayscale, Frame, Hidden."""
        from PySide6.QtWidgets import QCheckBox, QComboBox

        from atboffice.modules.presentation.printing import (
            HANDOUT_COUNTS,
            effective_handout_per_page,
        )

        opts = self.print_options
        what = QComboBox()
        what.setObjectName("printWhatCombo")
        # Item data are plain strings ("handouts:4"): tuples do not survive QVariant.
        choices: list[tuple[str, str]] = [(safe_tr("幻灯片"), "slides")]
        choices += [
            (safe_tr("讲义（每页 {0} 张幻灯片）").format(n), f"handouts:{n}")
            for n in HANDOUT_COUNTS
        ]
        choices += [(safe_tr("备注页"), "notes"), (safe_tr("大纲视图"), "outline")]
        for label, data in choices:
            what.addItem(label, data)
        effective_per = effective_handout_per_page(self.presentation_view.presentation, opts)
        current = f"handouts:{effective_per}" if opts.what == "handouts" else opts.what
        what.setCurrentIndex(max(0, what.findData(current)))
        what.setToolTip(safe_tr("打印内容"))

        color = QComboBox()
        color.setObjectName("printColorCombo")
        for label, key in (
            (safe_tr("颜色"), "color"),
            (safe_tr("灰度"), "grayscale"),
            (safe_tr("纯黑白"), "bw"),
        ):
            color.addItem(label, key)
        color.setCurrentIndex(max(0, color.findData(opts.color)))
        color.setToolTip(safe_tr("颜色/灰度"))

        frame = QCheckBox(safe_tr("幻灯片加框"))
        frame.setObjectName("printFrameCheck")
        frame.setChecked(opts.frame_slides)
        hidden = QCheckBox(safe_tr("打印隐藏幻灯片"))
        hidden.setObjectName("printHiddenCheck")
        hidden.setChecked(opts.print_hidden)

        def apply() -> None:
            kind, _sep, per = str(what.currentData() or "slides").partition(":")
            opts.what = kind
            if per:
                opts.per_page = int(per)
            opts.color = color.currentData()
            opts.frame_slides = frame.isChecked()
            opts.print_hidden = hidden.isChecked()
            panel.refresh()

        what.currentIndexChanged.connect(lambda _i: apply())
        color.currentIndexChanged.connect(lambda _i: apply())
        frame.toggled.connect(lambda _c: apply())
        hidden.toggled.connect(lambda _c: apply())
        for w in (what, color, frame, hidden):
            panel.add_extra_widget(w)

    def retranslate_ui(self) -> None:
        """Update localized UI strings when application language changes."""
        super().retranslate_ui()
        if hasattr(self, "action_registry") and self.action_registry:
            self.action_registry.retranslate_ui(safe_tr)
        if hasattr(self, "toolbars") and self.toolbars:
            retranslate_lectern_toolbars(self.toolbars, safe_tr)
        if hasattr(self, "presentation_view"):
            self.presentation_view.retranslate_ui()
        if hasattr(self, "menu_bar"):
            self.menu_bar.retranslate_ui()
        if hasattr(self, "status_bar") and hasattr(self.status_bar, "retranslate_ui"):
            self.status_bar.retranslate_ui()
        for name in ("btn_view_normal", "btn_view_sorter", "btn_view_notes", "btn_view_show"):
            btn = getattr(self, name, None)
            if btn is not None and btn.property("tr_tip"):
                btn.setToolTip(safe_tr(str(btn.property("tr_tip"))))
        if hasattr(self, "lbl_status_design") and self.lbl_status_design:
            self._update_status_design()
        if hasattr(self, "slide_layout_pane") and self.slide_layout_pane:
            self.slide_layout_pane.retranslate_ui()
        if hasattr(self, "slide_design_pane") and self.slide_design_pane:
            self.slide_design_pane.retranslate_ui()
        if hasattr(self, "color_schemes_pane") and self.color_schemes_pane:
            self.color_schemes_pane.retranslate_ui()
        if hasattr(self, "animation_schemes_pane") and self.animation_schemes_pane:
            self.animation_schemes_pane.retranslate_ui()
        if hasattr(self, "research_pane") and self.research_pane:
            reg_dock = getattr(self.task_pane_dock, "_registry", {})
            if "research" in reg_dock:
                reg_dock["research"].title = safe_tr("信息检索")
            self.research_pane.retranslate_ui()


class _DesignFileReader(QThread):
    """Reads a presentation or template for its designs off the UI thread."""

    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.path = path

    def run(self) -> None:
        # The adapter is resolved and read here, on the worker thread.
        from atboffice.modules.presentation.io.adapters import read_presentation

        try:
            self.loaded.emit(read_presentation(self.path).model)
        except Exception as exc:
            logger.exception("Could not read design template %s", self.path)
            self.failed.emit(safe_tr("无法读取“{0}”：{1}").format(self.path.name, exc))
