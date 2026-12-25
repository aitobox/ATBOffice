# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger commands for what cells and objects contain (#970).

Insert > Sparklines, Review > Chinese Conversion, Format Text Effects for shapes and chart
titles, and File > Customize Toolbar. Changes to the workbook go through ``ledger.*``
commands; the toolbar is a setting of the application, not of a workbook.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import effect_of
from atboffice.modules.presentation.chart.title_effects import title_effects
from atboffice.modules.spreadsheet.commands._common import a1
from atboffice.ui.dialogs.text_effects_dialog import TextEffectsDialog, TextLook
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.ledger_object_tools import format_chart
from atboffice.ui.shell.ledger_ribbon_commands import _register
from atboffice.ui.shell.ledger_ribbon_tools import _shape_with_text, selected_objects, style_objects

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

_PX_PER_PT = 96.0 / 72.0


def _selection(window: LedgerWindow) -> tuple[int, int, int, int]:
    chosen = window.spreadsheet_view.selection.primary_range
    return chosen.min_r, chosen.min_c, chosen.max_r, chosen.max_c


def _status(window: LedgerWindow, text: str) -> None:
    window.show_status_message(text)


# -- Review > Chinese Conversion --------------------------------------------------------


def _is_one_cell(window: LedgerWindow) -> bool:
    rect = _selection(window)
    merge = window.spreadsheet_view.model.get_merge_range(rect[0], rect[1])
    return rect[:2] == rect[2:] or merge == rect


def convert_chinese(window: LedgerWindow, to: str, everything: bool = False) -> bool:
    """Convert the selected cells, or the whole sheet."""
    params: dict[str, Any] = {"to": to, "sheet": window.spreadsheet_view.model.name}
    if not everything:
        params["range"] = a1(_selection(window))
    result = window.run_ledger_command("ledger.text.convert_chinese", params)
    if result is None:
        return False
    _status(window, safe_tr("已转换 {0} 处文字", result.data["changed"]))
    return True


def convert_chinese_dialog(window: LedgerWindow) -> bool:
    from atboffice.ui.dialogs.chinese_conversion_dialog import ChineseConversionDialog

    dialog = ChineseConversionDialog(True, window, all_label="转换整个工作表(&A)")
    dialog.check_all.setChecked(_is_one_cell(window))
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    return convert_chinese(window, **dialog.values())


# -- Insert > Sparklines ----------------------------------------------------------------


def insert_sparklines(window: LedgerWindow, kind: str) -> bool:
    """Ask for the numbers (the selection, to begin with) and the cells, and insert."""
    from atboffice.modules.spreadsheet.dialogs.sparkline_dialog import SparklineDialog

    data = "" if _is_one_cell(window) else a1(_selection(window))
    location = a1(_selection(window)) if not data else ""
    dialog = SparklineDialog(kind, data, location, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    params = {**dialog.values(), "sheet": window.spreadsheet_view.model.name}
    return window.run_ledger_command("ledger.sparkline.insert", params) is not None


def clear_sparklines(window: LedgerWindow) -> bool:
    params = {"range": a1(_selection(window)), "sheet": window.spreadsheet_view.model.name}
    return window.run_ledger_command("ledger.sparkline.clear", params) is not None


# -- Format > Format Text Effects ---------------------------------------------------------


def _look(effects: dict[str, Any], px_per_pt: float) -> TextLook:
    line = effects.get("line") or {}
    return TextLook(
        line=str(line.get("color", "none")),
        line_width=float(line["width"]) / px_per_pt if line.get("width") else 0.75,
        effect=effect_of(effects.get("shadow"), effects.get("glow")),
        reflection=bool(effects.get("reflection")),
    )


def _ask_effects(window: LedgerWindow, look: TextLook) -> dict[str, Any]:
    dialog = TextEffectsDialog(look, window)
    return dialog.values() if dialog.exec() == QDialog.DialogCode.Accepted else {}


def format_text_effects(window: LedgerWindow) -> bool:
    """The letters of the selected shapes, or the title of the selected chart."""
    chart = next((o for o in selected_objects(window) if o.kind == "chart"), None)
    if chart is not None:
        data = chart.chart_data or {}
        if not data.get("title"):
            _status(window, safe_tr("此图表没有标题。请先添加图表标题。"))
            return False
        values = _ask_effects(window, _look(title_effects(data.get("titleTx") or {}), 1.0))
        titled = {f"title{name.removeprefix('text')}": value for name, value in values.items()}
        return bool(titled) and format_chart(window, **titled)
    shape = _shape_with_text(window)
    if shape is None:
        _status(window, safe_tr("请先选择含有文字的形状"))
        return False
    values = _ask_effects(window, _look(shape.text_effects or {}, _PX_PER_PT))
    return bool(values) and bool(style_objects(window, **values))


# -- registration -------------------------------------------------------------------------


def install_ledger_content_tools(window: LedgerWindow) -> None:
    """Register the commands above on ``window``."""
    from atboffice.ui.shell.quick_access import customize_quick_access

    for aid, label, run, icon, tip in (
        (
            "toSimplified",
            "繁转简",
            lambda: convert_chinese(window, "simplified"),
            "language",
            "将所选文字转换为简体中文",
        ),
        (
            "toTraditional",
            "简转繁",
            lambda: convert_chinese(window, "traditional"),
            "language",
            "将所选文字转换为繁体中文",
        ),
        (
            "convertChinese",
            "简繁转换...",
            lambda: convert_chinese_dialog(window),
            "language",
            "在简体中文和繁体中文之间转换",
        ),
        (
            "sparklineLine",
            "折线图",
            lambda: insert_sparklines(window, "line"),
            "chart",
            "在单元格中插入折线迷你图",
        ),
        (
            "sparklineColumn",
            "柱形图",
            lambda: insert_sparklines(window, "column"),
            "chart",
            "在单元格中插入柱形迷你图",
        ),
        (
            "sparklineWinLoss",
            "盈亏",
            lambda: insert_sparklines(window, "win_loss"),
            "chart",
            "在单元格中插入盈亏迷你图",
        ),
        (
            "sparklineClear",
            "清除迷你图",
            lambda: clear_sparklines(window),
            "delete",
            "清除所选单元格中的迷你图",
        ),
        (
            "formatTextEffects",
            "设置文字效果格式...",
            lambda: format_text_effects(window),
            "shadowText",
            "设置形状文字或图表标题的轮廓、阴影、发光和映像",
        ),
        (
            "customizeToolbar",
            "自定义工具栏...",
            lambda: customize_quick_access(window),
            "options",
            "选择快速访问工具栏上的命令",
        ),
    ):
        _register(window, aid, label, run, icon=get_office_icon(icon), tip=tip)


__all__ = ["install_ledger_content_tools"]
