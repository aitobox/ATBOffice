# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools, Chart Tools > Layout and Home > Format as Table for Ledger (#852).

- Picture Tools > Format: Corrections, Color, Artistic Effects, Compress Pictures, Change
  Picture, Reset Picture and Quick Styles.
- Chart Tools: Chart Elements, Format Selection, Reset to Match Style, Axes, Plot Area,
  3-D Rotation, Quick Layout and Select Data.
- Home > Styles > Format as Table.

Every setting goes through a ``ledger.*`` command, so an agent can do the same and each
choice is one undo step.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QInputDialog,
    QMenu,
    QMessageBox,
    QSpinBox,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.views import object_menu
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.ledger_ribbon_commands import _register
from atboffice.ui.shell.ledger_ribbon_tools import _edit_objects, selected_objects

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

LEVELS = (-40, -20, 0, 20, 40)
RECOLOR_ITEMS = (
    ("", "不重新着色"),
    ("grayscale", "灰度"),
    ("sepia", "褐色"),
    ("washout", "冲蚀"),
    ("black_white", "黑白"),
)
PPI_ITEMS = ((220, "打印 (220 ppi)"), (150, "屏幕 (150 ppi)"), (96, "电子邮件 (96 ppi)"))

_SHADOW = {"angle": 45.0, "dist": 4.0, "blur": 6.0, "color": "#000000", "alpha": 0.45}
#: Picture Quick Styles: label, border colour (None: no border), width, shadow.
PICTURE_STYLES: tuple[tuple[str, str | None, float, dict[str, Any] | None], ...] = (
    ("简单框架，黑色", "#000000", 3.0, None),
    ("简单框架，白色", "#FFFFFF", 6.0, _SHADOW),
    ("细边框，灰色", "#7F7F7F", 1.0, None),
    ("投影矩形", None, 1.0, _SHADOW),
    ("无样式", None, 1.0, None),
)

#: Chart elements Format Selection can act on: key, label.
CHART_ELEMENTS = (
    ("chart", "图表区"),
    ("plot", "绘图区"),
    ("title", "图表标题"),
    ("legend", "图例"),
    ("horizontal_axis", "水平(类别)轴"),
    ("vertical_axis", "垂直(值)轴"),
)
LEGEND_ITEMS = (("r", "右侧"), ("l", "左侧"), ("t", "顶部"), ("b", "底部"), ("none", "无图例"))
PLOT_FILLS = (("none", "无填充"), ("#FFFFFF", "白色"), ("#F2F2F2", "浅灰色"))
TABLE_STYLE_GROUPS = (
    ("浅色", "TableStyleLight", range(8, 15)),
    ("中等深浅", "TableStyleMedium", range(1, 8)),
    ("深色", "TableStyleDark", range(1, 8)),
)


# -- the selected object --------------------------------------------------------------


def _selected(window: LedgerWindow, kind: str) -> Any | None:
    """The selected picture (``"image"``) or chart; says so when there is none."""
    obj = next((o for o in selected_objects(window) if o.kind == kind), None)
    if obj is None:
        picture = kind == "image"
        QMessageBox.information(
            window,
            safe_tr("图片" if picture else "图表"),
            safe_tr("请先选择一张图片。" if picture else "请先选择一个图表。"),
        )
    return obj


def _run(window: LedgerWindow, command: str, kind: str, **params: Any) -> bool:
    obj = _selected(window, kind)
    if obj is None:
        return False
    params |= {"object_id": obj.id, "sheet": window.spreadsheet_view.model.name}
    done = window.run_ledger_command(command, params) is not None
    window.spreadsheet_view.object_layer.update()
    return done


def adjust_picture(window: LedgerWindow, **settings: Any) -> bool:
    return _run(window, "ledger.picture.adjust", "image", **settings)


def format_chart(window: LedgerWindow, **settings: Any) -> bool:
    return _run(window, "ledger.chart.format", "chart", **settings)


def _menu(window: LedgerWindow, fill: Callable[[QMenu], None]) -> Callable[[], QMenu]:
    def _build() -> QMenu:
        menu = QMenu(window)
        fill(menu)
        return menu

    return _build


def _choice(menu: QMenu, text: str, run: Callable[[], Any], checked: bool = False) -> None:
    action = object_menu.add_command(menu, text, run)
    action.setCheckable(True)
    action.setChecked(checked)


def _current(window: LedgerWindow, kind: str) -> Any | None:
    return next((o for o in selected_objects(window) if o.kind == kind), None)


# -- Picture Tools > Format -------------------------------------------------------------


def _adjustments(window: LedgerWindow) -> dict[str, Any]:
    return getattr(_current(window, "image"), "image_adjust", None) or {}


def corrections_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        now = _adjustments(window)
        for key, title in (("brightness", "亮度"), ("contrast", "对比度")):
            sub = menu.addMenu(safe_tr(title))
            for level in LEVELS:
                _choice(
                    sub,
                    f"{level:+d}%" if level else "0%",
                    lambda k=key, v=level: adjust_picture(window, **{k: v}),
                    now.get(key, 0) == level,
                )

    return _menu(window, fill)


def color_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        now = _adjustments(window).get("recolor", "")
        for key, label in RECOLOR_ITEMS:
            _choice(
                menu, safe_tr(label), lambda k=key: adjust_picture(window, recolor=k), now == key
            )

    return _menu(window, fill)


def artistic_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.presentation.tools.picture_effects import ARTISTIC_EFFECTS

        now = _adjustments(window).get("effect", "")
        items = (("", "无效果"), *((k, name) for k, (name, _fn) in ARTISTIC_EFFECTS.items()))
        for key, label in items:
            _choice(
                menu, safe_tr(label), lambda k=key: adjust_picture(window, effect=k), now == key
            )

    return _menu(window, fill)


def compress_picture(window: LedgerWindow) -> bool:
    """Compress Pictures: ask what the picture is for, then store only those pixels."""
    if _selected(window, "image") is None:
        return False
    labels = [safe_tr(label) for _ppi, label in PPI_ITEMS]
    label, ok = QInputDialog.getItem(
        window, safe_tr("压缩图片"), safe_tr("目标输出:"), labels, 1, False
    )
    if not ok:
        return False
    ppi = PPI_ITEMS[labels.index(label)][0]
    return _run(window, "ledger.picture.compress", "image", ppi=ppi)


def change_picture(window: LedgerWindow) -> bool:
    obj = _selected(window, "image")
    layer = window.spreadsheet_view.object_layer
    return obj is not None and object_menu.change_picture(layer, obj)


def apply_picture_style(
    window: LedgerWindow, border: str | None, width: float, shadow: dict[str, Any] | None
) -> bool:
    objs = [o for o in selected_objects(window) if o.kind == "image"]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            obj.line_visible = border is not None
            obj.line_color = border or obj.line_color
            obj.line_width = width
            obj.shadow = dict(shadow) if shadow else None
            obj.glow = None

    _edit_objects(window, "图片样式", _apply)
    return True


def picture_styles_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        for label, border, width, shadow in PICTURE_STYLES:
            object_menu.add_command(
                menu,
                safe_tr(label),
                lambda b=border, w=width, s=shadow: apply_picture_style(window, b, w, s),
            )

    return _menu(window, fill)


def picture_border_button(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    from atboffice.ui.components.ribbon_bar import make_ribbon_color_button
    from atboffice.ui.shell.ledger_ribbon_tools import apply_outline_color

    return lambda parent: make_ribbon_color_button(
        "line", "#000000", "图片边框", lambda c: apply_outline_color(window, c), parent
    )


# -- Chart Tools ------------------------------------------------------------------------


def _chart_data(window: LedgerWindow) -> dict[str, Any]:
    return getattr(_current(window, "chart"), "chart_data", None) or {}


def _chart_element(window: LedgerWindow) -> str:
    return str(getattr(window, "_ledger_chart_element", "chart"))


def chart_elements_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    """Chart Elements: what Format Selection acts on."""

    def fill(menu: QMenu) -> None:
        now = _chart_element(window)
        for key, label in CHART_ELEMENTS:
            _choice(
                menu,
                safe_tr(label),
                lambda k=key: setattr(window, "_ledger_chart_element", k),
                now == key,
            )

    return _menu(window, fill)


def _pick_fill(window: LedgerWindow, setting: str, key: str) -> bool:
    if _selected(window, "chart") is None:
        return False
    start = QColor(str((_chart_data(window).get(key) or {}).get("c") or "#FFFFFF"))
    color = QColorDialog.getColor(start, window, safe_tr("填充颜色"))
    return color.isValid() and format_chart(window, **{setting: color.name().upper()})


def format_chart_selection(window: LedgerWindow) -> bool:
    """Format Selection: the settings of the part chosen under Chart Elements."""
    if _selected(window, "chart") is None:
        return False
    element = _chart_element(window)
    if element == "chart":
        return _pick_fill(window, "chart_fill", "bg")
    if element == "plot":
        return _pick_fill(window, "plot_fill", "plotBg")
    if element == "title":
        return bool(window.action_registry.trigger_action("chart_title"))
    if element == "legend":
        items, title, setting = LEGEND_ITEMS, "图例", "legend"
        now: Any = _chart_data(window).get("legend", "r")
    else:
        items, title, setting = ((True, "显示"), (False, "隐藏")), "坐标轴", element
        axis = "c" if element == "horizontal_axis" else "v"
        now = not ((_chart_data(window).get("ax") or {}).get(axis) or {}).get("delete")
    labels = [safe_tr(label) for _key, label in items]
    keys = [key for key, _label in items]
    label, ok = QInputDialog.getItem(
        window,
        safe_tr(title),
        safe_tr("位置:") if setting == "legend" else safe_tr("坐标轴:"),
        labels,
        keys.index(now) if now in keys else 0,
        False,
    )
    return ok and format_chart(window, **{setting: keys[labels.index(label)]})


def axes_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        axes = _chart_data(window).get("ax") or {}
        for setting, key, label in (
            ("horizontal_axis", "c", "主要横坐标轴"),
            ("vertical_axis", "v", "主要纵坐标轴"),
        ):
            shown = not (axes.get(key) or {}).get("delete")
            _choice(
                menu,
                safe_tr(label),
                lambda s=setting, v=shown: format_chart(window, **{s: not v}),
                shown,
            )

    return _menu(window, fill)


def plot_area_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        for color, label in PLOT_FILLS:
            object_menu.add_command(
                menu, safe_tr(label), lambda c=color: format_chart(window, plot_fill=c)
            )
        menu.addSeparator()
        object_menu.add_command(
            menu, safe_tr("其他颜色..."), lambda: _pick_fill(window, "plot_fill", "plotBg")
        )

    return _menu(window, fill)


def quick_layout_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.commands.charts import LAYOUTS

        for number in LAYOUTS:
            object_menu.add_command(
                menu,
                safe_tr("布局 {0}").format(number),
                lambda n=number: format_chart(window, layout=n),
            )

    return _menu(window, fill)


class ChartRotationDialog(QDialog):
    """3-D Rotation: how far the chart is tilted and turned."""

    def __init__(self, x: int, y: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        form = QFormLayout(self)
        self.spin_x = QSpinBox(self)
        self.spin_x.setRange(-90, 90)
        self.spin_x.setValue(x)
        self.spin_y = QSpinBox(self)
        self.spin_y.setRange(0, 360)
        self.spin_y.setValue(y)
        for spin in (self.spin_x, self.spin_y):
            spin.setSuffix("°")
        form.addRow(" ", self.spin_x)
        form.addRow(" ", self.spin_y)
        self._labels = (form.labelForField(self.spin_x), form.labelForField(self.spin_y))
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("三维旋转"))
        self._labels[0].setText(safe_tr("X 旋转:"))
        self._labels[1].setText(safe_tr("Y 旋转:"))


def rotate_chart(window: LedgerWindow) -> bool:
    if _selected(window, "chart") is None:
        return False
    view = _chart_data(window).get("view3D")
    if not view:
        QMessageBox.information(
            window, safe_tr("三维旋转"), safe_tr("只有三维柱形图和三维条形图可以旋转。")
        )
        return False
    x, y = round(float(view.get("rotX", 15))), round(float(view.get("rotY", 20)))
    dlg = ChartRotationDialog(x, y, window)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    return format_chart(window, rotation_x=dlg.spin_x.value(), rotation_y=dlg.spin_y.value())


def select_chart_data(window: LedgerWindow) -> bool:
    obj = _selected(window, "chart")
    layer = window.spreadsheet_view.object_layer
    return obj is not None and bool(layer.open_chart_source_dialog(obj))


# -- Home > Styles > Format as Table ------------------------------------------------------


def _style_icon(window: LedgerWindow, name: str) -> QIcon:
    """A small picture of a table style: heading, then banded rows."""
    from atboffice.modules.spreadsheet.models.table_style import builtin_table_style

    theme = getattr(window.spreadsheet_view.workbook, "theme_colors", None)
    spec = builtin_table_style(name, theme)
    pixmap = QPixmap(32, 20)
    pixmap.fill(QColor("white"))
    painter = QPainter(pixmap)
    parts = (spec.header, spec.band1, spec.band2, spec.band1) if spec is not None else ()
    for row, part in enumerate(parts):
        whole = spec.whole if spec is not None else None
        fill = (part.fill if part is not None else None) or (whole.fill if whole else None)
        if fill:
            painter.fillRect(0, row * 5, 32, 5, QColor(fill))
    painter.setPen(QColor("#A6A6A6"))
    painter.drawRect(0, 0, 31, 19)
    painter.end()
    return QIcon(pixmap)


def format_as_table(window: LedgerWindow, style: str) -> bool:
    """Make the selection (or the data round the cell) a table in ``style``."""
    from atboffice.modules.spreadsheet.commands._common import a1

    pr = window.spreadsheet_view.selection.primary_range
    params = {
        "range": a1((pr.min_r, pr.min_c, pr.max_r, pr.max_c)),
        "style": style,
        "sheet": window.spreadsheet_view.model.name,
    }
    return window.run_ledger_command("ledger.table.format", params) is not None


def table_styles_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        for title, prefix, numbers in TABLE_STYLE_GROUPS:
            sub = menu.addMenu(safe_tr(title))
            for number in numbers:
                name = f"{prefix}{number}"
                action = object_menu.add_command(
                    sub,
                    f"{safe_tr(title)} {number}",
                    lambda n=name: format_as_table(window, n),
                )
                action.setIcon(_style_icon(window, name))
        menu.addSeparator()
        object_menu.add_command(
            menu,
            safe_tr("自动套用格式..."),
            lambda: window.action_registry.trigger_action("autoFormat"),
        )

    return _menu(window, fill)


def install_ledger_object_tools(window: LedgerWindow) -> None:
    """Register the commands above on ``window``."""
    commands: tuple[tuple[str, str, str, Callable[[LedgerWindow], Any] | None], ...] = (
        ("picCorrections", "更正", "picture", None),
        ("picColor", "颜色", "themes", None),
        ("picArtistic", "艺术效果", "wordart", None),
        ("picCompress", "压缩图片...", "picture", compress_picture),
        ("picChange", "更改图片...", "picture", change_picture),
        (
            "picReset",
            "重设图片",
            "undo",
            lambda w: _run(w, "ledger.picture.reset", "image"),
        ),
        ("picStyles", "快速样式", "picture", None),
        ("chartElements", "图表元素", "chart", None),
        ("chartFormatSelection", "设置所选内容格式", "formatCells", format_chart_selection),
        ("chartResetStyle", "重设以匹配样式", "undo", lambda w: format_chart(w, reset=True)),
        ("chartAxes", "坐标轴", "chart", None),
        ("chartPlotArea", "绘图区", "chart", None),
        ("chartRotation", "三维旋转...", "chart", rotate_chart),
        ("chartQuickLayout", "快速布局", "chart", None),
        ("chartSelectData", "选择数据...", "table", select_chart_data),
        ("formatAsTable", "套用表格格式", "tableAutoFormat", None),
    )
    for aid, label, icon, handler in commands:
        run: Callable[[], Any] = (lambda: None) if handler is None else _bound(window, handler)
        _register(window, aid, label, run, icon=get_office_icon(icon))


def _bound(window: LedgerWindow, handler: Callable[[LedgerWindow], Any]) -> Callable[[], Any]:
    return lambda: handler(window)
