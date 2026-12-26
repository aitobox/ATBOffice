# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The MCP Console's record of what agents did."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.mcp.telemetry import (
    RING_SIZE,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_RUNNING,
    TRANSPORTS,
    McpCallRecord,
    get_call_history,
)
from atboffice.ui.components.mcp_controller import McpController

logger = logging.getLogger(__name__)

COL_TIME, COL_CALL, COL_DOCUMENT, COL_STATUS, COL_DURATION, COL_TRANSPORT = range(6)
RECORD_ROLE = Qt.ItemDataRole.UserRole


class McpLogTab(QWidget):
    """A live table of calls, with filters, a detail view, export and undo."""

    def __init__(self, controller: McpController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: What the table can show, oldest first, by call id.
        self._records: dict[str, McpCallRecord] = {}
        self._build_ui()
        self.retranslate_ui()
        for record in get_call_history().records:
            self._records[record.call_id] = record
        self._fill()
        controller.call_reported.connect(self.add_record)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        filters = QHBoxLayout()
        self.txt_keyword = QLineEdit(self)
        self.txt_keyword.setClearButtonEnabled(True)
        self.txt_keyword.textChanged.connect(self._fill)
        filters.addWidget(self.txt_keyword, stretch=1)
        self.combo_status = QComboBox(self)
        for status in ("", STATUS_RUNNING, STATUS_OK, STATUS_ERROR):
            self.combo_status.addItem("", status)
        self.combo_status.currentIndexChanged.connect(self._fill)
        filters.addWidget(self.combo_status)
        self.combo_transport = QComboBox(self)
        for transport in ("", *TRANSPORTS):
            self.combo_transport.addItem(transport, transport)
        self.combo_transport.currentIndexChanged.connect(self._fill)
        filters.addWidget(self.combo_transport)
        layout.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.table = QTableWidget(0, 6, splitter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_CALL, QHeaderView.ResizeMode.Stretch)
        for column, width in (
            (COL_TIME, 130),
            (COL_DOCUMENT, 150),
            (COL_STATUS, 80),
            (COL_DURATION, 70),
            (COL_TRANSPORT, 110),
        ):
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self._show_selected)
        splitter.addWidget(self.table)
        self.txt_detail = QPlainTextEdit(splitter)
        self.txt_detail.setReadOnly(True)
        splitter.addWidget(self.txt_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, stretch=1)

        buttons = QHBoxLayout()
        self.btn_history = self._button(self.load_history)
        self.btn_clear = self._button(self.clear_view)
        self.btn_export = self._button(self._export)
        self.btn_copy = self._button(self._copy_selected)
        self.btn_undo = self._button(self.undo_selected)
        for button in (self.btn_history, self.btn_clear, self.btn_export):
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.lbl_count = QLabel(self)
        buttons.addWidget(self.lbl_count)
        buttons.addWidget(self.btn_copy)
        buttons.addWidget(self.btn_undo)
        layout.addLayout(buttons)

    def _button(self, clicked: Any) -> QPushButton:
        button = QPushButton(self)
        button.setAutoDefault(False)  # Return belongs to the filter box.
        button.clicked.connect(lambda _checked=False: clicked())
        return button

    # -- the records ----------------------------------------------------------------------

    def add_record(self, record: McpCallRecord) -> None:
        """A call started, or one already listed ended."""
        known = record.call_id in self._records
        self._records[record.call_id] = record
        if len(self._records) > RING_SIZE * 2:
            self._fill_from(list(self._records.values())[-RING_SIZE:])
            return
        row = self._row_of(record.call_id) if known else -1
        if not self._matches(record):
            if row >= 0:
                self.table.removeRow(row)
        elif row >= 0:
            self._set_row(row, record)
        else:
            self.table.insertRow(0)
            self._set_row(0, record)
        self._show_count()
        self._show_selected()

    def load_history(self) -> None:
        """Bring in the calls on disk, those of headless runs included."""
        merged = {record.call_id: record for record in get_call_history().log.read()}
        merged.update(self._records)
        self._fill_from(sorted(merged.values(), key=lambda record: record.timestamp))

    def clear_view(self) -> None:
        """Empty the table; the history on disk stays."""
        self._fill_from([])

    def _fill_from(self, records: list[McpCallRecord]) -> None:
        self._records = {record.call_id: record for record in records}
        self._fill()

    def _matches(self, record: McpCallRecord) -> bool:
        if self.combo_status.currentData() not in ("", record.status):
            return False
        if self.combo_transport.currentData() not in ("", record.transport):
            return False
        words = self.txt_keyword.text().casefold().split()
        if not words:
            return True
        text = json.dumps(asdict(record), ensure_ascii=False, default=str).casefold()
        return all(word in text for word in words)

    def shown(self) -> list[McpCallRecord]:
        """The records that pass the filters, oldest first."""
        return [record for record in self._records.values() if self._matches(record)]

    def _fill(self, *_changed: Any) -> None:
        """Fill the table, newest first, keeping the selected call selected."""
        chosen = self.selected()
        records = self.shown()
        self.table.setRowCount(len(records))
        for row, record in enumerate(reversed(records)):
            self._set_row(row, record)
        self.table.clearSelection()
        row = self._row_of(chosen.call_id) if chosen is not None else -1
        if row >= 0:
            self.table.selectionModel().select(
                self.table.model().index(row, 0),
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
            )
        self._show_count()
        self._show_selected()

    def _set_row(self, row: int, record: McpCallRecord) -> None:
        duration = f"{record.duration_ms:.0f} ms" if record.duration_ms is not None else ""
        texts = (
            _local_time(record.timestamp),
            record.command_name or record.tool_name,
            record.document_name or "",
            _status_text(record.status),
            duration,
            record.transport,
        )
        for column, text in enumerate(texts):
            item = QTableWidgetItem(text)
            item.setToolTip(record.error_message or text)
            if column == COL_DURATION:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, column, item)
        self.table.item(row, COL_TIME).setData(RECORD_ROLE, record.call_id)

    def _row_of(self, call_id: str) -> int:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COL_TIME)
            if item is not None and item.data(RECORD_ROLE) == call_id:
                return row
        return -1

    def _show_count(self) -> None:
        self.lbl_count.setText(safe_tr("{0} 条记录", self.table.rowCount()))
        self.btn_export.setEnabled(self.table.rowCount() > 0)

    # -- the selected call --------------------------------------------------------------------

    def selected(self) -> McpCallRecord | None:
        """The call selected in the table."""
        rows = self.table.selectionModel().selectedRows(COL_TIME)
        return self._records.get(rows[0].data(RECORD_ROLE)) if rows else None

    def _show_selected(self) -> None:
        record = self.selected()
        text = _as_json(record) if record is not None else ""
        if text != self.txt_detail.toPlainText():
            self.txt_detail.setPlainText(text)
        self.btn_copy.setEnabled(record is not None)
        self.btn_undo.setEnabled(record is not None and self._undoable_session(record) is not None)

    def _copy_selected(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.txt_detail.toPlainText())

    @staticmethod
    def _undoable_session(record: McpCallRecord) -> Any | None:
        """The open document whose latest step this call made, or None.

        Only the latest: undoing an earlier one would take back everything done
        since, the person's own work included.
        """
        if not record.undoable or record.status != STATUS_OK or record.session_id is None:
            return None
        from atboffice.control.session import ORIGIN_AGENT, get_session_manager

        session = get_session_manager().get(record.session_id)
        if session is None or session.closed or session.revision != record.revision_after:
            return None
        steps = session.history.steps("undo")
        return session if steps and steps[0]["origin"] == ORIGIN_AGENT else None

    def undo_selected(self) -> None:
        """Take back the selected call, as Ctrl+Z in its window would."""
        record = self.selected()
        session = self._undoable_session(record) if record is not None else None
        if session is None:
            return
        from atboffice.control.commands import get_command_bus
        from atboffice.control.session import ORIGIN_UI

        result = get_command_bus().undo(session.session_id, origin=ORIGIN_UI)
        if result.error is not None:
            QMessageBox.warning(self, safe_tr("MCP 控制台"), result.error.message)
        elif session.window is not None:
            session.window.refresh_after_external_change()
        self._show_selected()

    # -- export ---------------------------------------------------------------------------------

    def _export(self) -> None:
        name, _kind = QFileDialog.getSaveFileName(
            self,
            safe_tr("导出记录"),
            str(Path.home() / "mcp-history.jsonl"),
            "JSONL (*.jsonl);;TXT (*.txt)",
        )
        if name:
            self.export_to(Path(name))

    def export_to(self, target: Path) -> None:
        """Write the calls shown, as text for ``.txt`` and as JSON lines otherwise."""
        if target.suffix.lower() == ".txt":
            lines = [_as_line(record) for record in self.shown()]
        else:
            lines = [
                json.dumps(asdict(record), ensure_ascii=False, default=str)
                for record in self.shown()
            ]
        try:
            target.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        except OSError as err:
            logger.exception("Could not export the MCP history")
            QMessageBox.warning(self, safe_tr("MCP 控制台"), safe_tr("无法完成此操作：{0}", err))

    def retranslate_ui(self) -> None:
        """Say everything again in the current language."""
        self.txt_keyword.setPlaceholderText(safe_tr("按关键字筛选"))
        for index, text in enumerate(
            (safe_tr("全部状态"), *map(_status_text, (STATUS_RUNNING, STATUS_OK, STATUS_ERROR)))
        ):
            self.combo_status.setItemText(index, text)
        self.combo_transport.setItemText(0, safe_tr("全部传输方式"))
        self.table.setHorizontalHeaderLabels(
            [
                safe_tr("时间"),
                safe_tr("工具或命令"),
                safe_tr("文档"),
                safe_tr("状态"),
                safe_tr("耗时"),
                safe_tr("传输方式"),
            ]
        )
        self.txt_detail.setPlaceholderText(
            safe_tr("选择一条记录以查看详细信息（已隐藏密码和令牌）")
        )
        self.btn_history.setText(safe_tr("载入历史记录"))
        self.btn_clear.setText(safe_tr("清空显示的记录"))
        self.btn_export.setText(safe_tr("导出…"))
        self.btn_copy.setText(safe_tr("复制 JSON"))
        self.btn_undo.setText(safe_tr("撤消此步骤"))
        self._fill()


def _status_text(status: str) -> str:
    return {
        STATUS_RUNNING: safe_tr("进行中"),
        STATUS_OK: safe_tr("成功"),
        STATUS_ERROR: safe_tr("失败"),
    }.get(status, status)


def _local_time(timestamp: str) -> str:
    """A record's UTC time on the person's clock."""
    try:
        return datetime.fromisoformat(timestamp).astimezone().strftime("%m-%d %H:%M:%S")
    except ValueError:
        return timestamp


def _as_json(record: McpCallRecord) -> str:
    return json.dumps(asdict(record), indent=2, ensure_ascii=False, default=str)


def _as_line(record: McpCallRecord) -> str:
    """One call as a line of text."""
    parts = [
        record.timestamp,
        record.transport,
        record.status,
        record.command_name or record.tool_name,
        record.document_name or "-",
        f"{record.duration_ms or 0:.0f} ms",
    ]
    if record.error_message:
        parts.append(record.error_message.replace("\n", " "))
    return "\t".join(parts)
