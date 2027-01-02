# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Name > Define: the workbook's defined names, editable in one list.

The dialog edits a working copy; the caller applies :meth:`result` as one undo step
when the person presses OK.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.name_offsets import shown_at, typed_at
from atboffice.modules.spreadsheet.models.defined_names import DefinedName, is_valid_name


class NameManagerDialog(QDialog):
    """List, add, change and delete defined names (Excel 2003 Define Name dialog)."""

    def __init__(
        self,
        names: list[DefinedName],
        sheet_names: list[str],
        default_ref: str,
        parent: QWidget | None = None,
        active_cell: tuple[int, int] = (0, 0),
    ) -> None:
        super().__init__(parent)
        # Relative references are shown and typed as seen from this cell, as in Excel.
        self._active_cell = active_cell
        self._names = [DefinedName(d.name, d.ref, d.local_sheet_id, dict(d.attrs)) for d in names]
        self._sheet_names = sheet_names
        self.resize(420, 320)

        layout = QVBoxLayout(self)
        self.lbl_name = QLabel(self)
        layout.addWidget(self.lbl_name)
        self.edit_name = QLineEdit(self)
        layout.addWidget(self.edit_name)

        row = QHBoxLayout()
        self.list = QListWidget(self)
        self.list.currentRowChanged.connect(self._on_row)
        row.addWidget(self.list, 1)
        buttons = QVBoxLayout()
        self.btn_add = QPushButton(self)
        self.btn_add.clicked.connect(self.add_or_update)
        self.btn_delete = QPushButton(self)
        self.btn_delete.clicked.connect(self.delete_current)
        buttons.addWidget(self.btn_add)
        buttons.addWidget(self.btn_delete)
        buttons.addStretch(1)
        row.addLayout(buttons)
        layout.addLayout(row, 1)

        self.lbl_ref = QLabel(self)
        layout.addWidget(self.lbl_ref)
        self.edit_ref = QLineEdit(default_ref, self)
        layout.addWidget(self.edit_ref)

        self.box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.box.accepted.connect(self._on_ok)
        self.box.rejected.connect(self.reject)
        layout.addWidget(self.box)

        self._refill()
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("定义名称"))
        self.lbl_name.setText(safe_tr("在当前工作簿中的名称(&W):"))
        self.lbl_ref.setText(safe_tr("引用位置(&R):"))
        self.btn_add.setText(safe_tr("添加(&A)"))
        self.btn_delete.setText(safe_tr("删除(&D)"))
        self._refill()

    def _label(self, dn: DefinedName) -> str:
        if dn.local_sheet_id is None or dn.local_sheet_id >= len(self._sheet_names):
            return dn.name
        return f"{dn.name}    ({self._sheet_names[dn.local_sheet_id]})"

    def _visible(self) -> list[DefinedName]:
        return [d for d in self._names if not d.hidden]

    def _refill(self) -> None:
        if not hasattr(self, "list"):
            return
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for dn in self._visible():
            self.list.addItem(self._label(dn))
        self.list.blockSignals(False)
        if 0 <= current < self.list.count():
            self.list.setCurrentRow(current)

    def _on_row(self, row: int) -> None:
        vis = self._visible()
        if 0 <= row < len(vis):
            self.edit_name.setText(vis[row].name)
            self.edit_ref.setText("=" + shown_at(vis[row].ref, *self._active_cell))

    def _ref_text(self) -> str:
        text = self.edit_ref.text().strip()
        return text[1:] if text.startswith("=") else text

    def add_or_update(self) -> bool:
        """Add the typed name, or change the reference of an existing one."""
        name = self.edit_name.text().strip()
        ref = typed_at(self._ref_text(), *self._active_cell)
        if not is_valid_name(name):
            QMessageBox.warning(
                self, safe_tr("定义名称"), safe_tr("输入的名称无效：{0}").format(name)
            )
            return False
        if not ref:
            return False
        for dn in self._names:
            if dn.name.lower() == name.lower() and dn.local_sheet_id is None:
                dn.ref = ref
                break
        else:
            self._names.append(DefinedName(name, ref))
        self._refill()
        names = [d.name.lower() for d in self._visible()]
        self.list.setCurrentRow(names.index(name.lower()))
        return True

    def delete_current(self) -> bool:
        row = self.list.currentRow()
        vis = self._visible()
        if not 0 <= row < len(vis):
            return False
        self._names.remove(vis[row])
        self._refill()
        return True

    def _on_ok(self) -> None:
        # Excel adds the name still typed in the box when OK is pressed.
        name = self.edit_name.text().strip()
        known = {d.name.lower() for d in self._names}
        if name and name.lower() not in known and not self.add_or_update():
            return
        self.accept()

    def result_names(self) -> list[DefinedName]:
        """The names as edited, hidden and built-in names included."""
        return list(self._names)


def run_name_manager(view: Any, parent: QWidget | None = None) -> bool:
    """Show the dialog for ``view`` and apply the result as one undo step."""
    from atboffice.modules.spreadsheet.calc.references import abs_range_name, quote_sheet
    from atboffice.modules.spreadsheet.models import defined_names

    wb = view.workbook
    sheet = view.model
    pr = view.selection.primary_range
    default_ref = (
        "="
        + quote_sheet(sheet.name)
        + "!"
        + abs_range_name({"r1": pr.min_r, "c1": pr.min_c, "r2": pr.max_r, "c2": pr.max_c})
    )
    dlg = NameManagerDialog(
        defined_names.read(wb),
        [s.name for s in wb.sheets],
        default_ref,
        parent,
        view.selection.active_cell,
    )
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    names = dlg.result_names()
    if [vars(d) for d in names] == [vars(d) for d in defined_names.read(wb)]:
        return False
    return bool(
        view.grid.structural_edit("define_name", lambda book: defined_names.write(book, names))
    )
