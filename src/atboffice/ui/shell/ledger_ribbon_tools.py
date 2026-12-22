# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 contextual-tab and Formulas/Review/Page Layout controls for Ledger (#779).

- Drawing, Picture and Chart Tools > Format: Shape Height and Width, Size and
  Properties, Rotate, Align, Selection Pane, Quick Styles, Shape Fill, Shape Outline
  and Shape Effects.
- Table Tools > Design > Table Style Options: Banded Rows, First Column, Last
  Column, Banded Columns.
- Chart Tools > Design > Switch Row/Column; Insert > Other Charts and All Chart Types.
- Formulas: Show Formulas, Calculation Options, Calculate Now, Calculate Sheet.
- Review > Comments: Previous and Next.
- Page Layout > Scale to Fit: Width, Height and Scale.

Each command is a registered action, so the classic UI and an agent see the same
command. Document settings run through ``ledger.*`` commands (``commands.sheet_tools``);
drawing-object edits go through the window's drawing undo snapshot, as the other
object commands do.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.ledger_ribbon_commands import _register

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
    from atboffice.ui.shell.ledger_window import LedgerWindow

logger = logging.getLogger(__name__)

#: Sheet pixels per centimetre (96 DPI), the unit Excel shows shape sizes in.
PX_PER_CM = 96.0 / 2.54

#: Rotate menu: action id, label, degrees clockwise (0 = flip; see FLIPS).
ROTATE_ITEMS: tuple[tuple[str, str, int], ...] = (
    ("objRotateRight90", "向右旋转 90°", 90),
    ("objRotateLeft90", "向左旋转 90°", -90),
)
FLIP_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("objFlipVertical", "垂直翻转", "v"),
    ("objFlipHorizontal", "水平翻转", "h"),
)

#: Align menu: action id, label, mode.
ALIGN_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("objAlignLeft", "左对齐", "left"),
    ("objAlignCenter", "左右居中", "center"),
    ("objAlignRight", "右对齐", "right"),
    ("objAlignTop", "顶端对齐", "top"),
    ("objAlignMiddle", "上下居中", "middle"),
    ("objAlignBottom", "底端对齐", "bottom"),
    ("objDistributeH", "横向分布", "distribute_h"),
    ("objDistributeV", "纵向分布", "distribute_v"),
)

_ALIGN_ICONS = {
    "left": "alignLeft",
    "center": "alignCenter",
    "right": "alignRight",
    "top": "alignTop",
    "middle": "alignMiddle",
    "bottom": "alignBottom",
    "distribute_h": "distCols",
    "distribute_v": "distRows",
}

#: Shape Quick Styles (Office 2010 theme): action id, label, fill, outline, text colour.
QUICK_STYLES: tuple[tuple[str, str, str, str, str], ...] = (
    ("shapeStyleOutlineBlue", "彩色轮廓 - 蓝色", "#FFFFFF", "#4F81BD", "#000000"),
    ("shapeStyleFillBlue", "彩色填充 - 蓝色", "#4F81BD", "#385D8A", "#FFFFFF"),
    ("shapeStyleFillRed", "彩色填充 - 红色", "#C0504D", "#8C3836", "#FFFFFF"),
    ("shapeStyleFillGreen", "彩色填充 - 绿色", "#9BBB59", "#71893F", "#FFFFFF"),
    ("shapeStyleFillPurple", "彩色填充 - 紫色", "#8064A2", "#5C4776", "#FFFFFF"),
    ("shapeStyleFillOrange", "彩色填充 - 橙色", "#F79646", "#B66D31", "#FFFFFF"),
    ("shapeStyleLight", "浅色 1 轮廓", "#F2F2F2", "#7F7F7F", "#000000"),
)

#: Shape Effects: action id, label, shadow, glow (point units, as DrawingML).
SHAPE_EFFECTS: tuple[tuple[str, str, dict[str, Any] | None, dict[str, Any] | None], ...] = (
    ("shapeEffectNone", "无效果", None, None),
    (
        "shapeEffectShadow",
        "外部阴影",
        {"angle": 45.0, "dist": 3.0, "blur": 4.0, "color": "#000000", "alpha": 0.4},
        None,
    ),
    ("shapeEffectGlow", "发光", None, {"rad": 5.0, "color": "#4F81BD", "alpha": 0.6}),
)

#: Table Style Options: action id, label, ``ledger.table.style_options`` parameter,
#: TableStyleInfo attribute.
TABLE_OPTIONS: tuple[tuple[str, str, str, str], ...] = (
    ("tableBandedRows", "镶边行", "banded_rows", "show_row_stripes"),
    ("tableFirstColumn", "第一列", "first_column", "show_first_column"),
    ("tableLastColumn", "最后一列", "last_column", "show_last_column"),
    ("tableBandedColumns", "镶边列", "banded_columns", "show_column_stripes"),
)

#: Insert > Other Charts: chart types the Charts group has no button for.
OTHER_CHARTS: tuple[str, ...] = ("chart_type_area", "chart_type_scatter", "chart_type_radar")


# -- drawing objects --------------------------------------------------------------------


def _layer(window: LedgerWindow) -> Any:
    return getattr(window.spreadsheet_view, "object_layer", None)


def selected_objects(window: LedgerWindow) -> list[FloatingObject]:
    layer = _layer(window)
    return list(getattr(layer, "selected_objects", []) or []) if layer is not None else []


def _edit_objects(window: LedgerWindow, label: str, mutate: Callable[[], Any]) -> None:
    layer = _layer(window)

    def _run() -> None:
        mutate()
        if layer is not None:
            for obj in selected_objects(window):
                layer.object_modified.emit(obj)
            layer.update()

    window._record_drawing_edit(label, _run)


def object_size_cm(window: LedgerWindow) -> tuple[float, float] | None:
    """(height, width) of the selected object in centimetres, or None."""
    from atboffice.modules.spreadsheet.views.object_layer import object_sheet_rect

    objs = selected_objects(window)
    if not objs:
        return None
    _x, _y, w, h = object_sheet_rect(objs[0], window.spreadsheet_view.model.geometry)
    return round(h / PX_PER_CM, 2), round(w / PX_PER_CM, 2)


def set_object_size(
    window: LedgerWindow, *, height_cm: float | None = None, width_cm: float | None = None
) -> bool:
    """Shape Height / Shape Width: resize the selected objects, keeping their top left.

    An object whose aspect ratio is locked keeps it, as in Excel.
    """
    from atboffice.modules.spreadsheet.views.object_layer import (
        object_sheet_rect,
        set_object_sheet_rect,
    )

    objs = selected_objects(window)
    if not objs or (height_cm is None and width_cm is None):
        return False
    geo = window.spreadsheet_view.model.geometry

    def _apply() -> None:
        for obj in objs:
            x, y, w, h = object_sheet_rect(obj, geo)
            new_w = w if width_cm is None else max(1, round(width_cm * PX_PER_CM))
            new_h = h if height_cm is None else max(1, round(height_cm * PX_PER_CM))
            if getattr(obj, "lock_aspect", False) and w and h:
                if height_cm is not None and width_cm is None:
                    new_w = max(1, round(w * new_h / h))
                elif width_cm is not None and height_cm is None:
                    new_h = max(1, round(h * new_w / w))
            set_object_sheet_rect(obj, geo, x, y, new_w, new_h)
            obj.xfrm_size = None

    _edit_objects(window, "大小", _apply)
    return True


def rotate_objects(window: LedgerWindow, degrees: int) -> bool:
    """Rotate Right 90° / Rotate Left 90°."""
    objs = [o for o in selected_objects(window) if o.kind != "chart"]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            obj.rotation = (float(obj.rotation or 0.0) + degrees) % 360.0

    _edit_objects(window, "旋转", _apply)
    return True


def flip_objects(window: LedgerWindow, axis: str) -> bool:
    """Flip Vertical (``"v"``) / Flip Horizontal (``"h"``)."""
    objs = [o for o in selected_objects(window) if o.kind != "chart"]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            if axis == "h":
                obj.flip_h = not obj.flip_h
            else:
                obj.flip_v = not obj.flip_v

    _edit_objects(window, "翻转", _apply)
    return True


def align_objects(window: LedgerWindow, mode: str) -> bool:
    """Align or distribute two or more selected objects (three for distribute)."""
    from atboffice.modules.spreadsheet.views.object_layer import (
        object_sheet_rect,
        set_object_sheet_rect,
    )

    objs = selected_objects(window)
    need = 3 if mode.startswith("distribute") else 2
    if len(objs) < need:
        return False
    geo = window.spreadsheet_view.model.geometry
    rects = {id(o): object_sheet_rect(o, geo) for o in objs}
    left = min(r[0] for r in rects.values())
    top = min(r[1] for r in rects.values())
    right = max(r[0] + r[2] for r in rects.values())
    bottom = max(r[1] + r[3] for r in rects.values())

    def _target(obj: Any) -> tuple[int, int]:
        x, y, w, h = rects[id(obj)]
        if mode == "left":
            return left, y
        if mode == "center":
            return (left + right) // 2 - w // 2, y
        if mode == "right":
            return right - w, y
        if mode == "top":
            return x, top
        if mode == "middle":
            return x, (top + bottom) // 2 - h // 2
        if mode == "bottom":
            return x, bottom - h
        return x, y

    def _apply() -> None:
        if mode == "distribute_h":
            ordered = sorted(objs, key=lambda o: rects[id(o)][0])
            gap = (right - left - sum(rects[id(o)][2] for o in ordered)) / (len(ordered) - 1)
            pos = float(left)
            for obj in ordered:
                x, y, w, h = rects[id(obj)]
                set_object_sheet_rect(obj, geo, round(pos), y, w, h)
                pos += w + gap
            return
        if mode == "distribute_v":
            ordered = sorted(objs, key=lambda o: rects[id(o)][1])
            gap = (bottom - top - sum(rects[id(o)][3] for o in ordered)) / (len(ordered) - 1)
            pos = float(top)
            for obj in ordered:
                x, y, w, h = rects[id(obj)]
                set_object_sheet_rect(obj, geo, x, round(pos), w, h)
                pos += h + gap
            return
        for obj in objs:
            _x, _y, w, h = rects[id(obj)]
            nx, ny = _target(obj)
            set_object_sheet_rect(obj, geo, nx, ny, w, h)

    _edit_objects(window, "对齐", _apply)
    return True


def apply_quick_style(window: LedgerWindow, fill: str, line: str, text: str) -> bool:
    """Shape Quick Styles: theme fill, outline and text colours."""
    objs = [o for o in selected_objects(window) if o.kind not in ("chart", "image", "picture")]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            obj.fill_type = "solid"
            obj.fill_color = fill
            obj.fill_alpha = 1.0
            obj.line_visible = True
            obj.line_color = line
            obj.text_color = text

    _edit_objects(window, "快速样式", _apply)
    return True


def apply_outline_color(window: LedgerWindow, color: str) -> bool:
    """Shape Outline colour; "none" removes the outline."""
    objs = [o for o in selected_objects(window) if o.kind != "chart"]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            if not color or color.lower() in ("none", "transparent"):
                obj.line_visible = False
            else:
                obj.line_visible = True
                obj.line_color = color

    _edit_objects(window, "形状轮廓", _apply)
    return True


def apply_effect(
    window: LedgerWindow, shadow: dict[str, Any] | None, glow: dict[str, Any] | None
) -> bool:
    """Shape Effects: an outer shadow, a glow, or neither."""
    objs = [o for o in selected_objects(window) if o.kind != "chart"]
    if not objs:
        return False

    def _apply() -> None:
        for obj in objs:
            obj.shadow = dict(shadow) if shadow else None
            obj.glow = dict(glow) if glow else None

    _edit_objects(window, "形状效果", _apply)
    return True


class SelectionPane(QDialog):
    """Selection Pane: every object on the sheet, top of the stack first.

    Clicking a name selects the object; Bring Forward and Send Backward reorder it.
    """

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self._window = window
        self.setModal(False)
        layout = QVBoxLayout(self)
        self.list = QListWidget(self)
        self.list.itemClicked.connect(self._select)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        self.btn_up = QPushButton(self)
        self.btn_up.clicked.connect(lambda: self._reorder(True))
        self.btn_down = QPushButton(self)
        self.btn_down.clicked.connect(lambda: self._reorder(False))
        row.addWidget(self.btn_up)
        row.addWidget(self.btn_down)
        row.addStretch()
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        layer = _layer(window)
        if layer is not None:
            layer.object_selected.connect(lambda *_: self.refresh())
        self.retranslate_ui()
        self.refresh()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("选择和可见性"))
        self.btn_up.setText(safe_tr("上移一层"))
        self.btn_down.setText(safe_tr("下移一层"))

    def objects(self) -> list[FloatingObject]:
        layer = _layer(self._window)
        objs = list(getattr(layer, "objects", []) or []) if layer is not None else []
        return sorted(objs, key=lambda o: o.z_index, reverse=True)

    def refresh(self) -> None:
        selected = {id(o) for o in selected_objects(self._window)}
        self.list.blockSignals(True)
        self.list.clear()
        for obj in self.objects():
            item = QListWidgetItem(obj.name or safe_tr("对象"))
            item.setData(Qt.ItemDataRole.UserRole, obj.id)
            self.list.addItem(item)
            if id(obj) in selected:
                item.setSelected(True)
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

    def _object(self, item: QListWidgetItem | None) -> FloatingObject | None:
        if item is None:
            return None
        oid = item.data(Qt.ItemDataRole.UserRole)
        return next((o for o in self.objects() if o.id == oid), None)

    def _select(self, item: QListWidgetItem) -> None:
        obj = self._object(item)
        layer = _layer(self._window)
        if obj is not None and layer is not None:
            layer.select_object(obj)

    def _reorder(self, forward: bool) -> None:
        obj = self._object(self.list.currentItem())
        layer = _layer(self._window)
        if obj is None or layer is None:
            return
        move = layer.bring_forward if forward else layer.send_backward
        self._window._record_drawing_edit("上移一层" if forward else "下移一层", lambda: move(obj))
        self.refresh()


def show_selection_pane(window: LedgerWindow) -> SelectionPane:
    pane = getattr(window, "_selection_pane", None)
    if pane is None:
        pane = SelectionPane(window)
        window._selection_pane = pane
    pane.refresh()
    pane.show()
    pane.raise_()
    return pane


# -- size spin boxes --------------------------------------------------------------------


def _size_spin(window: LedgerWindow, which: str, parent: QWidget | None) -> QDoubleSpinBox:
    """Shape Height or Shape Width box (centimetres), following the selected object."""
    spin = QDoubleSpinBox(parent)
    spin.setRange(0.01, 558.0)
    spin.setDecimals(2)
    spin.setSingleStep(0.1)
    spin.setSuffix(" " + safe_tr("厘米"))
    spin.setKeyboardTracking(False)
    spin.setFixedWidth(96)
    tip = "形状高度" if which == "height" else "形状宽度"
    spin.setToolTip(safe_tr(tip))
    spin.setAccessibleName(safe_tr(tip))

    def _sync(*_args: Any) -> None:
        if not is_alive(spin):
            return
        size = object_size_cm(window)
        spin.blockSignals(True)
        spin.setEnabled(size is not None)
        if size is not None:
            spin.setValue(size[0] if which == "height" else size[1])
        spin.blockSignals(False)

    def _changed(value: float) -> None:
        if which == "height":
            set_object_size(window, height_cm=value)
        else:
            set_object_size(window, width_cm=value)

    spin.valueChanged.connect(_changed)
    layer = _layer(window)
    if layer is not None:
        layer.object_selected.connect(_sync)
        layer.object_modified.connect(_sync)
    _sync()
    return spin


def shape_height_box(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    return lambda parent: _size_spin(window, "height", parent)


def shape_width_box(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    return lambda parent: _size_spin(window, "width", parent)


def shape_outline_button(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    from atboffice.ui.components.ribbon_bar import make_ribbon_color_button

    return lambda parent: make_ribbon_color_button(
        "line", "#385D8A", "形状轮廓", lambda c: apply_outline_color(window, c), parent
    )


# -- Formulas > Calculation, Show Formulas ------------------------------------------------


def sync_formula_actions(window: LedgerWindow) -> None:
    reg = window.action_registry
    view = window.spreadsheet_view
    reg.set_checked("showFormulas", bool(view.model.view_state.show_formulas))
    manual = bool(getattr(view.workbook, "manual_calc", False))
    reg.set_checked("calcAutomatic", not manual)
    reg.set_checked("calcManual", manual)


def toggle_show_formulas(window: LedgerWindow) -> None:
    view = window.spreadsheet_view
    show = not view.model.view_state.show_formulas
    if window.run_ledger_command("ledger.view.show_formulas", {"show": show}) is not None:
        view.grid.viewport().update()
    sync_formula_actions(window)


def set_calc_mode(window: LedgerWindow, mode: str) -> None:
    window.run_ledger_command("ledger.calc.set_mode", {"mode": mode})
    sync_formula_actions(window)


def calculate(window: LedgerWindow, sheet_only: bool) -> None:
    sheet = window.spreadsheet_view.model.name if sheet_only else ""
    if window.run_ledger_command("ledger.calc.run", {"sheet": sheet}) is not None:
        window.spreadsheet_view.grid.viewport().update()


# -- Review > Comments: Previous / Next ---------------------------------------------------


def go_to_comment(window: LedgerWindow, forward: bool) -> bool:
    """Select the next (or previous) cell with a comment, by rows, wrapping round."""
    view = window.spreadsheet_view
    cells = sorted(view.model.comments)
    if not cells:
        return False
    here = tuple(view.selection.active_cell)
    if forward:
        target = next((rc for rc in cells if rc > here), cells[0])
    else:
        target = next((rc for rc in reversed(cells) if rc < here), cells[-1])
    view.grid.jump_to(*target)
    return True


# -- Page Layout > Scale to Fit -----------------------------------------------------------


def _fit_values(window: LedgerWindow) -> tuple[int, int, int]:
    from atboffice.modules.spreadsheet.printing.setup import get_print_setup

    setup = get_print_setup(window.spreadsheet_view.model)
    if setup.fit_to:
        return setup.fit_width, setup.fit_height, setup.scale
    return 0, 0, setup.scale


def _apply_fit(window: LedgerWindow, **changes: int) -> None:
    width, height, scale = _fit_values(window)
    params = {"width_pages": width, "height_pages": height, "scale": scale}
    params.update({k: v for k, v in changes.items()})
    window.run_ledger_command("ledger.page.fit", params)


def _pages_combo(window: LedgerWindow, which: str, parent: QWidget | None) -> QComboBox:
    combo = QComboBox(parent)
    tip = "宽度:" if which == "width" else "高度:"
    combo.setToolTip(safe_tr(tip))
    combo.setAccessibleName(safe_tr(tip))
    combo.addItem(safe_tr("自动"), 0)
    for n in range(1, 10):
        combo.addItem(safe_tr("{0} 页").format(n), n)

    def _sync(*_args: Any) -> None:
        if not is_alive(combo):
            return
        width, height, _scale = _fit_values(window)
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(width if which == "width" else height)))
        combo.blockSignals(False)

    def _changed(_index: int) -> None:
        pages = int(combo.currentData() or 0)
        _apply_fit(window, **{"width_pages" if which == "width" else "height_pages": pages})

    combo.currentIndexChanged.connect(_changed)
    window.spreadsheet_view.workbook.active_sheet_changed.connect(_sync)
    _sync()
    return combo


def _scale_spin(window: LedgerWindow, parent: QWidget | None) -> QSpinBox:
    spin = QSpinBox(parent)
    spin.setRange(10, 400)
    spin.setSuffix("%")
    spin.setKeyboardTracking(False)
    spin.setToolTip(safe_tr("缩放比例:"))
    spin.setAccessibleName(safe_tr("缩放比例:"))

    def _sync(*_args: Any) -> None:
        if not is_alive(spin):
            return
        width, height, scale = _fit_values(window)
        spin.blockSignals(True)
        spin.setValue(scale)
        # As in Excel, Scale applies only while Width and Height are Automatic.
        spin.setEnabled(not (width or height))
        spin.blockSignals(False)

    spin.valueChanged.connect(lambda v: _apply_fit(window, scale=int(v)))
    window.spreadsheet_view.workbook.active_sheet_changed.connect(_sync)
    _sync()
    return spin


def fit_width_combo(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    return lambda parent: _pages_combo(window, "width", parent)


def fit_height_combo(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    return lambda parent: _pages_combo(window, "height", parent)


def fit_scale_spin(window: LedgerWindow) -> Callable[[QWidget], QWidget]:
    return lambda parent: _scale_spin(window, parent)


# -- Table Tools > Table Style Options ----------------------------------------------------


def active_table(window: LedgerWindow) -> Any:
    view = window.spreadsheet_view
    r, c = view.selection.active_cell
    table_at = getattr(view.model, "table_at", None)
    return table_at(r, c) if callable(table_at) else None


def sync_table_options(window: LedgerWindow) -> None:
    table = active_table(window)
    info = getattr(table, "style_info", None)
    for aid, _label, _param, attr in TABLE_OPTIONS:
        window.action_registry.set_checked(aid, bool(getattr(info, attr, False)))


def toggle_table_option(window: LedgerWindow, param: str, attr: str) -> bool:
    table = active_table(window)
    if table is None:
        return False
    current = bool(getattr(table.style_info, attr, False))
    result = window.run_ledger_command(
        "ledger.table.style_options", {"table": table.name, param: not current}
    )
    window.spreadsheet_view.grid.viewport().update()
    sync_table_options(window)
    return result is not None


# -- Chart Tools > Switch Row/Column --------------------------------------------------------


def switch_row_column(window: LedgerWindow) -> bool:
    """Plot the selected chart's series from the other direction."""
    menus = getattr(window, "ledger_menus", None)
    layer = _layer(window)
    chart = getattr(layer, "selected_object", None) if layer is not None else None
    if menus is None or chart is None or chart.kind != "chart":
        return False
    source = (chart.chart_data or {}).get("source") or {}
    if not source:
        return False
    return bool(menus.plot_by(source.get("series_in") != "rows"))


# -- menus ----------------------------------------------------------------------------------


def _actions_menu(window: LedgerWindow, ids: tuple[str, ...]) -> Callable[[], QMenu]:
    def _build() -> QMenu:
        menu = QMenu(window)
        for aid in ids:
            if aid == "-":
                menu.addSeparator()
                continue
            act = window.action_registry.get_action(aid)
            if act is not None:
                menu.addAction(act)
        return menu

    return _build


def rotate_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(
        window, (*(r[0] for r in ROTATE_ITEMS), *(f[0] for f in FLIP_ITEMS), "-", "objSizeProps")
    )


def align_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    ids = tuple(a[0] for a in ALIGN_ITEMS)
    return _actions_menu(window, (*ids[:6], "-", *ids[6:]))


def quick_styles_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, tuple(s[0] for s in QUICK_STYLES))


def effects_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, tuple(e[0] for e in SHAPE_EFFECTS))


def calc_options_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, ("calcAutomatic", "calcManual"))


def other_charts_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, (*OTHER_CHARTS, "-", "allChartTypes"))


def install_ledger_ribbon_tools(window: LedgerWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, degrees in ROTATE_ITEMS:
        icon = get_office_icon("rotateR" if degrees > 0 else "rotateL")
        _register(window, aid, label, lambda d=degrees: rotate_objects(window, d), icon=icon)
    for aid, label, axis in FLIP_ITEMS:
        icon = get_office_icon("flipH" if axis == "h" else "flipV")
        _register(window, aid, label, lambda a=axis: flip_objects(window, a), icon=icon)
    _register(window, "objRotateMenu", "旋转", lambda: None, icon=get_office_icon("rotateL"))
    for aid, label, mode in ALIGN_ITEMS:
        icon = get_office_icon(_ALIGN_ICONS.get(mode, "distCols"))
        _register(window, aid, label, lambda m=mode: align_objects(window, m), icon=icon)
    _register(window, "objAlignMenu", "对齐", lambda: None, icon=get_office_icon("alignLeft"))
    _register(
        window,
        "objSizeProps",
        "大小和属性...",
        window.format_selected_object,
        icon=get_office_icon("formatCells"),
    )
    _register(
        window,
        "selectionPane",
        "选择窗格...",
        lambda: show_selection_pane(window),
        icon=get_office_icon("selectObjects"),
    )
    for aid, label, fill, line, text in QUICK_STYLES:
        _register(
            window,
            aid,
            label,
            lambda f=fill, ln=line, t=text: apply_quick_style(window, f, ln, t),
        )
    _register(window, "shapeQuickStyles", "快速样式", lambda: None, icon=get_office_icon("themes"))
    for aid, label, shadow, glow in SHAPE_EFFECTS:
        _register(window, aid, label, lambda s=shadow, g=glow: apply_effect(window, s, g))
    _register(window, "shapeEffects", "形状效果", lambda: None, icon=get_office_icon("shadowText"))

    for aid, label, param, attr in TABLE_OPTIONS:
        _register(
            window,
            aid,
            label,
            lambda p=param, a=attr: toggle_table_option(window, p, a),
            checkable=True,
            icon=get_office_icon("distCols" if "column" in param else "distRows"),
        )

    _register(
        window,
        "chartSwitchRowCol",
        "切换行/列",
        lambda: switch_row_column(window),
        icon=get_office_icon("distRows"),
    )
    _register(
        window,
        "allChartTypes",
        "所有图表类型...",
        window.open_chart_wizard,
        icon=get_office_icon("chart"),
    )
    _register(window, "otherCharts", "其他图表", lambda: None, icon=get_office_icon("chart"))

    _register(
        window,
        "showFormulas",
        "显示公式",
        lambda: toggle_show_formulas(window),
        checkable=True,
        icon=get_office_icon("fx"),
    )
    _register(
        window,
        "calcAutomatic",
        "自动",
        lambda: set_calc_mode(window, "auto"),
        checkable=True,
        checked=True,
    )
    _register(window, "calcManual", "手动", lambda: set_calc_mode(window, "manual"), checkable=True)
    _register(window, "calcOptionsMenu", "计算选项", lambda: None, icon=get_office_icon("options"))
    _register(
        window, "calcNow", "开始计算", lambda: calculate(window, False), icon=get_office_icon("fx")
    )
    _register(
        window,
        "calcSheet",
        "计算工作表",
        lambda: calculate(window, True),
        icon=get_office_icon("fx"),
    )

    _register(
        window,
        "prevComment",
        "上一条",
        lambda: go_to_comment(window, False),
        icon=get_office_icon("comment"),
    )
    _register(
        window,
        "nextComment",
        "下一条",
        lambda: go_to_comment(window, True),
        icon=get_office_icon("comment"),
    )

    view = window.spreadsheet_view
    view.workbook_changed.connect(lambda *_: sync_formula_actions(window))
    view.workbook.active_sheet_changed.connect(lambda *_: sync_formula_actions(window))
    view.selection.selection_changed.connect(lambda *_: sync_table_options(window))
    sync_formula_actions(window)
