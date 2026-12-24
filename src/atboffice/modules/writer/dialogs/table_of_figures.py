# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""References > Insert Table of Figures (#896)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.layout.figures import caption_labels
from atboffice.modules.writer.models.document import Document

#: Tab leaders: parameter of ``quire.reference.insert_table_of_figures``, text shown.
_LEADERS = (("dot", "......."), ("hyphen", "-------"), ("underscore", "_______"))
#: The labels the Caption dialog offers, as source text.
_STANDARD_LABELS = ("图表", "表格", "公式")


class TableOfFiguresDialog(QDialog):
    """Which captions to list, and how the page numbers look."""

    def __init__(self, doc: Document, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireTableOfFiguresDialog")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.combo_label = QComboBox(self)
        used = caption_labels(doc)
        self.combo_label.addItems(used)
        self.combo_label.addItems([s for s in map(safe_tr, _STANDARD_LABELS) if s not in used])
        self.combo_leader = QComboBox(self)
        for key, text in _LEADERS:
            self.combo_leader.addItem(text, key)
        self.combo_leader.addItem("", "none")
        self.lbl_label = QLabel(self)
        self.lbl_leader = QLabel(self)
        self.check_include = QCheckBox(self)
        self.check_pages = QCheckBox(self)
        self.check_right = QCheckBox(self)
        self.check_links = QCheckBox(self)
        for box in (self.check_include, self.check_pages, self.check_right, self.check_links):
            box.setChecked(True)
        self.lbl_label.setBuddy(self.combo_label)
        self.lbl_leader.setBuddy(self.combo_leader)

        form.addRow(self.lbl_label, self.combo_label)
        form.addRow("", self.check_include)
        form.addRow("", self.check_pages)
        form.addRow("", self.check_right)
        form.addRow(self.lbl_leader, self.combo_leader)
        form.addRow("", self.check_links)
        layout.addLayout(form)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.check_pages.toggled.connect(self._sync)
        self.check_right.toggled.connect(self._sync)
        self.retranslate_ui()
        self._sync()

    def _sync(self) -> None:
        self.check_right.setEnabled(self.check_pages.isChecked())
        self.combo_leader.setEnabled(self.check_pages.isChecked() and self.check_right.isChecked())

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.reference.insert_table_of_figures``."""
        return {
            "label": self.combo_label.currentText(),
            "include_label": self.check_include.isChecked(),
            "show_pages": self.check_pages.isChecked(),
            "right_align": self.check_right.isChecked(),
            "leader": self.combo_leader.currentData(),
            "hyperlinks": self.check_links.isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("图表目录"))
        self.lbl_label.setText(safe_tr("题注标签(&C):"))
        self.check_include.setText(safe_tr("包含标签和编号(&I)"))
        self.check_pages.setText(safe_tr("显示页码(&S)"))
        self.check_right.setText(safe_tr("页码右对齐(&R)"))
        self.lbl_leader.setText(safe_tr("制表符前导符(&L):"))
        self.check_links.setText(safe_tr("使用超链接而不使用页码（Web 视图）"))
        self.combo_leader.setItemText(self.combo_leader.count() - 1, safe_tr("(无)"))


__all__ = ["TableOfFiguresDialog"]
