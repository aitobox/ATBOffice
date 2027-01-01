# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cut, copy, paste, Paste Special and moving ranges in the spreadsheet grid."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.modules.spreadsheet.calc.references import (
    cell_name,
    quote_sheet,
    translate,
    transpose_formula,
)
from atboffice.modules.spreadsheet.models.cell_diff import clone_cells
from atboffice.modules.spreadsheet.models.cell_format import copy_cell_format
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionRange,
)
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellComment,
    CellData,
)
from atboffice.modules.spreadsheet.models.tsv import encode_tsv, parse_tsv, tsv_value

if TYPE_CHECKING:
    pass

# What Paste Special can paste without changing the values of the cells it is pasted to.
_KEEP_CONTENTS = frozenset({"colWidths", "formats", "comments", "validation"})


class GridClipboardMixin:
    """Clipboard commands and range moves."""

    def cut(self) -> None:
        """Cut selection to clipboard."""
        if self.guard_protect(cell_edit=True):
            return
        if (
            self.object_layer is not None
            and getattr(self.object_layer, "selected_object", None) is not None
        ):
            self.object_layer.cut_selected()
            self._internal_clipboard = None  # one clipboard: the object replaces cells
            return

        self.copy()
        if self._internal_clipboard is not None:
            self._internal_clipboard["is_cut"] = True

    def copy(self) -> None:
        """Copy selection to clipboard using sparse boundaries."""
        if (
            self.object_layer is not None
            and getattr(self.object_layer, "selected_object", None) is not None
        ):
            self.object_layer.copy_selected()
            self._internal_clipboard = None  # one clipboard: the object replaces cells
            return

        if self.object_layer is not None:
            self.object_layer.clear_clipboard()
        pr = self.selection.primary_range
        # Calculate sparse bounds to prevent 10^6 iteration on whole column/row selection
        max_alloc_r = max(
            (r for (r, c) in self.model.cells.keys() if pr.min_c <= c <= pr.max_c),
            default=pr.min_r,
        )
        max_alloc_c = max(
            (c for (r, c) in self.model.cells.keys() if pr.min_r <= r <= pr.max_r),
            default=pr.min_c,
        )

        eff_max_r = min(pr.max_r, max(pr.min_r, max_alloc_r))
        eff_max_c = min(pr.max_c, max(pr.min_c, max_alloc_c))
        eff_range = SelectionRange(pr.min_r, pr.min_c, eff_max_r, eff_max_c)

        # The OS clipboard gets the text as displayed (formatted numbers, dates).
        tsv = encode_tsv(
            [
                [
                    self.model.get_formatted_text(r, c)
                    for c in range(eff_range.min_c, eff_range.max_c + 1)
                ]
                for r in range(eff_range.min_r, eff_range.max_r + 1)
            ]
        )
        QApplication.clipboard().setText(tsv)

        col_widths = {
            c - pr.min_c: self.geometry_mapper.col_size(c)
            for c in range(eff_range.min_c, eff_range.max_c + 1)
        }

        copied_merges: list[dict[str, int]] = []
        for m in getattr(self.model, "merges", []):
            if hasattr(m, "min_r"):
                mr1, mc1, mr2, mc2 = m.min_r, m.min_c, m.max_r, m.max_c
            elif isinstance(m, (tuple, list)) and len(m) == 4:
                mr1, mc1, mr2, mc2 = m[0], m[1], m[2], m[3]
            elif isinstance(m, dict):
                mr1, mc1, mr2, mc2 = m.get("r1", 0), m.get("c1", 0), m.get("r2", 0), m.get("c2", 0)
            else:
                continue
            if mr1 >= pr.min_r and mr2 <= pr.max_r and mc1 >= pr.min_c and mc2 <= pr.max_c:
                copied_merges.append(
                    {
                        "r1": mr1 - pr.min_r,
                        "c1": mc1 - pr.min_c,
                        "r2": mr2 - pr.min_r,
                        "c2": mc2 - pr.min_c,
                    }
                )

        copied_comments: dict[tuple[int, int], Any] = {}
        if hasattr(self.model, "comments"):
            for (cr, cc), cm in self.model.comments.items():
                if pr.min_r <= cr <= pr.max_r and pr.min_c <= cc <= pr.max_c:
                    copied_comments[(cr - pr.min_r, cc - pr.min_c)] = (
                        CellComment(**cm.__dict__) if hasattr(cm, "__dict__") else cm
                    )

        self._internal_clipboard = {
            "range": pr,
            "effective_range": eff_range,
            "h": eff_range.max_r - eff_range.min_r + 1,
            "w": eff_range.max_c - eff_range.min_c + 1,
            "col_widths": col_widths,
            "merges": copied_merges,
            "comments": copied_comments,
            "sheet": self.model,
            "cells": {
                (r - pr.min_r, c - pr.min_c): (
                    self.model.get_cell(r, c).clone() if self.model.get_cell(r, c) else None
                )
                for r in range(eff_range.min_r, eff_range.max_r + 1)
                for c in range(eff_range.min_c, eff_range.max_c + 1)
            },
            "is_cut": False,
            "os_text": tsv,
        }

    def _internal_clip_is_current(self) -> bool:
        """False when something newer (text or an image) was copied in another program."""
        clip = self._internal_clipboard
        if not clip:
            return False
        os_text = clip.get("os_text")
        if os_text is None:
            return True
        mime = QApplication.clipboard().mimeData()
        if mime is not None and mime.hasImage() and not mime.hasText():
            return False
        current = QApplication.clipboard().text()
        return current.replace("\r\n", "\n") == str(os_text).replace("\r\n", "\n")

    def can_paste(self) -> bool:
        """Whether Paste would put something on the sheet."""
        layer = self.object_layer
        if self._internal_clipboard or (layer is not None and layer.has_clipboard_object):
            return True
        mime = QApplication.clipboard().mimeData()
        return mime is not None and (mime.hasText() or mime.hasImage())

    def copied_cells(self) -> dict[str, Any] | None:
        """The cells copied (not cut) in Ledger, while the clipboard still holds them."""
        clip = self._internal_clipboard
        if not clip or clip.get("is_cut") or not self._internal_clip_is_current():
            return None
        return clip

    def _copied_source(self) -> tuple[Any, SelectionRange] | None:
        """Sheet and range of the copied cells while they are still as they were copied."""
        clip = self.copied_cells()
        source = clip.get("sheet") if clip else None
        wb = self._resolve_workbook()
        if clip is None or source is None or source not in getattr(wb, "sheets", ()):
            return None
        src: SelectionRange = clip["range"]
        for (dr, dc), copied in clip["cells"].items():
            if source.get_cell(src.min_r + dr, src.min_c + dc) != copied:
                return None
        return source, src

    def can_insert_copied_cells(self) -> bool:
        """Whether Insert Copied Cells has cells to insert and a window to run in."""
        return self._copied_source() is not None and hasattr(
            editor_window(self), "run_ledger_command"
        )

    def insert_copied_cells(self, shift: str | None = None) -> bool:
        """Insert the copied cells at the selection and move the cells there away.

        ``shift`` is ``"down"`` or ``"right"``; without it the person is asked, except for
        copied rows and columns, which always move whole rows and columns.
        """
        found = self._copied_source()
        run = getattr(editor_window(self), "run_ledger_command", None)
        if found is None or run is None:
            return False
        source, src = found
        sel = self.selection
        lines = (src.min_c == 0 and src.max_c == sel.max_cols - 1) or (
            src.min_r == 0 and src.max_r == sel.max_rows - 1
        )
        if shift is None and not lines:
            try:
                from atboffice.modules.writer.dialogs.table_dialogs import InsertCellsDialog
            except ImportError as exc:
                log_unavailable(exc)
                return False

            dlg = InsertCellsDialog(self)
            dlg.setWindowTitle(safe_tr("插入粘贴"))
            dlg.radio_row.hide()
            dlg.radio_col.hide()
            if not dlg.exec():
                return False
            shift = dlg.get_action()
        pr = sel.primary_range
        result = run(
            "ledger.cell.insert_copied",
            {
                "source": f"{cell_name(src.min_r, src.min_c)}:{cell_name(src.max_r, src.max_c)}",
                "source_sheet": source.name,
                "cell": cell_name(pr.min_r, pr.min_c),
                "shift": shift or "down",
                "sheet": self.model.name,
            },
        )
        if result is None:
            return False
        self._internal_clipboard = None  # the source may have moved: copying ends (Excel)
        return True

    def _paste_tiles(self, h: int, w: int) -> list[tuple[int, int]]:
        """Top-left corners to paste an h x w block at: tiled over a selection that is a
        whole multiple of the block, otherwise once at the active cell (Excel)."""
        pr = self.selection.primary_range
        sel_h = pr.max_r - pr.min_r + 1
        sel_w = pr.max_c - pr.min_c + 1
        if (
            len(self.selection.ranges) == 1
            and (sel_h > h or sel_w > w)
            and sel_h % h == 0
            and sel_w % w == 0
            and sel_h * sel_w <= 1_000_000
        ):
            return [
                (r0, c0)
                for r0 in range(pr.min_r, pr.max_r + 1, h)
                for c0 in range(pr.min_c, pr.max_c + 1, w)
            ]
        return [self.selection.active_cell]

    def _paste_clipboard_image(self) -> bool:
        """Paste an image from the OS clipboard as a floating picture."""
        from PySide6.QtCore import QBuffer, QIODevice

        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasImage():
            return False
        image = QApplication.clipboard().image()
        if image.isNull():
            return False
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        insert = getattr(editor_window(self), "insert_image_bytes", None)
        return bool(insert is not None and insert(bytes(buf.data()), "png", "Picture"))

    def _clone_cells(
        self, scope: list[SelectionRange] | None, model: Any = None
    ) -> dict[tuple[int, int], CellData]:
        """Clones of the cells inside ``scope`` (every cell when ``scope`` is None)."""
        return clone_cells(model or self.model, scope)

    def paste(self) -> None:
        """Paste clipboard content to active cell with undo support."""
        if self.guard_protect(cell_edit=True):
            return
        if (
            self.object_layer is not None
            and self.object_layer.has_clipboard_object
            and not self._internal_clipboard
        ):
            # An object was copied or cut last; it pastes even with nothing selected.
            self.object_layer.paste()
            return

        if self._internal_clipboard and not self._internal_clip_is_current():
            self._internal_clipboard = None  # newer content copied elsewhere wins
        clip = self._internal_clipboard
        if clip and clip.get("is_cut") and clip.get("range") is not None:
            self._paste_cut(clip)
            return
        mime = QApplication.clipboard().mimeData()
        text = "" if clip else QApplication.clipboard().text()
        if not clip and not text and mime is not None and mime.hasImage():
            self._paste_clipboard_image()
            return
        rows = [] if clip else parse_tsv(text)
        size = (
            (clip.get("h", 1), clip.get("w", 1))
            if clip
            else (len(rows), max((len(r) for r in rows), default=1))
        )
        if (clip or text) and self._pivot_table_in_paste(*size):
            return
        before_state = self._snapshot_state()
        corners: list[tuple[int, int]] = []
        pasted: list[tuple[int, int]] = []  # offsets written in each tile
        if clip:
            cells_data = clip.get("cells", {})
            pasted = list(cells_data)
            src_range = clip.get("range")
            corners = self._paste_tiles(clip.get("h", 1), clip.get("w", 1))
            for ar, ac in corners:
                for (dr, dc), cell_copy in cells_data.items():
                    target_r, target_c = ar + dr, ac + dc
                    if cell_copy is not None:
                        cloned = cell_copy.clone()
                        if cloned.formula and src_range is not None:
                            shift_r = target_r - (src_range.min_r + dr)
                            shift_c = target_c - (src_range.min_c + dc)
                            cloned.formula = translate(cloned.formula, shift_r, shift_c)
                        self.model.set_cell(target_r, target_c, cloned)
                    else:
                        self.model.cells.pop((target_r, target_c), None)
                self._paste_merges_and_comments(clip, ar, ac)
            self._select_pasted(corners, clip.get("h", 1), clip.get("w", 1))
        elif text:
            h, w = size
            pasted = [(dr, dc) for dr, fields in enumerate(rows) for dc in range(len(fields))]
            corners = self._paste_tiles(h, w)
            for ar, ac in corners:
                for dr, fields in enumerate(rows):
                    for dc, field in enumerate(fields):
                        val, fmt = tsv_value(field)
                        cell = self.model.ensure_cell(ar + dr, ac + dc)
                        cell.value, cell.formula, cell.cached_value = val, None, None
                        cell.rich_runs = None
                        if fmt and cell.format_code == "General":
                            cell.format_code = fmt
                        if val is None and cell == CellData():
                            self.model.cells.pop((ar + dr, ac + dc), None)
            self._select_pasted(corners, h, w)
        self._recalculate_after((ar + dr, ac + dc) for ar, ac in corners for dr, dc in pasted)
        self._commit_undo(before_state, action="paste")

    def _pivot_table_in_paste(self, h: int, w: int) -> bool:
        """Warn and return True when a paste of ``h`` x ``w`` cells would change a PivotTable."""
        return self.guard_pivot_table(
            [(r, c, r + h - 1, c + w - 1) for r, c in self._paste_tiles(h, w)]
        )

    def _select_pasted(self, corners: list[tuple[int, int]], h: int, w: int) -> None:
        """Select the pasted area (Excel selects what it pasted)."""
        if not corners or (h == 1 and w == 1 and len(corners) == 1):
            return
        r0, c0 = corners[0]
        r1 = max(r for r, _c in corners) + h - 1
        c1 = max(c for _r, c in corners) + w - 1
        active = self.selection.active_cell
        self.selection.select_cell(r0, c0)
        self.selection.extend_to(r1, c1)
        if r0 <= active[0] <= r1 and c0 <= active[1] <= c1:
            self.selection.set_active_cell(*active)

    def _paste_merges_and_comments(self, clip: dict[str, Any], ar: int, ac: int) -> None:
        """Copy-paste: the copied merges and comments land at the active cell."""
        h, w = clip.get("h", 1), clip.get("w", 1)
        dest = (ar, ac, ar + h - 1, ac + w - 1)
        merges = [
            m
            for m in self.model.merges
            if m[2] < dest[0] or m[0] > dest[2] or m[3] < dest[1] or m[1] > dest[3]
        ]
        for m in clip.get("merges", []):
            merges.append((ar + m["r1"], ac + m["c1"], ar + m["r2"], ac + m["c2"]))
        self.model.merges = merges
        for (i, j), cm in clip.get("comments", {}).items():
            self.model.set_comment(ar + i, ac + j, cm.text, cm.author, cm.visible, cm.source)

    def _paste_cut(self, clip: dict[str, Any]) -> bool:
        """Cut-paste moves the cut block (Excel semantics), as one undo step."""
        from atboffice.modules.spreadsheet.commands.protection import pivot_table_error
        from atboffice.modules.spreadsheet.models import structure

        src: SelectionRange = clip["range"]
        src_sheet = clip.get("sheet") or self.model
        wb = self._resolve_workbook()
        if wb is not None and src_sheet not in list(wb.sheets):
            self._internal_clipboard = None
            return False
        eff = clip.get("effective_range") or src
        rect = (src.min_r, src.min_c, eff.max_r, eff.max_c)
        ar, ac = self.selection.active_cell
        dst_sheet = self.model
        dest = (ar, ac, ar + rect[2] - rect[0], ac + rect[3] - rect[1])
        error = pivot_table_error(src_sheet, [rect]) or pivot_table_error(dst_sheet, [dest])
        if error is not None:
            QMessageBox.warning(self, safe_tr("Ledger"), error.message)
            return False
        ok = self.structural_edit(
            "paste",
            lambda book: structure.move_cells(book, src_sheet, rect, dst_sheet, ar, ac),
        )
        if ok:
            self._internal_clipboard = None
            self.selection.select_cell(ar, ac)
            self.selection.extend_to(ar + rect[2] - rect[0], ac + rect[3] - rect[1])
        return ok

    def paste_special(self, options: dict[str, Any] | None = None) -> None:
        """Paste values / special options from clipboard with real business transformations."""
        if self.guard_protect(cell_edit=True):
            return

        if options is None:
            try:
                from atboffice.modules.spreadsheet.dialogs.paste_special_dialog import (
                    PasteSpecialDialog,
                )
            except ImportError as exc:
                log_unavailable(exc)
                return

            dlg = PasteSpecialDialog(self)
            if not dlg.exec():
                return
            options = dlg.options

        # Ensure internal clipboard or fallback to parsed clipboard text
        if self._internal_clipboard and not self._internal_clip_is_current():
            self._internal_clipboard = None  # newer content copied elsewhere wins
        if not self._internal_clipboard:
            text = QApplication.clipboard().text()
            if not text:
                return
            rows = parse_tsv(text)
            cells = {}
            for dr, fields in enumerate(rows):
                for dc, field in enumerate(fields):
                    val, fmt = tsv_value(field)
                    cells[(dr, dc)] = CellData(value=val, format_code=fmt or "General")
            h = len(rows)
            w = max((len(r) for r in rows), default=1)
            self._internal_clipboard = {
                "range": SelectionRange(0, 0, h - 1, w - 1),
                "effective_range": SelectionRange(0, 0, h - 1, w - 1),
                "h": h,
                "w": w,
                "col_widths": {},
                "merges": [],
                "comments": {},
                "cells": cells,
                "is_cut": False,
                "os_text": text,
            }

        before_state = self._snapshot_state()

        src_sheet = self._internal_clipboard.get("sheet")
        pasted_dv: list[tuple[tuple[int, int], Any]] = []
        src_h = self._internal_clipboard.get("h", 1)
        src_w = self._internal_clipboard.get("w", 1)
        src_cells = self._internal_clipboard.get("cells", {})
        src_range = self._internal_clipboard.get("range", SelectionRange(0, 0, 0, 0))
        col_widths = self._internal_clipboard.get("col_widths", {})

        transpose = bool(options.get("transpose", False))
        skip_blanks = bool(options.get("skip_blanks", False))
        what = options.get("what") or options.get("type") or "all"
        raw_op = options.get("op") or options.get("operation") or "none"
        op = {
            "subtract": "sub",
            "multiply": "mul",
            "divide": "div",
        }.get(raw_op, raw_op)
        if op not in ("add", "sub", "mul", "div"):
            op = "none"

        is_link = bool(options.get("link", False) or what in ("paste_link", "link"))

        dest_h = src_w if transpose else src_h
        dest_w = src_h if transpose else src_w
        pr = self.selection.primary_range
        sel_h = pr.max_r - pr.min_r + 1
        sel_w = pr.max_c - pr.min_c + 1
        ar, ac = self.selection.active_cell

        # Selection tiling: if user selected multiple cells that form a multiple of source block
        if (sel_h > 1 or sel_w > 1) and (sel_h % dest_h == 0 and sel_w % dest_w == 0):
            tile_h = sel_h
            tile_w = sel_w
            start_r = pr.min_r
            start_c = pr.min_c
        else:
            tile_h = dest_h
            tile_w = dest_w
            start_r = ar
            start_c = ac

        dest = (start_r, start_c, start_r + tile_h - 1, start_c + tile_w - 1)
        if what not in _KEEP_CONTENTS and self.guard_pivot_table([dest]):
            return

        # Special case: Column widths only
        if what == "colWidths":
            for j in range(tile_w):
                src_j = j % dest_w
                src_col_idx = 0 if transpose else src_j
                width = col_widths.get(src_col_idx)
                if width is not None:
                    self.geometry_mapper.set_col_width(start_c + j, width)
                    self.model.geometry.set_col_width(start_c + j, width)
            self._commit_undo(before_state, action="paste_special")
            self.viewport().update()
            return

        take_val = what in ("all", "values", "valuesNF", "allTheme")
        take_formula = what in (
            "all",
            "formulas",
            "noBorders",
            "allExceptBorders",
            "formulasNF",
            "allTheme",
        )
        take_format = what in (
            "all",
            "formats",
            "noBorders",
            "allExceptBorders",
            "allTheme",
        )
        take_nf = what in ("formulasNF", "valuesNF")

        def to_num(val: Any) -> float | int | None:
            if val is None or val == "":
                return 0
            if isinstance(val, (int, float)):
                return val
            try:
                s = str(val).strip()
                return float(s) if "." in s else int(s)
            except ValueError:
                return None

        for dr in range(tile_h):
            for dc in range(tile_w):
                block_r = dr % dest_h
                block_c = dc % dest_w
                if transpose:
                    src_i = block_c
                    src_j = block_r
                else:
                    src_i = block_r
                    src_j = block_c

                src_cell = src_cells.get((src_i, src_j))
                target_r = start_r + dr
                target_c = start_c + dc

                if skip_blanks and (
                    src_cell is None
                    or ((src_cell.value is None or src_cell.value == "") and not src_cell.formula)
                ):
                    continue

                curr_cell = self.model.get_cell(target_r, target_c)
                new_cell = curr_cell.clone() if curr_cell else CellData()

                if is_link:
                    src_abs_r = src_range.min_r + src_i
                    src_abs_c = src_range.min_c + src_j
                    origin = src_sheet if src_sheet is not None else self.model
                    sheet_ref = quote_sheet(origin.name) + "!"
                    ref_str = cell_name(src_abs_r, src_abs_c, False, False)
                    new_cell.formula = f"={sheet_ref}{ref_str}"
                    new_cell.value = None
                    self.model.set_cell(target_r, target_c, new_cell)
                    continue

                if what == "comments":
                    continue  # pasted below from the copied comments

                if what == "validation":
                    src_abs_r = src_range.min_r + src_i
                    src_abs_c = src_range.min_c + src_j
                    origin = src_sheet if src_sheet is not None else self.model
                    dv = origin.get_validation_at(src_abs_r, src_abs_c)
                    pasted_dv.append(((target_r, target_c), dv))
                    continue

                if take_val or take_formula:
                    src_v = src_cell.value if src_cell else None
                    src_f = src_cell.formula if (src_cell and take_formula) else None

                    if src_f is not None:
                        src_abs_r = src_range.min_r + src_i
                        src_abs_c = src_range.min_c + src_j
                        if transpose:
                            src_f = transpose_formula(
                                src_f, src_abs_r, src_abs_c, target_r, target_c
                            )
                        else:
                            shift_r = target_r - src_abs_r
                            shift_c = target_c - src_abs_c
                            src_f = translate(src_f, shift_r, shift_c)

                    if op != "none":
                        cur_v = curr_cell.value if curr_cell else None
                        base_num = to_num(cur_v)
                        val_num = to_num(src_v)

                        if base_num is not None and val_num is not None:
                            if op == "add":
                                src_v = base_num + val_num
                            elif op == "sub":
                                src_v = base_num - val_num
                            elif op == "mul":
                                src_v = base_num * val_num
                            elif op == "div":
                                if val_num == 0:
                                    src_v = "#DIV/0!"
                                else:
                                    if (
                                        isinstance(base_num, int)
                                        and isinstance(val_num, int)
                                        and base_num % val_num == 0
                                    ):
                                        src_v = base_num // val_num
                                    else:
                                        src_v = base_num / val_num
                        elif val_num is not None and val_num == 0 and op == "div":
                            src_v = "#DIV/0!"

                        src_f = None

                    new_cell.value = src_v
                    new_cell.formula = src_f

                if take_format:
                    # Every format attribute: wrap, indent, strike, rotation, pattern,
                    # shrink, protection... (L26); borders unless excluded.
                    copy_cell_format(
                        src_cell, new_cell, borders=what not in ("noBorders", "allExceptBorders")
                    )

                if take_nf and src_cell is not None:
                    new_cell.format_code = src_cell.format_code

                self.model.set_cell(target_r, target_c, new_cell)

        # Merges
        copied_merges = self._internal_clipboard.get("merges", [])
        if copied_merges and (
            what in ("all", "formats", "allTheme", "noBorders", "allExceptBorders")
        ):
            new_merges = list(self.model.merges)
            for r0 in range(start_r, start_r + tile_h, dest_h):
                for c0 in range(start_c, start_c + tile_w, dest_w):
                    for m in copied_merges:
                        if transpose:
                            rect = (r0 + m["c1"], c0 + m["r1"], r0 + m["c2"], c0 + m["r2"])
                        else:
                            rect = (r0 + m["r1"], c0 + m["c1"], r0 + m["r2"], c0 + m["c2"])
                        # Pasted merges replace the ones they overlap (model stores tuples).
                        new_merges = [
                            old
                            for old in new_merges
                            if old[2] < rect[0]
                            or old[0] > rect[2]
                            or old[3] < rect[1]
                            or old[1] > rect[3]
                        ]
                        new_merges.append(rect)
            self.model.merges = new_merges

        # Comments
        copied_comments = self._internal_clipboard.get("comments", {})
        if copied_comments and (what in ("all", "comments")):
            for (ci, cj), cm in copied_comments.items():
                for r0 in range(start_r, start_r + tile_h, dest_h):
                    for c0 in range(start_c, start_c + tile_w, dest_w):
                        if transpose:
                            target_cr = r0 + cj
                            target_cc = c0 + ci
                        else:
                            target_cr = r0 + ci
                            target_cc = c0 + cj
                        self.model.set_comment(
                            target_cr, target_cc, cm.text, cm.author, cm.visible, cm.source
                        )

        if what == "validation":
            self._paste_validation(pasted_dv)

        self.selection.select_cell(start_r, start_c)
        if tile_h > 1 or tile_w > 1:
            self.selection.extend_to(start_r + tile_h - 1, start_c + tile_w - 1)

        self._recalculate_workbook()
        self._commit_undo(before_state, action="paste_special")
        self.viewport().update()

    def _move_block(self, src: SelectionRange, to: SelectionRange) -> bool:
        """Drag-move: the block and everything pointing at it moves (one undo step)."""
        from atboffice.modules.spreadsheet.models import structure

        rect = (src.min_r, src.min_c, src.max_r, src.max_c)
        ok = self.structural_edit(
            "move",
            lambda wb: structure.move_cells(wb, self.model, rect, self.model, to.min_r, to.min_c),
        )
        if ok:
            self.selection.select_cell(to.min_r, to.min_c)
            self.selection.extend_to(to.max_r, to.max_c)
            self.viewport().update()
        return ok

    def _paste_validation(self, pasted: list[tuple[tuple[int, int], Any]]) -> None:
        """Paste Special > Validation: each target cell takes its source cell's rule.

        Existing rules give up the target cells; rules over huge ranges (whole
        columns) are left alone and the pasted rule, placed last, wins.
        """
        import copy as _copy

        targets = {pos for pos, _ in pasted}
        kept = []
        for dv in self.model.data_validations:
            area = sum((r2 - r1 + 1) * (c2 - c1 + 1) for r1, c1, r2, c2 in dv.ranges)
            if area > 100_000:
                kept.append(dv)
                continue
            cells = {
                (r, c)
                for r1, c1, r2, c2 in dv.ranges
                for r in range(r1, r2 + 1)
                for c in range(c1, c2 + 1)
            }
            if not cells & targets:
                kept.append(dv)
                continue
            rest = sorted(cells - targets)
            if rest:
                trimmed = _copy.deepcopy(dv)
                trimmed.ranges = [(r, c, r, c) for r, c in rest]
                trimmed.sqref = " ".join(cell_name(r, c) for r, c in rest)
                kept.append(trimmed)
        groups: dict[int, tuple[Any, list[tuple[int, int]]]] = {}
        for pos, dv in pasted:
            if dv is not None:
                groups.setdefault(id(dv), (dv, []))[1].append(pos)
        new_rules = []
        for dv, cells_list in groups.values():
            new_dv = _copy.deepcopy(dv)
            new_dv.ranges = [(r, c, r, c) for r, c in cells_list]
            new_dv.sqref = " ".join(cell_name(r, c) for r, c in cells_list)
            new_rules.append(new_dv)
        self.model.data_validations = kept + new_rules

    def clear_contents(self) -> None:
        """Clear values and formulas in the current selection with sparse optimization."""
        if self.guard_protect(cell_edit=True):
            return
        if (
            self.object_layer is not None
            and getattr(self.object_layer, "selected_object", None) is not None
        ):
            self.object_layer.delete_selected()
            return
        if self.guard_pivot_table():
            return

        model = self.model
        anchors = {
            (r, c)
            for (r, c), cell in model.cells.items()
            if cell.formula and any(rg.contains(r, c) for rg in self.selection.ranges)
        }
        # Cells spilled from a cleared anchor are cleared with it.
        spilled = list(self.selection.ranges)
        for (r, c), cell in model.cells.items():
            if cell.spill_origin in anchors:
                spilled.append(SelectionRange(r, c, r, c))
        changed: list[tuple[int, int]] = []
        with self.undoable_edit("clear_contents", scope=spilled):
            for (r, c), cell in list(model.cells.items()):
                in_sel = any(rg.contains(r, c) for rg in self.selection.ranges)
                if not in_sel and cell.spill_origin not in anchors:
                    continue
                if cell.value is None and not cell.formula and cell.spill_origin is None:
                    continue
                cell.value = None
                cell.formula = None
                cell.cached_value = None
                cell.spill_origin = None
                model.dirty = True
                changed.append((r, c))
            workbook = getattr(self, "workbook", None)
            if changed and workbook is not None and hasattr(workbook, "recalculate_cells"):
                workbook.recalculate_cells(model.name, changed)
        self.viewport().update()

    def _holds_data(
        self,
        to_range: SelectionRange,
        except_range: SelectionRange | None = None,
    ) -> bool:
        """Check if any cell in to_range outside except_range holds a value or formula."""
        for r in range(to_range.min_r, to_range.max_r + 1):
            for c in range(to_range.min_c, to_range.max_c + 1):
                if except_range is not None and except_range.contains(r, c):
                    continue
                cell = self.model.get_cell(r, c)
                if cell is not None and (cell.value is not None or cell.formula is not None):
                    return True
        return False

    def move_range(
        self,
        src: SelectionRange,
        to: SelectionRange,
        copy: bool = False,
    ) -> bool:
        """Move or copy cell range src to to.

        Handles formulas, merges, comments, confirmation, and undo.
        """
        if self.guard_protect(cell_edit=True):
            return False

        if (
            src.min_r == to.min_r
            and src.min_c == to.min_c
            and src.max_r == to.max_r
            and src.max_c == to.max_c
        ):
            return True

        touched = [(to.min_r, to.min_c, to.max_r, to.max_c)]
        if not copy:
            touched.append((src.min_r, src.min_c, src.max_r, src.max_c))
        if self.guard_pivot_table(touched):
            return False

        # Overwrite confirmation check
        except_rg = None if copy else src
        if self._holds_data(to, except_rg):
            ret = QMessageBox.question(
                self,
                safe_tr("ATBOffice Ledger"),
                safe_tr("是否替换目标单元格内容？"),
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ret != QMessageBox.StandardButton.Ok:
                return False

        if not copy:
            return self._move_block(src, to)

        # Snapshot state for undo/redo
        before_cells = {k: v.clone() for k, v in self.model.cells.items()}
        before_merges = list(self.model.merges)
        before_comments = (
            {k: CellComment(**v.__dict__) for k, v in self.model.comments.items()}
            if hasattr(self.model, "comments")
            else {}
        )
        before_sel = self.selection.snapshot()

        dr = to.min_r - src.min_r
        dc = to.min_c - src.min_c

        # Snapshot source cells
        src_cells: dict[tuple[int, int], CellData | None] = {}
        for r in range(src.min_r, src.max_r + 1):
            for c in range(src.min_c, src.max_c + 1):
                cl = self.model.get_cell(r, c)
                src_cells[(r - src.min_r, c - src.min_c)] = cl.clone() if cl else None

        # Snapshot source merges
        src_merges: list[tuple[int, int, int, int]] = [
            (
                m[0] - src.min_r,
                m[1] - src.min_c,
                m[2] - src.min_r,
                m[3] - src.min_c,
            )
            for m in self.model.merges
            if (m[0] >= src.min_r and m[2] <= src.max_r and m[1] >= src.min_c and m[3] <= src.max_c)
        ]

        # Snapshot source comments
        src_comments: dict[tuple[int, int], Any] = {}
        if hasattr(self.model, "comments"):
            for (r, c), cm in self.model.comments.items():
                if src.min_r <= r <= src.max_r and src.min_c <= c <= src.max_c:
                    src_comments[(r - src.min_r, c - src.min_c)] = cm

        # Remove merges overlapping destination
        self.model.merges = [
            m
            for m in self.model.merges
            if not (
                max(m[0], to.min_r) <= min(m[2], to.max_r)
                and max(m[1], to.min_c) <= min(m[3], to.max_c)
            )
        ]
        # Write cells to destination with translated formulas
        for (dr_i, dc_j), cell in src_cells.items():
            tr = to.min_r + dr_i
            tc = to.min_c + dc_j
            if cell is not None:
                new_cell = cell.clone()
                if new_cell.formula:
                    new_cell.formula = translate(new_cell.formula, dr, dc)
                self.model.set_cell(tr, tc, new_cell)
            else:
                self.model.set_cell(tr, tc, CellData())
        # Replicate merges
        for sm in src_merges:
            self.model.merges.append(
                (
                    to.min_r + sm[0],
                    to.min_c + sm[1],
                    to.min_r + sm[2],
                    to.min_c + sm[3],
                )
            )
        # Replicate comments
        if hasattr(self.model, "set_comment"):
            for (dr_i, dc_j), cm in src_comments.items():
                self.model.set_comment(
                    to.min_r + dr_i,
                    to.min_c + dc_j,
                    text=cm.text,
                    author=cm.author,
                    visible=cm.visible,
                    source=cm.source,
                )

        # Update selection
        self.selection.select_cell(to.min_r, to.min_c)
        self.selection.extend_to(to.max_r, to.max_c)

        # Record in undo stack
        after_cells = {k: v.clone() for k, v in self.model.cells.items()}
        after_merges = list(self.model.merges)
        after_comments = (
            {k: CellComment(**v.__dict__) for k, v in self.model.comments.items()}
            if hasattr(self.model, "comments")
            else {}
        )
        after_sel = self.selection.snapshot()

        self._record_entry(
            {
                "before_cells": before_cells,
                "before_merges": before_merges,
                "before_comments": before_comments,
                "before_sel": before_sel,
                "after_cells": after_cells,
                "after_merges": after_merges,
                "after_comments": after_comments,
                "after_sel": after_sel,
            }
        )
        self._recalculate_after(())  # the recorded cells
        self.viewport().update()
        return True
