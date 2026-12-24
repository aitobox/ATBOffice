# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger menu & toolbar command bindings (Excel 2003 Edit/Insert/Format/Data/Tools).

``LedgerWindow`` owns the dialogs; this module reconciles the shared ``MacMenuBar`` IDs
with Ledger's handlers and implements the smaller commands that had no handler.
"""

from __future__ import annotations

import re
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import abs_range_name, quote_sheet
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.printing.header_footer import normalize_field_codes
from atboffice.ui.components.style_drops import DRAWING_DROPS, check_in_use, style_handlers
from atboffice.ui.shell.ledger_ribbon_tools import look_of, style_objects

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow


# Toolbar buttons that only open a drop-down menu.
CONTAINER_COMMANDS = (
    "list_menu",
    "chart_type_menu",
    "draw_menu",
    "border_line_color",
    "border_line_style",
)
# Disabled placeholder rows shown in empty undo/redo drop-downs.
PLACEHOLDER_COMMANDS = ("undo_empty", "redo_empty")


def _sections(code: str) -> dict[str, str]:
    """Split Excel header/footer codes into "L", "C", "R" sections."""
    if not re.search(r"&[LCR]", code or ""):
        return {"L": "", "C": code or "", "R": ""}
    parts = {"L": "", "C": "", "R": ""}
    for m in re.finditer(r"&([LCR])(.*?)(?=&[LCR]|$)", code, re.S):
        parts[m.group(1)] = m.group(2)
    return parts


def centre_section(code: str) -> str:
    return _sections(code)["C"]


def with_centre_section(code: str, centre: str) -> str:
    """``code`` with its centre section replaced (left/right sections kept)."""
    parts = _sections(code)
    parts["C"] = centre
    return "".join(f"&{k}{v}" for k, v in parts.items() if v)


class HeaderFooterDialog(QDialog):
    """Ledger Page Setup > Header/Footer text (centre section)."""

    def __init__(self, header: str = "", footer: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(safe_tr("页眉和页脚"))
        layout = QVBoxLayout(self)
        self.form_layout = QFormLayout()
        self.edit_header = QLineEdit(header, self)
        self.edit_footer = QLineEdit(footer, self)
        self.edit_header.setPlaceholderText(safe_tr("例如：&[页码] / &[文件]"))
        self.lbl_header = QLabel(safe_tr("页眉(&A):"), self)
        self.lbl_footer = QLabel(safe_tr("页脚(&F):"), self)
        self.form_layout.addRow(self.lbl_header, self.edit_header)
        self.form_layout.addRow(self.lbl_footer, self.edit_footer)
        layout.addLayout(self.form_layout)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        """Header and footer codes, with bracketed field names turned into ``&P`` etc."""
        return (
            normalize_field_codes(self.edit_header.text()),
            normalize_field_codes(self.edit_footer.text()),
        )

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("页眉和页脚"))
        self.edit_header.setPlaceholderText(safe_tr("例如：&[页码] / &[文件]"))
        self.lbl_header.setText(safe_tr("页眉(&A):"))
        self.lbl_footer.setText(safe_tr("页脚(&F):"))


class LedgerCommands:
    """Implements and binds Ledger commands that the menu/toolbars expose."""

    def __init__(self, window: LedgerWindow) -> None:
        self.w = window

    # ---------------------------------------------------------------- helpers
    @property
    def view(self) -> Any:
        return self.w.spreadsheet_view

    @property
    def sheet(self) -> Any:
        return self.view.model

    @property
    def grid(self) -> Any:
        return getattr(self.view, "grid", None)

    def _range(self) -> tuple[int, int, int, int]:
        return self.w._get_selected_cell_range()

    def _cells_in(self, rect: tuple[int, int, int, int]) -> list[tuple[int, int]]:
        r1, c1, r2, c2 = rect
        return [k for k in self.sheet.cells if r1 <= k[0] <= r2 and c1 <= k[1] <= c2]

    # ---------------------------------------------------------------- Edit > Clear
    def clear_all(self) -> None:
        rect = self._range()

        def mutate() -> None:
            for key in self._cells_in(rect):
                self.sheet.cells.pop(key, None)
            for key in [k for k in self.sheet.comments if self._inside(k, rect)]:
                self.sheet.comments.pop(key, None)
            self._drop_links_and_merges(rect)
            self.sheet.dirty = True

        self.w.run_cell_edit(mutate, "clear_all")

    def _drop_links_and_merges(self, rect: tuple[int, int, int, int]) -> None:
        """Clear All / Clear Formats: hyperlinks and merges inside the range go too."""
        from atboffice.modules.spreadsheet.calc.references import parse_cell

        def link_cell(link: Any) -> tuple[int, int] | None:
            if not isinstance(link, dict):
                return None
            if link.get("r") is not None and link.get("c") is not None:
                return int(link["r"]), int(link["c"])
            ref = parse_cell(str(link.get("ref") or "").split(":")[0].replace("$", ""))
            return (ref["r"], ref["c"]) if ref else None

        self.sheet.links = [
            lk
            for lk in getattr(self.sheet, "links", [])
            if (pos := link_cell(lk)) is None or not self._inside(pos, rect)
        ]
        r1, c1, r2, c2 = rect
        self.sheet.merges = [
            m for m in self.sheet.merges if m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2
        ]

    def clear_formats(self) -> None:
        rect = self._range()

        def mutate() -> None:
            for key in self._cells_in(rect):
                old = self.sheet.cells[key]
                value = old.value
                if old.rich_runs and value in (None, ""):
                    value = "".join(run.text for run in old.rich_runs)  # rich text -> plain
                self.sheet.cells[key] = CellData(
                    value=value,
                    formula=old.formula,
                    cached_value=old.cached_value,
                    spill_origin=old.spill_origin,
                    quote_prefix=old.quote_prefix,
                )
            r1, c1, r2, c2 = rect
            self.sheet.merges = [
                m for m in self.sheet.merges if m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2
            ]
            self.sheet.dirty = True

        self.w.run_cell_edit(mutate, "clear_formats")

    def clear_contents(self) -> None:
        if self.grid is not None and hasattr(self.grid, "clear_contents"):
            self.grid.clear_contents()
            self.w.set_modified(True)

    def clear_comments(self) -> None:
        rect = self._range()

        def mutate() -> bool:
            keys = [k for k in self.sheet.comments if self._inside(k, rect)]
            for key in keys:
                self.sheet.comments.pop(key, None)
            return bool(keys)

        self.w.run_cell_edit(mutate, "clear_comments")

    @staticmethod
    def _inside(key: tuple[int, int], rect: tuple[int, int, int, int]) -> bool:
        return rect[0] <= key[0] <= rect[2] and rect[1] <= key[1] <= rect[3]

    def select_all(self) -> None:
        if self.grid is not None:
            self.grid.selection.select_all()
            self.grid.viewport().update()

    # ---------------------------------------------------------------- Insert
    def toggle_page_break(self) -> None:
        """Insert > Page Break above the active row (or remove an existing one)."""
        r, _c = self.view.selection.active_cell
        if r == 0:
            return
        sheet = self.sheet

        def mutate(_wb: object) -> None:
            breaks = sheet.view_state.row_breaks
            if r in breaks:
                breaks.remove(r)
            else:
                breaks.append(r)
                breaks.sort()
            sheet.dirty = True

        self.grid.structural_edit("page_break", mutate, cells=False)
        self.w._refresh_after_cell_edit()
        self.w.set_modified(True)

    def insert_symbol(self) -> None:
        from atboffice.modules.writer.dialogs.reference_dialogs import SymbolDialog

        dlg = SymbolDialog(parent=self.w)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        char = dlg.get_selected_character()
        if not char:
            return
        r, c = self.view.selection.active_cell

        def mutate() -> None:
            cell = self.sheet.ensure_cell(r, c)
            current = cell.value if isinstance(cell.value, str) and not cell.formula else ""
            cell.formula = None
            cell.value = f"{current}{char}"
            self.sheet.dirty = True

        self.w.run_cell_edit(mutate, "insert_symbol")

    def define_name(self, name: str | None = None) -> bool:
        """Insert > Name > Define: name the selection; without a name, open the dialog."""
        from atboffice.modules.spreadsheet.models import defined_names

        if name is None:
            from atboffice.modules.spreadsheet.dialogs.name_manager_dialog import (
                run_name_manager,
            )

            return run_name_manager(self.view, self.w)
        name = name.strip()
        if not defined_names.is_valid_name(name):
            QMessageBox.warning(
                self.w, safe_tr("定义名称"), safe_tr("输入的名称无效：{0}").format(name)
            )
            return False
        rect = self._range()
        ref = abs_range_name({"r1": rect[0], "c1": rect[1], "r2": rect[2], "c2": rect[3]})
        target = f"{quote_sheet(self.sheet.name)}!{ref}"
        return bool(
            self.grid.structural_edit(
                "define_name",
                lambda wb: defined_names.set_name(wb, name, target),
            )
        )

    # ---------------------------------------------------------------- View
    def header_footer(self) -> None:
        """View > Header and Footer: the centre sections of the sheet's page setup."""
        from atboffice.modules.spreadsheet.printing.setup import (
            get_print_setup,
            set_print_setup,
        )

        setup = get_print_setup(self.sheet)
        dlg = HeaderFooterDialog(centre_section(setup.header), centre_section(setup.footer), self.w)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        header, footer = dlg.values()
        setup.header = with_centre_section(setup.header, header)
        setup.footer = with_centre_section(setup.footer, footer)
        sheet = self.sheet
        self.grid.structural_edit(
            "header_footer", lambda _wb: set_print_setup(sheet, setup), cells=False
        )
        self.w.set_modified(True)

    def zoom_to_selection(self) -> None:
        """Zoom combo "选定区域": fit the selected range into the visible grid."""
        grid = self.grid
        if grid is None:
            return
        r1, c1, r2, c2 = self._range()
        geom = self.sheet.geometry
        width = sum(geom.col_size(c) for c in range(c1, c2 + 1)) or 1
        height = sum(geom.row_size(r) for r in range(r1, r2 + 1)) or 1
        avail_w = max(1, grid.viewport().width() - getattr(grid, "row_header_width", 0))
        avail_h = max(1, grid.viewport().height() - getattr(grid, "col_header_height", 0))
        zoom = min(avail_w / width, avail_h / height, 4.0)
        grid.set_zoom(max(0.1, zoom))
        layer = getattr(self.view, "object_layer", None)
        if layer is not None and hasattr(layer, "set_zoom"):
            layer.set_zoom(grid.zoom)

    # ---------------------------------------------------------------- Format
    def auto_format(self, preset: str | None = None) -> None:
        from atboffice.modules.spreadsheet.tools.autoformat import apply_autoformat, preset_names

        names = preset_names()
        if preset is None:
            labels = [label for _, label in names]
            label, ok = QInputDialog.getItem(
                self.w, safe_tr("自动套用格式"), safe_tr("格式(&F):"), labels, 0, False
            )
            if not ok:
                return
            preset = next(pid for pid, lab in names if lab == label)
        rect = self.w._selection_or_region()
        self.w.run_cell_edit(lambda: apply_autoformat(self.sheet, rect, preset), "autoformat")

    def conditional_format(self) -> None:
        import copy as _copy

        from atboffice.modules.spreadsheet.dialogs.conditional_format_dialog import (
            ConditionalFormatDialog,
        )

        sheet = self.sheet
        rect = self._range()
        sqref = abs_range_name({"r1": rect[0], "c1": rect[1], "r2": rect[2], "c2": rect[3]})
        sqref = sqref.replace("$", "")

        # The rule that covers the selection (or any part of it) is edited, not duplicated.
        def overlaps(rg: tuple[int, int, int, int]) -> bool:
            return not (rg[2] < rect[0] or rg[0] > rect[2] or rg[3] < rect[1] or rg[1] > rect[3])

        existing = next(
            (cf for cf in sheet.conditional_formats if list(cf.ranges) == [rect]),
            next(
                (cf for cf in sheet.conditional_formats if any(overlaps(rg) for rg in cf.ranges)),
                None,
            ),
        )
        if existing is not None and list(existing.ranges) != [rect]:
            sqref = existing.sqref or sqref
        dlg = ConditionalFormatDialog(
            existing_cf=existing, sqref=sqref, ranges=[rect], parent=self.w
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        before_cfs = _copy.deepcopy(list(sheet.conditional_formats))
        before_cf_dirty = sheet.extra.get("cf_dirty")
        new_cf = dlg.get_conditional_format()
        if existing is not None:
            idx = sheet.conditional_formats.index(existing)
            if new_cf.rules:
                sheet.conditional_formats[idx] = new_cf
            else:  # every condition deleted: the format goes
                del sheet.conditional_formats[idx]
        elif new_cf.rules:
            sheet.add_conditional_format(new_cf)
        sheet.extra["cf_dirty"] = True
        sheet.dirty = True
        after_cfs = _copy.deepcopy(list(sheet.conditional_formats))

        svc = self.w.undo_service() if hasattr(self.w, "undo_service") else None
        if svc is not None and svc.is_recording:
            grid = self.grid

            def _restore(snapshot: list[Any], cf_dirty_val: Any) -> None:
                if hasattr(grid, "_activate_sheet"):
                    grid._activate_sheet(sheet)
                sheet.conditional_formats = _copy.deepcopy(snapshot)
                if cf_dirty_val is None:
                    sheet.extra.pop("cf_dirty", None)
                else:
                    sheet.extra["cf_dirty"] = cf_dirty_val
                sheet.dirty = True
                self.w._refresh_after_cell_edit()
                self.w.set_modified(True)

            svc.record(
                safe_tr("条件格式"),
                lambda s=before_cfs, d=before_cf_dirty: _restore(s, d),
                lambda s=after_cfs: _restore(s, True),
            )

        self.w._refresh_after_cell_edit()
        self.w.set_modified(True)

    # ---------------------------------------------------------------- Drawing
    def group(self) -> bool:
        """Draw > Group: the selected shapes become one group shape (issue 606, L20)."""
        from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry
        from atboffice.modules.spreadsheet.views.object_layer import (
            AnchorType,
            FloatingObject,
            object_to_rect,
        )

        layer = getattr(self.view, "object_layer", None)
        objs = list(layer.selected_objects) if layer is not None else []
        if len(objs) < 2:
            QMessageBox.information(self.w, safe_tr("组合"), safe_tr("请至少选择两个图形。"))
            return False
        geom = self.sheet.geometry if self.sheet is not None else SheetGeometry()
        rects = [
            object_to_rect(
                obj=o,
                geometry=geom,
                scroll_x=0,
                scroll_y=0,
                row_header_width=0,
                col_header_height=0,
                freeze_rows=0,
                freeze_cols=0,
            )
            for o in objs
        ]
        frame = rects[0]
        for rect in rects[1:]:
            frame = frame.united(rect)
        fw, fh = max(1, frame.width()), max(1, frame.height())
        before = self.grid.capture_structure(cells=False)
        drawings = self.sheet.drawings
        children = []
        for obj, rect in zip(objs, rects, strict=True):
            child = obj.clone()
            child.group_frac = (
                (rect.x() - frame.x()) / fw,
                (rect.y() - frame.y()) / fh,
                rect.width() / fw,
                rect.height() / fh,
            )
            children.append(child)
            layer.remove_object(obj)
        group = FloatingObject(
            id=max((o.id for o in drawings), default=0) + 1,
            name=safe_tr("组合 {0}").format(len(drawings) + 1),
            kind="group",
            fill_type="none",
            anchor_type=AnchorType.ABSOLUTE,
            abs_rect=(frame.x(), frame.y(), frame.width(), frame.height()),
            z_index=max(o.z_index for o in objs),
            children=children,
        )
        group.anchor_resolved = True
        drawings.append(group)
        self.grid.commit_structure("group", before)
        layer.select_object(group)
        layer.update()
        self.w.set_modified(True)
        return True

    def ungroup(self) -> bool:
        """Split the selected group shape into independent, absolutely placed shapes."""
        from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry
        from atboffice.modules.spreadsheet.views.object_layer import AnchorType, object_to_rect
        from atboffice.modules.spreadsheet.views.object_painting import child_rect

        layer = getattr(self.view, "object_layer", None)
        obj = getattr(layer, "selected_object", None) if layer else None
        if obj is None or not obj.children:
            QMessageBox.information(self.w, safe_tr("取消组合"), safe_tr("请先选择一个组合图形。"))
            return False
        geom = self.sheet.geometry if self.sheet is not None else SheetGeometry()
        frame = object_to_rect(
            obj=obj,
            geometry=geom,
            scroll_x=0,
            scroll_y=0,
            row_header_width=0,
            col_header_height=0,
            freeze_rows=0,
            freeze_cols=0,
        )
        before = self.grid.capture_structure(cells=False)
        drawings = self.sheet.drawings
        idx = drawings.index(obj) if obj in drawings else len(drawings)
        pieces = []
        for child in obj.children:
            rect = child_rect(frame, child.group_frac)
            piece = child.clone()
            piece.group_frac = None
            piece.anchor_type = AnchorType.ABSOLUTE
            piece.abs_rect = (rect.x(), rect.y(), rect.width(), rect.height())
            piece.anchor_resolved = True
            piece.z_index = obj.z_index
            pieces.append(piece)
        layer.remove_object(obj)
        for offset, piece in enumerate(pieces):
            piece.id = max((o.id for o in drawings), default=0) + 1
            drawings.insert(min(idx + offset, len(drawings)), piece)
        self.grid.commit_structure("ungroup", before)
        layer.select_object(pieces[0] if pieces else None)
        layer.update()
        self.w.set_modified(True)
        return True

    # ---------------------------------------------------------------- Tools
    def check_spelling(self) -> None:
        from atboffice.modules.spreadsheet.dialogs.sheet_spelling_dialog import (
            SheetSpellingDialog,
        )
        from atboffice.modules.spreadsheet.tools.sheet_spelling import (
            SheetSpellChecker,
            text_cells,
        )
        from atboffice.modules.writer.spell import SpellEngine

        rect = self._range()
        scope = rect if (rect[0], rect[1]) != (rect[2], rect[3]) else None
        checker = SheetSpellChecker(
            self.sheet, text_cells(self.sheet, scope), SpellEngine.get_instance()
        )
        dlg = SheetSpellingDialog(checker, parent=self.w)
        if not dlg.start():
            done = (
                safe_tr("已完成对选定区域的拼写检查。")
                if scope is not None
                else safe_tr("已完成对整个工作表的拼写检查。")
            )
            QMessageBox.information(self.w, safe_tr("拼写检查"), done)
            return
        self.w._exec_cell_dialog(dlg, "spelling")

    # ---------------------------------------------------------------- outline / split
    def _outline_axis_and_span(self) -> tuple[str, int, int]:
        """Whole columns selected -> columns; otherwise the selected rows."""
        r1, c1, r2, c2 = self._range()
        geo = self.sheet.geometry
        if r1 == 0 and r2 >= geo.max_rows - 1 and not (c1 == 0 and c2 >= geo.max_cols - 1):
            return "col", c1, c2
        return "row", r1, r2

    def outline_group(self) -> None:
        from atboffice.modules.spreadsheet.models import outline

        axis, a, b = self._outline_axis_and_span()
        before = self.grid.capture_structure(cells=False)
        if not outline.group(self.sheet, axis, a, b):
            QMessageBox.information(self.w, safe_tr("组合"), safe_tr("分组最多只能有 7 级。"))
            return
        self.grid.outline_changed()
        self.grid.commit_structure("outline_group", before)

    def outline_ungroup(self) -> None:
        from atboffice.modules.spreadsheet.models import outline

        axis, a, b = self._outline_axis_and_span()
        before = self.grid.capture_structure(cells=False)
        if outline.ungroup(self.sheet, axis, a, b):
            self.grid.outline_changed()
            self.grid.commit_structure("outline_ungroup", before)

    def outline_detail(self, show: bool) -> None:
        from atboffice.modules.spreadsheet.models import outline

        axis, a, _b = self._outline_axis_and_span()
        grp = outline.group_at(self.sheet, axis, a)
        if grp is None:
            QMessageBox.information(
                self.w, safe_tr("分级显示"), safe_tr("所选区域不在任何分组中。")
            )
            return
        outline.set_collapsed(self.sheet, axis, grp, not show)
        self.grid.outline_changed()

    def outline_clear(self) -> None:
        from atboffice.modules.spreadsheet.models import outline

        before = self.grid.capture_structure(cells=False)
        outline.clear(self.sheet, "row")
        outline.clear(self.sheet, "col")
        self.grid.outline_changed()
        self.grid.commit_structure("outline_clear", before)

    def import_html(self, path: str | None = None) -> bool:
        """Data > Import web table: the first table of an HTML file at the active cell."""
        from PySide6.QtWidgets import QFileDialog

        from atboffice.modules.spreadsheet.io.html_io import import_table, read_html_file

        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self.w, safe_tr("导入网页表格"), "", safe_tr("网页 (*.html *.htm);;所有文件 (*.*)")
            )
            if not path:
                return False
        try:
            tables = read_html_file(path)
        except OSError as exc:
            QMessageBox.warning(self.w, safe_tr("导入网页表格"), str(exc))
            return False
        if not tables:
            QMessageBox.information(self.w, safe_tr("导入网页表格"), safe_tr("该网页中没有表格。"))
            return False
        at = self.view.selection.active_cell

        def mutate() -> None:
            import_table(self.sheet, tables[0], at)

        self.w.run_cell_edit(mutate, "paste")
        return True

    def freeze(self, rows: int, cols: int) -> None:
        """Window > Freeze Panes family: rows/columns above/left stay in view."""
        grid = self.grid
        if grid is None or (grid.freeze_rows, grid.freeze_cols) == (rows, cols):
            return
        sheet = self.sheet

        def mutate(_wb: object) -> None:
            grid.set_freeze_panes(rows, cols)
            sheet.dirty = True

        grid.structural_edit("freeze_panes", mutate, cells=False)
        self.w.set_modified(True)

    def freeze_panes(self) -> None:
        """Freeze above and left of the active cell (Excel 2003 toggles it off again)."""
        grid = self.grid
        if grid is not None and (grid.freeze_rows or grid.freeze_cols):
            self.freeze(0, 0)
            return
        r, c = self.view.selection.active_cell
        if grid is not None and (r, c) == self._top_left_visible(grid):
            # Excel: at the top-left visible cell (A1) the panes freeze mid-window.
            r, c = self._window_middle(grid)
        self.freeze(r, c)

    @staticmethod
    def _top_left_visible(grid: Any) -> tuple[int, int]:
        gm = grid.geometry_mapper
        return (
            gm.find_row_at(grid.verticalScrollBar().value()),
            gm.find_col_at(grid.horizontalScrollBar().value()),
        )

    @staticmethod
    def _window_middle(grid: Any) -> tuple[int, int]:
        gm = grid.geometry_mapper
        view_w, view_h = grid._view_size()
        y = grid.verticalScrollBar().value() + max(1, view_h - grid.col_header_height) // 2
        x = grid.horizontalScrollBar().value() + max(1, view_w - grid.row_header_width) // 2
        return max(1, gm.find_row_at(y)), max(1, gm.find_col_at(x))

    def toggle_split(self, side_by_side: bool = False) -> None:
        """Window > Split (panes stacked) or Split Side by Side (issue 599)."""
        orientation = Qt.Orientation.Horizontal if side_by_side else Qt.Orientation.Vertical
        split = self.w.spreadsheet_view.toggle_split(orientation)
        for aid in ("windowSplit", "windowSplitVertical"):
            act = self.w.action_registry.get_action(aid)
            if act is not None:
                act.setCheckable(True)
                act.setChecked(split and (aid == "windowSplitVertical") == side_by_side)

    # ---------------------------------------------------------------- binding
    def bind(self) -> None:
        reg = self.w.action_registry
        w = self.w
        handlers: dict[str, Any] = {
            # MacMenuBar IDs that differ from Ledger's toolbar IDs
            "data_filter": w.toggle_auto_filter,
            "data_validation": w.data_validation,
            "insert_page_break": self.toggle_page_break,
            "insert_symbol": self.insert_symbol,
            "insert_shape": w.choose_shape,
            "format_font": lambda: self.grid.open_format_cells_dialog(2),
            "format_borders": lambda: self.grid.open_format_cells_dialog(3),
            "selectAll": self.select_all,
            "sortDlg": lambda: self.grid.open_sort_dialog(),
            # Ledger-only menu items
            "clearAll": self.clear_all,
            "clearFormats": self.clear_formats,
            "clearContents": self.clear_contents,
            "clearComments": self.clear_comments,
            "defineName": lambda: self.define_name(),
            "headerFooter": self.header_footer,
            "autoFormat": lambda: self.auto_format(),
            "condFormat": self.conditional_format,
            "showAllFilter": w.show_all_filtered_rows,
            "insertChart": w.open_chart_wizard,
            "spelling": self.check_spelling,
            "pageSetup": w.open_page_setup,
            "outlineGroup": self.outline_group,
            "outlineUngroup": self.outline_ungroup,
            "outlineHideDetail": lambda: self.outline_detail(False),
            "outlineShowDetail": lambda: self.outline_detail(True),
            "outlineClear": self.outline_clear,
            "importHtml": self.import_html,
            "windowSplit": self.toggle_split,
            "windowSplitVertical": lambda: self.toggle_split(side_by_side=True),
            "freezePanes": self.freeze_panes,
            "freezeTopRow": lambda: self.freeze(1, 0),
            "freezeFirstCol": lambda: self.freeze(0, 1),
            "unfreezePanes": lambda: self.freeze(0, 0),
            # Toolbar buttons
            "draw_ungroup": self.ungroup,
            "draw_group": self.group,
        }
        look, apply = partial(look_of, w), partial(style_objects, w)
        handlers |= style_handlers(DRAWING_DROPS, look, apply, w.show_status_message)
        check_in_use(w.toolbars["drawing"], reg, DRAWING_DROPS, look)
        for aid, handler in handlers.items():
            reg.set_handler(aid, handler)
        for aid in CONTAINER_COMMANDS:
            reg.register_whitelist_action(aid, kind="setMenu", reason="drop-down menu button")
        for aid in PLACEHOLDER_COMMANDS:
            reg.register_whitelist_action(aid, kind="abstract", reason="empty-history placeholder")
            reg.set_enabled(aid, False)


def bind_ledger_commands(window: LedgerWindow) -> LedgerCommands:
    commands = LedgerCommands(window)
    commands.bind()
    return commands
