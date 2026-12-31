# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire dedicated word-processing window with Word 2003 Luna menus and toolbars."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QComboBox, QDialog, QMenu, QMessageBox, QWidget

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.core.fault_guard import guard_qt_slot, safe_single_shot
from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.core.search import SearchController, WriterSearchAdapter
from atboffice.drawing.shape_gallery import GALLERY_SHAPES
from atboffice.modules.writer.commands._common import doc_range, run_props_at
from atboffice.modules.writer.commands.insert import bookmark_names
from atboffice.modules.writer.commands.links import link_at
from atboffice.modules.writer.dialogs import (
    AutoCorrectDialog,
    AutoSummarizeDialog,
    BookmarkDialog,
    BreakDialog,
    CaptionDialog,
    ChangeCaseDialog,
    CrossRefDialog,
    DateTimeDialog,
    DeleteCellsDialog,
    DocumentThemeDialog,
    DropCapDialog,
    EnvelopesLabelsDialog,
    FieldDialog,
    FootnoteDialog,
    HyperlinkDialog,
    HyphenationDialog,
    IndexTablesDialog,
    InsertCellsDialog,
    LetterWizardDialog,
    PageNumbersDialog,
    QuireOptionsDialog,
    SplitCellsDialog,
    SymbolDialog,
    TableAutoFormatDialog,
    TableFormulaDialog,
    TableSortDialog,
    TextDirectionDialog,
    WatermarkDialog,
)
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models import protection
from atboffice.modules.writer.models.document import ilen, sections
from atboffice.modules.writer.models.revision import is_tracking
from atboffice.modules.writer.models.styles import (
    resolve_p_props_readonly,
    resolve_r_props_readonly,
)
from atboffice.modules.writer.models.table import set_cell_borders
from atboffice.modules.writer.view import WriterView
from atboffice.modules.writer.views import (
    CloseFullScreenBar,
    QuireNavDock,
    ViewMode,
    doc_actions,
    table_handles,
)
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.object_menus import shape_gallery_menu
from atboffice.ui.components.office_status_bar import OfficeStatusBar
from atboffice.ui.components.ribbon_bar import refresh_mirrored_combos
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.dialogs.find_replace_dialog import FindReplaceDialog
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.base_window import BaseOfficeWindow, UnsupportedSaveFormatError
from atboffice.ui.shell.mac_menu import MacMenuBar, setup_mac_menu
from atboffice.ui.shell.quire_layout_tools import selected_objects
from atboffice.ui.shell.quire_ribbon_commands import (
    sync_table_layout_checks,
    sync_table_options,
)
from atboffice.ui.shell.quire_table_tools import run_ribbon_syncs, sync_cell_alignment
from atboffice.ui.shell.quire_toolbars import (
    ZOOM_FIT_ITEMS,
    build_quire_toolbars,
    retranslate_quire_toolbars,
)
from atboffice.ui.shell.quire_window_ops import (
    leave_document,
    other_windows,
    share_document_state,
    window_number,
)

logger = logging.getLogger(__name__)


class QuireWindow(BaseOfficeWindow):
    """Dedicated word-processing window embedding WriterView with Word 2003 styling."""

    recovery_suffix = ".docx"

    def __init__(
        self,
        file_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self.app_name = "ATBOffice Quire"
        self.app_type = "quire"
        super().__init__(parent)
        self.resize(1360, 840)
        self._syncing_toolbars: bool = False
        self._zoom_fit: str | None = None  # "page_width" / "whole_page" while a fit is active
        self._print_canvas: Any = None  # canvas to print instead of the document's
        self._fitting_zoom = False

        # 1. Embed WriterView first so canvas is ready for action registration
        self.writer_view = WriterView(parent=self)
        self.setCentralWidget(self.writer_view)

        # 2. Action Registry command bus
        self.action_registry = ActionRegistry(self)

        # Search Controller & Adapter
        self.search_controller = SearchController(self)
        self.search_adapter = WriterSearchAdapter(
            doc=self.writer_view.canvas_view.doc,
            caret_controller=self.writer_view.canvas_view.controller,
            writer_view=self.writer_view,
        )
        self.search_controller.set_adapter(self.search_adapter)
        self._find_replace_dialog: FindReplaceDialog | None = None

        # 3. Setup native macOS menu bar
        self.menu_bar: MacMenuBar = setup_mac_menu(self)

        # 4. Initialize universal TaskPaneDock
        self.init_task_pane_dock(safe_tr("文档"))
        self._setup_quire_task_panes()

        # Initialize Quire Left Navigation Dock (Document Map & Thumbnails)
        self.nav_dock = QuireNavDock(
            doc=self.writer_view.canvas_view.doc,
            canvas_view=self.writer_view.canvas_view,
            controller=self.writer_view.canvas_view.controller,
            parent=self,
        )
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.nav_dock)
        self.nav_dock.hide()
        self.nav_dock.visibilityChanged.connect(self._on_nav_dock_visibility_changed)
        self.nav_dock.doc_map_pane.heading_selected.connect(self.writer_view.scroll_to_paragraph)
        self.nav_dock.thumbnails_pane.page_selected.connect(self.writer_view.scroll_to_page)
        # Document Map and Thumbnails follow New, Open and any document replacement (Q44).
        self.writer_view.canvas_view.document_replaced.connect(self._on_document_replaced)

        # Initialize Floating Full Screen Bar
        self.fullscreen_bar = CloseFullScreenBar(parent=self)
        self.fullscreen_bar.close_full_screen_requested.connect(self.exit_full_screen)
        self.fullscreen_bar.hide()
        self._is_fullscreen_mode: bool = False
        self._prev_view_mode: ViewMode = ViewMode.PRINT
        self._saved_toolbars_visible: list[tuple[Any, bool]] = []

        # Wire view mode and reading toolbar signals
        self.writer_view.view_mode_changed.connect(self._on_view_mode_changed)
        self.writer_view.reading_toolbar.toggle_doc_map_requested.connect(self.toggle_document_map)
        self.writer_view.reading_toolbar.toggle_thumbnails_requested.connect(self.toggle_thumbnails)
        self.writer_view.reading_toolbar.find_requested.connect(self.open_find_dialog)
        self.writer_view.reading_toolbar.research_requested.connect(self.open_research)

        # Ribbon boxes that follow the caret: (widget, function that updates it).
        self.ribbon_syncs: list[tuple[Any, Callable[[], None]]] = []
        self.action_registry.set_session_provider(self._command_session_id)
        self.action_registry.action_triggered.connect(self._after_command_action)

        # 5. Setup Office 2003 Luna toolbars
        self._setup_toolbars()
        self._bind_action_handlers()
        # Word 2010 Ribbon commands Quire had no control for (#754).
        from atboffice.ui.shell.quire_ribbon_commands import install_quire_ribbon_commands

        self.side_by_side = install_quire_ribbon_commands(self)
        self._setup_quire_context_pane()

        # 5. Connect document modifications and caret/selection to listeners
        self.writer_view.canvas_view.controller.document_modified.connect(
            self._on_document_modified
        )
        self.writer_view.canvas_view.float_selected.connect(self._on_quire_float_selected)
        self.writer_view.canvas_view.float_selected.connect(lambda _item: run_ribbon_syncs(self))
        self.writer_view.canvas_view.table_tool_changed.connect(self._on_table_tool_changed)
        for aid in ("drawTable", "eraser"):
            act = self.action_registry.get_action(aid)
            if act is not None:
                act.setCheckable(True)
        # Caret moves refresh toolbars/context immediately. Selection-only changes are
        # coalesced into one deferred refresh, which a caret move in the same
        # keystroke cancels, so each edit syncs the toolbars once instead of 2-3 times.
        self._caret_ui_timer = QTimer(self)
        self._caret_ui_timer.setSingleShot(True)
        self._caret_ui_timer.setInterval(0)
        self._caret_ui_timer.timeout.connect(self._flush_caret_ui_sync)
        self.writer_view.canvas_view.caret_moved.connect(self._on_caret_moved)
        self.writer_view.canvas_view.controller.selection_changed.connect(
            self._schedule_caret_ui_sync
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

            def_family, def_size = get_app_settings().get_default_font()
            doc = self.writer_view.canvas_view.doc
            if "r_pr" in doc.defaults and doc.defaults["r_pr"] is not None:
                doc.defaults["r_pr"].font = def_family
                doc.defaults["r_pr"].sz = float(def_size)
            normal_style = doc.styles.get("Normal") if doc.styles else None
            if normal_style is not None and normal_style.r_pr is not None:
                normal_style.r_pr.font = def_family
                normal_style.r_pr.sz = float(def_size)
            self.update_window_title()

        self.set_modified(False)
        self._sync_toolbar_states()
        self.attach_undo_history()
        self.bind_undo_service()
        self._setup_status_bar()
        self.menu_bar.retranslate_ui()
        # Menus and toolbars offer only the commands this window implements.
        self.action_registry.hide_unhandled_actions()
        if self.is_ribbon_mode():
            self._sync_theme_chrome(self.current_theme, self.current_style)

    def build_ribbon_spec(self) -> Any:
        """Lazily build the declarative Paper 2016 Ribbon specification for Quire."""
        from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec

        return build_quire_ribbon_spec(self)

    # -- status bar ------------------------------------------------------------

    def _setup_status_bar(self) -> None:
        """Word 2003/2010 status bar: page, section, words, language, view buttons and zoom."""
        sb = OfficeStatusBar(self)
        self.setStatusBar(sb)
        self.status_bar = sb
        sb.add_field("page", min_width=60)
        sb.add_field("section", min_width=50)
        sb.add_field("page_of", min_width=40)
        sb.add_field("at", min_width=80)
        sb.add_field("col", min_width=60)
        sb.add_field(
            "words",
            min_width=70,
            on_click=self.writer_view.open_word_count_dialog,
            tooltip="单击查看字数统计",
        )
        sb.add_field(
            "lang",
            min_width=64,
            on_click=self.open_language_dialog,
            tooltip="单击选择语言",
        )
        # Word 2010's Insert/Overtype indicator sits with the left-hand fields; a click
        # toggles it like the Insert key. Kept off the permanent side so the view
        # buttons and zoom slider keep their room in a narrow window (#754).
        sb.add_field(
            "ovr",
            min_width=30,
            on_click=self._toggle_overtype_from_status,
            tooltip="单击在插入和改写模式之间切换",
        )
        # Message area after the fields, as in Word.
        sb.removeWidget(sb.lbl_message)
        sb.addWidget(sb.lbl_message, 1)
        sb.lbl_message.show()
        sb.add_field("trk", "TRK", permanent=True)
        sb.add_view_buttons(
            [
                (
                    "print",
                    "printView",
                    "页面视图",
                    lambda: self.switch_view_mode(ViewMode.PRINT),
                    True,
                ),
                (
                    "reading",
                    "read",
                    "阅读版式",
                    lambda: self.switch_view_mode(ViewMode.READING),
                    True,
                ),
                ("web", "webView", "Web 版式", lambda: self.switch_view_mode(ViewMode.WEB), True),
                (
                    "outline",
                    "outlineView",
                    "大纲视图",
                    lambda: self.switch_view_mode(ViewMode.OUTLINE),
                    True,
                ),
                (
                    "normal",
                    "normalView",
                    "普通视图",
                    lambda: self.switch_view_mode(ViewMode.NORMAL),
                    True,
                ),
            ]
        )
        canvas = self.writer_view.canvas_view
        zc = sb.add_zoom_control(min_pct=10, max_pct=500, step_pct=10)
        zc.zoom_changed.connect(canvas.set_zoom)
        zc.zoom_dialog_requested.connect(self.show_zoom_dialog)
        canvas.zoom_changed.connect(zc.set_zoom)
        zc.set_zoom(canvas.zoom)

        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(30)
        self._status_timer.timeout.connect(self.update_status_fields)
        canvas.caret_moved.connect(lambda *_: self._status_timer.start())
        canvas.controller.document_modified.connect(self._status_timer.start)
        self.update_status_fields()

    def update_status_fields(self) -> None:
        sb = getattr(self, "status_bar", None)
        if sb is None:
            return
        canvas = self.writer_view.canvas_view
        ctl = canvas.controller
        pages = ctl.pagination.pages if ctl.pagination else []
        page_idx, point, _height = ctl.pos_to_canvas(ctl.pos)
        page = pages[page_idx] if 0 <= page_idx < len(pages) else None
        number = page.page_number if page is not None else 1
        section = (page.section_index + 1) if page is not None else 1
        sb.set_field("page", safe_tr("页 {0}", number))
        sb.set_field("section", safe_tr("节 {0}", section))
        sb.set_field("page_of", f"{page_idx + 1}/{max(1, len(pages))}")
        sb.set_field("at", safe_tr("位置 {0} 厘米", f"{point.y() / 72 * 2.54:.1f}"))
        sb.set_field("col", safe_tr("列 {0}", ctl.pos.offset + 1))

        from atboffice.modules.writer.dialogs.word_count_dlg import calculate_document_statistics

        stats = calculate_document_statistics(canvas.doc, pagination=canvas.pagination)
        sb.set_field("words", safe_tr("{0} 字", stats.words))

        sb.set_field("lang", self._status_language())

        trk = sb.field("trk")
        if trk is not None:
            trk.setEnabled(bool(is_tracking(canvas.doc)))
        sb.set_field("ovr", safe_tr("改写") if getattr(ctl, "overtype", False) else safe_tr("插入"))
        self._sync_status_view_buttons(self.writer_view.view_mode)

    def _toggle_overtype_from_status(self) -> None:
        ctl = self.writer_view.canvas_view.controller
        ctl.overtype = not ctl.overtype
        self.update_status_fields()

    def _sync_status_view_buttons(self, vm: ViewMode) -> None:
        sb = getattr(self, "status_bar", None)
        if sb is None:
            return
        mapping = {
            "print": ViewMode.PRINT,
            "reading": ViewMode.READING,
            "web": ViewMode.WEB,
            "outline": ViewMode.OUTLINE,
            "normal": ViewMode.NORMAL,
        }
        for key, target_vm in mapping.items():
            btn = sb.view_buttons.get(key)
            if btn is not None:
                btn.setChecked(vm == target_vm)

    def _document_has_revisions(self) -> bool:
        """Tracked changes exist (cached per layout pass, which every edit replaces)."""
        from atboffice.modules.writer.models.revision import has_revisions

        canvas = self.writer_view.canvas_view
        key = id(canvas.pagination)
        cached = getattr(self, "_has_revisions_cache", None)
        if cached is None or cached[0] != key:
            cached = (key, has_revisions(canvas.doc))
            self._has_revisions_cache = cached
        return cached[1]

    def _bind_action_handlers(self) -> None:
        """Bind window callbacks to core action IDs in ActionRegistry."""
        canvas = self.writer_view.canvas_view

        # Standard file & edit
        self.action_registry.set_handler("new", self.new_file)
        self.action_registry.set_handler("open", self.open_file_dialog)
        self.action_registry.set_handler("save", self.save_file)
        self.action_registry.set_handler("print", self.print_document)
        self.action_registry.set_handler("printPreview", self.print_preview)
        self.action_registry.set_handler("cut", self.cut)
        self.action_registry.set_handler("copy", self.copy)
        self.action_registry.set_handler("paste", self.paste)
        self.action_registry.set_handler("pasteSpecial", lambda: canvas.paste_special(self))
        self.action_registry.set_handler("undo", self.undo)
        self.action_registry.set_handler("redo", self.redo)
        self.action_registry.set_handler("find", self.open_find_dialog)
        self.action_registry.set_handler("replace", self.open_replace_dialog)
        self.action_registry.set_handler("spelling", self.writer_view.open_spelling_dialog)
        self.action_registry.set_handler(
            "tools_word_count", self.writer_view.open_word_count_dialog
        )
        self.action_registry.set_handler("wordCount", self.writer_view.open_word_count_dialog)

        # Zoom & view
        self.action_registry.set_handler("taskPane", self.toggle_task_pane)
        self.action_registry.set_handler("stylesPane", lambda: self.show_task_pane("styles"))
        self.action_registry.set_handler(
            "styles_and_formatting", lambda: self.show_task_pane("styles")
        )
        self.action_registry.set_handler(
            "view_normal", lambda: self.switch_view_mode(ViewMode.NORMAL)
        )
        self.action_registry.set_handler("view_web", lambda: self.switch_view_mode(ViewMode.WEB))
        self.action_registry.set_handler(
            "view_print", lambda: self.switch_view_mode(ViewMode.PRINT)
        )
        self.action_registry.set_handler(
            "view_reading", lambda: self.switch_view_mode(ViewMode.READING)
        )
        self.action_registry.set_handler(
            "view_outline", lambda: self.switch_view_mode(ViewMode.OUTLINE)
        )
        self.action_registry.set_handler("view_fullscreen", self.toggle_fullscreen)
        self.action_registry.set_handler("view_doc_map", self.toggle_document_map)
        self.action_registry.set_handler("view_thumbnails", self.toggle_thumbnails)
        self.action_registry.set_handler("view_ruler", self.toggle_rulers)
        self.action_registry.set_handler(
            "promoteH1", self.writer_view.outline_widget.promote_selected_h1
        )
        self.action_registry.set_handler(
            "promote", self.writer_view.outline_widget.promote_selected
        )
        self.action_registry.set_handler("demote", self.writer_view.outline_widget.demote_selected)
        self.action_registry.set_handler(
            "demoteBody", self.writer_view.outline_widget.demote_selected_body
        )
        self.action_registry.set_handler("moveUp", self.writer_view.outline_widget.move_selected_up)
        self.action_registry.set_handler(
            "moveDown", self.writer_view.outline_widget.move_selected_down
        )
        self.action_registry.set_handler("expand", self.writer_view.outline_widget.expand_selected)
        self.action_registry.set_handler(
            "collapse", self.writer_view.outline_widget.collapse_selected
        )
        self.action_registry.set_handler("properties", self.show_document_properties_dialog)
        self.action_registry.set_handler("zoom_in", self.zoom_in)
        self.action_registry.set_handler("zoom_out", self.zoom_out)
        self.action_registry.set_handler("zoom_reset", self.zoom_reset)
        self.action_registry.set_handler("help", self.show_about)
        self.action_registry.set_handler("tb_tables", self._toggle_tables_toolbar)
        self.action_registry.set_handler("tb_drawing", self._toggle_drawing_toolbar)

        # Character formatting
        self.action_registry.set_handler("bold", self._toggle_bold)
        self.action_registry.set_handler("italic", self._toggle_italic)
        self.action_registry.set_handler("underline", self._toggle_underline)
        for aid, label, tip, shortcut, icon, handler, checkable in (
            (
                "strikethrough",
                "删除线",
                "为选定文字添加删除线",
                "",
                "strike",
                self._toggle_strikethrough,
                True,
            ),
            (
                "superscript",
                "上标",
                "将选定文字设为上标",
                "Ctrl+Shift+=",
                "superscript",
                self._toggle_superscript,
                True,
            ),
            (
                "insert_blank_page",
                "空白页",
                "在文档中插入新的空白页",
                "",
                "new",
                lambda: self._apply_dialog(lambda: doc_actions.insert_blank_page(canvas)),
                False,
            ),
            (
                "view_gridlines",
                "网格线",
                "显示或隐藏文档对齐网格线",
                "",
                "grid",
                self.toggle_gridlines,
                True,
            ),
            (
                "zoomDialog",
                "显示比例",
                "设置文档的显示比例",
                "",
                "zoom",
                self.show_zoom_dialog,
                False,
            ),
            ("zoom100", "100%", "将文档显示比例重置为 100%", "", "zoom", self.zoom_reset, False),
            (
                "zoomOnePage",
                "单页",
                "缩放文档以在窗口中显示整页",
                "",
                "onePage",
                self.zoom_one_page,
                False,
            ),
            (
                "zoomTwoPages",
                "双页",
                "缩放文档以在窗口中同时查看两页",
                "",
                "multiPage",
                self.zoom_two_pages,
                False,
            ),
            (
                "zoomPageWidth",
                "页宽",
                "缩放文档以使页面宽度与窗口匹配",
                "",
                "autofit",
                self.zoom_page_width,
                False,
            ),
        ):
            if self.action_registry.get_spec(aid) is None:
                self.action_registry.register_action(
                    ActionSpec(
                        id=aid,
                        label=label,
                        tip=tip,
                        shortcut=shortcut,
                        checkable=checkable,
                        icon=get_office_icon(icon),
                    ),
                    parent=self,
                )
            self.action_registry.set_handler(aid, handler)

        # Paragraph alignment & indent
        self.action_registry.set_handler(
            "alignLeft", lambda: canvas.set_paragraph_alignment("left")
        )
        self.action_registry.set_handler(
            "alignCenter", lambda: canvas.set_paragraph_alignment("center")
        )
        self.action_registry.set_handler(
            "alignRight", lambda: canvas.set_paragraph_alignment("right")
        )
        self.action_registry.set_handler("justify", lambda: canvas.set_paragraph_alignment("both"))
        self.action_registry.set_handler("incIndent", lambda: canvas.change_indent(36.0))
        self.action_registry.set_handler("decIndent", lambda: canvas.change_indent(-36.0))

        # Lists
        self.action_registry.set_handler("bullets", lambda: canvas.toggle_list_style("bullet"))
        self.action_registry.set_handler("numbering", lambda: canvas.toggle_list_style("number"))

        # Table operations
        self.action_registry.set_handler("mergeCells", canvas.merge_table_cells)
        self.action_registry.set_handler("splitCells", self.open_split_cells_dialog)
        self.action_registry.set_handler("distRows", canvas.distribute_table_rows)
        self.action_registry.set_handler("distCols", canvas.distribute_table_cols)
        self.action_registry.set_handler("sortAsc", lambda: canvas.sort_table(ascending=True))
        self.action_registry.set_handler("sortDesc", lambda: canvas.sort_table(ascending=False))
        self.action_registry.set_handler("autoSum", canvas.auto_sum_table)

        # Review & Revisions
        self.action_registry.set_handler("trackChanges", canvas.toggle_track_changes)
        self.action_registry.set_handler("acceptChange", canvas.accept_current_revision)
        self.action_registry.set_handler("rejectChange", canvas.reject_current_revision)
        self.action_registry.set_handler("insertComment", self.writer_view._on_new_comment)
        self.action_registry.set_handler(
            "reviewingPane",
            lambda: self.writer_view.set_review_pane_visible(
                not self.writer_view.review_pane.isVisible()
            ),
        )

        # Outlining
        # Outline commands act on the outline pane in Outline view, else on the caret
        # paragraph in the canvas (the earlier pane-only bindings were overwritten here).
        outline = self.writer_view.outline_widget
        for aid, pane_cmd, canvas_cmd in (
            ("promoteH1", outline.promote_selected_h1, lambda: canvas.set_outline_level(1)),
            ("promote", outline.promote_selected, lambda: canvas.change_outline_level(-1)),
            ("demote", outline.demote_selected, lambda: canvas.change_outline_level(1)),
            ("demoteBody", outline.demote_selected_body, lambda: canvas.set_outline_level(None)),
            ("moveUp", outline.move_selected_up, lambda: canvas.move_paragraph(-1)),
            ("moveDown", outline.move_selected_down, lambda: canvas.move_paragraph(1)),
        ):
            self.action_registry.set_handler(
                aid, lambda p=pane_cmd, c=canvas_cmd: self._outline_dispatch(p, c)
            )

        # Mail merge
        # Main document, data source and recipients each open their own step (Q45).
        self.action_registry.set_handler("mmMainDoc", lambda: self._mail_merge_wizard(1))
        self.action_registry.set_handler("mmOpenSource", lambda: self._mail_merge_wizard(3))
        self.action_registry.set_handler("mmRecipients", self._mail_merge_recipients)
        self.action_registry.set_handler("mmAddress", self.writer_view.insert_address_block)
        self.action_registry.set_handler("mmGreeting", self.writer_view.insert_greeting_line)
        self.action_registry.set_handler("mmInsertField", self.writer_view.insert_merge_field)
        self.action_registry.set_handler("mmViewData", self._toggle_mail_merge_preview)
        for aid, delta in (("mmFirst", -9999), ("mmPrev", -1), ("mmNext", 1), ("mmLast", 9999)):
            self.action_registry.set_handler(aid, lambda d=delta: self._step_mail_merge(d))
        self.action_registry.set_handler("insertWordArt", self.open_wordart_gallery)
        self.action_registry.set_handler("wa_insert", self.open_wordart_gallery)
        self.action_registry.set_handler("wordartGallery", self.open_wordart_gallery)
        self.action_registry.set_handler("wordartEdit", self.edit_selected_wordart)

        # Standard toolbar dropdowns
        self.action_registry.set_handler("tb_table_drop", self.open_insert_table_dialog)
        self.action_registry.set_handler("insertTable_dialog", self.open_insert_table_dialog)
        self.action_registry.set_handler(
            "insertTable_col_left", lambda: canvas.insert_table_col(left=True)
        )
        self.action_registry.set_handler(
            "insertTable_row_above", lambda: canvas.insert_table_row(above=True)
        )
        self.action_registry.set_handler(
            "col_1",
            lambda: self._apply_dialog(lambda: doc_actions.set_columns(canvas, 1)),
        )
        self.action_registry.set_handler(
            "col_2",
            lambda: self._apply_dialog(lambda: doc_actions.set_columns(canvas, 2)),
        )
        self.action_registry.set_handler(
            "col_3",
            lambda: self._apply_dialog(lambda: doc_actions.set_columns(canvas, 3)),
        )

        # Formatting toolbar dropdowns and split actions
        self.action_registry.set_handler("line_spacing_1_0", lambda: canvas.set_line_spacing(1.0))
        self.action_registry.set_handler("line_spacing_1_5", lambda: canvas.set_line_spacing(1.5))
        self.action_registry.set_handler("line_spacing_2_0", lambda: canvas.set_line_spacing(2.0))
        self.action_registry.set_handler("line_spacing_2_5", lambda: canvas.set_line_spacing(2.5))
        self.action_registry.set_handler("line_spacing_3_0", lambda: canvas.set_line_spacing(3.0))
        # "More..." opens the Paragraph dialog, as in Word (#520).
        self.action_registry.set_handler("line_spacing_more", self.open_paragraph_dialog)
        self.action_registry.set_handler("borderBtn", lambda: self.apply_border_preset("outside"))
        self.action_registry.set_handler("border_none", lambda: self.apply_border_preset("none"))
        self.action_registry.set_handler("border_all", lambda: self.apply_border_preset("all"))
        self.action_registry.set_handler(
            "border_outside", lambda: self.apply_border_preset("outside")
        )
        self.action_registry.set_handler(
            "border_bottom", lambda: self.apply_border_preset("bottom")
        )
        self.action_registry.set_handler("border_top", lambda: self.apply_border_preset("top"))
        self.action_registry.set_handler("border_left", lambda: self.apply_border_preset("left"))
        self.action_registry.set_handler("border_right", lambda: self.apply_border_preset("right"))

        # Tables toolbar dropdowns and split actions
        self.action_registry.set_handler("tbl_insert_table", self.open_insert_table_dialog)
        self.action_registry.set_handler(
            "tbl_insert_col_left", lambda: canvas.insert_table_col(left=True)
        )
        self.action_registry.set_handler(
            "tbl_insert_col_right", lambda: canvas.insert_table_col(left=False)
        )
        self.action_registry.set_handler(
            "tbl_insert_row_above", lambda: canvas.insert_table_row(above=True)
        )
        self.action_registry.set_handler(
            "tbl_insert_row_below", lambda: canvas.insert_table_row(above=False)
        )
        # The Border split button repeats the preset last chosen from its menu (Q38).
        self._last_table_border = "all"
        self.action_registry.set_handler(
            "tableBorderBtn", lambda: self.apply_table_border(self._last_table_border)
        )
        for preset in ("all", "outside", "inside", "top", "bottom", "left", "right", "none"):
            self.action_registry.set_handler(
                f"tbl_border_{preset}", lambda p=preset: self._choose_table_border(p)
            )
        self.action_registry.set_handler("tbl_align_top", lambda: self.set_table_cell_valign("top"))
        self.action_registry.set_handler(
            "tbl_align_center", lambda: self.set_table_cell_valign("center")
        )
        self.action_registry.set_handler(
            "tbl_align_bottom", lambda: self.set_table_cell_valign("bottom")
        )

        # Reviewing toolbar dropdowns and split actions
        self.action_registry.set_handler(
            "rev_accept_selected",
            lambda: canvas.accept_current_revision(all_revisions=False),
        )
        self.action_registry.set_handler(
            "rev_accept_all", lambda: canvas.accept_current_revision(all_revisions=True)
        )
        self.action_registry.set_handler(
            "rev_reject_selected",
            lambda: canvas.reject_current_revision(all_revisions=False),
        )
        self.action_registry.set_handler(
            "rev_reject_all", lambda: canvas.reject_current_revision(all_revisions=True)
        )
        self.action_registry.set_handler("rev_delete_all_comments", self.delete_all_comments)

        # Drawing toolbar dropdowns and object actions
        self.action_registry.set_handler(
            "draw_order_front", lambda: self.reorder_selected_object("front")
        )
        self.action_registry.set_handler(
            "draw_order_back", lambda: self.reorder_selected_object("back")
        )
        self.action_registry.set_handler(
            "draw_order_forward", lambda: self.reorder_selected_object("forward")
        )
        self.action_registry.set_handler(
            "draw_order_backward", lambda: self.reorder_selected_object("backward")
        )
        self.action_registry.set_handler("draw_nudge_up", lambda: self.nudge_selected_object(0, -1))
        self.action_registry.set_handler(
            "draw_nudge_down", lambda: self.nudge_selected_object(0, 1)
        )
        # The Draw menu adds these lazily; the drawing context pane needs them now.
        for aid, label, tip, icon, handler in (
            (
                "draw_align_left",
                "左对齐",
                "将选定对象靠左对齐",
                "alignL",
                lambda: self.align_selected_objects("left"),
            ),
            (
                "draw_align_center",
                "水平居中",
                "将选定对象水平居中对齐",
                "alignC",
                lambda: self.align_selected_objects("center"),
            ),
            (
                "draw_align_right",
                "右对齐",
                "将选定对象靠右对齐",
                "alignR",
                lambda: self.align_selected_objects("right"),
            ),
            (
                "draw_align_top",
                "顶端对齐",
                "将选定对象顶端对齐",
                "alignT",
                lambda: self.align_selected_objects("top"),
            ),
            (
                "draw_align_middle",
                "垂直居中",
                "将选定对象垂直居中对齐",
                "alignM",
                lambda: self.align_selected_objects("middle"),
            ),
            (
                "draw_align_bottom",
                "底端对齐",
                "将选定对象底端对齐",
                "alignB",
                lambda: self.align_selected_objects("bottom"),
            ),
            (
                "draw_distribute_h",
                "横向分布",
                "将三个或更多选定对象横向等距分布",
                "distH",
                lambda: self.distribute_selected_objects("horizontal"),
            ),
            (
                "draw_distribute_v",
                "纵向分布",
                "将三个或更多选定对象纵向等距分布",
                "distV",
                lambda: self.distribute_selected_objects("vertical"),
            ),
            (
                "draw_rotate_right",
                "向右旋转 90°",
                "将选定对象向右旋转 90°",
                "rotateR",
                lambda: self.rotate_selected_object(90),
            ),
        ):
            if self.action_registry.get_spec(aid) is None:
                self.action_registry.register_action(
                    ActionSpec(id=aid, label=label, tip=tip, icon=get_office_icon(icon)),
                    parent=self,
                )
            self.action_registry.set_handler(aid, handler)
        # AutoShapes are drawn by click-drag on the page, as in Word (#569).
        for gallery_shape in GALLERY_SHAPES:
            self.action_registry.set_handler(
                gallery_shape.aid,
                lambda g=gallery_shape: self.draw_shape(g.geom, arrows=g.arrows),
            )
        self.action_registry.set_handler("drawLine", lambda: self.draw_shape("line"))
        self.action_registry.set_handler("drawArrow", lambda: self.draw_shape("line", arrows=1))
        self.action_registry.set_handler("drawRect", lambda: self.draw_shape("rect"))
        self.action_registry.set_handler("drawOval", lambda: self.draw_shape("oval"))
        self.action_registry.set_handler("textBox", lambda: self.draw_shape("textbox"))
        self.action_registry.set_handler("insert_shape", self.choose_shape)
        self.action_registry.set_handler("insertClipArt", self.open_clipart_dialog)

        # Missing Quire dialog clusters (Phase 6)
        # Cluster 1: Formatting & Page Setup
        self.action_registry.set_handler("break", self.open_break_dialog)
        self.action_registry.set_handler("dropCap", self.open_drop_cap_dialog)
        self.action_registry.set_handler("bulletsNumbering", self.open_bullets_numbering_dialog)
        self.action_registry.set_handler("insertEquation", self.open_equation_dialog)
        canvas.equation_edit_requested.connect(self.open_equation_dialog)
        self.action_registry.set_handler("textDirection", self.open_text_direction_dialog)
        self.action_registry.set_handler("watermark", self.open_watermark_dialog)
        self.action_registry.set_handler("pageNumbers", self.open_page_numbers_dialog)
        self.action_registry.set_handler("changeCase", self.open_change_case_dialog)
        self.action_registry.set_handler("theme", self.open_document_theme_dialog)

        # Cluster 2: References & Markers
        self.action_registry.set_handler("footnote", self.open_footnote_dialog)
        self.action_registry.set_handler("caption", self.open_caption_dialog)
        self.action_registry.set_handler("crossReference", self.open_cross_ref_dialog)
        self.action_registry.set_handler("indexTables", self.open_index_tables_dialog)
        self.action_registry.set_handler("bookmark", self.open_bookmark_dialog)
        self.action_registry.set_handler("hyperlink", self.open_hyperlink_dialog)
        self.action_registry.set_handler("dateTime", self.open_date_time_dialog)
        self.action_registry.set_handler("field", self.open_field_dialog)
        self.action_registry.set_handler("symbol", self.open_symbol_dialog)

        # Cluster 3: Tools & Options
        self.action_registry.set_handler("autoCorrect", self.open_autocorrect_dialog)
        self.action_registry.set_handler("autocorrect", self.open_autocorrect_dialog)
        self.action_registry.set_handler("options", self.open_quire_options_dialog)
        self.action_registry.set_handler("envelopes", self.open_envelopes_labels_dialog)
        self.action_registry.set_handler("letterWizard", self.open_letter_wizard_dialog)
        self.action_registry.set_handler("autoSummarize", self.open_autosummarize_dialog)
        self.action_registry.set_handler("hyphenation", self.open_hyphenation_dialog)

        # Cluster 4: Table Operations
        self.action_registry.set_handler("insertCells", self.open_insert_cells_dialog)
        self.action_registry.set_handler("deleteCells", self.open_delete_cells_dialog)
        self.action_registry.set_handler("splitCells_dialog", self.open_split_cells_dialog)
        self.action_registry.set_handler("tableAutoFormat", self.open_table_autoformat_dialog)
        self.action_registry.set_handler("sort", self.open_table_sort_dialog)
        self.action_registry.set_handler("tableSort", self.open_table_sort_dialog)
        self.action_registry.set_handler("formula", self.open_table_formula_dialog)
        self.action_registry.set_handler("tableFormula", self.open_table_formula_dialog)
        self._bind_menu_dialog_handlers()
        from atboffice.ui.shell.quire_commands import bind_quire_toolbar_commands
        from atboffice.ui.shell.quire_shortcuts import bind_word_shortcuts

        self.toolbar_commands = bind_quire_toolbar_commands(self)
        self.word_shortcuts = bind_word_shortcuts(self)
        self._install_quire_menu_entries()

    # Quire commands whose dialogs had no menu entry (#520): (menu, action, label, tip).
    _QUIRE_MENU_ENTRIES: tuple[tuple[str, str, str, str], ...] = (
        ("insert", "break", "分隔符(&B)...", "插入分页符、分栏符或分节符"),
        ("insert_reference", "footnote", "脚注(&F)...", "插入脚注或尾注"),
        ("insert_reference", "caption", "题注(&C)...", "插入题注"),
        ("insert_reference", "crossReference", "交叉引用(&r)...", "插入交叉引用"),
        ("insert_reference", "indexTables", "索引和目录(&d)...", "插入目录或索引"),
        ("insert", "field", "域(&F)...", "插入域"),
        ("insert", "bookmark", "书签(&k)...", "插入书签"),
        ("insert", "insertEquation", "公式(&Q)...", "插入公式"),
        ("format", "bulletsNumbering", "项目符号和编号(&N)...", "项目符号和编号"),
        ("format", "dropCap", "首字下沉(&D)...", "首字下沉"),
        ("format", "textDirection", "更改文字方向(&D)", "更改文字方向"),
        ("format", "changeCase", "更改大小写(&e)...", "更改大小写"),
        ("format", "phoneticGuide", "拼音指南...", "在所选文字上方添加拼音，以标明其发音"),
        ("format", "encloseCharacters", "带圈字符...", "在字符周围放置圆圈或边框加以强调"),
        ("format", "combineCharacters", "合并字符...", "将最多六个字符合并为一个字符"),
        ("format", "twoLinesInOne", "双行合一...", "在一行中将所选文字排成两行"),
        ("format", "fitTextWidth", "调整宽度...", "使所选文字正好占满指定的宽度"),
        ("format", "watermark", "水印(&W)...", "水印"),
        ("tools", "autoCorrect", "自动更正选项(&A)...", "自动更正选项"),
        ("tools", "hyphenation", "断字(&H)...", "断字"),
        ("tools", "autoSummarize", "自动编写摘要", "自动编写摘要"),
        ("tools", "convertChinese", "简繁转换...", "在简体中文和繁体中文之间转换"),
        ("tools", "compareDocuments", "比较", "比较文档的两个版本，将差异显示为修订"),
        ("tools", "envelopes", "信封和标签(&E)...", "信封和标签"),
        ("tools", "letterWizard", "信函向导(&L)...", "信函向导"),
        ("table", "insertCells", "插入单元格", "插入单元格"),
        ("table", "tableAutoFormat", "表格自动套用格式(&F)...", "表格自动套用格式"),
        ("table", "tableSort", "排序(&S)...", "排序"),
        ("table", "tableFormula", "公式(&o)...", "公式"),
        ("table", "convertTextToTable", "文字转换成表格(&X)...", "将选定文字转换成表格"),
        ("table", "convertTableToText", "表格转换成文本(&b)...", "将表格转换成文本"),
        ("edit", "goTo", "定位(&G)...", "定位到页、节或书签"),
    )
    # Right-click menu commands by context (#584, Q50).
    _CONTEXT_MENU_ITEMS: dict[str, tuple[str, ...]] = {
        "text": ("format_font", "format_paragraph", "bulletsNumbering", "hyperlink"),
        "table": (
            "tbl_insert_row_above",
            "tbl_insert_row_below",
            "tbl_insert_col_left",
            "tbl_insert_col_right",
            "table_delete",
            "mergeCells",
            "convertTableToText",
            "table_properties",
            "format_font",
            "format_paragraph",
        ),
        "picture": ("formatObject", "wrap_inline", "wrap_square", "wrap_tight", "wrap_front"),
    }

    def _install_quire_menu_entries(self) -> None:
        """Give every working Quire dialog a menu entry (#520)."""
        menus = getattr(self.menu_bar, "menu_map", {})
        if "insert" in menus and "insert_reference" not in menus:
            sub = menus["insert"].addMenu(safe_tr("引用(&n)"))
            menus["insert_reference"] = sub
            self._quire_submenus = {"insert_reference": (sub, "引用(&n)")}
        reg = self.action_registry
        for menu_key, aid, label, tip in self._QUIRE_MENU_ENTRIES:
            menu = menus.get(menu_key)
            if menu is None:
                continue
            if reg.get_spec(aid) is None:  # keeps the handler bound earlier
                reg.register_action(ActionSpec(id=aid, label=label, tip=tip), parent=self)
            action = reg.get_action(aid)
            if action is None:
                continue
            spec = reg.get_spec(aid)
            action.setText(safe_tr(spec.label if spec is not None and spec.label else label))
            if action not in menu.actions():
                menu.addAction(action)
        go_to = reg.get_action("goTo")
        if go_to is not None and go_to.shortcut().isEmpty():
            go_to.setShortcut("Ctrl+G")
            self.addAction(go_to)

    def _extend_context_menu(self, menu: QMenu, kind: str) -> None:
        """Add the text, table or picture commands that Word's right-click menu offers."""
        reg = self.action_registry
        actions = [reg.get_action(aid) for aid in self._CONTEXT_MENU_ITEMS.get(kind, ())]
        actions = [a for a in actions if a is not None and a.isVisible()]
        if actions:
            menu.addSeparator()
            for action in actions:
                menu.addAction(action)

    def open_goto_dialog(self) -> Any:
        """Edit > Go To (Ctrl+G): a page, section or bookmark."""
        from atboffice.modules.writer.dialogs.goto_dialog import GoToDialog

        canvas = self.writer_view.canvas_view
        dlg = GoToDialog(bookmarks=doc_actions.document_bookmarks(canvas.doc), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if not doc_actions.go_to(canvas, dlg.target_kind(), dlg.target_value()):
                self.show_status_message(safe_tr("找不到指定的位置"))
        return dlg

    def _outline_dispatch(self, pane_cmd: Any, canvas_cmd: Any) -> None:
        if getattr(self.writer_view, "view_mode", None) == ViewMode.OUTLINE:
            pane_cmd()
        else:
            canvas_cmd()

    # --- Format / Table / Tools menu dialogs ----------------------------------------
    def _bind_menu_dialog_handlers(self) -> None:
        """Bind the menu bar's Format/Table/Insert/Tools commands (issue #443)."""
        canvas = self.writer_view.canvas_view
        reg = self.action_registry
        reg.set_handler("format_font", self.open_font_dialog)
        reg.set_handler("goTo", self.open_goto_dialog)
        reg.set_handler(
            "convertTextToTable",
            lambda: self._apply_dialog(lambda: doc_actions.convert_text_to_table(canvas)),
        )
        reg.set_handler(
            "convertTableToText",
            lambda: self._apply_dialog(lambda: doc_actions.convert_table_to_text(canvas)),
        )
        # Edit > Clear: Formats and Contents (Comments/All stay hidden, as in Word).
        reg.set_handler("clearFormats", canvas.clear_formatting)
        reg.set_handler(
            "clearContents", lambda: self._apply_dialog(canvas.controller.delete_selection)
        )
        canvas.context_menu_extender = self._extend_context_menu
        reg.set_handler("format_paragraph", self.open_paragraph_dialog)
        reg.set_handler("format_borders", self.open_borders_dialog)
        reg.set_handler("format_tabs", self.writer_view._on_tabs_dialog_requested)
        reg.set_handler("tools_language", self.open_language_dialog)
        reg.set_handler("table_insert", self.open_insert_table_dialog)
        reg.set_handler("table_delete", self.open_delete_cells_dialog)
        reg.set_handler("table_select", lambda: doc_actions.select_table(canvas))
        reg.set_handler("table_properties", self.open_table_properties_dialog)
        reg.set_handler(
            "insert_page_break",
            lambda: self._apply_dialog(lambda: doc_actions.insert_page_break(canvas)),
        )
        reg.set_handler("insert_page_number", self.open_page_numbers_dialog)
        reg.set_handler("insert_date_time", self.open_date_time_dialog)
        reg.set_handler("insert_symbol", self.open_symbol_dialog)
        reg.set_handler("columns", self.open_columns_dialog)
        reg.set_handler(
            "col_left", lambda: self._apply_dialog(lambda: doc_actions.set_columns(canvas, "left"))
        )
        reg.set_handler(
            "col_right",
            lambda: self._apply_dialog(lambda: doc_actions.set_columns(canvas, "right")),
        )
        # Toolbar IDs that name the same commands as the View menu.
        reg.register_alias("docMap", "view_doc_map")
        reg.register_alias("viewReading", "view_reading")
        reg.set_handler("pageSetup", self.writer_view._on_page_setup_requested)

    def _status_language(self) -> str:
        """Language of the text at the caret, as Word's status bar shows it (#764).

        The run's resolved w:lang (styles and document defaults included): its East Asian
        language beside an ideograph, else its Latin one.
        """
        from atboffice.modules.writer.layout.portions import is_cjk_char
        from atboffice.modules.writer.models.document import ilen
        from atboffice.modules.writer.models.styles import resolve_r_props

        canvas = self.writer_view.canvas_view
        p = doc_actions.current_paragraph(canvas)
        if p is None:
            return str(get_i18n_manager().current_locale)
        offset = canvas.controller.pos.offset
        item, ch, cur = None, "", 0
        for it in p.runs:
            n = ilen(it)
            if it.t == "text" and cur <= offset <= cur + n:
                item = it
                text = getattr(it, "text", "")
                if text:
                    # The character before the caret, or the first one at a run start.
                    ch = text[min(max(offset - cur - 1, 0), len(text) - 1)]
                break
            cur += n
        r_pr = resolve_r_props(canvas.doc, p, item)
        lang = r_pr.lang_ea if ch and is_cjk_char(ch) else r_pr.lang
        return str(lang or get_i18n_manager().locale)

    def _selection_run_props(self) -> Any:
        from atboffice.modules.writer.models.properties import RunProperties

        p = doc_actions.current_paragraph(self.writer_view.canvas_view)
        if p is None:
            return RunProperties()
        return run_props_at(p, self.writer_view.canvas_view.controller.pos.offset)

    def open_font_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.font_dialog import FontDialog

        canvas = self.writer_view.canvas_view
        mixed = doc_actions.mixed_font_fields(doc_actions.selection_run_props(canvas))
        dlg = FontDialog(props=self._selection_run_props(), parent=self, mixed=mixed)
        baseline = dlg.initial_properties
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new = dlg.get_properties()
            # Only what the person changed, so mixed formatting in the selection survives.
            fields = doc_actions.changed_font_fields(baseline, new)
            if not fields:
                return dlg

            def apply(r_pr: Any) -> None:
                for name in fields:
                    setattr(r_pr, name, copy.deepcopy(getattr(new, name)))
                    if name in ("font", "font_ea", "font_cs"):  # also when it is the default face
                        setattr(r_pr, f"{name}_explicit", True)

            self._apply_dialog(lambda: canvas.format_range(apply))
        return dlg

    def open_paragraph_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog

        canvas = self.writer_view.canvas_view
        p = doc_actions.current_paragraph(canvas)
        dlg = ParagraphDialog(props=p.p_pr if p is not None else None, parent=self)
        baseline = dlg.initial_properties
        if dlg.exec() == QDialog.DialogCode.Accepted and p is not None:
            new = dlg.get_properties()
            self._apply_dialog(
                lambda: doc_actions.apply_paragraph_changes(
                    self._selected_paragraphs(), baseline, new
                )
            )
        return dlg

    def _selected_paragraphs(self) -> list[Any]:
        canvas = self.writer_view.canvas_view
        ctrl = canvas.controller
        if ctrl.selection.is_collapsed:
            p = doc_actions.current_paragraph(canvas)
            return [p] if p is not None else []
        start, end = ctrl.selection.ordered_range(canvas.doc)
        paras = canvas.doc.all_paras()
        ids = [x.id for x in paras]
        try:
            a, b = ids.index(start.para_id), ids.index(end.para_id)
        except ValueError:
            return []
        return paras[a : b + 1]

    def open_borders_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.borders_shading import BordersShadingDialog

        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        dlg = BordersShadingDialog(
            parent=self,
            borders=dict(ctx["tbl"].tbl_pr.borders) if ctx else None,
            shading=copy.deepcopy(ctx["tbl"].tbl_pr.shd) if ctx else None,
            target_type="table" if ctx else "paragraph",
            page_borders=self._current_section().pg_borders,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            props = dlg.get_properties()
            if props.get("page_tab"):
                self._apply_dialog(lambda: self._apply_page_borders(props))
                return dlg

            def apply() -> None:
                borders = copy.deepcopy(props.get("borders") or {})
                shading = props.get("shading")
                if ctx is not None and props.get("apply_to") in (None, "table"):
                    ctx["tbl"].tbl_pr.borders = borders
                    if shading is not None:  # table shading was dropped before #516
                        ctx["tbl"].tbl_pr.shd = copy.deepcopy(shading)
                elif ctx is not None and props.get("apply_to") == "cell":
                    set_cell_borders(ctx["tbl"], ctx["cell"], borders)
                    if shading is not None:
                        ctx["cell"].tc_pr.shd = copy.deepcopy(shading)
                else:
                    for para in self._selected_paragraphs():
                        para.p_pr.borders = copy.deepcopy(borders)
                        if shading is not None:
                            para.p_pr.shd = copy.deepcopy(shading)  # type: ignore[attr-defined]

            self._apply_dialog(apply)
        return dlg

    def select_style_instances(self) -> int:
        """Styles pane > Select All: select the paragraphs using the current style (#520).

        The selection is one range, so it spans the first through the last instance; the
        status bar tells how many paragraphs use the style.
        """
        from atboffice.modules.writer.models.document import plen
        from atboffice.modules.writer.views.caret_controller import DocPos, Selection

        canvas = self.writer_view.canvas_view
        sid = self.styles_pane.current_style_id or "Normal"
        paras = [p for p in canvas.doc.main.paras if (p.p_pr.style or "Normal") == sid]
        if not paras:
            return 0
        ctl = canvas.controller
        ctl.selection = Selection(DocPos(paras[0].id, 0), DocPos(paras[-1].id, plen(paras[-1])))
        ctl.pos = ctl.selection.focus
        ctl.selection_changed.emit()
        ctl.caret_changed.emit()
        canvas.viewport().update()
        self.statusBar().showMessage(safe_tr("{0} 个实例", len(paras)), 3000)
        return len(paras)

    def new_style_from_selection(self) -> str | None:
        """Styles pane > New Style: a paragraph style from the current formatting (#520)."""
        from PySide6.QtWidgets import QInputDialog

        from atboffice.modules.writer.models.styles import Style

        canvas = self.writer_view.canvas_view
        name, ok = QInputDialog.getText(self, safe_tr("新建样式"), safe_tr("名称(&N):"))
        name = (name or "").strip()
        if not ok or not name:
            return None
        sid = "".join(ch for ch in name if ch.isalnum()) or "Style"
        base, n = sid, 1
        while sid in canvas.doc.styles:
            n += 1
            sid = f"{base}{n}"
        p = doc_actions.current_paragraph(canvas)
        p_pr = copy.deepcopy(p.p_pr) if p is not None else None
        r_pr = copy.deepcopy(self._selection_run_props())
        based_on = (p.p_pr.style if p is not None else None) or "Normal"

        def add() -> bool:
            style = Style(id=sid, name=name, based_on=based_on, builtin=False)
            if p_pr is not None:
                p_pr.style = None
                p_pr.num = None
                style.p_pr = p_pr
            style.r_pr = r_pr
            canvas.doc.styles[sid] = style
            if p is not None:
                p.p_pr.style = sid
            return True

        self._apply_dialog(add)
        self.styles_pane.populate_styles()
        return sid

    def _current_section(self) -> Any:
        from atboffice.modules.writer.models.document import sect_for

        canvas = self.writer_view.canvas_view
        p = doc_actions.current_paragraph(canvas)
        return sect_for(canvas.doc, p) if p is not None else canvas.doc.sect

    def _apply_page_borders(self, props: dict[str, Any]) -> None:
        """Page Border tab: to this section or every section of the document (#520)."""
        from atboffice.modules.writer.models.document import sections

        doc = self.writer_view.canvas_view.doc
        borders = props.get("page_borders") or {}
        targets = (
            [s["sect"] for s in sections(doc)]
            if props.get("page_apply_to") in (None, "all")
            else [self._current_section()]
        )
        for sect in targets:
            sect.pg_borders = copy.deepcopy(borders)

    def open_columns_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.columns_dialog import ColumnsDialog

        canvas = self.writer_view.canvas_view
        sect = doc_actions.caret_section(canvas)
        dlg = ColumnsDialog(
            parent=self, cols=sect.cols, page_width=sect.pg_w, margins=(sect.ml, sect.mr)
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            cols = dlg.get_columns()
            apply_to = dlg.combo_apply.currentData() or doc_actions.APPLY_TO_SECTION

            def apply() -> None:
                # A new section for columns starts on the same page, as in Word.
                for target in doc_actions.target_sections(canvas, apply_to, "continuous"):
                    target.cols = copy.deepcopy(cols)

            self._apply_dialog(apply)
        return dlg

    def open_insert_table_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog

        canvas = self.writer_view.canvas_view
        dlg = InsertTableDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            cols, rows, fit, width = dlg.get_dimensions()
            self._apply_dialog(
                lambda: canvas.insert_table(rows=rows, cols=cols, fit=fit, col_width=width)
            )
        return dlg

    def open_table_properties_dialog(self) -> Any:
        from atboffice.modules.writer.dialogs.table_properties import TablePropertiesDialog

        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        if ctx is None:
            self.statusBar().showMessage(safe_tr("请先将光标置于表格中"), 3000)
            return None
        dlg = TablePropertiesDialog(
            parent=self,
            table=ctx["tbl"],
            table_props=ctx["tbl"].tbl_pr,
            row_idx=ctx["row_idx"],
            col_idx=ctx["col_idx"],
            cell_props=ctx["cell"].tc_pr,
            shown_grid=table_handles.shown_grid(canvas, ctx["tbl"]),
            can_float=not canvas.in_nested_table(),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: dlg.apply_to_table(ctx["tbl"]))
        return dlg

    def open_language_dialog(self) -> str | None:
        from PySide6.QtWidgets import QInputDialog

        languages = [
            ("English (United States)", "en-US"),
            ("English (United Kingdom)", "en-GB"),
            ("中文(中国)", "zh-CN"),
            ("中文(台湾)", "zh-TW"),
            ("日本語", "ja-JP"),
            ("한국어", "ko-KR"),
            ("Deutsch", "de-DE"),
            ("Français", "fr-FR"),
            ("Español", "es-ES"),
            ("Русский", "ru-RU"),
        ]
        labels = [name for name, _ in languages]
        choice, ok = QInputDialog.getItem(
            self, safe_tr("语言"), safe_tr("将所选文字标记为(&M):"), labels, 0, False
        )
        if not ok:
            return None
        code = dict(languages)[choice]
        canvas = self.writer_view.canvas_view
        self._apply_dialog(lambda: doc_actions.set_language(canvas, code))
        return code

    # --- Applying dialog results -------------------------------------------------
    def _apply_dialog(self, mutate: Any) -> Any:
        """Apply a dialog's result to the document as one undoable, repainted edit."""
        canvas = self.writer_view.canvas_view
        result = canvas.run_undoable(mutate)
        if protection.edit_refusal(canvas.doc) is None:
            self.set_modified(True)
        self._sync_toolbar_states()
        return result

    def _apply_index_tables(self, dlg: Any) -> None:
        canvas = self.writer_view.canvas_view
        data = dlg.get_index_tables_data()
        tab = dlg.tab_widget.tabText(int(data.get("active_tab", 1)))
        if tab == safe_tr("目录"):
            self._apply_dialog(lambda: doc_actions.insert_table_of_contents(canvas, data))
        elif tab == safe_tr("图表目录"):
            params = {
                "label": data.get("tof_caption") or "Figure",
                "include_label": bool(data.get("tof_include_label", True)),
            }
            self.run_command("quire.reference.insert_table_of_figures", params)
        elif tab == safe_tr("引文目录"):
            category = data.get("toa_category") or "1"
            self._apply_dialog(
                lambda: doc_actions.insert_field(canvas, f"TOA \\c {category}", "", "TOA")
            )
        else:
            self.run_command(
                "quire.reference.insert_index", {"right_align": bool(data.get("idx_right_align"))}
            )

    def run_command(self, name: str, params: dict[str, Any] | None = None) -> Any:
        """Run a ``quire.*`` command on this window's document, as the person's edit.

        The dialogs return parameters and the window sends them through the
        command bus, the same path an agent's edit takes. A refused command
        shows its reason in the status bar. Returns the ``CommandResult``, or
        ``None`` when the window has no document session (it is closing).
        """
        from atboffice.control.commands import get_command_bus
        from atboffice.control.session import ORIGIN_UI

        session = self.ensure_session()
        if session is None:
            return None
        bus = get_command_bus()
        result = bus.execute(session.session_id, name, dict(params or {}), origin=ORIGIN_UI)
        if result.ok:
            if not bus.registry.require(name).read_only:
                self.set_modified(True)
            self._sync_toolbar_states()
        elif result.error is not None:
            self.statusBar().showMessage(result.error.message, 5000)
        return result

    def _command_session_id(self) -> str | None:
        """The session that actions bound to a command run on."""
        session = self.ensure_session()
        return session.session_id if session is not None else None

    def _after_command_action(self, action_id: str) -> None:
        """Follow a command-bound action: its check mark and boxes show the new state."""
        spec = self.action_registry.get_spec(action_id)
        if spec is not None and spec.command is not None:
            self._sync_toolbar_states()

    def _apply_bookmarks(self, dlg: Any) -> None:
        canvas = self.writer_view.canvas_view
        wanted = dlg.get_bookmarks()
        existing = doc_actions.document_bookmarks(canvas.doc)

        session = self.ensure_session()
        if wanted != existing and session is not None:
            with session.history.macro(safe_tr("书签")):
                for name in existing:
                    if name not in wanted:
                        self.run_command("quire.insert.delete_bookmark", {"name": name})
                for name in wanted:
                    if name not in existing and name.strip():
                        self.run_command("quire.insert.bookmark", {"name": name})
        target = dlg.get_selected_bookmark()
        if target and target in doc_actions.document_bookmarks(canvas.doc):
            canvas.jump_to_bookmark(target)

    def _apply_autocorrect(self, settings: dict[str, Any]) -> None:
        from atboffice.core.settings import get_app_settings

        app_settings = get_app_settings()
        for key, setting in (
            ("smart_quotes", "autocorrect/smart_quotes"),
            ("replace_type", "autocorrect/replace_text_as_you_type"),
            ("smart_fractions", "autocorrect/fractions"),
            ("two_caps", "autocorrect/two_initial_caps"),
            ("sentence_cap", "autocorrect/capitalize_sentences"),
            ("table_cell_cap", "autocorrect/capitalize_table_cells"),
            ("day_cap", "autocorrect/capitalize_days"),
            ("caps_lock", "autocorrect/caps_lock"),
        ):
            if key in settings:
                app_settings.set_value(setting, bool(settings[key]))
        rules = settings.get("rules") or {}
        engine = getattr(self.writer_view.canvas_view.controller, "autocorrect", None)
        if engine is not None and rules:
            engine.typos = dict(rules)

    def _apply_quire_options(self, data: dict[str, Any]) -> None:
        from atboffice.core.settings import get_app_settings

        app_settings = get_app_settings()
        for key, value in data.items():
            if key == "password":
                continue  # never persisted in plain settings
            app_settings.set_value(f"quire/{key}", value)
        canvas = self.writer_view.canvas_view
        if "spell_check" in data:
            canvas.doc.hide_spelling_errors = not bool(data["spell_check"])
            canvas.viewport().update()
        if "status_bar" in data and getattr(self, "status_bar", None) is not None:
            self.status_bar.setVisible(bool(data["status_bar"]))

    def _apply_split_cells(self, dims: tuple[int, int, bool]) -> None:
        cols, rows, merge_first = dims  # SplitCellsDialog.get_dimensions order (#516)
        canvas = self.writer_view.canvas_view
        if canvas.get_current_table_context() is None:
            return
        self._apply_dialog(
            lambda: canvas.split_table_cells(num_rows=rows, num_cols=cols, merge_first=merge_first)
        )

    def _apply_table_sort(self, criteria: dict[str, Any]) -> None:
        canvas = self.writer_view.canvas_view
        keys = []
        for name in ("key1", "key2", "key3"):
            key = criteria.get(name) or {}
            col = int(key.get("column", -1))
            if col >= 0:
                keys.append((col, str(key.get("type", "text")), bool(key.get("ascending", True))))
        has_header = bool(criteria.get("has_header", False))
        self._apply_dialog(lambda: canvas.sort_table(keys=keys, has_header=has_header))

    # --- Quire Missing Dialog Cluster Openers ---
    def open_break_dialog(self) -> BreakDialog:
        dlg = BreakDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.insert_break(canvas, *dlg.get_break_type()))
        return dlg

    def open_equation_dialog(self, item: Any = None) -> Any:
        """Insert > Equation, or edit the equation that was double-clicked (#522)."""
        from atboffice.modules.writer.dialogs.equation_dialog import EquationDialog

        canvas = self.writer_view.canvas_view
        if not hasattr(item, "nodes"):
            item = None
        dlg = EquationDialog(nodes=list(item.nodes) if item is not None else None, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            nodes = dlg.get_nodes()
            if item is not None:
                canvas.edit_equation(item, nodes)
            else:
                canvas.insert_equation(nodes)
            self.set_modified(True)
        return dlg

    def open_bullets_numbering_dialog(self, tab: int | None = None) -> Any:
        """Format > Bullets and Numbering (#520); ``tab`` 2 opens Outline Numbered."""
        from atboffice.modules.writer.dialogs.bullets_numbering import BulletsNumberingDialog

        canvas = self.writer_view.canvas_view
        p = doc_actions.current_paragraph(canvas)
        dlg = BulletsNumberingDialog(num_ref=p.p_pr.num if p is not None else None, parent=self)
        if tab is not None:
            dlg.tab_widget.setCurrentIndex(tab)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            result = dlg.get_result()
            self._apply_dialog(lambda: doc_actions.apply_bullets_numbering(canvas, result))
        return dlg

    def open_drop_cap_dialog(self) -> DropCapDialog:
        dlg = DropCapDialog(parent=self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.apply_drop_cap(canvas, dlg.get_drop_cap_data()))
        return dlg

    def open_text_direction_dialog(self) -> TextDirectionDialog | None:
        canvas = self.writer_view.canvas_view
        if canvas.controller.drawing_owner() is None and canvas.get_current_table_context() is None:
            # Text direction applies to table cells and text boxes only, as in Word (#520).
            self.statusBar().showMessage(safe_tr("请将插入点置于表格或文本框中"), 3000)
            return None
        dlg = TextDirectionDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.apply_text_direction(canvas, dlg.get_direction())
            )
        return dlg

    def open_watermark_dialog(self) -> WatermarkDialog:
        dlg = WatermarkDialog(parent=self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.apply_watermark(canvas, dlg.get_watermark_data())
            )
        return dlg

    def open_page_numbers_dialog(self) -> PageNumbersDialog:
        dlg = PageNumbersDialog(parent=self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.apply_page_numbers(canvas, dlg.get_page_number_settings())
            )
        return dlg

    def open_change_case_dialog(self) -> ChangeCaseDialog:
        dlg = ChangeCaseDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.change_case(canvas, dlg.get_case_mode()))
        return dlg

    def open_document_theme_dialog(self) -> DocumentThemeDialog:
        dlg = DocumentThemeDialog(parent=self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: canvas.doc.settings.__setitem__("theme", dlg.get_selected_theme())
            )
        return dlg

    def open_footnote_dialog(self) -> FootnoteDialog | None:
        canvas = self.writer_view.canvas_view
        if not doc_actions.can_insert_note(canvas):
            QMessageBox.information(
                self,
                safe_tr("脚注和尾注"),
                safe_tr("只能在文档正文中插入脚注或尾注。"),
            )
            return None
        dlg = FootnoteDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.insert_footnote(canvas, dlg.get_footnote_settings())
            )
        return dlg

    def open_caption_dialog(self) -> CaptionDialog:
        dlg = CaptionDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.insert_caption(canvas, dlg.get_caption_data()))
        return dlg

    def open_cross_ref_dialog(self) -> CrossRefDialog:
        canvas = self.writer_view.canvas_view
        dlg = CrossRefDialog(self, doc=canvas.doc)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.insert_cross_reference(canvas, dlg.get_cross_ref_data())
            )
        return dlg

    def open_index_tables_dialog(self) -> IndexTablesDialog:
        dlg = IndexTablesDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_index_tables(dlg)
        return dlg

    def open_bookmark_dialog(self) -> BookmarkDialog:
        dlg = BookmarkDialog(
            initial_bookmarks=doc_actions.document_bookmarks(self.writer_view.canvas_view.doc),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_bookmarks(dlg)
        return dlg

    def open_hyperlink_dialog(self) -> HyperlinkDialog:
        """Insert > Hyperlink: link the selected text, or edit or remove the link it is in."""
        canvas = self.writer_view.canvas_view
        doc = canvas.doc
        start, end = canvas.controller.selection.ordered_range(doc)
        found = link_at(doc, start)
        if found is not None:
            start, end = found.start, found.end
        link = found.link if found is not None else {}
        one_paragraph = start.para_id == end.para_id
        text = found.text if found is not None else canvas.controller.get_selected_text()
        bookmarks = [(n, f"#{n}") for n in bookmark_names(doc) if not n.startswith("_")]
        anchor = str(link.get("anchor") or "")
        dlg = HyperlinkDialog(
            initial_text=text if one_paragraph else "",
            initial_address=f"#{anchor}" if anchor else str(link.get("url") or ""),
            parent=self,
            places=[(safe_tr("书签"), bookmarks)],
            screentip=str(link.get("tooltip") or ""),
            existing=found is not None,
            with_text=one_paragraph,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return dlg
        if start == end:
            self._insert_hyperlink(dlg.get_hyperlink_data())
            return dlg
        where = {"range": doc_range(doc, start, end)}
        if dlg.is_removed:
            self.run_command("quire.hyperlink.remove", where)
            return dlg
        data = dlg.get_hyperlink_data()
        shown = (data.get("text") or "").strip()
        if target := (data.get("target") or "").strip():
            values = {
                "target": target,
                "kind": "email" if data.get("kind") == "email" else "url",
                "tooltip": data.get("screentip") or "",
            }
            if one_paragraph and shown and shown != text:
                values["text"] = shown
            self.run_command("quire.hyperlink.set", {**values, **where})
        return dlg

    def _insert_hyperlink(self, data: dict[str, Any]) -> None:
        """Send the Hyperlink dialog's result to ``quire.insert.hyperlink``."""
        target = (data.get("target") or "").strip()
        if not target:
            return
        self.run_command(
            "quire.insert.hyperlink",
            {
                "target": target,
                "text": (data.get("text") or "").strip(),
                "kind": "email" if data.get("kind") == "email" else "url",
                "tooltip": data.get("screentip") or "",
            },
        )

    def open_date_time_dialog(self) -> DateTimeDialog:
        dlg = DateTimeDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.insert_date_time(canvas, *dlg.get_selected_format())
            )
        return dlg

    def open_field_dialog(self) -> FieldDialog:
        dlg = FieldDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.insert_field_from_dialog(canvas, dlg.get_field_data())
            )
        return dlg

    def open_symbol_dialog(self) -> SymbolDialog:
        dlg = SymbolDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.insert_symbol(canvas, dlg.get_selected_character())
            )
        return dlg

    def open_autocorrect_dialog(self) -> AutoCorrectDialog:
        dlg = AutoCorrectDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_autocorrect(dlg.get_autocorrect_settings())
        return dlg

    def open_quire_options_dialog(self) -> QuireOptionsDialog:
        dlg = QuireOptionsDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_quire_options(dlg.get_options_data())
        return dlg

    def open_envelopes_labels_dialog(self) -> EnvelopesLabelsDialog:
        dlg = EnvelopesLabelsDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.insert_envelope(canvas, dlg.get_envelope_data()))
        return dlg

    def open_letter_wizard_dialog(self) -> LetterWizardDialog:
        dlg = LetterWizardDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.insert_letter(canvas, dlg.get_letter_data()))
        return dlg

    def open_autosummarize_dialog(self) -> AutoSummarizeDialog:
        dlg = AutoSummarizeDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_summarize_data()
            if data.get("mode") == "new_doc":
                self.open_summary_window(doc_actions.summary_sentences(canvas, data))
            else:
                self._apply_dialog(lambda: doc_actions.auto_summarize(canvas, data))
        return dlg

    def open_summary_window(self, sentences: list[str]) -> Any:
        """AutoSummarize > Create a new document: the summary in a new Quire window (#520)."""
        from atboffice.core.window_manager import WindowManager
        from atboffice.modules.writer.models.document import Document, Paragraph, TextItem

        if not sentences:
            return None
        win = WindowManager.get_instance().open_quire()
        doc = Document()
        title = Paragraph(runs=[TextItem(safe_tr("摘要"))])
        title.p_pr.style = "Heading1"
        doc.main.blocks = [title, *(Paragraph(runs=[TextItem(t)]) for t in sentences)]
        win.writer_view.canvas_view.set_document(doc)
        win.set_modified(True)
        return win

    def open_hyphenation_dialog(self) -> HyphenationDialog:
        dlg = HyphenationDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.apply_hyphenation(canvas, dlg.get_hyphenation_settings())
            )
        return dlg

    def open_insert_cells_dialog(self) -> InsertCellsDialog:
        dlg = InsertCellsDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            doc_actions.table_insert_cells(canvas, dlg.get_action())
        return dlg

    def open_delete_cells_dialog(self) -> DeleteCellsDialog:
        dlg = DeleteCellsDialog(self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            doc_actions.table_delete_cells(canvas, dlg.get_action())
        return dlg

    def open_split_cells_dialog(self) -> SplitCellsDialog:
        dlg = SplitCellsDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_split_cells(dlg.get_dimensions())
        return dlg

    def open_table_autoformat_dialog(self) -> TableAutoFormatDialog:
        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        current = (ctx["tbl"].tbl_pr.style if ctx else "") or "Table Grid 1"
        dlg = TableAutoFormatDialog(current_style=current, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(
                lambda: doc_actions.table_autoformat(canvas, dlg.get_format_settings())
            )
        return dlg

    def open_table_sort_dialog(self) -> TableSortDialog:
        ctx = self.writer_view.canvas_view.get_current_table_context()
        n_cols = len(ctx["tbl"].grid) if ctx else 3
        dlg = TableSortDialog(column_count=n_cols, parent=self)
        if ctx:
            dlg.combo_col1.setCurrentIndex(min(ctx["col_idx"], n_cols - 1))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_table_sort(dlg.get_sort_criteria())
        return dlg

    def open_table_formula_dialog(self) -> TableFormulaDialog:
        dlg = TableFormulaDialog(parent=self)
        canvas = self.writer_view.canvas_view
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_dialog(lambda: doc_actions.table_formula(canvas, *dlg.get_formula_data()))
        return dlg

    def _ensure_find_replace_dialog(self) -> FindReplaceDialog:
        """Create or return existing FindReplaceDialog instance."""
        if self._find_replace_dialog is None:
            self._find_replace_dialog = FindReplaceDialog(
                controller=self.search_controller, parent=self
            )
        return self._find_replace_dialog

    def open_find_dialog(self) -> None:
        """Display the Find and Replace dialog on Find tab."""
        dlg = self._ensure_find_replace_dialog()
        dlg.show_find()

    def open_replace_dialog(self) -> None:
        """Display the Find and Replace dialog on Replace tab."""
        dlg = self._ensure_find_replace_dialog()
        dlg.show_replace()

    def _on_document_modified(self) -> None:
        """Mark document as modified when content edits occur."""
        self._doc_revision = getattr(self, "_doc_revision", 0) + 1
        self.set_modified(True)

    @property
    def default_doc_name(self) -> str:
        """Default document name for Quire documents."""
        return safe_tr("未命名文档")

    def update_window_title(self) -> None:
        """Set window title according to active document and dirty flag."""
        if self.current_file_path is not None:
            doc_name = self.current_file_path.name
        elif getattr(self, "active_template", None) is not None:
            tag = safe_tr("基于模板")
            doc_name = f"{self.default_doc_name} [{tag}: {safe_tr(self.active_template.name)}]"
        else:
            doc_name = self.default_doc_name
        number = window_number(self)
        if number is not None:
            doc_name = f"{doc_name}:{number}"  # View > New Window, as Word titles it
        self.setWindowTitle(f"{doc_name} — {self.app_name} [*]")

    def set_modified(self, modified: bool) -> None:
        """Mark the document changed or saved, in every window that shows it."""
        super().set_modified(modified)
        share_document_state(self)

    def show_modified(self, modified: bool) -> None:
        """Show the saved state another window on this document has."""
        super().set_modified(modified)

    def maybe_save_prompt(self) -> bool:
        """Ask to save, unless another window still shows this document (New Window)."""
        return bool(other_windows(self)) or super().maybe_save_prompt()

    def cleanup_resources(self) -> None:
        leave_document(self)
        super().cleanup_resources()

    def get_file_filter(self) -> str:
        """Return file filter pattern for Quire save/open dialogs."""
        return safe_tr(
            "所有支持的格式 (*.docx *.docm *.dotx *.dotm *.html *.htm "
            "*.rtf *.md *.markdown *.txt);;"
            "Word 文档 (*.docx *.docm *.dotx *.dotm);;"
            "HTML 网页 (*.html *.htm);;"
            "富文本格式 (*.rtf);;"
            "Markdown 文档 (*.md *.markdown);;"
            "纯文本文件 (*.txt);;"
            "Word 97-2003 文档 (*.doc *.dot);;"
            "所有文件 (*.*)"
        )

    def _apply_template_result(self, result: Any) -> None:
        """Apply generated template Document model to Quire canvas."""
        if result is not None:
            from atboffice.modules.writer.models.document import Document

            if isinstance(result, Document):
                self.writer_view.canvas_view.set_document(result)
                if hasattr(self, "search_adapter"):
                    self.search_adapter.doc = result

    def new_file(self) -> bool:
        """Create a new untitled blank document on canvas."""
        if other_windows(self):  # they keep the document as it is, unsaved changes too
            leave_document(self)
            self.show_modified(False)
        if not super().new_file():
            return False
        from atboffice.modules.writer.models.document import Document

        new_doc = Document()
        self.writer_view.canvas_view.set_document(new_doc)
        if hasattr(self, "search_adapter"):
            self.search_adapter.doc = new_doc
        return True

    def compat_model_losses(self) -> list[Any]:
        return list(getattr(self.writer_view.canvas_view.doc, "losses", None) or [])

    def save_losses(self, target: Path) -> list[Any]:
        from atboffice.core.compat import quire_losses

        return quire_losses(self.writer_view.canvas_view.doc, target)

    def render_thumbnail(self, width: int = 240) -> Any:
        """Page 1 as on paper."""
        from PySide6.QtGui import QColor, QImage, QPainter

        canvas = self.writer_view.canvas_view
        if not canvas.pagination or not canvas.pagination.pages:
            return None
        page = canvas.pagination.pages[0]
        scale = width / max(1.0, float(page.width))
        img = QImage(width, max(1, int(page.height * scale)), QImage.Format.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(scale, scale)
        canvas.render_page_to_painter(painter, page)
        painter.end()
        return img

    def document_widget(self) -> QWidget | None:
        return self.writer_view.canvas_view

    def document_model(self) -> Any | None:
        """The Document this window edits, for its document session."""
        view = getattr(self, "writer_view", None)
        canvas = getattr(view, "canvas_view", None)
        return getattr(canvas, "doc", None)

    def undo_service(self) -> Any | None:
        view = getattr(self, "writer_view", None)
        canvas = getattr(view, "canvas_view", None)
        return getattr(canvas, "history", None)

    def ensure_session(self) -> Any | None:
        """The document session, with the canvas bound to it.

        A Quire command then sees the caret the person has placed, its edits are
        recorded by the canvas like the person's own, and the page relays out.
        """
        session = super().ensure_session()
        canvas = getattr(getattr(self, "writer_view", None), "canvas_view", None)
        bind = getattr(session, "bind_view", None)
        if (
            bind is not None
            and canvas is not None
            and getattr(session, "view_host", None) is not canvas
        ):
            bind(canvas)
        return session

    def _on_session_change(self, event: Any) -> None:
        detail = getattr(event, "detail", None) or {}
        if detail.get("shown") and getattr(event, "origin", "ui") != "ui":
            # The canvas already relaid out while recording the edit.
            self._sync_toolbar_states()
            self._show_agent_activity()
            return
        super()._on_session_change(event)

    def adopt_document_model(self, model: Any) -> bool:
        """Show a document opened elsewhere, by an agent headlessly, in this window."""
        view = getattr(self, "writer_view", None)
        canvas = getattr(view, "canvas_view", None)
        from atboffice.modules.writer.models.document import Document

        if canvas is None or not isinstance(model, Document):
            return False
        canvas.set_document(model)
        if hasattr(self, "search_adapter"):
            self.search_adapter.doc = model
        return True

    def refresh_after_external_change(self) -> None:
        """Relayout and clamp the caret after an agent or script edited the document."""
        canvas = getattr(getattr(self, "writer_view", None), "canvas_view", None)
        if canvas is None:
            return
        canvas.sync_after_external_edit()
        self._sync_toolbar_states()

    def new_web_page(self) -> None:
        """New Document pane > Blank Web page: a new document in Web Layout view."""
        if self.new_file():
            self.switch_view_mode(ViewMode.WEB)

    def recovery_snapshot(self) -> Callable[[Path], None] | None:
        """Copy the document so its autosave draft is written off the UI thread."""
        from atboffice.modules.writer.io.docx_writer import write_docx

        doc = copy.deepcopy(self.writer_view.canvas_view.doc)

        def write(path: Path) -> None:
            write_docx(doc, path)

        return write

    def do_save(self, path: Path) -> bool:
        """Serialize the document through the Quire format adapter for ``path``."""
        from atboffice.model.formats import WriteOptions
        from atboffice.modules.writer.io.adapters import DOCX_ADAPTER_ID, writer_for

        path.parent.mkdir(parents=True, exist_ok=True)
        ext = path.suffix.lower()
        if ext in {".doc", ".dot"}:
            return False
        adapter = writer_for(path)
        if adapter is None:
            raise UnsupportedSaveFormatError(ext)
        doc = self.writer_view.canvas_view.doc
        if adapter.id == DOCX_ADAPTER_ID and not self.confirm_compatibility_losses(
            getattr(doc, "losses", None)
        ):
            return False
        adapter.write(doc, path, WriteOptions())
        return True

    def _load_doc_props(self, path: Path, password: str | None) -> Any:  # type: ignore[override]
        """The properties of an opened file; one of them marks the document as final (#961)."""
        props = super()._load_doc_props(path, password)
        mark = props.custom.get(protection.FINAL_PROPERTY, {}) if props is not None else {}
        final = str(mark.get("value", "")).strip().lower() in ("1", "true")
        protection.set_marked_final(self.writer_view.canvas_view.doc, final)
        return props

    def _write_doc_props(self, staged: Path) -> None:
        from atboffice.vfs.doc_props import DocProps

        final = protection.is_marked_final(self.writer_view.canvas_view.doc)
        if final:
            self._doc_props = getattr(self, "_doc_props", None) or DocProps()
            self._doc_props.custom[protection.FINAL_PROPERTY] = {"type": "bool", "value": "true"}
        elif getattr(self, "_doc_props", None) is not None:
            self._doc_props.custom.pop(protection.FINAL_PROPERTY, None)
        super()._write_doc_props(staged)

    def do_open(self, path: Path) -> bool:
        """Parse and load a document through the Quire format adapters, with rollback.

        The adapters do the reading; this window keeps what only a window does:
        the legacy-file check, the password prompt for an encrypted package and
        the message box for a warning the reader returns.
        """
        from atboffice.model.formats import UnsupportedFormatError
        from atboffice.modules.writer.io.adapters import read_document

        if path.stat().st_size == 0:
            self.writer_view.canvas_view.set_document(read_document(path).model)
            self._show_document_start()
            return True

        # 1. Check if legacy or disguised binary document
        self.check_legacy_or_disguised_file(path, "quire")

        # 2. Check for encrypted package
        decrypted_bytes, is_enc = self.try_decrypt_if_encrypted(path)

        # 3. Parse candidate document
        source = decrypted_bytes if is_enc and decrypted_bytes is not None else None
        try:
            result = read_document(path, source=source)
        except UnsupportedFormatError:
            return False
        for warning in result.warnings:
            # A warning names the file as {0} where it names it at all.
            QMessageBox.warning(self, safe_tr("文本编码"), safe_tr(warning, path.name))
        candidate_doc = result.model
        if candidate_doc is None:
            return False

        # 4. Transactional UI binding with rollback
        old_doc = self.writer_view.canvas_view.doc
        try:
            self.writer_view.canvas_view.set_document(candidate_doc)
            if hasattr(self, "search_adapter"):
                self.search_adapter.doc = candidate_doc
            if hasattr(self, "nav_dock") and self.nav_dock is not None:
                self.nav_dock.set_document(candidate_doc)
        except Exception as bind_err:
            try:
                self.writer_view.canvas_view.set_document(old_doc)
                if hasattr(self, "nav_dock") and self.nav_dock is not None:
                    self.nav_dock.set_document(old_doc)
            except Exception:
                logger.exception("Could not restore the previous document after a failed load")
            raise bind_err

        self._show_document_start()
        return True

    def _show_document_start(self) -> None:
        """Leave the scroll position of the document shown before; the caret is at the start."""
        canvas = self.writer_view.canvas_view
        canvas.verticalScrollBar().setValue(0)
        if self.isVisible():
            canvas.scroll_to_caret()

    def _setup_toolbars(self) -> None:
        """Initialize Word 2003 Luna 10 toolbars cluster."""
        self.toolbars: dict[str, OfficeToolBar] = build_quire_toolbars(self, self.action_registry)

        # Row 1: Standard toolbar
        if "standard" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["standard"])

        # Row 2: Formatting toolbar
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        if "formatting" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["formatting"])

        # Row 3: Drawing toolbar and contextual toolbars
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        if "drawing" in self.toolbars:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbars["drawing"])

        for name in [
            "tables",
            "reviewing",
            "outlining",
            "headerFooter",
            "picture",
            "mailMerge",
            "wordart",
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
            elif cp.mode in ("highlight", "fill"):
                self.btn_highlight_color = cp

        # Default display modes for all 10 toolbars
        self.toolbar_modes: dict[str, bool | str] = {
            "standard": True,
            "formatting": True,
            "drawing": True,
            "tables": "auto",
            "reviewing": "auto",
            "picture": "auto",
            "outlining": "auto",
            "headerFooter": "auto",
            "mailMerge": False,
            "wordart": "auto",
        }

        # Apply initial contextual visibility
        self.update_context_toolbars({})
        self.connect_toolbar_toggle_actions()

        # Wire special widgets (combos, color pickers, dropdown menus)
        self._wire_toolbar_widgets()

    def _wire_toolbar_widgets(self) -> None:
        """Connect toolbar combo boxes, color pickers, and menus to canvas."""
        canvas = self.writer_view.canvas_view

        from atboffice.ui.components.toolbar_buttons import wire_toolbar_combo

        # Formatting toolbar widgets
        fmt_tb = self.toolbars.get("formatting")
        if fmt_tb:
            font_combo = fmt_tb.findChild(QComboBox, "Quire_FontCombo")
            if font_combo:
                self.font_combo = font_combo
                wire_toolbar_combo(
                    font_combo, self._on_font_combo_changed, refocus_cb=self.focus_document
                )

            size_combo = fmt_tb.findChild(QComboBox, "Quire_SizeCombo")
            if size_combo:
                self.size_combo = size_combo
                wire_toolbar_combo(
                    size_combo, self._on_size_combo_changed, refocus_cb=self.focus_document
                )

            style_combo = fmt_tb.findChild(QComboBox, "Quire_StyleCombo")
            if style_combo:
                self.style_combo = style_combo
                wire_toolbar_combo(
                    style_combo, self._on_style_combo_changed, refocus_cb=self.focus_document
                )

        # Standard toolbar zoom combo
        std_tb = self.toolbars.get("standard")
        if std_tb:
            zoom_combo = std_tb.findChild(QComboBox, "Quire_ZoomCombo")
            if zoom_combo:
                self.zoom_combo = zoom_combo
                wire_toolbar_combo(
                    zoom_combo, self._on_zoom_combo_changed, refocus_cb=self.focus_document
                )
                canvas.zoom_changed.connect(self._on_canvas_zoom_changed)
                canvas.resized.connect(self._reapply_zoom_fit)

        # Outline toolbar level combo
        ol_tb = self.toolbars.get("outlining")
        if ol_tb:
            ol_combo = ol_tb.findChild(QComboBox, "Quire_OutlineLevelCombo")
            if ol_combo:
                self.outline_level_combo = ol_combo
                ol_combo.currentIndexChanged.connect(self._on_outline_combo_changed)

        # Color pickers
        if hasattr(self, "btn_font_color"):
            self.btn_font_color.color_applied.connect(canvas.set_font_color)
        if hasattr(self, "btn_highlight_color"):
            self.btn_highlight_color.color_applied.connect(canvas.set_highlight_color)

    def _on_font_combo_changed(self, text: str) -> None:
        if self._syncing_toolbars or not text:
            return
        self.writer_view.canvas_view.set_font_family(text.strip())

    def _on_size_combo_changed(self, text: str) -> None:
        if self._syncing_toolbars or not text:
            return
        pt_map = {
            "初号": 42.0,
            "小初": 36.0,
            "一号": 26.0,
            "小一": 24.0,
            "二号": 22.0,
            "小二": 18.0,
            "三号": 16.0,
            "小三": 15.0,
            "四号": 14.0,
            "小四": 12.0,
            "五号": 10.5,
            "小五": 9.0,
        }
        val = pt_map.get(text.strip())
        if val is None:
            try:
                val = float(text.replace("pt", "").strip())
            except ValueError:
                return
        self.writer_view.canvas_view.set_font_size(val)

    @staticmethod
    def _combo_data_for(combo: QComboBox, text: str) -> Any:
        """The item data for ``text`` (compared by data, so a language switch is safe)."""
        idx = combo.findText(text)
        if idx < 0 and combo.currentText() == text:
            idx = combo.currentIndex()
        return combo.itemData(idx) if idx >= 0 else None

    def _on_style_combo_changed(self, text: str) -> None:
        if self._syncing_toolbars or not text:
            return
        style_id = self._combo_data_for(self.style_combo, text)
        if not style_id:
            return
        canvas = self.writer_view.canvas_view
        self._apply_dialog(lambda: canvas.apply_style(style_id))

    def _on_zoom_combo_changed(self, text: str) -> None:
        if self._syncing_toolbars or not text:
            return
        data = self._combo_data_for(self.zoom_combo, text)
        if data in ("page_width", "whole_page"):
            # Fit modes stay active: the zoom follows window resizes until changed.
            self._zoom_fit = data
            self._reapply_zoom_fit()
            return
        self._zoom_fit = None
        if isinstance(data, float):
            self.writer_view.canvas_view.set_zoom(data)
            return
        clean = text.replace("%", "").strip()
        try:
            val = float(clean) / 100.0
        except ValueError:
            return  # Not a percentage: the zoom stays as it is.
        self.writer_view.canvas_view.set_zoom(val)

    def _reapply_zoom_fit(self) -> None:
        """Re-fit Page Width / Whole Page zoom to the current window size."""
        mode = self._zoom_fit
        if mode is None or self._fitting_zoom:
            return  # no re-entry when the fit itself shows or hides a scroll bar
        canvas = self.writer_view.canvas_view
        pages = getattr(canvas.pagination, "pages", None) or []
        if not pages:
            return
        page = pages[0]
        vp = canvas.viewport()
        ratio = canvas.pt_to_px_ratio
        fit_w = (vp.width() - 48) / max(1.0, page.width * ratio)
        if mode == "whole_page":
            fit_h = (vp.height() - 40) / max(1.0, page.height * ratio)
            fit_w = min(fit_w, fit_h)
        if abs(fit_w - canvas.zoom) < 0.01:
            return  # a scroll bar appearing must not make the fit oscillate
        self._fitting_zoom = True
        try:
            canvas.set_zoom(fit_w)
        finally:
            self._fitting_zoom = False

    def _on_canvas_zoom_changed(self, zoom: float) -> None:
        """Ctrl+wheel and Zoom In/Out: the zoom combo and status slider show the new zoom."""
        sb = getattr(self, "status_bar", None)
        if sb is not None and sb.zoom_control is not None:
            sb.zoom_control.set_zoom(zoom)
        if not self._fitting_zoom:
            self._zoom_fit = None
        combo = getattr(self, "zoom_combo", None)
        if combo is None or self._zoom_fit is not None:
            return
        was_syncing, self._syncing_toolbars = self._syncing_toolbars, True
        try:
            combo.setCurrentText(f"{round(zoom * 100)}%")
        finally:
            self._syncing_toolbars = was_syncing

    def _on_outline_combo_changed(self, index: int) -> None:
        if self._syncing_toolbars:
            return
        if 0 <= index < 9:
            self.writer_view.canvas_view.set_outline_level(index + 1)
        else:
            self.writer_view.canvas_view.set_outline_level(None)

    def _toggle_tables_toolbar(self) -> None:
        curr = self.toolbars["tables"].isVisible()
        self.set_toolbar_mode("tables", not curr)

    def _toggle_drawing_toolbar(self) -> None:
        curr = self.toolbars["drawing"].isVisible()
        self.set_toolbar_mode("drawing", not curr)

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
        """Update contextual toolbar visibility based on selection and document state.

        Context keys persist between calls (e.g. header/footer editing stays on while
        the caret moves) until a later call changes them.
        """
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
                if name == "tables":
                    target_visible = bool(ctx.get("in_table"))
                elif name == "picture":
                    target_visible = bool(ctx.get("is_picture"))
                elif name == "wordart":
                    target_visible = bool(ctx.get("is_wordart"))
                elif name == "outlining":
                    target_visible = ctx.get("view") == "outline"
                elif name == "headerFooter":
                    target_visible = bool(ctx.get("hf_edit"))
                elif name == "reviewing":
                    target_visible = bool(ctx.get("has_revisions") or ctx.get("track_changes"))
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

    def _schedule_caret_ui_sync(self, *_: Any) -> None:
        """Queue one caret-driven UI refresh (toolbars, context bars, side panes)."""
        timer = getattr(self, "_caret_ui_timer", None)
        if timer is None:
            self._flush_caret_ui_sync()
            return
        timer.start()

    def _flush_caret_ui_sync(self) -> None:
        """Run the queued caret-driven UI refresh for the current caret position."""
        if getattr(self, "_is_closed", False):
            return
        controller = self.writer_view.canvas_view.controller
        if self._caret_sync_key() == getattr(self, "_last_caret_sync_key", None):
            return  # the caret refresh in this keystroke already covered this state
        pos = controller.pos
        self._on_caret_moved(pos.para_id, pos.offset)

    @guard_qt_slot("quire_window", "end_caret_sync_turn")
    def _end_caret_sync_turn(self) -> None:
        self._caret_sync_in_turn = False

    def _caret_sync_key(self) -> tuple[Any, ...]:
        controller = self.writer_view.canvas_view.controller
        sel = controller.selection
        return (
            getattr(self, "_doc_revision", 0),
            controller.pos.para_id,
            controller.pos.offset,
            getattr(sel.anchor, "para_id", None),
            getattr(sel.anchor, "offset", None),
            getattr(sel.focus, "para_id", None),
            getattr(sel.focus, "offset", None),
        )

    @guard_qt_slot("quire_window", "caret_moved")
    def _on_caret_moved(self, para_id: int, offset: int) -> None:
        """Handle caret movement: sync toolbar controls and contextual visibility."""
        timer = getattr(self, "_caret_ui_timer", None)
        if timer is not None:
            timer.stop()  # this refresh supersedes any queued selection refresh
        # One edit emits caret_changed several times (repaginate + blink reset);
        # identical refreshes within the same event-loop turn are skipped.
        key = self._caret_sync_key()
        if key == getattr(self, "_last_caret_sync_key", None) and getattr(
            self, "_caret_sync_in_turn", False
        ):
            return
        self._last_caret_sync_key = key
        if not getattr(self, "_caret_sync_in_turn", False):
            self._caret_sync_in_turn = True
            safe_single_shot(0, self, self._end_caret_sync_turn)
        canvas = self.writer_view.canvas_view
        in_table = canvas.get_current_table_context() is not None
        has_revisions = self._document_has_revisions() or bool(
            getattr(canvas.doc, "comments", None)
        )
        self.update_context_toolbars(
            {
                "in_table": in_table,
                "has_revisions": has_revisions,
                "track_changes": is_tracking(canvas.doc),
            }
        )
        if hasattr(self, "nav_dock") and self.nav_dock.isVisible():
            p = canvas.controller._paragraph_by_id(para_id)
            self.nav_dock.doc_map_pane.sync_caret_para(p)
        if hasattr(self, "styles_pane"):
            self.styles_pane.update_current_style(canvas.get_current_style_id())
        self._sync_toolbar_states()

    def _setup_quire_task_panes(self) -> None:
        """Register Quire specific task panes (Styles & Formatting, Research)."""
        if not self.task_pane_dock:
            return

        from atboffice.modules.writer.panes import ResearchTaskPane, StylesAndFormattingPane

        doc = getattr(self.writer_view.canvas_view, "doc", None)
        self.styles_pane = StylesAndFormattingPane(doc=doc, parent=self.task_pane_dock)
        self.styles_pane.apply_style_requested.connect(self.writer_view.canvas_view.apply_style)
        self.styles_pane.clear_formatting_requested.connect(
            self.writer_view.canvas_view.clear_formatting
        )
        self.writer_view.canvas_view.document_replaced.connect(self.styles_pane.set_document)
        self.styles_pane.select_all_requested.connect(self.select_style_instances)
        self.styles_pane.new_style_requested.connect(self.new_style_from_selection)

        self.task_pane_dock.register_pane(
            "styles",
            safe_tr("样式与格式"),
            self.styles_pane,
        )

        self.research_pane = ResearchTaskPane(
            canvas_getter=lambda: self.writer_view.canvas_view,
            parent=self.task_pane_dock,
        )
        self.task_pane_dock.register_pane(
            "research",
            safe_tr("信息检索"),
            self.research_pane,
        )

    def _current_query_word(self) -> str:
        """Extract current selected text or word under caret for Research/Thesaurus lookup."""
        canvas = self.writer_view.canvas_view
        ctl = canvas.controller
        sel = ctl.get_selected_text().strip()
        if sel:
            return sel.splitlines()[0].strip()
        p = ctl._paragraph_by_id(ctl.pos.para_id)
        if p is None:
            return ""
        import re as _re

        from atboffice.modules.writer.models.document import ptext

        txt = ptext(p)
        off = ctl.pos.offset
        for m in _re.finditer(r"\w+", txt):
            if m.start() <= off <= m.end():
                return m.group(0)
        return ""

    def open_research(self, service: str | None = None) -> None:
        """Open Research task pane, optionally pre-selecting a service and looking up caret word."""
        if not hasattr(self, "task_pane_dock") or self.task_pane_dock is None:
            return
        self.task_pane_dock.show()
        self.task_pane_dock.show_pane("research")
        if hasattr(self, "research_pane"):
            self.research_pane.open_with_query(self._current_query_word(), service=service)

    def _setup_quire_context_pane(self) -> None:
        """Register RB.follow contextual tool panes for pictures and drawings."""
        from atboffice.ui.panes.context_tools_pane import ContextToolSection, ContextToolSet

        sets = [
            ContextToolSet(
                set_id="picture",
                title="图片工具",
                sections=(
                    ContextToolSection(
                        "调整",
                        (
                            "pic_insert",
                            "picMoreContrast",
                            "picLessContrast",
                            "picMoreBright",
                            "picLessBright",
                            "picReset",
                        ),
                    ),
                    ContextToolSection(
                        "排列与大小",
                        (
                            "draw_order_front",
                            "draw_order_back",
                            "draw_rotate_right",
                            "draw_nudge_up",
                            "draw_nudge_down",
                            "picCrop",
                            "picRotate",
                            "formatObject",
                        ),
                    ),
                ),
            ),
            ContextToolSet(
                set_id="drawing",
                title="绘图工具",
                sections=(
                    ContextToolSection(
                        "插入与编辑",
                        ("drawRect", "drawOval", "textBox", "wordartEdit", "wordartGallery"),
                    ),
                    ContextToolSection(
                        "排列",
                        (
                            "draw_order_front",
                            "draw_order_back",
                            "draw_nudge_up",
                            "draw_nudge_down",
                            "draw_align_left",
                            "draw_align_center",
                            "draw_align_right",
                            "draw_align_top",
                            "draw_align_middle",
                            "draw_align_bottom",
                            "draw_distribute_h",
                            "draw_distribute_v",
                            "draw_rotate_right",
                        ),
                    ),
                ),
            ),
        ]
        self.init_context_pane_follow(sets)

    @guard_qt_slot("quire_window", "float_selected")
    def _on_quire_float_selected(self, item: Any) -> None:
        """Synchronize Quire contextual toolbars and task pane with selected floating object."""
        from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem

        is_shape = isinstance(item, ShapeItem)
        is_pic = (not is_shape) and (
            isinstance(item, PictureItem) or getattr(item, "t", "") in ("picture", "img")
        )
        is_draw = item is not None and not is_pic
        ctx_kind = "picture" if is_pic else ("drawing" if is_draw else None)
        self.update_context_toolbars(
            {
                "is_picture": is_pic,
                "is_drawing": is_draw,
                "is_wordart": bool(
                    getattr(item, "is_wordart", False)
                    or (
                        isinstance(getattr(item, "raw_data", None), dict)
                        and item.raw_data.get("is_wordart")
                    )
                ),
            }
        )
        self.notify_selection_context(ctx_kind)
        self._sync_object_action_states(item is not None)
        self._sync_toolbar_states()

    def edit_selected_wordart(self) -> bool:
        """Edit WordArt Text: edit the selected WordArt in place, else open the gallery."""
        canvas = self.writer_view.canvas_view
        item = canvas.selected_float()
        raw = getattr(item, "raw_data", None) if item is not None else None
        if isinstance(raw, dict) and isinstance(raw.get("wordart_spec"), dict):
            from atboffice.modules.writer.views.canvas_object_commands import wa_format

            ok = wa_format(canvas, parent=self)
            if ok:
                self.set_modified(True)
            return ok
        return bool(self.open_wordart_gallery())

    def _sync_object_action_states(self, has_float: bool | None = None) -> None:
        """Enable or disable float-scoped object commands based on canvas float selection."""
        if not hasattr(self, "action_registry") or not hasattr(self, "writer_view"):
            return
        from atboffice.ui.shell.quire_commands import FLOAT_SCOPED_COMMANDS

        if has_float is None:
            has_float = self.writer_view.canvas_view.selected_float() is not None
        for aid in FLOAT_SCOPED_COMMANDS:
            if self.action_registry.has_action(aid):
                self.action_registry.set_enabled(aid, bool(has_float))

    def open_format_object_dialog(self) -> bool:
        """Open Format Object dialog for the selected floating object."""
        from atboffice.modules.writer.views.canvas_object_commands import format_object

        ok = format_object(
            self.writer_view.canvas_view,
            parent=self,
            status_cb=self.show_status_message,
        )
        if ok:
            self.set_modified(True)
            self._sync_toolbar_states()
        return ok

    def after_undo_redo(self) -> None:
        """Refresh toolbar and object-action states after undo/redo."""
        super().after_undo_redo()
        self._sync_toolbar_states()

    def switch_view_mode(self, mode: ViewMode | str) -> None:
        """Switch Quire view display mode (print, normal, web, reading, outline)."""
        if isinstance(mode, str):
            mode = ViewMode(mode)
        self.writer_view.set_view_mode(mode)
        self._sync_toolbar_states()

    def toggle_document_map(self) -> None:
        """Toggle left Document Map navigation pane."""
        if self.nav_dock.isVisible() and self.nav_dock.active_mode() == "doc_map":
            self.nav_dock.hide()
        else:
            self.nav_dock.show_document_map()
        self._sync_toolbar_states()

    def toggle_thumbnails(self) -> None:
        """Toggle left Thumbnails navigation pane."""
        if self.nav_dock.isVisible() and self.nav_dock.active_mode() == "thumbnails":
            self.nav_dock.hide()
        else:
            self.nav_dock.show_thumbnails()
        self._sync_toolbar_states()

    def toggle_rulers(self) -> None:
        """Toggle rulers visibility."""
        vis = not self.writer_view.h_ruler.isVisible()
        self.writer_view.set_ruler_visible(vis)
        self._sync_toolbar_states()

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
        self._prev_view_mode = self.writer_view.view_mode

        self._saved_toolbars_visible = []
        for tb in self.findChildren(OfficeToolBar):
            self._saved_toolbars_visible.append((tb, tb.isVisible()))
            tb.hide()

        if self.menuBar():
            self.menuBar().hide()
        if self.statusBar():
            self.statusBar().hide()

        self.showFullScreen()

        self.fullscreen_bar.show()
        self.fullscreen_bar.raise_()
        self._reposition_fullscreen_bar()
        self._sync_toolbar_states()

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

        self.showNormal()
        self.switch_view_mode(self._prev_view_mode)

    def _reposition_fullscreen_bar(self) -> None:
        if self.fullscreen_bar.isVisible():
            geo = self.geometry()
            self.fullscreen_bar.move(geo.right() - self.fullscreen_bar.width() - 40, geo.top() + 40)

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

    def _on_view_mode_changed(self, mode: ViewMode) -> None:
        self._sync_toolbar_states()

    def _on_document_replaced(self, doc: Any) -> None:
        self.bind_undo_service()  # leaving a shared document gives the canvas a new history
        self.nav_dock.set_document(doc)
        if hasattr(self, "search_adapter"):
            self.search_adapter.doc = doc
        self._refresh_mm_record_combo()

    # ------------------------------------------------------------------ Mail merge
    def _mail_merge_wizard(self, step: int) -> None:
        self.writer_view.open_mail_merge_wizard(step)
        self._refresh_mm_record_combo()

    def _mail_merge_recipients(self) -> None:
        """Mail Merge Recipients: the recipient list, or Select Recipients without a source."""
        if self.writer_view.mailmerge_engine.data_source is None:
            self._mail_merge_wizard(3)
            return
        from atboffice.modules.writer.dialogs.mailmerge_wizard import MailMergeRecipientsDialog

        MailMergeRecipientsDialog(engine=self.writer_view.mailmerge_engine, parent=self).exec()
        self._refresh_mm_record_combo()

    def _toggle_mail_merge_preview(self) -> bool:
        res = self.writer_view.toggle_mail_merge_preview()
        self._refresh_mm_record_combo()
        return res

    def _step_mail_merge(self, delta: int) -> int:
        rec = self.writer_view.step_mail_merge_record(delta)
        self._refresh_mm_record_combo()
        return rec

    def _refresh_mm_record_combo(self) -> None:
        """The Mail Merge toolbar's record box lists the records and shows the current one."""
        tb = getattr(self, "toolbars", {}).get("mailMerge")
        combo = tb.findChild(QComboBox, "Quire_MMRecordCombo") if tb is not None else None
        run_ribbon_syncs(self)
        if combo is None:
            return
        engine = self.writer_view.mailmerge_engine
        count = max(1, engine.active_record_count())
        current = str(min(engine.current_record, count - 1) + 1)
        blocked = combo.blockSignals(True)
        if combo.count() != count:
            combo.clear()
            combo.addItems([str(n) for n in range(1, count + 1)])
        combo.setCurrentText(current)
        combo.blockSignals(blocked)

    def _on_nav_dock_visibility_changed(self, visible: bool) -> None:
        self._sync_toolbar_states()

    def show_status_message(self, message: str, timeout: int | None = None) -> None:
        """Show message on status bar."""
        if timeout is None:
            from atboffice.core.settings import get_app_settings

            timeout = get_app_settings().get_status_bar_timeout()
        sb = self.statusBar()
        if sb:
            sb.showMessage(message, timeout)

    # Status-bar names for command arguments (zh-CN sources), never the raw ids (Q52).
    _STATUS_NAMES: dict[str, str] = {
        "front": "置于顶层",
        "bring_to_front": "置于顶层",
        "back": "置于底层",
        "send_to_back": "置于底层",
        "forward": "上移一层",
        "bring_forward": "上移一层",
        "backward": "下移一层",
        "send_backward": "下移一层",
        "left": "左对齐",
        "center": "水平居中",
        "right": "右对齐",
        "top": "顶端对齐",
        "middle": "垂直居中",
        "bottom": "底端对齐",
    }
    _SHAPE_NAMES: dict[str, str] = {
        "rect": "矩形",
        "line": "直线",
        "ellipse": "椭圆",
        "oval": "椭圆",
        "arrow": "箭头",
    }
    _BORDER_NAMES: dict[str, str] = {
        "all": "所有框线",
        "outside": "外侧框线",
        "inside": "内部框线",
        "none": "无框线",
        "top": "上框线",
        "bottom": "下框线",
        "left": "左框线",
        "right": "右框线",
    }
    _VALIGN_NAMES: dict[str, str] = {"top": "靠上", "center": "居中", "bottom": "靠下"}

    def _object_status(self, done: bool, message: str) -> None:
        """Report an object command, or that nothing was selected for it."""
        self.show_status_message(message if done else safe_tr("请先在文档中选择图片或图形对象"))

    def reorder_selected_object(self, direction: str) -> None:
        """Stack the selected objects: 'front', 'back', 'forward' or 'backward'."""
        name = safe_tr(self._STATUS_NAMES.get(direction, "叠放次序"))
        if numbers := selected_objects(self):
            result = self.run_command(
                "quire.object.reorder", {"objects": numbers, "where": direction}
            )
            if result is not None and result.ok:
                self._object_status(True, safe_tr("已调整对象叠放次序: {0}", name))
            return
        # Nothing, or objects of a header, which commands do not number.
        done = bool(self.writer_view.canvas_view.reorder_selected_object(direction))
        self._object_status(done, safe_tr("已调整对象叠放次序: {0}", name))

    def nudge_selected_object(self, dx: int, dy: int) -> None:
        """Nudge selected drawing object by (dx, dy) pixels."""
        done = bool(self.writer_view.canvas_view.nudge_selected_object(dx, dy))
        self._object_status(done, safe_tr("微移对象"))

    def align_selected_objects(self, alignment: str) -> None:
        """Align selected drawing objects ('left', 'center', 'right', 'top', etc.)."""
        numbers = selected_objects(self)
        name = safe_tr(self._STATUS_NAMES.get(alignment, "对齐"))
        if not numbers:  # nothing, or objects of a header, which commands do not number
            done = self.writer_view.canvas_view.align_selected_objects(alignment)
            self._object_status(done, safe_tr("对齐对象: {0}", name))
            return
        params = {"objects": numbers, "alignment": alignment}
        result = self.run_command("quire.object.align", params)
        if result is not None and result.ok:
            self._object_status(True, safe_tr("对齐对象: {0}", name))

    def distribute_selected_objects(self, axis: str) -> None:
        """Space three or more selected objects evenly ('horizontal' / 'vertical')."""
        numbers = selected_objects(self)
        if not numbers:
            done = self.writer_view.canvas_view.distribute_selected_objects(axis)
            message = "分布对象" if done else "请选择至少三个浮动对象"
            self.show_status_message(safe_tr(message))
            return
        result = self.run_command("quire.object.distribute", {"objects": numbers, "axis": axis})
        if result is not None and result.ok:
            self.show_status_message(safe_tr("分布对象"))

    def rotate_selected_object(self, angle: float) -> None:
        """Rotate selected drawing object by angle in degrees."""
        done = bool(self.writer_view.canvas_view.rotate_selected_object(angle))
        self._object_status(done, safe_tr("旋转对象: {0}°", f"{angle:g}"))

    def choose_shape(self) -> None:
        """Insert > Picture > AutoShapes: pick from the gallery at the mouse position."""
        self._shape_menu = shape_gallery_menu(
            self, lambda shape: self.draw_shape(shape.geom, arrows=shape.arrows)
        )
        self._shape_menu.popup(QCursor.pos())

    def draw_shape(self, shape_type: str, arrows: int = 0) -> None:
        """Let the next click-drag on the page draw an AutoShape ('rect', 'line', ...).

        ``arrows`` is how many ends of a line get an arrow head.
        """
        self.writer_view.canvas_view.start_shape_tool(shape_type, arrows)
        self.show_status_message(safe_tr("在页面上拖动以绘制图形，按 Esc 取消"))

    def insert_shape(self, shape_type: str) -> None:
        """Insert or activate shape drawing mode ('line', 'basic', 'arrow', etc.)."""
        shape = self.writer_view.canvas_view.insert_shape(shape_type)
        if shape is None:
            return
        src = self._SHAPE_NAMES.get(shape_type)
        self.show_status_message(
            safe_tr("插入自选图形: {0}", safe_tr(src)) if src else safe_tr("插入自选图形")
        )

    def apply_border_preset(self, preset: str) -> None:
        """Apply border preset ('none', 'all', 'outside', 'bottom', 'top', 'left', 'right')."""
        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        if ctx is not None:
            self.apply_table_border(preset)
            return

        sides = {
            "none": (),
            "all": ("top", "left", "bottom", "right", "between"),
            "outside": ("top", "left", "bottom", "right"),
            "top": ("top",),
            "bottom": ("bottom",),
            "left": ("left",),
            "right": ("right",),
            "inside": ("between",),
        }.get(preset)
        if sides is None:
            return
        pen = self._border_pen()

        def apply() -> None:
            for para in self._selected_paragraphs():
                if preset == "none":
                    para.p_pr.borders = {}
                    continue
                borders = dict(para.p_pr.borders) if preset not in ("all", "outside") else {}
                for side in sides:
                    borders[side] = copy.deepcopy(pen)
                para.p_pr.borders = borders

        self._apply_dialog(apply)
        self.show_status_message(safe_tr("已应用边框"))

    def _choose_table_border(self, preset: str) -> None:
        self._last_table_border = preset
        self.apply_table_border(preset)

    def _border_pen(self) -> Any:
        """The Tables and Borders toolbar's chosen line style, weight and colour."""
        return self.toolbar_commands.border_pen()

    def apply_table_border(self, border_type: str) -> None:
        """Apply border styling to active table undoably."""

        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        sides_map = {
            "none": (),
            "all": ("top", "left", "bottom", "right", "insideH", "insideV"),
            "outside": ("top", "left", "bottom", "right"),
            "inside": ("insideH", "insideV"),
            "top": ("top",),
            "bottom": ("bottom",),
            "left": ("left",),
            "right": ("right",),
        }
        sides = sides_map.get(border_type, ("top", "left", "bottom", "right"))
        pen = self._border_pen()

        def mutate() -> None:
            if not hasattr(tbl, "tbl_pr") or not tbl.tbl_pr:
                return
            if border_type == "none":
                tbl.tbl_pr.borders = {}
            else:
                keep_existing = border_type not in ("all", "outside") and isinstance(
                    tbl.tbl_pr.borders, dict
                )
                bds = dict(tbl.tbl_pr.borders) if keep_existing else {}
                for side in sides:
                    bds[side] = copy.deepcopy(pen)
                tbl.tbl_pr.borders = bds

        self._apply_dialog(mutate)
        name = safe_tr(self._BORDER_NAMES.get(border_type, "边框"))
        self.show_status_message(safe_tr("应用表格边框: {0}", name))

    def document_statistics(self) -> dict[str, int]:
        """Page, word, character, paragraph and line counts for File > Properties."""
        from atboffice.modules.writer.dialogs.word_count_dlg import calculate_document_statistics

        canvas = self.writer_view.canvas_view
        st = calculate_document_statistics(canvas.doc, pagination=canvas.pagination)
        return {
            "pages": st.pages,
            "paragraphs": st.paragraphs,
            "lines": st.lines,
            "words": st.words,
            "characters_no_spaces": st.chars_no_spaces,
            "characters_with_spaces": st.chars_with_spaces,
        }

    def delete_all_comments(self) -> bool:
        """Delete every comment and its anchors in one undoable step."""
        from atboffice.modules.writer.models.revision import delete_comment

        canvas = self.writer_view.canvas_view

        def mutate() -> bool:
            ids = [cid for cid, c in canvas.doc.comments.items() if not getattr(c, "parent", None)]
            if not ids:
                return False
            for cid in ids:
                delete_comment(canvas.doc, cid)
            return True

        return bool(canvas.run_undoable(mutate, label=safe_tr("删除文档中的所有批注")))

    def set_table_cell_valign(self, align: str) -> None:
        """Set vertical alignment of current table cell ('top', 'center', 'bottom') undoably."""
        canvas = self.writer_view.canvas_view
        ctx = canvas.get_current_table_context()
        if not ctx:
            return
        cell = ctx.get("cell")  # col_idx is a grid column; merged rows have fewer cells
        if cell is None:
            return

        def mutate() -> None:
            if hasattr(cell, "tc_pr") and cell.tc_pr:
                cell.tc_pr.v_align = align
                cell.tc_pr.v_align_explicit = True

        self._apply_dialog(mutate)
        name = safe_tr(self._VALIGN_NAMES.get(align, "对齐"))
        self.show_status_message(safe_tr("单元格对齐: {0}", name))

    def _on_table_tool_changed(self, kind: str | None) -> None:
        """Sync Draw Table / Eraser checkable states and expand Tables toolbar when active."""
        for aid, target in (("drawTable", "draw"), ("eraser", "erase")):
            act = self.action_registry.get_action(aid)
            if act is not None:
                act.setCheckable(True)
                act.setChecked(kind == target)
        if kind in ("draw", "erase") and not self.is_ribbon_mode():
            self.set_toolbar_mode("tables", True)

    def _sync_toolbar_states(self) -> None:
        """Synchronize toolbar toggle buttons and combos with current selection/caret formatting."""
        if not hasattr(self, "writer_view") or not hasattr(self, "action_registry"):
            return

        self._syncing_toolbars = True
        try:
            canvas = self.writer_view.canvas_view
            pos = canvas.controller.pos
            p = canvas.controller._paragraph_by_id(pos.para_id)
            if not p:
                return

            r_pr = getattr(canvas.controller, "pending_r_pr", None)
            if r_pr is None:
                # Effective formatting: styles included, so B is on inside a bold heading.
                item = None
                cur_off = 0
                for r in p.runs:
                    r_len = ilen(r)
                    if cur_off <= pos.offset <= cur_off + r_len:
                        item = r
                        break
                    cur_off += r_len
                r_pr = resolve_r_props_readonly(canvas.doc, p, item)
            eff_p = resolve_p_props_readonly(canvas.doc, p)

            sync_table_options(self)
            sync_table_layout_checks(self)
            sync_cell_alignment(self)
            run_ribbon_syncs(self)

            # 1. Bold, Italic, Underline
            act_b = self.action_registry.get_action("bold")
            if act_b:
                act_b.setChecked(bool(r_pr and r_pr.b))

            act_i = self.action_registry.get_action("italic")
            if act_i:
                act_i.setChecked(bool(r_pr and r_pr.i))

            act_u = self.action_registry.get_action("underline")
            if act_u:
                act_u.setChecked(bool(r_pr and r_pr.u and r_pr.u != "none"))

            act_strike = self.action_registry.get_action("strikethrough")
            if act_strike:
                act_strike.setChecked(bool(r_pr and r_pr.strike))

            act_sup = self.action_registry.get_action("superscript")
            if act_sup:
                act_sup.setChecked(bool(r_pr and r_pr.vert == "superscript"))
            act_bdr = self.action_registry.get_action("charBorder")
            if act_bdr:
                bdr = getattr(r_pr, "bdr", None) if r_pr else None
                act_bdr.setChecked(bdr is not None and bdr.val not in ("none", "nil"))
            act_shd = self.action_registry.get_action("charShading")
            if act_shd:
                shd = getattr(r_pr, "shd", None) if r_pr else None
                act_shd.setChecked(shd is not None and shd.effective_fill() is not None)

            # 2. Paragraph alignment
            jc = eff_p.jc or "left"
            for aid, target_jc in [
                ("alignLeft", "left"),
                ("alignCenter", "center"),
                ("alignRight", "right"),
                ("justify", "both"),
                ("alignDistribute", "distribute"),
            ]:
                act = self.action_registry.get_action(aid)
                if act:
                    act.setChecked(jc == target_jc)

            # 3. Lists
            kind = doc_actions.list_kind(canvas.doc, p.p_pr.num if p.p_pr else None)
            act_bullets = self.action_registry.get_action("bullets")
            if act_bullets:
                act_bullets.setChecked(kind == "bullet")

            act_numbering = self.action_registry.get_action("numbering")
            if act_numbering:
                act_numbering.setChecked(kind == "number")

            # 4. Track changes
            act_tc = self.action_registry.get_action("trackChanges")
            if act_tc:
                act_tc.setChecked(is_tracking(canvas.doc))

            # 5. Combos sync
            if hasattr(self, "font_combo") and r_pr and r_pr.font:
                self.font_combo.blockSignals(True)
                self.font_combo.setCurrentText(r_pr.font)
                self.font_combo.blockSignals(False)
                # The Ribbon's combos mirror the toolbar ones through signals (#757).
                refresh_mirrored_combos(self.font_combo)

            if hasattr(self, "size_combo") and r_pr and r_pr.sz:
                self.size_combo.blockSignals(True)
                sz_str = f"{r_pr.sz:g}"
                if get_i18n_manager().current_locale.startswith("zh"):
                    rev_map = {10.5: "五号", 12.0: "小四", 14.0: "四号", 16.0: "三号"}
                    self.size_combo.setCurrentText(rev_map.get(r_pr.sz, sz_str))
                else:
                    self.size_combo.setCurrentText(sz_str)
                self.size_combo.blockSignals(False)
                refresh_mirrored_combos(self.size_combo)

            if getattr(self, "style_combo", None) is not None:
                self._sync_style_combo(p.p_pr.style or "Normal")

            # 5b. Checkable buttons follow the state they toggle (Q35)
            self._sync_checkable_actions(canvas)

            # 6. Contextual enable/disable for Table actions
            table_actions = [
                "mergeCells",
                "splitCells",
                "distRows",
                "distCols",
                "sortAsc",
                "sortDesc",
                "autoSum",
                "tbl_insert_col_left",
                "tbl_insert_col_right",
                "tbl_insert_row_above",
                "tbl_insert_row_below",
                "tbl_delete_col",
                "tbl_delete_row",
                "tbl_delete_table",
                "tableDelete",
                "tbl_align_top",
                "tbl_align_center",
                "tbl_align_bottom",
                "tableBorderBtn",
            ]
            in_table = canvas.get_current_table_context() is not None
            for aid in table_actions:
                act = self.action_registry.get_action(aid)
                if act:
                    act.setEnabled(in_table)

            # 7. Contextual enable/disable for Review actions
            has_revisions = self._document_has_revisions()
            for aid in [
                "acceptChange",
                "rejectChange",
                "rev_accept_selected",
                "rev_accept_all",
                "rev_reject_selected",
                "rev_reject_all",
            ]:
                act = self.action_registry.get_action(aid)
                if act:
                    act.setEnabled(has_revisions)

            # 8. View modes radio sync
            vm = self.writer_view.view_mode
            self._sync_status_view_buttons(vm)
            for act_name, target_vm in [
                ("view_normal", ViewMode.NORMAL),
                ("view_web", ViewMode.WEB),
                ("view_print", ViewMode.PRINT),
                ("view_reading", ViewMode.READING),
                ("view_outline", ViewMode.OUTLINE),
            ]:
                act = self.action_registry.get_action(act_name)
                if act:
                    act.setChecked(vm == target_vm)

            # 9. Document map, thumbnails, and ruler sync
            act_dm = self.action_registry.get_action("view_doc_map")
            if act_dm and hasattr(self, "nav_dock"):
                is_dm = self.nav_dock.isVisible() and self.nav_dock.active_mode() == "doc_map"
                act_dm.setChecked(is_dm)

            act_th = self.action_registry.get_action("view_thumbnails")
            if act_th and hasattr(self, "nav_dock"):
                is_th = self.nav_dock.isVisible() and self.nav_dock.active_mode() == "thumbnails"
                act_th.setChecked(is_th)

            act_ruler = self.action_registry.get_action("view_ruler")
            if act_ruler:
                act_ruler.setChecked(self.writer_view.h_ruler.isVisible())

            # 10. Float-scoped object commands
            self._sync_object_action_states(canvas.selected_float() is not None)
        finally:
            self._syncing_toolbars = False

    def _sync_style_combo(self, style_id: str) -> None:
        combo = self.style_combo
        idx = combo.findData(style_id)
        if idx < 0:
            style = (getattr(self.writer_view.canvas_view.doc, "styles", None) or {}).get(style_id)
            name = getattr(style, "name", "") or style_id
            combo.addItem(safe_tr(name), style_id)
            idx = combo.count() - 1
        blocked = combo.blockSignals(True)
        combo.setCurrentIndex(idx)
        combo.blockSignals(blocked)

    def _sync_checkable_actions(self, canvas: Any) -> None:
        """Check state of toggle buttons from the canvas, document and panes."""
        settings = canvas.doc.settings
        states: dict[str, bool] = {
            "showMarks": bool(canvas.show_formatting_marks),
            "view_gridlines": bool(getattr(canvas, "show_gridlines", False)),
            "painter": canvas.format_painter_props is not None,
            "picCrop": bool(getattr(canvas, "crop_mode", False)),
            "hfShowText": bool(settings.get("hideBodyText", False)),
            "reviewingPane": self.writer_view.review_pane.isVisible(),
            "rev_show_comments": bool(canvas.show_comments),
            "rev_show_ins_del": bool(canvas.show_ins_del),
            "rev_show_formatting": bool(canvas.show_formatting_changes),
            "mmViewData": bool(self.writer_view.mailmerge_engine.preview),
            "mmHighlight": bool(self.writer_view.mailmerge_engine.highlight),
        }
        outline = getattr(self.writer_view, "outline_widget", None)
        if outline is not None:
            states["olFirstLine"] = bool(outline.first_line_only)
            states["olFormatting"] = bool(outline.show_formatting)
        linked = self._hf_linked_to_previous(canvas)
        if linked is not None:
            states["hfLinkPrev"] = linked
        for aid, on in states.items():
            act = self.action_registry.get_action(aid)
            if act is not None and act.isCheckable():
                act.setChecked(on)

    def _hf_linked_to_previous(self, canvas: Any) -> bool | None:
        """Whether the header/footer being edited follows the previous section's."""
        kind = getattr(canvas, "hf_edit_kind", None)
        if kind not in ("hdr", "ftr"):
            return None
        pages = getattr(canvas.pagination, "pages", None) or []
        ctl = canvas.controller
        idx = ctl.hf_page if ctl.hf_page is not None else ctl.pos_to_canvas(ctl.pos)[0]
        if not pages:
            return None
        sect = getattr(pages[min(idx, len(pages) - 1)], "section", None)
        if sect is None or sect is sections(canvas.doc)[0]["sect"]:
            return False
        return "default" not in (sect.refs.get(kind) or {})

    def _toggle_bold(self) -> None:
        """Toggle bold formatting on selection."""
        self.writer_view.canvas_view.toggle_character_format("bold")
        self._sync_toolbar_states()

    def _toggle_italic(self) -> None:
        """Toggle italic formatting on selection."""
        self.writer_view.canvas_view.toggle_character_format("italic")
        self._sync_toolbar_states()

    def _toggle_underline(self) -> None:
        """Toggle underline formatting on selection."""
        self.writer_view.canvas_view.toggle_character_format("underline")
        self._sync_toolbar_states()

    def _toggle_strikethrough(self) -> None:
        """Toggle strikethrough formatting on selection."""
        self.writer_view.canvas_view.toggle_character_format("strike")
        self._sync_toolbar_states()

    def _toggle_superscript(self) -> None:
        """Toggle superscript formatting on selection."""
        self.writer_view.canvas_view.toggle_character_format("superscript")
        self._sync_toolbar_states()

    def toggle_gridlines(self) -> None:
        """Toggle document alignment gridlines visibility."""
        self.writer_view.canvas_view.toggle_gridlines()
        self._sync_toolbar_states()

    def zoom_one_page(self) -> None:
        """Fit a whole page inside the document viewport."""
        self._zoom_fit = "whole_page"
        self._reapply_zoom_fit()

    def zoom_two_pages(self) -> None:
        """Zoom out to fit two pages side-by-side vertically in the viewport."""
        self._zoom_fit = None
        canvas = self.writer_view.canvas_view
        pages = getattr(canvas.pagination, "pages", None) or []
        if pages:
            vp = canvas.viewport()
            ratio = canvas.pt_to_px_ratio
            page = pages[0]
            two_w = (vp.width() - 64) / max(1.0, page.width * 2.0 * ratio)
            two_h = (vp.height() - 40) / max(1.0, page.height * ratio)
            target = max(canvas._min_zoom, min(two_w, two_h, 0.85))
            canvas.set_zoom(target)
        else:
            canvas.set_zoom(0.65)

    def zoom_page_width(self) -> None:
        """Fit page width inside the document viewport."""
        self._zoom_fit = "page_width"
        self._reapply_zoom_fit()

    def zoom_in(self) -> None:
        """Zoom in document canvas."""
        self.writer_view.canvas_view.zoom_in()

    def zoom_out(self) -> None:
        """Zoom out document canvas."""
        self.writer_view.canvas_view.zoom_out()

    def zoom_reset(self) -> None:
        """Reset document zoom level to 100%."""
        self.writer_view.canvas_view.set_zoom(1.0)

    def show_zoom_dialog(self) -> None:
        """View > Zoom and the status bar % button: a percentage or a page fit."""
        from atboffice.ui.dialogs.zoom_dialog import ZoomDialog

        canvas = self.writer_view.canvas_view
        dialog = ZoomDialog(
            float(canvas.zoom) * 100,
            minimum=round(canvas._min_zoom * 100),
            maximum=round(canvas._max_zoom * 100),
            fits=ZOOM_FIT_ITEMS,
            fit=self._zoom_fit,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        choice = dialog.choice()
        if isinstance(choice, str):
            self._zoom_fit = choice
            self._reapply_zoom_fit()
        else:
            self._zoom_fit = None
            canvas.set_zoom(choice / 100.0)

    def render_to_printer(self, printer: QPrinter) -> None:
        """Render paginated Quire document in full vector fidelity onto target printer."""
        # Merge to Printer prints a separate canvas, leaving the document untouched (Q42).
        canvas = self._print_canvas or self.writer_view.canvas_view
        if not canvas.pagination or not canvas.pagination.pages:
            canvas.pagination = paginate_document(canvas.doc)

        pages = canvas.pagination.pages
        if not pages:
            return

        pr = printer.printRange()
        if pr == QPrinter.PrintRange.PageRange:
            f_p = max(1, printer.fromPage() or 1)
            t_p = min(len(pages), printer.toPage() or len(pages))
            selected_pages = pages[f_p - 1 : t_p] if f_p <= t_p else []
        elif pr == QPrinter.PrintRange.CurrentPage:
            p_idx = canvas.controller.pos_to_canvas(canvas.controller.pos)[0]
            p_idx = max(0, min(len(pages) - 1, p_idx))
            selected_pages = [pages[p_idx]]
        elif pr == QPrinter.PrintRange.Selection:
            sel = getattr(canvas.controller, "selection", None)
            if sel is not None and not sel.is_collapsed:
                start_pos, end_pos = sel.ordered_range(canvas.doc)
                p0 = canvas.controller.pos_to_canvas(start_pos)[0]
                p1 = canvas.controller.pos_to_canvas(end_pos)[0]
                lo = max(0, min(len(pages) - 1, min(p0, p1)))
                hi = max(0, min(len(pages) - 1, max(p0, p1)))
                selected_pages = pages[lo : hi + 1]
            else:
                p_idx = canvas.controller.pos_to_canvas(canvas.controller.pos)[0]
                p_idx = max(0, min(len(pages) - 1, p_idx))
                selected_pages = [pages[p_idx]]
        else:
            selected_pages = pages

        if not selected_pages:
            return

        from atboffice.ui.printing.printer_setup import (
            begin_points_painter,
            configure_page,
            new_page,
        )

        # Each page keeps its section's own paper size and orientation, full page.
        configure_page(printer, selected_pages[0].width, selected_pages[0].height)
        painter = begin_points_painter(printer)
        try:
            for p_idx, page in enumerate(selected_pages):
                if p_idx > 0:
                    new_page(printer, page.width, page.height)
                canvas.render_page_to_painter(painter, page)
        finally:
            painter.end()

    def insert_wordart(self, data: bytes, spec: dict[str, Any]) -> bool:
        """Insert rendered WordArt and retain its spec for WordArt toolbar edits."""
        from atboffice.modules.common.wordart_gallery import wordart_box
        from atboffice.modules.writer.models.drawing import PictureItem

        name = f"WordArt: {str(spec.get('text', 'WordArt'))[:20]}"
        canvas = self.writer_view.canvas_view

        def pictures() -> list[PictureItem]:
            return [
                it for p in canvas.doc.main.paras for it in p.runs if isinstance(it, PictureItem)
            ]

        before = {id(pic) for pic in pictures()}
        ok = self.insert_image_bytes(data, "png", name)
        if not ok:
            return False
        new_pics = [pic for pic in pictures() if id(pic) not in before]
        if len(new_pics) != 1:
            logger.warning("WordArt insert: expected one new picture, found %d", len(new_pics))
            return True
        pic = new_pics[0]
        w_pt, h_pt = wordart_box(spec)
        pic.width = w_pt
        pic.height = h_pt
        pic.raw_data["wordart_spec"] = spec
        pic.raw_data["is_wordart"] = True
        canvas.refresh_layout()
        return True

    def dropEvent(self, event: Any) -> None:
        """Dropped pictures go where they were dropped on the page, not at the caret (#573)."""
        from atboffice.ui.shell.file_drops import classify_drop

        canvas = self.writer_view.canvas_view
        if classify_drop(event.mimeData(), images=True).images:
            vp = canvas.viewport()
            vp_pt = vp.mapFrom(self, event.position().toPoint())
            if vp.rect().contains(vp_pt):
                canvas.place_caret_at_viewport(vp_pt)
        super().dropEvent(event)

    def insert_image_bytes(self, data: bytes, ext: str = "png", name: str = "") -> bool:
        """Picture adapter used by Clip Art, WordArt and image paste."""
        from atboffice.ui.shell.quire_commands import insert_picture_bytes

        safe = "".join(ch for ch in (name or "picture") if ch.isalnum() or ch in "-_ ").strip()
        ok = insert_picture_bytes(
            self.writer_view.canvas_view, data, f"{safe or 'picture'}.{ext}", ext
        )
        if ok:
            self.set_modified(True)
        return ok

    def open_page_setup(self) -> bool:
        """File > Page Setup (also the Print Preview "Page Setup" button)."""
        self.writer_view._on_page_setup_requested()
        return True  # re-rendering the preview is cheap; always refresh

    def retranslate_ui(self) -> None:
        """Update localized UI strings when application language changes."""
        super().retranslate_ui()
        if hasattr(self, "action_registry"):
            self.action_registry.retranslate_ui(safe_tr)
        if hasattr(self, "toolbars"):
            retranslate_quire_toolbars(self.toolbars, safe_tr)
        for sub, title in getattr(self, "_quire_submenus", {}).values():
            sub.setTitle(safe_tr(title))
        if hasattr(self, "styles_pane"):
            self.styles_pane.retranslate_ui()
        if hasattr(self, "research_pane"):
            reg_dock = getattr(self.task_pane_dock, "_registry", {})
            if "research" in reg_dock:
                reg_dock["research"].title = safe_tr("信息检索")
            self.research_pane.retranslate_ui()
        if hasattr(self, "toolbar_standard"):
            self.toolbar_standard.setWindowTitle(safe_tr("常用"))
        if hasattr(self, "toolbar_formatting"):
            self.toolbar_formatting.setWindowTitle(safe_tr("格式"))
        if hasattr(self, "btn_font_color"):
            self.btn_font_color.setToolTip(safe_tr("字体颜色"))
            self.btn_font_color.setStatusTip(safe_tr("更改文本字体颜色"))
        if hasattr(self, "btn_highlight_color"):
            self.btn_highlight_color.setToolTip(safe_tr("突出显示"))
            self.btn_highlight_color.setStatusTip(safe_tr("突出显示所选文本"))
        if hasattr(self, "writer_view"):
            self.writer_view.retranslate_ui()
        if hasattr(self, "menu_bar"):
            self.menu_bar.retranslate_ui()
        if hasattr(self, "status_bar") and hasattr(self.status_bar, "retranslate_ui"):
            self.status_bar.retranslate_ui()
            self.update_status_fields()
