# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Format > Paragraph for Lectern text: alignment, indentation and spacing."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

ALIGNMENTS = (("l", "左对齐"), ("ctr", "居中"), ("r", "右对齐"), ("just", "两端对齐"))
SPECIAL = (("none", "(无)"), ("first", "首行缩进"), ("hanging", "悬挂缩进"))
LINE_RULES = (
    ("single", "单倍行距"),
    ("onehalf", "1.5 倍行距"),
    ("double", "2 倍行距"),
    ("multiple", "多倍行距"),
    ("exact", "固定值"),
)
_RULE_PCT = {"single": 100.0, "onehalf": 150.0, "double": 200.0}


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def _spacing_pts(value: Any) -> float:
    return _num(value.get("pts")) if isinstance(value, dict) else 0.0


class LecternParagraphDialog(QDialog):
    """Edit the paragraph properties (``Paragraph.props``) shared by a selection."""

    def __init__(self, props: dict[str, Any] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        props = props or {}

        self.combo_align = QComboBox()
        for _code in ALIGNMENTS:
            self.combo_align.addItem("")
        codes = [c for c, _ in ALIGNMENTS]
        algn = props.get("algn", "l")
        self.combo_align.setCurrentIndex(codes.index(algn) if algn in codes else 0)

        self.lbl_align = QLabel()
        self.general = QGroupBox()
        g_form = QFormLayout(self.general)
        g_form.addRow(self.lbl_align, self.combo_align)

        self.spin_before_text = self._points_spin(0.0, 720.0)
        self.combo_special = QComboBox()
        for _code in SPECIAL:
            self.combo_special.addItem("")
        self.spin_by = self._points_spin(0.0, 720.0)
        indent = _num(props.get("indent"))
        self.spin_before_text.setValue(_num(props.get("marL")))
        if indent > 0:
            self.combo_special.setCurrentIndex(1)
        elif indent < 0:
            self.combo_special.setCurrentIndex(2)
        self.spin_by.setValue(abs(indent))
        self.combo_special.currentIndexChanged.connect(self._sync_enabled)

        self.lbl_before_text = QLabel()
        self.lbl_special = QLabel()
        self.lbl_by = QLabel()
        self.indents = QGroupBox()
        i_form = QFormLayout(self.indents)
        i_form.addRow(self.lbl_before_text, self.spin_before_text)
        i_form.addRow(self.lbl_special, self.combo_special)
        i_form.addRow(self.lbl_by, self.spin_by)

        self.spin_space_before = self._points_spin(0.0, 1584.0)
        self.spin_space_after = self._points_spin(0.0, 1584.0)
        self.spin_space_before.setValue(_spacing_pts(props.get("spcBef")))
        self.spin_space_after.setValue(_spacing_pts(props.get("spcAft")))
        self.combo_line = QComboBox()
        for _code in LINE_RULES:
            self.combo_line.addItem("")
        self.spin_at = QDoubleSpinBox()
        self.spin_at.setDecimals(2)
        ln = props.get("lnSpc")
        rule, at = "single", 1.0
        if isinstance(ln, dict) and ln.get("pts") is not None:
            rule, at = "exact", _num(ln.get("pts"), 12.0)
        elif isinstance(ln, dict) and ln.get("pct") is not None:
            pct = _num(ln.get("pct"), 100.0)
            rule = next((r for r, p in _RULE_PCT.items() if abs(p - pct) < 0.01), "multiple")
            at = pct / 100.0
        self.combo_line.setCurrentIndex([r for r, _ in LINE_RULES].index(rule))
        self._configure_at(rule)
        self.spin_at.setValue(at)
        self.combo_line.currentIndexChanged.connect(self._on_line_rule_changed)

        self.lbl_space_before = QLabel()
        self.lbl_space_after = QLabel()
        self.lbl_line = QLabel()
        self.lbl_at = QLabel()
        self.spacing = QGroupBox()
        s_form = QFormLayout(self.spacing)
        s_form.addRow(self.lbl_space_before, self.spin_space_before)
        s_form.addRow(self.lbl_space_after, self.spin_space_after)
        s_form.addRow(self.lbl_line, self.combo_line)
        s_form.addRow(self.lbl_at, self.spin_at)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.general)
        layout.addWidget(self.indents)
        layout.addWidget(self.spacing)
        layout.addWidget(buttons)
        self.retranslate_ui()
        self._sync_enabled()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("段落"))
        self.general.setTitle(safe_tr("常规"))
        self.indents.setTitle(safe_tr("缩进"))
        self.spacing.setTitle(safe_tr("间距"))
        for label, text, buddy in (
            (self.lbl_align, "对齐方式(&G):", self.combo_align),
            (self.lbl_before_text, "文本之前(&R):", self.spin_before_text),
            (self.lbl_special, "特殊格式(&S):", self.combo_special),
            (self.lbl_by, "度量值(&Y):", self.spin_by),
            (self.lbl_space_before, "段前(&B):", self.spin_space_before),
            (self.lbl_space_after, "段后(&E):", self.spin_space_after),
            (self.lbl_line, "行距(&N):", self.combo_line),
            (self.lbl_at, "设置值(&A):", self.spin_at),
        ):
            label.setText(safe_tr(text))
            label.setBuddy(buddy)
        for combo, entries in (
            (self.combo_align, ALIGNMENTS),
            (self.combo_special, SPECIAL),
            (self.combo_line, LINE_RULES),
        ):
            for i, (_code, text) in enumerate(entries):
                combo.setItemText(i, safe_tr(text))
        points = " " + safe_tr("磅")
        for spin in (self.spin_before_text, self.spin_by, self.spin_space_before):
            spin.setSuffix(points)
        self.spin_space_after.setSuffix(points)
        self._configure_at(self._line_rule())

    @staticmethod
    def _points_spin(lo: float, hi: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(lo, hi)
        spin.setDecimals(1)
        spin.setSuffix(" " + safe_tr("磅"))
        return spin

    def _line_rule(self) -> str:
        return LINE_RULES[self.combo_line.currentIndex()][0]

    def _configure_at(self, rule: str) -> None:
        if rule == "exact":
            self.spin_at.setRange(1.0, 1584.0)
            self.spin_at.setSuffix(" " + safe_tr("磅"))
        else:
            self.spin_at.setRange(0.5, 9.99)
            self.spin_at.setSuffix("")

    def _on_line_rule_changed(self) -> None:
        rule = self._line_rule()
        self._configure_at(rule)
        if rule in _RULE_PCT:
            self.spin_at.setValue(_RULE_PCT[rule] / 100.0)
        elif rule == "exact":
            self.spin_at.setValue(max(self.spin_at.value(), 12.0))
        self._sync_enabled()

    def _sync_enabled(self) -> None:
        self.spin_by.setEnabled(self.combo_special.currentIndex() != 0)
        self.spin_at.setEnabled(self._line_rule() in ("multiple", "exact"))

    def paragraph_props(self) -> dict[str, Any]:
        """The chosen settings as ``Paragraph.props`` entries."""
        special = SPECIAL[self.combo_special.currentIndex()][0]
        by = self.spin_by.value()
        indent = by if special == "first" else (-by if special == "hanging" else 0.0)
        rule = self._line_rule()
        if rule == "exact":
            ln: dict[str, float] = {"pts": round(self.spin_at.value(), 2)}
        elif rule in _RULE_PCT:
            ln = {"pct": _RULE_PCT[rule]}
        else:
            ln = {"pct": round(self.spin_at.value() * 100.0, 2)}
        return {
            "algn": ALIGNMENTS[self.combo_align.currentIndex()][0],
            "marL": round(self.spin_before_text.value(), 2),
            "indent": round(indent, 2),
            "spcBef": {"pts": round(self.spin_space_before.value(), 2)},
            "spcAft": {"pts": round(self.spin_space_after.value(), 2)},
            "lnSpc": ln,
        }
