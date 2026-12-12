# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office 2003 classic appearance theme selector dialog with live preview."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.settings import get_app_settings
from atboffice.ui.styles.luna_2003 import (
    COLOR_THEME_ITEMS,
    apply_theme_globally,
    current_ui_colors,
    normalize_color_theme,
    normalize_ui_style,
    read_saved_theme_and_style,
    theme_tokens,
    ui_font_style,
)


class ThemePreviewCanvas(QWidget):
    """Miniature visual drawing representing the window dock and command bar."""

    def __init__(self, theme_key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme_key = theme_key
        self.setFixedHeight(40)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().Policy.Fixed)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w = self.width()
        h = self.height()

        tok = theme_tokens(normalize_color_theme(self.theme_key))
        dock = QColor(tok.dock_top)
        tb_a = QColor(tok.tb_a)
        tb_b = QColor(tok.tb_b)
        tb_c = QColor(tok.tb_c)
        border = QColor(tok.hot_border)

        # Draw dock background
        painter.fillRect(0, 0, w, h, dock)

        # Draw simulated command toolbar
        tb_rect_h = 24
        painter.fillRect(6, 6, w - 12, tb_rect_h, tb_a)
        painter.fillRect(6, 6 + 8, w - 12, tb_rect_h - 8, tb_b)
        painter.fillRect(6, 6 + 16, w - 12, tb_rect_h - 16, tb_c)
        painter.setPen(border)
        painter.drawRect(6, 6, w - 12, tb_rect_h)

        # Draw miniature tool buttons inside toolbar
        btn_w = 18
        for i in range(4):
            bx = 12 + i * (btn_w + 4)
            painter.fillRect(bx, 9, btn_w, 18, QColor(255, 255, 255, 120))
            painter.drawRect(bx, 9, btn_w, 18)


class ThemeCard(QFrame):
    """Clickable interactive card component showcasing a single theme."""

    clicked = Signal(str)

    def __init__(
        self,
        theme_key: str,
        title: str,
        description: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_key = theme_key
        self.title_text = title
        self.desc_text = description
        self.is_selected = False

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(185)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # Preview Swatch
        self.preview = ThemePreviewCanvas(theme_key, self)
        layout.addWidget(self.preview)

        # Title & Checkmark Header
        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setFont(ui_font_style("headline"))
        c = current_ui_colors(self)
        self.lbl_title.setStyleSheet(f"color: {c.text};")
        hdr.addWidget(self.lbl_title)

        hdr.addStretch(1)
        self.lbl_badge = QLabel("", self)
        self.lbl_badge.setFont(ui_font_style("caption", bold=True))
        hdr.addWidget(self.lbl_badge)
        layout.addLayout(hdr)

        # Description
        self.lbl_desc = QLabel(description, self)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setMinimumHeight(62)
        self.lbl_desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.lbl_desc.setFont(ui_font_style("subheadline"))
        self.lbl_desc.setStyleSheet(f"color: {c.muted};")
        layout.addWidget(self.lbl_desc)
        layout.addStretch(1)

        self._update_style()

    def set_selected(self, selected: bool) -> None:
        """Update active selection state and redraw borders."""
        self.is_selected = selected
        self._update_style()

    def _update_style(self) -> None:
        c = current_ui_colors(self)
        if self.is_selected:
            self.setStyleSheet(
                f"ThemeCard {{ background: {c.selected_bg}; border: 2px solid {c.accent}; "
                "border-radius: 8px; }"
            )
            self.lbl_badge.setText("✓ " + safe_tr("当前"))
            self.lbl_badge.setStyleSheet(f"color: {c.accent}; font-weight: bold;")
        else:
            self.setStyleSheet(
                f"ThemeCard {{ background: {c.base}; border: 1px solid {c.border}; "
                "border-radius: 8px; }"
                f"ThemeCard:hover {{ border: 1px solid {c.accent}; background: {c.hover_bg}; }}"
            )
            self.lbl_badge.setText("")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Emit clicked signal when user clicks anywhere on the card."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.theme_key)
        super().mousePressEvent(event)


class ThemeDialog(QDialog):
    """Unified theme dialog with orthogonal Color Palette and UI Style selection."""

    def __init__(self, parent: QWidget | None = None, mode: str | None = None) -> None:
        super().__init__(parent)
        self.mode = mode
        self.settings = get_app_settings()
        self.initial_theme, self.initial_style = read_saved_theme_and_style(self.settings)
        self.selected_theme = self.initial_theme
        self.selected_style = self.initial_style
        self.live_preview = True
        self._accepted = False

        self.color_cards: dict[str, ThemeCard] = {}
        self.style_cards: dict[str, SuiteThemeCard] = {}
        self.cards: dict[str, ThemeCard] = self.color_cards
        self._build_ui()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        self.resize(960, 790)
        self.setMinimumSize(880, 740)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Header description
        self.lbl_header = QLabel(
            safe_tr("自由组合配色方案与界面样式，点击任意卡片可即时预览所有打开窗口的效果。"),
            self,
        )
        self.lbl_header.setFont(ui_font_style("body"))
        self.lbl_header.setWordWrap(True)
        root.addWidget(self.lbl_header)

        section_font = ui_font_style("headline")

        # Section 1: Color Themes (5 cards in a 3x2 grid)
        self.lbl_classic_section = QLabel(safe_tr("配色方案"), self)
        self.lbl_classic_section.setFont(section_font)
        root.addWidget(self.lbl_classic_section)

        grid = QGridLayout()
        grid.setSpacing(10)

        for idx, (t_key, t_title, t_desc) in enumerate(COLOR_THEME_ITEMS):
            r, c = divmod(idx, 3)
            card = ThemeCard(t_key, safe_tr(t_title), safe_tr(t_desc), self)
            card.clicked.connect(self._on_color_selected)
            if t_key == self.selected_theme:
                card.set_selected(True)
            self.color_cards[t_key] = card
            grid.addWidget(card, r, c)
        for c in range(3):
            grid.setColumnStretch(c, 1)

        root.addLayout(grid)

        # Section 2: UI Styles / Layout (3 cards in a 1x3 row, dynamically colored)
        self.lbl_suite_section = QLabel(safe_tr("界面样式与布局"), self)
        self.lbl_suite_section.setFont(section_font)
        root.addWidget(self.lbl_suite_section)

        style_row = QHBoxLayout()
        style_row.setSpacing(10)

        for s_key, s_title, s_desc, layout_type in UI_STYLE_ITEMS:
            style_card = SuiteThemeCard(
                s_key,
                safe_tr(s_title),
                safe_tr(s_desc),
                layout_type,
                color_theme=self.selected_theme,
                parent=self,
            )
            style_card.clicked.connect(self._on_style_selected)
            if s_key == self.selected_style:
                style_card.set_selected(True)
            self.style_cards[s_key] = style_card
            style_row.addWidget(style_card)

        root.addLayout(style_row)

        # Live preview checkbox
        self.chk_live_preview = QCheckBox(safe_tr("即时预览主题效果"), self)
        self.chk_live_preview.setChecked(True)
        self.chk_live_preview.toggled.connect(self._on_live_preview_toggled)
        root.addWidget(self.chk_live_preview)

        # Button Box
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self._on_reject)
        root.addWidget(self.button_box)

    def _on_live_preview_toggled(self, checked: bool) -> None:
        self.live_preview = checked
        if checked:
            apply_theme_globally(self.selected_theme, style=self.selected_style)
        else:
            apply_theme_globally(self.initial_theme, style=self.initial_style)

    def _on_color_selected(self, color_key: str) -> None:
        normalized = normalize_color_theme(color_key)
        for k, card in self.color_cards.items():
            card.set_selected(k == normalized)
        self.selected_theme = normalized

        for style_card in self.style_cards.values():
            style_card.preview.set_color_theme(normalized)

        if self.live_preview:
            apply_theme_globally(self.selected_theme, style=self.selected_style)

    def _on_style_selected(self, style_key: str) -> None:
        normalized = normalize_ui_style(style_key)
        for k, card in self.style_cards.items():
            card.set_selected(k == normalized)
        self.selected_style = normalized

        if self.live_preview:
            apply_theme_globally(self.selected_theme, style=self.selected_style)

    def _on_card_selected(self, theme_key: str) -> None:
        """Backward-compatible single-argument card selection helper."""
        if (theme_key or "").lower().strip() == "paper2016":
            self._on_color_selected("paper")
            self._on_style_selected("ribbon")
            return
        self._on_color_selected(theme_key)

    def _on_accept(self) -> None:
        self._accepted = True
        self.settings.set_value("theme/active_theme", self.selected_theme)
        self.settings.set_value("theme/ui_style", self.selected_style)
        apply_theme_globally(self.selected_theme, style=self.selected_style)
        self.accept()

    def _on_reject(self) -> None:
        self.reject()

    def reject(self) -> None:
        if not self._accepted:
            saved_color, saved_style = read_saved_theme_and_style(self.settings)
            if (
                self.selected_theme != self.initial_theme
                or self.selected_style != self.initial_style
                or saved_color != self.initial_theme
                or saved_style != self.initial_style
            ):
                apply_theme_globally(self.initial_theme, style=self.initial_style)
        super().reject()

    def retranslate_ui(self) -> None:
        """Update localized UI text dynamically."""
        self.setWindowTitle(safe_tr("外观主题选择器"))
        self.lbl_header.setText(
            safe_tr("自由组合配色方案与界面样式，点击任意卡片可即时预览所有打开窗口的效果。")
        )
        self.lbl_classic_section.setText(safe_tr("配色方案"))
        self.lbl_suite_section.setText(safe_tr("界面样式与布局"))
        self.chk_live_preview.setText(safe_tr("即时预览主题效果"))
        for t_key, t_title, t_desc in COLOR_THEME_ITEMS:
            if t_key in self.color_cards:
                self.color_cards[t_key].lbl_title.setText(safe_tr(t_title))
                self.color_cards[t_key].lbl_desc.setText(safe_tr(t_desc))
                self.color_cards[t_key]._update_style()
        for s_key, s_title, s_desc, _ in UI_STYLE_ITEMS:
            if s_key in self.style_cards:
                self.style_cards[s_key].lbl_title.setText(safe_tr(s_title))
                self.style_cards[s_key].lbl_desc.setText(safe_tr(s_desc))
                self.style_cards[s_key]._update_style()
                self.style_cards[s_key].preview.update()


UI_STYLE_ITEMS: list[tuple[str, str, str, str]] = [
    (
        "classic",
        "经典 Office 2003",
        "经典渐变立体工具栏与传统菜单栏。",
        "bars",
    ),
    (
        "paper",
        "Paper 现代扁平",
        "柔和扁平表面、圆润控件与传统菜单工具栏。",
        "bars",
    ),
    (
        "ribbon",
        "Ribbon 功能区",
        "柔和扁平选项卡式功能区布局，适配现代办公。",
        "ribbon",
    ),
]


MODERN_THEMES: list[tuple[str, str, str, str]] = UI_STYLE_ITEMS


SUITE_THEMES: list[tuple[str, str, str, str]] = [
    (
        "classic",
        "Classic",
        "The classic blue toolbars and menus.",
        "bars",
    ),
    (
        "paper",
        "Paper",
        "Light and calm: warm paper tones, one teal accent, rounded shapes.",
        "bars",
    ),
    (
        "paper2016",
        "Paper 2016 Ribbon",
        (
            "Paper colours with the classic menus and toolbars; "
            "the tabbed Ribbon layout is not available yet."
        ),
        "ribbon",
    ),
]

_LUNA_THEMES = ("blue", "silver", "olive")


def suite_card_theme(card_key: str, current_theme: str | None) -> str:
    """The theme key a Suite card applies.

    The "Classic" card is the Office 2003 Luna look, not the grey Windows 2000
    "classic" theme: it keeps the current Luna variant and otherwise uses Luna blue.
    """
    if card_key != "classic":
        return card_key
    current = (current_theme or "").lower().strip()
    return current if current in _LUNA_THEMES else "blue"


class SuiteThemePreviewCanvas(QWidget):
    """Miniature visual drawing representing Classic, Paper, or Ribbon style in the chosen color."""

    def __init__(
        self,
        theme_key: str,
        layout_type: str = "bars",
        color_theme: str = "blue",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_key = theme_key
        self.layout_type = layout_type
        self.color_theme = normalize_color_theme(color_theme)
        self.setFixedHeight(68)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().Policy.Fixed)

    def set_color_theme(self, color_theme: str) -> None:
        """Update the preview palette color dynamically and repaint."""
        self.color_theme = normalize_color_theme(color_theme)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w = self.width()
        h = self.height()

        tok = theme_tokens(self.color_theme)
        menu_bg = QColor(tok.tb_a)
        tb_bg = QColor(tok.tb_b)
        tb_c = QColor(tok.tb_c)
        canvas_bg = QColor(tok.dock_bottom)
        pane_bg = QColor(tok.menu_face)
        status_bg = QColor(tok.status_bg)
        accent = QColor(tok.highlight)
        border_col = QColor(tok.tb_border)
        label_col = QColor("#5A5A60" if self.color_theme == "apple" else tok.grip)

        # Background canvas
        painter.fillRect(0, 0, w, h, canvas_bg)

        preview_font = painter.font()
        preview_font.setPointSize(9)
        painter.setFont(preview_font)

        fm = painter.fontMetrics()
        if self.layout_type == "ribbon" or self.theme_key in ("ribbon", "paper2016"):
            # Tab bar
            t_file = safe_tr("文件")
            t_home = safe_tr("开始")
            t_insert = safe_tr("插入")
            x_file = 6
            x_home = max(36, x_file + fm.horizontalAdvance(t_file) + 10)
            w_home = fm.horizontalAdvance(t_home)
            x_insert = max(80, x_home + w_home + 12)
            painter.fillRect(0, 0, w, 13, menu_bg)
            painter.fillRect(x_home - 5, 1, max(32, w_home + 10), 12, QColor("#FFFFFF"))
            painter.setPen(label_col)
            painter.drawText(x_file, 10, t_file)
            painter.drawText(x_home, 10, t_home)
            painter.drawText(x_insert, 10, t_insert)

            # Ribbon panel
            painter.fillRect(0, 12, w, 22, QColor("#FFFFFF"))
            painter.setPen(border_col)
            painter.drawLine(0, 34, w, 34)

            for i in range(5):
                bx = 8 + i * 16
                painter.fillRect(bx, 15, 12, 14, tb_bg)
                if i == 0:
                    painter.fillRect(bx, 15, 12, 14, accent)
            painter.drawLine(96, 14, 96, 32)
            for i in range(3):
                bx = 104 + i * 16
                painter.fillRect(bx, 15, 12, 14, tb_bg)

            top_h = 35
        else:
            # Menu bar
            t_file = safe_tr("文件")
            t_edit = safe_tr("编辑")
            t_view = safe_tr("视图")
            x_file = 6
            x_edit = max(36, x_file + fm.horizontalAdvance(t_file) + 10)
            x_view = max(68, x_edit + fm.horizontalAdvance(t_edit) + 10)
            painter.fillRect(0, 0, w, 12, menu_bg)
            painter.setPen(label_col)
            painter.drawText(x_file, 10, t_file)
            painter.drawText(x_edit, 10, t_edit)
            painter.drawText(x_view, 10, t_view)
            painter.setPen(border_col)

            # Toolbar
            if self.theme_key == "classic":
                painter.fillRect(0, 12, w, 8, menu_bg)
                painter.fillRect(0, 20, w, 8, tb_c)
            else:
                painter.fillRect(0, 12, w, 16, tb_bg)
            painter.drawLine(0, 28, w, 28)
            for i in range(6):
                bx = 8 + i * 14
                is_paper_active = i == 1 and self.theme_key == "paper"
                btn_color = accent if is_paper_active else QColor(255, 255, 255, 180)
                painter.fillRect(bx, 14, 10, 12, btn_color)
                if self.theme_key == "classic":
                    painter.setPen(border_col)
                    painter.drawRect(bx, 14, 10, 12)

            top_h = 28

        # Status bar
        painter.fillRect(0, h - 10, w, 10, status_bg)
        painter.setPen(border_col)
        painter.drawLine(0, h - 10, w, h - 10)

        # Right-side task pane
        pane_w = 42
        painter.fillRect(w - pane_w, top_h, pane_w, h - top_h - 10, pane_bg)
        painter.drawLine(w - pane_w, top_h, w - pane_w, h - 10)

        # Document page in center
        page_x = 24
        page_y = top_h + 4
        page_w = w - pane_w - page_x - 12
        page_h = h - top_h - 18
        if page_w > 20 and page_h > 10:
            painter.fillRect(page_x, page_y, page_w, page_h, QColor("#FFFFFF"))
            painter.setPen(QColor("#E2E8F0"))
            painter.drawRect(page_x, page_y, page_w, page_h)

            painter.setPen(QColor("#CBD5E1"))
            for ly in range(page_y + 4, page_y + page_h - 3, 5):
                painter.drawLine(page_x + 4, ly, page_x + page_w - 6, ly)


class SuiteThemeCard(QFrame):
    """Clickable interactive card component showcasing a single suite appearance theme."""

    clicked = Signal(str)

    def __init__(
        self,
        theme_key: str,
        title: str,
        description: str,
        layout_type: str = "bars",
        color_theme: str = "blue",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_key = theme_key
        self.title_text = title
        self.desc_text = description
        self.layout_type = layout_type
        self.is_selected = False

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(180)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        self.preview = SuiteThemePreviewCanvas(theme_key, layout_type, color_theme, self)
        layout.addWidget(self.preview)

        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setFont(ui_font_style("headline"))
        c = current_ui_colors(self)
        self.lbl_title.setStyleSheet(f"color: {c.text};")
        hdr.addWidget(self.lbl_title)

        hdr.addStretch(1)
        self.lbl_badge = QLabel("", self)
        self.lbl_badge.setFont(ui_font_style("caption", bold=True))
        hdr.addWidget(self.lbl_badge)
        layout.addLayout(hdr)

        # SuiteThemeCard description
        self.lbl_desc = QLabel(description, self)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setMinimumHeight(62)
        self.lbl_desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.lbl_desc.setFont(ui_font_style("subheadline"))
        self.lbl_desc.setStyleSheet(f"color: {c.muted};")
        layout.addWidget(self.lbl_desc)
        layout.addStretch(1)

        self._update_style()

    def set_selected(self, selected: bool) -> None:
        self.is_selected = selected
        self._update_style()

    def _update_style(self) -> None:
        c = current_ui_colors(self)
        if self.is_selected:
            self.setStyleSheet(
                f"SuiteThemeCard {{ background: {c.selected_bg}; border: 2px solid {c.accent}; "
                "border-radius: 8px; }"
            )
            self.lbl_badge.setText("✓ " + safe_tr("当前"))
            self.lbl_badge.setStyleSheet(f"color: {c.accent}; font-weight: bold;")
        else:
            self.setStyleSheet(
                f"SuiteThemeCard {{ background: {c.base}; border: 1px solid {c.border}; "
                "border-radius: 8px; }"
                f"SuiteThemeCard:hover {{ border: 1px solid {c.accent}; "
                f"background: {c.hover_bg}; }}"
            )
            self.lbl_badge.setText("")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.theme_key)
        super().mousePressEvent(event)


SuiteThemeDialog = ThemeDialog
ThemesDialog = ThemeDialog
