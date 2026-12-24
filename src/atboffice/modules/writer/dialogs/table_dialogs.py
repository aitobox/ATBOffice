# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Operations Dialogs for Quire Writer.

Includes:
- InsertCellsDialog: Insert Cells (插入单元格)
- DeleteCellsDialog: Delete Cells (删除单元格)
- SplitCellsDialog: Split Table Cells (拆分单元格)
- TableAutoFormatDialog: Table AutoFormat Styles (表格自动套用格式)
- TableSortDialog: Sort Table or Text (表格/文字排序)
- TableFormulaDialog: Table Formula Calculation (表格公式)
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.table_autoformat import (
    AUTOFORMAT_STYLE_NAMES,
    gallery_name,
)


class InsertCellsDialog(QDialog):
    """Insert Cells Options dialog (插入单元格)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("插入单元格"))
        self.resize(260, 180)

        layout = QVBoxLayout(self)

        self.radio_right = QRadioButton(safe_tr("活动单元格右移(&I)"), self)
        self.radio_down = QRadioButton(safe_tr("活动单元格下移(&D)"), self)
        self.radio_row = QRadioButton(safe_tr("整行插入(&R)"), self)
        self.radio_col = QRadioButton(safe_tr("整列插入(&C)"), self)

        self.radio_down.setChecked(True)

        layout.addWidget(self.radio_right)
        layout.addWidget(self.radio_down)
        layout.addWidget(self.radio_row)
        layout.addWidget(self.radio_col)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def get_action(self) -> str:
        if self.radio_right.isChecked():
            return "right"
        if self.radio_row.isChecked():
            return "row"
        if self.radio_col.isChecked():
            return "col"
        return "down"

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("插入单元格"))
        self.radio_right.setText(safe_tr("活动单元格右移(&I)"))
        self.radio_down.setText(safe_tr("活动单元格下移(&D)"))
        self.radio_row.setText(safe_tr("整行插入(&R)"))
        self.radio_col.setText(safe_tr("整列插入(&C)"))


class DeleteCellsDialog(QDialog):
    """Delete Cells Options dialog (删除单元格)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("删除单元格"))
        self.resize(260, 180)

        layout = QVBoxLayout(self)

        self.radio_left = QRadioButton(safe_tr("右侧单元格左移(&L)"), self)
        self.radio_up = QRadioButton(safe_tr("下方单元格上移(&U)"), self)
        self.radio_row = QRadioButton(safe_tr("删除整行(&R)"), self)
        self.radio_col = QRadioButton(safe_tr("删除整列(&C)"), self)

        self.radio_left.setChecked(True)

        layout.addWidget(self.radio_left)
        layout.addWidget(self.radio_up)
        layout.addWidget(self.radio_row)
        layout.addWidget(self.radio_col)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def get_action(self) -> str:
        if self.radio_up.isChecked():
            return "up"
        if self.radio_row.isChecked():
            return "row"
        if self.radio_col.isChecked():
            return "col"
        return "left"

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("删除单元格"))
        self.radio_left.setText(safe_tr("右侧单元格左移(&L)"))
        self.radio_up.setText(safe_tr("下方单元格上移(&U)"))
        self.radio_row.setText(safe_tr("删除整行(&R)"))
        self.radio_col.setText(safe_tr("删除整列(&C)"))


class SplitCellsDialog(QDialog):
    """Split Table Cells dialog (拆分单元格)."""

    def __init__(
        self,
        default_cols: int = 2,
        default_rows: int = 1,
        can_merge: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("拆分单元格"))
        self.resize(260, 160)

        layout = QVBoxLayout(self)
        f_layout = QFormLayout()

        self.spin_cols = QSpinBox(self)
        self.spin_cols.setRange(1, 63)
        self.spin_cols.setValue(default_cols)

        self.spin_rows = QSpinBox(self)
        self.spin_rows.setRange(1, 100)
        self.spin_rows.setValue(default_rows)

        self.chk_merge_before_split = QCheckBox(safe_tr("拆分前合并单元格(&M)"), self)
        self.chk_merge_before_split.setChecked(can_merge)

        self.lbl_cols = QLabel(safe_tr("列数(&C):"), self)
        self.lbl_rows = QLabel(safe_tr("行数(&R):"), self)

        f_layout.addRow(self.lbl_cols, self.spin_cols)
        f_layout.addRow(self.lbl_rows, self.spin_rows)
        self.lbl_cols.setBuddy(self.spin_cols)
        self.lbl_rows.setBuddy(self.spin_rows)
        f_layout.addRow("", self.chk_merge_before_split)
        layout.addLayout(f_layout)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def get_dimensions(self) -> tuple[int, int, bool]:
        return (
            self.spin_cols.value(),
            self.spin_rows.value(),
            self.chk_merge_before_split.isChecked(),
        )

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("拆分单元格"))
        self.lbl_cols.setText(safe_tr("列数(&C):"))
        self.lbl_rows.setText(safe_tr("行数(&R):"))
        self.chk_merge_before_split.setText(safe_tr("拆分前合并单元格(&M)"))


class _AutoFormatPreview(QWidget):
    """Sample table painted with the selected AutoFormat style and options."""

    SAMPLE = (
        ("", "Jan", "Feb", "Mar", "Total"),
        ("East", "7", "7", "5", "19"),
        ("West", "6", "4", "7", "17"),
        ("South", "8", "7", "9", "24"),
        ("Total", "21", "18", "21", "60"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(240, 150)
        # (fill or None, text colour or None, bold, italic, {side: (val, sz, colour)})
        self.cells: list[list[tuple[Any, ...]]] = []

    def set_format(self, settings: dict[str, Any]) -> None:
        from atboffice.modules.writer.layout.table_layout import (
            _shd_is_explicit,
            resolve_cell_borders,
            resolve_cell_style,
            resolve_table_style_props,
        )
        from atboffice.modules.writer.models.document import Document
        from atboffice.modules.writer.models.styles import builtin_styles
        from atboffice.modules.writer.models.table import create_simple_table
        from atboffice.modules.writer.models.table_autoformat import ensure_table_style

        doc = Document()
        doc.styles = builtin_styles()
        n = len(self.SAMPLE)
        tbl = create_simple_table(n, n)
        tbl.tbl_pr.borders = {}
        tbl.tbl_pr.style = ensure_table_style(
            doc,
            gallery_name(str(settings.get("style", ""))) or "Table Normal",
            borders=bool(settings.get("borders", True)),
            shading=bool(settings.get("shading", True)),
            font=bool(settings.get("font", True)),
            color=bool(settings.get("color", True)),
        )
        tbl.tbl_pr.look = {
            "firstRow": bool(settings.get("heading_rows", True)),
            "firstCol": bool(settings.get("first_col", True)),
            "lastRow": bool(settings.get("last_row", False)),
            "lastCol": bool(settings.get("last_col", False)),
        }
        props = resolve_table_style_props(doc, tbl)
        self.cells = []
        for r in range(n):
            row: list[tuple[Any, ...]] = []
            for c in range(n):
                cs = resolve_cell_style(tbl, props, r, c, n, n)
                shd = cs["tc_pr"].get("shd")
                if not _shd_is_explicit(shd):
                    shd = props["shd"]
                fill = shd.effective_fill() if shd is not None else None
                bds = resolve_cell_borders(props["borders"], {}, r, c, 1, 1, n, n, cs["borders"])
                r_pr = cs["r_pr"]
                text_color = None if r_pr.color in ("", "auto") else f"#{r_pr.color}"
                sides = {
                    k: (b.val, b.sz, b.color)
                    for k, b in bds.items()
                    if b.val not in ("none", "nil")
                }
                row.append((fill, text_color, bool(r_pr.b), bool(r_pr.i), sides))
            self.cells.append(row)
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QPainter, QPen

        from atboffice.ui.styles.luna_2003 import ui_font

        painter = QPainter(self)
        pal = self.palette()
        painter.fillRect(self.rect(), pal.base())
        if not self.cells:
            painter.end()
            return
        n = len(self.cells)
        margin = 8.0
        cw = (self.width() - 2 * margin) / n
        ch = (self.height() - 2 * margin) / n
        for r, row in enumerate(self.cells):
            for c, (fill, color, bold, italic, _sides) in enumerate(row):
                rect = QRectF(margin + c * cw, margin + r * ch, cw, ch)
                if fill:
                    painter.fillRect(rect, QColor(fill))
                font = ui_font(bold=bold)
                font.setItalic(italic)
                painter.setFont(font)
                painter.setPen(QColor(color) if color else pal.text().color())
                align = Qt.AlignmentFlag.AlignVCenter | (
                    Qt.AlignmentFlag.AlignLeft if c == 0 else Qt.AlignmentFlag.AlignRight
                )
                painter.drawText(rect.adjusted(3, 0, -3, 0), int(align), self.SAMPLE[r][c])
        for r, row in enumerate(self.cells):
            for c, cell in enumerate(row):
                x0, y0 = margin + c * cw, margin + r * ch
                x1, y1 = x0 + cw, y0 + ch
                lines = {
                    "top": (x0, y0, x1, y0),
                    "bottom": (x0, y1, x1, y1),
                    "left": (x0, y0, x0, y1),
                    "right": (x1, y0, x1, y1),
                }
                for side, (val, sz, col) in cell[4].items():
                    if side not in lines:
                        continue
                    pen = QPen(QColor(pal.text().color() if col == "auto" else f"#{col}"))
                    pen.setWidthF(max(1.0, float(sz) * (2.0 if val == "double" else 1.0)))
                    painter.setPen(pen)
                    painter.drawLine(*[int(v) for v in lines[side]])
        painter.end()


class TableAutoFormatDialog(QDialog):
    """Table AutoFormat Styles gallery dialog (表格自动套用格式)."""

    STYLES = list(AUTOFORMAT_STYLE_NAMES)

    def __init__(self, current_style: str = "Table Grid 1", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("表格自动套用格式"))
        self.resize(560, 440)

        main_layout = QVBoxLayout(self)

        h_content = QHBoxLayout()

        # Left: Styles list
        v_list = QVBoxLayout()
        self.lbl_styles = QLabel(safe_tr("表格样式(&T):"), self)
        v_list.addWidget(self.lbl_styles)
        self.list_styles = QListWidget(self)
        current = gallery_name(current_style) or current_style
        for s in self.STYLES:
            item = QListWidgetItem(s)
            self.list_styles.addItem(item)
            if s == current:
                self.list_styles.setCurrentItem(item)
        if not self.list_styles.currentItem() and self.list_styles.count() > 0:
            self.list_styles.setCurrentRow(0)
        self.lbl_styles.setBuddy(self.list_styles)
        v_list.addWidget(self.list_styles)
        h_content.addLayout(v_list, 1)

        # Right: Live Preview
        v_prev = QVBoxLayout()
        self.lbl_preview = QLabel(safe_tr("预览:"), self)
        v_prev.addWidget(self.lbl_preview)
        self.preview = _AutoFormatPreview(self)
        v_prev.addWidget(self.preview)
        h_content.addLayout(v_prev, 2)
        main_layout.addLayout(h_content)

        # Bottom options: Formats to apply & Special formats
        h_opts = QHBoxLayout()

        self.grp_apply = QGroupBox(safe_tr("要应用的格式"), self)
        l_apply = QVBoxLayout(self.grp_apply)
        self.chk_borders = QCheckBox(safe_tr("边框(&B)"), self.grp_apply)
        self.chk_shading = QCheckBox(safe_tr("底纹(&S)"), self.grp_apply)
        self.chk_font = QCheckBox(safe_tr("字体(&F)"), self.grp_apply)
        self.chk_color = QCheckBox(safe_tr("颜色(&C)"), self.grp_apply)
        self.chk_borders.setChecked(True)
        self.chk_shading.setChecked(True)
        self.chk_font.setChecked(True)
        self.chk_color.setChecked(True)
        l_apply.addWidget(self.chk_borders)
        l_apply.addWidget(self.chk_shading)
        l_apply.addWidget(self.chk_font)
        l_apply.addWidget(self.chk_color)
        h_opts.addWidget(self.grp_apply)

        self.grp_special = QGroupBox(safe_tr("将特殊格式应用于"), self)
        l_special = QVBoxLayout(self.grp_special)
        self.chk_heading_rows = QCheckBox(safe_tr("首行(&H)"), self.grp_special)
        self.chk_first_col = QCheckBox(safe_tr("首列(&I)"), self.grp_special)
        self.chk_last_row = QCheckBox(safe_tr("末行(&L)"), self.grp_special)
        self.chk_last_col = QCheckBox(safe_tr("末列(&A)"), self.grp_special)
        self.chk_heading_rows.setChecked(True)
        self.chk_first_col.setChecked(True)
        l_special.addWidget(self.chk_heading_rows)
        l_special.addWidget(self.chk_first_col)
        l_special.addWidget(self.chk_last_row)
        l_special.addWidget(self.chk_last_col)
        h_opts.addWidget(self.grp_special)

        main_layout.addLayout(h_opts)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

        self.list_styles.currentItemChanged.connect(self._refresh_preview)
        for chk in (
            self.chk_borders,
            self.chk_shading,
            self.chk_font,
            self.chk_color,
            self.chk_heading_rows,
            self.chk_first_col,
            self.chk_last_row,
            self.chk_last_col,
        ):
            chk.toggled.connect(self._refresh_preview)
        self._refresh_preview()

    def _refresh_preview(self, *_args: Any) -> None:
        self.preview.set_format(self.get_format_settings())

    def get_format_settings(self) -> dict[str, Any]:
        item = self.list_styles.currentItem()
        return {
            "style": item.text() if item else "Table Grid 1",
            "borders": self.chk_borders.isChecked(),
            "shading": self.chk_shading.isChecked(),
            "font": self.chk_font.isChecked(),
            "color": self.chk_color.isChecked(),
            "heading_rows": self.chk_heading_rows.isChecked(),
            "first_col": self.chk_first_col.isChecked(),
            "last_row": self.chk_last_row.isChecked(),
            "last_col": self.chk_last_col.isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("表格自动套用格式"))
        self.lbl_styles.setText(safe_tr("表格样式(&T):"))
        self.lbl_preview.setText(safe_tr("预览:"))
        self.grp_apply.setTitle(safe_tr("要应用的格式"))
        self.chk_borders.setText(safe_tr("边框(&B)"))
        self.chk_shading.setText(safe_tr("底纹(&S)"))
        self.chk_font.setText(safe_tr("字体(&F)"))
        self.chk_color.setText(safe_tr("颜色(&C)"))
        self.grp_special.setTitle(safe_tr("将特殊格式应用于"))
        self.chk_heading_rows.setText(safe_tr("首行(&H)"))
        self.chk_first_col.setText(safe_tr("首列(&I)"))
        self.chk_last_row.setText(safe_tr("末行(&L)"))
        self.chk_last_col.setText(safe_tr("末列(&A)"))


# Sort-by types in the order of the dialog's type combo boxes.
_SORT_TYPES = ("text", "number", "date")


class TableSortDialog(QDialog):
    """Sort Text or Table dialog with 3 sort tiers (排序)."""

    def __init__(self, column_count: int = 3, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("排序"))
        self.resize(360, 320)

        layout = QVBoxLayout(self)

        columns = [f"{safe_tr('列')} {i + 1}" for i in range(max(1, column_count))]

        # Tier 1: Sort by
        self.grp_1 = QGroupBox(safe_tr("主要关键字"), self)
        l_1 = QHBoxLayout(self.grp_1)
        self.combo_col1 = QComboBox(self.grp_1)
        self.combo_col1.addItems(columns)
        self.combo_type1 = QComboBox(self.grp_1)
        self.combo_type1.addItems([safe_tr("笔划/拼音"), safe_tr("数字"), safe_tr("日期")])
        self.radio_asc1 = QRadioButton(safe_tr("升序(&A)"), self.grp_1)
        self.radio_desc1 = QRadioButton(safe_tr("降序(&D)"), self.grp_1)
        self.radio_asc1.setChecked(True)
        l_1.addWidget(self.combo_col1)
        l_1.addWidget(self.combo_type1)
        l_1.addWidget(self.radio_asc1)
        l_1.addWidget(self.radio_desc1)
        layout.addWidget(self.grp_1)

        # Tier 2: Then by
        self.grp_2 = QGroupBox(safe_tr("次要关键字"), self)
        l_2 = QHBoxLayout(self.grp_2)
        self.combo_col2 = QComboBox(self.grp_2)
        self.combo_col2.addItems([safe_tr("(无)")] + columns)
        self.combo_type2 = QComboBox(self.grp_2)
        self.combo_type2.addItems([safe_tr("笔划/拼音"), safe_tr("数字"), safe_tr("日期")])
        self.radio_asc2 = QRadioButton(safe_tr("升序(&S)"), self.grp_2)
        self.radio_desc2 = QRadioButton(safe_tr("降序(&E)"), self.grp_2)
        self.radio_asc2.setChecked(True)
        l_2.addWidget(self.combo_col2)
        l_2.addWidget(self.combo_type2)
        l_2.addWidget(self.radio_asc2)
        l_2.addWidget(self.radio_desc2)
        layout.addWidget(self.grp_2)

        # Tier 3: Then by
        self.grp_3 = QGroupBox(safe_tr("第三关键字"), self)
        l_3 = QHBoxLayout(self.grp_3)
        self.combo_col3 = QComboBox(self.grp_3)
        self.combo_col3.addItems([safe_tr("(无)")] + columns)
        self.combo_type3 = QComboBox(self.grp_3)
        self.combo_type3.addItems([safe_tr("笔划/拼音"), safe_tr("数字"), safe_tr("日期")])
        self.radio_asc3 = QRadioButton(safe_tr("升序(&C)"), self.grp_3)
        self.radio_desc3 = QRadioButton(safe_tr("降序(&N)"), self.grp_3)
        self.radio_asc3.setChecked(True)
        l_3.addWidget(self.combo_col3)
        l_3.addWidget(self.combo_type3)
        l_3.addWidget(self.radio_asc3)
        l_3.addWidget(self.radio_desc3)
        layout.addWidget(self.grp_3)

        # Header row options
        self.grp_hdr = QGroupBox(safe_tr("我的列表"), self)
        h_hdr = QHBoxLayout(self.grp_hdr)
        self.radio_has_header = QRadioButton(safe_tr("有标题行(&R)"), self.grp_hdr)
        self.radio_no_header = QRadioButton(safe_tr("无标题行(&O)"), self.grp_hdr)
        self.radio_has_header.setChecked(True)
        h_hdr.addWidget(self.radio_has_header)
        h_hdr.addWidget(self.radio_no_header)
        layout.addWidget(self.grp_hdr)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def get_sort_criteria(self) -> dict[str, Any]:
        return {
            "key1": {
                "column": self.combo_col1.currentIndex(),
                "type": _SORT_TYPES[max(0, self.combo_type1.currentIndex())],
                "ascending": self.radio_asc1.isChecked(),
            },
            "key2": {
                "column": self.combo_col2.currentIndex() - 1,
                "type": _SORT_TYPES[max(0, self.combo_type2.currentIndex())],
                "ascending": self.radio_asc2.isChecked(),
            },
            "key3": {
                "column": self.combo_col3.currentIndex() - 1,
                "type": _SORT_TYPES[max(0, self.combo_type3.currentIndex())],
                "ascending": self.radio_asc3.isChecked(),
            },
            "has_header": self.radio_has_header.isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("排序"))
        self.grp_1.setTitle(safe_tr("主要关键字"))
        self.grp_2.setTitle(safe_tr("次要关键字"))
        self.grp_3.setTitle(safe_tr("第三关键字"))
        self.grp_hdr.setTitle(safe_tr("我的列表"))
        self.radio_has_header.setText(safe_tr("有标题行(&R)"))
        self.radio_no_header.setText(safe_tr("无标题行(&O)"))


class TableFormulaDialog(QDialog):
    """Table Formula Calculation dialog (公式)."""

    def __init__(self, default_formula: str = "=SUM(ABOVE)", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(safe_tr("公式"))
        self.resize(340, 200)

        layout = QVBoxLayout(self)
        f_layout = QFormLayout()

        self.edit_formula = QLineEdit(default_formula, self)

        self.combo_format = QComboBox(self)
        self.combo_format.setEditable(True)
        self.combo_format.addItems(
            [
                "0",
                "0.00",
                "#,##0",
                "#,##0.00",
                "$#,##0.00;($#,##0.00)",
                "0%",
                "0.00%",
            ]
        )

        self.combo_function = QComboBox(self)
        self.combo_function.addItems(
            [
                safe_tr("(粘贴函数)"),
                "ABS",
                "AND",
                "AVERAGE",
                "COUNT",
                "FALSE",
                "IF",
                "INT",
                "MAX",
                "MIN",
                "MOD",
                "NOT",
                "OR",
                "PRODUCT",
                "ROUND",
                "SIGN",
                "SUM",
                "TRUE",
            ]
        )
        self.combo_function.currentIndexChanged.connect(self._on_function_selected)

        self.lbl_formula = QLabel(safe_tr("公式(&F):"), self)
        self.lbl_format = QLabel(safe_tr("数字格式(&N):"), self)
        self.lbl_function = QLabel(safe_tr("粘贴函数(&P):"), self)

        f_layout.addRow(self.lbl_formula, self.edit_formula)
        f_layout.addRow(self.lbl_format, self.combo_format)
        f_layout.addRow(self.lbl_function, self.combo_function)
        layout.addLayout(f_layout)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def _on_function_selected(self, index: int) -> None:
        if index > 0:
            fn = self.combo_function.itemText(index)
            cur = self.edit_formula.text().strip()
            if not cur or cur == "=":
                self.edit_formula.setText(f"={fn}()")
            else:
                self.edit_formula.setText(f"{cur}{fn}()")

    def get_formula_data(self) -> tuple[str, str]:
        return (self.edit_formula.text(), self.combo_format.currentText())

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("公式"))
        self.lbl_formula.setText(safe_tr("公式(&F):"))
        self.lbl_format.setText(safe_tr("数字格式(&N):"))
        self.lbl_function.setText(safe_tr("粘贴函数(&P):"))
