# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The status bar field that shows what AI agents are doing here.

The same field in the Start Center, Quire, Ledger and Lectern: a lamp and a few
words. It never takes room from the fields that were there first. Its width does
not depend on what it says, so nothing moves while an agent works; text that does
not fit is elided and in the tooltip. In a narrow window only the lamp is left,
and in a very narrow one nothing. A click opens the MCP Console, a right click a
short menu.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QSizePolicy, QStatusBar, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.ui.components.mcp_controller import (
    RESULT_SHOWN_MS,
    mcp_controller,
    show_mcp_console,
    single_shot,
)
from atboffice.ui.styles.luna_2003 import current_ui_colors, ui_font

LAMP_DIAMETER = 7
LAMP_GAP = 5
MARGIN = 6
#: Width of the text part, in digits of the field's font.
TEXT_DIGITS = 15
#: Gap Qt leaves between two fields.
FIELD_SPACING = 6

STATE_UNSUPPORTED = "unsupported"
STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_FAILED = "failed"
STATE_IDLE = "idle"
STATE_CONNECTED = "connected"
STATE_BUSY = "busy"
STATE_DONE = "done"
STATE_CALL_FAILED = "call_failed"


class McpStatusWidget(QLabel):
    """Lamp and text for the MCP server and the call in progress."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("agentIndicator")
        self.setFont(ui_font(9))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.state = STATE_STOPPED
        self.lamp_only = False
        self._bar: QStatusBar | None = None
        #: Calls in progress, and the last one that ended while its result is shown.
        self._running: dict[str, Any] = {}
        self._ended: Any | None = None
        self._editing = False
        self._result_timer = single_shot(self, RESULT_SHOWN_MS)
        self._result_timer.timeout.connect(self._forget_result)

        self._controller = mcp_controller()
        self._controller.changed.connect(self.refresh)
        self._controller.call_reported.connect(self._on_call)
        self.refresh()

    # -- what it shows -----------------------------------------------------------------

    def _on_call(self, record: Any) -> None:
        if record.status == "running":
            self._running[record.call_id] = record
        else:
            self._running.pop(record.call_id, None)
            self._ended = record
            self._result_timer.start()
        self.refresh()

    def show_editing(self) -> None:
        """An agent has just changed this window's document."""
        self._editing = True
        self._result_timer.start()
        self.refresh()

    def _forget_result(self) -> None:
        self._ended = None
        self._editing = False
        self.refresh()

    def refresh(self) -> None:
        """Work out the state, and say it in words."""
        self.state, text, tip = self._describe()
        self.setText(text)
        self.setToolTip(tip)
        self.setAccessibleName(safe_tr("AI 助手（MCP）"))
        self.setAccessibleDescription(tip)
        self.update()

    def _describe(self) -> tuple[str, str, str]:
        """State, text and tooltip, the most pressing first."""
        if not self._controller.supported:
            return (
                STATE_UNSUPPORTED,
                safe_tr("MCP 不可用"),
                safe_tr("Mac App Store 版本不支持 MCP，请从官网下载直装版。"),
            )
        status = self._controller.status()
        if self._running:
            record = next(reversed(self._running.values()))
            name = _call_name(record)
            return STATE_BUSY, name, safe_tr("AI 助手正在执行：{0}", name)
        if self._ended is not None and self._ended.status == "error":
            name = _call_name(self._ended)
            reason = self._ended.error_message or self._ended.error_code or ""
            return STATE_CALL_FAILED, name, safe_tr("{0} 失败：{1}", name, reason)
        if self._ended is not None:
            name = _call_name(self._ended)
            return STATE_DONE, name, safe_tr("{0} 已完成", name)
        if self._editing:
            text = safe_tr("AI 助手正在编辑")
            return STATE_DONE, text, text
        if self._controller.starting:
            text = safe_tr("MCP 正在启动…")
            return STATE_STARTING, text, text
        if status.running:
            listening = safe_tr("正在监听 {0}", status.url)
            if status.agents_connected:
                count = safe_tr("已连接的 AI 助手：{0}", status.agents_connected)
                return STATE_CONNECTED, safe_tr("AI 助手已连接"), f"{count}\n{listening}"
            return STATE_IDLE, f"MCP: {status.port}", listening
        if status.last_error:
            return (
                STATE_FAILED,
                safe_tr("MCP 启动失败"),
                safe_tr("无法启动 MCP 服务器：{0}", status.last_error),
            )
        return (
            STATE_STOPPED,
            safe_tr("MCP 未启动"),
            safe_tr("MCP 服务器未启动。单击打开 MCP 控制台。"),
        )

    def retranslate_ui(self) -> None:
        """Say it again in the current language."""
        self.refresh()

    # -- how much room it takes ------------------------------------------------------------

    def fit_into(self, bar: QStatusBar) -> None:
        """Follow the width of ``bar``, which holds this field."""
        self._bar = bar
        bar.installEventFilter(self)
        self._fit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._bar and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.LayoutRequest,
        ):
            self._fit()
        return super().eventFilter(watched, event)

    def _fit(self) -> None:
        """Show as much of the field as the other fields leave room for."""
        bar = self._bar
        # A temporary message hides the fields left of it for a moment; the room
        # they leave is not ours, and taking it would make everything jump.
        if bar is None or bar.currentMessage():
            return
        others = bar.sizeHint().width()
        if not self.isHidden():
            others -= self.sizeHint().width()
        room = bar.width() - others - FIELD_SPACING
        lamp_only = room < self._width(lamp_only=False)
        if lamp_only != self.lamp_only:
            self.lamp_only = lamp_only
            self.updateGeometry()
            self.update()
        self.setVisible(room >= self._width(lamp_only=lamp_only))

    def _width(self, *, lamp_only: bool) -> int:
        lamp = MARGIN * 2 + LAMP_DIAMETER
        if lamp_only:
            return lamp
        return lamp + LAMP_GAP + QFontMetrics(self.font()).horizontalAdvance("0") * TEXT_DIGITS

    # -- how it looks --------------------------------------------------------------------

    def sizeHint(self) -> QSize:
        height = QFontMetrics(self.font()).height() + 4
        return QSize(self._width(lamp_only=self.lamp_only), height)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def lamp_color(self) -> QColor:
        """The lamp's colour in this window's theme."""
        colors = current_ui_colors(self)
        if self.state in (STATE_FAILED, STATE_CALL_FAILED):
            return QColor(colors.danger)
        if self.state in (STATE_BUSY, STATE_DONE, STATE_CONNECTED, STATE_IDLE):
            return QColor(colors.accent)
        return QColor(colors.muted)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: ARG002 - Qt's signature
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = current_ui_colors(self)
        lamp = self.lamp_color()
        radius = LAMP_DIAMETER / 2
        painter.setPen(lamp)
        # Filled while there is something to see; a ring when nobody is connected.
        hollow = self.state in (STATE_STOPPED, STATE_UNSUPPORTED, STATE_IDLE)
        painter.setBrush(Qt.BrushStyle.NoBrush if hollow else lamp)
        painter.drawEllipse(QPointF(MARGIN + radius, self.height() / 2), radius, radius)
        if self.lamp_only:
            return
        left = MARGIN + LAMP_DIAMETER + LAMP_GAP
        area = self.rect().adjusted(left, 0, -MARGIN, 0)
        failed = self.state in (STATE_FAILED, STATE_CALL_FAILED)
        painter.setPen(QColor(colors.danger if failed else colors.text))
        painter.setFont(self.font())
        shown = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, area.width()
        )
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(area, int(flags), shown)

    # -- what it does ----------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            show_mcp_console()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            show_mcp_console()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.build_menu().popup(event.globalPos())

    def build_menu(self) -> QMenu:
        """The quick actions, as they apply right now."""
        controller = self._controller
        status = controller.status()
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if status.running:
            menu.addAction(safe_tr("停止 MCP 服务器"), controller.stop)
        else:
            start = menu.addAction(safe_tr("启动 MCP 服务器"), controller.start)
            start.setEnabled(controller.supported and not controller.starting)
        copy = menu.addAction(safe_tr("复制连接信息"), self._copy_connection)
        copy.setEnabled(status.running)
        restrict = menu.addAction(safe_tr("仅限当前打开的文档"))
        restrict.setCheckable(True)
        restrict.setChecked(controller.restricted)
        restrict.toggled.connect(controller.set_restricted)
        menu.addSeparator()
        menu.addAction(safe_tr("打开 MCP 控制台…"), show_mcp_console)
        return menu

    def _copy_connection(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._controller.connection_text())


def _call_name(record: Any) -> str:
    """What a call is called: the command when it ran one, else the tool."""
    return str(record.command_name or record.tool_name)
