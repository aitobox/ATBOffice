# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Context menus of the spreadsheet grid."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QPoint,
)
from PySide6.QtGui import (
    QAction,
    QContextMenuEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import package_available

if TYPE_CHECKING:
    pass
from atboffice.modules.spreadsheet.views.grid_types import (
    HitResult,
    HitZone,
)
from atboffice.modules.spreadsheet.views.object_menu import (
    add_command,
    build_object_menu,
    window_command,
)

_DIALOGS = "atboffice.modules.spreadsheet.dialogs"
#: The Insert and Delete Cells dialogs are shared with Quire's tables.
_CELL_DIALOGS = "atboffice.modules.writer.dialogs"


class GridMenuMixin:
    """Builds the cell, header and object context menus."""

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Right-click context menu dispatcher."""
        if self._swallow_secondary_button:
            self._swallow_secondary_button = False
            event.accept()
            return

        # If in-cell editor is active and cannot commit, don't open context menu
        if self.editor_controller is not None and self.editor_controller.is_active:
            if not self.editor_controller.commit():
                event.accept()
                return

        self.open_context_menu(
            global_pos=event.globalPos(),
            pos=event.pos(),
            reason=event.reason(),
        )

    def open_context_menu(
        self,
        global_pos: QPoint | None = None,
        pos: QPoint | None = None,
        reason: QContextMenuEvent.Reason = QContextMenuEvent.Reason.Mouse,
    ) -> None:
        """Open context menu according to hit target (object, header, cell) and reason."""
        if self.is_read_only():
            menu = QMenu(self)
            self._item(menu, safe_tr("复制(&C)"), self.copy, "Ctrl+C")
            if global_pos is None:
                global_pos = self._global_pos(self.cell_rect(*self.selection.active_cell).center())
            menu.exec(global_pos)
            return
        # 1. Object menu if object selected
        if (
            self.object_layer is not None
            and getattr(self.object_layer, "selected_object", None) is not None
        ):
            menu = self._build_object_menu(self.object_layer.selected_object)
            if global_pos is None:
                global_pos = self.viewport().mapToGlobal(QPoint(100, 100))
            menu.exec(global_pos)
            return

        # 2. Keyboard trigger (Shift+F10)
        if reason == QContextMenuEvent.Reason.Keyboard or pos is None:
            ar, ac = self.selection.active_cell
            c_rect = self.cell_rect(ar, ac)
            global_pos = self._global_pos(c_rect.center())
            hit = HitResult(HitZone.CELL, row=ar, col=ac)
        else:
            hit = self.hit_test(*self.map_from_device(pos.x(), pos.y()))

        # 3. Build appropriate menu based on hit target and selection
        pr = self.selection.primary_range
        is_whole_cols = pr.min_r == 0 and pr.max_r == self.selection.max_rows - 1
        is_whole_rows = pr.min_c == 0 and pr.max_c == self.selection.max_cols - 1

        # A right-click in a cell of whole selected rows or columns opens their menu.
        if hit.zone == HitZone.COL_HEADER or (
            is_whole_cols and not is_whole_rows and hit.zone != HitZone.ROW_HEADER
        ):
            col = hit.col if hit.col is not None else pr.min_c
            menu = self._build_col_header_menu(col)
        elif hit.zone == HitZone.ROW_HEADER or is_whole_rows:
            row = hit.row if hit.row is not None else pr.min_r
            menu = self._build_row_header_menu(row)
        else:
            r = hit.row if hit.row is not None else pr.min_r
            c = hit.col if hit.col is not None else pr.min_c
            menu = self._build_cell_menu(r, c)

        if global_pos is None:
            local_p = pos if pos is not None else QPoint(0, 0)
            global_pos = self.viewport().mapToGlobal(local_p)

        menu.exec(global_pos)

    # -- parts shared by the menus --------------------------------------------------

    def _item(
        self, menu: QMenu, text: str, run: Callable[[], Any] | None, shortcut: str = ""
    ) -> QAction:
        """Add a command; without ``run`` it is greyed out."""
        action = add_command(menu, text, run)
        if shortcut:
            action.setShortcut(shortcut)
        return action

    def _dialog_item(
        self,
        menu: QMenu,
        text: str,
        run: Callable[[], Any],
        shortcut: str = "",
        package: str = _DIALOGS,
    ) -> QAction:
        """Add a command that opens a dialog of ``package``; greyed out in a build without it."""
        return self._item(menu, text, run if package_available(package) else None, shortcut)

    def _add_clipboard_items(self, menu: QMenu) -> None:
        self._item(menu, safe_tr("剪切(&T)"), self.cut, "Ctrl+X")
        self._item(menu, safe_tr("复制(&C)"), self.copy, "Ctrl+C")
        self._item(menu, safe_tr("粘贴(&P)"), self.paste, "Ctrl+V")
        self._add_paste_options(menu)
        self._dialog_item(menu, safe_tr("选择性粘贴(&S)…"), self.paste_special)
        menu.addSeparator()

    def _add_paste_options(self, menu: QMenu) -> None:
        """Paste Options: Values, Formulas, Transpose and Formatting without the dialog."""
        clip = self._internal_clipboard
        cut = bool(clip and clip.get("is_cut"))  # cut cells only move, as in Excel
        cells = self.copied_cells() is not None
        text = bool(QApplication.clipboard().text())

        def paste(**options: Any) -> Callable[[], Any]:
            return lambda: self.paste_special(options)

        options = menu.addMenu(safe_tr("粘贴选项(&V)"))
        options.setEnabled(not cut and (cells or text))
        usable = cells or text
        self._item(options, safe_tr("值(&V)"), paste(what="values") if usable else None)
        self._item(options, safe_tr("公式(&F)"), paste(what="formulas") if cells else None)
        transpose = paste(what="all", transpose=True) if usable else None
        self._item(options, safe_tr("转置(&T)"), transpose)
        self._item(options, safe_tr("格式(&R)"), paste(what="formats") if cells else None)

    def _add_sort_and_filter(self, menu: QMenu, r: int, c: int) -> None:
        sort = menu.addMenu(safe_tr("排序(&O)"))
        self._item(sort, safe_tr("升序(&S)"), window_command(self, "sortAsc"))
        self._item(sort, safe_tr("降序(&O)"), window_command(self, "sortDesc"))
        self._dialog_item(sort, safe_tr("自定义排序(&U)…"), self.open_sort_dialog)

        flt = menu.addMenu(safe_tr("筛选(&E)"))
        by_value = self.can_filter_by_cell_value(r, c)
        self._item(
            flt,
            safe_tr("按所选单元格的值筛选(&V)"),
            (lambda: self.filter_by_cell_value(r, c)) if by_value else None,
        )
        filtered = self.has_filter_criteria(r, c)
        self._item(
            flt,
            safe_tr("清除此列的筛选(&C)"),
            (lambda: self.clear_filter_at(r, c)) if filtered else None,
        )
        flt.addSeparator()
        toggle = self._item(flt, safe_tr("自动筛选(&F)"), window_command(self, "autoFilter"))
        toggle.setCheckable(True)
        toggle.setChecked(getattr(self.model, "auto_filter", None) is not None)

    def _add_insert_copied(self, menu: QMenu) -> None:
        """Insert Copied Cells, shown only while copied cells are on the clipboard (Excel)."""
        if self.can_insert_copied_cells():
            self._dialog_item(
                menu,
                safe_tr("插入复制的单元格(&B)…"),
                self.insert_copied_cells,
                package=_CELL_DIALOGS,
            )

    def _build_line_menu(
        self,
        insert: Callable[[], Any],
        delete: Callable[[], Any],
        size_items: list[tuple[str, Callable[[], Any], str]],
    ) -> QMenu:
        """The menu of whole rows or columns; ``size_items`` are their own commands."""
        menu = QMenu(self)
        self._add_clipboard_items(menu)
        self._item(menu, safe_tr("插入(&I)"), insert)
        self._add_insert_copied(menu)
        self._item(menu, safe_tr("删除(&D)"), delete)
        self._item(menu, safe_tr("清除内容(&N)"), self.clear_contents, "Del")
        menu.addSeparator()
        self._dialog_item(
            menu, safe_tr("设置单元格格式(&F)…"), lambda: self.open_format_cells_dialog(), "Ctrl+1"
        )
        for text, run, shortcut in size_items:
            self._item(menu, text, run, shortcut)
        return menu

    # -- the menus ------------------------------------------------------------------

    def _build_col_header_menu(self, col: int) -> QMenu:
        """Build Luna-styled context menu for column headers and whole-column selections."""
        return self._build_line_menu(
            self.insert_selected_cols,
            self.delete_selected_cols,
            [
                (safe_tr("列宽(&W)…"), self.set_col_width_dialog, ""),
                (safe_tr("最适合的列宽(&A)"), self.autofit_selected_cols, ""),
                (safe_tr("标准列宽(&G)…"), self.set_standard_col_width_dialog, ""),
                (safe_tr("隐藏(&H)"), self.hide_selected_cols, "Ctrl+0"),
                (safe_tr("取消隐藏(&U)"), self.unhide_selected_cols, "Ctrl+Shift+)"),
            ],
        )

    def _build_row_header_menu(self, row: int) -> QMenu:
        """Build Luna-styled context menu for row headers and whole-row selections."""
        return self._build_line_menu(
            self.insert_selected_rows,
            self.delete_selected_rows,
            [
                (safe_tr("行高(&R)…"), self.set_row_height_dialog, ""),
                (safe_tr("最适合的行高(&A)"), self.autofit_selected_rows, ""),
                (safe_tr("隐藏(&H)"), self.hide_selected_rows, "Ctrl+9"),
                (safe_tr("取消隐藏(&U)"), self.unhide_selected_rows, "Ctrl+Shift+("),
            ],
        )

    def _build_cell_menu(self, r: int, c: int) -> QMenu:
        """Build Luna-styled context menu for worksheet cells."""
        menu = QMenu(self)
        self._add_clipboard_items(menu)
        self._dialog_item(
            menu, safe_tr("插入(&I)…"), self.insert_cells_dialog, "Ctrl+Shift++", _CELL_DIALOGS
        )
        self._add_insert_copied(menu)
        self._dialog_item(
            menu, safe_tr("删除(&D)…"), self.delete_cells_dialog, "Ctrl+-", _CELL_DIALOGS
        )
        self._item(menu, safe_tr("清除内容(&N)"), self.clear_contents, "Del")
        menu.addSeparator()

        self._add_sort_and_filter(menu, r, c)
        menu.addSeparator()

        if self.model.get_comment(r, c) is not None:
            self._dialog_item(
                menu, safe_tr("编辑批注(&M)"), lambda: self.edit_comment(r, c), "Shift+F2"
            )
            self._item(menu, safe_tr("删除批注(&J)"), lambda: self.delete_comment(r, c))
            self._item(
                menu, safe_tr("显示/隐藏批注(&X)"), lambda: self.toggle_comment_visibility(r, c)
            )
        else:
            self._dialog_item(
                menu, safe_tr("插入批注(&M)"), lambda: self.insert_comment(r, c), "Shift+F2"
            )
        menu.addSeparator()

        self._dialog_item(
            menu, safe_tr("设置单元格格式(&F)…"), lambda: self.open_format_cells_dialog(), "Ctrl+1"
        )
        self._item(menu, safe_tr("从下拉列表中选择(&K)…"), self.pick_list, "Alt+Down")
        self._item(menu, safe_tr("定义名称(&A)…"), window_command(self, "defineName"))
        self._item(menu, safe_tr("添加监视(&W)"), lambda: self.add_watch(r, c))
        menu.addSeparator()

        pvt = self.pivot_table_at(r, c)
        if pvt is not None:
            self._item(menu, safe_tr("刷新数据(&R)"), lambda: self.refresh_pivot_table(pvt))
            self._item(menu, safe_tr("显示字段列表(&Y)"), lambda: self.show_pivot_field_list(pvt))
            self._item(
                menu, safe_tr("插入数据透视图(&G)…"), lambda: self.insert_pivot_chart_for(pvt)
            )
            self._item(
                menu, safe_tr("数据透视表向导(&Z)…"), lambda: self.open_pivot_wizard_for(pvt)
            )
            menu.addSeparator()

        tbl = self.table_at(r, c)
        if tbl is not None:
            list_menu = menu.addMenu(safe_tr("列表(&L)"))
            self._item(list_menu, safe_tr("汇总行(&T)"), lambda: self.toggle_total_row(tbl))
            self._item(
                list_menu, safe_tr("转换为区域(&R)"), lambda: self.convert_table_to_range(tbl)
            )
        else:
            self._item(menu, safe_tr("创建列表(&L)…"), self.create_list, "Ctrl+L")
        menu.addSeparator()

        if self._has_hyperlink(r, c):
            self._item(menu, safe_tr("编辑超链接(&H)…"), lambda: self.edit_hyperlink(r, c))
            self._item(menu, safe_tr("打开超链接(&Q)"), lambda: self.open_hyperlink(r, c))
            self._item(menu, safe_tr("删除超链接(&U)"), lambda: self.remove_hyperlink(r, c))
        else:
            self._item(menu, safe_tr("超链接(&H)…"), lambda: self.insert_hyperlink(r, c), "Ctrl+K")
        return menu

    def _build_object_menu(self, obj: Any) -> QMenu:
        """The context menu of a floating object, the same as the object layer's."""
        return build_object_menu(self.object_layer, obj, self)
