# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Writer canvas editing commands: formatting, styles, tables, revisions, outline."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from PySide6.QtGui import QColor

from atboffice.core.i18n import safe_tr
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.preset_geometries import OPEN_GEOMETRIES
from atboffice.drawing.shape_gallery import ARROW_HEAD, new_shape_name
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.layout.table_autofit import columns_follow_text
from atboffice.modules.writer.models.asian_layout import format_item
from atboffice.modules.writer.models.document import (
    Paragraph,
    Story,
    TextItem,
    all_stories,
    ilen,
    info,
    normalize,
    paras_between,
    plen,
    ptext,
    reindex,
    split_at,
)
from atboffice.modules.writer.models.drawing import (
    DrawingObject,
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    IndentProperties,
    NumberingRef,
    ParagraphProperties,
    RunProperties,
    ShadingProperties,
    SpacingProperties,
)
from atboffice.modules.writer.models.revision import (
    accept_all_revisions,
    accept_revision,
    insert_comment,
    reject_all_revisions,
    reject_revision,
    toggle_tracking,
)
from atboffice.modules.writer.models.styles import resolve_p_props_readonly
from atboffice.modules.writer.models.table import (
    cell_at,
    create_simple_table,
    delete_cols,
    delete_rows,
    fit_skipped_widths,
    insert_cols,
    insert_rows,
    insert_table_at,
    merge_cells,
    place_table,
    set_column_widths,
    split_cells,
    table_map,
)
from atboffice.modules.writer.views import table_handles
from atboffice.modules.writer.views.canvas_common import (
    _undoable,
    _undoable_document,
)
from atboffice.modules.writer.views.caret_controller import (
    DocPos,
    Selection,
)


def _clear(r_pr: RunProperties) -> None:
    """Take every setting off ``r_pr`` in place."""
    for name, value in vars(RunProperties()).items():
        setattr(r_pr, name, value)


class CanvasEditingMixin:
    """Paragraph and character formatting, styles, table commands, revisions and outline moves."""

    def _get_selected_paragraphs(self) -> list[Paragraph]:
        """Return all paragraphs covered by the current selection."""
        if self.controller.selection.is_collapsed:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            return [p] if p is not None else []
        a, b = self.controller.selection.ordered_range(self.doc)
        pa = self.controller._paragraph_by_id(a.para_id)
        pb = self.controller._paragraph_by_id(b.para_id)
        if pa is not None and pb is not None:
            return paras_between(self.doc, pa, pb)
        return [pa] if pa is not None else []

    @_undoable("设置格式")
    def set_paragraph_alignment(self, jc: str) -> None:
        """Set paragraph alignment (left, center, right, both/justify)."""
        for p in self._get_selected_paragraphs():
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            if not p.p_pr.jc_explicit or resolve_p_props_readonly(self.doc, p).jc != jc:
                p.p_pr.align(jc)
        self._on_formatting_applied()

    @_undoable("段落缩进")
    def change_indent(self, delta_pt: float) -> None:
        """Increase or decrease left indent for selected paragraphs."""
        for p in self._get_selected_paragraphs():
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            if p.p_pr.ind is None:
                p.p_pr.ind = IndentProperties()
            p.p_pr.ind.left = max(0.0, (p.p_pr.ind.left or 0.0) + delta_pt)
        self._on_formatting_applied()

    @_undoable("设置格式")
    def set_line_spacing(self, line: float, line_rule: str = "auto") -> None:
        """Set line spacing multiplier (e.g. 1.0, 1.5, 2.0)."""
        for p in self._get_selected_paragraphs():
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            if p.p_pr.sp is None:
                p.p_pr.sp = SpacingProperties()
            p.p_pr.sp.line = line
            p.p_pr.sp.line_rule = line_rule
        self._on_formatting_applied()

    @_undoable("项目符号和编号")
    def toggle_list_style(self, kind: str) -> None:
        """Toggle bullet or numbering list on selected paragraphs."""
        paras = self._get_selected_paragraphs()
        if not paras:
            return
        from atboffice.modules.writer.views.doc_actions import _add_numbering, list_kind

        first = paras[0]
        is_same = list_kind(self.doc, first.p_pr.num if first.p_pr else None) == kind
        num_target = None if is_same else self._list_id_for(first, kind)
        if num_target is None and not is_same:
            levels = [("bullet", "•", "")] if kind == "bullet" else [("decimal", "%1.", "")]
            num_target = _add_numbering(self.doc, levels)

        for p in paras:
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            if is_same:
                p.p_pr.num = None
            else:
                p.p_pr.num = NumberingRef(id=num_target, lvl=0)
        self._on_formatting_applied()

    def _list_id_for(self, first: Paragraph, kind: str) -> str | None:
        """The list of ``kind`` directly above ``first`` (Word continues it), else None."""
        from atboffice.modules.writer.views.doc_actions import list_kind

        prev = None
        for p in self.doc.all_paras():
            if p is first:
                break
            prev = p
        num = prev.p_pr.num if prev is not None and prev.p_pr else None
        if num is not None and list_kind(self.doc, num) == kind:
            return str(num.id)
        return None

    def format_range(self, fn: Callable[[RunProperties], None]) -> None:
        """Apply a formatting function to all runs in the current selection (one undo step).

        With Track Changes on, each run records its previous formatting (``w:rPrChange``).
        """
        if self.controller.tracking():
            stamp = self.controller.revision_stamp()
            apply = fn

            def fn(r: RunProperties) -> None:
                if r.chg is None:
                    old = {
                        k: copy.deepcopy(v)
                        for k, v in vars(r).items()
                        if k not in ("ins", "del_rev", "chg")
                    }
                    r.chg = copy.deepcopy(stamp)
                    r.chg.old = old
                apply(r)

        if self.refuses_edit():
            return
        with self.controller.edit_scope("设置格式"):
            self._format_range(fn)

    def _active_run_props(self) -> RunProperties | None:
        """Return effective RunProperties at caret (pending -> run at caret -> para)."""
        pending = getattr(self.controller, "pending_r_pr", None)
        if pending is not None:
            return pending
        start, _ = self.controller.selection.ordered_range(self.doc)
        pos = self.controller.pos if self.controller.selection.is_collapsed else start
        p = self.controller._paragraph_by_id(pos.para_id)
        if p is None:
            return None
        cur = 0
        for it in p.runs:
            n = len(getattr(it, "text", "")) if getattr(it, "t", "") == "text" else 1
            if cur <= pos.offset <= cur + n and getattr(it, "t", "") == "text":
                return it.r_pr or p.r_pr
            cur += n
        return p.r_pr

    def _format_range(self, fn: Callable[[RunProperties], None]) -> None:
        if self.controller.selection.is_collapsed:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            if p is not None:
                off = self.controller.pos.offset
                txt = ptext(p)

                # Word behavior: when caret is strictly inside a Latin/digit word, format that word
                def _is_ascii_word(ch: str) -> bool:
                    return ch.isascii() and (ch.isalnum() or ch == "_")

                if 0 < off < len(txt) and _is_ascii_word(txt[off - 1]) and _is_ascii_word(txt[off]):
                    s = off
                    while s > 0 and _is_ascii_word(txt[s - 1]):
                        s -= 1
                    e = off
                    while e < len(txt) and _is_ascii_word(txt[e]):
                        e += 1
                    if s < e:
                        i0 = split_at(p, s)
                        i1 = split_at(p, e)
                        for i in range(i0, i1):
                            it = p.runs[i]
                            if getattr(it, "t", "") == "text":
                                if it.r_pr is None:
                                    it.r_pr = RunProperties()
                                fn(it.r_pr)
                            else:
                                format_item(it, fn)
                        normalize(p)
                elif plen(p) == 0:
                    if p.r_pr is None:
                        p.r_pr = RunProperties()
                    fn(p.r_pr)
                    self.controller.pending_r_pr = copy.deepcopy(p.r_pr)
                else:
                    base = self._active_run_props()
                    pending = copy.deepcopy(base) if base is not None else RunProperties()
                    fn(pending)
                    self.controller.pending_r_pr = pending
                    self.controller.caret_changed.emit()
                    return
        else:
            self.controller.pending_r_pr = None
            a, b = self.controller.selection.ordered_range(self.doc)
            pa = self.controller._paragraph_by_id(a.para_id)
            pb = self.controller._paragraph_by_id(b.para_id)
            if pa is not None and pb is not None:
                paras = paras_between(self.doc, pa, pb)
                for p in paras:
                    s = a.offset if p == pa else 0
                    e = b.offset if p == pb else plen(p)
                    if s < e:
                        i0 = split_at(p, s)
                        i1 = split_at(p, e)
                        for i in range(i0, i1):
                            it = p.runs[i]
                            if getattr(it, "t", "") == "text":
                                if it.r_pr is None:
                                    it.r_pr = RunProperties()
                                fn(it.r_pr)
                            else:
                                format_item(it, fn)
                        normalize(p)
        self._on_formatting_applied()

    def toggle_character_format(self, attr: str) -> None:
        """Toggle a boolean or choice character formatting attribute."""
        curr_val = False
        r_pr = self._active_run_props()
        if r_pr is not None:
            if attr == "bold":
                curr_val = bool(r_pr.b)
            elif attr == "italic":
                curr_val = bool(r_pr.i)
            elif attr == "underline":
                curr_val = bool(r_pr.u and r_pr.u != "none")
            elif attr == "strike":
                curr_val = bool(r_pr.strike)
            elif attr == "superscript":
                curr_val = bool(r_pr.vert == "superscript")
            elif attr == "subscript":
                curr_val = bool(r_pr.vert == "subscript")
            elif attr == "border":
                curr_val = r_pr.bdr is not None and r_pr.bdr.val not in ("none", "nil")
            elif attr == "shading":
                curr_val = r_pr.shd is not None and r_pr.shd.effective_fill() is not None

        def _apply(r: RunProperties) -> None:
            if attr == "bold":
                r.b = not curr_val
                r.b_off = curr_val
            elif attr == "italic":
                r.i = not curr_val
                r.i_off = curr_val
            elif attr == "underline":
                r.u = "none" if curr_val else "single"
            elif attr == "strike":
                r.strike = not curr_val
                r.strike_off = curr_val
            elif attr == "superscript":
                r.vert = "baseline" if curr_val else "superscript"
            elif attr == "subscript":
                r.vert = "baseline" if curr_val else "subscript"
            elif attr == "border":
                # Home > Font > Character Border: Word's single 1/2 pt automatic box.
                r.bdr = None if curr_val else BorderProperties(val="single", sz=0.5)
            elif attr == "shading":
                # Home > Font > Character Shading: Word's 15% grey pattern.
                r.shd = None if curr_val else ShadingProperties(val="pct15", fill="FFFFFF")

        self.format_range(_apply)

    def set_font_family(self, name: str) -> None:
        """Set font family for selection."""

        def apply(r_pr: RunProperties) -> None:
            r_pr.font = name
            r_pr.font_explicit = True  # also when it is the default face

        self.format_range(apply)

    def set_font_size(self, size_pt: float) -> None:
        """Set font size in points for selection."""
        self.format_range(lambda r: setattr(r, "sz", size_pt))

    def set_font_color(self, color: str) -> None:
        """Set font color (hex string or 'auto') for selection."""
        self.format_range(lambda r: setattr(r, "color", color))

    @_undoable("插入公式")
    def insert_equation(self, nodes: list[Any]) -> Any | None:
        """Insert > Equation: an OMML equation at the caret (#522)."""
        from atboffice.modules.writer.models.omml import OfficeMathItem

        if not nodes:
            return None
        ctl = self.controller
        if not ctl.selection.is_collapsed:
            ctl.delete_selection()
        p = ctl._paragraph_by_id(ctl.pos.para_id)
        if p is None:
            return None
        item = OfficeMathItem(nodes=list(nodes))
        ctl._insert_run_item_at(p, ctl.pos.offset, item)
        ctl.pos = DocPos(p.id, ctl.pos.offset + 1)
        ctl.selection = Selection(ctl.pos, ctl.pos)
        ctl.repaginate_and_refresh()
        return item

    def edit_equation(self, item: Any, nodes: list[Any]) -> bool:
        """Replace an equation's content (double-click to edit) as one undo step."""
        if not nodes:
            return False

        def apply() -> bool:
            item.nodes = list(nodes)
            item.raw_xml = None  # saved from the edited nodes from now on
            item.layout_box = None
            return True

        return bool(self.run_undoable(apply, safe_tr("编辑公式")))

    def equation_at(self, pos: DocPos) -> Any | None:
        """The equation at (or just before) ``pos``, else None."""
        from atboffice.modules.writer.models.omml import OfficeMathItem

        p = self.controller._paragraph_by_id(pos.para_id)
        if p is None:
            return None
        cur = 0
        for it in p.runs:
            n = ilen(it)
            if isinstance(it, OfficeMathItem) and cur <= pos.offset <= cur + n:
                return it
            cur += n
        return None

    def update_fields(self, all_fields: bool = False) -> int:
        """F9: update the fields in the selection (or every field) as one undo step."""
        from atboffice.modules.writer.views import doc_actions

        count = [0]

        def run() -> bool:
            count[0] = doc_actions.update_fields(self, all_fields)
            return count[0] > 0

        self.run_undoable(run, safe_tr("更新域"))
        return count[0]

    def set_highlight_color(self, color: str | None) -> None:
        """Highlight the selection with a Word highlight colour; ``None``/"none" removes it.

        Accepts a w:highlight name ("yellow") or one of the palette's hex colours.
        """
        from atboffice.ui.components.color_picker import HIGHLIGHT_NAME_BY_HEX

        if color in (None, "", "none", "auto"):
            value: str | None = None
        else:
            value = HIGHLIGHT_NAME_BY_HEX.get(str(color).upper(), str(color))
        self.run_undoable(lambda: self.format_range(lambda r: setattr(r, "highlight", value)))

    def get_current_style_id(self) -> str:
        """Return the paragraph style ID at the current caret position."""
        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if p and p.p_pr and p.p_pr.style:
            return p.p_pr.style
        return "Normal"

    @_undoable("样式", ("styles",))
    def apply_style(self, style_id: str) -> None:
        """Apply a named style to the currently selected paragraph(s)."""
        from atboffice.modules.writer.models.styles import builtin_styles

        if style_id not in self.doc.styles:
            b_styles = builtin_styles()
            if style_id in b_styles:
                self.doc.styles[style_id] = copy.deepcopy(b_styles[style_id])

        paras = self._get_selected_paragraphs()
        if not paras:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            if p is not None:
                paras = [p]

        for p in paras:
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            p.p_pr.style = style_id

        self._on_formatting_applied()

    @_undoable("清除格式")
    def clear_formatting(self) -> None:
        """Reset paragraph style to Normal and clear run character overrides."""
        paras = self._get_selected_paragraphs()
        if not paras:
            p = self.controller._paragraph_by_id(self.controller.pos.para_id)
            if p is not None:
                paras = [p]

        for p in paras:
            if p.p_pr is not None:
                p.p_pr.style = "Normal"
                p.p_pr.jc = "left"
                p.p_pr.jc_src = None
                p.p_pr.num = None
            if p.r_pr is not None:
                p.r_pr = RunProperties()
            for r in p.runs:
                if getattr(r, "t", "") == "text":
                    r.r_pr = RunProperties()
                else:
                    format_item(r, _clear)

        self._on_formatting_applied()

    def _on_formatting_applied(self) -> None:
        """Repaginate and re-render in place (keeps undo history, caret and selection)."""
        self.refresh_layout()

    def get_current_table_context(self) -> dict[str, Any] | None:
        """Return table, row, cell and grid coordinates if caret is within a table.

        In a nested table that is the innermost one, as in Word.
        """
        inf = info(self.doc, self.controller.pos.para_id)
        if not inf or not inf.get("parents"):
            return None
        for parent in reversed(inf["parents"]):
            if isinstance(parent, dict) and "tbl" in parent:
                tbl = parent["tbl"]
                cell = parent.get("cell")
                r_idx, c_idx = 0, 0
                grid = table_map(tbl)
                for r_i, row in enumerate(grid):
                    for entry in row:
                        if entry.cell is cell:
                            r_idx, c_idx = entry.row_idx, entry.col_idx
                            break
                return {
                    "tbl": tbl,
                    "row": parent.get("row"),
                    "cell": cell,
                    "row_idx": r_idx,
                    "col_idx": c_idx,
                }
        return None

    def in_nested_table(self) -> bool:
        """Whether the caret's table is itself in a cell."""
        inf = info(self.doc, self.controller.pos.para_id) or {}
        return len(inf.get("parents") or ()) > 1

    @_undoable("插入表格")
    def insert_table(
        self,
        rows: int = 2,
        cols: int = 2,
        fit: str = "fixed",
        col_width: float | None = None,
    ) -> None:
        """Insert a new table at the current position.

        ``fit`` follows the Insert Table dialog: ``fixed`` (``col_width`` points per
        column, or the text width shared out), ``contents`` (autofit to contents) or
        ``window`` (100 % of the text width).
        """
        widths = [float(col_width)] * cols if fit == "fixed" and col_width else None
        tbl = create_simple_table(rows, cols, col_widths=widths)
        if fit == "contents":
            tbl.tbl_pr.layout = "autofit"
            tbl.tbl_pr.w, tbl.tbl_pr.w_type = 0.0, "auto"
        elif fit == "window":
            tbl.tbl_pr.w, tbl.tbl_pr.w_type = 5000.0, "pct"
        else:
            tbl.tbl_pr.layout = "fixed"
        pos = self.controller.pos
        curr_p = self.controller._paragraph_by_id(pos.para_id)
        if curr_p is None or not insert_table_at(self.doc, curr_p, pos.offset, tbl):
            place_table(self.doc, self.doc.main.blocks, len(self.doc.main.blocks), tbl)
            reindex(self.doc)
        first_p = tbl.rows[0].cells[0].blocks[0]
        self.controller.pos = DocPos(first_p.id, 0)
        self.controller.selection = Selection(self.controller.pos, self.controller.pos)
        self.controller.repaginate_and_refresh()

    @_undoable("插入行")
    def insert_table_row(self, above: bool = False) -> None:
        """Insert a row above or below current cell."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        r_idx = ctx["row_idx"]
        insert_rows(tbl, r_idx, count=1, above=above)
        self._on_formatting_applied()

    @_undoable("插入列")
    def insert_table_col(self, left: bool = False) -> None:
        """Insert a column to the left or right of current cell."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        c_idx = ctx["col_idx"]
        # Left as shown: a w:bidiVisual table runs from right to left.
        insert_cols(tbl, c_idx, count=1, left=left != bool(tbl.tbl_pr.bidi_visual))
        self._on_formatting_applied()

    @_undoable("删除行")
    def delete_table_row(self) -> None:
        """Delete the current table row, or every row the selection touches."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        first, last, _c0, _c1 = self.picked_table_cells() or (ctx["row_idx"],) * 4
        if last - first + 1 < len(tbl.rows):
            target_r = first - 1 if first > 0 else last + 1
            surviving_p = tbl.rows[target_r].cells[0].blocks[0]
            delete_rows(tbl, first, last)
            self._on_formatting_applied()
            self.controller.pos = DocPos(surviving_p.id, 0)
            self.controller.selection = Selection(self.controller.pos, self.controller.pos)
            self.controller.caret_changed.emit()

    @_undoable("删除列")
    def delete_table_col(self) -> None:
        """Delete the current table column, or every column the selection touches."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        r_idx = ctx["row_idx"]
        _r0, _r1, c_idx, last = self.picked_table_cells() or (ctx["col_idx"],) * 4
        if last - c_idx + 1 < len(tbl.grid):
            delete_cols(tbl, c_idx, last)
            self._on_formatting_applied()
            grid = table_map(tbl)
            target_c = min(c_idx, len(tbl.grid) - 1)
            target_r = min(r_idx, len(tbl.rows) - 1)
            surviving_cell = grid[target_r][target_c].cell
            surviving_p = surviving_cell.blocks[0] if surviving_cell.blocks else None
            if surviving_p is not None:
                self.controller.pos = DocPos(surviving_p.id, 0)
                self.controller.selection = Selection(self.controller.pos, self.controller.pos)
                self.controller.caret_changed.emit()

    def picked_table_cells(self) -> tuple[int, int, int, int] | None:
        """First and last row, first and last column of the caret's table to work on."""
        ctx = self.get_current_table_context()
        if not ctx:
            return None
        box = self._selected_cell_box()
        if box is not None and box[0] is ctx["tbl"]:
            return box[1:]
        return ctx["row_idx"], ctx["row_idx"], ctx["col_idx"], ctx["col_idx"]

    def _selected_cell_box(self) -> tuple[Any, int, int, int, int] | None:
        """``(table, r0, r1, c0, c1)`` spanned by the selection's end cells in one table."""
        from atboffice.modules.writer.models.table import cell_coords

        sel = self.controller.selection
        ends = []
        for pos in (sel.anchor, sel.focus):
            inf = info(self.doc, pos.para_id)
            parents = inf.get("parents") if inf else None
            if not parents:
                return None
            ends.append(parents[-1])
        if ends[0]["tbl"] is not ends[1]["tbl"]:
            return None
        tbl = ends[0]["tbl"]
        entries = [cell_coords(tbl, end["cell"]) for end in ends]
        if any(e is None for e in entries):
            return None
        r0 = min(e.row_idx for e in entries)  # type: ignore[union-attr]
        r1 = max(e.row_idx + e.rowspan - 1 for e in entries)  # type: ignore[union-attr]
        c0 = min(e.col_idx for e in entries)  # type: ignore[union-attr]
        c1 = max(e.col_idx + e.span - 1 for e in entries)  # type: ignore[union-attr]
        return tbl, r0, r1, c0, c1

    def _caret_into_cell(self, cell: Any) -> None:
        reindex(self.doc)
        first = next((b for b in cell.blocks if isinstance(b, Paragraph)), None)
        if first is not None:
            self.controller.pos = DocPos(first.id, 0)
            self.controller.selection = Selection(self.controller.pos, self.controller.pos)

    def _merge_selected_cells(self) -> Any | None:
        box = self._selected_cell_box()
        if box is None:
            return None
        tbl, r0, r1, c0, c1 = box
        if r0 == r1 and c0 == c1:
            return None
        merged = merge_cells(tbl, r0, r1, c0, c1)
        self._caret_into_cell(merged)
        return merged

    @_undoable("合并单元格")
    def merge_table_cells(self) -> None:
        """Merge the selected rectangle of cells (or the cell with its right neighbour)."""
        if self._merge_selected_cells() is not None:
            self._on_formatting_applied()
            return
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        r_idx = ctx["row_idx"]
        c_idx = ctx["col_idx"]
        span = max(1, getattr(ctx["cell"].tc_pr, "grid_span", 1) or 1)
        if c_idx + span < len(tbl.grid):
            merged = merge_cells(tbl, r_idx, r_idx, c_idx, c_idx + span)
            self._caret_into_cell(merged)
            self._on_formatting_applied()

    @_undoable("拆分单元格")
    def split_table_cells(
        self, num_rows: int = 1, num_cols: int = 2, merge_first: bool = False
    ) -> None:
        """Split the current cell (or, with ``merge_first``, the merged selection)."""
        target = self._merge_selected_cells() if merge_first else None
        ctx = self.get_current_table_context()
        if not ctx or not ctx["cell"]:
            return
        cell = target if target is not None else ctx["cell"]
        split_cells(ctx["tbl"], cell, num_rows, num_cols)
        self._caret_into_cell(cell)
        self._on_formatting_applied()

    @_undoable("平均分布各行")
    def distribute_table_rows(self) -> None:
        """Equalize height of all rows in current table."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        heights = self._laid_out_row_heights(tbl)
        avg = sum(heights) / len(heights) if heights else 0.0
        if avg <= 0.0:
            return
        for row in tbl.rows:  # Word: every row gets the average of the current heights
            row.tr_pr.h = round(avg, 2)
            row.tr_pr.h_rule = "atLeast"
        self._on_formatting_applied()

    def _laid_out_row_heights(self, tbl: Any) -> list[float]:
        """Current height of each row of ``tbl`` (layout, else its height property)."""
        found: dict[int, float] = {}
        for page in getattr(self.pagination, "pages", []):
            for reg in page.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        tl = frag.table_layout
                        if tl is None or getattr(tl, "table", None) is not tbl:
                            continue
                        for rl in tl.rows:
                            found[rl.row_idx] = max(found.get(rl.row_idx, 0.0), rl.height)
        out = []
        for i, row in enumerate(tbl.rows):
            out.append(found.get(i) or float(getattr(row.tr_pr, "h", 0.0) or 0.0) or 14.0)
        return out

    @_undoable("平均分布各列")
    def distribute_table_cols(self) -> None:
        """Equalize width of all columns in current table."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        if tbl.grid and columns_follow_text(tbl):  # as wide as it is shown, from now on
            shown = table_handles.shown_grid(self, tbl) or tbl.grid
            set_column_widths(tbl, [sum(shown) / len(shown)] * len(tbl.grid))
        elif tbl.grid:
            avg = sum(tbl.grid) / len(tbl.grid)
            tbl.grid = [round(avg, 2)] * len(tbl.grid)
            fit_skipped_widths(tbl)
        self._on_formatting_applied()

    @_undoable("排序")
    def sort_table(
        self,
        ascending: bool = True,
        keys: list[tuple[int, str, bool]] | None = None,
        has_header: bool = True,
    ) -> None:
        """Sort the table's rows by up to three ``(grid column, type, ascending)`` keys.

        Types are ``text``, ``number`` or ``date``; rows whose key is empty or does not
        parse sort last. Tables with vertically merged cells are left unchanged, as Word
        refuses to sort them.
        """
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        keys = keys or [(ctx["col_idx"], "text", ascending)]
        if any(c.tc_pr.v_merge for row in tbl.rows for c in row.cells):
            return
        start = 1 if has_header else 0
        idxs = list(range(start, len(tbl.rows)))
        if len(idxs) < 2:
            return

        def text_of(r: int, c: int) -> str:
            cell = cell_at(tbl, r, c)
            if cell is None:
                return ""
            return " ".join(ptext(b) for b in cell.blocks if isinstance(b, Paragraph)).strip()

        # Stable sorts from the least significant key keep earlier keys dominant.
        for col, kind, asc in reversed(keys):
            values = {r: _sort_value(text_of(r, col), kind) for r in idxs}
            present = [r for r in idxs if values[r] is not None]
            missing = [r for r in idxs if values[r] is None]
            present.sort(key=lambda r: values[r], reverse=not asc)  # type: ignore[arg-type,return-value]
            idxs = present + missing
        tbl.rows = tbl.rows[:start] + [tbl.rows[r] for r in idxs]
        self._on_formatting_applied()

    @_undoable("自动求和")
    def auto_sum_table(self) -> None:
        """Calculate and insert the sum of numbers above current cell."""
        ctx = self.get_current_table_context()
        if not ctx:
            return
        tbl = ctx["tbl"]
        r_idx = ctx["row_idx"]
        c_idx = ctx["col_idx"]
        total = 0.0
        for r in range(r_idx):
            cell = cell_at(tbl, r, c_idx)  # grid column, merged cells included (#516)
            if cell is None or getattr(cell.tc_pr, "v_merge", None) == "continue":
                continue
            for b in cell.blocks:
                if isinstance(b, Paragraph):
                    txt = ptext(b).strip()
                    try:
                        total += float(txt)
                    except ValueError:
                        pass  # Non-numeric cells are left out of the sum.
        curr_p = ctx["cell"].blocks[0] if ctx["cell"].blocks else None
        if curr_p is not None:
            curr_p.runs = [TextItem(text=f"{total:g}", r_pr=copy.deepcopy(curr_p.r_pr))]
            self._on_formatting_applied()

    def toggle_track_changes(self) -> bool:
        """Toggle track changes mode on document."""
        res = toggle_tracking(self.doc)
        self._on_formatting_applied()
        return res

    @_undoable_document("接受修订")
    def accept_current_revision(self, all_revisions: bool = False) -> None:
        """Accept revision at current position or all revisions."""
        if all_revisions:
            place = self._caret_place()
            accept_all_revisions(self.doc)
            self._keep_caret(place)
        else:
            self._resolve_revision_at_caret(accept=True)
        self._on_formatting_applied()

    @_undoable_document("拒绝修订")
    def reject_current_revision(self, all_revisions: bool = False) -> None:
        """Reject revision at current position or all revisions."""
        if all_revisions:
            place = self._caret_place()
            reject_all_revisions(self.doc)
            self._keep_caret(place)
        else:
            self._resolve_revision_at_caret(accept=False)
        self._on_formatting_applied()

    def _caret_place(self) -> tuple[Any, int]:
        """The story of the caret and where its paragraph is in the reading order there."""
        inf = info(self.doc, self.controller.pos.para_id)
        return (inf["story"], int(inf["p"]._o)) if inf else (self.doc.main, 0)

    def _keep_caret(self, place: tuple[Any, int]) -> None:
        """Move a caret whose paragraph went with a table row to the one now at ``place``."""
        reindex(self.doc)
        story, order = place
        sel = self.controller.selection
        ends = (self.controller.pos, sel.anchor, sel.focus)
        paras = story.paras
        if paras and not all(info(self.doc, pos.para_id) for pos in ends):
            self.controller.pos = DocPos(paras[min(order, len(paras) - 1)].id, 0)
            self.controller.selection = Selection(self.controller.pos, self.controller.pos)

    def resolve_revision(self, rev: Any, accept: bool) -> bool:
        """Accept or reject ``rev``, a change the Reviewing Pane lists."""
        place = self._caret_place()
        (accept_revision if accept else reject_revision)(self.doc, rev)
        self._keep_caret(place)
        return True

    def _resolve_revision_at_caret(self, accept: bool) -> bool:
        """Accept / reject the revision at (else after) the caret or selection start (#518)."""
        from atboffice.modules.writer.models.revision import revision_near

        start, _end = self.controller.selection.ordered_range(self.doc)
        para = self.controller._paragraph_by_id(start.para_id)
        if para is None:
            return False
        rev = revision_near(self.doc, para, start.offset)
        if rev is None:
            return False
        self.resolve_revision(rev, accept)
        target = rev.para if info(self.doc, rev.para) else para
        if info(self.doc, target):
            off = min(rev.start, plen(target))
            self.controller.pos = DocPos(target.id, off)
            self.controller.selection = Selection(self.controller.pos, self.controller.pos)
        return True

    @_undoable("插入批注", ("comments",))
    def insert_comment(self, author: str | None = None, text: str = "") -> None:
        """Insert a comment with ``text`` on the current paragraph/selection."""
        author = author or self.controller.revision_author
        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if p is not None:
            a, b = self.controller.selection.ordered_range(self.doc)
            s = a.offset if a.para_id == p.id else 0
            e = b.offset if b.para_id == p.id else plen(p)
            insert_comment(
                self.doc,
                (p, s),
                (p, max(s + 1, e)),
                text=text,
                author=author,
            )
            self._on_formatting_applied()

    @_undoable("大纲级别")
    def change_outline_level(self, delta: int) -> None:
        """Promote (delta < 0) or demote (delta > 0) outline level."""
        from atboffice.modules.writer.layout.toc import get_paragraph_heading_level

        # ``outline_level`` is 0-based (0 = Level 1), like DOCX w:outlineLvl (#521).
        for p in self._get_selected_paragraphs():
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            curr = get_paragraph_heading_level(self.doc, p)  # 1-based, None = body text
            if curr is None:
                if delta >= 0:
                    continue  # body text cannot be demoted further
                new_lvl: int | None = 9
            else:
                new_lvl = curr + delta
                new_lvl = None if new_lvl > 9 else max(1, new_lvl)
            p.p_pr.outline_level = None if new_lvl is None else new_lvl - 1
        self._on_formatting_applied()

    @_undoable("大纲级别")
    def set_outline_level(self, level: int | None) -> None:
        """Set outline level ``level`` 1-9 (stored 0-based), or None for body text."""
        for p in self._get_selected_paragraphs():
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            p.p_pr.outline_level = None if level is None else max(0, min(8, level - 1))
        self._on_formatting_applied()

    @_undoable("移动段落")
    def move_paragraph(self, delta: int) -> None:
        """Move selected paragraph up (delta < 0) or down (delta > 0)."""
        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        if not p:
            return
        inf = info(self.doc, p)
        story = inf["story"] if inf and "story" in inf else self.doc.main
        if p in story.blocks:
            idx = story.blocks.index(p)
            new_idx = idx + delta
            if 0 <= new_idx < len(story.blocks):
                story.blocks.pop(idx)
                story.blocks.insert(new_idx, p)
                self._on_formatting_applied()

    _SHAPE_GEOM_MAP: dict[str, str] = {
        "rect": "rect",
        "basic": "roundRect",
        "oval": "ellipse",
        "line": "line",
        "arrow": "rightArrow",
        "connector": "straightConnector1",
        "flowchart": "flowChartProcess",
        "star": "star5",
        "callout": "wedgeRoundRectCallout",
        "textbox": "rect",
    }

    def is_line_shape(self, shape_type: str) -> bool:
        """True for lines and connectors, which have no area to fill."""
        return self._SHAPE_GEOM_MAP.get(shape_type, shape_type) in OPEN_GEOMETRIES

    def default_shape_colors(self, textbox: bool = False) -> tuple[str, str]:
        """(fill, line) of a new shape, from the document theme's accent colour (#569).

        A shape gets a light tint of Accent 1 with an Accent 1 shade outline, as in
        Word; a text box gets the theme's light background with that outline.
        """
        from atboffice.modules.writer.io.docx_shapes import load_theme_colors

        theme = {**load_theme_colors(None), **(getattr(self.doc, "theme_colors", None) or {})}
        accent = QColor(theme.get("accent1", "#4F81BD"))
        if not accent.isValid():
            accent = QColor("#4F81BD")
        line = accent.darker(133).name().upper()
        if textbox:
            return str(theme.get("lt1", "#FFFFFF")).upper(), line
        h, s, lightness, _a = accent.getHslF()
        fill = QColor.fromHslF(max(0.0, h), s, lightness + (1.0 - lightness) * 0.8)
        return fill.name().upper(), line

    @_undoable("插入图形")
    def insert_shape(
        self,
        shape_type: str = "rect",
        page_idx: int | None = None,
        rect: tuple[float, float, float, float] | None = None,
        flip_v: bool = False,
        flip_h: bool = False,
        arrows: int = 0,
    ) -> ShapeItem | None:
        """Insert a floating DrawingML shape or text box.

        ``arrows`` gives a line an arrow head at its end (1) or at both ends (2).

        Without ``rect`` it is anchored at the caret paragraph at a default size; with
        ``rect`` (page points on ``page_idx``, from a click-drag) it takes that spot and
        size and is anchored to the paragraph there (#569).
        """
        from atboffice.modules.writer.views import float_edit

        p = self.controller._paragraph_by_id(self.controller.pos.para_id)
        pages = self.pagination.pages if getattr(self, "pagination", None) else []
        if rect is not None and page_idx is not None and 0 <= page_idx < len(pages):
            p = float_edit.anchor_paragraph(pages[page_idx], rect[1]) or p
        if p is None:
            if not self.doc.main.blocks:
                return None
            p = next((b for b in self.doc.main.blocks if isinstance(b, Paragraph)), None)
            if p is None:
                return None
        geom = self._SHAPE_GEOM_MAP.get(shape_type, shape_type or "rect")
        is_line = self.is_line_shape(shape_type)
        is_textbox = shape_type == "textbox"
        width = 144.0
        height = 2.0 if is_line else 72.0
        pos_h = PositionH(rel="margin", offset=72.0)
        pos_v = PositionV(rel="paragraph", offset=12.0)
        if rect is not None:
            x, y, w, h = rect
            width, height = max(2.0, round(w, 2)), max(2.0, round(h, 2))
            pos_h = PositionH(rel="page", offset=round(x, 2))
            pos_v = PositionV(rel="page", offset=round(y, 2))
        story = (
            Story(blocks=[Paragraph(runs=[TextItem(text=safe_tr("文本框"))])])
            if is_textbox
            else None
        )
        fill_color, line_color = self.default_shape_colors(textbox=is_textbox)
        fill = DmlFill(kind="none") if is_line else DmlFill(kind="solid", color=fill_color)
        line = DmlLine(visible=True, color=line_color, width=1.25)
        if arrows:
            line.tail = dict(ARROW_HEAD)
        if arrows == 2:
            line.head = dict(ARROW_HEAD)
        all_runs = [
            r for story_obj in all_stories(self.doc) for para in story_obj.paras for r in para.runs
        ]
        next_id = max((getattr(r, "id", 0) for r in all_runs), default=0) + 1
        item = ShapeItem(
            id=next_id,
            name=new_shape_name(
                "textbox" if is_textbox else geom,
                (r.name for r in all_runs if isinstance(r, DrawingObject)),
            ),
            width=width,
            height=height,
            float_pr=FloatProperties(
                wrap=WrapMode.IN_FRONT,
                pos_h=pos_h,
                pos_v=pos_v,
                z_index=max(
                    (getattr(getattr(r, "float_pr", None), "z_index", 0) for r in all_runs),
                    default=0,
                )
                + 1,
            ),
            geometry=geom,
            fill=fill,
            line=line,
            story=story,
        )
        item.flip_v = bool(flip_v)  # a line drawn upwards runs bottom-left to top-right
        item.flip_h = bool(flip_h)
        p.runs.append(item)
        self._on_formatting_applied()
        sel_page = 0
        if pages:
            order = [page_idx] if page_idx is not None else []
            order += [i for i in range(len(self.pagination.pages)) if i not in order]
            for idx in order:
                if float_edit.box_for_item(self.pagination.pages[idx], item) is not None:
                    sel_page = idx
                    break
        self.select_float(sel_page, item)
        return item

    @_undoable_document("调整对象叠放次序")
    def reorder_selected_object(self, direction: str) -> bool:
        """Adjust z-order of the currently selected floating object."""
        item = self.selected_float()
        fp = getattr(item, "float_pr", None) if item is not None else None
        if fp is None:
            return False
        if direction in ("front", "bring_to_front"):
            fp.behind = False
            fp.z_index = fp.z_index + 10
        elif direction in ("back", "send_to_back"):
            fp.z_index = max(0, fp.z_index - 10)
        elif direction in ("forward", "bring_forward"):
            fp.z_index = fp.z_index + 1
        elif direction in ("backward", "send_backward"):
            fp.z_index = max(0, fp.z_index - 1)
        self._on_formatting_applied()
        return True

    @_undoable_document("微移对象")
    def nudge_selected_object(self, dx: float, dy: float) -> bool:
        """Move the selected floating objects by (dx, dy) points (toolbar Nudge)."""
        from atboffice.modules.writer.views import float_edit

        boxes = [fb for _idx, fb in self._selected_boxes() if getattr(fb.item, "float_pr", None)]
        if not boxes:
            return False
        for fb in boxes:
            float_edit.apply_move(fb.item, fb.x, fb.y, float(dx), float(dy))
        self._on_formatting_applied()
        return True

    @_undoable_document("旋转对象")
    def rotate_selected_object(self, angle: float) -> bool:
        """Rotate the selected floating object by ``angle`` degrees."""
        item = self.selected_float()
        if item is None:
            return False
        item.rotation = (float(getattr(item, "rotation", 0.0)) + float(angle)) % 360.0
        self._on_formatting_applied()
        return True


def _sort_value(text: str, kind: str) -> Any:
    """Sort key of a cell's text for a Table Sort ``kind`` (None when it does not parse)."""
    import datetime as _dt
    import re as _re

    if not text:
        return None
    if kind == "number":
        m = _re.search(r"-?\d[\d,]*\.?\d*", text)
        try:
            return float(m.group(0).replace(",", "")) if m else None
        except ValueError:
            return None
    if kind == "date":
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d.%m.%Y", "%Y年%m月%d日", "%B %d, %Y"):
            try:
                return _dt.datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None
    return text.casefold()
