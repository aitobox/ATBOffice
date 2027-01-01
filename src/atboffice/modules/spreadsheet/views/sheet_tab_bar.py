# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Classic Excel 2003 SheetTabBar component for ATBOffice Ledger spreadsheet."""

from __future__ import annotations

import copy
import re
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygon,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QToolButton,
    QWidget,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable, package_available
from atboffice.core.read_only import edits
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import (
    WorkbookModel,
    is_valid_sheet_name,
)
from atboffice.modules.spreadsheet.views.sheet_tab_ops import SheetTabOpsMixin, is_hidden
from atboffice.ui.styles.luna_2003 import (
    GRID_SCROLLBAR_HBORDER,
    SHEET_TAB_SPLITTER_BG,
    SHEET_TAB_SPLITTER_HI,
    SHEET_TAB_SPLITTER_LO,
    ui_font,
)


class TabNavButton(QToolButton):
    """Compact 16x18 navigation arrow button matching Excel 2003 tab nav."""

    def __init__(self, kind: str, parent: SheetTabBar) -> None:
        super().__init__(parent)
        self.kind = kind  # "first", "prev", "next", "last"
        self._parent_bar = parent
        self.setFixedSize(16, 18)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoRaise(True)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        tips = {
            "first": safe_tr("第一张工作表"),
            "prev": safe_tr("上一张工作表"),
            "next": safe_tr("下一张工作表"),
            "last": safe_tr("最后一张工作表"),
        }
        self.setToolTip(tips.get(self.kind, ""))

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        rect = self.rect()
        is_hover = self.underMouse()
        is_down = self.isDown()

        # Background
        if is_down:
            painter.fillRect(rect, QColor(210, 207, 195))
            painter.setPen(QColor(120, 115, 100))
            painter.drawRect(0, 0, rect.width() - 1, rect.height() - 1)
        elif is_hover:
            painter.fillRect(rect, QColor(245, 244, 238))
            painter.setPen(QColor(160, 155, 140))
            painter.drawRect(0, 0, rect.width() - 1, rect.height() - 1)
        else:
            painter.fillRect(rect, QColor(236, 233, 216))

        # Vector glyph
        painter.setPen(Qt.PenStyle.NoPen)
        arrow_color = QColor(0, 0, 0) if self.isEnabled() else QColor(128, 128, 128)
        painter.setBrush(QBrush(arrow_color))

        cy = rect.height() // 2
        cx = rect.width() // 2

        if self.kind == "first":
            # Bar at left + left arrow
            painter.fillRect(cx - 5, cy - 4, 2, 8, arrow_color)
            poly = QPolygon(
                [
                    QPoint(cx - 2, cy),
                    QPoint(cx + 4, cy - 4),
                    QPoint(cx + 4, cy + 4),
                ]
            )
            painter.drawPolygon(poly)
        elif self.kind == "prev":
            # Left arrow
            poly = QPolygon(
                [
                    QPoint(cx - 3, cy),
                    QPoint(cx + 3, cy - 4),
                    QPoint(cx + 3, cy + 4),
                ]
            )
            painter.drawPolygon(poly)
        elif self.kind == "next":
            # Right arrow
            poly = QPolygon(
                [
                    QPoint(cx + 3, cy),
                    QPoint(cx - 3, cy - 4),
                    QPoint(cx - 3, cy + 4),
                ]
            )
            painter.drawPolygon(poly)
        elif self.kind == "last":
            # Right arrow + bar at right
            poly = QPolygon(
                [
                    QPoint(cx + 2, cy),
                    QPoint(cx - 4, cy - 4),
                    QPoint(cx - 4, cy + 4),
                ]
            )
            painter.drawPolygon(poly)
            painter.fillRect(cx + 4, cy - 4, 2, 8, arrow_color)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Right-click on nav buttons displays full sheets list menu."""
        wb = self._parent_bar.workbook
        if not wb or not wb.sheets:
            return

        menu = QMenu(self)
        for idx, sheet in enumerate(wb.sheets):
            act = menu.addAction(sheet.name)
            act.setCheckable(True)
            act.setChecked(idx == wb.active_sheet_index)
            act.triggered.connect(
                lambda checked=False, target_idx=idx: self._parent_bar.set_active_index(target_idx)
            )
        menu.exec(event.globalPos())


class RenameInlineEditor(QLineEdit):
    """Inline QLineEdit editor for renaming worksheet tab in place."""

    def __init__(self, tab_bar: SheetTabBar, index: int, parent: QWidget) -> None:
        super().__init__(parent)
        self._tab_bar = tab_bar
        self._index = index
        self._finished = False

        self.setStyleSheet(
            "QLineEdit { font-size: 11px; padding: 0px 2px; "
            "border: 1px solid #000000; background: #FFFFFF; color: #000000; }"
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish(commit=True)
            event.accept()
        elif event.key() == Qt.Key.Key_Escape:
            self._finish(commit=False)
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event: QEvent) -> None:
        super().focusOutEvent(event)
        if not self._finished:
            self._finish(commit=True)

    def _finish(self, commit: bool) -> None:
        if self._finished:
            return
        self._finished = True
        if commit:
            self._tab_bar.commit_rename(self.text())
        else:
            self._tab_bar.cancel_rename()


class TabStripWidget(QWidget):
    """Custom-painted horizontal tab strip managing sheet tabs and interactions."""

    def __init__(self, tab_bar: SheetTabBar) -> None:
        super().__init__(tab_bar)
        self._tab_bar = tab_bar
        self._scroll_offset: int = 0
        self._tab_rects: list[QRect] = []
        self._hover_index: int = -1
        # Tab drag (issue 602): source index, press point, and the insertion position.
        self._drag_src: int = -1
        self._press_x: int = 0
        self._drop_pos: int = -1

        self.setMouseTracking(True)
        self.setFixedHeight(18)

    @property
    def scroll_offset(self) -> int:
        return self._scroll_offset

    @scroll_offset.setter
    def scroll_offset(self, val: int) -> None:
        self._scroll_offset = max(0, val)
        self.update()

    def ensure_tab_visible(self, index: int) -> None:
        """Scroll tab strip so tab at index is fully visible in viewport."""
        if 0 <= index < len(self._tab_rects):
            rect = self._tab_rects[index]
            # Convert to absolute strip coordinates (un-offset)
            abs_left = rect.left() + self._scroll_offset
            abs_right = rect.right() + self._scroll_offset
            vw = self.width()

            if abs_left < self._scroll_offset:
                self._scroll_offset = max(0, abs_left - 4)
            elif abs_right > self._scroll_offset + vw:
                self._scroll_offset = max(0, abs_right - vw + 4)
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta != 0:
            total_w = sum(r.width() for r in self._tab_rects)
            max_scroll = max(0, total_w - self.width() + 40)
            step = 30 if delta < 0 else -30
            self._scroll_offset = max(0, min(max_scroll, self._scroll_offset + step))
            self.update()
            event.accept()

    def drop_position_at(self, x: int) -> int:
        """Insertion position (0..n) for a tab dropped at strip x."""
        pos = 0
        for idx, rect in enumerate(self._tab_rects):
            if rect.isEmpty():
                continue
            if x >= rect.center().x():
                pos = idx + 1
        return pos

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.pos()
        if self._drag_src >= 0 and event.buttons() & Qt.MouseButton.LeftButton:
            if (
                self._drop_pos >= 0
                or abs(pos.x() - self._press_x) >= QApplication.startDragDistance()
            ):
                self._drop_pos = self.drop_position_at(pos.x())
                self.update()
            return
        new_hover = -1
        for idx, rect in enumerate(self._tab_rects):
            if rect.contains(pos):
                new_hover = idx
                break
        if new_hover != self._hover_index:
            self._hover_index = new_hover
            self.update()

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        self._hover_index = -1
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.pos()
        clicked_idx = -1
        for idx, rect in enumerate(self._tab_rects):
            if rect.contains(pos):
                clicked_idx = idx
                break

        if clicked_idx != -1:
            if event.button() == Qt.MouseButton.LeftButton:
                self._tab_bar.click_tab(clicked_idx, event.modifiers())
                self._drag_src = -1 if self._tab_bar.is_read_only() else clicked_idx
                self._press_x = event.pos().x()
                self._drop_pos = -1
            elif event.button() == Qt.MouseButton.RightButton:
                if clicked_idx != self._tab_bar.active_index:
                    self._tab_bar.set_active_index(clicked_idx)
                self._tab_bar._show_tab_context_menu(clicked_idx, event.globalPos())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        src, drop = self._drag_src, self._drop_pos
        self._drag_src, self._drop_pos = -1, -1
        if src >= 0 and drop >= 0 and event.button() == Qt.MouseButton.LeftButton:
            copy = bool(
                event.modifiers()
                & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
            )
            self._tab_bar.finish_tab_drag(src, drop, copy=copy)
        self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.pos()
            for idx, rect in enumerate(self._tab_rects):
                if rect.contains(pos):
                    self._tab_bar.start_rename(idx)
                    break

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        wb = self._tab_bar.workbook
        if not wb or not wb.sheets:
            return

        font = ui_font(8.5)
        painter.setFont(font)
        fm = QFontMetrics(font)

        w = self.width()
        h = self.height()

        # Background bar + top hairline matching grid/scrollbar seam
        painter.fillRect(0, 0, w, h, QColor(236, 233, 216))
        painter.setPen(QColor(GRID_SCROLLBAR_HBORDER))
        painter.drawLine(0, 0, w - 1, 0)

        # Calculate rects
        cur_x = 4 - self._scroll_offset
        self._tab_rects = []
        tab_widths = []
        for s in wb.sheets:
            tw = 0 if is_hidden(s) else max(56, fm.horizontalAdvance(s.name) + 20)
            tab_widths.append(tw)

        for tw in tab_widths:
            if tw == 0:  # a hidden sheet has no tab (issue 602)
                self._tab_rects.append(QRect())
                continue
            self._tab_rects.append(QRect(cur_x, 0, tw, h - 2))
            cur_x += tw - 3

        active_idx = self._tab_bar.active_index

        # Pass 1: Draw inactive tabs
        for idx, rect in enumerate(self._tab_rects):
            if idx == active_idx or rect.isEmpty():
                continue
            self._draw_tab(painter, idx, rect, is_active=False)

        # Pass 2: Draw active tab on top
        if 0 <= active_idx < len(self._tab_rects) and not self._tab_rects[active_idx].isEmpty():
            active_rect = self._tab_rects[active_idx]
            self._draw_tab(painter, active_idx, active_rect, is_active=True)

        # Drop marker while a tab is dragged
        if self._drop_pos >= 0:
            visible = [r for r in self._tab_rects if not r.isEmpty()]
            after = [
                r for i, r in enumerate(self._tab_rects) if i >= self._drop_pos and not r.isEmpty()
            ]
            x = after[0].left() if after else (visible[-1].right() if visible else 4)
            painter.setBrush(QBrush(QColor(0, 0, 0)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygon([QPoint(x - 4, 0), QPoint(x + 4, 0), QPoint(x, 5)]))

        # Subtle 6px right splitter matching .vibeoffice .tabsplit
        if w > 12:
            painter.fillRect(w - 6, 1, 6, h - 1, QColor(SHEET_TAB_SPLITTER_BG))
            painter.setPen(QColor(SHEET_TAB_SPLITTER_HI))
            painter.drawLine(w - 6, 1, w - 6, h - 1)
            painter.setPen(QColor(SHEET_TAB_SPLITTER_LO))
            painter.drawLine(w - 1, 1, w - 1, h - 1)

    def _draw_tab(self, painter: QPainter, index: int, rect: QRect, is_active: bool) -> None:
        wb = self._tab_bar.workbook
        if not wb or index >= len(wb.sheets):
            return

        sheet = wb.sheets[index]
        name = sheet.name
        is_hover = index == self._hover_index and not is_active
        tab_color = self._tab_bar.tab_color(index)
        default_sel = {wb.active_sheet_index}
        is_selected = index in getattr(self._tab_bar, "_selected_sheet_indices", default_sel)

        border_color = QColor(158, 154, 145) if not is_active else QColor(127, 157, 185)
        bg_color = (
            QColor(255, 255, 255)
            if is_active
            else (
                QColor(248, 248, 244)
                if is_selected
                else (QColor(245, 244, 238) if is_hover else QColor(220, 216, 205))
            )
        )

        # Active tab sits flush with the grid top; inactive tabs sit 1px below the hairline.
        r = rect.adjusted(0, 0 if is_active else 1, 0, 0)

        # Inverted trapezoid tab polygon matching .vibeoffice (.stab clip-path)
        x1, y1, x2, y2 = r.left(), r.top(), r.right(), r.bottom()
        poly = QPolygon(
            [
                QPoint(x1, y1),
                QPoint(x2, y1),
                QPoint(x2 - 4, y2 - 1),
                QPoint(x2 - 6, y2),
                QPoint(x1 + 6, y2),
                QPoint(x1 + 4, y2 - 1),
            ]
        )

        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1))
        painter.drawPolygon(poly)

        # Tab Color stripe if set
        if tab_color:
            painter.fillRect(x1 + 6, y2 - 2, max(0, x2 - x1 - 11), 2, tab_color)

        # If active, erase top hairline so tab seamlessly connects to the grid above
        if is_active:
            painter.setPen(QColor(255, 255, 255))
            painter.drawLine(x1 + 1, y1, x2 - 1, y1)

        # Draw sheet name text
        painter.setPen(QColor(0, 0, 0))
        font = painter.font()
        font.setBold(is_active)
        painter.setFont(font)

        text_rect = r.adjusted(4, 0, -4, -1)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter,
            name,
        )


class SheetTabBar(SheetTabOpsMixin, QWidget):
    """Excel 2003 Classic bottom SheetTabBar widget for ATBOffice Ledger.

    Provides first/prev/next/last navigation buttons, horizontal scrollable
    worksheet tabs, inline renaming, right-click context menu, and bidirectional
    synchronization with WorkbookModel.
    """

    tab_clicked = Signal(int)
    tab_rename_requested = Signal(int, str)
    sheet_insert_requested = Signal()
    sheet_delete_requested = Signal(int)
    sheet_color_requested = Signal(int, QColor)

    def __init__(
        self,
        workbook: WorkbookModel | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._workbook: WorkbookModel = workbook if workbook is not None else WorkbookModel()
        self._tab_colors: dict[SheetDataModel, QColor] = {}
        self._selected_sheet_indices: set[int] = {
            self._workbook.active_sheet_index if self._workbook.sheets else 0
        }
        self._is_renaming: bool = False
        self._read_only: bool = False
        self._rename_editor: RenameInlineEditor | None = None
        self._renaming_index: int = -1

        self.setFixedHeight(18)
        self.setMinimumWidth(200)

        # Main horizontal layout: Nav Buttons Area + Tabs Strip
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Nav Buttons container
        nav_container = QWidget(self)
        nav_layout = QHBoxLayout(nav_container)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)

        self.btn_first = TabNavButton("first", self)
        self.btn_prev = TabNavButton("prev", self)
        self.btn_next = TabNavButton("next", self)
        self.btn_last = TabNavButton("last", self)

        nav_layout.addWidget(self.btn_first)
        nav_layout.addWidget(self.btn_prev)
        nav_layout.addWidget(self.btn_next)
        nav_layout.addWidget(self.btn_last)

        self.btn_first.clicked.connect(self._on_nav_first)
        self.btn_prev.clicked.connect(self._on_nav_prev)
        self.btn_next.clicked.connect(self._on_nav_next)
        self.btn_last.clicked.connect(self._on_nav_last)

        main_layout.addWidget(nav_container)

        # 2. Tabs Strip
        self._strip = TabStripWidget(self)
        main_layout.addWidget(self._strip, 1)

        # Connect WorkbookModel lifecycle signals
        self._bind_workbook(self._workbook)

        self.retranslate_ui()

    @property
    def workbook(self) -> WorkbookModel:
        """Return the bound WorkbookModel."""
        return self._workbook

    @property
    def tab_count(self) -> int:
        """Return the number of worksheets in the workbook."""
        return len(self._workbook.sheets)

    @property
    def active_index(self) -> int:
        """Return current active worksheet index."""
        return self._workbook.active_sheet_index

    @property
    def active_sheet(self) -> SheetDataModel | None:
        """Return the active SheetDataModel."""
        return self._workbook.active_sheet if self._workbook else None

    @property
    def is_renaming(self) -> bool:
        """Return True if in inline rename editing mode."""
        return self._is_renaming

    @property
    def rename_editor(self) -> QLineEdit | None:
        """Return the active inline QLineEdit editor or None."""
        return self._rename_editor

    @property
    def selected_sheet_indices(self) -> set[int]:
        """Return set of selected (grouped) worksheet indices."""
        return set(self._selected_sheet_indices)

    def select_all_sheets(self) -> None:
        """Select and group all worksheets in the workbook."""
        self._selected_sheet_indices = set(range(len(self._workbook.sheets)))
        self._strip.update()

    def ungroup_sheets(self) -> None:
        """Ungroup worksheets, leaving only active sheet selected."""
        self._selected_sheet_indices = {self.active_index}
        self._strip.update()

    def mark_dirty(self) -> None:
        """Mark workbook model and parent window dirty."""
        if hasattr(self._workbook, "dirty"):
            self._workbook.dirty = True
        win = editor_window(self)
        if hasattr(win, "set_modified"):
            win.set_modified(True)

    def tab_text(self, index: int) -> str:
        """Return the worksheet name for tab at index."""
        if 0 <= index < len(self._workbook.sheets):
            return self._workbook.sheets[index].name
        return ""

    def tab_color(self, index: int) -> QColor | None:
        """Return custom tab color for worksheet at index if set."""
        if 0 <= index < len(self._workbook.sheets):
            sheet = self._workbook.sheets[index]
            color = (getattr(sheet, "extra", {}) or {}).get("tab_color")
            return QColor(color) if color else None
        return None

    @edits()
    def set_tab_color(self, index: int, color: QColor | None) -> None:
        """Set custom tab color for worksheet at index."""
        if 0 <= index < len(self._workbook.sheets):
            sheet = self._workbook.sheets[index]
            old = sheet.extra.get("tab_color")
            new = color.name().upper() if color is not None and color.isValid() else None

            def apply(value: str | None) -> None:
                if value:
                    sheet.extra["tab_color"] = value
                else:
                    sheet.extra.pop("tab_color", None)
                sheet.dirty = True  # saved in the sheet part (<tabColor>)
                self._strip.update()

            apply(new)
            self._record(safe_tr("工作表标签颜色"), lambda: apply(old), lambda: apply(new))
            self.mark_dirty()
            if color:
                self.sheet_color_requested.emit(index, color)

    def set_active_index(self, index: int, keep_selection: bool = False) -> None:
        """Activate worksheet by 0-based index (``keep_selection`` keeps the group)."""
        if 0 <= index < len(self._workbook.sheets):
            if self._is_renaming:
                self.cancel_rename()
            if not keep_selection and (
                index not in self._selected_sheet_indices
                or len(self._selected_sheet_indices) == len(self._workbook.sheets)
            ):
                self._selected_sheet_indices = {index}
            self._workbook.set_active_sheet_index(index)
            self._strip.ensure_tab_visible(index)
            self._strip.update()
            self.tab_clicked.emit(index)

    def set_workbook(self, workbook: WorkbookModel) -> None:
        """Rebind to a different WorkbookModel instance."""
        if self._is_renaming:
            self.cancel_rename()
        self._unbind_workbook()
        self._workbook = workbook
        self._bind_workbook(self._workbook)
        self._strip.update()

    def _bind_workbook(self, wb: WorkbookModel) -> None:
        wb.sheet_added.connect(self._on_sheet_added)
        wb.sheet_removed.connect(self._on_sheet_removed)
        wb.sheet_renamed.connect(self._on_sheet_renamed)
        wb.sheet_moved.connect(self._on_sheet_moved)
        wb.active_sheet_changed.connect(self._on_active_sheet_changed)

    def _unbind_workbook(self) -> None:
        try:
            self._workbook.sheet_added.disconnect(self._on_sheet_added)
            self._workbook.sheet_removed.disconnect(self._on_sheet_removed)
            self._workbook.sheet_renamed.disconnect(self._on_sheet_renamed)
            self._workbook.sheet_moved.disconnect(self._on_sheet_moved)
            self._workbook.active_sheet_changed.disconnect(self._on_active_sheet_changed)
        except (RuntimeError, TypeError):
            pass  # Never connected, or the sender is already deleted.

    # Navigation Button Handlers
    # Navigation buttons step over hidden sheets.
    def _on_nav_first(self) -> None:
        visible = self.visible_indices()
        if visible:
            self.set_active_index(visible[0])

    def _on_nav_prev(self) -> None:
        before = [i for i in self.visible_indices() if i < self.active_index]
        if before:
            self.set_active_index(before[-1])

    def _on_nav_next(self) -> None:
        after = [i for i in self.visible_indices() if i > self.active_index]
        if after:
            self.set_active_index(after[0])

    def _on_nav_last(self) -> None:
        visible = self.visible_indices()
        if visible:
            self.set_active_index(visible[-1])

    # Inline Renaming
    def start_rename(self, index: int) -> None:
        """Begin in-place renaming of tab at index."""
        if self.structure_locked():
            return
        if not (0 <= index < len(self._workbook.sheets)):
            return

        if self._is_renaming:
            self.cancel_rename()

        self.set_active_index(index)
        self._is_renaming = True
        self._renaming_index = index

        # Position editor exactly over tab rect
        if index < len(self._strip._tab_rects):
            tab_r = self._strip._tab_rects[index]
        else:
            tab_r = QRect(60, 0, 80, 16)

        editor_rect = tab_r.adjusted(4, 1, -4, -1)

        self._rename_editor = RenameInlineEditor(self, index, self._strip)
        self._rename_editor.setText(self._workbook.sheets[index].name)
        self._rename_editor.setGeometry(editor_rect)
        self._rename_editor.selectAll()
        self._rename_editor.show()
        self._rename_editor.setFocus()

    @edits(False)
    def commit_rename(self, new_name: str) -> bool:
        """Validate and commit a proposed new name for worksheet."""
        if not self._is_renaming or self._renaming_index == -1:
            return False

        idx = self._renaming_index
        old_name = self.tab_text(idx)

        new_name_clean = new_name.strip()
        if new_name_clean == old_name:
            self.cancel_rename()
            return True

        # Validation 1: Naming rules
        if not is_valid_sheet_name(new_name_clean):
            self.cancel_rename()
            return False

        # Validation 2: Conflict check
        try:
            self._workbook.validate_new_name(new_name_clean, current_index=idx)
            self._rename_with_refs(idx, old_name, new_name_clean)
        except ValueError:
            self.cancel_rename()
            return False

        self.cancel_rename()
        self.mark_dirty()
        self.tab_rename_requested.emit(idx, new_name_clean)
        return True

    def _rename_with_refs(self, idx: int, old_name: str, new_name: str) -> None:
        """Rename the sheet and every formula and defined name naming it, as one undo step."""
        from atboffice.modules.spreadsheet.models import structure

        def mutate(wb: Any) -> None:
            structure.rename_sheet_refs(wb, old_name, new_name)
            wb.rename_sheet(idx, new_name)

        w: Any = self.parentWidget()
        while w is not None and not hasattr(getattr(w, "grid", None), "structural_edit"):
            w = w.parentWidget()
        if w is None:
            mutate(self._workbook)
        else:
            w.grid.structural_edit("rename_sheet", mutate)

    def cancel_rename(self) -> None:
        """Cancel inline rename and destroy editor."""
        self._is_renaming = False
        self._renaming_index = -1
        if self._rename_editor is not None:
            self._rename_editor.deleteLater()
            self._rename_editor = None
        self._strip.update()

    # Context Menu & Actions
    def _record(self, label: str, undo: Any, redo: Any) -> None:
        """Record an already-made sheet change on the document's undo history."""
        w: Any = self.parentWidget()
        while w is not None and getattr(getattr(w, "grid", None), "history", None) is None:
            w = w.parentWidget()
        if w is not None:
            w.grid.history.record(label, undo, redo)

    def set_read_only(self, enabled: bool) -> None:
        """Switch between sheets, but do not add, remove, rename, move or colour them."""
        if enabled and self._is_renaming:
            self.cancel_rename()
        self._read_only = bool(enabled)

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    def structure_locked(self) -> bool:
        """Workbook structure protection: warn and return True when sheets may not change."""
        if self._read_only:
            return True  # refused without a warning
        from atboffice.modules.spreadsheet.commands.protection import workbook_is_protected

        attrs = (getattr(self._workbook, "extra", {}) or {}).get("protection") or {}
        if not workbook_is_protected(self._workbook) or attrs.get("lockStructure") not in (
            "1",
            "true",
        ):
            return False
        QMessageBox.information(
            self,
            safe_tr("工作簿受保护"),
            safe_tr("工作簿有保护，不能更改其结构。"),
        )
        return True

    def insert_sheet(
        self, name: str | None = None, index: int | None = None
    ) -> SheetDataModel | None:
        """Insert a new sheet (before the active one, like Excel), activate it, return it."""
        if self.structure_locked():
            return None
        if index is None and name is None:
            index = self.active_index
        new_sheet = self._workbook.add_sheet(name=name, index=index)
        new_idx = self._workbook.sheet_index(new_sheet)
        self.set_active_index(new_idx)
        wb = self._workbook
        self._record(
            safe_tr("插入工作表"),
            lambda: wb.remove_sheet(wb.sheet_index(new_sheet)),
            lambda: wb.add_sheet(sheet=new_sheet, index=new_idx),
        )
        self.mark_dirty()
        self.sheet_insert_requested.emit()
        return new_sheet

    def delete_sheet(self, index: int, confirm: bool = True) -> bool:
        """Delete worksheet at index. Protects against removing only sheet."""
        if self.structure_locked():
            return False
        if len(self._workbook.sheets) <= 1:
            return False
        if not (0 <= index < len(self._workbook.sheets)):
            return False
        sheet = self._workbook.sheets[index]
        if (sheet.cells or sheet.drawings) and confirm:
            answer = QMessageBox.question(
                self,
                safe_tr("删除工作表"),
                safe_tr("选定的工作表中可能存在数据。是否永久删除这些数据？"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False

        removed = self._workbook.remove_sheet(index)
        self._tab_colors.pop(removed, None)
        self._selected_sheet_indices = {self.active_index}
        wb = self._workbook
        self._record(
            safe_tr("删除工作表"),
            lambda: wb.add_sheet(sheet=removed, index=index),
            lambda: wb.remove_sheet(wb.sheet_index(removed)),
        )
        self.mark_dirty()
        self.sheet_delete_requested.emit(index)
        return True

    def duplicate_sheet(self, index: int) -> SheetDataModel | None:
        """Duplicate worksheet at index and insert copy adjacent to it."""
        if self.structure_locked():
            return None
        if not (0 <= index < len(self._workbook.sheets)):
            return None

        src = self._workbook.sheets[index]
        base_name = src.name
        copy_name = f"{base_name} (2)"
        counter = 2
        while self._workbook.get_sheet_by_name(copy_name) is not None:
            counter += 1
            copy_name = f"{base_name} ({counter})"

        # Deep copy: editing the duplicate must never change the original sheet.
        copy_sheet = copy.deepcopy(src)
        copy_sheet.name = copy_name

        return self._add_sheet_copy(copy_sheet, copy_name, index + 1)

    def copy_sheet(self, index: int, target_index: int) -> SheetDataModel | None:
        """Move or Copy > Create a copy: copy sheet ``index`` to before ``target_index``."""
        if self.structure_locked():
            return None
        if not (0 <= index < len(self._workbook.sheets)):
            return None
        src_sheet = self._workbook.sheets[index]
        base_name = re.sub(r"\s*\(\d+\)$", "", src_sheet.name)
        existing_names = {s.name for s in self._workbook.sheets}
        cand_idx = 2
        cand = f"{base_name} ({cand_idx})"
        while cand in existing_names:
            cand_idx += 1
            cand = f"{base_name} ({cand_idx})"
        dest_idx = min(target_index, len(self._workbook.sheets))
        return self._add_sheet_copy(copy.deepcopy(src_sheet), cand, dest_idx)

    def _add_sheet_copy(self, copy_sheet: SheetDataModel, name: str, index: int) -> SheetDataModel:
        """Insert an already-copied sheet, activate it and record one undo step."""
        wb = self._workbook
        new_sheet = wb.add_sheet(name=name, index=index, sheet=copy_sheet)
        self.set_active_index(index)
        self._record(
            safe_tr("复制工作表"),
            lambda: wb.remove_sheet(wb.sheet_index(new_sheet)),
            lambda: wb.add_sheet(sheet=new_sheet, index=index),
        )
        self.mark_dirty()
        return new_sheet

    @edits(False)
    def open_move_copy_dialog(self, index: int) -> bool:
        """Edit > Move or Copy Sheet for the sheet at ``index``."""
        try:
            from atboffice.modules.spreadsheet.dialogs.move_copy_sheet_dialog import (
                MoveCopySheetDialog,
            )
        except ImportError as exc:
            log_unavailable(exc)
            return False

        dlg = MoveCopySheetDialog(self._workbook, active_index=index, parent=self)
        if not dlg.exec():
            return False
        target_idx = dlg.selected_target_index
        if dlg.is_create_copy:
            return self.copy_sheet(index, target_idx) is not None
        return self.finish_tab_drag(index, target_idx)

    @edits()
    def _show_tab_context_menu(self, index: int, global_pos: QPoint) -> None:
        """Display Excel 2003 context menu for tab at index."""
        menu = QMenu(self)

        act_insert = menu.addAction(safe_tr("插入(&I)..."))
        act_delete = menu.addAction(safe_tr("删除(&D)"))
        act_rename = menu.addAction(safe_tr("重命名(&R)"))
        act_copy = menu.addAction(safe_tr("移动或复制(&M)..."))
        act_copy.setEnabled(package_available("atboffice.modules.spreadsheet.dialogs"))
        menu.addSeparator()
        act_protect = menu.addAction(safe_tr("保护工作表(&P)..."))
        reg = getattr(editor_window(self), "action_registry", None)
        act_protect.setEnabled(reg is not None and reg.has_command("protectSheet"))
        act_color = menu.addAction(safe_tr("工作表标签颜色(&T)..."))
        act_hide = menu.addAction(safe_tr("隐藏(&H)"))
        act_unhide = menu.addAction(safe_tr("取消隐藏(&U)..."))
        act_unhide.setEnabled(bool(self.hidden_sheet_names()))
        menu.addSeparator()
        act_select_all = menu.addAction(safe_tr("选定全部工作表(&S)"))

        act_ungroup = None
        if len(self._selected_sheet_indices) > 1:
            act_ungroup = menu.addAction(safe_tr("取消成组工作表(&N)"))

        if len(self._workbook.sheets) <= 1:
            act_delete.setEnabled(False)
        if len(self.visible_indices()) <= 1:
            act_hide.setEnabled(False)

        action = menu.exec(global_pos)
        if action == act_insert:
            self.insert_sheet()
        elif action == act_delete:
            self.delete_sheet(index)
        elif action == act_rename:
            self.start_rename(index)
        elif action == act_copy:
            self.open_move_copy_dialog(index)
        elif action == act_color:
            cur_color = self.tab_color(index) or QColor(255, 255, 255)
            color = QColorDialog.getColor(cur_color, self, safe_tr("选择标签颜色"))
            if color.isValid():
                self.set_tab_color(index, color)
        elif action == act_hide:
            self.hide_sheet(index)
        elif action == act_unhide:
            self.unhide_sheet()
        elif action == act_protect and reg is not None:
            if index != self.active_index:
                self.set_active_index(index)  # the command protects the active sheet
            reg.trigger_action("protectSheet")
        elif action == act_select_all:
            self.select_all_sheets()
        elif act_ungroup is not None and action == act_ungroup:
            self.ungroup_sheets()

    # Workbook Lifecycle Callbacks
    def _on_sheet_added(self, index: int, name: str) -> None:
        self._strip.update()
        self._strip.ensure_tab_visible(index)

    def _on_sheet_removed(self, index: int, name: str) -> None:
        self._strip.update()

    def _on_sheet_renamed(self, index: int, old_name: str, new_name: str) -> None:
        self._strip.update()

    def _on_sheet_moved(self, from_index: int, to_index: int) -> None:
        self._strip.update()

    def _on_active_sheet_changed(self, index: int) -> None:
        self._strip.ensure_tab_visible(index)
        self._strip.update()

    def retranslate_ui(self) -> None:
        """Retranslate all tooltips and child elements."""
        self.btn_first.retranslate_ui()
        self.btn_prev.retranslate_ui()
        self.btn_next.retranslate_ui()
        self.btn_last.retranslate_ui()
        self._strip.update()
