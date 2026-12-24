# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Workbook, review and chart controls of Excel 2010's Ribbon for Ledger (#905).

- Chart Tools: Lines, Up/Down Bars, Save as Template (and applying one).
- Drawing Tools > Format: Edit Shape.
- Data: Connections, Edit Links. Page Layout: Theme Effects.
- Review: Allow Users to Edit Ranges, Track Changes, and what stands in for Share Workbook.

Each asks what it needs to and then runs a ``ledger.*`` command.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.control.commands import get_command_bus
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.views import object_menu
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.ledger_object_tools import (
    _chart_data,
    _choice,
    _menu,
    _run,
    _selected,
    format_chart,
)
from atboffice.ui.shell.ledger_ribbon_commands import _register
from atboffice.ui.shell.ledger_ribbon_tools import selected_objects

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

SHAPE_LABELS = (
    ("rect", "矩形"),
    ("roundRect", "圆角矩形"),
    ("ellipse", "椭圆"),
    ("triangle", "三角形"),
    ("rtTriangle", "直角三角形"),
    ("diamond", "菱形"),
    ("parallelogram", "平行四边形"),
    ("trapezoid", "梯形"),
    ("pentagon", "五边形"),
    ("hexagon", "六边形"),
    ("octagon", "八边形"),
    ("plus", "十字形"),
    ("star5", "星形"),
    ("rightArrow", "右箭头"),
    ("leftArrow", "左箭头"),
    ("upArrow", "上箭头"),
    ("downArrow", "下箭头"),
    ("chevron", "燕尾形"),
    ("wedgeRectCallout", "矩形标注"),
    ("wedgeEllipseCallout", "椭圆形标注"),
    ("cloud", "云形"),
    ("heart", "心形"),
)


def _query(window: LedgerWindow, command: str, **params: Any) -> dict[str, Any]:
    """The result of a command that only reads, without marking the workbook changed."""
    session = window.ensure_session()
    if session is None:
        return {}
    result = get_command_bus().execute(session.session_id, command, params, origin="ui")
    if not result.ok:
        if result.error is not None:
            QMessageBox.warning(window, safe_tr("Ledger 电子表格"), result.error.message)
        return {}
    return result.data or {}


# -- Chart Tools ------------------------------------------------------------------------


def chart_lines_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        data = _chart_data(window)
        now = (bool(data.get("dropLines")), bool(data.get("hiLowLines")))
        for drop, high_low, label in (
            (False, False, "无"),
            (True, False, "垂直线"),
            (False, True, "高低点连线"),
        ):
            _choice(
                menu,
                safe_tr(label),
                lambda d=drop, h=high_low: format_chart(window, drop_lines=d, high_low_lines=h),
                now == (drop, high_low),
            )

    return _menu(window, fill)


def up_down_bars_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        now = bool(_chart_data(window).get("upDownBars"))
        for on, label in ((False, "无"), (True, "涨/跌柱线")):
            _choice(
                menu,
                safe_tr(label),
                lambda v=on: format_chart(window, up_down_bars=v),
                now == on,
            )

    return _menu(window, fill)


def _template_filter() -> str:
    return f"{safe_tr('图表模板文件')} (*.crtx)"


def save_chart_template(window: LedgerWindow) -> bool:
    if _selected(window, "chart") is None:
        return False
    path, _filter = QFileDialog.getSaveFileName(
        window, safe_tr("保存图表模板"), "Chart1.crtx", _template_filter()
    )
    if not path:
        return False
    # The file dialog asked before replacing a file of exactly this name.
    asked = Path(path).suffix.lower() == ".crtx"
    obj = _selected(window, "chart")
    params = {"object_id": obj.id, "path": path, "overwrite": asked}
    return bool(_query(window, "ledger.chart.save_template", **params))


def apply_chart_template(window: LedgerWindow) -> bool:
    if _selected(window, "chart") is None:
        return False
    path, _filter = QFileDialog.getOpenFileName(
        window, safe_tr("应用图表模板"), "", _template_filter()
    )
    return bool(path) and _run(window, "ledger.chart.apply_template", "chart", path=path)


# -- Drawing Tools > Format --------------------------------------------------------------


def edit_shape_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    """Change Shape: every outline a selected shape can take."""

    def change(shape: str) -> bool:
        from atboffice.modules.spreadsheet.commands.drawings import SHAPE_KINDS

        sheet = window.spreadsheet_view.model.name
        done = False
        for obj in selected_objects(window):
            if obj.kind in SHAPE_KINDS:
                params = {"object_id": obj.id, "shape": shape, "sheet": sheet}
                done |= window.run_ledger_command("ledger.object.change_shape", params) is not None
        window.spreadsheet_view.object_layer.update()
        return done

    def fill(menu: QMenu) -> None:
        for shape, label in SHAPE_LABELS:
            object_menu.add_command(menu, safe_tr(label), lambda s=shape: change(s))

    return _menu(window, fill)


# -- Page Layout > Themes ----------------------------------------------------------------


def theme_effects_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.models.theme_effects import EFFECT_SETS, KEY

        now = window.spreadsheet_view.workbook.extra.get(KEY)
        for key, (label, _shadows) in EFFECT_SETS.items():
            _choice(
                menu,
                safe_tr(label),
                lambda k=key: window.run_ledger_command(
                    "ledger.page.theme_effects", {"effects": k}
                ),
                key == now,
            )

    return _menu(window, fill)


# -- lists in dialogs --------------------------------------------------------------------


class _ListDialog(QDialog):
    """A table with buttons beside it; ``reload`` fills it again after each button."""

    TITLE = ""
    COLUMNS: tuple[str, ...] = ()

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self.window_ = window
        self.table = QTableWidget(0, len(self.COLUMNS), self)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self.sync_buttons)
        self._buttons: list[tuple[QPushButton, str, bool]] = []
        self.column = QVBoxLayout()
        self.column.addStretch(1)
        body = QHBoxLayout()
        body.addWidget(self.table, 1)
        body.addLayout(self.column)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(self.box)
        self.resize(560, 300)

    def add_button(self, label: str, run: Callable[[], Any], *, needs_row: bool = True) -> None:
        button = QPushButton(self)
        button.setAutoDefault(False)

        def clicked() -> None:
            run()
            self.reload()

        button.clicked.connect(clicked)
        self._buttons.append((button, label, needs_row))
        self.column.insertWidget(self.column.count() - 1, button)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr(self.TITLE))
        self.table.setHorizontalHeaderLabels([safe_tr(text) for text in self.COLUMNS])
        for button, label, _needs_row in self._buttons:
            button.setText(safe_tr(label))
        self.box.button(QDialogButtonBox.StandardButton.Close).setText(safe_tr("关闭"))

    def rows(self) -> list[tuple[str, ...]]:
        """The rows to list, one text per column; each dialog has its own."""
        return []

    def reload(self) -> None:
        keep = self.table.currentRow()
        rows = self.rows()
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(r, c, item)
        if rows:
            self.table.selectRow(min(max(keep, 0), len(rows) - 1))
        self.sync_buttons()

    def sync_buttons(self) -> None:
        has_row = self.table.rowCount() > 0 and self.table.currentRow() >= 0
        for button, _label, needs_row in self._buttons:
            button.setEnabled(has_row or not needs_row)


class ConnectionsDialog(_ListDialog):
    """Workbook Connections: the data sources of the workbook, and Refresh All."""

    TITLE = "工作簿连接"
    COLUMNS = ("名称", "说明", "类型", "来源")

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self.add_button(
            "全部刷新",
            lambda: window.action_registry.trigger_action("refreshAll"),
            needs_row=False,
        )
        self.retranslate_ui()
        self.reload()

    def rows(self) -> list[tuple[str, ...]]:
        found = _query(self.window_, "ledger.data.connections").get("connections", [])
        return [(c["name"], c["description"], c["type"], c["source"]) for c in found]


class EditLinksDialog(_ListDialog):
    """Edit Links: the other workbooks formulas refer to."""

    TITLE = "编辑链接"
    COLUMNS = ("来源", "工作表", "单元格")

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self._links: list[dict[str, Any]] = []
        self.add_button("更改源...", self.change_source)
        self.add_button("断开链接", self.break_link)
        self.retranslate_ui()
        self.reload()

    def rows(self) -> list[tuple[str, ...]]:
        self._links = _query(self.window_, "ledger.link.list").get("links", [])
        return [(k["target"], ", ".join(k["sheets"]), str(k["cells"])) for k in self._links]

    def change_source(self) -> None:
        link = self._links[self.table.currentRow()]
        path, _filter = QFileDialog.getOpenFileName(
            self,
            safe_tr("更改源"),
            link["target"],
            f"{safe_tr('Excel 工作簿')} (*.xlsx *.xlsm *.xlsb *.xls)",
        )
        if path:
            params = {"index": link["index"], "target": path}
            self.window_.run_ledger_command("ledger.link.change_source", params)

    def break_link(self) -> None:
        link = self._links[self.table.currentRow()]
        answer = QMessageBox.question(
            self,
            safe_tr("断开链接"),
            safe_tr("断开链接会把使用它的公式永久转换为当前值。是否断开链接？"),
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.window_.run_ledger_command("ledger.link.break", {"index": link["index"]})


# -- Review > Allow Users to Edit Ranges -------------------------------------------------


class EditRangeDialog(QDialog):
    """New or Modify Range: title, cells and password."""

    def __init__(
        self, name: str, cells: str, has_password: bool, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.edit_name = QLineEdit(name, self)
        self.edit_cells = QLineEdit(cells, self)
        self.edit_password = QLineEdit(self)
        self.edit_password.setEchoMode(QLineEdit.EchoMode.Password)
        self._has_password = has_password
        self.form = QFormLayout(self)
        for edit in (self.edit_name, self.edit_cells, self.edit_password):
            self.form.addRow(" ", edit)
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.form.addRow(box)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("可编辑区域"))
        for edit, label in (
            (self.edit_name, "标题(&T):"),
            (self.edit_cells, "引用单元格(&R):"),
            (self.edit_password, "区域密码(&P):"),
        ):
            self.form.labelForField(edit).setText(safe_tr(label))
        if self._has_password:
            self.edit_password.setPlaceholderText(safe_tr("留空则保留原密码"))

    def params(self) -> dict[str, Any]:
        password = self.edit_password.text()
        keep = not password and self._has_password
        return {
            "name": self.edit_name.text(),
            "range": self.edit_cells.text(),
            "password": None if keep else password,
        }


class EditRangesDialog(_ListDialog):
    """Allow Users to Edit Ranges: what stays editable once the sheet is protected."""

    TITLE = "允许用户编辑区域"
    COLUMNS = ("标题", "引用单元格", "密码")

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self._ranges: list[dict[str, Any]] = []
        self.add_button("新建...", self.new_range, needs_row=False)
        self.add_button("修改...", self.modify_range)
        self.add_button("删除", self.delete_range)
        self.add_button(
            "保护工作表...",
            lambda: window.action_registry.trigger_action("protectSheet"),
            needs_row=False,
        )
        self.retranslate_ui()
        self.setWindowTitle(safe_tr(self.TITLE))
        self.reload()

    def rows(self) -> list[tuple[str, ...]]:
        sheet = self.window_.spreadsheet_view.model.name
        found = _query(self.window_, "ledger.protect.edit_ranges.list", sheet=sheet)
        self._ranges = found.get("ranges", [])
        yes, no = safe_tr("是"), safe_tr("否")
        return [(er["name"], er["range"], yes if er["has_password"] else no) for er in self._ranges]

    def _set(self, dialog: EditRangeDialog, old: str | None = None) -> None:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        run, params = self.window_.run_ledger_command, dialog.params()
        if old is not None and params["name"].strip().lower() != old.lower():
            if dialog._has_password and params["password"] is None:
                QMessageBox.information(
                    self, safe_tr(self.TITLE), safe_tr("更改标题时请重新输入区域密码。")
                )
                return
            if run("ledger.protect.edit_ranges.set", params) is not None:
                run("ledger.protect.edit_ranges.delete", {"name": old})
            return
        run("ledger.protect.edit_ranges.set", params)

    def new_range(self) -> None:
        from atboffice.modules.spreadsheet.commands._common import a1

        taken = {er["name"].lower() for er in self._ranges}
        number = 1
        while (name := safe_tr("区域{0}", number)).lower() in taken:
            number += 1
        cells = " ".join(
            a1((rg.min_r, rg.min_c, rg.max_r, rg.max_c))
            for rg in self.window_.spreadsheet_view.selection.ranges
        )
        self._set(EditRangeDialog(name, cells, False, self))

    def modify_range(self) -> None:
        er = self._ranges[self.table.currentRow()]
        self._set(EditRangeDialog(er["name"], er["range"], er["has_password"], self), er["name"])

    def delete_range(self) -> None:
        name = self._ranges[self.table.currentRow()]["name"]
        self.window_.run_ledger_command("ledger.protect.edit_ranges.delete", {"name": name})


# -- Review > Track Changes --------------------------------------------------------------


class ChangesDialog(_ListDialog):
    """The changed cells, to accept or reject one by one or together."""

    TITLE = "接受或拒绝修订"
    COLUMNS = ("工作表", "单元格", "原内容", "新内容")

    def __init__(self, window: LedgerWindow) -> None:
        super().__init__(window)
        self._changes: list[dict[str, Any]] = []
        self.add_button("接受", lambda: self.decide("accept"))
        self.add_button("拒绝", lambda: self.decide("reject"))
        self.add_button("全部接受", lambda: self.decide("accept", every=True))
        self.add_button("全部拒绝", lambda: self.decide("reject", every=True))
        self.retranslate_ui()
        self.reload()

    def rows(self) -> list[tuple[str, ...]]:
        self._changes = _query(self.window_, "ledger.changes.list").get("changes", [])

        def text(value: Any) -> str:
            return "" if value is None else str(value)

        return [(c["sheet"], c["cell"], text(c["old"]), text(c["new"])) for c in self._changes]

    def decide(self, verb: str, *, every: bool = False) -> None:
        change = self._changes[self.table.currentRow()]
        params = {} if every else {"sheet": change["sheet"], "range": change["cell"]}
        self.window_.run_ledger_command(f"ledger.changes.{verb}", params)


def toggle_tracking(window: LedgerWindow) -> bool:
    from atboffice.modules.spreadsheet.models.tracked_changes import is_tracking

    on = not is_tracking(window.spreadsheet_view.workbook)
    if not on:
        waiting = _query(window, "ledger.changes.list").get("count", 0)
        if waiting:
            answer = QMessageBox.question(
                window,
                safe_tr("修订"),
                safe_tr("停止跟踪后，修订标记将被清除，单元格保留当前内容。是否停止？"),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
    _query(window, "ledger.changes.track", on=on)
    window.spreadsheet_view.grid.viewport().update()
    return True


def track_changes_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.models.tracked_changes import is_tracking

        on = is_tracking(window.spreadsheet_view.workbook)
        menu.setToolTipsVisible(True)
        _choice(menu, safe_tr("突出显示修订"), lambda: toggle_tracking(window), on)
        menu.actions()[-1].setToolTip(safe_tr("从现在起标出更改的单元格。修订不会保存到文件中。"))
        decide = object_menu.add_command(
            menu, safe_tr("接受或拒绝修订..."), lambda: ChangesDialog(window).exec()
        )
        decide.setEnabled(on)

    return _menu(window, fill)


# -- Review > Share Workbook ----------------------------------------------------------------


class ShareWorkbookDialog(QDialog):
    """Says that a workbook has one editor at a time, and offers what Ledger has instead.

    Excel's shared workbooks merge the edits of several people into one file. Ledger does
    not, so it changes nothing here rather than mark a file as shared.
    """

    def __init__(self, window: LedgerWindow, *, protect: bool = False) -> None:
        super().__init__(window)
        self.window_ = window
        self.protect = protect
        self.notice = QLabel(self)
        self.notice.setWordWrap(True)
        self.track = QCheckBox(self)
        self.lock = QPushButton(self)
        self.lock.setAutoDefault(False)
        self.lock.setVisible(protect)
        self.lock.clicked.connect(lambda: window.action_registry.trigger_action("protectWorkbook"))
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.notice)
        layout.addWidget(self.track)
        layout.addWidget(self.lock, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        layout.addWidget(self.box)
        self.setMinimumWidth(420)
        self.retranslate_ui()
        self._sync()
        self.track.clicked.connect(self._toggle)

    def _sync(self) -> None:
        from atboffice.modules.spreadsheet.models.tracked_changes import is_tracking

        self.track.setChecked(is_tracking(self.window_.spreadsheet_view.workbook))

    def _toggle(self) -> None:
        toggle_tracking(self.window_)
        self._sync()  # the person may have kept tracking on when asked

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("保护并共享工作簿" if self.protect else "共享工作簿"))
        self.notice.setText(
            safe_tr(
                "ATBOffice 不支持多人同时编辑同一工作簿。可以改为突出显示修订，再逐项接受或拒绝。"
            )
        )
        self.track.setText(safe_tr("突出显示修订"))
        self.lock.setText(safe_tr("保护工作簿..."))
        self.box.button(QDialogButtonBox.StandardButton.Close).setText(safe_tr("关闭"))


def install_ledger_workbook_tools(window: LedgerWindow) -> None:
    """Register the commands above on ``window``."""
    drop: Callable[[LedgerWindow], Any] = lambda _w: None  # noqa: E731 - the menu does the work
    commands: tuple[tuple[str, str, str, Callable[[LedgerWindow], Any]], ...] = (
        ("chartLines", "折线", "chart", drop),
        ("chartUpDownBars", "涨/跌柱线", "chart", drop),
        ("chartSaveTemplate", "另存为模板", "save", save_chart_template),
        ("chartApplyTemplate", "应用图表模板...", "chart", apply_chart_template),
        ("editShape", "编辑形状", "insertShape", drop),
        ("themeEffects", "效果", "shadowText", drop),
        ("dataConnections", "连接", "tableProps", lambda w: ConnectionsDialog(w).exec()),
        ("editLinks", "编辑链接", "hyperlink", lambda w: EditLinksDialog(w).exec()),
        ("allowEditRanges", "允许用户编辑区域...", "protect", lambda w: EditRangesDialog(w).exec()),
        ("trackChangesMenu", "修订", "trackChanges", drop),
        ("shareWorkbook", "共享工作簿...", "protect", lambda w: ShareWorkbookDialog(w).exec()),
        (
            "protectShareWorkbook",
            "保护并共享工作簿...",
            "protect",
            lambda w: ShareWorkbookDialog(w, protect=True).exec(),
        ),
    )
    for aid, label, icon, handler in commands:
        _register(window, aid, label, lambda h=handler: h(window), icon=get_office_icon(icon))
