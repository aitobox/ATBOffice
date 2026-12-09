# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint 2003 LettersArt (WordArt) Gallery and Text Editor Dialogs for Lectern."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QLinearGradient,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import ui_font


def _w_style(
    name: str,
    fill: str | None = None,
    stroke: str | None = None,
    grad: tuple[str, str] | None = None,
    warp: str = "plain",
    shadow: bool = False,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": name,
        "fill": fill,
        "stroke": stroke,
        "grad": grad,
        "warp": warp,
    }
    if shadow:
        item["shadow"] = True
    return item


WORDART_30_STYLES: list[dict[str, Any]] = [
    # Row 1
    _w_style("Style 1", fill="#000000"),
    _w_style("Style 2", fill="#FFFFFF", stroke="#000000"),
    _w_style("Style 3", grad=("#3366FF", "#99CCFF")),
    _w_style("Style 4", fill="#C0C0C0", stroke="#404040", shadow=True),
    _w_style("Style 5", stroke="#993300", grad=("#FF6600", "#FFCC00"), warp="arch_up"),
    _w_style("Style 6", fill="#3366CC", warp="wave1", shadow=True),
    # Row 2
    _w_style("Style 7", stroke="#000000", grad=("#FFFFFF", "#808080"), shadow=True),
    _w_style("Style 8", fill="#CC0000", stroke="#660000", warp="slant_up"),
    _w_style("Style 9", grad=("#00CC99", "#006666"), shadow=True),
    _w_style("Style 10", fill="#FFFF00", stroke="#FF6600", shadow=True),
    _w_style("Style 11", grad=("#CC99FF", "#660099"), warp="arch_down"),
    _w_style("Style 12", fill="#006600", stroke="#003300", warp="triangle"),
    # Row 3
    _w_style("Style 13", stroke="#663300", grad=("#FFCC00", "#CC6600"), shadow=True),
    _w_style("Style 14", fill="#000080", warp="chevron", shadow=True),
    _w_style("Style 15", stroke="#000000", grad=("#E6E6E6", "#333333")),
    _w_style("Style 16", fill="#FF99CC", stroke="#CC0066", warp="wave1", shadow=True),
    _w_style("Style 17", grad=("#66CCFF", "#003399"), warp="can_up", shadow=True),
    _w_style("Style 18", fill="#996633", stroke="#663300", warp="slant_down"),
    # Row 4
    _w_style(
        "Style 19", stroke="#996600", grad=("#FFFF99", "#FF9900"), warp="arch_up", shadow=True
    ),
    _w_style("Style 20", fill="#00CCFF", stroke="#006699"),
    _w_style("Style 21", grad=("#FF0000", "#660000"), shadow=True),
    _w_style("Style 22", fill="#808080", shadow=True),
    _w_style("Style 23", stroke="#006600", grad=("#99FF99", "#009900"), warp="circle"),
    _w_style("Style 24", fill="#FF6600", warp="triangle", shadow=True),
    # Row 5
    _w_style("Style 25", grad=("#000000", "#808080")),
    _w_style("Style 26", fill="#FFFFFF", stroke="#3366CC", warp="arch_up", shadow=True),
    _w_style("Style 27", grad=("#CC66FF", "#3399FF"), warp="wave1"),
    _w_style("Style 28", fill="#003366", stroke="#99CCFF", warp="slant_up", shadow=True),
    _w_style("Style 29", stroke="#990033", grad=("#FFCCCC", "#FF3366"), warp="chevron"),
    _w_style("Style 30", fill="#669900", warp="can_up", shadow=True),
]


class WordArtGalleryDialog(QDialog):
    """30-style WordArt Style Gallery selection grid."""

    def __init__(
        self,
        current_index: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.selected_style_index: int = max(0, min(29, current_index))
        self.style_buttons: list[QPushButton] = []
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle(safe_tr("艺术字库"))
        self.resize(520, 360)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        self.lbl_title = QLabel(safe_tr("选择艺术字样式:"), self)
        self.lbl_title.setFont(ui_font(9, bold=True))
        main_layout.addWidget(self.lbl_title)

        # 5x6 Grid of WordArt style cards
        self.grid_container = QWidget(self)
        self.grid_container.setStyleSheet("background-color: #FFFFFF; border: 1px solid #7B9EBD;")
        grid_layout = QGridLayout(self.grid_container)
        grid_layout.setContentsMargins(6, 6, 6, 6)
        grid_layout.setSpacing(4)

        for i, style in enumerate(WORDART_30_STYLES):
            btn = QPushButton(self.grid_container)
            btn.setFixedSize(76, 48)
            btn.setIcon(self._create_style_icon(style, i + 1))
            btn.setIconSize(QSize(72, 44))
            btn.setCheckable(True)
            btn.setChecked(i == self.selected_style_index)
            btn.setStyleSheet(
                """
                QPushButton {
                    border: 1px solid #D0D0D0;
                    background-color: #FFFFFF;
                }
                QPushButton:hover {
                    border: 1px solid #0A246A;
                    background-color: #E5EEF8;
                }
                QPushButton:checked {
                    border: 2px solid #0A246A;
                    background-color: #B6BDD2;
                }
                """
            )
            btn.clicked.connect(lambda ch=False, idx=i: self._select_style(idx))
            self.style_buttons.append(btn)
            grid_layout.addWidget(btn, i // 6, i % 6)

        main_layout.addWidget(self.grid_container, 1)

        # OK / Cancel Buttons
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

    def _create_style_icon(self, style: dict[str, Any], number: int) -> QIcon:
        pix = QPixmap(72, 44)
        pix.fill(QColor("#FFFFFF"))
        painter = QPainter(pix)
        try:
            r = QRectF(2, 2, 68, 40)
            grad_info = style.get("grad")
            if grad_info:
                grad = QLinearGradient(r.topLeft(), r.bottomLeft())
                grad.setColorAt(0, QColor(grad_info[0]))
                grad.setColorAt(1, QColor(grad_info[1]))
                painter.setPen(QColor(style.get("stroke") or grad_info[1]))
                painter.setBrush(QBrush(grad))
            else:
                fill_col = QColor(style.get("fill") or "#000000")
                painter.setBrush(QBrush(fill_col))
                painter.setPen(QColor(style.get("stroke") or fill_col))

            font = QFont("Arial Black", 10, QFont.Weight.Bold)
            if style.get("warp") in ("slant_up", "slant_down"):
                font.setItalic(True)
            painter.setFont(font)

            if style.get("shadow"):
                painter.save()
                painter.setPen(QColor("#B0B0B0"))
                painter.drawText(r.translated(2, 2), Qt.AlignmentFlag.AlignCenter, "WordArt")
                painter.restore()

            painter.drawText(r, Qt.AlignmentFlag.AlignCenter, "WordArt")
        finally:
            painter.end()
        return QIcon(pix)

    def _select_style(self, index: int) -> None:
        self.selected_style_index = index
        for i, btn in enumerate(self.style_buttons):
            btn.setChecked(i == index)

    def get_selected_style(self) -> dict[str, Any]:
        """Return the dictionary configuration of the chosen WordArt style."""
        return dict(WORDART_30_STYLES[self.selected_style_index])

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("艺术字库"))
        self.lbl_title.setText(safe_tr("选择艺术字样式:"))


class EditWordArtTextDialog(QDialog):
    """Dialog for editing WordArt text string, font, size, bold and italic."""

    def __init__(
        self,
        initial_text: str = "",
        initial_font: str = "Arial Black",
        initial_size: int = 36,
        bold: bool = True,
        italic: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.initial_text = initial_text or safe_tr("请在此键入您自己的内容")
        self.initial_font = initial_font
        self.initial_size = initial_size
        self.initial_bold = bold
        self.initial_italic = italic
        self._init_ui()

    def _init_ui(self) -> None:
        self.setWindowTitle(safe_tr("编辑“艺术字”文字"))
        self.resize(460, 280)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        # Row 1: Font, Size, Bold, Italic
        top_row = QHBoxLayout()
        self.lbl_font = QLabel(safe_tr("字体(&F):"), self)
        self.combo_font = QComboBox(self)
        font_list = [
            "Arial Black",
            "Impact",
            "Arial",
            "Times New Roman",
            "Georgia",
            "Trebuchet MS",
            "Verdana",
            "SimHei",
            "Microsoft YaHei",
        ]
        for f in QFontDatabase.families():
            if f not in font_list:
                font_list.append(f)
        for f in font_list:
            self.combo_font.addItem(f)
        idx_f = self.combo_font.findText(self.initial_font)
        if idx_f >= 0:
            self.combo_font.setCurrentIndex(idx_f)

        self.lbl_size = QLabel(safe_tr("字号(&S):"), self)
        self.combo_size = QComboBox(self)
        for sz in [20, 24, 28, 32, 36, 40, 44, 48, 54, 60, 66, 72, 80, 96]:
            self.combo_size.addItem(str(sz), sz)
        idx_sz = self.combo_size.findData(self.initial_size)
        if idx_sz >= 0:
            self.combo_size.setCurrentIndex(idx_sz)

        self.btn_bold = QPushButton("B", self)
        self.btn_bold.setCheckable(True)
        self.btn_bold.setChecked(self.initial_bold)
        self.btn_bold.setFixedWidth(28)
        font_b = self.btn_bold.font()
        font_b.setBold(True)
        self.btn_bold.setFont(font_b)

        self.btn_italic = QPushButton("I", self)
        self.btn_italic.setCheckable(True)
        self.btn_italic.setChecked(self.initial_italic)
        self.btn_italic.setFixedWidth(28)
        font_i = self.btn_italic.font()
        font_i.setItalic(True)
        self.btn_italic.setFont(font_i)

        top_row.addWidget(self.lbl_font)
        top_row.addWidget(self.combo_font, 1)
        top_row.addWidget(self.lbl_size)
        top_row.addWidget(self.combo_size)
        top_row.addWidget(self.btn_bold)
        top_row.addWidget(self.btn_italic)
        main_layout.addLayout(top_row)

        # Row 2: Text input area
        self.lbl_text = QLabel(safe_tr("文字(&T):"), self)
        main_layout.addWidget(self.lbl_text)

        self.text_edit = QPlainTextEdit(self)
        self.text_edit.setPlainText(self.initial_text)
        main_layout.addWidget(self.text_edit, 1)

        # Connect live font update
        self.combo_font.currentTextChanged.connect(self._update_editor_font)
        self.combo_size.currentIndexChanged.connect(self._update_editor_font)
        self.btn_bold.toggled.connect(self._update_editor_font)
        self.btn_italic.toggled.connect(self._update_editor_font)
        self._update_editor_font()

        # OK / Cancel Buttons
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

    def _update_editor_font(self) -> None:
        font_name = self.combo_font.currentText()
        font_sz = self.combo_size.currentData() or 18
        # Scaled down font size for editor area readability
        f = QFont(font_name, min(24, max(12, int(font_sz // 2))))
        f.setBold(self.btn_bold.isChecked())
        f.setItalic(self.btn_italic.isChecked())
        self.text_edit.setFont(f)

    def get_wordart_data(self) -> dict[str, Any]:
        """Return the edited WordArt text and typography configuration."""
        return {
            "text": self.text_edit.toPlainText(),
            "font": self.combo_font.currentText(),
            "size": self.combo_size.currentData() or 36,
            "bold": self.btn_bold.isChecked(),
            "italic": self.btn_italic.isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("编辑“艺术字”文字"))
        self.lbl_font.setText(safe_tr("字体(&F):"))
        self.lbl_size.setText(safe_tr("字号(&S):"))
        self.lbl_text.setText(safe_tr("文字(&T):"))
