# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-cell editor overlay and editor controller for ATBOffice Ledger."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Final

from PySide6.QtCore import QMargins, QObject, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QKeyEvent,
    QPalette,
    QTextCursor,
)
from PySide6.QtWidgets import QFrame, QLabel, QListWidget, QPlainTextEdit, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable
from atboffice.core.read_only import edits
from atboffice.modules.spreadsheet.calc.context import EvalContext
from atboffice.modules.spreadsheet.calc.errors import ExcelError
from atboffice.modules.spreadsheet.calc.evaluator import evaluate_ast
from atboffice.modules.spreadsheet.calc.formula_checks import missing_argument_call
from atboffice.modules.spreadsheet.calc.parser import ParseError, parse, tokenize
from atboffice.modules.spreadsheet.calc.references import cell_name, quote_sheet, toggle_abs
from atboffice.modules.spreadsheet.calc.tokens import TokenType
from atboffice.modules.spreadsheet.models.selection_model import (
    SelectionModel,
    SelectionRange,
)
from atboffice.modules.spreadsheet.models.sheet_model import (
    CellData,
    SheetDataModel,
)
from atboffice.modules.spreadsheet.models.typed_input import edit_text as cell_edit_text
from atboffice.modules.spreadsheet.models.typed_input import parse_entry
from atboffice.modules.spreadsheet.views import formula_assist
from atboffice.ui.styles.luna_2003 import current_ui_colors

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.views.formula_bar import FormulaBar
    from atboffice.modules.spreadsheet.views.grid_viewport import GridViewport


class EditorMode(Enum):
    """Active editing mode."""

    READY = auto()
    ENTER = auto()
    EDIT = auto()
    POINT = auto()


@dataclass
class ReferenceHighlight:
    """Colored bounding box highlight for a cell or area reference in formula."""

    r1: int
    c1: int
    r2: int
    c2: int
    color: QColor
    sheet: str | None = None  # None: the sheet being edited


# Excel 2003 reference highlight color palette
HIGHLIGHT_PALETTE: Final[list[QColor]] = [
    QColor("#0000FF"),  # Blue
    QColor("#008000"),  # Green
    QColor("#9900CC"),  # Purple
    QColor("#800000"),  # Dark Red
    QColor("#00CC33"),  # Lime Green
    QColor("#CC6600"),  # Orange
    QColor("#CC0099"),  # Magenta
]


# Width of the frame around the in-cell editor.
_EDITOR_BORDER: Final[int] = 2


class InCellEditor(QPlainTextEdit):
    """Floating multiline editor overlaying the active grid cell.

    Keeps the QLineEdit-style API (``text``, ``setText``, ``cursorPosition``...)
    the controller and callers use. Alt+Enter starts a new line, F4 cycles the
    ``$`` signs of the reference at the caret, and while a formula is typed a
    function-name list and the current function's argument hint are shown.
    """

    commit_requested = Signal()
    commit_and_move_requested = Signal(int, int)
    array_commit_requested = Signal()  # Ctrl+Shift+Enter
    fill_commit_requested = Signal()  # Ctrl+Enter: fill the selection
    cancel_requested = Signal()
    f2_pressed = Signal()
    text_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(False)
        self.document().setDocumentMargin(1)
        self.set_colors(None, None)
        self._align = Qt.AlignmentFlag.AlignLeft
        self.textChanged.connect(lambda: self.text_changed.emit(self.text()))

        host = parent if parent is not None else self
        self.completion_list = QListWidget(host)
        self.completion_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.completion_list.itemClicked.connect(lambda _item: self.accept_completion())
        self.completion_list.hide()
        self.signature_tip = QLabel(host)
        self.signature_tip.setTextFormat(Qt.TextFormat.RichText)
        self.signature_tip.setAutoFillBackground(True)
        self.signature_tip.setBackgroundRole(QPalette.ColorRole.ToolTipBase)
        self.signature_tip.setForegroundRole(QPalette.ColorRole.ToolTipText)
        self.signature_tip.setFrameShape(QFrame.Shape.Box)
        self.signature_tip.hide()
        self.textChanged.connect(self.update_assist)
        self.cursorPositionChanged.connect(self.update_assist)
        self.hide()

    # -- QLineEdit-compatible API -------------------------------------------
    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        """Replace the text and put the caret at the end, as QLineEdit does."""
        self.setPlainText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)

    def cursorPosition(self) -> int:  # noqa: N802
        return self.textCursor().position()

    def setCursorPosition(self, pos: int) -> None:  # noqa: N802
        cur = self.textCursor()
        cur.setPosition(max(0, min(pos, len(self.text()))))
        self.setTextCursor(cur)

    def hasSelectedText(self) -> bool:  # noqa: N802
        return self.textCursor().hasSelection()

    def selectedText(self) -> str:  # noqa: N802
        return self.textCursor().selectedText().replace("\u2029", "\n")

    def selectionStart(self) -> int:  # noqa: N802
        cur = self.textCursor()
        return cur.selectionStart() if cur.hasSelection() else -1

    def insert(self, text: str) -> None:
        self.insertPlainText(text)

    def alignment(self) -> Qt.AlignmentFlag:
        return self._align

    def setAlignment(self, align: Qt.AlignmentFlag) -> None:  # noqa: N802
        self._align = align
        opt = self.document().defaultTextOption()
        opt.setAlignment(align)
        self.document().setDefaultTextOption(opt)

    def set_colors(self, fill: str | None, text: str | None) -> None:
        """The cell's colours; those of the window where it has neither."""
        c = current_ui_colors(self)
        style = f"border: 2px solid {c.accent}; background: {c.base}; padding: 0px;"
        if fill or text:
            # As the grid paints a cell: black on white where nothing else is given.
            paper = QColor(fill or Qt.GlobalColor.white).name()
            ink = QColor(text or Qt.GlobalColor.black).name()
            style = (
                f"border: 2px solid {c.accent}; background: {paper}; color: {ink}; padding: 0px;"
            )
        self.setStyleSheet(f"QPlainTextEdit {{ {style} }}")

    def place_text(self, top: int) -> None:
        """Start the first line ``top`` pixels below the upper edge of the editor.

        A plain text editor has no vertical alignment of its own, only margins around
        its viewport.
        """
        above = _EDITOR_BORDER + round(self.document().documentMargin())
        margins = QMargins(0, max(0, top - above), 0, 0)
        if margins != self.viewportMargins():
            self.setViewportMargins(margins)

    def line_count(self) -> int:
        return self.text().count("\n") + 1

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self.hide_assist()
        super().hideEvent(event)

    # -- formula assist -------------------------------------------------------
    def hide_assist(self) -> None:
        self.completion_list.hide()
        self.signature_tip.hide()

    def update_assist(self) -> None:
        """Refresh the function list and argument hint for the caret position."""
        if not self.isVisible():
            self.hide_assist()
            return
        text, pos = self.text(), self.cursorPosition()
        prefix = formula_assist.completion_prefix(text, pos)
        names = formula_assist.completions(prefix) if prefix else []
        if names and not (len(names) == 1 and names[0] == prefix.upper()):
            self.completion_list.clear()
            self.completion_list.addItems(names)
            self.completion_list.setCurrentRow(0)
            row_h = max(16, self.completion_list.sizeHintForRow(0))
            self.completion_list.setGeometry(
                self.x(), self.y() + self.height(), 180, row_h * min(8, len(names)) + 4
            )
            self.completion_list.show()
            self.completion_list.raise_()
        else:
            self.completion_list.hide()
        ctx = formula_assist.call_context(text, pos)
        if ctx is not None and not self.completion_list.isVisible():
            self.signature_tip.setText(formula_assist.signature_html(*ctx))
            self.signature_tip.adjustSize()
            self.signature_tip.move(self.x(), self.y() + self.height() + 1)
            self.signature_tip.show()
            self.signature_tip.raise_()
        else:
            self.signature_tip.hide()

    def accept_completion(self) -> bool:
        """Replace the typed prefix with the chosen function name and ``(``."""
        item = self.completion_list.currentItem()
        if not self.completion_list.isVisible() or item is None:
            return False
        text, pos = self.text(), self.cursorPosition()
        prefix = formula_assist.completion_prefix(text, pos) or ""
        name = item.text() + "("
        cur = self.textCursor()
        cur.setPosition(pos - len(prefix))
        cur.setPosition(pos, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(name)
        self.setTextCursor(cur)
        self.completion_list.hide()
        self.update_assist()
        return True

    def toggle_absolute(self) -> bool:
        """F4: cycle A1 -> $A$1 -> A$1 -> $A1 for the reference at the caret."""
        cur = self.textCursor()
        start, end = cur.selectionStart(), cur.selectionEnd()
        res = toggle_abs(self.text(), start, end)
        if res is None:
            return False
        self.setText(res["text"])
        sel = self.textCursor()
        sel.setPosition(res["start"])
        sel.setPosition(res["caret"], QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(sel)
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        modifiers = event.modifiers()
        popup = self.completion_list.isVisible()

        if popup and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            row = self.completion_list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
            self.completion_list.setCurrentRow(max(0, min(row, self.completion_list.count() - 1)))
            event.accept()
            return
        if popup and key == Qt.Key.Key_Tab and not modifiers & Qt.KeyboardModifier.ShiftModifier:
            self.accept_completion()
            event.accept()
            return
        if popup and key == Qt.Key.Key_Escape:
            self.completion_list.hide()
            event.accept()
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if modifiers & Qt.KeyboardModifier.AltModifier:
                self.insertPlainText("\n")  # Alt+Enter: line break inside the cell
                event.accept()
                return
            if (
                modifiers & Qt.KeyboardModifier.ControlModifier
                and modifiers & Qt.KeyboardModifier.ShiftModifier
            ):
                self.array_commit_requested.emit()
                event.accept()
                return
            if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                self.fill_commit_requested.emit()
                event.accept()
                return
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self.commit_and_move_requested.emit(-1, 0)
            else:
                self.commit_and_move_requested.emit(1, 0)
            event.accept()
            return

        if key == Qt.Key.Key_Tab:
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self.commit_and_move_requested.emit(0, -1)
            else:
                self.commit_and_move_requested.emit(0, 1)
            event.accept()
            return

        if key == Qt.Key.Key_Backtab:
            self.commit_and_move_requested.emit(0, -1)
            event.accept()
            return

        ctrl = modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        if ctrl and key in (Qt.Key.Key_Semicolon, Qt.Key.Key_Colon):
            from atboffice.modules.spreadsheet.views.grid_navigation import (
                now_entry_text,
                today_entry_text,
            )

            is_time = key == Qt.Key.Key_Colon or modifiers & Qt.KeyboardModifier.ShiftModifier
            self.insertPlainText(now_entry_text() if is_time else today_entry_text())
            event.accept()
            return

        if key == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return

        if key == Qt.Key.Key_F2:
            self.f2_pressed.emit()
            event.accept()
            return

        if key == Qt.Key.Key_F4 and self.text().startswith("="):
            self.toggle_absolute()
            event.accept()
            return

        super().keyPressEvent(event)


class EditorController(QObject):
    """Coordinates in-cell editing, formula bar two-way binding, and formula pointing."""

    mode_changed = Signal(str)
    highlights_changed = Signal(list)
    cell_committed = Signal(int, int, object)

    def __init__(
        self,
        viewport: GridViewport,
        model: SheetDataModel,
        selection: SelectionModel,
        formula_bar: FormulaBar | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.viewport = viewport
        self.model = model
        self.selection = selection
        self.formula_bar = formula_bar

        self.mode: EditorMode = EditorMode.READY
        self.active_row: int = 0
        self.active_col: int = 0
        self.original_text: str = ""
        self._syncing: bool = False
        self._point_start: int = 0
        self._point_len: int = 0
        self.highlights: list[ReferenceHighlight] = []
        # Another sheet shown while a formula on self.model is edited (issue 599, L24).
        self.pointing_sheet: SheetDataModel | None = None
        # The other sheets grouped on the tab bar (typing goes to all of them).
        self.group_provider: Callable[[], list[Any]] | None = None
        self.edit_in_cell: bool = True
        self._read_only: bool = False

        # Create the in-cell editor widget inside the viewport's drawing area
        self.in_cell_editor = InCellEditor(self.viewport.viewport())
        self.in_cell_editor.text_changed.connect(self._on_in_cell_text_changed)
        self.in_cell_editor.commit_requested.connect(self.commit)
        self.in_cell_editor.array_commit_requested.connect(self.commit_array)
        self.in_cell_editor.fill_commit_requested.connect(self.commit_fill)
        self.in_cell_editor.commit_and_move_requested.connect(self.commit_and_move)
        self.in_cell_editor.cancel_requested.connect(self.cancel)
        self.in_cell_editor.f2_pressed.connect(self.toggle_mode)

        # Connect formula bar if provided
        if self.formula_bar is not None:
            self.formula_bar.text_changed.connect(self._on_formula_bar_text_changed)
            self.formula_bar.commit_requested.connect(self.commit)
            self.formula_bar.cancel_requested.connect(self.cancel)
            self.formula_bar.fx_requested.connect(self._on_fx_clicked)

        # Listen to selection changes to update NameBox and formula text when idle
        self.selection.active_cell_changed.connect(self._on_selection_changed)
        self.selection.selection_changed.connect(self._on_selection_range_changed)
        self.viewport.cell_double_clicked.connect(self._on_cell_double_clicked)

        self._update_name_box()
        self._update_formula_bar_from_model()

    def set_model_and_selection(self, model: SheetDataModel, selection: SelectionModel) -> None:
        """Switch active SheetDataModel and SelectionModel."""
        if self.is_active:
            self.cancel()

        try:
            self.selection.active_cell_changed.disconnect(self._on_selection_changed)
            self.selection.selection_changed.disconnect(self._on_selection_range_changed)
        except (RuntimeError, TypeError):
            pass  # Never connected, or the sender is already deleted.

        self.model = model
        self.selection = selection

        self.selection.active_cell_changed.connect(self._on_selection_changed)
        self.selection.selection_changed.connect(self._on_selection_range_changed)

        self._update_name_box()
        self._update_formula_bar_from_model()

    def set_read_only(self, enabled: bool) -> None:
        """Refuse, without a word, to start editing a cell. An entry in progress is dropped."""
        if enabled and self.is_active:
            self.cancel()
        self._read_only = bool(enabled)

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    @property
    def is_active(self) -> bool:
        """Return True if currently in any active editing mode."""
        return self.mode != EditorMode.READY

    def begin_edit(
        self,
        r: int,
        c: int,
        mode: EditorMode = EditorMode.EDIT,
        initial_text: str | None = None,
        *,
        focus_in_cell: bool = True,
    ) -> None:
        """Activate editing on cell (r, c); inside a merged range, on its top-left cell."""
        if self._read_only:
            return
        if self.is_active:
            self.commit()
        merge = getattr(self.model, "get_merge_range", None)
        m = merge(r, c) if merge is not None else None
        if m is not None:
            r, c = m[0], m[1]
        # Every way into the editor (typing, F2, double-click, Formula Bar) is guarded.
        guard = getattr(self.viewport, "guard_cell", None)
        if guard is not None and guard(r, c):
            self._update_formula_bar_from_model()
            return

        self.active_row = r
        self.active_col = c
        # Typing into the active cell of a selection keeps the selection (Enter cycles in it).
        if self.selection.active_cell != (r, c) or not self.selection.is_selected(r, c):
            self.selection.select_cell(r, c)
        self.viewport.reveal(r, c)

        cell = self.model.get_cell(r, c)
        if cell is not None and cell.formula:
            self.original_text = "=" + cell.formula.lstrip("=")
        elif cell is not None and cell.value is not None:
            self.original_text = cell_edit_text(cell)
        else:
            self.original_text = ""

        edit_text = initial_text if initial_text is not None else self.original_text

        self._syncing = True
        self.in_cell_editor.setText(edit_text)
        if self.formula_bar is not None:
            self.formula_bar.set_text(edit_text)
            self.formula_bar.set_editing_state(True)
        self._syncing = False

        self._style_in_cell_editor(cell)
        # Active before positioning: reposition_editor() is a no-op otherwise.
        self.mode = mode
        self.reposition_editor()
        # Options > Edit "Edit directly in cell" off: F2 / double-click edit in the
        # formula bar (typing still starts in the cell).
        if self.edit_in_cell or mode != EditorMode.EDIT or self.formula_bar is None:
            self.in_cell_editor.show()
            if focus_in_cell:
                self.in_cell_editor.setFocus()
        else:
            self.in_cell_editor.hide()
            self.formula_bar.formula_input.setFocus()
        self.in_cell_editor.setCursorPosition(len(edit_text))

        self.mode = mode
        if self._is_formula(edit_text) and self._operand_at():
            self.mode = EditorMode.POINT

        self.mode_changed.emit(self.mode.name.lower())
        self.update_highlights(edit_text)

    def _style_in_cell_editor(self, cell: CellData | None) -> None:
        """Apply cell font and alignment styles to in-cell editor."""
        source = cell if cell is not None else CellData()  # An empty cell's default font.
        font = QFont(source.font_family, source.font_size)
        if cell is not None:
            font.setBold(cell.bold)
            font.setItalic(cell.italic)
            font.setUnderline(cell.underline)
        # Unzoomed cell font; reposition_editor() applies the view zoom.
        self._editor_base_font = QFont(font)
        self.in_cell_editor.setFont(font)

        align = Qt.AlignmentFlag.AlignLeft
        if cell is not None:
            eff_h = cell.get_effective_align_h()
            if eff_h == "center":
                align = Qt.AlignmentFlag.AlignCenter
            elif eff_h == "right":
                align = Qt.AlignmentFlag.AlignRight
            elif eff_h == "justify":
                align = Qt.AlignmentFlag.AlignJustify
            else:
                align = Qt.AlignmentFlag.AlignLeft
        self.in_cell_editor.setAlignment(align)
        self.in_cell_editor.set_colors(*self._cell_colors(source))

    def _cell_colors(self, cell: CellData) -> tuple[str | None, str | None]:
        """Fill and text colour the grid shows, those of rules and table styles included."""
        r, c = self.active_row, self.active_col
        overlay = getattr(self.viewport, "_cell_format_overlay", None)
        shown = overlay(r, c, self.model.get_cell(r, c)) if overlay is not None else None
        fill = (shown.bg_color if shown else None) or cell.bg_color
        text = (shown.fg_color if shown else None) or cell.fg_color
        if not fill and text and QColor(text).lightness() > 170:
            return None, None  # made for a pattern or gradient, unreadable on plain paper
        return fill, text

    def reposition_editor(self) -> None:
        """Position and size in-cell editor over active cell in viewport coordinates.

        The cell rect comes from the grid (which accounts for frozen panes) and
        is mapped to widget pixels at the current zoom; the editor font scales
        with the zoom like the painted cell text (ledger/js/editor.js).
        """
        if not self.is_active:
            return
        if self.pointing_sheet is not None:
            self.in_cell_editor.hide()  # its cell is on the sheet being edited
            return

        vp = self.viewport
        zoom = float(getattr(vp, "zoom", 1.0) or 1.0)
        base = getattr(self, "_editor_base_font", None)
        if base is not None:
            font = QFont(base)
            if base.pointSizeF() > 0:
                font.setPointSizeF(max(1.0, base.pointSizeF() * zoom))
            if font != self.in_cell_editor.font():
                self.in_cell_editor.setFont(font)

        rect = vp.device_cell_rect(self.active_row, self.active_col)

        # Grow horizontally to fit text without clipping
        fm = QFontMetrics(self.in_cell_editor.font())
        lines = self.in_cell_editor.text().split("\n")
        text_w = max(fm.horizontalAdvance(line) for line in lines) + 16
        vw = vp.viewport().width()
        w = max(rect.width(), min(vw - rect.x() - 2, text_w))
        # Alt+Enter lines make the editor grow downwards while typing.
        h = max(rect.height(), round(20 * zoom), len(lines) * fm.lineSpacing() + 8)

        self.in_cell_editor.setGeometry(rect.x(), rect.y(), w, h)
        top = self._text_top(rect, fm, lines, zoom)
        if len(lines) > 1:
            # Room for every line inside the border, or the editor scrolls the first away.
            top = min(top, h - len(lines) * fm.lineSpacing() - 2 * _EDITOR_BORDER)
        self.in_cell_editor.place_text(top)

    def _text_top(self, rect: QRect, fm: QFontMetrics, lines: list[str], zoom: float) -> int:
        """Where the first line starts below the cell's top edge, as the grid paints it.

        The grid lays the text out unzoomed and scales it, which differs by a pixel or two
        from a zoomed font; so the baselines are matched.
        """
        cell = self.model.get_cell(self.active_row, self.active_col) or CellData()
        base = QFontMetricsF(self._editor_base_font)
        place = self.viewport.cell_rect(self.active_row, self.active_col)
        room = place.height()  # ``rect`` is rounded to whole pixels
        height = base.height() + (len(lines) - 1) * base.lineSpacing()
        if cell.wrap_text:
            # The editor does not wrap; its first line stays where the grid has it.
            box = QRectF(0, 0, max(1.0, place.width() - 6.0), 100_000)
            flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
            height = max(height, base.boundingRect(box, flags, "\n".join(lines)).height())
        align = cell.get_effective_align_v()
        if align == "top":
            top = max(0.0, min(2.0, room - height))
        elif align == "bottom" and room > 26:
            top = room - height
        else:
            top = (room - height) / 2
        # Half a pixel goes down, as Qt centres painted text.
        baseline = (place.y() + top + base.ascent()) * zoom - rect.y()
        return math.floor(baseline + 0.5) - fm.ascent()

    def commit_and_move(self, dr: int, dc: int) -> None:
        """Commit current entry and move like Enter/Tab, cycling inside a selection."""
        ok = self.commit()
        if ok and (dr != 0 or dc != 0):
            advance = getattr(self.viewport, "advance_entry", None)
            if advance is not None:
                advance(dr, dc)
                return
            target_r = max(0, min(self.viewport.geometry_mapper.max_rows - 1, self.active_row + dr))
            target_c = max(0, min(self.viewport.geometry_mapper.max_cols - 1, self.active_col + dc))
            self.selection.select_cell(target_r, target_c)
            self.viewport.reveal(target_r, target_c)
            self.viewport.cell_selected.emit(target_r, target_c)
            self.viewport.viewport().update()

    def commit_fill(self) -> bool:
        """Ctrl+Enter: enter the entry in every selected cell; the selection stays."""
        r, c = self.active_row, self.active_col
        rng = self.selection.ranges[-1] if len(self.selection.ranges) == 1 else None
        undoable = getattr(self.viewport, "undoable_edit", None)
        if rng is None or not rng.contains(r, c) or undoable is None:
            return self.commit()
        from atboffice.modules.spreadsheet.calc.references import translate

        if self.viewport.guard_pivot_table([(rng.min_r, rng.min_c, rng.max_r, rng.max_c)]):
            return False
        with undoable("edit", scope=[rng]):
            if not self._commit():
                return False
            src = self.model.get_cell(r, c)
            for rr in range(rng.min_r, rng.max_r + 1):
                for cc in range(rng.min_c, rng.max_c + 1):
                    if (rr, cc) == (r, c):
                        continue
                    if src is None:
                        self.model.cells.pop((rr, cc), None)
                        continue
                    cell = src.clone()
                    if cell.formula:
                        cell.formula = translate(cell.formula, rr - r, cc - c)
                    self.model.set_cell(rr, cc, cell)
            self.viewport._recalculate_after(
                (rr, cc)
                for rr in range(rng.min_r, rng.max_r + 1)
                for cc in range(rng.min_c, rng.max_c + 1)
            )
        self.viewport.viewport().update()
        return True

    def commit_array(self) -> bool:
        """Ctrl+Shift+Enter: enter the formula as an array formula over the selection.

        The selection becomes the array range: the result fills it (excess values are
        dropped, missing ones show #N/A), like a legacy Excel array formula.
        """
        text = self.in_cell_editor.text().strip()
        if not text.startswith("="):
            return self.commit()
        r, c = self.active_row, self.active_col
        rng = self.selection.ranges[-1] if self.selection.ranges else None
        if rng is not None and rng.contains(r, c):
            rect = (rng.min_r, rng.min_c, rng.max_r, rng.max_c)
        else:
            rect = (r, c, r, c)
        guard = getattr(self.viewport, "guard_pivot_table", None)
        if guard is not None and guard([rect]):
            return False
        arrays = self.model.extra.setdefault("_array_formulas", {})
        anchor = (rect[0], rect[1])
        if anchor != (r, c):
            self.active_row, self.active_col = anchor
        arrays[anchor] = rect
        self._array_entry = True
        try:
            return self.commit()
        finally:
            self._array_entry = False

    def commit(self) -> bool:
        """Commit current edit text into the model (one undo step).

        With sheets grouped on the tab bar the entry goes to the same cell of every
        grouped sheet too, still as one undo step (issue 602, L32).
        """
        if not self.is_active:
            return True
        group = self.group_provider() if self.group_provider is not None else []
        history = getattr(self.viewport, "history", None)
        if group and history is not None and self.pointing_sheet is None:
            r, c = self.active_row, self.active_col
            with history.macro(safe_tr("编辑")):
                ok = self._commit_active()
                if ok:
                    self._copy_to_group(r, c, group, history)
            return ok
        return self._commit_active()

    def _copy_to_group(self, r: int, c: int, group: list[Any], history: Any) -> None:
        src = self.model.get_cell(r, c)
        before = {id(sh): (sh, sh.get_cell(r, c)) for sh in group}

        def put(cells: dict[int, Any]) -> None:
            for sh, cell in cells.values():
                if cell is None:
                    sh.cells.pop((r, c), None)
                else:
                    sh.set_cell(r, c, cell.clone())
                sh.dirty = True

        after = {id(sh): (sh, src) for sh in group}
        wb = getattr(self.viewport, "workbook", None)

        def put_and_calculate(cells: dict[int, Any]) -> None:
            put(cells)
            if wb is not None and hasattr(wb, "recalculate_cells"):
                for sh, _cell in cells.values():
                    wb.recalculate_cells(sh.name, [(r, c)])

        put_and_calculate(after)
        history.record(
            safe_tr("编辑"),
            lambda: put_and_calculate(before),
            lambda: put_and_calculate(after),
        )

    def _place_cursor_in_empty_call(self, text: str) -> None:
        """Focus the editor with the cursor inside the first empty ``()``."""
        ed = self.in_cell_editor
        pos = text.find("()")
        if pos >= 0:
            ed.setCursorPosition(pos + 1)
        ed.setFocus()

    def _commit_active(self) -> bool:
        undoable = getattr(self.viewport, "undoable_edit", None)
        if undoable is None:
            return self._commit()
        r, c = self.active_row, self.active_col
        rect = (r, c, r, c)
        if getattr(self, "_array_entry", False):
            rect = getattr(self.model, "extra", {}).get("_array_formulas", {}).get((r, c), rect)
        with undoable("edit", scope=[SelectionRange(*rect)]):
            return self._commit()

    def _commit(self) -> bool:
        raw_text = self.in_cell_editor.text()
        text = raw_text.strip()
        r, c = self.active_row, self.active_col
        if not getattr(self, "_array_entry", False):
            arrays = getattr(self.model, "extra", {}).get("_array_formulas")
            if arrays:
                arrays.pop((r, c), None)  # a normal Enter replaces a legacy array formula

        entry_format: str | None = None
        if text.startswith("="):
            # Formula entry: check the syntax here; the workbook recalculation evaluates it.
            formula_body = text[1:].strip()
            val = None
            try:
                ast = parse(formula_body)
            except ParseError:
                from PySide6.QtWidgets import QMessageBox

                QMessageBox.warning(
                    self.viewport,
                    safe_tr("公式错误"),
                    safe_tr("您键入的公式有错误。"),
                )
                self.in_cell_editor.setFocus()
                return False
            if missing_argument_call(ast) is not None:
                # As Excel: "=SUM()" is refused and the person keeps editing (issue #778).
                from PySide6.QtWidgets import QMessageBox

                QMessageBox.warning(
                    self.viewport,
                    safe_tr("公式错误"),
                    safe_tr("您为此函数输入的参数太少。"),
                )
                self._place_cursor_in_empty_call(raw_text)
                return False
            wb = getattr(self.viewport, "workbook", None)
            # Evaluate here only when nothing else will (no workbook) or a validation
            # rule needs the result; otherwise the recalculation below evaluates it once.
            needs_value = self.model.get_validation_at(r, c) is not None or bool(
                getattr(wb, "manual_calc", False)  # manual mode: only this cell is calculated
            )
            if wb is None or not hasattr(wb, "recalculate_cells") or needs_value:
                val = self._evaluate_standalone(ast, wb)
            # The cell is written only after data validation accepts the entry.
        else:
            # Literal value: %, currency, thousands, dates, times, fractions (issue 598)
            parsed_val, entry_format = parse_entry(raw_text)
            if isinstance(parsed_val, str) and not raw_text.startswith("'"):
                parsed_val = raw_text  # keep intentional whitespace on text

        # Validate candidate value against active data validation rule
        candidate_val = val if text.startswith("=") else parsed_val
        from atboffice.modules.spreadsheet.models.validation import (
            AlertStyle,
            validate_cell_value,
        )

        is_valid, dv = validate_cell_value(
            self.model, r, c, candidate_val, getattr(self.viewport, "workbook", None)
        )
        if not is_valid and dv is not None and dv.show_error_alert:
            from PySide6.QtWidgets import QMessageBox

            try:
                from atboffice.modules.spreadsheet.dialogs.data_validation_dialog import (
                    ValidationAlertDialog,
                )
            except ImportError as exc:
                # Nobody can be asked: take each alert's default button, which refuses the
                # value for Stop and Warning and accepts it for Information.
                log_unavailable(exc)
                res = int(QMessageBox.StandardButton.Ok)
            else:
                dlg = ValidationAlertDialog(
                    parent=self.viewport,
                    style=dv.error_style,
                    title=dv.error_title or safe_tr("输入值无效"),
                    message=dv.error_message or safe_tr("您输入的值不在所允许的有效性范围内。"),
                )
                res = dlg.exec()
            if dv.error_style == AlertStyle.STOP.value:
                self.in_cell_editor.selectAll()
                self.in_cell_editor.setFocus()
                return False
            elif dv.error_style == AlertStyle.WARNING.value:
                if res != QMessageBox.StandardButton.Yes:
                    self.in_cell_editor.selectAll()
                    self.in_cell_editor.setFocus()
                    return False
            elif dv.error_style == AlertStyle.INFORMATION.value:
                if res != QMessageBox.StandardButton.Ok:
                    self.in_cell_editor.selectAll()
                    self.in_cell_editor.setFocus()
                    return False

        if text.startswith("="):
            cell = self.model.get_cell(r, c)
            if cell is None:
                cell = self.model.new_cell(r, c)
                cell.value, cell.formula = val, formula_body
                self.model.set_cell(r, c, cell)
            else:
                cell.formula = formula_body
                cell.cached_value = None  # the file's cached result belongs to the old formula
                cell.spill_origin = None
                if val is not None:
                    cell.value = val
        else:
            cell = self.model.get_cell(r, c)
            if cell is None:
                cell = self.model.new_cell(r, c)
                cell.value = parsed_val
                cell.quote_prefix = raw_text.startswith("'")
                self.model.set_cell(r, c, cell)
                if entry_format and cell.format_code == "General":
                    cell.format_code = entry_format
            else:
                if entry_format and cell.format_code == "General":
                    cell.format_code = entry_format
                # If cell has rich_runs and user commits unchanged text, preserve rich_runs
                if cell.rich_runs is not None:
                    runs_text = "".join(r.text for r in cell.rich_runs)
                    if (
                        raw_text != runs_text
                        and raw_text != cell_edit_text(cell)
                        and raw_text != self.original_text
                    ):
                        cell.rich_runs = None
                cell.value = parsed_val
                cell.quote_prefix = raw_text.startswith("'")
                cell.formula = None
                cell.cached_value = None
                cell.spill_origin = None  # typed over a spill: blocks it (#SPILL!)

        if "\n" in raw_text or cell.wrap_text:
            fit = getattr(self.viewport, "autofit_rows", None)
            if fit is not None:
                fit([r], only_auto=True)

        wb = getattr(self.viewport, "workbook", None)
        if wb is not None and hasattr(wb, "recalculate_cells"):
            try:
                wb.recalculate_cells(self.model.name, [(r, c)])
            except Exception:
                logging.getLogger(__name__).exception("Workbook recalculate failed after commit")
        if hasattr(self.viewport, "mark_dirty"):
            self.viewport.mark_dirty()

        self._end_edit()
        self.cell_committed.emit(r, c, raw_text)
        self.viewport.viewport().update()
        return True

    def _evaluate_standalone(self, ast: Any, wb: Any) -> Any:
        """Evaluate a formula for a sheet that has no workbook to recalculate it."""
        sh_name = self.model.name if hasattr(self.model, "name") else "Sheet1"

        def _cell_getter(s: str, r_idx: int, c_idx: int) -> Any:
            if not s or s.lower() == sh_name.lower():
                return self.model.get_cell_value(r_idx, c_idx)
            if wb is not None and hasattr(wb, "get_sheet_by_name"):
                target_sh = wb.get_sheet_by_name(s)
                if target_sh is not None:
                    return target_sh.get_cell_value(r_idx, c_idx)
            return None

        try:
            val = evaluate_ast(
                ast, EvalContext(workbook=wb, current_sheet=sh_name, cell_getter=_cell_getter)
            )
        except Exception:
            logging.getLogger(__name__).exception("Formula evaluation failed")
            return "#VALUE!"
        return str(val) if isinstance(val, ExcelError) else val

    def cancel(self) -> None:
        """Cancel current edit and revert to original value."""
        if not self.is_active:
            return
        self._end_edit()
        self.viewport.viewport().update()

    def cancel_editing(self) -> None:
        """Alias for cancel() to unify cancel editing protocol across controllers."""
        self.cancel()

    def edits_formula(self) -> bool:
        """True while a formula is being typed (it may point at other sheets)."""
        return self.is_active and self.in_cell_editor.text().lstrip().startswith("=")

    def show_sheet_while_editing(self, sheet: SheetDataModel) -> None:
        """Keep editing self.model's formula while ``sheet`` is shown for pointing."""
        self.pointing_sheet = None if sheet is self.model else sheet
        if self.pointing_sheet is not None:
            self.in_cell_editor.hide()
            if self.formula_bar is not None:
                self.formula_bar.formula_input.setFocus()
        else:
            self.in_cell_editor.show()
            self.reposition_editor()
            self.in_cell_editor.setFocus()
        self.update_highlights(self.in_cell_editor.text())

    def visible_highlights(self, sheet: Any) -> list[ReferenceHighlight]:
        """Reference highlights that belong on ``sheet``."""
        home = (getattr(self.model, "name", "") or "").lower()
        name = (getattr(sheet, "name", "") or "").lower()
        return [h for h in self.highlights if (h.sheet or home).lower() == name]

    def _end_edit(self) -> None:
        """Reset editor state back to READY."""
        foreign = self.pointing_sheet
        self.pointing_sheet = None
        self.in_cell_editor.hide()
        self.mode = EditorMode.READY
        self.highlights.clear()
        self.highlights_changed.emit(self.highlights)
        self.mode_changed.emit("ready")

        if self.formula_bar is not None:
            self.formula_bar.set_editing_state(False)
            self._update_formula_bar_from_model()

        if foreign is not None:
            # Enter or Esc on another sheet returns to the sheet that was edited.
            wb = getattr(self.viewport, "workbook", None)
            idx = wb.sheet_index(self.model) if wb is not None else -1
            if idx >= 0:
                wb.set_active_sheet_index(idx)
        self.viewport.setFocus()

    def toggle_mode(self) -> None:
        """Toggle between EDIT and ENTER mode on F2."""
        if self.mode == EditorMode.EDIT:
            self.mode = EditorMode.ENTER
        elif self.mode in (EditorMode.ENTER, EditorMode.POINT):
            self.mode = EditorMode.EDIT
        self.mode_changed.emit(self.mode.name.lower())

    def point_at(self, r1: int, c1: int, r2: int, c2: int) -> None:
        """Insert or replace cell/range reference while in Point mode."""
        if not self.is_active:
            return

        ref_str = (
            cell_name(r1, c1)
            if r1 == r2 and c1 == c2
            else f"{cell_name(r1, c1)}:{cell_name(r2, c2)}"
        )
        if self.pointing_sheet is not None:
            ref_str = f"{quote_sheet(self.pointing_sheet.name)}!{ref_str}"

        curr_text = self.in_cell_editor.text()
        pos = self.in_cell_editor.cursorPosition()

        if self.mode == EditorMode.POINT and self._point_len > 0:
            # Replace previous pointed reference
            start = self._point_start
            new_text = curr_text[:start] + ref_str + curr_text[start + self._point_len :]
            self._point_len = len(ref_str)
            new_pos = start + len(ref_str)
        else:
            # Insert at caret
            start = pos
            new_text = curr_text[:start] + ref_str + curr_text[start:]
            self._point_start = start
            self._point_len = len(ref_str)
            new_pos = start + len(ref_str)
            self.mode = EditorMode.POINT
            self.mode_changed.emit("point")

        self._sync_text(new_text, new_pos)
        self.update_highlights(new_text)

    def _sync_text(self, text: str, cursor_pos: int | None = None) -> None:
        """Update both in-cell and formula bar editors synchronously."""
        self._syncing = True
        self.in_cell_editor.setText(text)
        if cursor_pos is not None:
            self.in_cell_editor.setCursorPosition(cursor_pos)
        if self.formula_bar is not None:
            self.formula_bar.set_text(text)
            if cursor_pos is not None:
                self.formula_bar.formula_input.setCursorPosition(cursor_pos)
        self._syncing = False
        self.reposition_editor()

    def update_highlights(self, formula_text: str) -> None:
        """Tokenize formula text and generate colored bounding boxes for references."""
        self.highlights.clear()
        if not formula_text.startswith("="):
            self.highlights_changed.emit(self.highlights)
            self.viewport.viewport().update()
            return

        formula_body = formula_text[1:]
        try:
            tokens = tokenize(formula_body)
        except Exception:
            self.highlights_changed.emit(self.highlights)
            self.viewport.viewport().update()
            return

        color_idx = 0
        seen_ranges: dict[tuple[int, int, int, int, str], QColor] = {}

        for tok in tokens:
            if tok.t == TokenType.REF:
                if tok.kind == "cell":
                    r1, c1, r2, c2 = tok.r, tok.c, tok.r, tok.c
                elif tok.kind == "area":
                    r1 = min(getattr(tok, "r1", 0), getattr(tok, "r2", 0))
                    c1 = min(getattr(tok, "c1", 0), getattr(tok, "c2", 0))
                    r2 = max(getattr(tok, "r1", 0), getattr(tok, "r2", 0))
                    c2 = max(getattr(tok, "c1", 0), getattr(tok, "c2", 0))
                else:
                    continue

                key = (r1, c1, r2, c2, (getattr(tok, "sheet", None) or "").lower())
                if key not in seen_ranges:
                    color = HIGHLIGHT_PALETTE[color_idx % len(HIGHLIGHT_PALETTE)]
                    color_idx += 1
                    seen_ranges[key] = color

                self.highlights.append(
                    ReferenceHighlight(
                        r1=r1,
                        c1=c1,
                        r2=r2,
                        c2=c2,
                        color=seen_ranges[key],
                        sheet=getattr(tok, "sheet", None),
                    )
                )

        self.highlights_changed.emit(self.highlights)
        self.viewport.viewport().update()

    def _is_formula(self, text: str) -> bool:
        return text.startswith("=")

    def _operand_at(self) -> bool:
        """Check if cursor is after an operator, comma, or open parenthesis."""
        text = self.in_cell_editor.text()
        pos = self.in_cell_editor.cursorPosition()
        if not text.startswith("="):
            return False
        before = text[:pos]
        return bool(re.search(r"[=\+\-\*\/\^&,;\(\<\>:]\s*$", before) or before.strip() == "=")

    def _on_in_cell_text_changed(self, text: str) -> None:
        if self._syncing:
            return
        self._point_len = 0  # Typing clears current pointed reference span
        if self.formula_bar is not None:
            self._syncing = True
            self.formula_bar.set_text(text)
            self._syncing = False

        if self._is_formula(text) and self._operand_at():
            if self.mode != EditorMode.POINT:
                self.mode = EditorMode.POINT
                self.mode_changed.emit("point")
        elif self.mode == EditorMode.POINT:
            self.mode = EditorMode.EDIT
            self.mode_changed.emit("edit")

        self.reposition_editor()
        self.update_highlights(text)

    def _on_formula_bar_text_changed(self, text: str) -> None:
        if self._syncing:
            return
        if not self.is_active:
            r, c = self.selection.active_cell
            refuse = getattr(self.viewport, "refuse_typing", None)
            if refuse is not None and refuse([(r, c, r, c)]):
                self._update_formula_bar_from_model()
                return
            self.begin_edit(r, c, mode=EditorMode.EDIT, initial_text=text, focus_in_cell=False)
            return

        self._point_len = 0
        self._syncing = True
        self.in_cell_editor.setText(text)
        self._syncing = False

        if self._is_formula(text) and self._operand_at():
            if self.mode != EditorMode.POINT:
                self.mode = EditorMode.POINT
                self.mode_changed.emit("point")
        elif self.mode == EditorMode.POINT:
            self.mode = EditorMode.EDIT
            self.mode_changed.emit("edit")

        self.reposition_editor()
        self.update_highlights(text)

    def _on_cell_double_clicked(self, r: int, c: int) -> None:
        self.begin_edit(r, c, mode=EditorMode.EDIT)

    @edits()
    def insert_text(self, text: str) -> None:
        """Insert text into the active editor at current cursor position or begin edit."""
        if not self.is_active:
            r, c = self.selection.active_cell
            prefix = "" if text.startswith("=") else "="
            self.begin_edit(r, c, initial_text=prefix + text)
            return
        cur_text = self.in_cell_editor.text()
        pos = self.in_cell_editor.cursorPosition()
        new_text = cur_text[:pos] + text + cur_text[pos:]
        self._sync_text(new_text, pos + len(text))

    @edits()
    def _on_fx_clicked(self) -> None:
        try:
            from atboffice.modules.spreadsheet.dialogs.function_wizard import (
                launch_function_wizard,
            )
        except ImportError as exc:
            log_unavailable(exc)
            return

        r, c = self.selection.active_cell
        parent_widget = self.viewport.window() if self.viewport else None
        default_fn = None
        if self.is_active:
            cur_text = self.in_cell_editor.text()
            m = re.search(r"([A-Z][A-Z0-9\.]*)\($", cur_text, re.IGNORECASE)
            if m:
                default_fn = m.group(1).upper()

        launch_function_wizard(
            parent=parent_widget,
            workbook=getattr(self.model, "workbook", None),
            sheet=self.model,
            active_r=r,
            active_c=c,
            editor_controller=self,
            default_fn=default_fn,
        )

    def _on_selection_changed(self, r: int, c: int) -> None:
        if not self.is_active:
            self._update_name_box()
            self._update_formula_bar_from_model()

    def _on_selection_range_changed(self) -> None:
        if not self.is_active:
            self._update_name_box()

    def _update_name_box(self) -> None:
        if self.formula_bar is None:
            return
        pr = self.selection.primary_range
        if pr.min_r == pr.max_r and pr.min_c == pr.max_c:
            self.formula_bar.set_address(cell_name(pr.min_r, pr.min_c))
        elif getattr(self.viewport, "_drag_mode", None) is not None and (
            getattr(self.viewport._drag_mode, "name", "") == "CELL"
        ):
            # "3R x 2C" only while the range is dragged out (L42).
            dr = pr.max_r - pr.min_r + 1
            dc = pr.max_c - pr.min_c + 1
            self.formula_bar.set_address(f"{dr}R x {dc}C")
        else:
            self.formula_bar.set_address(cell_name(*self.selection.active_cell))

    def _update_formula_bar_from_model(self) -> None:
        if self.formula_bar is None:
            return
        r, c = self.selection.active_cell
        cell = self.model.get_cell(r, c)
        hidden = getattr(self.viewport, "formula_hidden", None)
        if hidden is not None and hidden(r, c):
            self.formula_bar.set_cell_text("")  # protected sheet hides the content
        elif cell is not None and cell.formula:
            self.formula_bar.set_cell_text("=" + cell.formula.lstrip("="))
        elif cell is not None and cell.value is not None:
            self.formula_bar.set_cell_text(cell_edit_text(cell))
        else:
            self.formula_bar.set_cell_text("")
