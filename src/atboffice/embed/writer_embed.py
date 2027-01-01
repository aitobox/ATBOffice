# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's document view inside a host application."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QWidget

from atboffice.core.search import SearchMatch, SearchOptions, WriterSearchAdapter
from atboffice.core.undo import UndoService
from atboffice.embed.base import Alignment, EmbedConfig, OfficeEmbedWidget
from atboffice.embed.probe import MARKDOWN_ZIP_ID
from atboffice.model.crypto import DecryptedSource, PasswordProvider
from atboffice.model.formats import ReadOptions, ReadResult, get_format_registry
from atboffice.modules.writer.io.adapters import read_document, write_document
from atboffice.modules.writer.models.document import ilen
from atboffice.modules.writer.models.styles import (
    resolve_p_props_readonly,
    resolve_r_props_readonly,
)
from atboffice.modules.writer.view import WriterView
from atboffice.utils.embedded_fonts import release_pending_fonts

_ALIGNMENTS = {"center": "center", "right": "right", "both": "justify", "distribute": "justify"}


class WriterEmbedWidget(OfficeEmbedWidget):
    """Shows and edits one word-processing document."""

    KIND = "writer"

    def __init__(self, config: EmbedConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(config, parent)
        self._view = WriterView(parent=self)
        self._layout.addWidget(self._view)
        for ruler in (self._view.h_ruler, self._view.v_ruler, self._view.tab_selector):
            ruler.setVisible(self.config.show_rulers)
        self._view.set_review_toolbar_visible(False)
        canvas = self._view.canvas_view
        canvas.set_spellcheck_disabled(self.config.disable_spellcheck)
        self._view.set_read_only(self.is_read_only())
        canvas.zoom_changed.connect(self.zoom_changed)
        canvas.verticalScrollBar().valueChanged.connect(self._emit_place)
        canvas.controller.document_modified.connect(self._emit_place)
        canvas.controller.caret_changed.connect(self._note_selection)
        canvas.controller.selection_changed.connect(self._note_selection)
        self.setFocusProxy(canvas)
        self._handle_shortcuts_of(canvas)
        self._search = WriterSearchAdapter(canvas.doc, canvas.controller, self._view)
        self._connect_history()

    def undo_service(self) -> UndoService:
        history: UndoService = self._view.canvas_view.history
        return history

    # -- file ------------------------------------------------------------------------------

    def _read(
        self, source: DecryptedSource, password: str | None, provider: PasswordProvider | None
    ) -> ReadResult:
        if source.path.suffix.lower() == ".zip":
            # Quire reads a Markdown bundle only when asked for it by name.
            adapter = get_format_registry().get(MARKDOWN_ZIP_ID)
            assert adapter is not None
            return adapter.read(source.path, ReadOptions(path=source.path))
        return read_document(source.path, source=source.data)

    def _show(self, model: Any) -> None:
        canvas = self._view.canvas_view
        canvas.set_document(model)
        canvas.verticalScrollBar().setValue(0)

    def _write(self, target: Path) -> None:
        write_document(self._view.canvas_view.doc, target)

    def _finish_input(self) -> None:
        self._view.canvas_view._commit_ime_if_composing()

    def _release(self) -> None:
        canvas = self._view.canvas_view
        canvas.set_read_only(True)  # no caret, so nothing starts its timer again
        canvas._stop_autoscroll()
        _release_fonts(canvas.doc, getattr(canvas.doc, "keep", None))

    # -- viewing ---------------------------------------------------------------------------

    def _place(self) -> str:
        canvas = self._view.canvas_view
        top = canvas.verticalScrollBar().value()
        # The page that fills the middle of the window is the one being read.
        middle = top + canvas.viewport().height() / 2
        shown = canvas.visible_page_indices(middle, middle) or canvas.visible_page_indices(
            top, middle
        )
        return f"Page {(shown[-1] if shown else 0) + 1} / {max(1, len(canvas.pagination.pages))}"

    def set_zoom(self, factor: float) -> None:
        self._view.canvas_view.set_zoom(float(factor))

    def zoom_in(self) -> None:
        self._view.canvas_view.zoom_in()

    def zoom_out(self) -> None:
        self._view.canvas_view.zoom_out()

    def _matches(self, options: SearchOptions) -> list[SearchMatch]:
        return [match for match in self._search.find_all(options) if match.end > match.start]

    def _focus_match(self, match: SearchMatch) -> None:
        self._search.focus_match(match)

    def clear_find(self) -> None:
        if self._find_at is not None:
            controller = self._view.canvas_view.controller
            controller.set_pos(controller.pos)
        super().clear_find()

    def copy_selection(self) -> None:
        self._view.canvas_view.copy()

    # -- editing ---------------------------------------------------------------------------

    def _cut(self) -> None:
        self._view.canvas_view.cut()

    def _paste(self) -> None:
        self._view.canvas_view.paste()

    def _format(self) -> dict[str, Any]:
        canvas = self._view.canvas_view
        controller = canvas.controller
        start = controller.pos
        if not controller.selection.is_collapsed:
            start = controller.selection.ordered_range(canvas.doc)[0]
        para = controller._paragraph_by_id(start.para_id)
        if para is None:
            return _format_of(None, "left")
        props = controller.pending_r_pr
        if props is None:
            item, before = None, 0
            for run in para.runs:
                length = ilen(run)
                # At a border, a caret belongs to the text before it, a selection to its own.
                inside = start.offset < before + length or (
                    controller.selection.is_collapsed and start.offset == before + length
                )
                if inside:
                    item = run
                    break
                before += length
            props = resolve_r_props_readonly(canvas.doc, para, item)
        jc = resolve_p_props_readonly(canvas.doc, para).jc
        return _format_of(props, _ALIGNMENTS.get(jc, "left"))

    def _set_run_format(self, name: str, value: Any) -> None:
        canvas = self._view.canvas_view
        if name == "font_family":
            canvas.set_font_family(value)
        elif name == "font_size":
            canvas.set_font_size(value)
        else:

            def apply(props: Any) -> None:
                if name == "underline":
                    props.u = "single" if value else "none"
                else:
                    letter = name[0]  # b and i, with *_off against a style that sets them
                    setattr(props, letter, value)
                    setattr(props, f"{letter}_off", not value)

            canvas.format_range(apply)

    def _set_alignment(self, alignment: Alignment) -> None:
        jc = "both" if alignment == "justify" else alignment
        self._view.canvas_view.set_paragraph_alignment(jc)


def _format_of(props: Any, alignment: str) -> dict[str, Any]:
    return {
        "bold": bool(getattr(props, "b", False)),
        "italic": bool(getattr(props, "i", False)),
        "underline": getattr(props, "u", None) not in (None, "", "none"),
        "font_family": getattr(props, "font", None) or "",
        "font_size": float(getattr(props, "sz", None) or 0.0),
        "alignment": alignment,
    }


def _release_fonts(model: Any, extras: Any) -> None:
    """Give back the fonts ``model`` brought along, wherever its reader kept them."""
    fonts = getattr(model, "embedded_fonts", None)
    if fonts is None and isinstance(extras, dict):
        fonts = extras.get("_embedded_fonts")
    if fonts is not None:
        fonts.release()
    release_pending_fonts()
