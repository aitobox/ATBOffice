# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Classic Excel 2003 Scenario Manager and Scenario Input Dialogs."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.goal_seek import parse_cell_reference

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel


class ScenarioValuesDialog(QDialog):
    """Sub-dialog to enter target values for each changing cell."""

    def __init__(
        self,
        changing_cells: list[str],
        initial_values: dict[str, str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.changing_cells = changing_cells
        self.values: dict[str, str] = initial_values or {}
        self.edits: dict[str, QLineEdit] = {}

        self.setWindowTitle(safe_tr("方案值"))
        self.resize(320, min(400, 100 + len(changing_cells) * 36))
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        self.lbl_prompt = QLabel(safe_tr("输入每个可变单元格的值:"))
        layout.addWidget(self.lbl_prompt)

        grid = QGridLayout()
        for idx, cell_ref in enumerate(changing_cells):
            grid.addWidget(QLabel(f"{cell_ref}:"), idx, 0)
            edit = QLineEdit(self)
            edit.setText(self.values.get(cell_ref, ""))
            grid.addWidget(edit, idx, 1)
            self.edits[cell_ref] = edit
        layout.addLayout(grid)

        layout.addStretch(1)

        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton(safe_tr("确定"), self)
        self.btn_cancel = QPushButton(safe_tr("取消"), self)
        self.btn_ok.clicked.connect(self._on_ok)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("方案值"))
        self.lbl_prompt.setText(safe_tr("输入每个可变单元格的值:"))
        self.btn_ok.setText(safe_tr("确定"))
        self.btn_cancel.setText(safe_tr("取消"))

    def _on_ok(self) -> None:
        for ref, edit in self.edits.items():
            self.values[ref] = edit.text().strip()
        self.accept()

    def get_values(self) -> dict[str, str]:
        return self.values


class AddScenarioDialog(QDialog):
    """Sub-dialog to specify scenario name, changing cells, and comment."""

    def __init__(
        self,
        scenario_name: str = "",
        changing_cells: str = "$B$2:$B$4",
        comment: str = "",
        prevent_changes: bool = True,
        hide: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("添加方案"))
        self.resize(360, 320)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        grid = QGridLayout()
        self.lbl_name = QLabel(safe_tr("方案名称(&S):"), self)
        grid.addWidget(self.lbl_name, 0, 0)
        self.edit_name = QLineEdit(scenario_name, self)
        grid.addWidget(self.edit_name, 0, 1)

        self.lbl_cells = QLabel(safe_tr("可变单元格(&C):"), self)
        grid.addWidget(self.lbl_cells, 1, 0)
        self.edit_cells = QLineEdit(changing_cells, self)
        grid.addWidget(self.edit_cells, 1, 1)

        self.lbl_comment = QLabel(safe_tr("批注(&M):"), self)
        grid.addWidget(self.lbl_comment, 2, 0)
        self.edit_comment = QPlainTextEdit(self)
        default_comment = comment or safe_tr(
            "由用户于 {0} 创建", datetime.date.today().strftime("%Y/%m/%d")
        )
        self.edit_comment.setPlainText(default_comment)
        grid.addWidget(self.edit_comment, 2, 1)
        layout.addLayout(grid)

        self.grp_prot = QGroupBox(safe_tr("保护:"), self)
        v_prot = QVBoxLayout(self.grp_prot)
        self.chk_prevent = QCheckBox(safe_tr("防止更改(&P)"), self.grp_prot)
        self.chk_prevent.setChecked(prevent_changes)
        self.chk_hide = QCheckBox(safe_tr("隐藏(&H)"), self.grp_prot)
        self.chk_hide.setChecked(hide)
        v_prot.addWidget(self.chk_prevent)
        v_prot.addWidget(self.chk_hide)
        layout.addWidget(self.grp_prot)

        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton(safe_tr("确定"), self)
        self.btn_cancel = QPushButton(safe_tr("取消"), self)
        self.btn_ok.clicked.connect(self._on_ok)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("添加方案"))
        self.lbl_name.setText(safe_tr("方案名称(&S):"))
        self.lbl_cells.setText(safe_tr("可变单元格(&C):"))
        self.lbl_comment.setText(safe_tr("批注(&M):"))
        self.grp_prot.setTitle(safe_tr("保护:"))
        self.chk_prevent.setText(safe_tr("防止更改(&P)"))
        self.chk_hide.setText(safe_tr("隐藏(&H)"))
        self.btn_ok.setText(safe_tr("确定"))
        self.btn_cancel.setText(safe_tr("取消"))

    def _on_ok(self) -> None:
        if not self.edit_name.text().strip():
            QMessageBox.warning(self, safe_tr("错误"), safe_tr("方案名称不能为空。"))
            return
        self.accept()

    def get_data(self) -> dict[str, Any]:
        return {
            "name": self.edit_name.text().strip(),
            "changing_cells": self.edit_cells.text().strip(),
            "comment": self.edit_comment.toPlainText().strip(),
            "prevent_changes": self.chk_prevent.isChecked(),
            "hide": self.chk_hide.isChecked(),
        }


class MergeScenariosDialog(QDialog):
    """Excel 2003 Merge Scenarios sub-dialog."""

    def __init__(
        self,
        sheets: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sheets = sheets or []
        self.selected_sheet: str = self.sheets[0] if self.sheets else ""

        self.setWindowTitle(safe_tr("合并方案"))
        self.resize(320, 160)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.lbl_merge = QLabel(safe_tr("从工作表合并方案(&S):"), self)
        layout.addWidget(self.lbl_merge)
        self.combo_sheets = QComboBox(self)
        for s in self.sheets:
            self.combo_sheets.addItem(s)
        layout.addWidget(self.combo_sheets)

        layout.addStretch(1)

        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton(safe_tr("确定"), self)
        self.btn_cancel = QPushButton(safe_tr("取消"), self)
        self.btn_ok.clicked.connect(self._on_ok)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("合并方案"))
        self.lbl_merge.setText(safe_tr("从工作表合并方案(&S):"))
        self.btn_ok.setText(safe_tr("确定"))
        self.btn_cancel.setText(safe_tr("取消"))

    def _on_ok(self) -> None:
        self.selected_sheet = self.combo_sheets.currentText()
        self.accept()

    def get_selected_sheet(self) -> str:
        return self.selected_sheet


class ScenarioManagerDialog(QDialog):
    """Excel 2003 classic Scenario Manager Dialog."""

    scenario_applied = Signal(dict)
    scenarios_updated = Signal(list)
    summary_created = Signal(object)

    def __init__(
        self,
        sheet_model: SheetDataModel | None = None,
        initial_scenarios: list[dict[str, Any]] | None = None,
        parent: QWidget | None = None,
        workbook_model: Any = None,
    ) -> None:
        super().__init__(parent)
        self.sheet_model = sheet_model
        self.workbook_model = workbook_model
        self.scenarios: list[dict[str, Any]] = list(initial_scenarios or [])

        if not self.scenarios:
            # Default starter scenario
            self.scenarios.append(
                {
                    "name": "当前值",
                    "changing_cells": "$B$2:$B$4",
                    "comment": "初始基线方案",
                    "values": {"$B$2": "100", "$B$3": "120", "$B$4": "150"},
                    "prevent_changes": True,
                    "hide": False,
                }
            )

        self._init_ui()
        self._refresh_list()

    def _init_ui(self) -> None:
        self.setWindowTitle(safe_tr("方案管理器"))
        self.resize(400, 350)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(12)

        # Left: List & details
        left_layout = QVBoxLayout()
        left_layout.setSpacing(8)

        left_layout.addWidget(QLabel(safe_tr("方案(&S):"), self))
        self.list_scenarios = QListWidget(self)
        self.list_scenarios.currentRowChanged.connect(self._on_selection_changed)
        left_layout.addWidget(self.list_scenarios, 1)

        grid = QGridLayout()
        grid.addWidget(QLabel(safe_tr("可变单元格:")), 0, 0)
        self.lbl_changing_cells = QLabel(self)
        grid.addWidget(self.lbl_changing_cells, 0, 1)

        grid.addWidget(QLabel(safe_tr("批注:")), 1, 0)
        self.lbl_comment = QLabel(self)
        self.lbl_comment.setWordWrap(True)
        grid.addWidget(self.lbl_comment, 1, 1)
        left_layout.addLayout(grid)

        main_layout.addLayout(left_layout, 1)

        # Right: Action buttons
        btn_layout = QVBoxLayout()
        btn_layout.setSpacing(6)

        self.btn_show = QPushButton(safe_tr("显示(&S)"), self)
        self.btn_close = QPushButton(safe_tr("关闭"), self)
        self.btn_add = QPushButton(safe_tr("添加(&A)..."), self)
        self.btn_delete = QPushButton(safe_tr("删除(&D)"), self)
        self.btn_edit = QPushButton(safe_tr("编辑(&E)..."), self)
        self.btn_merge = QPushButton(safe_tr("合并(&M)..."), self)
        self.btn_summary = QPushButton(safe_tr("摘要(&U)..."), self)

        self.btn_show.setDefault(True)
        self.btn_show.clicked.connect(self._on_show)
        self.btn_close.clicked.connect(self.accept)
        self.btn_add.clicked.connect(self._on_add)
        self.btn_delete.clicked.connect(self._on_delete)
        self.btn_edit.clicked.connect(self._on_edit)
        self.btn_merge.clicked.connect(self._on_merge)
        self.btn_summary.clicked.connect(lambda: self._on_summary())

        btn_layout.addWidget(self.btn_show)
        btn_layout.addWidget(self.btn_close)
        btn_layout.addSpacing(8)
        btn_layout.addWidget(self.btn_add)
        btn_layout.addWidget(self.btn_delete)
        btn_layout.addWidget(self.btn_edit)
        btn_layout.addWidget(self.btn_merge)
        btn_layout.addWidget(self.btn_summary)
        btn_layout.addStretch(1)

        main_layout.addLayout(btn_layout)

    def _refresh_list(self) -> None:
        self.list_scenarios.clear()
        for sc in self.scenarios:
            self.list_scenarios.addItem(sc["name"])
        if self.scenarios:
            self.list_scenarios.setCurrentRow(0)

    def _on_selection_changed(self, row: int) -> None:
        if 0 <= row < len(self.scenarios):
            sc = self.scenarios[row]
            self.lbl_changing_cells.setText(sc.get("changing_cells", ""))
            self.lbl_comment.setText(sc.get("comment", ""))
        else:
            self.lbl_changing_cells.clear()
            self.lbl_comment.clear()

    @staticmethod
    def expand_cells(text: str) -> list[str]:
        """``B2,$B$4:$C$5`` -> each cell name (ranges expanded, $ dropped)."""
        from atboffice.modules.spreadsheet.calc.references import cell_name, parse_range

        cells: list[str] = []
        for token in text.replace("$", "").split(","):
            token = token.strip()
            if not token:
                continue
            rg = parse_range(token.split("!")[-1])
            if rg is None or (rg["r2"] - rg["r1"] + 1) * (rg["c2"] - rg["c1"] + 1) > 32:
                cells.append(token)  # Excel allows up to 32 changing cells
                continue
            for r in range(rg["r1"], rg["r2"] + 1):
                for c in range(rg["c1"], rg["c2"] + 1):
                    name = cell_name(r, c)
                    if name not in cells:
                        cells.append(name)
        return cells

    def _on_show(self) -> None:
        row = self.list_scenarios.currentRow()
        if not (0 <= row < len(self.scenarios)):
            return
        sc = self.scenarios[row]
        vals = sc.get("values", {})
        if self.sheet_model is not None:
            for cell_ref, val_str in vals.items():
                pos = parse_cell_reference(cell_ref)
                if pos:
                    _, r, c = pos
                    try:
                        val: Any = float(val_str) if "." in val_str else int(val_str)
                    except ValueError:
                        val = val_str
                    self.sheet_model.set_cell_value(r, c, val)
            self.sheet_model.dirty = True
        if self.workbook_model is not None and hasattr(self.workbook_model, "recalculate"):
            self.workbook_model.recalculate()
        self.scenario_applied.emit(sc)

    def _on_add(self) -> None:
        dlg = AddScenarioDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            # Split changing cells (comma or colon range)
            tokens = self.expand_cells(data["changing_cells"])
            current = {}
            if self.sheet_model is not None:
                for ref in tokens:
                    pos = parse_cell_reference(ref)
                    if pos:
                        v = self.sheet_model.get_cell_value(pos[1], pos[2])
                        current[ref] = "" if v is None else str(v)
            val_dlg = ScenarioValuesDialog(tokens, initial_values=current, parent=self)
            if val_dlg.exec() == QDialog.DialogCode.Accepted:
                data["values"] = val_dlg.get_values()
                self.scenarios.append(data)
                self._refresh_list()
                self.list_scenarios.setCurrentRow(len(self.scenarios) - 1)
                self.scenarios_updated.emit(self.scenarios)

    def _on_delete(self) -> None:
        row = self.list_scenarios.currentRow()
        if 0 <= row < len(self.scenarios):
            del self.scenarios[row]
            self._refresh_list()
            self.scenarios_updated.emit(self.scenarios)

    def _on_edit(self) -> None:
        row = self.list_scenarios.currentRow()
        if not (0 <= row < len(self.scenarios)):
            return
        sc = self.scenarios[row]
        dlg = AddScenarioDialog(
            scenario_name=sc.get("name", ""),
            changing_cells=sc.get("changing_cells", ""),
            comment=sc.get("comment", ""),
            prevent_changes=sc.get("prevent_changes", True),
            hide=sc.get("hide", False),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            tokens = self.expand_cells(data["changing_cells"])
            old_values = dict(sc.get("values") or {})
            val_dlg = ScenarioValuesDialog(
                tokens, initial_values={k: old_values.get(k, "") for k in tokens}, parent=self
            )
            if val_dlg.exec() != QDialog.DialogCode.Accepted:
                return
            data["values"] = val_dlg.get_values()
            sc.update(data)
            self._refresh_list()
            self.list_scenarios.setCurrentRow(row)
            self.scenarios_updated.emit(self.scenarios)

    def _on_summary(self, result_cells: str | None = None) -> None:
        """Build a Scenario Summary worksheet for the current scenarios."""
        from atboffice.modules.spreadsheet.tools.data_tools import scenario_summary

        if not self.scenarios:
            QMessageBox.information(self, safe_tr("方案摘要"), safe_tr("没有可汇总的方案。"))
            return
        if result_cells is None:
            text, ok = QInputDialog.getText(
                self,
                safe_tr("方案摘要"),
                safe_tr("结果单元格(&R)（以逗号分隔，可留空）:"),
            )
            if not ok:
                return
            result_cells = text
        try:
            sheet = scenario_summary(
                self.workbook_model, self.sheet_model, self.scenarios, result_cells or ""
            )
        except ValueError as exc:
            QMessageBox.warning(self, safe_tr("方案摘要"), str(exc))
            return
        self.summary_created.emit(sheet)
        self.accept()

    def _on_merge(self) -> None:
        wb = self.workbook_model
        others = [sh for sh in getattr(wb, "sheets", []) or [] if sh is not self.sheet_model]
        if not others:
            QMessageBox.information(self, safe_tr("合并方案"), safe_tr("没有其他工作表可合并。"))
            return
        dlg = MergeScenariosDialog(sheets=[sh.name for sh in others], parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        sheet_name = dlg.get_selected_sheet()
        source = next((sh for sh in others if sh.name == sheet_name), None)
        items = source.extra.get("scenarios") if source is not None else None
        merged_count = self.merge_scenarios(items or [])
        if merged_count == 0:
            QMessageBox.information(
                self,
                safe_tr("合并方案"),
                safe_tr("未在工作表 {0} 中找到可合并的方案。", sheet_name),
            )

    def merge_scenarios(self, new_scenarios: list[dict[str, Any]]) -> int:
        """Merge a list of scenarios into the current list, skipping duplicate names."""
        existing_names = {s.get("name") for s in self.scenarios}
        count = 0
        for sc in new_scenarios:
            if sc.get("name") not in existing_names:
                self.scenarios.append(dict(sc))
                existing_names.add(sc.get("name"))
                count += 1
        if count > 0:
            self._refresh_list()
            self.scenarios_updated.emit(self.scenarios)
        return count

    def set_sheet_model(self, sheet_model: SheetDataModel | None) -> None:
        """Switch target sheet model cleanly."""
        self.sheet_model = sheet_model

    def get_scenarios(self) -> list[dict[str, Any]]:
        return self.scenarios

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("方案管理器"))
        self.btn_show.setText(safe_tr("显示(&S)"))
        self.btn_close.setText(safe_tr("关闭"))
        self.btn_add.setText(safe_tr("添加(&A)..."))
        self.btn_delete.setText(safe_tr("删除(&D)"))
        self.btn_edit.setText(safe_tr("编辑(&E)..."))
        self.btn_merge.setText(safe_tr("合并(&M)..."))
        self.btn_summary.setText(safe_tr("摘要(&U)..."))
