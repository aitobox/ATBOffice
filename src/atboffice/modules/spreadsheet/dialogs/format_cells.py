# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Classic 6-tab Format Cells Dialog for ATBOffice Ledger."""

from __future__ import annotations

import dataclasses
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.references import cell_name
from atboffice.modules.spreadsheet.commands.formatting import (
    apply_format_cells,
    borders_from_params,
    borders_to_params,
    delta_from_params,
    delta_to_params,
    parse_rects,
)
from atboffice.modules.spreadsheet.dialogs.tab_alignment import AlignmentTab
from atboffice.modules.spreadsheet.dialogs.tab_border import BorderTab
from atboffice.modules.spreadsheet.dialogs.tab_font import FontTab
from atboffice.modules.spreadsheet.dialogs.tab_number import NumberFormatTab
from atboffice.modules.spreadsheet.dialogs.tab_patterns import PatternsTab
from atboffice.modules.spreadsheet.dialogs.tab_protection import ProtectionTab
from atboffice.modules.spreadsheet.models.selection_model import SelectionModel
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    FormatDelta,
    SheetDataModel,
)


class FormatCellsDialog(QDialog):
    """Excel 2003 Classic 6-Tab Format Cells Dialog.

    :meth:`command_params` is what the dialog sets, as ``ledger.format.cells``
    parameters. With ``apply_on_accept`` False, OK changes nothing and the
    caller runs that command; otherwise OK applies the same parameters to
    ``model`` directly.
    """

    def __init__(
        self,
        target_cell: CellData | None = None,
        model: SheetDataModel | None = None,
        selection: SelectionModel | None = None,
        initial_tab: int = 0,
        parent: QWidget | None = None,
        *,
        apply_on_accept: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("设置单元格格式"))
        self.resize(520, 440)

        self.target_cell = target_cell or CellData()
        self.model = model
        self.selection = selection
        self.apply_on_accept = apply_on_accept

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Tab widget
        self.tab_widget = QTabWidget()

        # Tab 1: Number
        sample_val = self.target_cell.value if self.target_cell.value is not None else 1234.5
        self.tab_number = NumberFormatTab(
            current_format=self.target_cell.format_code,
            sample_value=sample_val,
        )
        self.tab_widget.addTab(self.tab_number, safe_tr("数字"))

        # Tab 2: Alignment
        is_merged = self._selection_merge_state()

        self.tab_alignment = AlignmentTab(
            align_h=self.target_cell.align_h,
            align_v=self.target_cell.align_v,
            indent=self.target_cell.indent,
            wrap_text=self.target_cell.wrap_text,
            shrink_to_fit=self.target_cell.shrink_to_fit,
            text_rotation=self.target_cell.text_rotation,
            text_direction=self.target_cell.text_direction,
            merged=is_merged,
        )
        self.tab_widget.addTab(self.tab_alignment, safe_tr("对齐"))

        # Tab 3: Font
        self.tab_font = FontTab(
            font_family=self.target_cell.font_family,
            font_size=self.target_cell.font_size,
            bold=self.target_cell.bold,
            italic=self.target_cell.italic,
            underline_style=self.target_cell.underline_style,
            strike=self.target_cell.strike,
            vert_align=self.target_cell.vert_align,
            fg_color=self.target_cell.fg_color,
        )
        self.tab_widget.addTab(self.tab_font, safe_tr("字体"))

        # Tab 4: Border
        borders = {
            "top": self.target_cell.border_top,
            "bottom": self.target_cell.border_bottom,
            "left": self.target_cell.border_left,
            "right": self.target_cell.border_right,
            "diag_up": self.target_cell.border_diag_up,
            "diag_down": self.target_cell.border_diag_down,
        }
        self.tab_border = BorderTab(borders=borders)
        self.tab_widget.addTab(self.tab_border, safe_tr("边框"))

        # Tab 5: Patterns
        self.tab_patterns = PatternsTab(
            bg_color=self.target_cell.bg_color,
            pattern=self.target_cell.pattern,
            pattern_color=self.target_cell.pattern_color,
        )
        self.tab_widget.addTab(self.tab_patterns, safe_tr("图案"))

        # Tab 6: Protection
        self.tab_protection = ProtectionTab(
            locked=self.target_cell.locked,
            hidden=self.target_cell.hidden,
        )
        self.tab_widget.addTab(self.tab_protection, safe_tr("保护"))

        self.tab_widget.setCurrentIndex(max(0, min(5, initial_tab)))
        layout.addWidget(self.tab_widget)

        # OK / Cancel Buttons
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.retranslate_ui()
        # What the dialog showed when it opened: only fields that differ are applied.
        self._initial_delta = self.get_delta()
        self._initial_merge = self.tab_alignment.check_merge.checkState()

    def _selection_merge_state(self) -> bool | None:
        """True when every selected range is exactly one merge, False when none
        touches a merge, None (mixed) otherwise."""
        if not self.model or not self.selection:
            return False
        merges = self.model.merges
        exact = touching = 0
        for rg in self.selection.ranges:
            box = (rg.min_r, rg.min_c, rg.max_r, rg.max_c)
            hits = [
                m
                for m in merges
                if not (m[2] < box[0] or m[0] > box[2] or m[3] < box[1] or m[1] > box[3])
            ]
            touching += bool(hits)
            exact += hits == [box]
        n = len(self.selection.ranges)
        if exact == n:
            return True
        return False if touching == 0 else None

    def _on_accept(self) -> None:
        if self.apply_on_accept and self.model and self.selection:
            self.apply_to_selection()
        self.accept()

    def get_delta(self) -> FormatDelta:
        """Extract user configuration from all 6 tabs into a FormatDelta."""
        nf = self.tab_number.get_format_code()
        align = self.tab_alignment.get_alignment()
        fnt = self.tab_font.get_font()
        brd = self.tab_border.get_borders()
        pat = self.tab_patterns.get_patterns()
        prot = self.tab_protection.get_protection()

        return FormatDelta(
            format_code=nf,
            align_h=align["align_h"],
            align_v=align["align_v"],
            indent=align["indent"],
            wrap_text=align["wrap_text"],
            shrink_to_fit=align["shrink_to_fit"],
            text_rotation=align["text_rotation"],
            text_direction=align["text_direction"],
            just_last=align["just_last"],
            font_family=fnt["font_family"],
            font_size=fnt["font_size"],
            bold=fnt["bold"],
            italic=fnt["italic"],
            underline_style=fnt["underline_style"],
            underline=(fnt["underline_style"] != "none"),
            strike=fnt["strike"],
            vert_align=fnt["vert_align"],
            fg_color=fnt["fg_color"],
            border_top=brd.get("top"),
            border_bottom=brd.get("bottom"),
            border_left=brd.get("left"),
            border_right=brd.get("right"),
            border_diag_up=brd.get("diag_up"),
            border_diag_down=brd.get("diag_down"),
            bg_color=pat.get("bg_color"),
            pattern=pat.get("pattern"),
            pattern_color=pat.get("pattern_color"),
            locked=prot.get("locked"),
            hidden=prot.get("hidden"),
        )

    def changed_delta(self) -> FormatDelta:
        """The fields the person changed; the rest stay as each cell has them.

        Borders are applied per position in :meth:`apply_to_selection` and are
        left out here; "No Color" sets ``clear_fill``.
        """
        now = self.get_delta()
        out = FormatDelta()
        skip = {"border_top", "border_bottom", "border_left", "border_right"}
        skip |= {"border_diag_up", "border_diag_down", "clear_borders", "clear_fill"}
        for f in dataclasses.fields(FormatDelta):
            if f.name in skip:
                continue
            value = getattr(now, f.name)
            if value != getattr(self._initial_delta, f.name):
                setattr(out, f.name, value)
        if out.underline_style is None:
            out.underline = None
        out.clear_fill = bool(getattr(self.tab_patterns, "fill_cleared", False))
        return out

    def _merge_choice(self) -> bool | None:
        state = self.tab_alignment.check_merge.checkState()
        if state == self._initial_merge:
            return None  # Merge untouched: leave existing merges alone
        if state == Qt.CheckState.Checked:
            return True
        if state == Qt.CheckState.Unchecked:
            return False
        return None

    def command_params(self) -> dict[str, Any]:
        """The ``ledger.format.cells`` parameters for what the person changed."""
        ranges = self.selection.ranges if self.selection is not None else []
        text = ",".join(
            cell_name(rg.min_r, rg.min_c)
            if (rg.min_r, rg.min_c) == (rg.max_r, rg.max_c)
            else f"{cell_name(rg.min_r, rg.min_c)}:{cell_name(rg.max_r, rg.max_c)}"
            for rg in ranges
        )
        params: dict[str, Any] = {
            "range": text,
            "delta": delta_to_params(self.changed_delta()),
            "borders": borders_to_params(self.tab_border.changed_borders()),
            "clear_borders": bool(self.tab_border.borders_cleared),
            "merge": self._merge_choice(),
        }
        if self.model is not None and getattr(self.model, "name", ""):
            params["sheet"] = self.model.name
        return params

    def apply_to_selection(self) -> None:
        """Apply the changed formatting to every selected cell in SheetDataModel."""
        if not self.model or not self.selection or not self.selection.ranges:
            return
        params = self.command_params()
        apply_format_cells(
            self.model,
            parse_rects(params["range"]),
            delta_from_params(params["delta"]),
            borders_from_params(params["borders"]),
            clear_borders=params["clear_borders"],
            merge=params["merge"],
        )

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("设置单元格格式"))
        self.tab_widget.setTabText(0, safe_tr("数字"))
        self.tab_widget.setTabText(1, safe_tr("对齐"))
        self.tab_widget.setTabText(2, safe_tr("字体"))
        self.tab_widget.setTabText(3, safe_tr("边框"))
        self.tab_widget.setTabText(4, safe_tr("图案"))
        self.tab_widget.setTabText(5, safe_tr("保护"))

        self.tab_number.retranslate_ui()
        self.tab_alignment.retranslate_ui()
        self.tab_font.retranslate_ui()
        self.tab_border.retranslate_ui()
        self.tab_patterns.retranslate_ui()
        self.tab_protection.retranslate_ui()


__all__ = [
    "AlignmentTab",
    "BorderTab",
    "FontTab",
    "FormatCellsDialog",
    "NumberFormatTab",
    "PatternsTab",
    "ProtectionTab",
]
