# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger window: Formatting toolbar, cell formats, borders and the Format Painter."""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtWidgets import QComboBox, QMessageBox

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.cell_format import copy_cell_format
from atboffice.modules.spreadsheet.models.sheet_model import (
    BorderStyle,
    CellData,
)
from atboffice.ui.components.ribbon_bar import refresh_mirrored_combos
from atboffice.ui.shell.format_painter import PainterClicks, painter_step
from atboffice.ui.shell.ledger_common import (
    _cell_edit,
)

# Currency style of the Formatting toolbar per UI language (issue 608, L42).
_CURRENCY_FORMATS = {
    "zh-CN": '"¥"#,##0.00',
    "zh-Hant": '"NT$"#,##0.00',
    "ja": '"¥"#,##0',
    "ko": '"₩"#,##0',
    "ru": '#,##0.00 "₽"',
    "de": '#,##0.00 "€"',
    "fr": '#,##0.00 "€"',
    "es": '#,##0.00 "€"',
}


def locale_currency_format(locale: str | None = None) -> str:
    """Number format of the Currency Style button for the UI language."""
    if locale is None:
        from atboffice.core.i18n import get_i18n_manager

        locale = get_i18n_manager().current_locale
    return _CURRENCY_FORMATS.get(str(locale), "$#,##0.00")


_FONT_SIZE_STEPS: tuple[float, ...] = (
    8,
    9,
    10,
    11,
    12,
    14,
    16,
    18,
    20,
    22,
    24,
    26,
    28,
    36,
    48,
    72,
)

NUMBER_FORMAT_PRESETS: tuple[tuple[str, str | None], ...] = (
    ("常规", "General"),
    ("数字", "0.00"),
    ("货币", None),
    ("会计专用", '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)'),
    ("短日期", "yyyy-mm-dd"),
    ("时间", "hh:mm:ss"),
    ("百分比", "0.00%"),
    ("文本", "@"),
)


def parse_font_size(text: str | None) -> float | int | None:
    """A typed font size: 1-409 pt in half points (10.5 is valid, like Excel)."""
    try:
        pt = float(str(text).strip())
    except (ValueError, TypeError):
        return None
    if not 1 <= pt <= 409:
        return None
    pt = round(pt * 2) / 2
    return int(pt) if pt.is_integer() else pt


def font_size_text(size: float | None) -> str:
    """Font size as the size combo shows it (10, 10.5)."""
    return f"{float(size or 10):g}"


class LedgerFormattingMixin:
    """Formatting toolbar state and commands, number formats, borders and the Format Painter."""

    def _get_selected_cell_range(self) -> tuple[int, int, int, int]:
        sel = self.spreadsheet_view.selection
        pr = sel.primary_range
        if pr is not None:
            return (pr.min_r, pr.min_c, pr.max_r, pr.max_c)
        box = sel.bounding_box
        if box:
            return (box.top, box.left, box.bottom, box.right)
        r, c = sel.active_cell
        return (r, c, r, c)

    def selection_params(self) -> dict[str, Any]:
        """The selected cells as a command's ``sheet`` and ``range`` parameters."""
        from atboffice.modules.spreadsheet.commands._common import a1

        return {
            "sheet": self.spreadsheet_view.model.name,
            "range": a1(self._get_selected_cell_range()),
        }

    def _sync_formatting_toolbar_states(self) -> None:
        """Synchronize toolbar toggle buttons, combos, and status to the active cell format."""
        sel = self.spreadsheet_view.selection
        r, c = sel.active_cell
        model = self.spreadsheet_view.model
        cell = model.get_cell(r, c)
        if cell is None:
            cell = CellData()

        act_bold = self.action_registry.get_action("bold")
        if act_bold:
            act_bold.setChecked(bool(cell.bold))

        act_italic = self.action_registry.get_action("italic")
        if act_italic:
            act_italic.setChecked(bool(cell.italic))

        act_underline = self.action_registry.get_action("underline")
        if act_underline:
            act_underline.setChecked(bool(cell.underline))

        eff_h = cell.get_effective_align_h()
        is_left = eff_h == "left"
        is_center = eff_h == "center"
        is_right = eff_h == "right"

        act_left = self.action_registry.get_action("alignLeft")
        if act_left:
            act_left.setChecked(is_left)

        act_center = self.action_registry.get_action("alignCenter")
        if act_center:
            act_center.setChecked(is_center)

        act_right = self.action_registry.get_action("alignRight")
        if act_right:
            act_right.setChecked(is_right)

        act_merge = self.action_registry.get_action("mergeCenter")
        if act_merge:
            act_merge.setChecked(model.is_merged(r, c))

        eff_v = cell.get_effective_align_v()
        for aid, target_v in (
            ("alignTop", "top"),
            ("alignMiddle", "center"),
            ("alignBottom", "bottom"),
        ):
            act_v = self.action_registry.get_action(aid)
            if act_v:
                act_v.setChecked(eff_v == target_v)

        act_wrap = self.action_registry.get_action("wrapText")
        if act_wrap:
            act_wrap.setChecked(bool(cell.wrap_text))

        num_combo = getattr(self, "num_format_combo", None)
        if num_combo is not None:
            fmt_label = self._number_format_label_for_code(cell.format_code)
            if num_combo.currentText() != fmt_label:
                num_combo.setCurrentText(fmt_label)

        fmt_tb = self.toolbars.get("formatting")
        if fmt_tb:
            # Refresh even for default/empty values so the combos never go stale.
            font_combo = fmt_tb.findChild(QComboBox, "Ledger_FontCombo")
            if font_combo:
                font_combo.blockSignals(True)
                font_combo.setCurrentText(cell.font_family or "")
                font_combo.blockSignals(False)
                refresh_mirrored_combos(font_combo)

            size_combo = fmt_tb.findChild(QComboBox, "Ledger_SizeCombo")
            if size_combo:
                size_combo.blockSignals(True)
                size_combo.setCurrentText(font_size_text(cell.font_size))
                size_combo.blockSignals(False)
                refresh_mirrored_combos(size_combo)

        act_total = self.action_registry.get_action("totalRow")
        if act_total:
            act_total.setChecked(bool(getattr(self, "_total_row_active", False)))

        act_fp = self.action_registry.get_action("formatPainter")
        if act_fp:
            act_fp.setChecked(bool(getattr(self, "_format_painter_active", False)))

    @_cell_edit("format", scope="selection")
    def _apply_font_family(self, family: str) -> None:
        if not family:
            return
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        model.format_range(
            r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "font_family", family)
        )
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def _apply_font_size(self, size_str: str) -> None:
        pt = parse_font_size(size_str)
        if pt is None:
            return
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "font_size", pt))
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @staticmethod
    def _sync_zoom_combo(combo: QComboBox, zoom: float) -> None:
        """Show ``zoom`` in the zoom combo without re-applying it."""
        text = f"{round(zoom * 100)}%"
        if combo.currentText() == text:
            return
        combo.blockSignals(True)
        try:
            combo.setCurrentText(text)
        finally:
            combo.blockSignals(False)

    def show_zoom_dialog(self) -> None:
        """View > Zoom: pick a sheet zoom level (or fit the selection)."""
        from PySide6.QtWidgets import QInputDialog

        presets = ["200%", "100%", "75%", "50%", "25%", safe_tr("选定区域")]
        grid = getattr(self.spreadsheet_view, "grid", None)
        current = f"{round(float(getattr(grid, 'zoom', 1.0) or 1.0) * 100)}%"
        if current not in presets:
            presets.insert(0, current)
        text, ok = QInputDialog.getItem(
            self, safe_tr("显示比例"), safe_tr("缩放到:"), presets, presets.index(current), True
        )
        if ok and text:
            self._apply_zoom(text)

    def _apply_zoom(self, zoom_text: str) -> None:
        if zoom_text.strip() in ("选定区域", safe_tr("选定区域"), "Selection"):
            commands = getattr(self, "ledger_commands", None)
            if commands is not None:
                commands.zoom_to_selection()
            return
        clean = zoom_text.replace("%", "").strip()
        try:
            val = float(clean) / 100.0
            if hasattr(self.spreadsheet_view, "grid") and hasattr(
                self.spreadsheet_view.grid, "set_zoom"
            ):
                self.spreadsheet_view.grid.set_zoom(val)
        except (ValueError, TypeError):
            pass  # Not a percentage: the zoom stays as it is.

    def _toggle_bold(self) -> None:
        """Toggle bold formatting on selected cells (``ledger.format.font``)."""
        model = self.spreadsheet_view.model
        active_cell = model.get_cell(*self.spreadsheet_view.selection.active_cell) or CellData()
        new_val = not active_cell.bold
        if self.run_ledger_command(
            "ledger.format.font", {**self.selection_params(), "bold": new_val}
        ):
            if self.act_bold:
                self.act_bold.setChecked(new_val)

    def _toggle_italic(self) -> None:
        """Toggle italic formatting on selected cells (``ledger.format.font``)."""
        model = self.spreadsheet_view.model
        active_cell = model.get_cell(*self.spreadsheet_view.selection.active_cell) or CellData()
        new_val = not active_cell.italic
        if self.run_ledger_command(
            "ledger.format.font", {**self.selection_params(), "italic": new_val}
        ):
            if self.act_italic:
                self.act_italic.setChecked(new_val)

    def _toggle_underline(self) -> None:
        """Toggle underline formatting on selected cells (``ledger.format.font``)."""
        model = self.spreadsheet_view.model
        active_cell = model.get_cell(*self.spreadsheet_view.selection.active_cell) or CellData()
        new_val = not active_cell.underline
        if self.run_ledger_command(
            "ledger.format.font", {**self.selection_params(), "underline": new_val}
        ):
            if self.act_underline:
                self.act_underline.setChecked(new_val)

    @_cell_edit("format", scope="selection")
    def step_font_size(self, direction: int) -> None:
        """Increase (+1) or decrease (-1) font size of selected cells along Office steps."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        sel_r, sel_c = self.spreadsheet_view.selection.active_cell
        active = model.get_cell(sel_r, sel_c)
        cur = float((active.font_size if active else None) or model.default_font_size or 10)
        if direction > 0:
            nxt = next((s for s in _FONT_SIZE_STEPS if s > cur + 1e-6), min(409.0, cur + 2.0))
        else:
            nxt = next(
                (s for s in reversed(_FONT_SIZE_STEPS) if s < cur - 1e-6),
                max(1.0, cur - 1.0),
            )
        val: int | float = int(nxt) if float(nxt).is_integer() else float(nxt)
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "font_size", val))
        self.spreadsheet_view.grid.viewport().update()
        self._sync_formatting_toolbar_states()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def set_vertical_alignment(self, align: str) -> None:
        """Set vertical text alignment ('top', 'center', 'bottom') for selected cells."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "align_v", align))
        self.spreadsheet_view.grid.viewport().update()
        self._sync_formatting_toolbar_states()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def toggle_wrap_text(self) -> None:
        """Toggle line wrapping for selected cells."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        r, c = self.spreadsheet_view.selection.active_cell
        active = model.get_cell(r, c)
        new_val = not bool(active and active.wrap_text)
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "wrap_text", new_val))
        self.spreadsheet_view.grid.viewport().update()
        self._sync_formatting_toolbar_states()
        self.set_modified(True)

    def _number_format_label_for_code(self, code: str | None) -> str:
        """Return localized combo label matching an Excel number format code."""
        if not code or code == "General":
            return safe_tr("常规")
        if code in (locale_currency_format(), "$#,##0.00"):
            return safe_tr("货币")
        for label, preset_code in NUMBER_FORMAT_PRESETS:
            if preset_code == code:
                return safe_tr(label)
        if "%" in code:
            return safe_tr("百分比")
        if code == "@":
            return safe_tr("文本")
        return code

    def _apply_number_format_label(self, label: str) -> None:
        """Apply a number format chosen from the Ribbon Number Format combo."""
        text = label.strip()
        if not text:
            return
        for raw_label, code in NUMBER_FORMAT_PRESETS:
            if text in (raw_label, safe_tr(raw_label)):
                target_code = locale_currency_format() if code is None else code
                self.apply_number_format(target_code)
                self._sync_formatting_toolbar_states()
                return
        self.apply_number_format(text)
        self._sync_formatting_toolbar_states()

    def set_horizontal_alignment(self, align: str) -> None:
        """Set horizontal text alignment for selected cells (``ledger.format.alignment``)."""
        if self.run_ledger_command(
            "ledger.format.alignment", {**self.selection_params(), "horizontal": align}
        ):
            self._sync_formatting_toolbar_states()

    @_cell_edit("format", scope="selection")
    def change_cell_indent(self, delta: int) -> None:
        """Increase or decrease cell text indentation level."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model

        def indent(cell: CellData, _r: int, _c: int) -> None:
            cell.indent = max(0, (cell.indent or 0) + delta)

        model.format_range(r1, c1, r2, c2, indent)
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("merge", scope="selection")
    def toggle_merge_and_center(self) -> None:
        """Toggle merge and center formatting on selected cell range."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        act_merge = self.action_registry.get_action("mergeCenter")

        def overlaps(m: tuple[int, int, int, int]) -> bool:
            return not (m[2] < r1 or m[0] > r2 or m[3] < c1 or m[1] > c2)

        if any(overlaps(m) for m in model.merges):
            model.merges = [m for m in model.merges if not overlaps(m)]
            if act_merge:
                act_merge.setChecked(False)
        else:
            if r1 != r2 or c1 != c2:
                # Excel keeps only the top-left value of a merge: warn first (L42).
                filled = [
                    (r, c)
                    for (r, c), cell in model.cells.items()
                    if r1 <= r <= r2
                    and c1 <= c <= c2
                    and (r, c) != (r1, c1)
                    and (cell.formula or cell.value not in (None, ""))
                ]
                if filled:
                    answer = QMessageBox.warning(
                        self,
                        safe_tr("合并及居中"),
                        safe_tr("选定区域包含多重数值。合并到一个单元格后只能保留最左上角的数据。"),
                        QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Ok,
                    )
                    if answer != QMessageBox.StandardButton.Ok:
                        return False
                    for key in filled:
                        cell = model.cells[key]
                        cell.value, cell.formula, cell.cached_value, cell.rich_runs = (
                            None,
                            None,
                            None,
                            None,
                        )
                model.add_merge(r1, c1, r2, c2)
                model.format_range(
                    r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "align_h", "center")
                )
                if act_merge:
                    act_merge.setChecked(True)

        self.spreadsheet_view.grid.viewport().update()
        self._sync_formatting_toolbar_states()
        self.set_modified(True)

    def apply_number_format(self, format_code: str) -> None:
        """Apply number formatting code to selected cells (``ledger.format.number_format``)."""
        self.run_ledger_command(
            "ledger.format.number_format", {**self.selection_params(), "format_code": format_code}
        )

    @staticmethod
    def _adjust_format_decimals(fmt: str | None, delta: int) -> str:
        """Adjust the number of decimal places in a number formatting code."""
        if not fmt or fmt == "General":
            if delta > 0:
                return "0." + "0" * delta
            return "General"

        m = re.search(r"\.(0+)", fmt)
        if m:
            cur_dec = len(m.group(1))
            new_dec = max(0, cur_dec + delta)
            if new_dec == 0:
                return fmt[: m.start()] + fmt[m.end() :]
            return fmt[: m.start()] + "." + ("0" * new_dec) + fmt[m.end() :]
        if delta > 0:
            if "%" in fmt:
                return fmt.replace("%", "." + ("0" * delta) + "%")
            return fmt + "." + ("0" * delta)
        return fmt

    @_cell_edit("format", scope="selection")
    def change_decimal_places(self, delta: int) -> None:
        """Increase or decrease visible decimal places for selected cells."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model

        def decimals(cell: CellData, _r: int, _c: int) -> None:
            cell.format_code = self._adjust_format_decimals(cell.format_code or "General", delta)

        model.format_range(r1, c1, r2, c2, decimals)
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def apply_border_preset(self, preset: str) -> None:
        """Apply predefined border style preset to selected cell range."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model

        color = getattr(self, "last_border_color", None)
        # Borders toolbar Line Style (issue 606): the line drawn by the presets and pen.
        thin = BorderStyle(style=getattr(self, "last_border_style", "thin"), color=color)
        thick = BorderStyle(style="medium", color=color)
        double = BorderStyle(style="double", color=color)

        def border(cell: CellData, r: int, c: int) -> None:
            if preset == "none":
                cell.border_top = None
                cell.border_bottom = None
                cell.border_left = None
                cell.border_right = None
            elif preset == "all":
                cell.border_top = thin
                cell.border_bottom = thin
                cell.border_left = thin
                cell.border_right = thin
            elif preset == "outline":
                if r == r1:
                    cell.border_top = thin
                if r == r2:
                    cell.border_bottom = thin
                if c == c1:
                    cell.border_left = thin
                if c == c2:
                    cell.border_right = thin
            elif preset in ("thickOutline", "thickBox", "thick_box"):
                if r == r1:
                    cell.border_top = thick
                if r == r2:
                    cell.border_bottom = thick
                if c == c1:
                    cell.border_left = thick
                if c == c2:
                    cell.border_right = thick
            elif preset == "bottom":
                if r == r2:
                    cell.border_bottom = thin
            elif preset == "thickBottom":
                if r == r2:
                    cell.border_bottom = thick
            elif preset in ("bottomDouble", "bottom_double", "doubleBottom"):
                if r == r2:
                    cell.border_bottom = double
            elif preset == "top":
                if r == r1:
                    cell.border_top = thin
            elif preset == "left":
                if c == c1:
                    cell.border_left = thin
            elif preset == "right":
                if c == c2:
                    cell.border_right = thin

        model.format_range(r1, c1, r2, c2, border)
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    def set_border_pen(self, mode: str | None) -> None:
        """Borders toolbar Draw Border ("draw") / Erase Border ("erase") mode; None ends it.

        Clicking the active tool again or pressing Esc turns it off (issue 606, L20).
        """
        grid = self.spreadsheet_view.grid
        if mode is not None and grid.border_pen == mode:
            mode = None
        grid.border_pen = mode
        self.action_registry.set_checked("drawBorder", mode == "draw")
        self.action_registry.set_checked("eraseBorder", mode == "erase")
        if mode is None:
            self.statusBar().clearMessage()
        else:
            self.statusBar().showMessage(
                safe_tr("拖动选择要绘制边框的区域")
                if mode == "draw"
                else safe_tr("拖动选择要擦除边框的区域")
            )

    def apply_border_color(self, color: str | None) -> None:
        """Line Color: the colour of borders drawn from now on (existing ones keep theirs)."""
        self.last_border_color = color

    @_cell_edit("format", scope="selection")
    def _apply_font_color(self, color: str) -> None:
        """Apply font color to selected cells."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        fg = None if color == "auto" else color
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "fg_color", fg))
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def _apply_text_rotation(self, rotation: int) -> None:
        """Home > Alignment > Orientation: Excel's ``textRotation`` (0-180, 255 vertical)."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        model.format_range(
            r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "text_rotation", rotation)
        )
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def _apply_cell_style(self, changes: dict[str, Any]) -> None:
        """Home > Styles > Cell Styles: set the style's font and fill on the selection."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model

        def apply(cell: Any, _r: int, _c: int) -> None:
            for name, value in changes.items():
                setattr(cell, name, value)

        model.format_range(r1, c1, r2, c2, apply)
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    @_cell_edit("format", scope="selection")
    def _apply_fill_color(self, color: str) -> None:
        """Apply fill background color to selected cells."""
        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        bg = None if color in ("none", "auto") else color
        model.format_range(r1, c1, r2, c2, lambda cell, _r, _c: setattr(cell, "bg_color", bg))
        self.spreadsheet_view.grid.viewport().update()
        self.set_modified(True)

    def format_cells(self) -> None:
        """Open classic Format Cells dialog for the active spreadsheet grid."""
        if hasattr(self.spreadsheet_view, "grid") and hasattr(
            self.spreadsheet_view.grid, "open_format_cells_dialog"
        ):
            self.spreadsheet_view.grid.open_format_cells_dialog()

    def toggle_format_painter(self, double_click: bool = False) -> None:
        """Click: paint once. Double-click: keep painting until Esc or another click."""
        grid = getattr(self.spreadsheet_view, "grid", None)
        if not grid:
            return

        clicks = getattr(self, "_painter_clicks", None)
        if clicks is None:
            clicks = self._painter_clicks = PainterClicks()
        active = bool(getattr(self, "_format_painter_active", False))
        step = painter_step(clicks, active, bool(getattr(self, "_format_painter_sticky", False)))
        if step == "stop":
            self._cancel_format_painter()
            return
        if step == "sticky":
            self._format_painter_sticky = True
            return

        r1, c1, r2, c2 = self._get_selected_cell_range()
        model = self.spreadsheet_view.model
        # The whole source block is captured and tiled over the target (L26).
        h, w = min(r2 - r1 + 1, 1000), min(c2 - c1 + 1, 1000)
        block = {
            (i, j): (model.get_cell(r1 + i, c1 + j) or CellData()).clone()
            for i in range(h)
            for j in range(w)
        }

        self._format_painter_active = True
        self._format_painter_sticky = bool(double_click)
        self._format_painter_source = {"h": h, "w": w, "cells": block}
        self.action_registry.set_checked("formatPainter", True)

        grid.set_format_painter_armed(self)
        self.statusBar().showMessage(safe_tr("请选择要应用格式的目标单元格或区域"), 5000)

    def _cancel_format_painter(self) -> None:
        """Cancel format painter state without altering any cells."""
        self._format_painter_active = False
        self._format_painter_sticky = False
        self._format_painter_source = None
        self.action_registry.set_checked("formatPainter", False)
        grid = getattr(self.spreadsheet_view, "grid", None)
        if grid:
            grid.set_format_painter_armed(None)
        self.statusBar().clearMessage()

    @_cell_edit("format_painter")
    def apply_format_painter_to_range(self, r1: int, c1: int, r2: int, c2: int) -> None:
        """Apply captured format painter styles to target range."""
        if not getattr(self, "_format_painter_active", False) or not self._format_painter_source:
            return
        model = self.spreadsheet_view.model
        grid = getattr(self.spreadsheet_view, "grid", None)
        src = self._format_painter_source
        h, w, block = src["h"], src["w"], src["cells"]
        if r1 == r2 and c1 == c2:
            r2, c2 = r1 + h - 1, c1 + w - 1  # one click paints a block the source's size

        def paint(cell: CellData, r: int, c: int) -> None:
            copy_cell_format(block.get(((r - r1) % h, (c - c1) % w)), cell)

        model.format_range(r1, c1, r2, c2, paint)

        if grid:
            grid.viewport().update()
        self.set_modified(True)

        if not getattr(self, "_format_painter_sticky", False):
            self._cancel_format_painter()
