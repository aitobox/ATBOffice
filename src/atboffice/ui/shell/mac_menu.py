# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""macOS native system menu bar and HIG-compliant shortcut dispatcher."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QMenuBar

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.core.i18n import safe_tr

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMainWindow


# Menu items that only make sense inside specific editors. Every other app type
# (including the Start Center and the generic shell) hides them.
_APP_SPECIFIC_ACTIONS: dict[str, frozenset[str]] = {
    "view_web": frozenset({"quire"}),
    "view_print": frozenset({"quire"}),
    "view_reading": frozenset({"quire"}),
    "view_outline": frozenset({"quire"}),
    "view_doc_map": frozenset({"quire"}),
    "view_thumbnails": frozenset({"quire"}),
    "tools_word_count": frozenset({"quire"}),
    "research": frozenset({"quire", "ledger", "lectern"}),
    "thesaurus": frozenset({"quire", "ledger", "lectern"}),
    "stylesPane": frozenset({"quire"}),
    "view_page_break": frozenset({"ledger"}),
    "pageSetup": frozenset({"quire", "ledger", "lectern"}),
    "windowSplit": frozenset({"ledger"}),
    "windowSplitVertical": frozenset({"ledger"}),
    "freezePanes": frozenset({"ledger"}),
    "freezeTopRow": frozenset({"ledger"}),
    "freezeFirstCol": frozenset({"ledger"}),
    "unfreezePanes": frozenset({"ledger"}),
    "insert_function": frozenset({"ledger"}),
    "background": frozenset({"lectern"}),
    # Word/PowerPoint-only items that have no Excel 2003 equivalent
    "format_paragraph": frozenset({"quire", "lectern"}),
    "bullets": frozenset({"quire", "lectern"}),
    "numbering": frozenset({"quire", "lectern"}),
    "format_tabs": frozenset({"quire"}),
    # No PowerPoint 2003 equivalent
    "insert_page_break": frozenset({"quire", "ledger"}),
    "format_borders": frozenset({"quire", "ledger"}),
    "insert_page_number": frozenset({"quire", "lectern"}),
    "insert_date_time": frozenset({"quire", "lectern"}),
    "tools_language": frozenset({"quire", "lectern"}),
    "view_ruler": frozenset({"quire", "lectern"}),
    # Spreadsheet items (some shared with the editor that has the same Office command)
    "headerFooter": frozenset({"ledger", "quire", "lectern"}),
    "insertChart": frozenset({"ledger", "lectern"}),
    "insertComment": frozenset({"ledger", "quire", "lectern"}),
    "condFormat": frozenset({"ledger"}),
    "autoFormat": frozenset({"ledger"}),
    "scenarios": frozenset({"ledger"}),
    "viewMaster": frozenset({"lectern"}),
    "view_handout_master": frozenset({"lectern"}),
    "view_notes_master": frozenset({"lectern"}),
    # PowerPoint 2003 slide commands
    "newSlide": frozenset({"lectern"}),
    "duplicateSlide": frozenset({"lectern"}),
    "deleteSlide": frozenset({"lectern"}),
    "viewSorter": frozenset({"lectern"}),
    "viewNotesPage": frozenset({"lectern"}),
    "view_slideshow": frozenset({"lectern"}),
    "slideDesign": frozenset({"lectern"}),
    "slideLayout": frozenset({"lectern"}),
}

# Submenus that only exist inside specific editors (menu_map key -> app types).
_APP_SPECIFIC_MENUS: dict[str, frozenset[str]] = {
    "edit_clear": frozenset({"ledger"}),
    "data_outline": frozenset({"ledger"}),
    "insert_name": frozenset({"ledger"}),
    "tools_protection": frozenset({"ledger"}),
    "view_master": frozenset({"lectern"}),
}


class MacMenuBar(QMenuBar):
    """System menu bar adhering to Apple HIG and Office 2003 9-menu layout."""

    def __init__(
        self,
        parent: QMainWindow | None = None,
        app_type: str = "generic",
    ) -> None:
        super().__init__(parent)
        self.setNativeMenuBar(True)

        if app_type != "generic":
            self.app_type = app_type
        else:
            self.app_type = getattr(parent, "app_type", "generic")

        # Connect or create centralized ActionRegistry
        has_reg = (
            parent is not None
            and hasattr(parent, "action_registry")
            and parent.action_registry is not None
        )
        if has_reg:
            self.action_registry: ActionRegistry = parent.action_registry
        else:
            self.action_registry = ActionRegistry(self)

        self.action_map: dict[str, QAction] = {}
        self.menu_map: dict[str, QMenu] = {}
        self.app_menu: QMenu | None = None
        self.sep_format_cells: QAction | None = None

        self._build_menus()
        self._update_app_menu()
        self.retranslate_ui()
        self._bind_window_slots(parent)

    def _reg_act(
        self,
        menu: QMenu,
        aid: str,
        alias: str | None = None,
        label: str = "",
        tip: str = "",
        shortcut: Any = None,
        checkable: bool = False,
        checked: bool = False,
        enabled: bool = True,
    ) -> QAction:
        """Register action in ActionRegistry, register aliases, and add to menu."""
        spec = ActionSpec(
            id=aid,
            label=label,
            tip=tip,
            shortcut=shortcut,
            checkable=checkable,
            checked=checked,
            enabled=enabled,
        )
        action = self.action_registry.register_action(spec, parent=self)
        menu.addAction(action)

        self.action_map[aid] = action
        if alias:
            self.action_map[alias] = action
            self.action_registry.register_alias(alias, aid)

        return action

    def _update_app_specific_visibility(self) -> None:
        """Show editor-specific menu items only inside the editors that support them."""
        for aid, app_types in _APP_SPECIFIC_ACTIONS.items():
            action = self.action_map.get(aid)
            if action is not None:
                action.setVisible(self.app_type in app_types)
        for key, app_types in _APP_SPECIFIC_MENUS.items():
            menu = self.menu_map.get(key)
            if menu is not None:
                menu.menuAction().setVisible(self.app_type in app_types)

    def _update_format_cells_visibility(self) -> None:
        """Update visibility of format cells action and separator based on app context."""
        is_ledger = self.app_type == "ledger"
        if "edit_format_cells" in self.action_map:
            self.action_map["edit_format_cells"].setVisible(is_ledger)
        if "format_cells" in self.action_map:
            self.action_map["format_cells"].setVisible(is_ledger)
        if "tools_goal_seek" in self.action_map:
            self.action_map["tools_goal_seek"].setVisible(is_ledger)
        if "goalSeek" in self.action_map:
            self.action_map["goalSeek"].setVisible(is_ledger)
        if "tools_solver" in self.action_map:
            self.action_map["tools_solver"].setVisible(is_ledger)
        if "solver" in self.action_map:
            self.action_map["solver"].setVisible(is_ledger)
        if self.sep_format_cells is not None:
            self.sep_format_cells.setVisible(is_ledger)

    def _update_app_shortcuts(self) -> None:
        """Shortcuts whose keys mean something else in another editor.

        Cmd+M minimizes on macOS, except in Lectern where Ctrl+M adds a slide;
        Alt+Shift+Right / Left group rows in Ledger but promote and demote text
        in Quire and Lectern. Ctrl+D is Font only in Quire (Fill Down in Ledger,
        unbound in Lectern); Shift+F3 is Insert Function only in Ledger. Ledger
        leaves Ctrl+0 / Ctrl+- / Ctrl++ to the grid (hide columns, delete and insert
        cells), as Excel does, so its zoom commands have no shortcut.
        """
        is_ledger = self.app_type == "ledger"
        zoom = not is_ledger
        wanted: dict[str, Any] = {
            "format_font": "Ctrl+D" if self.app_type == "quire" else "",
            "insert_function": "Shift+F3" if is_ledger else "",
            "zoom_in": QKeySequence.StandardKey.ZoomIn if zoom else "",
            "zoom_out": QKeySequence.StandardKey.ZoomOut if zoom else "",
            "zoom_reset": "Ctrl+0" if zoom else "",
            "window_minimize": "Ctrl+M"
            if sys.platform == "darwin" and self.app_type != "lectern"
            else "",
            "outlineGroup": "Alt+Shift+Right" if is_ledger else "",
            "outlineUngroup": "Alt+Shift+Left" if is_ledger else "",
        }
        for aid, keys in wanted.items():
            action = self.action_map.get(aid)
            if action is None:
                continue
            if isinstance(keys, QKeySequence.StandardKey):
                action.setShortcuts(keys)
            else:
                action.setShortcut(QKeySequence(keys))

    def _update_app_menu(self) -> None:
        """Dynamically attach application-specific 7th menu before Window menu."""
        self._update_app_shortcuts()
        if self.app_menu is not None:
            self.removeAction(self.app_menu.menuAction())
            self.app_menu = None

        target_menu_key: str | None = None
        if self.app_type == "quire":
            target_menu_key = "table"
        elif self.app_type == "ledger":
            target_menu_key = "data"
        elif self.app_type == "lectern":
            target_menu_key = "slideshow"

        if target_menu_key and target_menu_key in self.menu_map:
            new_menu = self.menu_map[target_menu_key]
            if "window" in self.menu_map:
                self.insertMenu(self.menu_map["window"].menuAction(), new_menu)
            else:
                self.addMenu(new_menu)
            self.app_menu = new_menu

    def set_app_type(self, app_type: str) -> None:
        """Switch application context dynamically and update labels/visibility."""
        self.app_type = app_type
        self._update_app_menu()
        self._update_format_cells_visibility()
        self.retranslate_ui()

    def _build_menus(self) -> None:
        """Create full Office 2003 9-menu hierarchy and register standard actions."""
        # 1. File Menu
        menu_file = self.addMenu("")
        self.menu_map["file"] = menu_file

        self._reg_act(menu_file, "new", "file_new", shortcut=QKeySequence.StandardKey.New)
        self._reg_act(menu_file, "open", "file_open", shortcut=QKeySequence.StandardKey.Open)
        menu_file.addSeparator()

        self._reg_act(menu_file, "save", "file_save", shortcut=QKeySequence.StandardKey.Save)
        self._reg_act(
            menu_file, "save_as", "file_save_as", shortcut=QKeySequence.StandardKey.SaveAs
        )
        menu_file.addSeparator()

        self._reg_act(menu_file, "pageSetup", "file_page_setup")
        self._reg_act(menu_file, "printPreview", "file_print_preview")
        self._reg_act(menu_file, "print", "file_print", shortcut=QKeySequence.StandardKey.Print)
        menu_file.addSeparator()

        self._reg_act(menu_file, "export_pdf", "file_export_pdf")
        self._reg_act(menu_file, "security_options", "file_security_options")
        menu_file.addSeparator()

        self._reg_act(menu_file, "properties", "file_properties")
        menu_file.addSeparator()

        self._reg_act(menu_file, "close", "file_close", shortcut=QKeySequence.StandardKey.Close)

        # 2. Edit Menu
        menu_edit = self.addMenu("")
        self.menu_map["edit"] = menu_edit

        self._reg_act(menu_edit, "undo", "edit_undo", shortcut=QKeySequence.StandardKey.Undo)
        self._reg_act(menu_edit, "redo", "edit_redo", shortcut=QKeySequence.StandardKey.Redo)
        menu_edit.addSeparator()

        self._reg_act(menu_edit, "cut", "edit_cut", shortcut=QKeySequence.StandardKey.Cut)
        self._reg_act(menu_edit, "copy", "edit_copy", shortcut=QKeySequence.StandardKey.Copy)
        self._reg_act(menu_edit, "officeClipboard", "edit_office_clipboard")
        self._reg_act(menu_edit, "paste", "edit_paste", shortcut=QKeySequence.StandardKey.Paste)
        self._reg_act(menu_edit, "pasteSpecial", "edit_paste_special")
        menu_edit.addSeparator()

        self._reg_act(
            menu_edit,
            "selectAll",
            "edit_select_all",
            shortcut=QKeySequence.StandardKey.SelectAll,
        )
        self._reg_act(menu_edit, "find", "edit_find", shortcut=QKeySequence.StandardKey.Find)
        self._reg_act(
            menu_edit, "replace", "edit_replace", shortcut=QKeySequence.StandardKey.Replace
        )

        # Edit > Clear (Ledger)
        menu_clear = menu_edit.addMenu("")
        self.menu_map["edit_clear"] = menu_clear
        self._reg_act(menu_clear, "clearAll", "edit_clear_all")
        self._reg_act(menu_clear, "clearFormats", "edit_clear_formats")
        self._reg_act(menu_clear, "clearContents", "edit_clear_contents")
        self._reg_act(menu_clear, "clearComments", "edit_clear_comments")
        self._reg_act(menu_edit, "deleteSlide", "edit_delete_slide")

        self.sep_format_cells = menu_edit.addSeparator()
        self._reg_act(
            menu_edit, "format_cells", "edit_format_cells", shortcut=QKeySequence("Ctrl+1")
        )

        # 3. View Menu
        menu_view = self.addMenu("")
        self.menu_map["view"] = menu_view

        self._reg_act(
            menu_view,
            "view_normal",
            "view_normal",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_page_break",
            "view_page_break",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_web",
            "view_web",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_print",
            "view_print",
            checkable=True,
            checked=True,
        )
        self._reg_act(
            menu_view,
            "view_reading",
            "view_reading",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_outline",
            "view_outline",
            checkable=True,
            checked=False,
        )
        self._reg_act(menu_view, "viewSorter", "view_slide_sorter", checkable=True)
        self._reg_act(menu_view, "viewNotesPage", "view_notes_page", checkable=True)
        self._reg_act(menu_view, "view_slideshow")
        menu_view_master = menu_view.addMenu("")
        self.menu_map["view_master"] = menu_view_master
        self._reg_act(menu_view_master, "viewMaster", checkable=True, checked=False)
        self._reg_act(menu_view_master, "view_handout_master", checkable=True, checked=False)
        self._reg_act(menu_view_master, "view_notes_master", checkable=True, checked=False)
        menu_view.addSeparator()

        self._reg_act(
            menu_view,
            "taskPane",
            "view_task_pane",
            shortcut=QKeySequence("Ctrl+F1"),
            checkable=True,
        )
        self._reg_act(
            menu_view,
            "view_doc_map",
            "view_doc_map",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_thumbnails",
            "view_thumbnails",
            checkable=True,
            checked=False,
        )
        self._reg_act(
            menu_view,
            "view_ruler",
            "view_ruler",
            checkable=True,
            checked=True,
        )
        self._reg_act(menu_view, "headerFooter", "view_header_footer")
        menu_view.addSeparator()

        self._reg_act(
            menu_view,
            "view_fullscreen",
            "view_fullscreen",
            shortcut=QKeySequence.StandardKey.FullScreen,
        )
        menu_view.addSeparator()

        self._reg_act(
            menu_view, "zoom_in", "view_zoom_in", shortcut=QKeySequence.StandardKey.ZoomIn
        )
        self._reg_act(
            menu_view, "zoom_out", "view_zoom_out", shortcut=QKeySequence.StandardKey.ZoomOut
        )
        self._reg_act(menu_view, "zoom_reset", "view_zoom_reset", shortcut=QKeySequence("Ctrl+0"))
        menu_view.addSeparator()

        # Themes Sub-menu
        menu_theme = menu_view.addMenu("")
        self.menu_map["theme"] = menu_theme

        self._reg_act(menu_theme, "theme_apple", "theme_apple", checkable=True, checked=True)
        self._reg_act(
            menu_theme, "theme_luna_blue", "theme_luna_blue", checkable=True, checked=False
        )
        self._reg_act(
            menu_theme, "theme_luna_silver", "theme_luna_silver", checkable=True, checked=False
        )
        self._reg_act(
            menu_theme, "theme_luna_olive", "theme_luna_olive", checkable=True, checked=False
        )
        self._reg_act(menu_theme, "theme_classic", "theme_classic", checkable=True, checked=False)
        self._reg_act(menu_theme, "theme_paper", "theme_paper", checkable=True, checked=False)
        menu_theme.addSeparator()
        self._reg_act(
            menu_theme, "theme_style_classic", "theme_style_classic", checkable=True, checked=False
        )
        self._reg_act(
            menu_theme, "theme_style_paper", "theme_style_paper", checkable=True, checked=False
        )
        self._reg_act(
            menu_theme, "theme_style_ribbon", "theme_style_ribbon", checkable=True, checked=True
        )
        menu_theme.addSeparator()
        self._reg_act(menu_theme, "theme_selector", "theme_selector")

        # 4. Insert Menu
        menu_insert = self.addMenu("")
        self.menu_map["insert"] = menu_insert

        self._reg_act(menu_insert, "newSlide", "insert_new_slide", shortcut=QKeySequence("Ctrl+M"))
        self._reg_act(menu_insert, "duplicateSlide", "insert_duplicate_slide")
        menu_insert.addSeparator()
        self._reg_act(
            menu_insert,
            "insert_page_break",
            "insert_page_break",
            shortcut=QKeySequence("Ctrl+Return"),
        )
        self._reg_act(
            menu_insert,
            "insert_page_number",
            "insert_page_number",
            shortcut=QKeySequence("Alt+Shift+P"),
        )
        self._reg_act(
            menu_insert,
            "insert_date_time",
            "insert_date_time",
            shortcut=QKeySequence("Alt+Shift+D"),
        )
        self._reg_act(menu_insert, "insert_symbol", "insert_symbol")
        self._reg_act(
            menu_insert,
            "insert_function",
            "insert_function",
            shortcut=QKeySequence("Shift+F3"),
        )
        menu_name = menu_insert.addMenu("")
        self.menu_map["insert_name"] = menu_name
        self._reg_act(
            menu_name, "defineName", "insert_name_define", shortcut=QKeySequence("Ctrl+F3")
        )
        self._reg_act(menu_insert, "insertComment", "insert_comment")
        self._reg_act(menu_insert, "insertChart", "insert_chart_menu")
        menu_insert.addSeparator()

        menu_picture = menu_insert.addMenu(safe_tr("图片(&P)"))
        self.menu_map["insert_picture_menu"] = menu_picture
        self._reg_act(menu_picture, "insert_clipart", "insert_clipart")
        self._reg_act(menu_picture, "insert_picture", "insert_picture")
        self._reg_act(menu_picture, "insert_wordart", "insert_wordart")
        self._reg_act(menu_picture, "insert_shape", "insert_shape")
        menu_insert.addSeparator()

        self._reg_act(menu_insert, "hyperlink", "insert_hyperlink", shortcut=QKeySequence("Ctrl+K"))

        # 5. Format Menu
        menu_format = self.addMenu("")
        self.menu_map["format"] = menu_format

        self._reg_act(menu_format, "format_font", "format_font", shortcut=QKeySequence("Ctrl+D"))
        self._reg_act(menu_format, "format_paragraph", "format_paragraph")
        menu_format.addSeparator()

        self._reg_act(menu_format, "bullets", "format_bullets", checkable=True)
        self._reg_act(menu_format, "numbering", "format_numbering", checkable=True)
        menu_format.addSeparator()

        self._reg_act(menu_format, "format_borders", "format_borders")
        self._reg_act(menu_format, "format_tabs", "format_tabs")
        self._reg_act(menu_format, "stylesPane", "format_styles")
        menu_format.addSeparator()
        self._reg_act(menu_format, "slideDesign", "format_slide_design")
        self._reg_act(menu_format, "slideLayout", "format_slide_layout")
        self._reg_act(menu_format, "background", "format_background")
        self._reg_act(menu_format, "autoFormat", "format_autoformat")
        self._reg_act(menu_format, "condFormat", "format_conditional")

        # 6. Tools Menu
        menu_tools = self.addMenu("")
        self.menu_map["tools"] = menu_tools

        self._reg_act(menu_tools, "spelling", "tools_spelling", shortcut=QKeySequence("F7"))
        self._reg_act(menu_tools, "research", "tools_research")
        self._reg_act(menu_tools, "thesaurus", "thesaurus", shortcut=QKeySequence("Shift+F7"))
        self._reg_act(menu_tools, "tools_word_count", "wordCount")
        self._reg_act(menu_tools, "tools_language", "tools_language")
        menu_tools.addSeparator()
        self._reg_act(menu_tools, "tools_goal_seek", "tools_goal_seek")
        self._reg_act(menu_tools, "tools_solver", "solver")
        self._reg_act(menu_tools, "scenarios", "tools_scenarios_menu")
        menu_protect = menu_tools.addMenu("")
        self.menu_map["tools_protection"] = menu_protect
        self._reg_act(menu_protect, "protectSheet", "tools_protect_sheet_menu")
        self._reg_act(menu_protect, "protectWorkbook", "tools_protect_workbook_menu")
        menu_tools.addSeparator()

        self._reg_act(menu_tools, "tools_options", "tools_options")

        # 7. App-specific standalone menu instances (prepared but dynamically mounted)
        # 7a. Table Menu (Quire)
        menu_table = QMenu(self)
        self.menu_map["table"] = menu_table

        self._reg_act(menu_table, "drawTable", "table_draw")
        self._reg_act(menu_table, "table_insert", "table_insert")
        self._reg_act(menu_table, "table_delete", "table_delete")
        self._reg_act(menu_table, "table_select", "table_select")
        menu_table.addSeparator()
        self._reg_act(menu_table, "mergeCells", "table_merge")
        self._reg_act(menu_table, "splitCells", "table_split")
        menu_table.addSeparator()
        self._reg_act(menu_table, "table_properties", "table_properties")

        # 7b. Data Menu (Ledger)
        menu_data = QMenu(self)
        self.menu_map["data"] = menu_data

        self._reg_act(menu_data, "sortAsc", "data_sort_asc")
        self._reg_act(menu_data, "sortDesc", "data_sort_desc")
        menu_data.addSeparator()
        self._reg_act(menu_data, "data_filter", "data_filter")
        self._reg_act(menu_data, "data_validation", "data_validation")
        menu_data.addSeparator()
        self._reg_act(menu_data, "sortDlg", "data_sort")
        menu_data.addSeparator()
        self._reg_act(menu_data, "advancedFilter", "data_advanced_filter_menu")
        self._reg_act(menu_data, "showAllFilter", "data_show_all")
        menu_data.addSeparator()
        self._reg_act(menu_data, "data_subtotals", "data_subtotals")
        self._reg_act(menu_data, "dataTable", "data_table_menu")
        self._reg_act(menu_data, "textToColumns", "data_text_to_columns_menu")
        self._reg_act(menu_data, "removeDuplicates", "data_remove_duplicates")
        self._reg_act(menu_data, "consolidate", "data_consolidate_menu")
        menu_outline = menu_data.addMenu("")
        self.menu_map["data_outline"] = menu_outline
        self._reg_act(menu_outline, "outlineHideDetail", "data_hide_detail")
        self._reg_act(menu_outline, "outlineShowDetail", "data_show_detail")
        menu_outline.addSeparator()
        # Alt+Shift+Right / Left are set in Ledger only (see _update_app_shortcuts).
        self._reg_act(menu_outline, "outlineGroup", "data_group")
        self._reg_act(menu_outline, "outlineUngroup", "data_ungroup")
        self._reg_act(menu_outline, "outlineClear", "data_clear_outline")
        menu_data.addSeparator()
        self._reg_act(menu_data, "importHtml", "data_import_html")
        menu_data.addSeparator()
        self._reg_act(menu_data, "data_pivottable", "data_pivottable")

        # 7c. Slide Show Menu (Lectern)
        menu_slideshow = QMenu(self)
        self.menu_map["slideshow"] = menu_slideshow

        self._reg_act(
            menu_slideshow, "start_slideshow", "slideshow_start", shortcut=QKeySequence("F5")
        )
        self._reg_act(
            menu_slideshow,
            "start_slideshow_current",
            "slideshow_current",
            shortcut=QKeySequence("Shift+F5"),
        )
        menu_slideshow.addSeparator()
        self._reg_act(menu_slideshow, "slideshow_setup", "slideshow_setup")
        self._reg_act(menu_slideshow, "slideshow_rehearse", "slideshow_rehearse")
        menu_slideshow.addSeparator()
        self._reg_act(menu_slideshow, "slideshow_transition", "slideshow_transition")

        # 8. Window Menu
        menu_window = self.addMenu("")
        self.menu_map["window"] = menu_window

        self._reg_act(menu_window, "window_minimize", "window_minimize")
        self._reg_act(menu_window, "window_zoom", "window_zoom")
        self._reg_act(menu_window, "windowSplit", "window_split")
        self._reg_act(menu_window, "windowSplitVertical")
        self._reg_act(menu_window, "freezePanes", "window_freeze_panes")
        self._reg_act(menu_window, "freezeTopRow", "window_freeze_top_row")
        self._reg_act(menu_window, "freezeFirstCol", "window_freeze_first_col")
        self._reg_act(menu_window, "unfreezePanes", "window_unfreeze_panes")
        menu_window.addSeparator()
        self._reg_act(menu_window, "window_bring_all", "window_bring_all")

        # 9. Help Menu
        menu_help = self.addMenu("")
        self.menu_map["help"] = menu_help

        from atboffice.core.distribution import is_mas_build

        self._reg_act(
            menu_help, "help", "help_contents", shortcut=QKeySequence.StandardKey.HelpContents
        )
        self._reg_act(menu_help, "help_assistant", "help_assistant")
        if not is_mas_build():
            self._reg_act(menu_help, "check_updates", "check_updates")
        menu_help.addSeparator()
        self._reg_act(menu_help, "about", "help_about")

    def _bind_window_slots(self, window: QMainWindow | None) -> None:
        """Bind default window callbacks as ActionRegistry handlers.

        The registry's single ``triggered`` connection is the only dispatch path, so a
        menu or toolbar trigger runs exactly one handler. Defaults are only installed for
        actions that have no handler yet; a window's own ``set_handler`` call (made after
        the menu bar is built) replaces the default instead of stacking on top of it.
        """
        if window is None:
            return

        registry = self.action_registry

        def bind_default(action_key: str, handler: Any) -> None:
            if action_key not in self.action_map:
                return
            spec = registry.get_spec(action_key)
            if spec is not None and spec.handler is not None:
                return
            registry.set_handler(action_key, handler)

        def connect_if(action_key: str, attr_name: str) -> None:
            if hasattr(window, attr_name):
                bind_default(action_key, lambda w=window, a=attr_name: getattr(w, a)())

        connect_if("file_new", "new_file")
        connect_if("file_open", "open_file_dialog")
        connect_if("file_save", "save_file")
        connect_if("file_save_as", "save_file_as")
        # Prefer the workbook-aware printer when the window provides one.
        connect_if("file_print", "print_workbook")
        connect_if("file_print", "print_document")
        connect_if("file_print_preview", "print_preview")
        connect_if("file_export_pdf", "export_pdf")
        connect_if("file_security_options", "show_security_options")
        connect_if("file_close", "close")

        connect_if("edit_undo", "undo")
        connect_if("edit_redo", "redo")
        connect_if("edit_cut", "cut")
        connect_if("edit_copy", "copy")
        connect_if("edit_paste", "paste")
        connect_if("edit_office_clipboard", "open_clipboard_pane")
        connect_if("edit_select_all", "select_all")
        connect_if("edit_find", "open_find_dialog")
        connect_if("edit_replace", "open_replace_dialog")
        connect_if("edit_format_cells", "format_cells")
        connect_if("format_background", "open_background_dialog")

        connect_if("view_normal", "set_normal_view")
        connect_if("view_page_break", "set_page_break_view")
        connect_if("view_fullscreen", "toggle_fullscreen")
        connect_if("view_zoom_in", "zoom_in")
        connect_if("view_zoom_out", "zoom_out")
        connect_if("view_zoom_reset", "zoom_reset")

        if hasattr(window, "set_theme"):
            color_actions = (
                ("theme_apple", "apple"),
                ("theme_luna_blue", "blue"),
                ("theme_luna_silver", "silver"),
                ("theme_luna_olive", "olive"),
                ("theme_classic", "classic"),
                ("theme_paper", "paper"),
            )
            cur_theme = getattr(window, "current_theme", None)
            use_color_setter = hasattr(window, "set_color_theme")
            for action_key, theme in color_actions:
                if use_color_setter:
                    bind_default(action_key, lambda w=window, t=theme: w.set_color_theme(t))
                else:
                    bind_default(action_key, lambda w=window, t=theme: w.set_theme(t))
                if isinstance(cur_theme, str) and action_key in self.action_map:
                    self.action_map[action_key].setChecked(cur_theme == theme)

            style_actions = (
                ("theme_style_classic", "classic"),
                ("theme_style_paper", "paper"),
                ("theme_style_ribbon", "ribbon"),
            )
            cur_style = getattr(window, "current_style", None)
            for action_key, ui_style in style_actions:
                if hasattr(window, "set_ui_style"):
                    bind_default(action_key, lambda w=window, s=ui_style: w.set_ui_style(s))
                if isinstance(cur_style, str) and action_key in self.action_map:
                    self.action_map[action_key].setChecked(cur_style == ui_style)

        connect_if("theme_selector", "show_theme_dialog")

        connect_if("tools_options", "show_options_dialog")
        connect_if("tools_goal_seek", "open_goal_seek")
        connect_if("tools_solver", "open_solver")
        connect_if("data_pivottable", "open_pivot_wizard")
        connect_if("insert_function", "open_function_wizard")
        connect_if("insert_clipart", "open_clipart_dialog")
        connect_if("insert_picture", "insert_picture")
        connect_if("insert_wordart", "open_wordart_gallery")

        connect_if("window_minimize", "showMinimized")
        connect_if("window_zoom", "toggle_maximized")
        connect_if("window_bring_all", "bring_all_to_front")

        connect_if("help_contents", "show_help")
        connect_if("help_assistant", "toggle_assistant")
        connect_if("check_updates", "check_for_updates")
        connect_if("help_about", "show_about")

    def retranslate_ui(self) -> None:
        """Translate all menus and actions dynamically."""
        self._update_format_cells_visibility()
        self._update_app_specific_visibility()

        # Top-level menu titles
        if "file" in self.menu_map:
            self.menu_map["file"].setTitle(safe_tr("文件"))
        if "edit" in self.menu_map:
            self.menu_map["edit"].setTitle(safe_tr("编辑"))
        if "view" in self.menu_map:
            self.menu_map["view"].setTitle(safe_tr("视图"))
        if "view_master" in self.menu_map:
            self.menu_map["view_master"].setTitle(safe_tr("母版(&M)"))
        if "theme" in self.menu_map:
            self.menu_map["theme"].setTitle(safe_tr("主题"))
        if "insert" in self.menu_map:
            self.menu_map["insert"].setTitle(safe_tr("插入"))
        if "insert_picture_menu" in self.menu_map:
            self.menu_map["insert_picture_menu"].setTitle(safe_tr("图片(&P)"))
        if "format" in self.menu_map:
            self.menu_map["format"].setTitle(safe_tr("格式"))
        if "edit_clear" in self.menu_map:
            self.menu_map["edit_clear"].setTitle(safe_tr("清除(&A)"))
        if "data_outline" in self.menu_map:
            self.menu_map["data_outline"].setTitle(safe_tr("组及分级显示(&G)"))
        if "insert_name" in self.menu_map:
            self.menu_map["insert_name"].setTitle(safe_tr("名称(&N)"))
        if "tools_protection" in self.menu_map:
            self.menu_map["tools_protection"].setTitle(safe_tr("保护(&P)"))
        if "tools" in self.menu_map:
            self.menu_map["tools"].setTitle(safe_tr("工具"))
        if "table" in self.menu_map:
            self.menu_map["table"].setTitle(safe_tr("表格"))
        if "data" in self.menu_map:
            self.menu_map["data"].setTitle(safe_tr("数据"))
        if "slideshow" in self.menu_map:
            self.menu_map["slideshow"].setTitle(safe_tr("幻灯片放映"))
        if "window" in self.menu_map:
            self.menu_map["window"].setTitle(safe_tr("窗口"))
        if "help" in self.menu_map:
            self.menu_map["help"].setTitle(safe_tr("帮助"))

        # Source (zh-CN) labels; translated when applied below. Action specs keep the
        # source text so every later language switch translates from it again.
        def _src(text: str) -> str:
            return text

        # App-contextual document labels
        if self.app_type == "quire":
            new_text, new_tip = _src("新建文档"), _src("创建空白文档")
            save_text, save_tip = _src("保存当前文档"), _src("保存当前文本文档")
            close_text, close_tip = _src("关闭文档"), _src("关闭当前文档窗口")
        elif self.app_type == "ledger":
            new_text, new_tip = _src("新建工作簿"), _src("创建空白工作簿")
            save_text, save_tip = _src("保存当前工作簿"), _src("保存当前电子表格")
            close_text, close_tip = _src("关闭工作簿"), _src("关闭当前工作簿窗口")
        elif self.app_type == "lectern":
            new_text, new_tip = _src("新建演示文稿"), _src("创建空白演示文稿")
            save_text, save_tip = _src("保存当前演示文稿"), _src("保存当前幻灯片演示")
            close_text, close_tip = _src("关闭演示文稿"), _src("关闭当前演示窗口")
        else:
            new_text, new_tip = _src("新建"), _src("创建新文件")
            save_text, save_tip = _src("保存"), _src("保存当前文件")
            close_text, close_tip = _src("关闭"), _src("关闭当前窗口")

        translations: dict[str, tuple[str, str]] = {
            # File
            "file_new": (new_text, new_tip),
            "new": (new_text, new_tip),
            "file_open": (_src("打开…"), _src("打开现有文档或文件")),
            "open": (_src("打开…"), _src("打开现有文档或文件")),
            "file_save": (save_text, save_tip),
            "save": (save_text, save_tip),
            "file_save_as": (_src("另存为…"), _src("将当前文件保存到新路径")),
            "save_as": (_src("另存为…"), _src("将当前文件保存到新路径")),
            "file_print": (_src("打印…"), _src("调用打印机配置打印文档")),
            "print": (_src("打印…"), _src("调用打印机配置打印文档")),
            "file_page_setup": (
                _src("页面设置(&U)…"),
                _src("设置纸张大小、方向、页边距和页眉页脚"),
            ),
            "pageSetup": (
                _src("页面设置(&U)…"),
                _src("设置纸张大小、方向、页边距和页眉页脚"),
            ),
            "file_print_preview": (
                _src("打印预览"),
                _src("打开全功能交互式打印预览视口"),
            ),
            "printPreview": (
                _src("打印预览"),
                _src("打开全功能交互式打印预览视口"),
            ),
            "file_export_pdf": (
                _src("导出为 PDF(&D)..."),
                _src("将当前文档导出为 PDF 文件"),
            ),
            "export_pdf": (
                _src("导出为 PDF(&D)..."),
                _src("将当前文档导出为 PDF 文件"),
            ),
            "file_security_options": (
                _src("安全选项(&Y)..."),
                _src("设置、更改或删除打开此文档所需的密码"),
            ),
            "security_options": (
                _src("安全选项(&Y)..."),
                _src("设置、更改或删除打开此文档所需的密码"),
            ),
            "file_properties": (
                _src("属性(&I)"),
                _src("查看或编辑文档摘要及统计属性"),
            ),
            "properties": (
                _src("属性(&I)"),
                _src("查看或编辑文档摘要及统计属性"),
            ),
            "file_close": (close_text, close_tip),
            "close": (close_text, close_tip),
            # Edit
            "edit_office_clipboard": (
                _src("Office 剪贴板(&B)…"),
                _src("显示 Office 剪贴板任务窗格（最多保存 24 项）"),
            ),
            "officeClipboard": (
                _src("Office 剪贴板(&B)…"),
                _src("显示 Office 剪贴板任务窗格（最多保存 24 项）"),
            ),
            "edit_undo": (_src("撤销"), _src("撤销上一步操作")),
            "undo": (_src("撤销"), _src("撤销上一步操作")),
            "edit_redo": (_src("重做"), _src("恢复撤销的操作")),
            "redo": (_src("重做"), _src("恢复撤销的操作")),
            "edit_cut": (_src("剪切"), _src("剪切选中内容")),
            "cut": (_src("剪切"), _src("剪切选中内容")),
            "edit_copy": (_src("复制"), _src("复制选中内容")),
            "copy": (_src("复制"), _src("复制选中内容")),
            "edit_paste": (_src("粘贴"), _src("粘贴剪贴板内容")),
            "paste": (_src("粘贴"), _src("粘贴剪贴板内容")),
            "edit_paste_special": (_src("选择性粘贴(&S)…"), _src("以选定的格式粘贴剪贴板内容")),
            "pasteSpecial": (_src("选择性粘贴(&S)…"), _src("以选定的格式粘贴剪贴板内容")),
            "edit_select_all": (_src("全选"), _src("选定当前文档全部内容")),
            "selectAll": (_src("全选"), _src("选定当前文档全部内容")),
            "edit_find": (_src("查找…"), _src("在当前文档或工作表中查找文本")),
            "find": (_src("查找…"), _src("在当前文档或工作表中查找文本")),
            "edit_replace": (_src("替换…"), _src("查找并替换指定文本")),
            "replace": (_src("替换…"), _src("查找并替换指定文本")),
            "edit_format_cells": (
                _src("设置单元格格式…"),
                _src("打开单元格格式设置对话框"),
            ),
            "format_cells": (
                _src("设置单元格格式…"),
                _src("打开单元格格式设置对话框"),
            ),
            # View
            "view_normal": (_src("普通(&N)"), _src("切换到普通视图草稿模式")),
            "view_page_break": (_src("分页预览(&P)"), _src("切换到分页符预览视图")),
            "view_web": (_src("Web 版式(&W)"), _src("切换到 Web 版式视图")),
            "view_print": (_src("页面(&P)"), _src("切换到页面排版视图")),
            "view_reading": (_src("阅读版式(&R)"), _src("切换到双页或舒适阅读版式")),
            "view_outline": (_src("大纲(&O)"), _src("切换到大纲视图")),
            "viewMaster": (
                _src("幻灯片母版(&M)"),
                _src("切换为幻灯片母版视图"),
            ),
            "view_handout_master": (
                _src("讲义母版(&H)"),
                _src("切换为讲义母版视图"),
            ),
            "view_notes_master": (
                _src("备注母版(&N)"),
                _src("切换为备注母版视图"),
            ),
            # PowerPoint slide commands (Lectern)
            "newSlide": (_src("新幻灯片(&M)"), _src("插入新幻灯片 (Ctrl+M)")),
            "duplicateSlide": (_src("幻灯片副本(&D)"), _src("在当前幻灯片之后插入它的副本")),
            "deleteSlide": (_src("删除幻灯片(&D)"), _src("删除选定的幻灯片")),
            "viewSorter": (_src("幻灯片浏览(&D)"), _src("切换为幻灯片浏览视图")),
            "viewNotesPage": (_src("备注页(&P)"), _src("切换为备注页视图")),
            "view_slideshow": (_src("幻灯片放映(&W)"), _src("从第 1 张幻灯片开始全屏播放 (F5)")),
            "slideDesign": (_src("幻灯片设计(&D)"), _src("打开幻灯片设计任务窗格")),
            "slideLayout": (_src("幻灯片版式(&L)"), _src("打开幻灯片版式任务窗格")),
            "view_task_pane": (
                _src("任务窗格(&K)"),
                _src("显示或隐藏侧边任务窗格 (Ctrl+F1)"),
            ),
            "taskPane": (
                _src("任务窗格(&K)"),
                _src("显示或隐藏侧边任务窗格 (Ctrl+F1)"),
            ),
            "view_doc_map": (_src("文档结构图(&D)"), _src("显示或隐藏左侧文档结构图导航")),
            "view_thumbnails": (_src("缩略图(&T)"), _src("显示或隐藏左侧页面缩略图导航")),
            "view_ruler": (_src("标尺(&R)"), _src("显示或隐藏标尺")),
            "view_fullscreen": (_src("全屏(&F)"), _src("进入或退出全屏模式")),
            "view_zoom_in": (_src("放大"), _src("放大视图")),
            "zoom_in": (_src("放大"), _src("放大视图")),
            "view_zoom_out": (_src("缩小"), _src("缩小视图")),
            "zoom_out": (_src("缩小"), _src("缩小视图")),
            "view_zoom_reset": (_src("实际大小"), _src("重置视图比例")),
            "zoom_reset": (_src("实际大小"), _src("重置视图比例")),
            "theme_apple": (
                _src("Apple 现代"),
                _src("切换为 Apple HIG 现代浅色视觉风格"),
            ),
            "theme_luna_blue": (
                _src("Office 2003 经典蓝"),
                _src("切换为经典 Luna 蓝色视觉风格"),
            ),
            "theme_luna_silver": (
                _src("Office 2003 典雅银"),
                _src("切换为经典 Luna 银色视觉风格"),
            ),
            "theme_luna_olive": (
                _src("Office 2003 橄榄绿"),
                _src("切换为经典 Luna 橄榄绿视觉风格"),
            ),
            "theme_classic": (
                _src("Windows 经典"),
                _src("切换为经典 Windows 灰阶视觉风格"),
            ),
            "theme_paper": (
                _src("暖纸青绿"),
                _src("切换为温暖纸张色调与青绿色点缀配色"),
            ),
            "theme_style_classic": (
                _src("经典 Office 2003 样式"),
                _src("使用经典渐变立体工具栏与传统菜单"),
            ),
            "theme_style_paper": (
                _src("Paper 现代扁平样式"),
                _src("使用柔和扁平圆角控件与传统菜单工具栏"),
            ),
            "theme_style_ribbon": (
                _src("Ribbon 功能区样式"),
                _src("使用柔和扁平选项卡式功能区布局"),
            ),
            "theme_selector": (
                _src("主题选择器…"),
                _src("打开外观主题卡片预览与实时切换对话框"),
            ),
            # Insert
            "insert_page_break": (
                _src("分页符"),
                _src("在光标所在处插入分页符"),
            ),
            "insert_page_number": (
                _src("页码…"),
                _src("插入文档当前页码及总页数"),
            ),
            "insert_date_time": (
                _src("日期和时间…"),
                _src("插入系统当前格式化日期和时间"),
            ),
            "insert_symbol": (_src("特殊符号…"), _src("插入特殊符号或常用字符")),
            "insert_function": (
                _src("函数(&F)..."),
                _src("搜索并插入公式计算函数 (Shift+F3)"),
            ),
            "insert_picture": (
                _src("图片来自文件…"),
                _src("从本地磁盘导入图像至画布"),
            ),
            "insert_clipart": (
                _src("剪贴画(&C)..."),
                _src("从内置矢量图库选择并插入剪贴画"),
            ),
            "insert_wordart": (
                _src("艺术字(&W)..."),
                _src("选择样式并插入艺术字 (WordArt)"),
            ),
            "insert_shape": (
                _src("自选图形"),
                _src("插入矩形、线条、箭头等几何矢量图形"),
            ),
            "insert_hyperlink": (
                _src("超链接…"),
                _src("插入或编辑网页、书签跳转超链接"),
            ),
            "hyperlink": (
                _src("超链接…"),
                _src("插入或编辑网页、书签跳转超链接"),
            ),
            # Format
            "format_font": (_src("字体…"), _src("设置文本字体、字号、字形与特效")),
            "format_paragraph": (
                _src("段落…"),
                _src("设置行距、段前段后间距与缩进对齐"),
            ),
            "format_bullets": (
                _src("项目符号"),
                _src("开启或关闭段落项目符号列表"),
            ),
            "bullets": (_src("项目符号"), _src("开启或关闭段落项目符号列表")),
            "format_numbering": (
                _src("项目编号"),
                _src("开启或关闭段落顺序编号列表"),
            ),
            "numbering": (
                _src("项目编号"),
                _src("开启或关闭段落顺序编号列表"),
            ),
            "format_borders": (
                _src("边框和底纹…"),
                _src("配置表格或段落的边框样式与填充底纹"),
            ),
            "format_tabs": (
                _src("制表位…"),
                _src("设置水平标尺上的制表位对齐与前导符"),
            ),
            "format_styles": (
                _src("样式和格式…"),
                _src("打开样式面板应用正文或标题层级样式"),
            ),
            "stylesPane": (
                _src("样式和格式…"),
                _src("打开样式面板应用正文或标题层级样式"),
            ),
            "background": (
                _src("背景(&K)..."),
                _src("设置幻灯片背景格式与填充效果"),
            ),
            "format_background": (
                _src("背景(&K)..."),
                _src("设置幻灯片背景格式与填充效果"),
            ),
            # Tools
            "tools_spelling": (
                _src("拼写和语法检查…"),
                _src("运行词典校对并审查拼写错误 (F7)"),
            ),
            "spelling": (
                _src("拼写和语法检查…"),
                _src("运行词典校对并审查拼写错误 (F7)"),
            ),
            "research": (
                _src("信息检索(&R)..."),
                _src("信息检索与翻译 (Alt+Click)"),
            ),
            "tools_research": (
                _src("信息检索(&R)..."),
                _src("信息检索与翻译 (Alt+Click)"),
            ),
            "thesaurus": (
                _src("同义词库(&T)..."),
                _src("在离线同义词库中查阅同义词与反义词 (Shift+F7)"),
            ),
            "tools_word_count": (
                _src("字数统计(&W)..."),
                _src("统计文档页数、字数、段落数及字符数"),
            ),
            "wordCount": (
                _src("字数统计(&W)..."),
                _src("统计文档页数、字数、段落数及字符数"),
            ),
            "tools_language": (
                _src("语言选择…"),
                _src("配置文本校对及界面显示语言"),
            ),
            "tools_options": (
                _src("选项…"),
                _src("设置全局偏好、自动保存周期与外观主题"),
            ),
            "tools_goal_seek": (
                _src("单变量求解(&G)..."),
                _src("通过调整输入单元格使公式达到目标值"),
            ),
            "goalSeek": (
                _src("单变量求解(&G)..."),
                _src("通过调整输入单元格使公式达到目标值"),
            ),
            "tools_solver": (
                _src("规划求解(&V)..."),
                _src("通过调整多个可变单元格并应用约束条件来求解最优目标值"),
            ),
            "solver": (
                _src("规划求解(&V)..."),
                _src("通过调整多个可变单元格并应用约束条件来求解最优目标值"),
            ),
            # Table (Quire)
            "table_draw": (_src("绘制表格"), _src("使用画笔自由绘制表格线网格")),
            "drawTable": (_src("绘制表格"), _src("使用画笔自由绘制表格线网格")),
            "table_insert": (
                _src("插入表格…"),
                _src("指定行数与列数快速插入规整网格"),
            ),
            "table_delete": (
                _src("删除表格"),
                _src("删除当前选中的行、列或整个表格"),
            ),
            "table_select": (
                _src("选定单元格"),
                _src("选定光标所在的行、列或单元格"),
            ),
            "table_merge": (
                _src("合并单元格"),
                _src("将选中的多个连续单元格合并为单个单元格"),
            ),
            "mergeCells": (
                _src("合并单元格"),
                _src("将选中的多个连续单元格合并为单个单元格"),
            ),
            "table_split": (
                _src("拆分单元格…"),
                _src("将单元格按行列数重新拆分为多个小单元格"),
            ),
            "splitCells": (
                _src("拆分单元格…"),
                _src("将单元格按行列数重新拆分为多个小单元格"),
            ),
            "table_properties": (
                _src("表格属性…"),
                _src("配置表格尺寸、对齐方式、文本环绕及边距"),
            ),
            # Data (Ledger)
            "data_sort_asc": (
                _src("升序排序"),
                _src("按选中列的值进行递增从小到大排序"),
            ),
            "sortAsc": (
                _src("升序排序"),
                _src("按选中列的值进行递增从小到大排序"),
            ),
            "data_sort_desc": (
                _src("降序排序"),
                _src("按选中列的值进行递减从大到小排序"),
            ),
            "sortDesc": (
                _src("降序排序"),
                _src("按选中列的值进行递减从大到小排序"),
            ),
            "data_filter": (
                _src("自动筛选"),
                _src("在表头显示下拉箭头以快速筛选行数据"),
            ),
            "data_validation": (
                _src("数据有效性…"),
                _src("限制输入范围并设置错误警报提示"),
            ),
            "clearAll": (_src("全部(&A)"), _src("清除选定单元格的内容、格式和批注")),
            "clearFormats": (_src("格式(&F)"), _src("仅清除选定单元格的格式")),
            "clearContents": (_src("内容(&C)"), _src("仅清除选定单元格的内容 (Del)")),
            "clearComments": (_src("批注(&M)"), _src("删除选定单元格中的批注")),
            "headerFooter": (
                _src("页眉和页脚(&H)..."),
                _src("设置打印时每页顶端与底端显示的文字"),
            ),
            "defineName": (
                _src("定义(&D)..."),
                _src("为选定单元格区域命名，以便在公式中引用"),
            ),
            "insertComment": (
                _src("批注(&M)"),
                _src("插入新批注") if self.app_type == "quire" else _src("为活动单元格添加批注"),
            ),
            "insertChart": (_src("图表(&H)..."), _src("启动图表向导，根据选定数据创建图表")),
            "autoFormat": (
                _src("自动套用格式(&A)..."),
                _src("为选定的数据列表套用一组预设表格格式"),
            ),
            "condFormat": (
                _src("条件格式(&D)..."),
                _src("根据单元格的值自动改变字体、底纹、色阶、数据条或图标"),
            ),
            "scenarios": (_src("方案(&E)..."), _src("创建、显示和汇总假设分析方案")),
            "protectSheet": (
                _src("保护工作表(&P)..."),
                _src("防止对锁定单元格和工作表结构进行修改"),
            ),
            "protectWorkbook": (
                _src("保护工作簿(&W)..."),
                _src("保护工作簿结构与窗口不被更改"),
            ),
            "sortDlg": (_src("排序(&S)..."), _src("按一个或多个关键字对选定区域排序")),
            "advancedFilter": (
                _src("高级筛选(&A)..."),
                _src("使用条件区域筛选列表，或将结果复制到其他位置"),
            ),
            "showAllFilter": (_src("全部显示(&S)"), _src("取消高级筛选并显示全部行")),
            "dataTable": (
                _src("模拟运算表(&T)..."),
                _src("用一个或两个输入变量计算公式的多组结果"),
            ),
            "removeDuplicates": (
                _src("删除重复项(&D)..."),
                _src("删除列表中重复的行，每组只保留第一行"),
            ),
            "textToColumns": (
                _src("分列(&E)..."),
                _src("按分隔符或固定宽度把一列文本拆分成多列"),
            ),
            "consolidate": (
                _src("合并计算(&N)..."),
                _src("汇总多个区域中的数据到一个区域"),
            ),
            "data_subtotals": (
                _src("分类汇总…"),
                _src("自动对分组行计算求和或平均值汇总"),
            ),
            "data_hide_detail": (_src("隐藏明细数据(&H)"), _src("折叠所选分组")),
            "outlineHideDetail": (_src("隐藏明细数据(&H)"), _src("折叠所选分组")),
            "data_show_detail": (_src("显示明细数据(&S)"), _src("展开所选分组")),
            "outlineShowDetail": (_src("显示明细数据(&S)"), _src("展开所选分组")),
            "data_group": (_src("组合(&G)…"), _src("将所选行或列组合为一个分组")),
            "outlineGroup": (_src("组合(&G)…"), _src("将所选行或列组合为一个分组")),
            "data_ungroup": (_src("取消组合(&U)…"), _src("取消所选行或列的分组")),
            "outlineUngroup": (_src("取消组合(&U)…"), _src("取消所选行或列的分组")),
            "data_clear_outline": (_src("清除分级显示(&C)"), _src("删除工作表上的全部分组")),
            "outlineClear": (_src("清除分级显示(&C)"), _src("删除工作表上的全部分组")),
            "data_import_html": (_src("导入网页表格(&W)…"), _src("从 HTML 文件导入表格数据")),
            "importHtml": (_src("导入网页表格(&W)…"), _src("从 HTML 文件导入表格数据")),
            "window_split": (_src("拆分(&S)"), _src("将窗口拆分为可分别滚动的两个窗格")),
            "windowSplit": (_src("拆分(&S)"), _src("将窗口拆分为可分别滚动的两个窗格")),
            "windowSplitVertical": (
                _src("左右拆分(&V)"),
                _src("将窗口拆分为左右两个可分别滚动的窗格"),
            ),
            "freezePanes": (
                _src("冻结窗格(&F)"),
                _src("滚动时保持活动单元格上方的行和左侧的列可见"),
            ),
            "freezeTopRow": (_src("冻结首行(&R)"), _src("滚动时保持第一行可见")),
            "freezeFirstCol": (_src("冻结首列(&C)"), _src("滚动时保持第一列可见")),
            "unfreezePanes": (_src("取消冻结窗格(&U)"), _src("取消冻结的行和列")),
            "data_pivottable": (
                _src("数据透视表向导…"),
                _src("从现有工作表数据创建多维交互汇总视图"),
            ),
            # Slide Show (Lectern)
            "slideshow_start": (
                _src("观看放映"),
                _src("从第 1 张幻灯片开始全屏播放 (F5)"),
            ),
            "start_slideshow": (
                _src("观看放映"),
                _src("从第 1 张幻灯片开始全屏播放 (F5)"),
            ),
            "slideshow_current": (
                _src("从当前幻灯片放映"),
                _src("从当前选中页开始全屏放映 (Shift+F5)"),
            ),
            "start_slideshow_current": (
                _src("从当前幻灯片放映"),
                _src("从当前选中页开始全屏放映 (Shift+F5)"),
            ),
            "slideshow_setup": (
                _src("设置放映方式…"),
                _src("配置放映类型、循环播放模式与换片方式"),
            ),
            "slideshow_rehearse": (
                _src("排练计时"),
                _src("演练演示文稿并记录每张幻灯片切换间隔"),
            ),
            "slideshow_transition": (
                _src("幻灯片切换…"),
                _src("配置选定幻灯片的入场转场动效与声音"),
            ),
            # Window
            "window_minimize": (_src("最小化"), _src("将窗口最小化到程序坞")),
            "window_zoom": (_src("缩放窗口"), _src("最大化或恢复窗口尺寸")),
            "window_bring_all": (
                _src("前置全部窗口"),
                _src("将应用程序所有窗口移到最前面"),
            ),
            # Help
            "help_contents": (_src("ATBOffice 帮助"), _src("打开用户帮助文档")),
            "help": (_src("ATBOffice 帮助"), _src("打开用户帮助文档")),
            "help_assistant": (
                _src("Office 伴侣助手(&O)..."),
                _src("显示或隐藏 Scout 桌面伴侣助手"),
            ),
            "check_updates": (
                _src("检查软件更新(&U)..."),
                _src("检查 ATBOffice 最新版本与更新日志"),
            ),
            "help_about": (_src("关于 ATBOffice"), _src("查看应用程序版本信息")),
            "about": (_src("关于 ATBOffice"), _src("查看应用程序版本信息")),
        }

        for key, (src_text, src_tip) in translations.items():
            if key in self.action_map:
                action = self.action_map[key]
                text, tooltip = safe_tr(src_text), safe_tr(src_tip)
                action.setText(text)
                action.setToolTip(tooltip)
                action.setStatusTip(tooltip)
                if hasattr(self, "action_registry") and self.action_registry is not None:
                    spec = self.action_registry._specs.get(key)
                    if spec is not None:
                        spec.label = src_text
                        spec.tip = src_tip


def setup_mac_menu(window: QMainWindow, app_type: str = "generic") -> MacMenuBar:
    """Configure native macOS menu bar on the given window."""
    menu_bar = MacMenuBar(window, app_type=app_type)
    window.setMenuBar(menu_bar)
    if hasattr(window, "init_command_search_box"):
        search_box = window.init_command_search_box()
        if search_box is not None:
            from PySide6.QtCore import Qt

            menu_bar.setCornerWidget(search_box, Qt.Corner.TopRightCorner)
    return menu_bar
