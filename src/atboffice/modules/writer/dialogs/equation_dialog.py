# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Equation editor for Quire: linear input, structure palette and live preview (#522)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.layout.math_layout import layout_math_item, paint_math
from atboffice.modules.writer.models.math_linear import linear_to_nodes, nodes_to_linear
from atboffice.modules.writer.models.omml import MathNode, OfficeMathItem
from atboffice.ui.styles.luna_2003 import ui_font

# (button text, text inserted at the cursor, tooltip source text)
STRUCTURES: tuple[tuple[str, str, str], ...] = (
    ("a/b", "()/()", "分数"),
    ("√x", "√()", "根式"),
    ("ⁿ√x", "√(&)", "根式"),
    ("xⁿ", "^()", "上标"),
    ("xₙ", "_()", "下标"),
    ("∫", "∫_()^() ", "积分"),
    ("∑", "∑_()^() ", "大型运算符"),
    ("∏", "∏_()^() ", "大型运算符"),
    ("(x)", "()", "括号"),
    ("[x]", "[]", "括号"),
    ("▦", "■(&@&)", "矩阵"),
)
SYMBOLS = "±×÷≤≥≠≈∞∂∇∈∉⊂⊃∪∩→⇒αβγδεθλμπσφωΔΣΩ"


class EquationDialog(QDialog):
    """Insert / edit an OMML equation from the linear format, with a live preview."""

    def __init__(self, nodes: list[MathNode] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._editing = bool(nodes)
        self.setObjectName("QuireEquationDialog")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setFont(ui_font())
        layout = QVBoxLayout(self)

        self.grp_structures = QGroupBox(self)
        grid = QGridLayout(self.grp_structures)
        self.structure_buttons: list[QToolButton] = []
        for i, (label, template, _tip) in enumerate(STRUCTURES):
            btn = QToolButton(self.grp_structures)
            btn.setText(label)
            btn.clicked.connect(lambda _=False, t=template: self.insert_template(t))
            grid.addWidget(btn, i // 6, i % 6)
            self.structure_buttons.append(btn)
        layout.addWidget(self.grp_structures)

        self.grp_symbols = QGroupBox(self)
        sym_grid = QGridLayout(self.grp_symbols)
        for i, ch in enumerate(SYMBOLS):
            btn = QToolButton(self.grp_symbols)
            btn.setText(ch)
            btn.clicked.connect(lambda _=False, c=ch: self.insert_template(c))
            sym_grid.addWidget(btn, i // 12, i % 12)
        layout.addWidget(self.grp_symbols)

        self.lbl_input = QLabel(self)
        self.edit = QLineEdit(self)
        self.edit.setObjectName("EquationLinearEdit")
        self.edit.setText(nodes_to_linear(nodes or []))
        self.edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.lbl_input)
        layout.addWidget(self.edit)

        self.lbl_preview_title = QLabel(self)
        self.preview = QLabel(self)
        self.preview.setObjectName("EquationPreview")
        self.preview.setMinimumHeight(90)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_preview_title)
        layout.addWidget(self.preview)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.retranslate_ui()
        self._update_preview()

    def insert_template(self, template: str) -> None:
        """Insert a structure or symbol at the cursor and put the cursor in its first slot."""
        pos = self.edit.cursorPosition()
        text = self.edit.text()
        self.edit.setText(text[:pos] + template + text[pos:])
        slot = template.find("()")
        if slot < 0:
            slot = template.find("(") if template.endswith(")") else -1
        self.edit.setCursorPosition(pos + (slot + 1 if slot >= 0 else len(template)))
        self.edit.setFocus()

    def get_nodes(self) -> list[MathNode]:
        return linear_to_nodes(self.edit.text())

    def render_preview(self) -> QPixmap:
        item = OfficeMathItem(nodes=self.get_nodes(), font_size=20.0)
        box = layout_math_item(item, 20.0)
        w = max(40, int(box.width * 96 / 72) + 24)
        h = max(40, int(box.height * 96 / 72) + 24)
        pix = QPixmap(w, h)
        pix.fill(QColor("#FFFFFF"))
        painter = QPainter(pix)
        try:
            dpi = float(pix.logicalDpiY()) or 96.0
            paint_math(
                painter,
                item,
                12.0,
                12.0 + box.baseline * 96 / 72,
                zoom=96 / 72,
                font_dpi_scale=72.0 / dpi,
            )
        finally:
            painter.end()
        return pix

    def _update_preview(self) -> None:
        self.preview.setPixmap(self.render_preview())

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("编辑公式") if self._editing else safe_tr("插入公式"))
        self.grp_structures.setTitle(safe_tr("结构"))
        self.grp_symbols.setTitle(safe_tr("符号"))
        for btn, (_label, _t, tip) in zip(self.structure_buttons, STRUCTURES, strict=True):
            btn.setToolTip(safe_tr(tip))
        self.lbl_input.setText(safe_tr("线性格式(&L):"))
        self.lbl_preview_title.setText(safe_tr("预览"))
        ok = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok is not None:
            ok.setText(safe_tr("确定"))
        cancel = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel is not None:
            cancel.setText(safe_tr("取消"))
