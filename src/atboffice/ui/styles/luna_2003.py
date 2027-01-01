# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office 2003 Luna Blue & Luna Silver design system and QSS stylesheets."""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass, fields
from typing import Any, Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QWidget

logger = logging.getLogger(__name__)

# --- Apple Modern Light Color Tokens (WCAG AA Verified) ---
APPLE_DOCK_TOP: Final = "#F5F5F7"
APPLE_DOCK_BOTTOM: Final = "#EFEFF4"
APPLE_TB_A: Final = "#FFFFFF"
APPLE_TB_B: Final = "#F7F7FA"
APPLE_TB_C: Final = "#EAEAEE"
APPLE_TB_BORDER: Final = "#D8D8DF"
APPLE_TB_EDGE: Final = "#E5E5EA"
APPLE_GRIP: Final = "#8E8E93"
APPLE_GRIP_HI: Final = "#FFFFFF"

APPLE_HOT_A: Final = "#E8E8ED"
APPLE_HOT_B: Final = "#E2E2E8"
APPLE_HOT_BORDER: Final = "#C7C7CC"
APPLE_PRESS_A: Final = "#D8D8E0"
APPLE_PRESS_B: Final = "#D1D1D6"
APPLE_PRESS_BORDER: Final = "#AEAEB2"
APPLE_CHK_A: Final = "#E6F0FA"
APPLE_CHK_B: Final = "#D6E6F7"

APPLE_MENU_BORDER: Final = "#D1D1D6"
APPLE_MENU_HOT: Final = "#E6F0FA"
APPLE_MENU_FACE: Final = "#FFFFFF"
APPLE_STATUS_BG: Final = "#F5F5F7"
APPLE_STATUS_SEP: Final = "#D8D8DF"
APPLE_STATUS_SEP_HI: Final = "#FFFFFF"

# --- Luna Blue Color Tokens ---
LUNA_BLUE_DOCK_TOP: Final = "#9EBEF5"
LUNA_BLUE_DOCK_BOTTOM: Final = "#C4DAFA"
LUNA_BLUE_TB_A: Final = "#E3EFFF"
LUNA_BLUE_TB_B: Final = "#CBE1FC"
LUNA_BLUE_TB_C: Final = "#7BA4E0"
LUNA_BLUE_TB_BORDER: Final = "#3B619C"
LUNA_BLUE_TB_EDGE: Final = "#5E85C6"
LUNA_BLUE_GRIP: Final = "#274176"
LUNA_BLUE_GRIP_HI: Final = "#FFFFFF"

LUNA_BLUE_HOT_A: Final = "#FFF4CC"
LUNA_BLUE_HOT_B: Final = "#FFD091"
LUNA_BLUE_HOT_BORDER: Final = "#000080"
LUNA_BLUE_PRESS_A: Final = "#FE803E"
LUNA_BLUE_PRESS_B: Final = "#FFDF9A"
LUNA_BLUE_PRESS_BORDER: Final = "#800000"
LUNA_BLUE_CHK_A: Final = "#FFDF9A"
LUNA_BLUE_CHK_B: Final = "#FFA64C"

LUNA_BLUE_MENU_BORDER: Final = "#002D96"
LUNA_BLUE_MENU_HOT: Final = "#FFEEC2"
LUNA_BLUE_MENU_FACE: Final = "#FCFCF9"
LUNA_BLUE_STATUS_BG: Final = "#D8E2F3"
LUNA_BLUE_STATUS_SEP: Final = "#8EAADB"
LUNA_BLUE_STATUS_SEP_HI: Final = "#E7F0FD"

# --- Luna Silver Color Tokens ---
LUNA_SILVER_DOCK_TOP: Final = "#E8E8F0"
LUNA_SILVER_DOCK_BOTTOM: Final = "#DCDCE6"
LUNA_SILVER_TB_A: Final = "#F6F6F9"
LUNA_SILVER_TB_B: Final = "#EAEAF1"
LUNA_SILVER_TB_C: Final = "#D8D8E5"
LUNA_SILVER_TB_BORDER: Final = "#7C7C8E"
LUNA_SILVER_TB_EDGE: Final = "#A8A8B7"
LUNA_SILVER_GRIP: Final = "#5A5A6E"
LUNA_SILVER_GRIP_HI: Final = "#FFFFFF"

LUNA_SILVER_HOT_A: Final = "#FFF6DC"
LUNA_SILVER_HOT_B: Final = "#FFEEC2"
LUNA_SILVER_HOT_BORDER: Final = "#7A8A9E"
LUNA_SILVER_PRESS_A: Final = "#F9A465"
LUNA_SILVER_PRESS_B: Final = "#FED59B"
LUNA_SILVER_PRESS_BORDER: Final = "#7A4A2E"
LUNA_SILVER_CHK_A: Final = "#FEE2AD"
LUNA_SILVER_CHK_B: Final = "#F9B87A"

LUNA_SILVER_MENU_BORDER: Final = "#666677"
LUNA_SILVER_MENU_HOT: Final = "#FFEEC2"
LUNA_SILVER_MENU_FACE: Final = "#F9F9FA"
LUNA_SILVER_STATUS_BG: Final = "#E2E2EC"
LUNA_SILVER_STATUS_SEP: Final = "#A0A0B0"
LUNA_SILVER_STATUS_SEP_HI: Final = "#FFFFFF"

# --- Luna Olive Green Color Tokens ---
LUNA_OLIVE_DOCK_TOP: Final = "#D1DAC6"
LUNA_OLIVE_DOCK_BOTTOM: Final = "#BDC8B1"
LUNA_OLIVE_TB_A: Final = "#F0F4E8"
LUNA_OLIVE_TB_B: Final = "#E0E8D0"
LUNA_OLIVE_TB_C: Final = "#B8C8A0"
LUNA_OLIVE_TB_BORDER: Final = "#4E6838"
LUNA_OLIVE_TB_EDGE: Final = "#7A9660"
LUNA_OLIVE_GRIP: Final = "#3E562B"
LUNA_OLIVE_GRIP_HI: Final = "#FFFFFF"
LUNA_OLIVE_HOT_A: Final = "#FFF4CC"
LUNA_OLIVE_HOT_B: Final = "#FFD091"
LUNA_OLIVE_HOT_BORDER: Final = "#335A22"
LUNA_OLIVE_PRESS_A: Final = "#FE803E"
LUNA_OLIVE_PRESS_B: Final = "#FFDF9A"
LUNA_OLIVE_PRESS_BORDER: Final = "#6B4210"
LUNA_OLIVE_CHK_A: Final = "#E6F0D8"
LUNA_OLIVE_CHK_B: Final = "#C8DCB0"
LUNA_OLIVE_MENU_BORDER: Final = "#335A22"
LUNA_OLIVE_MENU_HOT: Final = "#FFEEC2"
LUNA_OLIVE_MENU_FACE: Final = "#FCFCF9"
LUNA_OLIVE_STATUS_BG: Final = "#CED7C2"
LUNA_OLIVE_STATUS_SEP: Final = "#8A9E74"
LUNA_OLIVE_STATUS_SEP_HI: Final = "#E7EFE0"

# --- Windows Classic Color Tokens ---
CLASSIC_DOCK_TOP: Final = "#ECE9D8"
CLASSIC_DOCK_BOTTOM: Final = "#ECE9D8"
CLASSIC_TB_A: Final = "#ECE9D8"
CLASSIC_TB_B: Final = "#ECE9D8"
CLASSIC_TB_C: Final = "#D4D0C8"
CLASSIC_TB_BORDER: Final = "#808080"
CLASSIC_TB_EDGE: Final = "#FFFFFF"
CLASSIC_GRIP: Final = "#808080"
CLASSIC_GRIP_HI: Final = "#FFFFFF"
CLASSIC_HOT_A: Final = "#F5F4EE"
CLASSIC_HOT_B: Final = "#E0DFD8"
CLASSIC_HOT_BORDER: Final = "#0A246A"
CLASSIC_PRESS_A: Final = "#D4D0C8"
CLASSIC_PRESS_B: Final = "#D4D0C8"
CLASSIC_PRESS_BORDER: Final = "#808080"
CLASSIC_CHK_A: Final = "#FFFFFF"
CLASSIC_CHK_B: Final = "#DFDED8"
CLASSIC_MENU_BORDER: Final = "#808080"
CLASSIC_MENU_HOT: Final = "#316AC5"
CLASSIC_MENU_FACE: Final = "#FFFFFF"
CLASSIC_STATUS_BG: Final = "#ECE9D8"
CLASSIC_STATUS_SEP: Final = "#9A9A9A"
CLASSIC_STATUS_SEP_HI: Final = "#FFFFFF"


def format_mnemonic(text: str, is_macos: bool | None = None) -> str:
    """Format mnemonic accelerators across platforms.

    On macOS, strips (&X) and & to conform with native Apple HIG.
    On Windows/Linux, preserves mnemonic accelerators for keyboard navigation.
    """
    if is_macos is None:
        is_macos = sys.platform == "darwin"

    if is_macos:
        # Strip CJK style (&F) or (&1)
        cleaned = re.sub(r"\(&[A-Za-z0-9]\)", "", text)
        # Strip inline & accelerator
        cleaned = re.sub(r"&([A-Za-z0-9])", r"\1", cleaned)
        return cleaned.strip()

    return text


def get_luna_stylesheet(theme: str = "apple", style: str | None = None) -> str:
    """Generate complete Qt Style Sheet (QSS) for the chosen color theme and UI style."""
    color, ui_style = resolve_theme_and_style(theme, style)
    tok = theme_tokens(color)
    tb_a = tok.tb_a
    tb_b = tok.tb_b
    tb_c = tok.tb_c
    tb_border = tok.tb_border
    tb_edge = tok.tb_edge
    dock_top = tok.dock_top
    dock_bottom = tok.dock_bottom
    hot_a = tok.hot_a
    hot_b = tok.hot_b
    hot_border = tok.hot_border
    press_a = tok.press_a
    press_b = tok.press_b
    press_border = tok.press_border
    chk_a = tok.chk_a
    chk_b = tok.chk_b
    menu_border = tok.menu_border
    menu_hot = tok.menu_hot
    menu_face = tok.menu_face
    status_bg = tok.status_bg
    status_sep = tok.status_sep
    highlight = tok.highlight
    font_css = _qss_font_family()
    is_apple = color == "apple"
    primary_text = "#1D1D1F" if is_apple else "#000000"
    disabled_text = "#8E8E93" if is_apple else "#8D8D8D"
    ribbon_host_qss = """
    /* Isolate RibbonHostBar from command toolbar padding/button cascade */
    QToolBar#RibbonHostBar {
        background: transparent;
        border: none;
        border-radius: 0px;
        padding: 0px;
        margin: 0px;
        spacing: 0px;
    }
    """

    if ui_style in ("paper", "ribbon"):
        tb_bg = "#FFFFFF" if is_apple else tb_a
        btn_hover_border = hot_border if is_apple else highlight
        btn_chk_border = highlight
        btn_pressed_bg = press_a if is_apple else chk_b
        menu_item_text = highlight if is_apple else "#000000"
        return f"""
    /* Main Window and Docking area (Modern Flat / Apple / Paper Chrome) */
    QMainWindow {{
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1, stop:0 {dock_top}, stop:1 {dock_bottom}
        );
    }}

    {ribbon_host_qss}

    /* Soft Flat Rounded Toolbars */
    QToolBar[officeToolBar="true"] {{
        background: {tb_bg};
        border: 1px solid {tb_border};
        border-radius: 8px;
        padding: 3px 6px;
        spacing: 4px;
    }}

    /* Modern Rounded Tool Buttons (scoped to OfficeToolBar, never RibbonHostBar) */
    QToolBar[officeToolBar="true"] QToolButton {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 2px 4px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
        min-height: 22px;
    }}

    QToolBar[officeToolBar="true"] QToolButton:hover {{
        background: {hot_a if is_apple else menu_hot};
        border: 1px solid {btn_hover_border};
    }}

    QToolBar[officeToolBar="true"] QToolButton:pressed {{
        background: {btn_pressed_bg};
        border: 1px solid {press_border if is_apple else highlight};
    }}

    QToolBar[officeToolBar="true"] QToolButton:checked {{
        background: {chk_a};
        border: 1px solid {btn_chk_border};
        color: {highlight if is_apple else primary_text};
    }}

    QToolBar[officeToolBar="true"] QToolButton:disabled {{
        color: {disabled_text};
        background: transparent;
        border: 1px solid transparent;
    }}

    QToolBar[officeToolBar="true"] QToolButton[popupMode="1"] {{
        padding-right: 14px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-button {{
        border: none;
        background: transparent;
        width: 14px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-arrow {{
        image: none;
        width: 0px;
        height: 0px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-indicator {{
        image: none;
        width: 0px;
        height: 0px;
    }}

    /* "Toolbar Options" overflow chevron (painted by ToolBarOverflowController, #671) */
    QToolBar[officeToolBar="true"] QToolButton#qt_toolbar_ext_button {{
        padding: 0px;
        margin: 0px;
        min-width: 0px;
        min-height: 0px;
        border: none;
        background: transparent;
    }}

    /* Modern Soft Menus */
    QMenu {{
        background-color: {menu_face};
        border: 1px solid {menu_border};
        border-radius: 8px;
        padding: 5px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
    }}

    QMenu::item {{
        padding: 5px 24px 5px 16px;
        border: 1px solid transparent;
        border-radius: 6px;
    }}

    QMenu::item:selected {{
        background-color: {menu_hot};
        border: 1px solid {highlight if not is_apple else "transparent"};
        color: {menu_item_text};
    }}

    QMenu::separator {{
        height: 1px;
        background: {tb_edge};
        margin: 4px 8px;
    }}

    /* Modern Inputs & Buttons */
    QComboBox {{
        background-color: #FFFFFF;
        border: 1px solid {tb_border};
        border-radius: 6px;
        padding: 1px 6px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
        min-height: 26px;
    }}

    QComboBox QLineEdit {{
        border: none;
        border-radius: 0px;
        padding: 0px 2px;
        background: transparent;
        min-height: 0px;
    }}

    QLineEdit {{
        background-color: #FFFFFF;
        border: 1px solid {tb_border};
        border-radius: 6px;
        padding: 2px 8px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
        min-height: 26px;
    }}

    QComboBox:focus, QLineEdit:focus {{
        border: 1px solid {highlight};
    }}

    QComboBox QLineEdit:focus {{
        border: none;
    }}

    QPushButton {{
        background-color: #FFFFFF;
        border: 1px solid {tb_border};
        border-radius: 6px;
        padding: 4px 12px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
        min-height: 26px;
    }}

    QPushButton:hover {{
        background-color: {hot_a};
        border-color: {hot_border};
    }}

    QPushButton:pressed {{
        background-color: {press_a};
        border-color: {press_border};
    }}

    QPushButton:disabled {{
        color: {disabled_text};
        background-color: {dock_top};
        border-color: {tb_edge};
    }}

    /* Status Bar */
    QStatusBar {{
        background-color: {status_bg};
        border-top: 1px solid {status_sep};
        color: {primary_text};
        font-family: {font_css};
        font-size: 12px;
        min-height: 26px;
    }}

    /* Floating Panel Frame (Color Picker & Dropdowns) */
    QFrame[accessibleName="OfficeColorPicker"] {{
        background-color: {menu_face};
        border: 1px solid {menu_border};
        border-radius: 8px;
    }}
    """

    return f"""
    /* Main Window and Docking area */
    QMainWindow {{
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1, stop:0 {dock_top}, stop:1 {dock_bottom}
        );
    }}

    {ribbon_host_qss}

    /* Classic Office 2003 Command Bars */
    QToolBar[officeToolBar="true"] {{
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1, stop:0 {tb_a}, stop:0.5 {tb_b}, stop:1 {tb_c}
        );
        border-top: 1px solid {tb_a};
        border-left: 1px solid {tb_a};
        border-right: 1px solid {tb_edge};
        border-bottom: 1px solid {tb_border};
        border-radius: 4px;
        padding: 2px 4px;
        spacing: 3px;
    }}

    /* Tool Buttons (scoped to OfficeToolBar, never RibbonHostBar) */
    QToolBar[officeToolBar="true"] QToolButton {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 3px;
        padding: 2px 4px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
        min-height: 22px;
    }}

    QToolBar[officeToolBar="true"] QToolButton:hover {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {hot_a}, stop:1 {hot_b});
        border: 1px solid {hot_border};
    }}

    QToolBar[officeToolBar="true"] QToolButton:pressed {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {press_a}, stop:1 {press_b});
        border: 1px solid {press_border};
    }}

    QToolBar[officeToolBar="true"] QToolButton:checked {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {chk_a}, stop:1 {chk_b});
        border: 1px solid {hot_border};
    }}

    QToolBar[officeToolBar="true"] QToolButton:disabled {{
        color: {disabled_text};
        background: transparent;
        border: 1px solid transparent;
    }}

    QToolBar[officeToolBar="true"] QToolButton[popupMode="1"] {{
        padding-right: 14px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-button {{
        border: none;
        background: transparent;
        width: 14px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-arrow {{
        image: none;
        width: 0px;
        height: 0px;
    }}

    QToolBar[officeToolBar="true"] QToolButton::menu-indicator {{
        image: none;
        width: 0px;
        height: 0px;
    }}

    /* "Toolbar Options" overflow chevron (painted by ToolBarOverflowController, #671) */
    QToolBar[officeToolBar="true"] QToolButton#qt_toolbar_ext_button {{
        padding: 0px;
        margin: 0px;
        min-width: 0px;
        min-height: 0px;
        border: none;
        background: transparent;
    }}

    /* Classic Menus */
    QMenu {{
        background-color: {menu_face};
        border: 1px solid {menu_border};
        border-radius: 3px;
        padding: 3px;
        font-family: {font_css};
        font-size: 13px;
        color: {primary_text};
    }}

    QMenu::item {{
        padding: 5px 24px 5px 16px;
        border: 1px solid transparent;
        border-radius: 3px;
    }}

    QMenu::item:selected {{
        background-color: {menu_hot};
        border: 1px solid {hot_border};
        color: {primary_text};
    }}

    QMenu::separator {{
        height: 1px;
        background: {tb_edge};
        margin: 3px 6px;
    }}

    /* Classic Toolbars Combo / Input Sizing */
    QComboBox, QLineEdit {{
        font-family: {font_css};
        font-size: 13px;
        min-height: 24px;
    }}
    QComboBox QLineEdit {{
        border: none;
        padding: 0px 2px;
        min-height: 0px;
    }}

    /* Status Bar */
    QStatusBar {{
        background-color: {status_bg};
        border-top: 1px solid {status_sep};
        color: {primary_text};
        font-family: {font_css};
        font-size: 12px;
        min-height: 26px;
    }}

    /* Floating Panel Frame (Color Picker & Dropdowns) */
    QFrame[accessibleName="OfficeColorPicker"] {{
        background-color: {menu_face};
        border: 1px solid {menu_border};
        border-radius: 3px;
    }}
    """


#: Light scrollbar chrome for Spreadsheet GridViewport (clean track, no arrow buttons).
GRID_SCROLLBAR_TRACK: Final = "#FAFAFA"
GRID_SCROLLBAR_THUMB: Final = "#C1C1C1"
GRID_SCROLLBAR_THUMB_HOVER: Final = "#A8A8A8"
GRID_SCROLLBAR_VBORDER: Final = "#E8E8E8"
GRID_SCROLLBAR_HBORDER: Final = "#A0A0A0"
# Excel's background error-checking mark (top-left triangle of a cell).
GRID_ERROR_INDICATOR: Final = "#008000"
GRID_SCROLLBAR_CORNER: Final = "#F4F4F0"
SHEET_TAB_SPLITTER_BG: Final = "#E1DDCC"
SHEET_TAB_SPLITTER_HI: Final = "#D6D2C1"
SHEET_TAB_SPLITTER_LO: Final = "#A8A596"


def grid_scrollbar_stylesheet() -> str:
    """Return compact light scrollbar QSS matching the spreadsheet grid layout."""
    return f"""
    QAbstractScrollArea {{
        border: none;
    }}
    QScrollBar:vertical {{
        background: {GRID_SCROLLBAR_TRACK};
        width: 15px;
        border-left: 1px solid {GRID_SCROLLBAR_VBORDER};
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {GRID_SCROLLBAR_THUMB};
        border-radius: 4px;
        margin: 2px 3px;
        min-height: 24px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {GRID_SCROLLBAR_THUMB_HOVER};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
        width: 0px;
        border: none;
        background: none;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
    }}
    QScrollBar:horizontal {{
        background: {GRID_SCROLLBAR_TRACK};
        height: 18px;
        border-top: 1px solid {GRID_SCROLLBAR_HBORDER};
        margin: 0px;
    }}
    QScrollBar::handle:horizontal {{
        background: {GRID_SCROLLBAR_THUMB};
        border-radius: 4px;
        margin: 4px 2px;
        min-width: 24px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {GRID_SCROLLBAR_THUMB_HOVER};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
        height: 0px;
        border: none;
        background: none;
    }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
    }}
    QAbstractScrollArea::corner {{
        background: {GRID_SCROLLBAR_CORNER};
        border-top: 1px solid {GRID_SCROLLBAR_HBORDER};
        border-left: 1px solid {GRID_SCROLLBAR_VBORDER};
    }}
    """


def active_theme_and_style(widget: QWidget | None) -> tuple[str, str]:
    """Return ``(color_theme, ui_style)`` of the nearest ancestor that has them, or default.

    That is the editor window, or the root of an editor embedded in a host's window.
    """
    node = widget
    while node is not None:
        theme = getattr(node, "current_theme", None)
        style = getattr(node, "current_style", None)
        if theme is not None or style is not None:
            return resolve_theme_and_style(theme, style)
        node = node.parentWidget()
    return ("apple", "classic")


def apply_luna_theme(widget: QWidget, theme: str = "apple", style: str | None = None) -> None:
    """Apply the selected color theme and UI style to widget."""
    color, ui_style = resolve_theme_and_style(theme, style)
    widget.setStyleSheet(get_luna_stylesheet(color, ui_style))
    widget.setPalette(luna_palette(color))


# --- Paper Modern & Paper 2016 Color Tokens ---
PAPER_DOCK_TOP: Final = "#F2EFE9"
PAPER_DOCK_BOTTOM: Final = "#EAE6DE"
PAPER_TB_A: Final = "#F2EFE9"
PAPER_TB_B: Final = "#E8E4DC"
PAPER_TB_C: Final = "#D8D2C6"
PAPER_TB_BORDER: Final = "#B8B0A2"
PAPER_TB_EDGE: Final = "#FFFFFF"
PAPER_GRIP: Final = "#70685C"
PAPER_GRIP_HI: Final = "#FFFFFF"
PAPER_HOT_A: Final = "#FBF9F5"
PAPER_HOT_B: Final = "#EAE6DE"
PAPER_HOT_BORDER: Final = "#008080"
PAPER_PRESS_A: Final = "#E0DAD0"
PAPER_PRESS_B: Final = "#D5CEBF"
PAPER_PRESS_BORDER: Final = "#006666"
PAPER_CHK_A: Final = "#EAE6DE"
PAPER_CHK_B: Final = "#DDD6C8"
PAPER_MENU_BORDER: Final = "#B8B0A2"
PAPER_MENU_HOT: Final = "#E6F4F4"
PAPER_MENU_FACE: Final = "#FCFAF7"
PAPER_STATUS_BG: Final = "#E8E4DC"
PAPER_STATUS_SEP: Final = "#B8B0A2"
PAPER_STATUS_SEP_HI: Final = "#FFFFFF"

COLOR_THEMES: Final = ("apple", "blue", "silver", "olive", "classic", "paper")
UI_STYLE_KEYS: Final = ("classic", "paper", "ribbon")
THEME_KEYS: Final = ("apple", "blue", "silver", "olive", "classic", "paper", "paper2016")

_TOKEN_PREFIX: Final = {
    "apple": "APPLE",
    "blue": "LUNA_BLUE",
    "silver": "LUNA_SILVER",
    "olive": "LUNA_OLIVE",
    "classic": "CLASSIC",
    "paper": "PAPER",
    "paper2016": "PAPER",
}


@dataclass(frozen=True)
class ThemeTokens:
    """The colors of one theme, shared by the style sheet, the palette and painters."""

    key: str
    dock_top: str
    dock_bottom: str
    tb_a: str
    tb_b: str
    tb_c: str
    tb_border: str
    tb_edge: str
    grip: str
    grip_hi: str
    hot_a: str
    hot_b: str
    hot_border: str
    press_a: str
    press_b: str
    press_border: str
    chk_a: str
    chk_b: str
    menu_border: str
    menu_hot: str
    menu_face: str
    status_bg: str
    status_sep: str
    status_sep_hi: str
    #: Selection color of lists, text and menus.
    highlight: str = "#316AC5"
    #: Background of panes and dialogs (the classic 3D face color).
    face: str = "#ECE9D8"
    #: Empty workspace around a document that ends before its window does, and its edge.
    workspace: str = "#C0C0C0"
    workspace_edge: str = "#909090"
    #: Page Layout view: the desk, the edge of the paper on it, and paper with nothing to
    #: print, with the gray of the prompts on it.
    page_desk: str = "#BEBEBE"
    page_edge: str = "#979797"
    page_blank: str = "#E6E6E6"
    page_prompt: str = "#969696"
    #: The prompt on a page without data, and the rulers, as measured in the Excel 2010
    #: captures (#990).
    page_data_prompt: str = "#50585E"
    ruler_page: str = "#F6F6F6"
    ruler_margin: str = "#E9EDF1"
    ruler_selected: str = "#AAAAAA"
    ruler_edge: str = "#B9BEC3"
    ruler_tick: str = "#8C8C8C"
    ruler_text: str = "#6E6E6E"
    #: Worksheet gridlines on screen, as measured in the Excel 2010 captures (#920), and
    #: those put on paper.
    gridline: str = "#DADCDD"
    print_gridline: str = "#C0C0C0"
    #: Shade over selected cells (#AARRGGBB): Excel 2010 lays the system highlight, blue
    #: 0078D7 in the captures, over the cells at 35 % (#923).
    cell_selection: str = "#590078D7"


def normalize_theme(theme: str | None) -> str:
    """A known theme key ("apple" when ``theme`` is unknown)."""
    key = (theme or "").lower().strip()
    return key if key in THEME_KEYS else "apple"


def normalize_color_theme(theme: str | None) -> str:
    """Normalize a color palette key into one of ``COLOR_THEMES``."""
    key = (theme or "").lower().strip()
    if key == "paper2016":
        return "paper"
    return key if key in COLOR_THEMES else "apple"


def normalize_ui_style(style: str | None) -> str:
    """Normalize a UI style/layout key into one of ``UI_STYLE_KEYS``."""
    key = (style or "").lower().strip()
    return key if key in UI_STYLE_KEYS else "classic"


def resolve_theme_and_style(theme: str | None, style: str | None = None) -> tuple[str, str]:
    """Resolve an orthogonal ``(color_theme, ui_style)`` pair with legacy compatibility."""
    raw_theme = (theme or "").lower().strip()
    if raw_theme == "paper2016":
        ui_style = normalize_ui_style(style) if style is not None else "ribbon"
        return ("paper", ui_style)
    color = normalize_color_theme(raw_theme)
    if style is None:
        if color == "paper":
            return (color, "paper")
        return (color, "classic")
    return (color, normalize_ui_style(style))


def read_saved_theme_and_style(settings: Any) -> tuple[str, str]:
    """Read persisted ``(color_theme, ui_style)`` from ``AppSettings`` safely."""
    raw_theme = str(settings.get_value("theme/active_theme", "apple")).lower().strip()
    if raw_theme == "paper2016":
        return ("paper", "ribbon")
    has_style = settings.has_key("theme/ui_style") if hasattr(settings, "has_key") else False
    if has_style:
        raw_style = str(settings.get_value("theme/ui_style", "classic"))
        return (normalize_color_theme(raw_theme), normalize_ui_style(raw_style))
    return resolve_theme_and_style(raw_theme, None)


def theme_tokens(theme: str | None = "apple") -> ThemeTokens:
    """The color tokens of ``theme``."""
    key = normalize_theme(theme)
    prefix = _TOKEN_PREFIX[key]
    values = {
        f.name: globals()[f"{prefix}_{f.name.upper()}"]
        for f in fields(ThemeTokens)
        if f"{prefix}_{f.name.upper()}" in globals()
    }
    extra: dict[str, str] = {}
    if key == "apple":
        extra = {"highlight": "#0066CC", "face": "#F5F5F7"}
    elif key == "silver":
        extra = {"highlight": "#7C7C94", "face": "#EEEEF3"}
    elif key == "olive":
        extra = {"highlight": "#6F8A4C", "face": "#EEF1E6"}
    elif key == "classic":
        extra = {"highlight": "#0A246A", "face": "#D4D0C8"}
    elif key in ("paper", "paper2016"):
        extra = {"highlight": "#008080", "face": "#F2EFE9"}
    return ThemeTokens(key=key, **values, **extra)


@dataclass(frozen=True)
class UiColors:
    """Colors of text, panels and accents in dialogs and panes, for one theme.

    Dialogs and the Start Center take every color from here (AGENTS.md rule 4), so a
    theme change or a new theme reaches them without hunting for hex literals.
    """

    text: str
    muted: str
    base: str
    panel: str
    border: str
    separator: str
    link: str
    accent: str
    on_accent: str
    accent_hover: str
    accent_border: str
    selected_bg: str
    selected_border: str
    hover_bg: str
    pressed_bg: str
    danger: str
    danger_bg: str
    danger_border: str
    notice_bg: str
    notice_border: str
    notice_text: str


def ui_colors(theme: str | None = "apple") -> UiColors:
    """Semantic dialog and pane colors of ``theme``."""
    tok = theme_tokens(theme)
    if tok.key == "apple":
        return UiColors(
            text="#1D1D1F",
            muted="#5A5A60",
            base="#FFFFFF",
            panel="#F2F2F7",
            border="#D8D8DF",
            separator="#E5E5EA",
            link="#0066CC",
            accent="#0066CC",
            on_accent="#FFFFFF",
            accent_hover="#0077ED",
            accent_border="#0055AA",
            selected_bg="#E6F0FA",
            selected_border="#CCE0F5",
            hover_bg="#F5F9FF",
            pressed_bg="#E8E8ED",
            danger="#C81E1E",
            danger_bg="#FDECEC",
            danger_border="#F5C2C2",
            notice_bg="#FFFBE6",
            notice_border="#E5D48B",
            notice_text="#7F6000",
        )
    return UiColors(
        text="#000000",
        muted="#555555",
        base="#FFFFFF",
        panel=tok.face,
        border=tok.tb_border,
        separator=tok.tb_c,
        link="#0033CC",
        accent=tok.highlight,
        on_accent="#FFFFFF",
        accent_hover=QColor(tok.highlight).lighter(125).name().upper(),
        accent_border=QColor(tok.highlight).darker(130).name().upper(),
        selected_bg=tok.menu_hot,
        selected_border=tok.hot_border,
        hover_bg=tok.hot_a,
        pressed_bg=tok.press_a,
        danger="#C00000",
        danger_bg="#FFE6E6",
        danger_border="#E8A0A0",
        notice_bg="#FFFFE1",
        notice_border="#ACA899",
        notice_text="#5C4A00",
    )


def current_theme_tokens(widget: QWidget | None = None) -> ThemeTokens:
    """Color tokens of the theme of ``widget``'s window, else of the default theme."""
    node = widget
    while node is not None:
        theme = getattr(node, "current_theme", None)
        if isinstance(theme, str) and theme:
            return theme_tokens(theme)
        node = node.parentWidget()
    return theme_tokens()


def current_ui_colors(widget: QWidget | None = None) -> UiColors:
    """Dialog colors of the theme of ``widget``'s window, else of the saved theme."""
    node = widget
    while node is not None:
        theme = getattr(node, "current_theme", None)
        if isinstance(theme, str) and theme:
            return ui_colors(theme)
        node = node.parentWidget()
    try:
        from atboffice.core.settings import get_app_settings

        theme, _style = read_saved_theme_and_style(get_app_settings())
    except Exception:
        logger.debug("Could not read the saved theme; using the default", exc_info=True)
        theme = "apple"
    return ui_colors(theme)


def monospace_font(point_size: float | None = None) -> QFont:
    """The system fixed-width font, the size of ``ui_font`` unless ``point_size`` is given."""
    from PySide6.QtGui import QFontDatabase

    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    size = point_size if point_size is not None else ui_font().pointSizeF()
    if size > 0:
        font.setPointSizeF(size)
    return font


def luna_palette(theme: str | None = "apple") -> QPalette:
    """A complete light palette for ``theme``.

    Every role is set, so the system's dark mode can never leak dark text
    fields or white-on-white labels into the Luna look.
    """
    tok = theme_tokens(theme)
    face = QColor(tok.face)
    black = QColor("#000000")
    white = QColor("#FFFFFF")
    gray = QColor("#6E6E73" if tok.key == "apple" else "#808080")
    pal = QPalette()
    roles = QPalette.ColorRole
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        pal.setColor(group, roles.Window, face)
        pal.setColor(group, roles.WindowText, black)
        pal.setColor(group, roles.Base, white)
        alt_hex = "#F5F5F7" if tok.key == "apple" else "#F5F7FB"
        pal.setColor(group, roles.AlternateBase, QColor(alt_hex))
        pal.setColor(group, roles.Text, black)
        pal.setColor(group, roles.PlaceholderText, gray)
        pal.setColor(group, roles.Button, face)
        pal.setColor(group, roles.ButtonText, black)
        pal.setColor(group, roles.BrightText, QColor("#FF0000"))
        tip_hex = "#FFFFFF" if tok.key == "apple" else "#FFFFE1"
        pal.setColor(group, roles.ToolTipBase, QColor(tip_hex))
        pal.setColor(group, roles.ToolTipText, black)
        pal.setColor(group, roles.Highlight, QColor(tok.highlight))
        pal.setColor(group, roles.HighlightedText, white)
        pal.setColor(group, roles.Link, QColor("#0066CC" if tok.key == "apple" else "#0000FF"))
        pal.setColor(group, roles.LinkVisited, QColor("#800080"))
        pal.setColor(group, roles.Light, white)
        pal.setColor(group, roles.Midlight, face.lighter(110))
        pal.setColor(group, roles.Mid, QColor("#C7C7CC" if tok.key == "apple" else "#A0A0A0"))
        pal.setColor(group, roles.Dark, gray)
        pal.setColor(group, roles.Shadow, QColor("#404040"))
    disabled = QPalette.ColorGroup.Disabled
    for role in (roles.WindowText, roles.Text, roles.ButtonText, roles.PlaceholderText):
        pal.setColor(disabled, role, QColor("#8E8E93" if tok.key == "apple" else "#ACA899"))
    for role in (roles.Window, roles.Button):
        pal.setColor(disabled, role, face)
    pal.setColor(disabled, roles.Base, face)
    pal.setColor(disabled, roles.Highlight, QColor("#C0C0C0"))
    pal.setColor(disabled, roles.HighlightedText, white)
    return pal


#: Platform-native interface font stack (Latin/System UI first, then CJK).
if sys.platform == "darwin":
    UI_FONT_FAMILIES: Final = (
        ".AppleSystemUIFont",
        "PingFang SC",
        "Helvetica Neue",
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "DejaVu Sans",
    )
    UI_FONT_POINT_SIZE: Final[float] = 13.0
elif sys.platform == "win32":
    UI_FONT_FAMILIES: Final = (
        "Segoe UI",
        "Microsoft YaHei UI",
        "Tahoma",
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "DejaVu Sans",
    )
    UI_FONT_POINT_SIZE: Final[float] = 10.0
else:
    UI_FONT_FAMILIES: Final = (
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "Noto Sans",
        "DejaVu Sans",
    )
    UI_FONT_POINT_SIZE: Final[float] = 10.0


def _qss_font_family() -> str:
    """Return CSS font-family list matching the current platform stack."""
    return ", ".join(f'"{fam}"' for fam in UI_FONT_FAMILIES)


_TYPE_SCALE_DARWIN: Final[dict[str, tuple[float, bool]]] = {
    "large_title": (22.0, True),
    "title": (17.0, True),
    "headline": (13.5, True),
    "body": (13.0, False),
    "callout": (12.5, False),
    "subheadline": (12.0, False),
    "caption": (11.0, False),
}

_TYPE_SCALE_DEFAULT: Final[dict[str, tuple[float, bool]]] = {
    "large_title": (16.5, True),
    "title": (13.0, True),
    "headline": (10.5, True),
    "body": (10.0, False),
    "callout": (9.5, False),
    "subheadline": (9.0, False),
    "caption": (8.5, False),
}


def _current_ui_scale_factor() -> float:
    """Return configured UI scale multiplier from AppSettings (default 1.0)."""
    try:
        from atboffice.core.settings import AppSettings

        return AppSettings.get_instance().get_ui_scale_factor()
    except Exception:
        return 1.0


def ui_font(point_size: float = UI_FONT_POINT_SIZE, *, bold: bool = False) -> QFont:
    """The one interface font of the suite, scaled by ``view/ui_scale``."""
    scale = _current_ui_scale_factor()
    font = QFont()
    font.setFamilies(list(UI_FONT_FAMILIES))
    # Reviewer names, comments and file names in other scripts (Arabic, CJK) need a face
    # that has them even where the platform offers no system font fallback.
    from atboffice.utils.font_registry import with_glyph_fallbacks

    with_glyph_fallbacks(font)
    font.setPointSizeF(round(point_size * scale, 2))
    font.setBold(bold)
    return font


def ui_font_style(role: str = "body", *, bold: bool | None = None) -> QFont:
    """Return a platform-scaled HIG text style font for ``role``."""
    table = _TYPE_SCALE_DARWIN if sys.platform == "darwin" else _TYPE_SCALE_DEFAULT
    pt, default_bold = table.get(role, table["body"])
    return ui_font(pt, bold=default_bold if bold is None else bold)


def apply_application_look(app: QApplication, theme: str | None = "apple") -> None:
    """Fusion style, the light Luna/Apple palette and the interface font for ``app``."""
    if app.style().name().lower() != "fusion":
        app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    app.setPalette(luna_palette(theme))
    app.setFont(ui_font())


THEMES: list[tuple[str, str, str]] = [
    ("blue", "Luna 2003 蓝色", "经典 Windows XP 湛蓝风格，搭配淡蓝渐变工具栏与深蓝命令菜单"),
    ("silver", "Luna 2003 银色", "沉稳金属拉丝质感，精致灰白高光与银灰立体底衬"),
    ("olive", "Luna 2003 橄榄绿", "经典温润自然橄榄绿，雅致柔和的护眼复古质感"),
    ("classic", "Windows 经典", "经典 Windows 2000 / 98 工业灰与 3D 浮雕按键风格"),
]

COLOR_THEME_ITEMS: list[tuple[str, str, str]] = [
    ("apple", "Apple 现代", "Apple HIG 浅色中性层级，清晰字阶与克制系统蓝强调色"),
    *THEMES,
    ("paper", "暖纸青绿", "温暖柔和的纸张色调搭配青绿色点缀，清爽护眼"),
]


def apply_theme_globally(theme: str, style: str | None = None) -> None:
    """Apply color theme and UI style globally across QApplication, windows, and settings."""
    from PySide6.QtWidgets import QApplication

    from atboffice.core.settings import get_app_settings

    color_key, style_key = resolve_theme_and_style(theme, style)

    app = QApplication.instance()
    qss = get_luna_stylesheet(color_key, style_key)
    if app is not None:
        app.setPalette(luna_palette(color_key))
        if app.styleSheet() != qss:
            app.setStyleSheet(qss)

    try:
        settings = get_app_settings()
        settings.set_value("theme/active_theme", color_key)
        settings.set_value("theme/ui_style", style_key)
    except Exception:
        logger.warning("Could not save the theme choice", exc_info=True)

    try:
        from atboffice.core.window_manager import WindowManager

        wm = WindowManager.get_instance()
        all_wins = set(wm.active_windows)
        if wm.start_center is not None:
            all_wins.add(wm.start_center)
        if app is not None:
            for w in app.topLevelWidgets():
                if hasattr(w, "set_theme") and callable(w.set_theme):
                    all_wins.add(w)

        for win in all_wins:
            try:
                if hasattr(win, "set_theme"):
                    try:
                        win.set_theme(color_key, style=style_key)
                    except TypeError:
                        win.set_theme(color_key)
                else:
                    apply_luna_theme(win, color_key, style_key)
            except Exception:
                logger.debug("Could not apply the theme to a window", exc_info=True)
    except Exception:
        logger.debug("Could not apply the theme to open windows", exc_info=True)
