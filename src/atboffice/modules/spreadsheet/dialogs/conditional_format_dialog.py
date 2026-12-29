# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2003 classic Conditional Formatting Dialog."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.conditional_format import (
    CF_BORDERS,
    CFVO,
    X14_FORMULA_RULE_TYPES,
    CFOp,
    CFRule,
    CFRuleType,
    ColorScaleRule,
    ConditionalFormat,
    DataBarRule,
    IconSetRule,
)

# Rule kinds offered by the dialog (combo userData). Colour scales share one
# CFRuleType but differ in stop count.
KIND_CELL_IS = CFRuleType.CELL_IS.value
KIND_FORMULA = CFRuleType.EXPRESSION.value
KIND_SCALE2 = "colorScale2"
KIND_SCALE3 = "colorScale3"
KIND_DATA_BAR = CFRuleType.DATA_BAR.value
KIND_ICON_SET = CFRuleType.ICON_SET.value

ICON_SET_CHOICES = [
    ("3Arrows", "3 Arrows (Colored)"),
    ("3ArrowsGray", "3 Arrows (Gray)"),
    ("3Flags", "3 Flags"),
    ("3TrafficLights1", "3 Traffic Lights"),
    ("3Signs", "3 Signs"),
    ("3Symbols", "3 Symbols (Circled)"),
    ("4Arrows", "4 Arrows (Colored)"),
    ("4Rating", "4 Ratings"),
    ("4TrafficLights", "4 Traffic Lights"),
    ("5Arrows", "5 Arrows (Colored)"),
    ("5Rating", "5 Ratings"),
    ("5Quarters", "5 Quarters"),
]

if TYPE_CHECKING:
    pass


_EDITABLE_KINDS = {
    KIND_CELL_IS,
    KIND_FORMULA,
    KIND_SCALE2,
    KIND_SCALE3,
    KIND_DATA_BAR,
    KIND_ICON_SET,
}
_RULE_LABELS = {
    "duplicateValues": "重复值",
    "uniqueValues": "唯一值",
    "top10": "前 10 项",
    "aboveAverage": "高于平均值",
    "containsText": "包含文本",
    "notContainsText": "不包含文本",
    "beginsWith": "开头是",
    "endsWith": "结尾是",
    "containsBlanks": "空值",
    "notContainsBlanks": "无空值",
    "containsErrors": "错误",
    "notContainsErrors": "无错误",
    "timePeriod": "发生日期",
}


class ConditionRow(QGroupBox):
    """Single condition rule row in classic Excel 2003 style."""

    def __init__(self, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.bg_color: str | None = None
        self.fg_color: str | None = None
        self.bold: bool = False
        self.italic: bool = False
        self._loaded_cfvos: list[CFVO] | None = None
        self._loaded_data_bar: DataBarRule | None = None
        self._loaded_icon_set: IconSetRule | None = None
        # The rule as loaded: kept whole so fields this row cannot edit survive
        # (duplicate/unique, top 10, above average, text rules, stop if true...).
        self._loaded_rule: CFRule | None = None

        self.setTitle(safe_tr("Condition {0}").format(index + 1))
        layout = QVBoxLayout(self)

        top_layout = QHBoxLayout()
        self.combo_type = QComboBox(self)
        self.combo_type.addItem(safe_tr("Cell Value Is"), KIND_CELL_IS)
        self.combo_type.addItem(safe_tr("Formula Is"), KIND_FORMULA)
        self.combo_type.addItem(safe_tr("2-Color Scale"), KIND_SCALE2)
        self.combo_type.addItem(safe_tr("3-Color Scale"), KIND_SCALE3)
        self.combo_type.addItem(safe_tr("Data Bar"), KIND_DATA_BAR)
        self.combo_type.addItem(safe_tr("Icon Set"), KIND_ICON_SET)

        self.combo_op = QComboBox(self)
        self.combo_op.addItem(safe_tr("between"), CFOp.BETWEEN.value)
        self.combo_op.addItem(safe_tr("not between"), CFOp.NOT_BETWEEN.value)
        self.combo_op.addItem(safe_tr("equal to"), CFOp.EQUAL.value)
        self.combo_op.addItem(safe_tr("not equal to"), CFOp.NOT_EQUAL.value)
        self.combo_op.addItem(safe_tr("greater than"), CFOp.GREATER_THAN.value)
        self.combo_op.addItem(safe_tr("less than"), CFOp.LESS_THAN.value)
        self.combo_op.addItem(safe_tr("greater than or equal to"), CFOp.GREATER_THAN_OR_EQUAL.value)
        self.combo_op.addItem(safe_tr("less than or equal to"), CFOp.LESS_THAN_OR_EQUAL.value)

        self.edit_val1 = QLineEdit(self)
        self.lbl_and = QLabel(safe_tr("and"), self)
        self.edit_val2 = QLineEdit(self)

        top_layout.addWidget(self.combo_type)
        top_layout.addWidget(self.combo_op)
        top_layout.addWidget(self.edit_val1)
        top_layout.addWidget(self.lbl_and)
        top_layout.addWidget(self.edit_val2)
        layout.addLayout(top_layout)

        # Colour scale / data bar / icon set settings
        self.scale_colors: list[str] = ["#F8696B", "#FFEB84", "#63BE7B"]
        self.bar_color: str = "#638EC6"
        visual_layout = QHBoxLayout()
        self.lbl_colors = QLabel(safe_tr("Colors:"), self)
        self.btn_colors: list[QPushButton] = []
        for idx in range(3):
            btn = QPushButton(self)
            btn.setFixedSize(48, 22)
            btn.clicked.connect(lambda _=False, i=idx: self._pick_scale_color(i))
            self.btn_colors.append(btn)
        self.combo_icons = QComboBox(self)
        for set_id, label in ICON_SET_CHOICES:
            self.combo_icons.addItem(safe_tr(label), set_id)
        self.chk_reverse = QCheckBox(safe_tr("Reverse icon order"), self)
        visual_layout.addWidget(self.lbl_colors)
        for btn in self.btn_colors:
            visual_layout.addWidget(btn)
        visual_layout.addWidget(self.combo_icons)
        visual_layout.addWidget(self.chk_reverse)
        visual_layout.addStretch()
        layout.addLayout(visual_layout)
        self._update_color_buttons()

        bottom_layout = QHBoxLayout()
        self.preview_label = QLabel(safe_tr("Preview of format to use:"), self)
        self.preview_box = QLabel(safe_tr("AaBbCcYyZz"), self)
        self.preview_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_box.setFixedSize(140, 26)
        self._update_preview()

        self.btn_format = QPushButton(safe_tr("Format..."), self)
        self.btn_format.clicked.connect(self._on_format_clicked)

        bottom_layout.addWidget(self.preview_label)
        bottom_layout.addWidget(self.preview_box)
        bottom_layout.addStretch()
        self.chk_stop = QCheckBox(safe_tr("如果为真则停止(&S)"), self)
        bottom_layout.addWidget(self.chk_stop)
        bottom_layout.addWidget(self.btn_format)
        layout.addLayout(bottom_layout)

        self.combo_type.currentIndexChanged.connect(self._on_type_changed)
        self.combo_op.currentIndexChanged.connect(self._on_op_changed)
        self._on_type_changed()

    def _on_type_changed(self) -> None:
        kind = self.combo_type.currentData()
        is_cell_is = kind == KIND_CELL_IS
        classic = kind in (KIND_CELL_IS, KIND_FORMULA)
        scale = kind in (KIND_SCALE2, KIND_SCALE3)
        self.combo_op.setVisible(is_cell_is)
        self.edit_val1.setVisible(classic)
        for widget in (self.preview_label, self.preview_box, self.btn_format):
            widget.setVisible(classic)
        self.lbl_colors.setVisible(scale or kind == KIND_DATA_BAR)
        self.btn_colors[0].setVisible(scale or kind == KIND_DATA_BAR)
        self.btn_colors[1].setVisible(scale)
        self.btn_colors[2].setVisible(kind == KIND_SCALE3)
        self.combo_icons.setVisible(kind == KIND_ICON_SET)
        self.chk_reverse.setVisible(kind == KIND_ICON_SET)
        self._update_color_buttons()
        self._on_op_changed()

    def _scale_stops(self) -> list[str]:
        kind = self.combo_type.currentData()
        if kind == KIND_SCALE3:
            return list(self.scale_colors)
        return [self.scale_colors[0], self.scale_colors[2]]

    def _update_color_buttons(self) -> None:
        kind = self.combo_type.currentData() if hasattr(self, "combo_type") else KIND_CELL_IS
        if kind == KIND_DATA_BAR:
            colors = [self.bar_color, self.bar_color, self.bar_color]
        elif kind == KIND_SCALE2:
            colors = [self.scale_colors[0], self.scale_colors[2], self.scale_colors[2]]
        else:
            colors = self.scale_colors
        for btn, col in zip(self.btn_colors, colors, strict=False):
            btn.setStyleSheet(f"background: {col}; border: 1px solid #7F9DB9;")

    def _pick_scale_color(self, index: int) -> None:
        kind = self.combo_type.currentData()
        if kind == KIND_DATA_BAR:
            current = self.bar_color
        elif kind == KIND_SCALE2 and index == 1:
            index = 2
            current = self.scale_colors[2]
        else:
            current = self.scale_colors[index]
        col = QColorDialog.getColor(QColor(current), self, safe_tr("Select Color"))
        if not col.isValid():
            return
        if kind == KIND_DATA_BAR:
            self.bar_color = col.name().upper()
        else:
            self.scale_colors[index] = col.name().upper()
        self._update_color_buttons()

    def _on_op_changed(self) -> None:
        is_cell_is = self.combo_type.currentData() == CFRuleType.CELL_IS.value
        op = self.combo_op.currentData()
        is_between = is_cell_is and op in (CFOp.BETWEEN.value, CFOp.NOT_BETWEEN.value)
        self.lbl_and.setVisible(is_between)
        self.edit_val2.setVisible(is_between)

    def _on_format_clicked(self) -> None:
        dlg = CFFormatDialog(
            fg_color=self.fg_color,
            bg_color=self.bg_color,
            bold=self.bold,
            italic=self.italic,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.fg_color, self.bg_color, self.bold, self.italic = dlg.values()
            self._update_preview()

    def _update_preview(self) -> None:
        bg = self.bg_color or "#FFFFFF"
        fg = self.fg_color or "#000000"
        style = (
            f"border: 1px solid #7F9DB9; background: {bg}; color: {fg}; "
            f"font-weight: {'bold' if self.bold else 'normal'}; "
            f"font-style: {'italic' if self.italic else 'normal'};"
        )
        self.preview_box.setStyleSheet(style)

    def to_rule(self, priority: int = 1) -> CFRule:
        """The rule as edited; a loaded rule of a kind this row cannot edit is kept as is."""
        import copy as _copy

        kind = self.combo_type.currentData()
        loaded = self._loaded_rule
        if loaded is not None and kind not in _EDITABLE_KINDS and kind == loaded.type:
            rule = _copy.deepcopy(loaded)
            rule.bg_color, rule.fg_color = self.bg_color, self.fg_color
            rule.bold, rule.italic = self.bold, self.italic
        else:
            rule = self._build_rule(priority)
        # Still a rule with a formula: it stays where the file has it (#1191).
        if loaded is not None and loaded.x14 and rule.type in X14_FORMULA_RULE_TYPES:
            rule.x14 = True
        rule.x14_source = None  # it may say otherwise now
        rule.priority = priority
        rule.stop_if_true = self.chk_stop.isChecked()
        return rule

    def missing_value_edit(self) -> QLineEdit | None:
        """The value box a "Cell Value Is" condition still needs, or None when complete.

        ``between`` and ``not between`` need both values; Excel refuses a file whose
        rule has only one (issue #778).
        """
        if self.combo_type.currentData() != CFRuleType.CELL_IS.value:
            return None
        if not self.edit_val1.text().strip():
            return self.edit_val1
        op = self.combo_op.currentData()
        if op in (CFOp.BETWEEN.value, CFOp.NOT_BETWEEN.value) and not self.edit_val2.text().strip():
            return self.edit_val2
        return None

    def _build_rule(self, priority: int = 1) -> CFRule:
        kind = self.combo_type.currentData()
        if kind in (KIND_SCALE2, KIND_SCALE3):
            stops = self._scale_stops()
            if self._loaded_cfvos and len(self._loaded_cfvos) == len(stops):
                cfvos = [CFVO(type=v.type, val=v.val, gte=v.gte) for v in self._loaded_cfvos]
            else:
                cfvos = [CFVO(type="min")]
                if kind == KIND_SCALE3:
                    cfvos.append(CFVO(type="percentile", val=50))
                cfvos.append(CFVO(type="max"))
            return CFRule(
                type=CFRuleType.COLOR_SCALE.value,
                priority=priority,
                color_scale=ColorScaleRule(cfvos=cfvos, colors=stops),
            )
        if kind == KIND_DATA_BAR:
            base = self._loaded_data_bar
            if base is not None:
                cfvos = (
                    [CFVO(type=v.type, val=v.val, gte=v.gte) for v in base.cfvos]
                    if base.cfvos
                    else [CFVO(type="min"), CFVO(type="max")]
                )
                color_spec = base.color_spec if self.bar_color == base.color else None
                db = DataBarRule(
                    cfvos=cfvos,
                    color=self.bar_color,
                    color_spec=color_spec,
                    neg_color=base.neg_color,
                    min_len=base.min_len,
                    max_len=base.max_len,
                    show_value=base.show_value,
                    gradient=base.gradient,
                    border=base.border,
                    border_color=base.border_color,
                    axis_position=base.axis_position,
                    axis_color=base.axis_color,
                    neg_border_color=base.neg_border_color,
                    neg_same_as_pos=base.neg_same_as_pos,
                    neg_border_same_as_pos=base.neg_border_same_as_pos,
                )
            else:
                db = DataBarRule(
                    cfvos=[CFVO(type="min"), CFVO(type="max")],
                    color=self.bar_color,
                    axis_color="#000000",
                )
            return CFRule(
                type=CFRuleType.DATA_BAR.value,
                priority=priority,
                data_bar=db,
            )
        if kind == KIND_ICON_SET:
            set_name = self.combo_icons.currentData()
            base_ic = self._loaded_icon_set
            if base_ic is not None and base_ic.set_name == set_name and base_ic.cfvos:
                cfvos = [CFVO(type=v.type, val=v.val, gte=v.gte) for v in base_ic.cfvos]
                ic = IconSetRule(
                    set_name=set_name,
                    cfvos=cfvos,
                    reverse=self.chk_reverse.isChecked(),
                    show_value=base_ic.show_value,
                    percent=base_ic.percent,
                    custom=list(base_ic.custom),
                    x14=base_ic.x14,
                )
            else:
                count = int(str(set_name)[0]) if str(set_name)[:1].isdigit() else 3
                cfvos = [CFVO(type="percent", val=round(100 * i / count)) for i in range(count)]
                ic = IconSetRule(
                    set_name=set_name, cfvos=cfvos, reverse=self.chk_reverse.isChecked()
                )
            return CFRule(
                type=CFRuleType.ICON_SET.value,
                priority=priority,
                icon_set=ic,
            )
        rtype = kind
        op = self.combo_op.currentData() if rtype == CFRuleType.CELL_IS.value else None
        f1 = self.edit_val1.text().strip()
        f2 = self.edit_val2.text().strip()
        formulas = [f1] if f1 else []
        if op in (CFOp.BETWEEN.value, CFOp.NOT_BETWEEN.value) and f2:
            formulas.append(f2)

        # Borders and number formats are not offered here; those of the rule stay.
        borders = {name: getattr(self._loaded_rule, name, None) for name in CF_BORDERS}
        return CFRule(
            type=rtype,
            operator=op,
            formula=formulas,
            priority=priority,
            bg_color=self.bg_color,
            fg_color=self.fg_color,
            bold=self.bold,
            italic=self.italic,
            number_format=getattr(self._loaded_rule, "number_format", None),
            **borders,
        )

    def load_rule(self, rule: CFRule) -> None:
        kind = rule.type
        self._loaded_rule = rule
        self.chk_stop.setChecked(bool(rule.stop_if_true))
        if kind not in _EDITABLE_KINDS and rule.color_scale is None and rule.data_bar is None:
            if rule.icon_set is None and self.combo_type.findData(kind) < 0:
                # Shown by name; its settings are kept unchanged.
                self.combo_type.addItem(safe_tr(_RULE_LABELS.get(kind, kind)), kind)
        self._loaded_cfvos = None
        self._loaded_data_bar = None
        self._loaded_icon_set = None
        if rule.color_scale is not None:
            colors = list(rule.color_scale.colors)
            kind = KIND_SCALE3 if len(colors) >= 3 else KIND_SCALE2
            if len(colors) >= 3:
                self.scale_colors = colors[:3]
            elif len(colors) == 2:
                self.scale_colors = [colors[0], self.scale_colors[1], colors[1]]
            self._loaded_cfvos = [
                CFVO(type=v.type, val=v.val, gte=v.gte) for v in rule.color_scale.cfvos
            ]
        elif rule.data_bar is not None:
            kind = KIND_DATA_BAR
            self.bar_color = rule.data_bar.color
            self._loaded_data_bar = rule.data_bar
        elif rule.icon_set is not None:
            kind = KIND_ICON_SET
            icon_idx = self.combo_icons.findData(rule.icon_set.set_name)
            if icon_idx < 0:
                self.combo_icons.addItem(rule.icon_set.set_name, rule.icon_set.set_name)
                icon_idx = self.combo_icons.count() - 1
            self.combo_icons.setCurrentIndex(icon_idx)
            self.chk_reverse.setChecked(bool(rule.icon_set.reverse))
            self._loaded_icon_set = rule.icon_set
        idx = self.combo_type.findData(kind)
        if idx >= 0:
            self.combo_type.setCurrentIndex(idx)
        if rule.operator:
            op_idx = self.combo_op.findData(rule.operator)
            if op_idx >= 0:
                self.combo_op.setCurrentIndex(op_idx)
        self.edit_val1.setText(rule.formula[0] if len(rule.formula) > 0 else "")
        self.edit_val2.setText(rule.formula[1] if len(rule.formula) > 1 else "")
        self.bg_color = rule.bg_color
        self.fg_color = rule.fg_color
        self.bold = bool(rule.bold)
        self.italic = bool(rule.italic)
        self._update_preview()
        self._on_type_changed()

    def retranslate_ui(self) -> None:
        self.setTitle(safe_tr("Condition {0}").format(self.index + 1))
        self.lbl_and.setText(safe_tr("and"))
        self.lbl_colors.setText(safe_tr("Colors:"))
        self.chk_reverse.setText(safe_tr("Reverse icon order"))
        self.preview_label.setText(safe_tr("Preview of format to use:"))
        self.btn_format.setText(safe_tr("Format..."))


class CFFormatDialog(QDialog):
    """Format sub-dialog for a classic condition: font colour, style and fill."""

    def __init__(
        self,
        fg_color: str | None = None,
        bg_color: str | None = None,
        bold: bool = False,
        italic: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("Format Cells"))
        self.fg_color = fg_color
        self.bg_color = bg_color
        layout = QVBoxLayout(self)

        self.font_box = QGroupBox(safe_tr("Font"), self)
        font_layout = QHBoxLayout(self.font_box)
        self.chk_bold = QCheckBox(safe_tr("Bold"), self.font_box)
        self.chk_bold.setChecked(bool(bold))
        self.chk_italic = QCheckBox(safe_tr("Italic"), self.font_box)
        self.chk_italic.setChecked(bool(italic))
        self.btn_font_color = QPushButton(safe_tr("Color..."), self.font_box)
        self.btn_font_color.clicked.connect(self._pick_font_color)
        font_layout.addWidget(self.chk_bold)
        font_layout.addWidget(self.chk_italic)
        font_layout.addWidget(self.btn_font_color)
        layout.addWidget(self.font_box)

        self.fill_box = QGroupBox(safe_tr("Patterns"), self)
        fill_layout = QHBoxLayout(self.fill_box)
        self.btn_fill = QPushButton(safe_tr("Cell Shading..."), self.fill_box)
        self.btn_fill.clicked.connect(self._pick_fill)
        self.btn_clear = QPushButton(safe_tr("Clear"), self.fill_box)
        self.btn_clear.clicked.connect(self._clear)
        fill_layout.addWidget(self.btn_fill)
        fill_layout.addWidget(self.btn_clear)
        layout.addWidget(self.fill_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def _refresh(self) -> None:
        self.btn_font_color.setStyleSheet(f"color: {self.fg_color or '#000000'};")
        self.btn_fill.setStyleSheet(f"background: {self.bg_color or '#FFFFFF'};")

    def _pick_font_color(self) -> None:
        col = QColorDialog.getColor(QColor(self.fg_color or "#9C0006"), self, safe_tr("Font Color"))
        if col.isValid():
            self.fg_color = col.name().upper()
            self._refresh()

    def _pick_fill(self) -> None:
        col = QColorDialog.getColor(
            QColor(self.bg_color or "#FFC7CE"), self, safe_tr("Cell Shading")
        )
        if col.isValid():
            self.bg_color = col.name().upper()
            self._refresh()

    def _clear(self) -> None:
        self.fg_color = None
        self.bg_color = None
        self.chk_bold.setChecked(False)
        self.chk_italic.setChecked(False)
        self._refresh()

    def values(self) -> tuple[str | None, str | None, bool, bool]:
        return self.fg_color, self.bg_color, self.chk_bold.isChecked(), self.chk_italic.isChecked()

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("Format Cells"))
        self.font_box.setTitle(safe_tr("Font"))
        self.chk_bold.setText(safe_tr("Bold"))
        self.chk_italic.setText(safe_tr("Italic"))
        self.btn_font_color.setText(safe_tr("Color..."))
        self.fill_box.setTitle(safe_tr("Patterns"))
        self.btn_fill.setText(safe_tr("Cell Shading..."))
        self.btn_clear.setText(safe_tr("Clear"))


class ConditionalFormatDialog(QDialog):
    """Excel 2003 classic 3-condition Conditional Formatting dialog."""

    def __init__(
        self,
        existing_cf: ConditionalFormat | None = None,
        sqref: str = "A1",
        ranges: list[tuple[int, int, int, int]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sqref = sqref
        self.ranges = ranges or []
        self.rows: list[ConditionRow] = []

        self.setWindowTitle(safe_tr("Conditional Formatting"))
        self.setMinimumWidth(520)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setSpacing(10)

        # Condition rows container
        self.rows_layout = QVBoxLayout()
        self.main_layout.addLayout(self.rows_layout)

        # Action buttons
        btn_layout = QHBoxLayout()
        self.btn_add = QPushButton(safe_tr("Add >>"), self)
        self.btn_add.clicked.connect(self._add_row)
        self.btn_delete = QPushButton(safe_tr("Delete..."), self)
        self.btn_delete.clicked.connect(self._delete_last_row)

        btn_layout.addWidget(self.btn_add)
        btn_layout.addWidget(self.btn_delete)
        btn_layout.addStretch()

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        btn_layout.addWidget(self.button_box)

        self.main_layout.addLayout(btn_layout)

        if existing_cf and existing_cf.rules:
            for rule in existing_cf.rules:
                row = self._add_row()
                row.load_rule(rule)
        else:
            self._add_row()

    def _add_row(self) -> ConditionRow:
        row = ConditionRow(len(self.rows), self)
        self.rows.append(row)
        self.rows_layout.addWidget(row)
        self.btn_delete.setEnabled(True)
        return row

    def _delete_last_row(self) -> None:
        """Delete the last condition; deleting every one removes the format."""
        if not self.rows:
            return
        row = self.rows.pop()
        self.rows_layout.removeWidget(row)
        row.deleteLater()
        self.btn_delete.setEnabled(bool(self.rows))

    def accept(self) -> None:
        for row in self.rows:
            edit = row.missing_value_edit()
            if edit is not None:
                QMessageBox.warning(self, safe_tr("条件格式"), safe_tr("请输入条件所需的全部值。"))
                edit.setFocus()
                return
        super().accept()

    def get_conditional_format(self) -> ConditionalFormat:
        rules = [row.to_rule(priority=idx + 1) for idx, row in enumerate(self.rows)]
        return ConditionalFormat(
            sqref=self.sqref,
            ranges=self.ranges,
            rules=rules,
        )

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("Conditional Formatting"))
        self.btn_add.setText(safe_tr("Add >>"))
        self.btn_delete.setText(safe_tr("Delete..."))
        for row in self.rows:
            row.retranslate_ui()
