# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 high-fidelity paper canvas viewport for Quire word processing."""

from __future__ import annotations

import bisect
import copy
import logging
import math
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QGuiApplication,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QWidget,
)

from atboffice.control.commands import ERROR_INVALID_PARAMS, get_command_bus
from atboffice.control.session import ORIGIN_UI
from atboffice.core.i18n import safe_tr
from atboffice.core.i18n import safe_tr as core_safe_tr
from atboffice.core.undo import UndoService
from atboffice.modules.writer.commands.text_history import Caret, TextEditRecorder
from atboffice.modules.writer.layout.pagination import (
    Page,
    PaginationResult,
    paginate_document,
)
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    info,
    plen,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    RunProperties,
)
from atboffice.modules.writer.models.protection import edit_refusal
from atboffice.modules.writer.models.snapshot import (
    SNAPSHOT_PARTS,
    restore_document,
    snapshot_document,
)
from atboffice.modules.writer.spell import SpellEngine, is_spellcheck_disabled
from atboffice.modules.writer.views import table_handles, wrap_points
from atboffice.modules.writer.views.canvas_common import (  # noqa: F401  re-exported
    _UNDERLINE_PEN_STYLES,
    _WAVY_UNDERLINES,
    COLOR_CARET,
    COLOR_MARGIN_GUIDE,
    COLOR_PAGE_BORDER,
    COLOR_PAGE_PAPER,
    COLOR_SELECTION,
    COLOR_SHADOW_DARK,
    COLOR_SHADOW_LIGHT,
    COLOR_WORKSPACE_BG,
    WORD_HIGHLIGHT_COLORS,
    _undoable,
    _undoable_document,
)
from atboffice.modules.writer.views.canvas_editing import CanvasEditingMixin
from atboffice.modules.writer.views.canvas_input import CanvasInputMixin
from atboffice.modules.writer.views.canvas_object_selection import CanvasObjectSelectionMixin
from atboffice.modules.writer.views.canvas_paint import CanvasPaintMixin
from atboffice.modules.writer.views.canvas_paint_objects import CanvasObjectPaintMixin
from atboffice.modules.writer.views.caret_controller import (
    CaretController,
    Selection,
)
from atboffice.modules.writer.views.float_reflow import FloatReflow
from atboffice.modules.writer.views.table_caret import caret_frame
from atboffice.modules.writer.views.view_modes import ViewMode
from atboffice.utils.gc_pause import paused_gc

if TYPE_CHECKING:
    from atboffice.modules.writer.views.linked_canvases import CanvasLink

logger = logging.getLogger(__name__)


class WriterCanvasView(
    CanvasObjectPaintMixin,
    CanvasPaintMixin,
    CanvasObjectSelectionMixin,
    CanvasInputMixin,
    CanvasEditingMixin,
    QAbstractScrollArea,
):
    """Word 2003 styled physical paper canvas viewport."""

    zoom_changed = Signal(float)
    resized = Signal()  # viewport size changed (fit-to-width/page zoom follows it)
    caret_moved = Signal(int, int)  # para_id, offset
    view_mode_changed = Signal(object)
    header_footer_requested = Signal(str)  # "hdr" / "ftr"
    float_selected = Signal(object)  # PictureItem / ShapeItem / None
    table_tool_changed = Signal(object)  # "draw" / "erase" / None
    document_replaced = Signal(object)  # the new Document (open / new / template)
    equation_edit_requested = Signal(object)  # OfficeMathItem double-clicked (#522)

    def __init__(
        self,
        doc: Document | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from atboffice.utils.font_registry import register_bundled_fonts

        register_bundled_fonts()
        self.view_mode: ViewMode = ViewMode.PRINT
        self.doc: Document = doc or Document()
        if not self.doc.main.blocks:
            self.doc.main.blocks.append(Paragraph())
        reindex(self.doc)

        self.pagination: PaginationResult = paginate_document(self.doc)
        self.controller = CaretController(self.doc, self.pagination, self)
        self.controller.line_geometry = self._line_geometry
        self.spell_engine: SpellEngine = SpellEngine.get_instance()
        self._spellcheck_disabled: bool = False
        self._read_only: bool = False

        # Zoom settings: 50% to 400%
        self._zoom: float = 1.0
        self._printing: bool = False
        self._print_device: Any = None
        self._min_zoom: float = 0.5
        self._max_zoom: float = 4.0
        self.pt_to_px_ratio: float = 96.0 / 72.0  # 1.33333
        self.page_gap_pt: float = 20.0
        # View options driven by the Standard / Reviewing toolbars (issue #443).
        self.show_formatting_marks: bool = False
        self.show_crop_marks: bool = True
        self.show_gridlines: bool = False
        # Review display mode: final_markup | final | original_markup | original
        self.revision_view: str = "final_markup"
        self.show_comments: bool = True
        self.show_ins_del: bool = True
        self.show_formatting_changes: bool = True
        # Format Painter: run properties captured from the caret, applied on the next selection.
        self.format_painter_props: RunProperties | None = None
        self.format_painter_sticky: bool = False

        # Mouse drag state
        self._is_dragging: bool = False

        # Table divider interactive resizing & interactive Draw Table / Eraser tools
        self._resizing_table: bool = False
        self._table_tool: str | None = None
        # Tables and Borders toolbar pen: line style, weight and colour for drawn lines.
        self.table_pen = BorderProperties(val="single", sz=0.5, color="auto")
        self._table_draw_start: QPoint | None = None
        self._table_draw_current: QPoint | None = None
        self._table_draw_start_cell: dict[str, Any] | None = None
        self._float_sel: tuple[int, Any] | None = None  # (page index, drawing item)
        self._float_more: list[tuple[int, Any]] = []  # other selected objects (#568)
        self._object_select_mode: bool = False  # Select Objects: drag draws a rubber band
        self._marquee: tuple[int, QPointF, QPointF] | None = None
        self._nudge_burst: int = 0
        self._nudge_last: float = 0.0
        self.shape_tool: str | None = None  # AutoShape drawn by the next click-drag (#569)
        self._shape_arrows = 0  # ends of that line with an arrow head
        self._shape_draw: tuple[int, QPointF, QPointF] | None = None
        self._float_drag: Any = None
        self._float_reflow = FloatReflow(self)  # text moves aside while dragging (#839)
        self._table_hover: int | None = None  # id of the table under the pointer (#840)
        self._table_drag: Any = None
        self.crop_mode: bool = False  # Picture toolbar Crop: handles crop instead of resize
        self.wrap_points_mode: bool = False  # Edit Wrap Points of the selected object (#937)
        self._wrap_point_drag: Any = None
        self.reading_pages: int = 2  # Reading Layout: one or two pages side by side
        self.hf_edit_kind: str | None = None  # header/footer being edited (body dimmed)
        self._resize_info: dict[str, Any] | None = None
        self._resize_guide_pos: QPoint | None = None

        # Ruler guide lines (canvas coordinates)
        self._ruler_guide_x: float | None = None
        self._ruler_guide_y: float | None = None

        # The other canvases on this document (New Window, Split) and links left behind,
        # whose undo steps may still name this canvas (#789).
        self.link: CanvasLink | None = None
        self.left_links: list[CanvasLink] = []

        # Undo / redo history; typing and deleting are recorded by the controller.
        self.history = UndoService(self)
        self.controller.edit_recorder = TextEditRecorder(self)
        self._typing_session: Any | None = None

        # Inline & floating picture raster pixmap cache
        self._pixmap_cache: dict[str, QPixmap] = {}

        # Cached page layout geometry for O(1) page_rect_canvas and O(log N) lookup/culling
        self._page_geom_cache_key: tuple[Any, ...] | None = None
        self._page_slots_cache: list[tuple[QRectF, QRectF]] = []
        self._page_tops_cache: list[float] = []
        self._page_bottoms_cache: list[float] = []
        self._total_canvas_size_cache: QSize = QSize(800, 600)

        # Paint hot-path caches (fonts, metrics, colors, per-frame spell setting)
        self._font_metrics_cache: dict[tuple[str, float, bool, bool], tuple[Any, Any]] = {}
        self._color_cache: dict[str, Any] = {}
        self._frame_spell_enabled: bool | None = None

        # Transient IME composition state (never written to doc/undo until committed)
        self._ime_preedit: str = ""
        self._ime_cursor: int = 0
        self._ime_target_range: tuple[int, int] | None = None
        # Tracks active input ownership for caret painting when macOS desyncs activeWindow (#1342).
        self._input_active: bool = False

        # Connect controller signals
        self.controller.caret_changed.connect(self._on_caret_changed)
        self.controller.selection_changed.connect(self.viewport().update)
        self.controller.document_modified.connect(self._on_document_modified)
        self.controller.edit_refused.connect(self._show_refusal)

        # Setup scroll area and viewport attributes
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.viewport().setMouseTracking(True)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.retranslate_ui()
        self._update_scroll_ranges()

    # -----------------------------------------------------------------------
    # Document & Pagination Handling
    # -----------------------------------------------------------------------

    @paused_gc()  # a long document is millions of new objects and hardly any garbage (#1017)
    def set_document(self, doc: Document) -> None:
        """Set a new document and repaginate."""
        if self.link is not None and doc is not self.link.doc:
            self.link.leave(self)
        elif self.link is None:
            # Back to a document other windows still show (a failed open is rolled back).
            for link in self.left_links:
                if link.doc is doc and link.canvases:
                    self.left_links.remove(link)
                    link.join(self)
                    return
        self._pixmap_cache.clear()
        self._font_metrics_cache.clear()
        self._invalidate_page_geom_cache()
        self.history.clear()
        self._float_sel = None
        self._float_more = []
        self._marquee = None
        self.cancel_float_drag()
        self._table_hover = None
        self._table_drag = None
        self.hf_edit_kind = None
        self._ime_preedit = ""
        self._ime_cursor = 0
        self._ime_target_range = None
        if self._table_tool is not None:
            self.set_table_tool(None)
        self.doc = doc
        if not self.doc.main.blocks:
            self.doc.main.blocks.append(Paragraph())
        reindex(self.doc)
        self.doc._web_layout_width = self.controller.web_width  # type: ignore[attr-defined]
        self.pagination = paginate_document(self.doc)
        self.controller.set_document_and_pagination(self.doc, self.pagination)
        self._invalidate_page_geom_cache()
        self._update_scroll_ranges()
        self.viewport().update()
        self.document_replaced.emit(self.doc)

    def refresh_layout(self) -> None:
        """Repaginate the current document in place after an edit.

        Unlike :meth:`set_document`, this keeps the undo/redo history, the image
        cache, the caret and the selection.
        """
        if not self.doc.main.blocks:
            self.doc.main.blocks.append(Paragraph())
        # Reindex first: a stale index still finds paragraphs that were removed.
        reindex(self.doc)
        self.controller.doc = self.doc
        self.controller._ensure_valid_pos()
        # Emits document_modified, which syncs self.pagination and the scroll ranges.
        self.controller.repaginate_and_refresh()
        self.pagination = self.controller.pagination
        self._invalidate_page_geom_cache()
        self._update_scroll_ranges()
        self.viewport().update()

    @property
    def table_tool(self) -> str | None:
        """Return active interactive table tool (``'draw'``, ``'erase'``, or ``None``)."""
        return getattr(self, "_table_tool", None)

    def set_table_tool(self, kind: str | None) -> None:
        """Toggle or clear interactive Draw Table pen / Eraser tool mode."""
        from atboffice.modules.writer.views.canvas_table_tool import set_table_tool

        set_table_tool(self, kind)

    def _on_document_modified(self) -> None:
        self.pagination = self.controller.pagination
        self._invalidate_page_geom_cache()
        self._update_scroll_ranges()
        self.viewport().update()

    # -----------------------------------------------------------------------
    # Undo / Redo Transaction Engine
    # -----------------------------------------------------------------------

    # Document parts a dialog-driven edit may change; snapshotted for undo/redo.
    _SNAPSHOT_PARTS: tuple[str, ...] = SNAPSHOT_PARTS

    def _snapshot_doc(self) -> dict[str, Any]:
        return snapshot_document(self.doc, self._SNAPSHOT_PARTS)

    # -- TextEditHost (the text undo recorder's view of this canvas) -----------

    def snapshot_doc(self) -> dict[str, Any]:
        return self._snapshot_doc()

    def text_caret(self) -> Caret:
        ctl = self.controller
        return Caret(ctl.selection.anchor, ctl.selection.focus, ctl.pos)

    def show_text_caret(self, caret: Caret) -> None:
        """Move the caret and selection without an edit (a session or agent set them)."""
        ctl = self.controller
        ctl.pos = caret.pos
        ctl.selection = Selection(caret.anchor, caret.focus)
        self._clamp_selection()
        ctl.preferred_x = None
        ctl.caret_changed.emit()
        ctl.selection_changed.emit()
        self.viewport().update()

    def _clamp_selection(self) -> None:
        """Pull both selection ends and the caret back inside the document."""
        ctl = self.controller

        def clamp(pos: DocPos) -> DocPos:
            inf = info(self.doc, pos.para_id)
            para = inf.get("p") if inf else None
            if para is None:
                return ctl.pos
            return DocPos(para.id, max(0, min(pos.offset, plen(para))))

        ctl._ensure_valid_pos()
        sel = ctl.selection
        ctl.selection = Selection(clamp(sel.anchor), clamp(sel.focus))

    def sync_after_external_edit(self) -> None:
        """Show a change something other than this canvas made to the document.

        An agent's command may have removed the paragraph the caret was in or
        shortened it; the caret and both selection ends are pulled back inside
        the document before the relayout, so painting never meets a stale one.
        """
        if not self.doc.main.blocks:
            self.doc.main.blocks.append(Paragraph())
        reindex(self.doc)
        self.controller.doc = self.doc
        self._clamp_selection()
        self.refresh_layout()

    # -- several canvases on one document (#789, #790) ----------------------------

    def follow_edit(self, source: WriterCanvasView) -> None:
        """Show an edit that ``source``, another canvas on this document, just made."""
        ctl, other = self.controller, source.controller
        ctl.doc = self.doc
        ctl._last_edit_structural = other._last_edit_structural
        if ctl.web_width == other.web_width:
            ctl.pagination = other.pagination
        else:
            self.doc._web_layout_width = ctl.web_width  # type: ignore[attr-defined]
            ctl.pagination = paginate_document(self.doc)
            self.doc._web_layout_width = other.web_width  # type: ignore[attr-defined]
        ctl._invalidate_local_para_index()
        caret = self.text_caret()
        self._clamp_selection()
        ctl.document_modified.emit()
        if self.text_caret() != caret:
            ctl.selection_changed.emit()
            ctl.caret_changed.emit()

    def undo_host(self) -> WriterCanvasView:
        """The canvas an undo step recorded here is replayed on.

        It is the canvas of the document in use now, which is not this one when the
        person moved to another window or this one was closed.
        """
        for link in (self.link, *self.left_links):
            if link is not None and link.history.is_replaying and link.canvases:
                if link.active is not None:
                    return link.active
                return self if self in link.canvases else link.canvases[0]
        return self

    # -- typing through the command bus (#700) ----------------------------------

    def attach_session(self, session: Any | None) -> None:
        """Send typed text through ``quire.text.insert`` on ``session``, or type directly."""
        self._typing_session = session
        self.controller.text_sink = self._type_through_command if session is not None else None

    def type_text(self, text: str) -> None:
        """Type ``text`` at the caret: what ``quire.text.insert`` does with a window bound."""
        self.controller.insert_text(text)

    def _type_through_command(self, text: str) -> None:
        session = self._typing_session
        if session is None:
            self.controller.insert_text(text)
            return
        if self.refuses_edit():
            return
        result = get_command_bus().execute(
            session.session_id, "quire.text.insert", {"text": text}, origin=ORIGIN_UI
        )
        if not result.ok and result.error is not None:
            if result.error.code == ERROR_INVALID_PARAMS:
                # Text typing cannot carry (a line break from an IME): type it as before.
                self.controller.insert_text(text)
            else:
                logger.warning("Typing failed: %s", result.error.message)

    def apply_text_caret(
        self,
        caret: Caret,
        *,
        dirty_para_ids: set[int] | None = None,
        structural: bool = True,
    ) -> None:
        ctl = self.controller
        ctl.doc = self.doc
        ctl.pos = caret.pos
        ctl.selection = Selection(caret.anchor, caret.focus)
        ctl._ensure_valid_pos()
        ctl.caret_visible = True
        if ctl._blink_timer.isActive():
            ctl._blink_timer.start()
        ctl.preferred_x = None
        ctl.repaginate_and_refresh(dirty_para_ids=dirty_para_ids, structural=structural)
        self.pagination = ctl.pagination
        self._update_scroll_ranges()
        self.viewport().update()

    def set_spellcheck_disabled(self, disabled: bool) -> None:
        """Turn spell checking off in this view only, whatever the saved options say."""
        self._spellcheck_disabled = bool(disabled)
        self._frame_spell_enabled = None
        self.viewport().update()

    def is_spellcheck_disabled(self) -> bool:
        """Whether this view, or the whole process, does without spell checking."""
        return self._spellcheck_disabled or self._read_only or is_spellcheck_disabled()

    def set_read_only(self, enabled: bool) -> None:
        """Show the document without letting anything change it (#1348).

        Selecting, copying, scrolling, zooming and following links go on working. Edits are
        refused silently, and there is no caret, input method or spelling underline.
        """
        enabled = bool(enabled)
        if enabled == self._read_only:
            return
        ctl = self.controller
        if enabled:
            self._commit_ime_if_composing()
            self._drop_edit_modes()
        self._read_only = ctl.read_only = enabled
        self._frame_spell_enabled = None
        if enabled:
            ctl._blink_timer.stop()
        else:
            ctl.caret_visible = True
            if self.hasFocus():
                ctl.start_blink()
        QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImEnabled)
        self.viewport().update()

    def is_read_only(self) -> bool:
        """Whether :meth:`set_read_only` turned editing off."""
        return self._read_only

    def _drop_edit_modes(self) -> None:
        """Leave every drag, tool and editing mode that ends in a change."""
        self.cancel_float_drag()
        wrap_points.stop(self)
        table_handles.cancel(self)
        self._table_hover = None
        self._resizing_table = False
        self._resize_info = None
        self._resize_guide_pos = None
        self._text_drag = None
        if self.shape_tool is not None:
            self.start_shape_tool(None)
        if self._table_tool is not None:
            self.set_table_tool(None)
        if self.format_painter_props is not None:
            self.stop_format_painter()
        self.controller.leave_drawing_story()
        if self.hf_edit_kind is not None:
            self.exit_header_footer_mode()
        self.select_float(None, None)

    def refuses_edit(self) -> bool:
        """Whether the document is protected; says so in the status bar when it is (#961).

        A read-only view refuses without a word.
        """
        if self._read_only:
            return True
        reason = edit_refusal(self.doc)
        if reason is None:
            return False
        self._show_refusal(reason)
        return True

    def _show_refusal(self, reason: str) -> None:
        from atboffice.modules.writer.views.canvas_object_commands import _show_hint

        _show_hint(self, reason)

    def run_undoable(self, mutate: Any, label: str | None = None, *, checked: bool = False) -> Any:
        """Run ``mutate()`` on the document as one undoable step and relayout.

        Used by dialog and toolbar commands that change arbitrary document parts.
        Nothing is recorded when ``mutate`` returns ``False``. A protected document is left
        alone, unless the caller has ``checked`` that the edit is allowed.
        """
        if self._read_only or (not checked and self.refuses_edit()):
            return False
        if not self.history.is_recording:
            result = mutate()
            if result is not False:
                self.refresh_layout()
            return result
        before = self._snapshot_doc()
        with self.history.paused():
            result = mutate()
        if result is False:
            return result
        after = self._snapshot_doc()
        if after != before:
            self.history.record_states(
                label or core_safe_tr("编辑"), before, after, self._restore_doc_snapshot
            )
        self.refresh_layout()
        return result

    def _restore_doc_snapshot(self, state: dict[str, Any]) -> None:
        self._apply_command_state({"type": "doc_snapshot", "before": state}, is_undo=True)

    def push_undo_command(self, cmd: dict[str, Any]) -> None:
        """Record an already-applied ``{"type", "before", "after"}`` change."""
        if self.refuses_edit():
            self._apply_command_state(cmd, is_undo=True)
            return
        from atboffice.ui.components.undo_history import entry_label

        self.history.record(
            entry_label(cmd),
            lambda: self._apply_command_state(cmd, is_undo=True),
            lambda: self._apply_command_state(cmd, is_undo=False),
            data=cmd,
        )
        self.controller.document_modified.emit()

    def can_undo(self) -> bool:
        """Return True if there are actions that can be undone."""
        return not self._read_only and self.history.can_undo()

    def can_redo(self) -> bool:
        """Return True if there are undone actions that can be redone."""
        return not self._read_only and self.history.can_redo()

    def undo(self) -> bool:
        """Undo the last editing or formatting command."""
        return not self._read_only and self.history.undo()

    def redo(self) -> bool:
        """Redo the last undone command."""
        return not self._read_only and self.history.redo()

    def _apply_command_state(self, cmd: dict[str, Any], is_undo: bool) -> None:
        """Apply the before or after state of a transaction command."""
        host = self.undo_host()
        if host is not self:
            host._apply_command_state(cmd, is_undo)
            return
        state = cmd["before"] if is_undo else cmd["after"]
        cmd_type = cmd.get("type")

        if cmd_type == "paragraph_indent":
            p = self.controller._paragraph_by_id(cmd["para_id"])
            if p:
                p.indent_left = state.get("indent_left", p.indent_left)
                p.indent_first = state.get("indent_first", p.indent_first)
                p.indent_right = state.get("indent_right", p.indent_right)
        elif cmd_type == "paragraph_tabs":
            p = self.controller._paragraph_by_id(cmd["para_id"])
            if p:
                p.p_pr.tabs = copy.deepcopy(state)
        elif cmd_type == "doc_snapshot":
            restore_document(self.doc, state)
            self.controller.doc = self.doc
            self.controller._ensure_valid_pos()
        elif cmd_type == "section_margins":
            sect = cmd.get("sect")
            if sect:
                for key, val in state.items():
                    if hasattr(sect, key):
                        setattr(sect, key, val)

        self.controller.repaginate_and_refresh()
        self.controller.document_modified.emit()

    def _on_caret_changed(self) -> None:
        self.caret_moved.emit(self.controller.pos.para_id, self.controller.pos.offset)
        self.viewport().update()
        from PySide6.QtGui import QGuiApplication

        im = QGuiApplication.inputMethod()
        if im is not None and self.hasFocus():
            im.update(
                Qt.InputMethodQuery.ImCursorRectangle
                | Qt.InputMethodQuery.ImSurroundingText
                | Qt.InputMethodQuery.ImCursorPosition
            )

    # -----------------------------------------------------------------------
    # Coordinate Conversion Helpers
    # -----------------------------------------------------------------------

    @property
    def zoom(self) -> float:
        """Current zoom multiplier (1.0 = 100%)."""
        return self._zoom

    def set_zoom(self, zoom: float) -> None:
        """Set zoom scale factor clamped between min and max zoom."""
        clamped = max(self._min_zoom, min(self._max_zoom, zoom))
        if math.isclose(clamped, self._zoom, abs_tol=1e-4):
            return
        self._zoom = clamped
        self._font_metrics_cache.clear()
        self._invalidate_page_geom_cache()
        self._update_scroll_ranges()
        self._update_page_step()
        self.zoom_changed.emit(self._zoom)
        self.viewport().update()

    def _update_page_step(self) -> None:
        """PageUp/PageDown move the caret about one screen."""
        self.controller.page_step_pt = max(72.0, self.px_to_pt(self.viewport().height()) * 0.9)

    def zoom_in(self) -> None:
        """Increase zoom by 10%."""
        self.set_zoom(self._zoom + 0.1)

    def zoom_out(self) -> None:
        """Decrease zoom by 10%."""
        self.set_zoom(self._zoom - 0.1)

    def pt_to_px(self, pt: float) -> float:
        """Convert document logical points to canvas pixels under active zoom."""
        if self._printing:
            return pt  # print mode paints in points (avoid ratio*zoom float drift)
        return pt * self.pt_to_px_ratio * self._zoom

    def px_to_pt(self, px: float) -> float:
        """Convert canvas pixels to document logical points."""
        if self._printing:
            return px
        return px / (self.pt_to_px_ratio * self._zoom)

    def _comment_gutter_px(self) -> float:
        """Right-margin gutter for comment and formatting-change balloons in print view."""
        if self.view_mode != ViewMode.PRINT:
            return 0.0
        if getattr(self.doc, "comments", None) or self._has_format_balloons():
            return 230.0 * self._zoom
        return 0.0

    def _has_format_balloons(self) -> bool:
        """Whether formatting changes get balloons, cached per layout (#758)."""
        from atboffice.modules.writer.layout import revisions

        key = (id(self.pagination), id(self.doc))
        cached = getattr(self, "_format_balloons_cache", None)
        if cached is not None and cached[0] == key:
            return bool(cached[1])
        found = revisions.shows_format_balloons(self.doc) and revisions.has_format_changes(self.doc)
        self._format_balloons_cache = (key, found)
        return found

    def _invalidate_page_geom_cache(self) -> None:
        """Invalidate precomputed page rects and total canvas size cache."""
        self._page_geom_cache_key = None

    def _ensure_page_geom_cache(self) -> None:
        """Recompute cached page slots, vertical bounds, and total canvas size when stale."""
        pages = self.pagination.pages if self.pagination else []
        vp_w = self.viewport().width()
        gutter_px = self._comment_gutter_px()
        key = (
            id(self.pagination),
            len(pages),
            id(pages[0]) if pages else 0,
            self._zoom,
            self.pt_to_px_ratio,
            self._printing,
            self.view_mode,
            vp_w,
            gutter_px,
            self.page_gap_pt,
            self.reading_pages,
        )
        if self._page_geom_cache_key == key:
            return

        slots: list[tuple[QRectF, QRectF]] = []
        tops: list[float] = []
        bottoms: list[float] = []

        if not pages:
            self._page_slots_cache = slots
            self._page_tops_cache = tops
            self._page_bottoms_cache = bottoms
            self._total_canvas_size_cache = QSize(800, 600)
            self._page_geom_cache_key = key
            return

        mode = self.view_mode
        if mode == ViewMode.NORMAL:
            cur_y = 8.0
            max_right = 0.0
            for page in pages:
                w_px = self.pt_to_px(page.width)
                top_px = self.pt_to_px(page.body_top)
                left_px = self.pt_to_px(page.body_left)
                body_px = self.pt_to_px(page.body_height)
                # The left margin collapses too: text starts near the window edge
                rect = QRectF(12.0 - left_px, cur_y - top_px, w_px, self.pt_to_px(page.height))
                clip_w = self.pt_to_px(page.body_width) + 24.0
                clip = QRectF(0.0, cur_y, clip_w, body_px)
                slots.append((rect, clip))
                tops.append(cur_y)
                bottoms.append(cur_y + body_px)
                if clip_w > max_right:
                    max_right = clip_w
                cur_y += body_px
            total_size = QSize(int(math.ceil(max_right + 8.0)), int(math.ceil(cur_y + 24.0)))
        elif mode == ViewMode.WEB:
            # One continuous sheet: every page's content follows the previous one (#521).
            cur_y = 0.0
            max_w = 0.0
            for page in pages:
                w_px = self.pt_to_px(page.width)
                h_px = self.pt_to_px(self._content_height_pt(page))
                rect = QRectF(0.0, cur_y, w_px, h_px)
                slots.append((rect, rect))
                tops.append(cur_y)
                bottoms.append(cur_y + h_px)
                cur_y += h_px
                max_w = max(max_w, w_px)
            total_size = QSize(int(math.ceil(max_w + 8.0)), int(math.ceil(cur_y + 24.0)))
        elif mode == ViewMode.READING:
            gap_px = self.pt_to_px(self.page_gap_pt)
            vp_w_f = float(vp_w)
            cur_y = 24.0
            max_right = 0.0
            max_bottom = 0.0
            per_row = 1 if self.reading_pages == 1 else 2  # one / two pages (#521)
            for i in range(0, len(pages), per_row):
                pair = pages[i : i + per_row]
                widths = [self.pt_to_px(pg.width) for pg in pair]
                total_w = sum(widths) + gap_px * (len(pair) - 1)
                x_px = max(24.0, (vp_w_f - total_w) / 2.0)
                row_h = 0.0
                for pg, w_px in zip(pair, widths):
                    h_px = self.pt_to_px(pg.height)
                    rect = QRectF(x_px, cur_y, w_px, h_px)
                    slots.append((rect, rect))
                    if rect.right() > max_right:
                        max_right = rect.right()
                    if rect.bottom() > max_bottom:
                        max_bottom = rect.bottom()
                    x_px += w_px + gap_px
                    row_h = max(row_h, h_px)
                row_bottom = cur_y + row_h
                for _pg in pair:
                    tops.append(cur_y)
                    bottoms.append(row_bottom)
                cur_y += row_h + gap_px
            total_size = QSize(int(math.ceil(max_right + 8.0)), int(math.ceil(max_bottom + 24.0)))
        else:
            # PRINT (and any fallback paper mode)
            gap_px = self.pt_to_px(self.page_gap_pt)
            max_w = 0.0
            for page in pages:
                w_px = self.pt_to_px(page.width) + gutter_px
                if w_px > max_w:
                    max_w = w_px
            total_w_int = int(math.ceil(max_w + 48.0))
            vp_width = max(float(vp_w), float(total_w_int))
            cur_y = 14.0  # Top padding aligning page top border (y=14) with baseline captures
            for page in pages:
                w_px = self.pt_to_px(page.width)
                h_px = self.pt_to_px(page.height)
                x_px = max(0.0, (vp_width - gutter_px - w_px) / 2.0)
                rect = QRectF(x_px, cur_y, w_px, h_px)
                slots.append((rect, rect))
                tops.append(cur_y)
                bottoms.append(cur_y + h_px)
                cur_y += h_px + gap_px
            total_size = QSize(total_w_int, int(math.ceil(cur_y + 24.0)))

        self._page_slots_cache = slots
        self._page_tops_cache = tops
        self._page_bottoms_cache = bottoms
        self._total_canvas_size_cache = total_size
        self._page_geom_cache_key = key

    def visible_page_indices(self, top_y: float, bottom_y: float) -> list[int]:
        """Return indices of pages whose vertical canvas span overlaps ``[top_y, bottom_y]``."""
        self._ensure_page_geom_cache()
        if not self._page_slots_cache:
            return []
        if self.view_mode == ViewMode.WEB:
            return [
                i
                for i, (_rect, clip) in enumerate(self._page_slots_cache)
                if not clip.isEmpty() and clip.bottom() >= top_y and clip.top() <= bottom_y
            ]
        start = bisect.bisect_left(self._page_bottoms_cache, top_y)
        end = bisect.bisect_right(self._page_tops_cache, bottom_y)
        if start >= end:
            return []
        return list(range(start, end))

    def total_canvas_size(self) -> QSize:
        """Compute the total bounding size (in px) of all pages stacked vertically."""
        self._ensure_page_geom_cache()
        return QSize(self._total_canvas_size_cache)

    def set_view_mode(self, mode: ViewMode | str) -> None:
        """Switch view display mode (print, normal, web, reading, outline)."""
        if isinstance(mode, str):
            mode = ViewMode(mode)
        if self.view_mode == mode:
            return
        leaving_web = self.view_mode == ViewMode.WEB
        leaving_reading = self.view_mode == ViewMode.READING
        self.view_mode = mode
        self._invalidate_page_geom_cache()
        if leaving_reading and getattr(self, "_zoom_before_reading", None) is not None:
            self.set_zoom(self._zoom_before_reading)
            self._zoom_before_reading = None
        if mode == ViewMode.WEB or leaving_web:
            self._apply_web_width()
        if mode == ViewMode.READING and self.pagination and self.pagination.pages:
            # Reading Layout: two screens side by side fit the window, like Word
            pair_pt = sum(pg.width for pg in self.pagination.pages[:2]) + self.page_gap_pt
            avail = max(200.0, self.viewport().width() - 48.0)
            fit = avail / (pair_pt * self.pt_to_px_ratio)
            if fit < self._zoom:
                self._zoom_before_reading = self._zoom
                self.set_zoom(max(0.1, fit))
        self._invalidate_page_geom_cache()
        self._update_scroll_ranges()
        self.viewport().update()
        self.view_mode_changed.emit(self.view_mode)

    def _apply_web_width(self) -> None:
        """Web Layout reflows text to the window: repaginate at the viewport width."""
        width = None
        if self.view_mode == ViewMode.WEB:
            width = max(144.0, self.viewport().width() / (self.pt_to_px_ratio * self._zoom))
        if self.controller.web_width == width:
            return
        self.controller.web_width = width
        self.refresh_layout()

    def scroll_to_page(self, page_idx: int) -> None:
        """Scroll vertical scrollbar so page page_idx is visible at the top."""
        if not self.pagination or not self.pagination.pages:
            return
        rect = self.page_rect_canvas(page_idx)
        self.verticalScrollBar().setValue(int(rect.top() - 10))
        self.viewport().update()

    def scroll_to_paragraph(self, para_id: int) -> bool:
        """Locate paragraph on canvas and scroll it into view."""
        if not self.pagination or not self.pagination.pages:
            return False
        for p_idx, page in enumerate(self.pagination.pages):
            for reg in getattr(page, "regions", []):
                for col in getattr(reg, "columns", []):
                    for fr in getattr(col, "fragments", []):
                        if getattr(fr, "paragraph", None) and fr.paragraph.id == para_id:
                            p_rect = self.page_rect_canvas(p_idx)
                            target_y = p_rect.top() + self.pt_to_px(getattr(fr, "top", 0.0))
                            self.verticalScrollBar().setValue(max(0, int(target_y - 20)))
                            self.controller.set_caret(para_id, 0)
                            self.viewport().update()
                            return True
        return False

    # ---- view-mode page placement ------------------------------------------------
    def _content_height_pt(self, page: Page) -> float:
        """Bottom of the last laid-out line (Web Layout pages are endless)."""
        bottom = page.body_top
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    bottom = max(bottom, page.body_top + col.top + frag.top + frag.height)
        return bottom + 18.0

    def page_slots(self) -> list[tuple[QRectF, QRectF]]:
        """Per page: (page rect, visible clip rect) in canvas px for the current view mode.

        * Print: pages one below the other with a gap (the paper).
        * Normal: only the text area of each page, stacked without gaps (no margins,
          headers or footers); page breaks are drawn as dotted lines.
        * Web: one page as wide as the window, as tall as its text.
        * Reading: two pages side by side.
        """
        self._ensure_page_geom_cache()
        return list(self._page_slots_cache)

    def _print_canvas_width(self) -> float:
        gutter_px = self._comment_gutter_px()
        widths = [self.pt_to_px(p.width) + gutter_px for p in self.pagination.pages]
        return (max(widths) if widths else 600.0) + 48.0

    def page_rect_canvas(self, page_idx: int) -> QRectF:
        """Return the physical QRectF bounding box (in canvas px) of page page_idx."""
        self._ensure_page_geom_cache()
        slots = self._page_slots_cache
        if not slots:
            return QRectF(24, 24, 600, 800)
        if 0 <= page_idx < len(slots):
            return QRectF(slots[page_idx][0])
        if self.view_mode in (ViewMode.NORMAL, ViewMode.WEB, ViewMode.READING):
            return QRectF(24, 24, 600, 800)
        return QRectF(24, max(14.0, float(self._total_canvas_size_cache.height() - 24)), 600, 800)

    def _update_scroll_ranges(self) -> None:
        total = self.total_canvas_size()
        vp_w = self.viewport().width()
        vp_h = self.viewport().height()

        h_bar = self.horizontalScrollBar()
        v_bar = self.verticalScrollBar()

        step_px = max(24, int(round(48.0 * self._zoom)))
        h_bar.setRange(0, max(0, total.width() - vp_w))
        v_bar.setRange(0, max(0, total.height() - vp_h))
        h_bar.setPageStep(vp_w)
        v_bar.setPageStep(vp_h)
        h_bar.setSingleStep(step_px)
        v_bar.setSingleStep(step_px)

    def viewport_to_canvas(self, vp_pt: QPoint) -> QPointF:
        """Convert viewport pixel coordinates to virtual canvas coordinates."""
        return QPointF(
            vp_pt.x() + self.horizontalScrollBar().value(),
            vp_pt.y() + self.verticalScrollBar().value(),
        )

    def canvas_to_viewport(self, canvas_pt: QPointF) -> QPointF:
        """Convert virtual canvas coordinates to viewport coordinates."""
        return QPointF(
            canvas_pt.x() - self.horizontalScrollBar().value(),
            canvas_pt.y() - self.verticalScrollBar().value(),
        )

    def viewport_to_doc_coords(self, vp_pt: QPoint) -> tuple[int, QPointF]:
        """Convert viewport coordinates to (page_index, page_relative_point_in_points)."""
        canvas_pt = self.viewport_to_canvas(vp_pt)
        self._ensure_page_geom_cache()
        slots = self._page_slots_cache
        if not slots:
            return 0, QPointF(0.0, 0.0)

        # Web Layout stacks every page as well (#521): the same lookup for all modes.
        cy = canvas_pt.y()
        idx = bisect.bisect_left(self._page_bottoms_cache, cy)
        cand_start = max(0, idx - 2)
        cand_end = min(len(slots), idx + 4)

        best_page = 0
        min_dist = float("inf")
        for p_idx in range(cand_start, cand_end):
            rect = slots[p_idx][1]
            if rect.isEmpty():
                continue
            if self.view_mode == ViewMode.READING and not (
                rect.left() <= canvas_pt.x() <= rect.right()
            ):
                if rect.top() <= cy <= rect.bottom():
                    continue
            if rect.top() <= cy <= rect.bottom():
                best_page = p_idx
                min_dist = 0.0
                break
            dist = min(abs(cy - rect.top()), abs(cy - rect.bottom()))
            if dist < min_dist:
                min_dist = dist
                best_page = p_idx

        rect = slots[best_page][0]
        rel_x_px = canvas_pt.x() - rect.left()
        rel_y_px = canvas_pt.y() - rect.top()

        pt_x = self.px_to_pt(rel_x_px)
        pt_y = self.px_to_pt(rel_y_px)
        return best_page, QPointF(pt_x, pt_y)

    def caret_line(self, pos: DocPos) -> tuple[int, QPointF, QPointF]:
        """The page of the caret at ``pos`` and the two ends of its line there, in points.

        It stands upright, but lies in table cells whose text runs up or down (#1108).
        """
        page_idx, top, height = self.controller.pos_to_canvas(pos)
        bottom = QPointF(top.x(), top.y() + height)
        frame = caret_frame(self.controller, pos, page_idx)
        if frame is None:
            return page_idx, top, bottom
        ends = (QPointF(*frame.to_page(p.x(), p.y())) for p in (top, bottom))
        return page_idx, next(ends), next(ends)

    def scroll_to_caret(self) -> None:
        """Ensure caret is visible within the viewport."""
        page_idx, start, end = self.caret_line(self.controller.pos)
        page_rect = self.page_rect_canvas(page_idx)

        caret_canvas_x = page_rect.left() + self.pt_to_px(min(start.x(), end.x()))
        caret_canvas_y = page_rect.top() + self.pt_to_px(min(start.y(), end.y()))
        caret_canvas_h = self.pt_to_px(abs(end.y() - start.y()))

        vp_w = self.viewport().width()
        vp_h = self.viewport().height()
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()

        # Check horizontal bounds
        margin = 40
        if caret_canvas_x < scroll_x + margin:
            self.horizontalScrollBar().setValue(int(max(0, caret_canvas_x - margin)))
        elif caret_canvas_x > scroll_x + vp_w - margin:
            self.horizontalScrollBar().setValue(int(caret_canvas_x - vp_w + margin))

        # Check vertical bounds
        if caret_canvas_y < scroll_y + margin:
            self.verticalScrollBar().setValue(int(max(0, caret_canvas_y - margin)))
        elif caret_canvas_y + caret_canvas_h > scroll_y + vp_h - margin:
            self.verticalScrollBar().setValue(int(caret_canvas_y + caret_canvas_h - vp_h + margin))

    # -----------------------------------------------------------------------
    # Painting & Rendering Pipeline
    # -----------------------------------------------------------------------

    def set_ruler_guide(self, x: float | None = None, y: float | None = None) -> None:
        """Set alignment guide line position in virtual canvas coordinates and repaint."""
        self._ruler_guide_x = x
        self._ruler_guide_y = y
        self.viewport().update()

    def clear_ruler_guide(self) -> None:
        """Clear active ruler alignment guide lines and repaint."""
        if self._ruler_guide_x is not None or self._ruler_guide_y is not None:
            self._ruler_guide_x = None
            self._ruler_guide_y = None
            self.viewport().update()

    # -----------------------------------------------------------------------
    # Mouse & Keyboard Event Handlers
    # -----------------------------------------------------------------------

    def toggle_gridlines(self) -> bool:
        """Toggle subtle drawing alignment gridlines on document pages."""
        self.show_gridlines = not self.show_gridlines
        self.viewport().update()
        return self.show_gridlines

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Update scroll ranges and repaginate/repaint upon resize."""
        super().resizeEvent(event)
        self._invalidate_page_geom_cache()
        if self.view_mode == ViewMode.WEB:
            self._apply_web_width()
        self._update_scroll_ranges()
        self._update_page_step()
        self.resized.emit()

    # -----------------------------------------------------------------------
    # Paragraph & Character Formatting Operations
    # -----------------------------------------------------------------------

    # -----------------------------------------------------------------------
    # Table Operations
    # -----------------------------------------------------------------------

    # -----------------------------------------------------------------------
    # Revision & Comment Operations
    # -----------------------------------------------------------------------

    # -----------------------------------------------------------------------
    # i18n & Localization
    # -----------------------------------------------------------------------

    def retranslate_ui(self) -> None:
        """Localize UI strings, status tips, and accessibility descriptions."""
        self.setToolTip(safe_tr("页面编辑画布 (Word 2003 视图)"))
        self.setStatusTip(safe_tr("点击编辑文本，支持打字、退格、多页排版与选区"))
        self.viewport().setAccessibleName(safe_tr("文档排版画布"))
        self.viewport().setAccessibleDescription(
            safe_tr("Word 2003 高保真多页仿真编辑视口，支持原位光标与选区交互")
        )
