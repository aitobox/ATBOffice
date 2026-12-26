# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The MCP Console's list of open documents, with and without a window."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

logger = logging.getLogger(__name__)

REFRESH_MS = 1000


class McpSessionsTab(QWidget):
    """Every open document session; opens or raises its window."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._shown: list[tuple[str, ...]] = []
        self._ids: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self.table = QTableWidget(0, 5, self)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._sync_button)
        self.table.cellDoubleClicked.connect(lambda _row, _column: self.open_selected())
        layout.addWidget(self.table, stretch=1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.btn_open = QPushButton(self)
        self.btn_open.setAutoDefault(False)
        self.btn_open.clicked.connect(lambda _checked=False: self.open_selected())
        buttons.addWidget(self.btn_open)
        layout.addLayout(buttons)

        # Sessions come and go from windows, agents and scripts alike; looking
        # once a second, while anyone is, catches them all.
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self.retranslate_ui()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def refresh(self) -> None:
        """List the sessions as they are now, keeping the selection."""
        from atboffice.control.session import get_session_manager
        from atboffice.mcp.windows import sync_window_sessions

        sync_window_sessions()
        kinds = {
            "writer": "Quire",
            "spreadsheet": "Ledger",
            "presentation": "Lectern",
        }
        sessions = get_session_manager().sessions
        rows = [
            (
                session.path.name if session.path is not None else safe_tr("未保存的文档"),
                kinds.get(session.kind, session.kind),
                str(session.path or ""),
                safe_tr("已修改") if session.dirty else "",
                safe_tr("窗口") if session.has_window else safe_tr("后台"),
            )
            for session in sessions
        ]
        ids = [session.session_id for session in sessions]
        if (rows, ids) == (self._shown, self._ids):
            return
        chosen = self.selected_id()
        self._shown, self._ids = rows, ids
        self.table.setRowCount(len(rows))
        for row, texts in enumerate(rows):
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row, column, item)
        if chosen in ids:
            self.table.selectRow(ids.index(chosen))
        else:
            self.table.clearSelection()
        self._sync_button()

    def selected_id(self) -> str | None:
        """The id of the session selected in the table."""
        rows = self.table.selectionModel().selectedRows()
        return self._ids[rows[0].row()] if rows and rows[0].row() < len(self._ids) else None

    def _selected(self) -> Any | None:
        from atboffice.control.session import get_session_manager

        chosen = self.selected_id()
        return get_session_manager().get(chosen) if chosen is not None else None

    def _sync_button(self) -> None:
        session = self._selected()
        self.btn_open.setEnabled(session is not None)
        shown = session is not None and session.has_window
        self.btn_open.setText(safe_tr("转到窗口") if shown else safe_tr("在窗口中打开"))

    def open_selected(self) -> None:
        """Bring the document's window to the front, making one if it has none."""
        session = self._selected()
        if session is None:
            return
        from atboffice.core.window_manager import WindowManager

        try:
            WindowManager.get_instance().open_session_window(session)
        except Exception as err:
            logger.exception("Could not show session %s", session.session_id)
            QMessageBox.warning(self, safe_tr("MCP 控制台"), safe_tr("无法完成此操作：{0}", err))
        self.refresh()

    def retranslate_ui(self) -> None:
        """Say everything again in the current language."""
        self.table.setHorizontalHeaderLabels(
            [
                safe_tr("文档"),
                safe_tr("程序"),
                safe_tr("路径"),
                safe_tr("状态"),
                safe_tr("位置"),
            ]
        )
        self._shown = []
        self.refresh()
        self._sync_button()
