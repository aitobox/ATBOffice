# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's slide canvas and a strip of slide thumbnails inside a host application.

Built from the canvas itself: ``views/workspace.py`` brings the task panes along, which a
host leaves out of its build.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QKeyEvent, QPixmap, QTextDocument
from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem, QSplitter, QWidget

from atboffice.core.search import SearchMatch, SearchOptions
from atboffice.core.undo import UndoService
from atboffice.embed.base import Alignment, EmbedConfig, OfficeEmbedWidget
from atboffice.embed.writer_embed import _release_fonts
from atboffice.model.crypto import DecryptedSource, PasswordProvider
from atboffice.model.formats import ReadResult
from atboffice.modules.presentation.commands.history import DeckRecorder, snapshot_presentation
from atboffice.modules.presentation.io.adapters import read_presentation, write_presentation
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import TextBody, TextRun
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.tools.text_search import PresentationSearchAdapter
from atboffice.modules.presentation.tools.text_targets import ParagraphRef
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

logger = logging.getLogger(__name__)

_ALIGNMENTS = {
    "ctr": "center",
    "center": "center",
    "r": "right",
    "right": "right",
    "just": "justify",
    "justify": "justify",
    "dist": "justify",
}
_ALIGN_CODES = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}
_RUN_FIELDS = {"font_family": "font", "font_size": "size"}
#: What may move the caret of a text being edited; the text item itself does not tell.
_CARET_EVENTS = frozenset(
    {
        QEvent.Type.KeyPress,
        QEvent.Type.InputMethod,
        QEvent.Type.GraphicsSceneMousePress,
        QEvent.Type.GraphicsSceneMouseRelease,
        QEvent.Type.GraphicsSceneMouseDoubleClick,
    }
)


class _SlideRail(QListWidget):
    """Numbered thumbnails of every slide, drawn one at a time while the window is idle."""

    THUMB_WIDTH = 144

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._deck: Presentation | None = None
        self._waiting: list[int] = []
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._draw_next)
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSpacing(4)

    def set_deck(self, deck: Presentation) -> None:
        """List the slides of ``deck``; their pictures follow."""
        self._deck = deck
        height = max(1, round(self.THUMB_WIDTH * deck.h / max(1.0, deck.w)))
        self.setIconSize(QSize(self.THUMB_WIDTH, height))
        blank = QPixmap(self.iconSize())
        blank.fill(QColor(Qt.GlobalColor.white))
        self.blockSignals(True)
        self.clear()
        for number in range(1, len(deck.slides) + 1):
            self.addItem(QListWidgetItem(QIcon(blank), str(number)))
        self.blockSignals(False)
        self._waiting = list(range(len(deck.slides)))
        self._timer.start(0)

    def redraw(self, index: int) -> None:
        """Slide ``index`` changed: draw its thumbnail again, before the others."""
        if 0 <= index < self.count():
            self._waiting = [index, *(i for i in self._waiting if i != index)]
            self._timer.start(0)

    def stop(self) -> None:
        self._waiting = []
        self._timer.stop()

    def _draw_next(self) -> None:
        if not self._waiting or self._deck is None:
            self._timer.stop()
            return
        index = self._waiting.pop(0)
        item = self.item(index)
        if item is None or index >= len(self._deck.slides):
            return
        ratio = self.devicePixelRatioF()
        size = self.iconSize() * ratio
        # A copy: drawing a slide writes the styles its text inherits into it.
        slide = copy.deepcopy(self._deck.slides[index])
        image = render_slide_high_fidelity(slide, self._deck, size.width(), size.height())
        image.setDevicePixelRatio(ratio)
        item.setIcon(QIcon(QPixmap.fromImage(image)))


class PresentationEmbedWidget(OfficeEmbedWidget):
    """Shows and edits one presentation."""

    KIND = "presentation"

    def __init__(self, config: EmbedConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(config, parent)
        self._deck = Presentation.create_new()
        self._index = 0
        self._history = UndoService(self)
        self._recorder = DeckRecorder(self._restore)
        self._pending: str | None = None  # kind of an edit that is not recorded yet
        self._record_timer = QTimer(self)
        self._record_timer.setSingleShot(True)
        self._record_timer.timeout.connect(self._record)
        # The open text editor whose signals are connected, and its document.
        self._followed: tuple[ShapeTextEditorItem, QTextDocument] | None = None

        self._rail = _SlideRail(self)
        # "Click to add title" only helps people who can.
        self._scene = SlideScene(
            self._deck.slides[0],
            self._deck,
            show_placeholder_prompts=not self.is_read_only(),
        )
        self._view = SlideCanvasView(self._scene)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self._rail)
        splitter.addWidget(self._view)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(1, False)
        splitter.setSizes([_SlideRail.THUMB_WIDTH + 56, 800])
        self._layout.addWidget(splitter)
        self._view.set_read_only(self.is_read_only())

        self._rail.currentRowChanged.connect(self.go_to_slide)
        self._view.zoom_changed.connect(self.zoom_changed)
        self._scene.contentEdited.connect(lambda: self._note_edit("canvas"))
        self._scene.nudged.connect(lambda: self._note_edit("nudge"))
        self._scene.selectionChangedCustom.connect(self._note_selection)
        self._scene.cellSelectionChanged.connect(self._note_selection)
        self._scene.focusItemChanged.connect(self._follow_text_editor)
        self._scene.installEventFilter(self)
        self.setFocusProxy(self._view)
        self._handle_shortcuts_of(self._view)
        self._connect_history()

    def undo_service(self) -> UndoService:
        return self._history

    # -- file ------------------------------------------------------------------------------

    def _read(
        self, source: DecryptedSource, password: str | None, provider: PasswordProvider | None
    ) -> ReadResult:
        return read_presentation(source.path, source=source.data)

    def _replace_model(self, model: Any) -> None:
        # Should showing ``model`` fail, the text typed so far is still in the deck.
        self._scene.finish_active_text_editing(commit=True)
        self._record()
        super()._replace_model(model)

    def _show(self, model: Any) -> None:
        self._scene.finish_active_text_editing(commit=False)
        previous, self._deck = self._deck, model
        self._show_deck(0)
        if previous is not model:
            _release_fonts(previous, previous.props)
        fonts = model.props.get("_embedded_fonts")
        if fonts is not None:
            fonts.when_ready(lambda: self._on_fonts_ready(fonts))
        self._pending = None
        self._record_timer.stop()
        self._recorder.reset(None if self.is_read_only() else model)

    def _current_model(self) -> Any:
        return self._deck if self._model is not None else None  # undo replaces the deck

    def _show_deck(self, index: int) -> None:
        self._scene.presentation = self._deck
        self._scene.set_slide_size(self._deck.w, self._deck.h)
        self._rail.set_deck(self._deck)
        self._show_slide(max(0, min(index, len(self._deck.slides) - 1)))
        if self._view.is_auto_fit:
            self._view.zoom_fit()

    def _on_fonts_ready(self, fonts: Any) -> None:
        """Draw the deck again once large fonts it brought along are unpacked (#976)."""
        if self._cleaned or self._deck.props.get("_embedded_fonts") is not fonts:
            return
        if self._scene.has_active_text_editing():
            QTimer.singleShot(1000, self, lambda: self._on_fonts_ready(fonts))
            return
        self._show_deck(self._index)

    def _write(self, target: Path) -> None:
        write_presentation(self._deck, target)

    def _finish_input(self) -> None:
        if self._scene.has_active_text_editing():
            self._scene.sync_active_text_editing()
            self._note_edit("canvas")
            editor = self._view._active_text_editor()
            if editor is not None:
                editor.document().setModified(False)  # the deck has it all now
        self._record()

    def _has_pending_input(self) -> bool:
        # Hosts ask often: this must not record an undo step or touch the deck.
        if self._pending is not None:
            return True
        editor = self._view._active_text_editor()
        return editor is not None and editor.document().isModified()

    def _release(self) -> None:
        self._scene.removeEventFilter(self)
        self._scene.finish_active_text_editing(commit=False)
        self._follow_text_editor()
        self._view.set_read_only(True)
        self._record_timer.stop()
        self._rail.stop()
        _release_fonts(self._deck, self._deck.props)

    # -- slides ----------------------------------------------------------------------------

    def go_to_slide(self, index: int) -> None:
        """Show slide ``index``, counted from 0."""
        if index == self._index or not 0 <= index < len(self._deck.slides):
            return
        self._scene.finish_active_text_editing(commit=True)
        self._record()
        self._show_slide(index)
        self._settle()

    def _show_slide(self, index: int) -> None:
        self._index = index
        slides = self._deck.slides
        self._scene.load_slide(slides[index] if slides else Slide(id="empty"))
        self._rail.blockSignals(True)
        self._rail.setCurrentRow(index if slides else -1)
        self._rail.blockSignals(False)
        self._emit_place()
        self._note_selection()

    def _place(self) -> str:
        count = len(self._deck.slides)
        return f"{self._index + 1 if count else 0} / {count}"

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._scene:
            if event.type() in _CARET_EVENTS and self._scene.has_active_text_editing():
                self._note_selection()
            return False
        if (
            watched is self._view
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and not self._scene.has_active_text_editing()
        ):
            keys = Qt.Key
            step = {keys.Key_PageDown: 1, keys.Key_PageUp: -1}.get(keys(event.key()), 0)
            if not step and (self.is_read_only() or not self._scene.selectedItems()):
                step = {keys.Key_Down: 1, keys.Key_Up: -1}.get(keys(event.key()), 0)
            if step and event.modifiers() in (
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.KeypadModifier,
            ):
                self.go_to_slide(self._index + step)
                return True
        return super().eventFilter(watched, event)

    # -- undo ------------------------------------------------------------------------------

    def _note_edit(self, kind: str) -> None:
        """The canvas changed the deck; record it once the current event is over."""
        if self.is_read_only() or self._recorder.restoring:
            return
        self._pending = kind if self._pending in (None, kind) else "canvas"
        self._record_timer.start(0)
        self._note_selection()

    def _record(self) -> None:
        kind, self._pending = self._pending, None
        self._record_timer.stop()
        if kind is None or self.is_read_only() or self._path is None:
            return
        if self._recorder.record(self._history, self._deck, kind=kind):
            self._rail.redraw(self._index)

    def _settle(self) -> None:
        """Styles that showing a slide wrote into the deck are no edit of the person's."""
        if not self.is_read_only():
            self._recorder.baseline = snapshot_presentation(self._deck)

    def _restore(self, state: Any) -> Any:
        self._deck = snapshot_presentation(state)
        self._show_deck(self._index)
        return self._deck

    def _replay(self, redo: bool) -> None:
        editor = self._view._active_text_editor()
        if editor is not None:
            document = editor.document()
            if document.isRedoAvailable() if redo else document.isUndoAvailable():
                document.redo() if redo else document.undo()
                return
            self._scene.finish_active_text_editing(commit=True)
        self._record()
        if redo:
            self._history.redo()
        else:
            self._history.undo()

    def undo(self) -> None:
        if not self._locked():
            self._replay(redo=False)

    def redo(self) -> None:
        if not self._locked():
            self._replay(redo=True)

    def can_undo(self) -> bool:
        if self.is_read_only():
            return False
        editor = self._view._active_text_editor()
        typed = editor is not None and editor.document().isUndoAvailable()
        return typed or self._pending is not None or super().can_undo()

    def can_redo(self) -> bool:
        if self.is_read_only():
            return False
        editor = self._view._active_text_editor()
        undone = editor is not None and editor.document().isRedoAvailable()
        return undone or super().can_redo()

    # -- text being edited in a shape ------------------------------------------------------

    def _follow_text_editor(self, *_args: Any) -> None:
        """Listen to the text editor that is open now, and to no other."""
        editor = self._view._active_text_editor()
        if self._followed is not None:
            if self._followed[0] is editor:
                return
            for source, signals in self._text_signals(*self._followed):
                if shiboken6.isValid(source):
                    for signal in signals:
                        try:
                            getattr(source, signal).disconnect(self._note_selection)
                        except (RuntimeError, TypeError):
                            logger.debug("%s was not connected", signal, exc_info=True)
        self._followed = None if editor is None else (editor, editor.document())
        if self._followed is not None:
            for source, signals in self._text_signals(*self._followed):
                for signal in signals:
                    getattr(source, signal).connect(self._note_selection)
        self._note_selection()

    @staticmethod
    def _text_signals(
        editor: ShapeTextEditorItem, document: QTextDocument
    ) -> tuple[tuple[QObject, tuple[str, ...]], ...]:
        """What tells that the text or its formatting changed."""
        return (
            (editor, ("formatChanged",)),
            (document, ("contentsChanged", "undoAvailable", "redoAvailable")),
        )

    def _emit_format(self) -> None:
        self._follow_text_editor()  # one that lost the focus before it closed says nothing
        super()._emit_format()

    # -- viewing ---------------------------------------------------------------------------

    def set_zoom(self, factor: float) -> None:
        self._view.set_zoom(float(factor))

    def zoom_in(self) -> None:
        self._view.zoom_in()

    def zoom_out(self) -> None:
        self._view.zoom_out()

    def reset_zoom(self) -> None:
        """Fit the slide into the window, as it opens."""
        self._view.zoom_fit()

    def _matches(self, options: SearchOptions) -> list[SearchMatch]:
        self._scene.sync_active_text_editing()
        found = PresentationSearchAdapter(self._deck).find_all(options)
        return [match for match in found if match.target_id[1][0] != "notes"]

    def _focus_match(self, match: SearchMatch) -> None:
        ref: ParagraphRef = match.extra["ref"]
        self.go_to_slide(ref.slide_idx)
        self._scene.finish_active_text_editing(commit=True)
        self._scene.clearSelection()
        for shape in self._deck.slides[ref.slide_idx].shapes:
            item = self._scene.get_shape_item(shape.id)
            if item is not None and _holds(shape, ref.owner[1]):
                item.setSelected(True)
                if ref.owner[0] == "cell" and shape.id == ref.owner[1] and shape.tbl:
                    item.table_sel = table_ops.span_of(shape.tbl, ref.owner[2], ref.owner[3])
                    item.update()
                self._view.ensureVisible(item)
                return

    def clear_find(self) -> None:
        if self._find_at is not None:
            self._scene.clearSelection()
        super().clear_find()

    def copy_selection(self) -> None:
        self._view.copy()

    # -- editing ---------------------------------------------------------------------------

    def _cut(self) -> None:
        self._view.cut()

    def _paste(self) -> None:
        self._view.paste()

    def _bodies(self) -> Iterator[TextBody]:
        """The text of the selected shapes, or of the picked cells of a table."""
        for item in self._scene.selected_shape_items():
            shape = item.model
            if shape.tbl:
                table_ops.normalize(shape.tbl)
                rows, cols = table_ops.dims(shape.tbl)
                rect = item.table_sel or (0, 0, rows - 1, cols - 1)
                for r, c in table_ops._origins(
                    shape.tbl, table_ops.expand_to_merges(shape.tbl, rect)
                ):
                    yield table_ops.ensure_tx(table_ops.cell(shape.tbl, r, c))
            elif shape.text is not None:
                yield shape.text

    def _format(self) -> dict[str, Any]:
        editor = self._view._active_text_editor()
        if editor is not None:
            cursor = editor.textCursor()
            chars, side = cursor.charFormat(), cursor.blockFormat().alignment()
            families = chars.fontFamilies() or []
            return {
                "bold": chars.fontWeight() >= QFont.Weight.Bold,
                "italic": chars.fontItalic(),
                "underline": chars.fontUnderline(),
                "font_family": families[0] if families else chars.font().family(),
                "font_size": float(editor.current_font_size()),
                "alignment": "center"
                if side & Qt.AlignmentFlag.AlignHCenter
                else "right"
                if side & Qt.AlignmentFlag.AlignRight
                else "justify"
                if side & Qt.AlignmentFlag.AlignJustify
                else "left",
            }
        body = next(self._bodies(), None) if self._scene.selected_shape_items() else None
        para = body.paragraphs[0] if body is not None and body.paragraphs else None
        run = para.runs[0] if para is not None and para.runs else TextRun()
        side = str(para.props.get("algn", "l")) if para is not None else "l"
        return {
            "bold": bool(run.bold),
            "italic": bool(run.italic),
            "underline": bool(run.underline),
            "font_family": run.font or "",
            "font_size": float(run.size or 0.0),
            "alignment": _ALIGNMENTS.get(side, "left"),
        }

    def _set_run_format(self, name: str, value: Any) -> None:
        editor = self._view._active_text_editor()
        if editor is not None:
            getattr(editor, f"set_{name}")(value)
            return
        field = _RUN_FIELDS.get(name, name)
        for body in self._bodies():
            for para in body.paragraphs:
                for run in para.runs:
                    setattr(run, field, value)
                    if field == "bold":
                        run.bold_off = not value
        self._text_changed()

    def _set_alignment(self, alignment: Alignment) -> None:
        code = _ALIGN_CODES[alignment]
        editor = self._view._active_text_editor()
        if editor is not None:
            editor.set_alignment(code)
            return
        for body in self._bodies():
            for para in body.paragraphs:
                para.props["algn"] = code
        self._text_changed()

    def _text_changed(self) -> None:
        for item in self._scene.selected_shape_items():
            item.update()
        self._scene.contentEdited.emit()
        self._record()


def _holds(shape: Any, shape_id: str) -> bool:
    """Whether ``shape`` is, or groups, the shape ``shape_id``."""
    return shape.id == shape_id or any(_holds(kid, shape_id) for kid in shape.kids or [])
