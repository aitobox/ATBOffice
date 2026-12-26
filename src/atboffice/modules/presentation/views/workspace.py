# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Classic PowerPoint 2003 Three-Pane Workspace for Lectern.

Provides:
- Left Pane (QTabWidget): Slides thumbnail bar with drag reorder + Outline hierarchy editor
- Center Area (Vertical QSplitter): Main slide design canvas + Speaker Notes pane
- Right Task Pane (LecternTaskPane): Slide Layout gallery (21 layouts) + Slide Design gallery
- Complete double-way binding, live synchronization, and i18n support.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.custom_layouts import CustomLayout, is_custom_key
from atboffice.modules.presentation.models.deck_lists import section_starts
from atboffice.modules.presentation.models.designs import (
    DESIGNS,
    DesignTemplate,
    build_design,
)
from atboffice.modules.presentation.models.layouts import (
    LAYOUTS,
    LayoutInfo,
    layout_frames,
    make_placeholder,
)
from atboffice.modules.presentation.models.presentation import LoadWarning, Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide, create_slide, dup_slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_canvas import (
    SlideCanvasView,
    SlideScene,
)
from atboffice.ui.styles.luna_2003 import current_ui_colors, ui_font


def thumbnail_icon(pixmap: QPixmap) -> QIcon:
    """``pixmap`` as an icon that looks the same when its item is selected.

    Qt tints a selected item's icon with the highlight colour, which would wash over the
    slide; the frame around the item shows the selection instead.
    """
    icon = QIcon(pixmap)
    icon.addPixmap(pixmap, QIcon.Mode.Selected)
    return icon


def render_slide_thumbnail(
    slide: Slide,
    presentation: Presentation,
    width: int = 160,
) -> QPixmap:
    """Render a high-fidelity thumbnail preview of a slide onto a QPixmap."""
    from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

    width = max(1, int(width or 160))
    w = max(100.0, presentation.w or 960.0)
    h = max(100.0, presentation.h or 540.0)
    height = max(1, int(width * h / w))

    img = render_slide_high_fidelity(slide, presentation, width=width, height=height)
    pixmap = QPixmap.fromImage(img)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#C0C0C0"), 1.0))
    painter.drawRect(0, 0, width - 1, height - 1)
    painter.end()
    return pixmap


def build_master_slide(
    presentation: Presentation,
    design: DesignTemplate,
    master_kind: str = "slide",
) -> Slide:
    """Build a synthetic master slide for editing in master view.

    ``master_kind`` is "slide", "title" or the key of one of the design's custom layouts.
    """
    custom = design.custom_layout(master_kind)
    if custom is not None:
        return _build_layout_slide(design, custom)
    title_kind = master_kind == "title"
    deco = (
        list(design.title_decorations)
        if (title_kind and design.title_decorations is not None)
        else list(design.decorations)
    )
    ph = design.placeholder_frames

    def mk_ph(
        ptype: str,
        r: tuple[float, float, float, float] | list[float],
        text_paras: list[str],
    ) -> Shape:
        fr = {"type": ptype, "x": r[0], "y": r[1], "w": r[2], "h": r[3]}
        s = make_placeholder(fr, design)
        s.id = f"mph-{ptype}"
        bucket = (getattr(design, "text_styles", None) or {}).get(ptype)
        paras: list[Paragraph] = []
        for i, t in enumerate(text_paras):
            lvl = i if ptype == "body" else 0
            raw_ov: Any = None
            if isinstance(bucket, dict):
                raw_ov = bucket.get(str(lvl)) or bucket.get(lvl)
            elif isinstance(bucket, list) and lvl < len(bucket):
                raw_ov = bucket[lvl]
            ov: dict[str, Any] = {}
            if isinstance(raw_ov, dict):
                ov = raw_ov
            elif raw_ov is not None:
                r_pr = getattr(raw_ov, "r_pr", None) or {}
                ov = {
                    "algn": getattr(raw_ov, "algn", None),
                    "font": r_pr.get("font"),
                    "size": r_pr.get("sz"),
                    "color": r_pr.get("color"),
                    "bold": r_pr.get("b"),
                    "italic": r_pr.get("i"),
                }
            props: dict[str, Any] = {}
            if ov.get("algn"):
                props["algn"] = ov["algn"]
            if isinstance(ov.get("bu"), dict):
                props["bu"] = dict(ov["bu"])
            run = TextRun(
                text=t,
                font=ov.get("font"),
                size=float(ov["size"]) if ov.get("size") is not None else None,
                color=ov.get("color"),
                bold=bool(ov["bold"]) if ov.get("bold") is not None else None,
                italic=bool(ov["italic"]) if ov.get("italic") is not None else None,
            )
            paras.append(Paragraph(level=lvl, props=props, runs=[run]))
        s.text = TextBody(
            anchor="ctr" if ptype in ("title", "ctrTitle") else "t",
            paragraphs=paras,
            wrap=True,
            autofit="none",
        )
        return s

    shapes: list[Shape] = [copy.deepcopy(sh) for sh in deco]

    if title_kind:
        ctr_r = ph.get("ctrTitle", (120.0, 150.0, 720.0, 100.0))
        sub_r = ph.get("subTitle", (120.0, 270.0, 720.0, 120.0))
        shapes.append(mk_ph("ctrTitle", ctr_r, [safe_tr("单击此处编辑母版标题样式")]))
        shapes.append(mk_ph("subTitle", sub_r, [safe_tr("单击此处编辑母版副标题样式")]))
    else:
        title_r = ph.get("title", (48.0, 36.0, 864.0, 72.0))
        body_r = ph.get("body", (48.0, 120.0, 864.0, 360.0))
        shapes.append(mk_ph("title", title_r, [safe_tr("单击此处编辑母版标题样式")]))
        body_levels = [
            safe_tr("单击此处编辑母版文本样式"),
            safe_tr("第二级"),
            safe_tr("第三级"),
            safe_tr("第四级"),
            safe_tr("第五级"),
        ]
        shapes.append(mk_ph("body", body_r, body_levels))

    # Footers
    if "dt" in ph:
        shapes.append(mk_ph("dt", ph["dt"], ["<日期/时间>"]))
    if "ftr" in ph:
        shapes.append(mk_ph("ftr", ph["ftr"], ["<页脚>"]))
    if "sldNum" in ph:
        shapes.append(mk_ph("sldNum", ph["sldNum"], ["<#>"]))

    ms = Slide(
        id=f"master_{master_kind}",
        layout="title" if title_kind else "text",
        design_id=design.id,
        shapes=shapes,
        bg=copy.deepcopy(design.title_bg if (title_kind and design.title_bg) else design.bg),
    )
    setattr(ms, "is_master", True)
    setattr(ms, "master_kind", master_kind)
    setattr(ms, "master_bg", design.title_bg if (title_kind and design.title_bg) else design.bg)
    return ms


def _build_layout_slide(design: DesignTemplate, layout: CustomLayout) -> Slide:
    """A custom layout as a slide: its placeholders and graphics can be edited."""
    shapes: list[Shape] = []
    for frame in layout.frames:
        sh = make_placeholder(frame, design)
        sh.id = f"mph-{frame['type']}-{frame['idx']}"
        shapes.append(sh)
    shapes += copy.deepcopy(layout.shapes)
    bg = layout.bg or design.bg
    ms = Slide(
        id=f"master_{layout.key}",
        layout=layout.key,
        design_id=design.id,
        shapes=shapes,
        bg=copy.deepcopy(bg),
        layout_decos=copy.deepcopy(layout.decorations),
        layout_hides_master=layout.hides_master,
    )
    setattr(ms, "is_master", True)
    setattr(ms, "master_kind", layout.key)
    setattr(ms, "master_bg", copy.deepcopy(bg))
    return ms


def _sync_layout_slide(
    presentation: Presentation, design: DesignTemplate, layout: CustomLayout, master_slide: Slide
) -> None:
    """Fold edits of a custom layout back into it; slides on it follow."""
    frames: list[dict[str, Any]] = []
    graphics: list[Shape] = []
    for sh in master_slide.shapes:
        old = layout.frame(sh.placeholder.type, sh.placeholder.idx) if sh.placeholder else None
        if old is not None and sh.id == f"mph-{old['type']}-{old['idx']}":
            box = {"x": round(sh.x, 2), "y": round(sh.y, 2), "w": round(sh.w, 2)}
            frames.append({**old, **box, "h": round(sh.h, 2)})
        else:
            graphic = copy.deepcopy(sh)
            graphic.placeholder = None  # a pasted copy of a placeholder is plain text here
            graphics.append(graphic)
    bg = master_slide.bg
    if bg is not None and bg != getattr(master_slide, "master_bg", None):
        layout.bg = copy.deepcopy(bg)
    layout.shapes = graphics
    presentation.update_layout(design, layout, frames)


def sync_master_slide(presentation: Presentation, master_slide: Slide) -> None:
    """Fold master view edits back into the design template."""
    design_id = master_slide.design_id
    design = presentation.designs.get(design_id) or presentation.get_design_for_slide(None)
    if not design:
        return
    if is_custom_key(getattr(master_slide, "master_kind", "slide")):
        custom = design.custom_layout(getattr(master_slide, "master_kind"))
        if custom is not None:  # None: the layout was deleted
            _sync_layout_slide(presentation, design, custom, master_slide)
        return

    master_kind = getattr(master_slide, "master_kind", "slide")
    title_kind = master_kind == "title"

    # Separate decorations from placeholder shapes
    decos = [copy.deepcopy(s) for s in master_slide.shapes if not str(s.id).startswith("mph-")]
    if title_kind:
        design.title_decorations = decos
    else:
        design.decorations = decos

    # Update placeholder positions and master text styles
    text_styles = dict(getattr(design, "text_styles", None) or {})
    for s in master_slide.shapes:
        if not str(s.id).startswith("mph-"):
            continue
        ptype = s.placeholder.type if s.placeholder else str(s.id).replace("mph-", "")
        design.placeholder_frames[ptype] = (
            round(s.x, 2),
            round(s.y, 2),
            round(s.w, 2),
            round(s.h, 2),
        )
        if s.text and s.text.paragraphs:
            existing_bucket = text_styles.get(ptype)
            if isinstance(existing_bucket, list):
                for idx_p, para in enumerate(s.text.paragraphs):
                    lvl = getattr(para, "level", idx_p)
                    if 0 <= lvl < len(existing_bucket):
                        tgt = existing_bucket[lvl]
                        if para.props.get("algn"):
                            if isinstance(tgt, dict):
                                tgt["algn"] = para.props["algn"]
                            else:
                                tgt.algn = para.props["algn"]
                        if para.runs:
                            r0 = para.runs[0]
                            r_pr = tgt if isinstance(tgt, dict) else getattr(tgt, "r_pr", None)
                            if isinstance(r_pr, dict):
                                if r0.font:
                                    r_pr["font"] = r0.font
                                if r0.size is not None:
                                    r_pr["sz" if not isinstance(tgt, dict) else "size"] = float(
                                        r0.size
                                    )
                                if r0.color:
                                    r_pr["color"] = r0.color
            else:
                lvl_styles: dict[str, dict[str, Any]] = dict(existing_bucket or {})
                for idx_p, para in enumerate(s.text.paragraphs):
                    lvl_key = str(getattr(para, "level", idx_p))
                    entry: dict[str, Any] = dict(lvl_styles.get(lvl_key) or {})
                    if para.props.get("algn"):
                        entry["algn"] = para.props["algn"]
                    if isinstance(para.props.get("bu"), dict):
                        entry["bu"] = dict(para.props["bu"])
                    if para.runs:
                        r0 = para.runs[0]
                        if r0.font:
                            entry["font"] = r0.font
                        if r0.size is not None:
                            entry["size"] = float(r0.size)
                        if r0.color:
                            entry["color"] = r0.color
                        if r0.bold is not None:
                            entry["bold"] = bool(r0.bold)
                        if r0.italic is not None:
                            entry["italic"] = bool(r0.italic)
                    if entry:
                        lvl_styles[lvl_key] = entry
                if lvl_styles:
                    text_styles[ptype] = lvl_styles
                    if ptype in ("dt", "ftr", "sldNum") and "0" in lvl_styles:
                        design.footer_style = dict(lvl_styles["0"])
    if text_styles:
        design.text_styles = text_styles

    # Update background (slide.bg takes priority if set interactively via BackgroundDialog)
    edited_bg = getattr(master_slide, "bg", None) or getattr(master_slide, "master_bg", None)
    if edited_bg:
        if title_kind:
            design.title_bg = copy.deepcopy(edited_bg)
        else:
            design.bg = copy.deepcopy(edited_bg)


class MasterViewCloseBar(QFrame):
    """Notification and toolbar banner for closing Slide Master View."""

    close_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        c = current_ui_colors(self)
        self.setStyleSheet(
            f"""
            MasterViewCloseBar {{
                background-color: {c.notice_bg};
                border-bottom: 2px solid {c.notice_border};
                padding: 4px 8px;
            }}
            """
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(12)

        self.title_label = QLabel(safe_tr("幻灯片母版视图 — 在此定制全局母版排版与样式"), self)
        self.title_label.setFont(ui_font(10, bold=True))
        self.title_label.setStyleSheet(f"color: {c.notice_text};")
        layout.addWidget(self.title_label)

        layout.addStretch()

        self.btn_close = QToolButton(self)
        self.btn_close.setText(safe_tr("关闭母版视图"))
        self.btn_close.setFont(ui_font(9, bold=True))
        self.btn_close.setStyleSheet(
            f"""
            QToolButton {{
                background-color: {c.accent};
                color: {c.on_accent};
                border: 1px solid {c.accent_border};
                border-radius: 3px;
                padding: 4px 14px;
            }}
            QToolButton:hover {{
                background-color: {c.accent_hover};
            }}
            """
        )
        self.btn_close.clicked.connect(self.close_clicked)
        layout.addWidget(self.btn_close)

    def retranslate_ui(self) -> None:
        self.title_label.setText(safe_tr("幻灯片母版视图 — 在此定制全局母版排版与样式"))
        self.btn_close.setText(safe_tr("关闭母版视图"))


class SlideThumbnailList(QListWidget):
    """Left-pane thumbnail list: multi-selection, drag-and-drop reordering, keys.

    The list never moves its own items: a drop reports the selected rows and the
    row they go before, and the workspace moves the slides and rebuilds the list.
    """

    #: Rows being moved and the row (in the old order) they are dropped before.
    slides_dropped = Signal(list, int)
    delete_requested = Signal()
    duplicate_requested = Signal()

    _ITEM_MIME = "application/x-qabstractitemmodeldatalist"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.ListMode)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setIconSize(QSize(160, 90))
        self.setSpacing(6)
        c = current_ui_colors(self)
        self.setStyleSheet(
            f"""
            QListWidget {{
                background-color: {c.panel};
                border: none;
                padding: 4px;
            }}
            QListWidget::item {{
                background-color: {c.base};
                border: 1px solid {c.border};
                border-radius: 3px;
                padding: 4px;
                margin-bottom: 4px;
                color: {c.text};
                font-weight: bold;
            }}
            QListWidget::item:selected {{
                background-color: {c.selected_bg};
                border: 2px solid {c.accent};
                color: {c.text};
            }}
            QListWidget::item:hover {{
                border: 1px solid {c.muted};
            }}
            """
        )

    #: Room taken around each thumbnail by the list and item padding, borders,
    #: spacing and a possible vertical scroll bar.
    _THUMB_CHROME = 40

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._fit_icon_size()

    def _fit_icon_size(self) -> None:
        """Size thumbnails to the pane, so they are never cut off on the right."""
        width = max(64, min(240, self.width() - self._THUMB_CHROME))
        size = QSize(width, round(width * 9 / 16))
        if size != self.iconSize():
            self.setIconSize(size)

    def selected_rows(self) -> list[int]:
        """Selected rows in order; the current row when nothing is selected."""
        rows = sorted({idx.row() for idx in self.selectedIndexes()})
        if not rows and self.currentRow() >= 0:
            rows = [self.currentRow()]
        return rows

    def drop_row_at(self, pos: QPoint) -> int:
        """Row a drop at ``pos`` goes before: the upper half of an item drops above it."""
        index = self.indexAt(pos)
        if not index.isValid():
            return self.count()
        rect = self.visualRect(index)
        return index.row() if pos.y() < rect.center().y() else index.row() + 1

    def dropEvent(self, event: Any) -> None:
        mime = event.mimeData()
        if mime is None or not mime.hasFormat(self._ITEM_MIME):
            event.ignore()
            return
        rows = self.selected_rows()
        target = self.drop_row_at(event.position().toPoint())
        # Report the move and let the workspace rebuild the list; Qt must not move
        # (or delete) items itself, so the drop is accepted as no action.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        contiguous = rows == list(range(rows[0], rows[-1] + 1)) if rows else False
        if not rows or (contiguous and rows[0] <= target <= rows[-1] + 1):
            return
        self.slides_dropped.emit(rows, target)

    def keyPressEvent(self, event: Any) -> None:
        key = event.key()
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not mods:
            self.delete_requested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_D and mods == Qt.KeyboardModifier.ControlModifier:
            self.duplicate_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def _apply_outline_lines(
    text_body: TextBody | None, lines: list[tuple[int, str]] | list[str]
) -> TextBody:
    """Return ``text_body`` updated to show ``lines``, keeping existing formatting.

    Paragraph/run properties of the existing non-empty paragraphs are reused line by
    line, so editing one bullet in the outline does not reset fonts, levels or bullets.
    """
    norm_lines: list[tuple[int | None, str]] = [
        (item[0], item[1]) if isinstance(item, tuple) else (None, item) for item in lines
    ]
    if text_body is None:
        paras = [
            Paragraph(level=max(0, min(8, lvl or 0)), runs=[TextRun(text=txt)])
            for lvl, txt in norm_lines
        ]
        return TextBody(paragraphs=paras or [Paragraph()])
    existing = [p for p in text_body.paragraphs if p.to_plain_text().strip()]
    existing_norm = [
        (p.level if lvl is not None else None, p.to_plain_text().strip())
        for p, (lvl, _) in zip(existing, norm_lines, strict=False)
    ]
    if len(existing) == len(norm_lines) and existing_norm == norm_lines:
        return text_body

    new_paragraphs: list[Paragraph] = []
    for idx, (lvl, line) in enumerate(norm_lines):
        template = existing[idx] if idx < len(existing) else (existing[-1] if existing else None)
        if template is None:
            new_paragraphs.append(
                Paragraph(level=max(0, min(8, lvl or 0)), runs=[TextRun(text=line)])
            )
            continue
        para = copy.deepcopy(template)
        if lvl is not None:
            para.level = max(0, min(8, lvl))
        first_run = para.runs[0] if para.runs else TextRun()
        first_run.text = line
        para.runs = [first_run]
        new_paragraphs.append(para)

    updated = copy.copy(text_body)
    updated.paragraphs = new_paragraphs or [Paragraph()]
    return updated


_OUTLINE_INDENT = "    "

#: One parsed outline slide: (slide index or None for a new slide, title, bullets).
_OutlineEntry = tuple[int | None, str, list[tuple[int, str]]]


class OutlineEditorWidget(QWidget):
    """Left-pane slide text outline editor with bidirectional canvas sync.

    Each ``[n] title`` line maps to slide *n*; indented ``•`` lines are that slide's
    body bullets (four spaces per level). Edits are applied after a short pause and
    only to slides whose outline text changed. A line typed at the left margin becomes
    a new slide; removing a slide's ``[n]`` line deletes that slide only after the
    person confirms it.
    """

    slide_selected = Signal(int)
    content_changed = Signal()
    #: Slides were added, removed or reordered from the outline.
    structure_changed = Signal()

    EDIT_DEBOUNCE_MS = 300

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.presentation: Presentation | None = None
        self._is_syncing = False
        self.show_formatting: bool = True
        # (title, bullets) per slide as last shown, so a commit touches only changed slides.
        self._snapshot: list[tuple[str, tuple[tuple[int, str], ...]]] = []
        # Slide switches requested by caret moves are deferred to the event loop so the
        # slide canvas is never rebuilt while the outline is still delivering key events.
        self._pending_slide_index: int | None = None
        self._slide_select_timer = QTimer(self)
        self._slide_select_timer.setSingleShot(True)
        self._slide_select_timer.setInterval(0)
        self._slide_select_timer.timeout.connect(self._emit_pending_slide_selection)
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(self.EDIT_DEBOUNCE_MS)
        self._commit_timer.timeout.connect(self.flush_pending_edits)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.editor = QTextEdit(self)
        self.editor.setFont(ui_font(11))
        self.editor.setAcceptRichText(False)
        self.editor.setTabChangesFocus(False)
        self.editor.setPlaceholderText(safe_tr("在此处输入演示文稿大纲..."))
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.cursorPositionChanged.connect(self._on_cursor_changed)
        self.editor.installEventFilter(self)
        layout.addWidget(self.editor)

    # -- Model <-> text ------------------------------------------------------------

    @classmethod
    def _slide_outline(cls, slide: Slide) -> tuple[str, tuple[tuple[int, str], ...]]:
        title_sh = cls._title_shape(slide)
        title = title_sh.text.to_plain_text().strip() if title_sh and title_sh.text else ""
        title = " ".join(title.split())
        bullets: list[tuple[int, str]] = []
        body_sh = cls._body_shape(slide)
        if body_sh is not None and body_sh.text is not None:
            for para in body_sh.text.paragraphs:
                t = para.to_plain_text().strip()
                if t:
                    bullets.append((max(0, min(8, int(getattr(para, "level", 0) or 0))), t))
        return title, tuple(bullets)

    def reload(self, presentation: Presentation) -> None:
        """Reload presentation slides into the outline view."""
        self._commit_timer.stop()
        self.presentation = presentation
        self._is_syncing = True
        try:
            self._snapshot = [self._slide_outline(s) for s in presentation.slides]
            lines: list[str] = []
            for idx, (title, bullets) in enumerate(self._snapshot):
                lines.append(f"[{idx + 1}] {title}")
                for lvl, t in bullets:
                    lines.append(f"{_OUTLINE_INDENT * (lvl + 1)}• {t}")
            self.editor.setPlainText("\n".join(lines))
        finally:
            self._is_syncing = False

    def _reload_keep_caret(self) -> None:
        """Reload from the model, keeping the caret on the same line and column from the end."""
        if self.presentation is None:
            return
        cursor = self.editor.textCursor()
        block_num = cursor.blockNumber()
        from_end = cursor.block().length() - 1 - cursor.positionInBlock()
        self._is_syncing = True
        try:
            self.reload(self.presentation)
            block = self.editor.document().findBlockByNumber(block_num)
            if not block.isValid():
                block = self.editor.document().lastBlock()
            c = self.editor.textCursor()
            c.setPosition(block.position() + max(0, block.length() - 1 - from_end))
            self.editor.setTextCursor(c)
        finally:
            self._is_syncing = False

    def to_plain_text(self) -> str:
        return self.editor.toPlainText()

    def _parse_outline(self, text: str) -> list[_OutlineEntry]:
        n_slides = len(self.presentation.slides) if self.presentation else 0
        entries: list[_OutlineEntry] = []
        seen: set[int] = set()
        for raw in text.split("\n"):
            line = raw.replace("\t", _OUTLINE_INDENT)
            trimmed = line.strip()
            if not trimmed:
                continue
            header = self._parse_slide_header(trimmed)
            if header is not None:
                title = " ".join(trimmed[trimmed.index("]") + 1 :].split())
                slide_idx: int | None = header
                if not 0 <= header < n_slides or header in seen:
                    slide_idx = None
                else:
                    seen.add(header)
                entries.append((slide_idx, title, []))
                continue
            leading = len(line) - len(line.lstrip(" "))
            if leading == 0 and not trimmed.startswith("•"):
                # A line at the left margin is the title of a new slide.
                entries.append((None, " ".join(trimmed.split()), []))
                continue
            if not entries:
                continue
            level = max(0, min(8, (leading // len(_OUTLINE_INDENT)) - 1)) if leading else 0
            bullet = trimmed.lstrip("•").strip()
            if bullet:
                entries[-1][2].append((level, bullet))
        return entries

    def _add_placeholder(self, slide: Slide, ph_type: str) -> Shape | None:
        """Give ``slide`` a title or body placeholder laid out like the Title and Text layout."""
        if self.presentation is None:
            return None
        design = self.presentation.get_design_for_slide(slide)
        frame = next((f for f in layout_frames("text", design) if f["type"] == ph_type), None)
        if frame is None:
            return None
        shape = make_placeholder(frame, design)
        slide.shapes.append(shape)
        return shape

    def _apply_entry(self, slide: Slide, title: str, bullets: list[tuple[int, str]]) -> None:
        title_sh = self._title_shape(slide)
        if title_sh is None and title:
            title_sh = self._add_placeholder(slide, "title")
        if title_sh is not None:
            title_sh.text = _apply_outline_lines(title_sh.text, [title] if title else [])
        body_sh = self._body_shape(slide)
        if body_sh is None and bullets:
            body_sh = self._add_placeholder(slide, "body")
        if body_sh is not None:
            body_sh.text = _apply_outline_lines(body_sh.text, bullets)

    def _confirm_delete_slides(self, indices: list[int], merge: bool) -> bool:
        numbers = ", ".join(str(i + 1) for i in indices)
        text = (
            safe_tr("删除幻灯片 {0}？其中的要点将并入上一张幻灯片。").format(numbers)
            if merge
            else safe_tr("删除幻灯片 {0}？").format(numbers)
        )
        answer = QMessageBox.question(
            self,
            safe_tr("大纲"),
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def flush_typed_text(self) -> None:
        """Apply text still waiting for the typing pause, without asking anything.

        For a command, an agent's included, that is about to change the deck and
        redraw this pane. Text that would delete slides needs the person's answer,
        so then nothing is applied and the slides stay.
        """
        if not self._commit_timer.isActive() or self._is_syncing or not self.presentation:
            return
        entries = self._parse_outline(self.editor.toPlainText())
        kept = {entry[0] for entry in entries}
        if all(index in kept for index in range(len(self.presentation.slides))):
            self.flush_pending_edits()

    def flush_pending_edits(self) -> None:
        """Apply outline text edits to the slides now instead of after the pause."""
        self._commit_timer.stop()
        if self._is_syncing or not self.presentation:
            return
        slides = self.presentation.slides
        entries = self._parse_outline(self.editor.toPlainText())
        kept = [e[0] for e in entries if e[0] is not None]
        removed = [i for i in range(len(slides)) if i not in set(kept)]
        if removed and not self._confirm_delete_slides(removed, merge=True):
            self._reload_keep_caret()
            return
        if not entries:
            # A deck keeps at least one slide.
            self._reload_keep_caret()
            return

        changed = False
        new_order: list[Slide] = []
        for slide_idx, title, bullets in entries:
            if slide_idx is None:
                prev = new_order[-1] if new_order else None
                design = self.presentation.get_design_for_slide(prev)
                slide = create_slide("text", design)
                self._apply_entry(slide, title, bullets)
                changed = True
            else:
                slide = slides[slide_idx]
                snap = self._snapshot[slide_idx] if slide_idx < len(self._snapshot) else None
                if snap != (title, tuple(bullets)):
                    self._apply_entry(slide, title, bullets)
                    changed = True
            new_order.append(slide)

        structural = [id(s) for s in new_order] != [id(s) for s in slides]
        if structural:
            slides[:] = new_order
            self._reload_keep_caret()
            self.structure_changed.emit()
        elif changed:
            self._snapshot = [self._slide_outline(s) for s in slides]
        if changed or structural:
            self.content_changed.emit()

    def delete_slide_at_caret(self) -> bool:
        """Delete the slide whose ``[n]`` line holds the caret, after confirmation."""
        if not self.presentation:
            return False
        self.flush_pending_edits()
        idx = self._parse_slide_header(self.editor.textCursor().block().text())
        slides = self.presentation.slides
        if idx is None or not 0 <= idx < len(slides) or len(slides) <= 1:
            return False
        if not self._confirm_delete_slides([idx], merge=False):
            return False
        del slides[idx]
        self._reload_keep_caret()
        self.structure_changed.emit()
        self.content_changed.emit()
        return True

    def update_slide_title(self, slide_idx: int, new_title: str) -> None:
        """Update slide title shape and outline editor directly."""
        if not self.presentation or not (0 <= slide_idx < len(self.presentation.slides)):
            return
        self.flush_pending_edits()
        s = self.presentation.slides[slide_idx]
        title_sh = self._title_shape(s) or self._add_placeholder(s, "title")
        if title_sh is None:
            return
        title_sh.text = TextBody.from_plain_text(new_title)
        self.reload(self.presentation)
        self.content_changed.emit()

    @staticmethod
    def _title_shape(slide: Slide) -> Shape | None:
        return next(
            (
                sh
                for sh in slide.shapes
                if sh.placeholder and sh.placeholder.type in ("title", "ctrTitle")
            ),
            None,
        )

    @staticmethod
    def _body_shape(slide: Slide) -> Shape | None:
        return next(
            (
                sh
                for sh in slide.shapes
                if sh.placeholder
                and sh.type != "image"
                and sh.placeholder.type in ("body", "subTitle", "obj")
            ),
            None,
        )

    def _on_text_changed(self) -> None:
        if self._is_syncing or not self.presentation:
            return
        self._commit_timer.start()

    # -- Keys --------------------------------------------------------------------

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if obj is self.editor and event.type() == QEvent.Type.KeyPress:
            if self._handle_key(event):
                return True
        return super().eventFilter(obj, event)

    def _handle_key(self, event: Any) -> bool:
        key = event.key()
        cursor = self.editor.textCursor()
        block_text = cursor.block().text()
        is_header = self._parse_slide_header(block_text) is not None
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            # Tab demotes and Shift+Tab promotes; they never insert a tab character.
            if not is_header and block_text.strip():
                shift = key == Qt.Key.Key_Backtab or bool(
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                )
                self.flush_pending_edits()
                self.promote_demote_current(-1 if shift else 1)
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not is_header:
            stripped = block_text.lstrip(" \t")
            if stripped.startswith("•") and not cursor.hasSelection():
                # A new line after a bullet is another bullet at the same level.
                indent = block_text[: len(block_text) - len(stripped)]
                cursor.insertText("\n" + indent + "• ")
                return True
            return False
        if (
            key == Qt.Key.Key_Backspace
            and is_header
            and not cursor.hasSelection()
            and cursor.positionInBlock() == 0
            and cursor.blockNumber() > 0
        ):
            self.delete_slide_at_caret()
            return True
        return False

    @staticmethod
    def _parse_slide_header(text: str) -> int | None:
        trimmed = text.strip()
        if trimmed.startswith("[") and "]" in trimmed:
            try:
                return int(trimmed[1 : trimmed.index("]")]) - 1
            except ValueError:
                return None
        return None

    def _current_slide_and_para(self) -> tuple[int | None, int | None]:
        """Return (slide_index, non_empty_body_para_index) for the caret position."""
        block = self.editor.textCursor().block()
        header_idx = self._parse_slide_header(block.text())
        if header_idx is not None:
            return header_idx, None
        para_offset = 0
        probe = block.previous()
        while probe.isValid():
            hdr = self._parse_slide_header(probe.text())
            if hdr is not None:
                return hdr, para_offset
            if probe.text().strip().lstrip("•").strip():
                para_offset += 1
            probe = probe.previous()
        return None, None

    def promote_demote_current(self, delta: int) -> bool:
        """Adjust indentation level of the body bullet under the outline caret."""
        if not self.presentation:
            return False
        self.flush_pending_edits()
        slide_idx, para_idx = self._current_slide_and_para()
        if (
            slide_idx is None
            or para_idx is None
            or not 0 <= slide_idx < len(self.presentation.slides)
        ):
            return False
        body_sh = self._body_shape(self.presentation.slides[slide_idx])
        if body_sh is None or body_sh.text is None:
            return False
        non_empty = [p for p in body_sh.text.paragraphs if p.to_plain_text().strip()]
        if not 0 <= para_idx < len(non_empty):
            return False
        target_para = non_empty[para_idx]
        new_level = max(0, min(8, int(getattr(target_para, "level", 0) or 0) + delta))
        if new_level == target_para.level:
            return False
        target_para.level = new_level
        block_num = self.editor.textCursor().blockNumber()
        self.reload(self.presentation)
        target_block = self.editor.document().findBlockByNumber(block_num)
        if target_block.isValid():
            c = self.editor.textCursor()
            c.setPosition(target_block.position())
            self.editor.setTextCursor(c)
        self.content_changed.emit()
        return True

    def move_current_paragraph(self, direction: int) -> bool:
        """Move the body bullet under the outline caret up (-1) or down (+1)."""
        from atboffice.modules.presentation.tools.outline_ops import move_paragraph

        if not self.presentation:
            return False
        self.flush_pending_edits()
        slide_idx, para_idx = self._current_slide_and_para()
        if (
            slide_idx is None
            or para_idx is None
            or not 0 <= slide_idx < len(self.presentation.slides)
        ):
            return False
        body_sh = self._body_shape(self.presentation.slides[slide_idx])
        if body_sh is None or body_sh.text is None:
            return False
        non_empty_indices = [
            i for i, p in enumerate(body_sh.text.paragraphs) if p.to_plain_text().strip()
        ]
        if not 0 <= para_idx < len(non_empty_indices):
            return False
        actual_idx = non_empty_indices[para_idx]
        new_actual = move_paragraph(body_sh.text, actual_idx, direction)
        if new_actual is None:
            return False
        block_num = self.editor.textCursor().blockNumber() + (1 if direction > 0 else -1)
        self.reload(self.presentation)
        target_block = self.editor.document().findBlockByNumber(max(0, block_num))
        if target_block.isValid():
            c = self.editor.textCursor()
            c.setPosition(target_block.position())
            self.editor.setTextCursor(c)
        self.content_changed.emit()
        return True

    def _on_cursor_changed(self) -> None:
        if self._is_syncing or not self.presentation:
            return
        block = self.editor.textCursor().block()
        while block.isValid():
            num = self._parse_slide_header(block.text())
            if num is not None:
                if 0 <= num < len(self.presentation.slides):
                    self._pending_slide_index = num
                    self._slide_select_timer.start()
                return
            block = block.previous()

    def _emit_pending_slide_selection(self) -> None:
        num = self._pending_slide_index
        self._pending_slide_index = None
        if num is None or not self.presentation or not 0 <= num < len(self.presentation.slides):
            return
        self.slide_selected.emit(num)


class SpeakerNotesPane(QWidget):
    """Bottom-split speaker notes pane with double-way binding."""

    notes_changed = Signal(str)

    # lectern/index.html: `.notes { height: 92px }`, `.notes-in { padding: 6px 10px;
    # font: 12px Arial }` with a plain placeholder and no caption or frame.
    DEFAULT_HEIGHT = 92

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_syncing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Kept for accessibility/compatibility; the notes area itself carries no caption.
        self.title_label = QLabel(safe_tr("演讲者备注:"), self)
        self.title_label.setVisible(False)

        self.editor = QTextEdit(self)
        self.editor.setAccessibleName(safe_tr("演讲者备注"))
        self.editor.setFont(ui_font())
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.setViewportMargins(10, 6, 10, 6)
        c = current_ui_colors(self)
        self.editor.setStyleSheet(f"QTextEdit {{ background: {c.base}; }}")
        self.editor.setPlaceholderText(safe_tr("Click to add notes"))
        self.editor.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.editor)

    def set_plain_text(self, text: str, emit_signal: bool = True) -> None:
        if not emit_signal:
            self._is_syncing = True
            try:
                self.editor.setPlainText(text)
            finally:
                self._is_syncing = False
        else:
            self.editor.setPlainText(text)

    def to_plain_text(self) -> str:
        return self.editor.toPlainText()

    def _on_text_changed(self) -> None:
        if not self._is_syncing:
            self.notes_changed.emit(self.editor.toPlainText())

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.DEFAULT_HEIGHT)

    def retranslate_ui(self) -> None:
        self.title_label.setText(safe_tr("演讲者备注:"))
        self.editor.setAccessibleName(safe_tr("演讲者备注"))
        self.editor.setPlaceholderText(safe_tr("Click to add notes"))


class SlideLayoutPane(QWidget):
    """Right task pane: Slide Layout (21 PowerPoint 2003 layouts)."""

    layout_applied = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.layout_cards: dict[str, QToolButton] = {}
        self._init_ui()

    def _init_ui(self) -> None:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Group layouts
        groups: dict[str, list[LayoutInfo]] = {}
        for layout_info in LAYOUTS:
            groups.setdefault(layout_info.group, []).append(layout_info)

        group_names = {
            "Text Layouts": safe_tr("文本版式:"),
            "Content Layouts": safe_tr("内容版式:"),
            "Text and Content Layouts": safe_tr("文本与内容版式:"),
            "Other Layouts": safe_tr("其他版式:"),
        }

        c = current_ui_colors(self)
        for grp_key, grp_layouts in groups.items():
            lbl = QLabel(group_names.get(grp_key, grp_key), self)
            lbl.setFont(ui_font(9, bold=True))
            lbl.setStyleSheet(f"color: {c.text}; margin-top: 4px;")
            layout.addWidget(lbl)

            grid_widget = QWidget()
            grid_layout = QHBoxLayout(grid_widget)
            grid_layout.setContentsMargins(0, 0, 0, 0)
            grid_layout.setSpacing(6)

            card_col = QVBoxLayout()
            card_col.setSpacing(6)

            for layout_item in grp_layouts:
                btn = QToolButton(self)
                btn.setText(safe_tr(layout_item.name))
                btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                btn.setIconSize(QSize(64, 48))
                btn.setIcon(self._create_layout_icon(layout_item.key))
                btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                btn.setStyleSheet(
                    f"""
                    QToolButton {{
                        background-color: {c.base};
                        border: 1px solid {c.border};
                        border-radius: 2px;
                        padding: 4px;
                        font-size: 10px;
                    }}
                    QToolButton:hover {{
                        background-color: {c.hover_bg};
                        border: 1px solid {c.accent};
                    }}
                    """
                )
                key = layout_item.key
                btn.clicked.connect(lambda checked=False, k=key: self.apply_layout(k))
                self.layout_cards[key] = btn
                layout.addWidget(btn)

        layout.addStretch()
        scroll.setWidget(container)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

    def _create_layout_icon(self, key: str) -> QIcon:
        pix = QPixmap(64, 48)
        pix.fill(QColor("#FFFFFF"))
        painter = QPainter(pix)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(QPen(QColor("#B0B0B0"), 1.0))
            painter.drawRect(0, 0, 63, 47)

            if not hasattr(self, "_cached_design"):
                self._cached_design = build_design("default", 64.0, 48.0)
            frames = layout_frames(key, self._cached_design)
            for f in frames:
                fx = float(f.get("x", 0))
                fy = float(f.get("y", 0))
                fw = float(f.get("w", 20))
                fh = float(f.get("h", 10))
                ftype = f.get("type", "")
                if ftype in ("title", "ctrTitle"):
                    painter.fillRect(QRectF(fx, fy, fw, fh), QColor("#7A7A7A"))
                elif ftype == "body":
                    painter.fillRect(QRectF(fx, fy, fw, fh), QColor("#A8A8A8"))
                else:
                    painter.setPen(QPen(QColor("#2B579A"), 1.0, Qt.DashLine))
                    painter.drawRect(QRectF(fx, fy, fw, fh))
        finally:
            painter.end()
        return QIcon(pix)

    def apply_layout(self, key: str) -> None:
        self.layout_applied.emit(key)


class SlideDesignPane(QWidget):
    """Right task pane: Slide Design (15 PowerPoint 2003 design templates)."""

    design_applied = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.design_cards: dict[str, QToolButton] = {}
        self._init_ui()

    def _init_ui(self) -> None:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        lbl = QLabel(safe_tr("可供使用的设计模板:"), self)
        lbl.setFont(ui_font(9, bold=True))
        c = current_ui_colors(self)
        lbl.setStyleSheet(f"color: {c.text};")
        layout.addWidget(lbl)

        for d in DESIGNS:
            btn = QToolButton(self)
            btn.setText(safe_tr(d.name))
            btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            btn.setIconSize(QSize(40, 28))
            btn.setIcon(self._create_design_icon(d.key))
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.setStyleSheet(
                f"""
                QToolButton {{
                    background-color: {c.base};
                    border: 1px solid {c.border};
                    border-radius: 2px;
                    padding: 4px;
                    font-size: 11px;
                    text-align: left;
                }}
                QToolButton:hover {{
                    background-color: {c.hover_bg};
                    border: 1px solid {c.accent};
                }}
                """
            )
            key = d.key
            btn.clicked.connect(lambda checked=False, k=key: self.apply_design(k))
            self.design_cards[key] = btn
            layout.addWidget(btn)

        layout.addStretch()
        scroll.setWidget(container)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)

    def _create_design_icon(self, key: str) -> QIcon:
        pix = QPixmap(40, 28)
        d = build_design(key, 40.0, 28.0)
        pix.fill(QColor(d.colors.lt1))
        painter = QPainter(pix)
        try:
            painter.fillRect(QRectF(0, 0, 40, 10), QColor(d.colors.accent1))
            painter.fillRect(QRectF(4, 14, 20, 4), QColor(d.colors.dk1))
            painter.fillRect(QRectF(4, 20, 32, 3), QColor(d.colors.accent2))
            painter.setPen(QColor("#A0A0A0"))
            painter.drawRect(0, 0, 39, 27)
        finally:
            painter.end()
        return QIcon(pix)

    def apply_design(self, key: str) -> None:
        self.design_applied.emit(key)


class LecternTaskPane(QWidget):
    """Right-side multi-function collapsible task pane with history navigation."""

    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.panes: dict[str, QWidget] = {}
        self.pane_titles: dict[str, str] = {}
        self.current_pane_id: str = ""
        self._history: list[str] = []
        self._history_index: int = -1

        self.setMinimumWidth(220)
        self.setMaximumWidth(360)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header
        header = QFrame(self)
        c = current_ui_colors(self)
        header.setStyleSheet(f"background-color: {c.panel}; border-bottom: 1px solid {c.border};")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(4, 4, 4, 4)
        header_layout.setSpacing(2)

        self.btn_back = QToolButton(header)
        self.btn_back.setText("<")
        self.btn_back.setToolTip(safe_tr("后退"))
        self.btn_back.clicked.connect(self.go_back)
        header_layout.addWidget(self.btn_back)

        self.btn_fwd = QToolButton(header)
        self.btn_fwd.setText(">")
        self.btn_fwd.setToolTip(safe_tr("前进"))
        self.btn_fwd.clicked.connect(self.go_forward)
        header_layout.addWidget(self.btn_fwd)

        self.title_button = QToolButton(header)
        self.title_button.setText(safe_tr("幻灯片版式"))
        self.title_button.setPopupMode(QToolButton.InstantPopup)
        self.title_button.setStyleSheet("font-weight: bold; border: none; padding: 2px 6px;")
        header_layout.addWidget(self.title_button, 1)

        self.menu = QMenu(self.title_button)
        self.title_button.setMenu(self.menu)
        self.title_button.clicked.connect(self.title_button.showMenu)

        self.btn_close = QToolButton(header)
        self.btn_close.setText("×")
        self.btn_close.setToolTip(safe_tr("关闭任务窗格"))
        self.btn_close.clicked.connect(self.close_pane)
        header_layout.addWidget(self.btn_close)

        main_layout.addWidget(header)

        # Stacked body
        self.stack = QStackedWidget(self)
        main_layout.addWidget(self.stack)

        self._update_nav_buttons()

    def register_pane(self, pane_id: str, title: str, widget: QWidget) -> None:
        self.panes[pane_id] = widget
        self.pane_titles[pane_id] = title
        self.stack.addWidget(widget)

        action = self.menu.addAction(title)
        action.triggered.connect(lambda checked=False, pid=pane_id: self.show_pane(pid))

    def get_pane(self, pane_id: str) -> QWidget | None:
        return self.panes.get(pane_id)

    def show_pane(self, pane_id: str) -> None:
        if pane_id not in self.panes:
            return
        if self._history_index == -1 or self._history[self._history_index] != pane_id:
            self._history = self._history[: self._history_index + 1]
            self._history.append(pane_id)
            self._history_index = len(self._history) - 1

        self.current_pane_id = pane_id
        widget = self.panes[pane_id]
        self.stack.setCurrentWidget(widget)

        title = self.pane_titles.get(pane_id, safe_tr("任务窗格"))
        self.title_button.setText(title)
        self.show()
        self._update_nav_buttons()

    def go_back(self) -> None:
        if self._history_index > 0:
            self._history_index -= 1
            pane_id = self._history[self._history_index]
            self.current_pane_id = pane_id
            self.stack.setCurrentWidget(self.panes[pane_id])
            title = self.pane_titles.get(pane_id, safe_tr("任务窗格"))
            self.title_button.setText(title)
            self._update_nav_buttons()

    def go_forward(self) -> None:
        if self._history_index < len(self._history) - 1:
            self._history_index += 1
            pane_id = self._history[self._history_index]
            self.current_pane_id = pane_id
            self.stack.setCurrentWidget(self.panes[pane_id])
            title = self.pane_titles.get(pane_id, safe_tr("任务窗格"))
            self.title_button.setText(title)
            self._update_nav_buttons()

    def close_pane(self) -> None:
        self.hide()
        self.closed.emit()

    def _update_nav_buttons(self) -> None:
        self.btn_back.setEnabled(self._history_index > 0)
        self.btn_fwd.setEnabled(self._history_index < len(self._history) - 1)


class DegradedLoadBanner(QFrame):
    """Non-blocking top banner notifying the user when parts opened in degraded mode."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._warnings: list[LoadWarning] = []
        self.setObjectName("degradedLoadBanner")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        c = current_ui_colors(self)
        self.setStyleSheet(
            f"#degradedLoadBanner {{ background-color: {c.notice_bg}; "
            f"border-bottom: 1px solid {c.notice_border}; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(8)

        self.summary_label = QLabel(self)
        self.summary_label.setStyleSheet(f"color: {c.notice_text}; font-weight: 500;")
        layout.addWidget(self.summary_label, 1)

        self.details_btn = QPushButton(self)
        self.details_btn.setFlat(True)
        self.details_btn.clicked.connect(self._on_details_clicked)
        layout.addWidget(self.details_btn)

        self.close_btn = QPushButton(self)
        self.close_btn.setFlat(True)
        self.close_btn.clicked.connect(self._on_close_clicked)
        layout.addWidget(self.close_btn)

        self.retranslate_ui()
        self.hide()

    def set_warnings(self, warnings: list[LoadWarning] | None) -> None:
        """Display banner when warnings exist, or hide cleanly when empty."""
        self._warnings = list(warnings or [])
        if not self._warnings:
            self.hide()
            return
        self._refresh_text()
        self.show()

    def _refresh_text(self) -> None:
        template = safe_tr("已打开文稿，有 {count} 个元素因格式异常按降级模式显示")
        self.summary_label.setText(template.format(count=len(self._warnings)))
        self.details_btn.setText(safe_tr("查看详情"))
        self.close_btn.setText(safe_tr("关闭"))

    def _on_details_clicked(self) -> None:
        max_items = 50
        lines = [f"[{w.scope}] {w.location}: {w.message}" for w in self._warnings[:max_items]]
        if len(self._warnings) > max_items:
            more_tpl = safe_tr("……另有 {rest} 条未展开显示")
            lines.append(more_tpl.format(rest=len(self._warnings) - max_items))
        QMessageBox.information(
            self,
            safe_tr("降级模式详情"),
            "\n".join(lines),
        )

    def _on_close_clicked(self) -> None:
        self.hide()

    def retranslate_ui(self) -> None:
        """Retranslate banner text using active locale."""
        self._refresh_text()


class LecternWorkspace(QWidget):
    """Complete three-pane workspace implementation for Lectern."""

    slide_changed = Signal(int)
    #: The presentation was edited in the workspace; the argument names the kind
    #: of edit ("canvas", "notes", "outline", "move_slide", "handout_master", "notes_master").
    content_edited = Signal(str)
    view_mode_changed = Signal(str)
    #: Sends a ``lectern.*`` command for the hosting window (issue 711); set by the
    #: window so pane edits take the same path as an agent's edit.
    command_runner: Callable[[str, dict[str, Any]], Any] | None = None

    def __init__(
        self,
        presentation: Presentation | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.presentation = presentation or Presentation()
        self.current_slide_index: int = 0
        self._view_mode: str = "normal"
        self.master_kind: str = "slide"
        self.master_slide: Slide | None = None
        # Hosts that provide their own task pane dock (LecternWindow) turn this off
        self.use_embedded_task_pane: bool = True
        self.show_grid: bool = False
        self.view_color_mode: str = "color"
        self._thumb_load_gen: int = 0

        self._init_ui()
        self.load_presentation(self.presentation)
        self.retranslate_ui()

    @property
    def current_slide(self) -> Slide:
        if self.presentation.slides and 0 <= self.current_slide_index < len(
            self.presentation.slides
        ):
            return self.presentation.slides[self.current_slide_index]
        return Slide(id="empty_slide")

    def _init_ui(self) -> None:
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Main horizontal splitter (Left, Center, Right)
        self.main_splitter = QSplitter(Qt.Horizontal, self)
        root_layout.addWidget(self.main_splitter)

        # 1. Left Navigation Pane (Tabs: Slides, Outline)
        self.left_pane = QTabWidget(self.main_splitter)
        self.left_pane.setMinimumWidth(180)
        self.left_pane.setMaximumWidth(320)

        self.thumbnail_list = SlideThumbnailList(self.left_pane)
        self.thumbnail_list.currentRowChanged.connect(self._on_thumbnail_clicked)
        self.thumbnail_list.slides_dropped.connect(self._on_pane_slides_dropped)
        self.thumbnail_list.delete_requested.connect(self._on_pane_delete)
        self.thumbnail_list.duplicate_requested.connect(self._on_pane_duplicate)
        self.thumbnail_list.customContextMenuRequested.connect(self._show_slides_pane_menu)
        self.left_pane.addTab(self.thumbnail_list, safe_tr("幻灯片"))

        self.outline_editor = OutlineEditorWidget(self.left_pane)
        self.outline_editor.slide_selected.connect(self.set_current_slide_index)
        self.outline_editor.content_changed.connect(self._on_outline_content_changed)
        self.outline_editor.structure_changed.connect(self._on_outline_structure_changed)
        self.left_pane.addTab(self.outline_editor, safe_tr("大纲"))

        self.main_splitter.addWidget(self.left_pane)

        # 2. Center Area (Vertical Splitter in Center Stack: Canvas + Notes vs Sorter)
        self.center_stack = QStackedWidget(self.main_splitter)

        self.center_normal_widget = QWidget(self.center_stack)
        center_normal_layout = QVBoxLayout(self.center_normal_widget)
        center_normal_layout.setContentsMargins(0, 0, 0, 0)
        center_normal_layout.setSpacing(0)

        self.degraded_banner = DegradedLoadBanner(self.center_normal_widget)
        self.degraded_banner.hide()
        center_normal_layout.addWidget(self.degraded_banner)

        self.master_close_bar = MasterViewCloseBar(self.center_normal_widget)
        self.master_close_bar.close_clicked.connect(self.exit_master_view)
        self.master_close_bar.hide()
        center_normal_layout.addWidget(self.master_close_bar)

        self.center_splitter = QSplitter(Qt.Vertical, self.center_normal_widget)

        current_slide = self.presentation.slides[0] if self.presentation.slides else None
        self.scene = SlideScene(
            slide=current_slide,
            slide_width=self.presentation.w,
            slide_height=self.presentation.h,
            presentation=self.presentation,
            parent=self,
        )
        self.canvas_view = SlideCanvasView(scene=self.scene, parent=self.center_splitter)
        self.scene.contentEdited.connect(lambda: self.content_edited.emit("canvas"))
        self.scene.nudged.connect(lambda: self.content_edited.emit("nudge"))
        self.center_splitter.addWidget(self.canvas_view)

        self.notes_pane = SpeakerNotesPane(self.center_splitter)
        self.notes_pane.notes_changed.connect(self._on_notes_changed)
        self.notes_pane.setMinimumHeight(60)
        self.center_splitter.addWidget(self.notes_pane)

        # The slide area takes all extra space; notes keep their 92px default (5px handle).
        self.center_splitter.setHandleWidth(5)
        self.center_splitter.setStretchFactor(0, 1)
        self.center_splitter.setStretchFactor(1, 0)

        center_normal_layout.addWidget(self.center_splitter)
        self.center_stack.addWidget(self.center_normal_widget)

        from atboffice.modules.presentation.views.master_view import (
            HandoutMasterView,
            NotesMasterView,
            SlideMasterView,
        )
        from atboffice.modules.presentation.views.notes_view import NotesPageView
        from atboffice.modules.presentation.views.sorter_view import SlideSorterView

        self.sorter_view = SlideSorterView(presentation=self.presentation, parent=self.center_stack)
        self.sorter_view.slide_selected.connect(self.set_current_slide_index)
        self.sorter_view.slide_double_clicked.connect(self._on_sorter_slide_double_clicked)
        self.sorter_view.slides_reordered.connect(self._on_sorter_slides_reordered)
        self.sorter_view.content_edited.connect(self._on_sorter_content_edited)
        self.center_stack.addWidget(self.sorter_view)

        self.notes_view = NotesPageView(presentation=self.presentation, parent=self.center_stack)
        self.notes_view.notes_changed.connect(self._on_notes_view_changed)
        self.notes_view.slide_navigated.connect(self._on_notes_slide_navigated)
        self.center_stack.addWidget(self.notes_view)

        self.master_view = SlideMasterView(
            presentation=self.presentation, parent=self.center_stack, scene=self.scene
        )
        self.master_view.close_requested.connect(self.exit_master_view)
        self.master_view.master_changed.connect(self._on_master_view_kind_changed)
        self.center_stack.addWidget(self.master_view)

        self.handout_master_view = HandoutMasterView(
            presentation=self.presentation, parent=self.center_stack
        )
        self.handout_master_view.close_requested.connect(lambda: self.set_view_mode("normal"))
        self.handout_master_view.master_edited.connect(
            lambda: self.content_edited.emit("handout_master")
        )
        self.center_stack.addWidget(self.handout_master_view)

        self.notes_master_view = NotesMasterView(
            presentation=self.presentation, parent=self.center_stack
        )
        self.notes_master_view.close_requested.connect(lambda: self.set_view_mode("normal"))
        self.notes_master_view.master_edited.connect(
            lambda: self.content_edited.emit("notes_master")
        )
        self.center_stack.addWidget(self.notes_master_view)

        self.main_splitter.addWidget(self.center_stack)

        # 3. Right Task Pane
        self.task_pane = LecternTaskPane(self.main_splitter)
        self.layout_pane = SlideLayoutPane(self.task_pane)
        self.layout_pane.layout_applied.connect(self.apply_layout)
        self.task_pane.register_pane("layout", safe_tr("幻灯片版式"), self.layout_pane)

        self.design_pane = SlideDesignPane(self.task_pane)
        self.design_pane.design_applied.connect(self.apply_design)
        self.task_pane.register_pane("design", safe_tr("幻灯片设计"), self.design_pane)

        from atboffice.modules.presentation.views.transition_pane import SlideTransitionPane

        self.transition_pane = SlideTransitionPane(self.task_pane)
        self.transition_pane.set_presentation(self.presentation)
        self.transition_pane.set_slide(current_slide)
        self.transition_pane.transitionChanged.connect(self._on_transition_changed)
        self.transition_pane.applyToAllRequested.connect(self._on_apply_transition_to_all)
        self.transition_pane.slideshowRequested.connect(
            lambda: self.start_slideshow(from_current=True)
        )
        self.transition_pane.previewRequested.connect(self.preview_transition)
        self.task_pane.register_pane("transition", safe_tr("幻灯片切换"), self.transition_pane)

        from atboffice.modules.presentation.views.animation_pane import AnimationPane

        self.animation_pane = AnimationPane(self.task_pane)
        self.animation_pane.set_slide(current_slide)
        self.animation_pane.animationAdded.connect(self._on_animation_edited)
        self.animation_pane.animationRemoved.connect(self._on_animation_edited)
        self.animation_pane.animationModified.connect(self._on_animation_edited)
        self.animation_pane.animationReordered.connect(self._on_animation_edited)
        self.animation_pane.shapeSelectionRequested.connect(self._on_anim_shape_selection_requested)
        self.animation_pane.slideshowRequested.connect(
            lambda: self.start_slideshow(from_current=True)
        )
        self.animation_pane.playRequested.connect(self.preview_animations)
        self.task_pane.register_pane("customAnim", safe_tr("自定义动画"), self.animation_pane)

        from atboffice.modules.presentation.smartart.text_pane import SmartArtTextPane

        self.smartart_pane = SmartArtTextPane(self.task_pane)
        self.smartart_pane.diagram_changed.connect(self._on_smartart_diagram_changed)
        self.smartart_pane.converted_to_shapes.connect(self._on_smartart_converted_to_shapes)
        self.task_pane.register_pane("smartart", safe_tr("智能图示设计"), self.smartart_pane)

        self.scene.selectionChangedCustom.connect(self._on_canvas_selection_changed)

        self.task_pane.show_pane("layout")
        self.main_splitter.addWidget(self.task_pane)

        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 5)
        self.main_splitter.setStretchFactor(2, 2)

        self._active_slideshow: Any | None = None

        # Presentation shortcuts (F5: from start, Shift+F5: from current)
        self._shortcut_f5 = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self._shortcut_f5.activated.connect(lambda: self.start_slideshow(from_current=False))
        self._shortcut_shift_f5 = QShortcut(QKeySequence("Shift+F5"), self)
        self._shortcut_shift_f5.activated.connect(lambda: self.start_slideshow(from_current=True))

    def set_own_shortcuts_enabled(self, enabled: bool) -> None:
        """Turn off F5 / Shift+F5 when a window's actions already provide them."""
        self._shortcut_f5.setEnabled(enabled)
        self._shortcut_shift_f5.setEnabled(enabled)

    def load_presentation(self, presentation: Presentation) -> None:
        """Load presentation document and update all panes."""
        shown_design = self._master_design_shown() if self._view_mode == "master" else None
        self.presentation = presentation
        self.current_slide_index = 0

        self.scene.presentation = presentation
        self.scene.set_slide_size(presentation.w, presentation.h)

        if hasattr(self, "transition_pane"):
            self.transition_pane.set_presentation(presentation)

        self._refresh_thumbnails()
        self.outline_editor.reload(presentation)
        self._refresh_active_slide()

        if hasattr(self, "sorter_view"):
            self.sorter_view.load_presentation(presentation)
        if hasattr(self, "notes_view"):
            self.notes_view.load_presentation(presentation)
        if hasattr(self, "master_view"):
            self.master_view.load_presentation(presentation)
            if self._view_mode == "master":
                # The canvas is shared: go on showing the master, not the current slide.
                self.master_view.show_master(shown_design, self.master_kind)
                self.master_slide = self.master_view.master_slide
        if hasattr(self, "handout_master_view"):
            self.handout_master_view.load_presentation(presentation)
        if hasattr(self, "notes_master_view"):
            self.notes_master_view.load_presentation(presentation)
        if hasattr(self, "degraded_banner"):
            self.degraded_banner.set_warnings(getattr(presentation, "load_warnings", []))

    def _master_design_shown(self) -> str | None:
        return getattr(getattr(self, "master_view", None), "active_design_id", None)

    def refresh_from_model(self, slide_index: int | None = None) -> None:
        """Redraw every pane from the deck after it changed outside the view (issue 707).

        The deck object stays the same, so the window's history is not reset;
        the current slide is kept, or moved to ``slide_index`` when given.
        """
        index = self.current_slide_index if slide_index is None else slide_index
        self.load_presentation(self.presentation)
        if self.presentation.slides:
            self.set_current_slide_index(index)

    def set_current_slide_index(self, index: int) -> None:
        """Switch active slide shown in canvas and notes."""
        if not self.presentation.slides:
            return
        clamped = max(0, min(index, len(self.presentation.slides) - 1))
        # In master view the canvas shows the master, whichever slide is current.
        stale = self._view_mode != "master" and self.scene.slide != self.current_slide
        if self.current_slide_index != clamped or stale:
            self.current_slide_index = clamped
            self._refresh_active_slide()
            # Sync thumbnail list selection
            if self.thumbnail_list.currentRow() != clamped:
                self.thumbnail_list.setCurrentRow(clamped)
            if hasattr(self, "notes_view"):
                self.notes_view.set_current_slide_index(clamped)
            self.slide_changed.emit(clamped)

    def set_current_slide(self, index: int) -> None:
        """Alias for set_current_slide_index."""
        self.set_current_slide_index(index)

    def start_slideshow(
        self,
        from_current: bool = False,
        fullscreen: bool = False,
    ) -> Any | None:
        """Launch the presentation in fullscreen or windowed SlideShowView."""
        if not self.presentation.slides:
            return None
        from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView

        start_idx = self.current_slide_index if from_current else 0
        show_view = SlideShowView(
            presentation=self.presentation,
            start_slide_index=start_idx,
            fullscreen=fullscreen,
        )
        show_view.slideChanged.connect(self.set_current_slide_index)
        if hasattr(show_view, "inkSaved"):
            show_view.inkSaved.connect(self._on_slideshow_ink_saved)
        self._active_slideshow = show_view
        show_view.show()
        if getattr(self.presentation.show, "presenter_view", False) and hasattr(
            show_view, "show_presenter_view"
        ):
            show_view.show_presenter_view()
        return show_view

    def _on_slideshow_ink_saved(self) -> None:
        self._refresh_active_slide()
        self._refresh_thumbnails()
        self.content_edited.emit("ink")

    def start_rehearsal(
        self, fullscreen: bool = True, from_current: bool = False, **kwargs: Any
    ) -> Any | None:
        """Slide Show > Rehearse Timings: a show with the timing HUD from slide 1."""
        from atboffice.modules.presentation.slideshow.rehearsal import attach_rehearsal

        show = self.start_slideshow(from_current=from_current, fullscreen=fullscreen)
        if show is None:
            return None
        return attach_rehearsal(show, self.presentation, **kwargs)

    def load_slide(self, slide: Slide) -> None:
        """Switch active slide by reference."""
        for i, s in enumerate(self.presentation.slides):
            if s.id == slide.id:
                self.set_current_slide_index(i)
                return

    def navigate_comment(self, direction: int = 1) -> tuple[int, Comment] | None:
        """Jump to next (direction=1) or previous (direction=-1) comment in presentation."""
        all_cms = self.presentation.all_comments()
        if not all_cms:
            return None

        cur_slide_idx = self.current_slide_index
        target_idx = 0
        found = False
        for i, (s_idx, _) in enumerate(all_cms):
            if s_idx == cur_slide_idx:
                target_idx = (i + direction) % len(all_cms)
                found = True
                break
            elif s_idx > cur_slide_idx and direction > 0:
                target_idx = i
                found = True
                break

        if not found:
            target_idx = 0 if direction > 0 else len(all_cms) - 1

        target_slide_idx, target_cm = all_cms[target_idx]
        if target_slide_idx != self.current_slide_index:
            self.set_current_slide_index(target_slide_idx)

        # Highlight and focus the comment marker
        for marker in self.scene.get_comment_markers():
            if marker.comment.id == target_cm.id:
                marker.setSelected(True)
                self.canvas_view.ensureVisible(marker)
                self.canvas_view.show_comment_card(target_cm)
                break

        return (target_slide_idx, target_cm)

    def move_slide(self, from_idx: int, to_idx: int) -> None:
        """Reorder slides within the presentation."""
        self.presentation.move_slide(from_idx, to_idx)
        self._refresh_thumbnails()
        self.outline_editor.reload(self.presentation)
        self.set_current_slide_index(to_idx)
        self.content_edited.emit("move_slide")

    # -- Slide commands (Insert > New Slide / Duplicate Slide, Edit > Delete Slide) ----

    def _selected_slide_indices(self) -> list[int]:
        """Slides the slide commands act on: the sorter selection, else the current slide."""
        count = len(self.presentation.slides)
        if self._view_mode == "sorter":
            picked = sorted(i for i in self.sorter_view.get_selected_indices() if 0 <= i < count)
            if picked:
                return picked
        elif self._view_mode == "normal":
            # Slides pane multi-selection counts while it still holds the current slide.
            rows = [r for r in self.thumbnail_list.selected_rows() if 0 <= r < count]
            if len(rows) > 1 and self.current_slide_index in rows:
                return rows
        if count and 0 <= self.current_slide_index < count:
            return [self.current_slide_index]
        return []

    def _after_slide_list_change(self, index: int, kind: str, selected: list[int]) -> None:
        """Refresh every pane after slides were inserted or removed, then report the edit."""
        self._refresh_thumbnails()
        self.outline_editor.reload(self.presentation)
        if self.presentation.slides:
            self.set_current_slide_index(index)
        else:
            self.current_slide_index = 0
            self._refresh_active_slide()
        if self._view_mode == "sorter":
            self.sorter_view.load_presentation(self.presentation)
            self.sorter_view.set_selected_indices(selected)
        else:
            self._select_thumbnail_rows(selected)
        self.content_edited.emit(kind)

    def _select_thumbnail_rows(self, rows: list[int]) -> None:
        """Select ``rows`` in the Slides pane, keeping the current slide's row current."""
        lst = self.thumbnail_list
        valid = [r for r in rows if 0 <= r < lst.count()]
        if len(valid) < 2:
            return
        blocked = lst.blockSignals(True)
        for r in valid:
            item = lst.item(r)
            if item is not None:
                item.setSelected(True)
        lst.blockSignals(blocked)

    def move_slides(self, indices: list[int], target_index: int) -> None:
        """Move the slides at ``indices`` so they sit before ``target_index`` (old order)."""
        slides = self.presentation.slides
        picked = sorted({i for i in indices if 0 <= i < len(slides)})
        if not picked:
            return
        moving = [slides[i] for i in picked]
        for i in reversed(picked):
            del slides[i]
        before = sum(1 for i in picked if i < target_index)
        dest = max(0, min(len(slides), target_index - before))
        for k, slide in enumerate(moving):
            slides.insert(dest + k, slide)
        new_rows = list(range(dest, dest + len(moving)))
        self._after_slide_list_change(new_rows[-1], "move_slide", new_rows)

    def toggle_hide_selected_slides(self) -> bool:
        """Hide the selected slides, or show them when all are hidden; returns the new state."""
        picked = self._selected_slide_indices()
        if not picked:
            return False
        slides = self.presentation.slides
        hide = not all(getattr(slides[i], "hidden", False) for i in picked)
        for i in picked:
            slides[i].hidden = hide
        self._after_slide_list_change(self.current_slide_index, "hide_slide", picked)
        return hide

    # -- Slides pane context menu ----------------------------------------------------

    def _run_registry_action(self, action_id: str) -> None:
        registry = getattr(self.window(), "action_registry", None)
        if registry is not None:
            registry.trigger_action(action_id)

    def build_slides_pane_menu(self, pos: QPoint) -> QMenu:
        """Right-click menu of the Slides pane at viewport position ``pos``.

        Right-clicking a slide that is not selected selects it first, as PowerPoint does.
        """
        lst = self.thumbnail_list
        item = lst.itemAt(pos)
        if item is not None and not item.isSelected():
            lst.setCurrentItem(item)
        on_slide = item is not None and bool(self.presentation.slides)
        has_registry = getattr(self.window(), "action_registry", None) is not None
        menu = QMenu(lst)

        def _add(label: str, slot: Any, enabled: bool = True) -> Any:
            act = menu.addAction(safe_tr(label))
            act.setEnabled(enabled)
            act.triggered.connect(lambda _=False: slot())
            return act

        _add("剪切(&T)", lambda: self.slides_pane_clipboard("cut"), on_slide)
        _add("复制(&C)", lambda: self.slides_pane_clipboard("copy"), on_slide)
        _add("粘贴(&P)", lambda: self.slides_pane_clipboard("paste"))
        menu.addSeparator()
        _add("新建幻灯片(&N)", self._new_slide_from_menu)
        _add("复制幻灯片(&A)", self.duplicate_selected_slides, on_slide)
        _add(
            "删除幻灯片(&D)",
            self.delete_selected_slides,
            on_slide and len(self._selected_slide_indices()) < len(self.presentation.slides),
        )
        act_hide = _add("隐藏幻灯片(&H)", self.toggle_hide_selected_slides, on_slide)
        act_hide.setCheckable(True)
        slides = self.presentation.slides
        act_hide.setChecked(
            on_slide and all(slides[i].hidden for i in self._selected_slide_indices())
        )
        menu.addSeparator()
        for label, action_id in (
            ("幻灯片版式(&L)...", "slide_layout"),
            ("幻灯片设计(&D)...", "slide_design"),
            ("幻灯片切换(&T)...", "slideshow_transition"),
            ("节...", "sectionMenu"),
        ):
            _add(label, lambda aid=action_id: self._run_registry_action(aid), has_registry)
        return menu

    def _new_slide_from_menu(self) -> None:
        if getattr(self.window(), "action_registry", None) is not None:
            self._run_registry_action("new_slide")
        else:
            self.new_slide_after_current()

    # The Slides pane lists masters in master view; slide commands act in Normal view only.

    def _on_pane_slides_dropped(self, rows: list[int], target: int) -> None:
        if self._view_mode == "normal":
            self.move_slides(rows, target)

    def _on_pane_delete(self) -> None:
        if self._view_mode == "normal":
            self.delete_selected_slides()

    def _on_pane_duplicate(self) -> None:
        if self._view_mode == "normal":
            self.duplicate_selected_slides()

    def _show_slides_pane_menu(self, pos: QPoint) -> None:
        if self._view_mode != "normal":
            return
        menu = self.build_slides_pane_menu(pos)
        menu.exec(self.thumbnail_list.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def new_slide_after_current(self, layout: str | None = None) -> Slide:
        """Insert a slide after the current one, with its design and layout (PowerPoint rules).

        A slide after a title slide gets the Title and Text layout; any other slide is
        followed by one with the same layout. An explicit ``layout`` wins.
        """
        pres = self.presentation
        picked = self._selected_slide_indices()
        cur = pres.slides[picked[-1]] if picked else None
        if layout is None:
            layout = "text" if cur is None or cur.layout == "title" else cur.layout
        slide = create_slide(layout=layout, design=pres.get_design_for_slide(cur))
        if cur is not None and cur.layout == layout and cur.design_id == slide.design_id:
            # Same layout of a loaded file: keep its layout graphics too.
            slide.layout_decos = list(cur.layout_decos)
            slide.layout_hides_master = cur.layout_hides_master
        index = picked[-1] + 1 if picked else len(pres.slides)
        pres.insert_slide(index, slide)
        self._after_slide_list_change(index, "new_slide", [index])
        return slide

    def duplicate_selected_slides(self) -> list[Slide]:
        """Insert copies of the selected slides right after the last of them."""
        pres = self.presentation
        picked = self._selected_slide_indices()
        if not picked:
            return []
        copies = [dup_slide(pres.slides[i]) for i in picked]
        start = picked[-1] + 1
        for offset, clone in enumerate(copies):
            pres.insert_slide(start + offset, clone)
        new_indices = list(range(start, start + len(copies)))
        self._after_slide_list_change(new_indices[-1], "duplicate_slide", new_indices)
        return copies

    def delete_selected_slides(self) -> bool:
        """Delete the selected slides; the deck always keeps at least one slide."""
        pres = self.presentation
        picked = self._selected_slide_indices()
        if not picked or len(picked) >= len(pres.slides):
            return False
        for i in reversed(picked):
            del pres.slides[i]
        index = min(picked[0], len(pres.slides) - 1)
        self._after_slide_list_change(index, "delete_slide", [index])
        return True

    def apply_layout(self, layout_key: str) -> None:
        """Apply layout to the currently active slide."""
        if not self.presentation.slides:
            return
        if self.command_runner is not None and self.view_mode != "master":
            self.command_runner(
                "lectern.slide.set_layout",
                {"layout": layout_key, "slides": [self.current_slide_index]},
            )
            return
        cur = self.current_slide
        self.presentation.apply_layout(cur, layout_key)
        self.scene.load_slide(cur)
        self._refresh_current_thumbnail()
        self.outline_editor.reload(self.presentation)

    def apply_design(self, design_key: str) -> None:
        """Apply design to presentation and refresh canvas."""
        self.presentation.apply_design(design_key, [self.current_slide])
        self.scene.load_slide(self.current_slide)
        self._refresh_thumbnails()

    def toggle_task_pane(self, visible: bool) -> None:
        self.task_pane.setVisible(visible)

    def _refresh_thumbnails(self) -> None:
        """Rebuild left slide strip incrementally to avoid UI stalls on large decks."""
        self._thumb_load_gen += 1
        gen = self._thumb_load_gen
        sync_batch = 6

        # Rebuilding the strip must not move the current slide (clear/addItem change rows).
        blocked = self.thumbnail_list.blockSignals(True)
        self.thumbnail_list.clear()
        slides = self.presentation.slides
        w = max(100.0, self.presentation.w or 960.0)
        h = max(100.0, self.presentation.h or 540.0)
        est_h = max(60, int(160 * h / w))
        placeholder: QPixmap | None = None
        starts = section_starts(self.presentation)

        for idx, s in enumerate(slides):
            if idx < sync_batch:
                pixmap = render_slide_thumbnail(s, self.presentation, width=160)
            else:
                if placeholder is None:
                    placeholder = QPixmap(160, est_h)
                    placeholder.fill(QColor("#F7F7F7"))
                pixmap = placeholder
            section = starts.get(idx)
            item = QListWidgetItem(
                thumbnail_icon(pixmap), f"{idx + 1}" if section is None else f"{idx + 1}  {section}"
            )
            if section is not None:
                item.setToolTip(safe_tr("节: {0}").format(section))
            item.setSizeHint(QSize(160, pixmap.height() + 24))
            self.thumbnail_list.addItem(item)

        if slides:
            self.thumbnail_list.setCurrentRow(
                max(0, min(self.current_slide_index, len(slides) - 1))
            )
        self.thumbnail_list.blockSignals(blocked)

        if len(slides) > sync_batch:
            QTimer.singleShot(
                0,
                lambda g=gen, start=sync_batch: self._render_thumbnail_chunk(g, start),
            )

    def _render_thumbnail_chunk(self, gen: int, start: int, chunk_size: int = 6) -> None:
        """Render the next deferred batch of sidebar thumbnails if still active."""
        if (
            not shiboken6.isValid(self)
            or not shiboken6.isValid(self.thumbnail_list)
            or gen != self._thumb_load_gen
        ):
            return
        slides = self.presentation.slides
        end = min(len(slides), start + chunk_size)
        for idx in range(start, end):
            if gen != self._thumb_load_gen or idx >= self.thumbnail_list.count():
                return
            item = self.thumbnail_list.item(idx)
            if item is not None:
                pixmap = render_slide_thumbnail(slides[idx], self.presentation, width=160)
                item.setIcon(thumbnail_icon(pixmap))
                item.setSizeHint(QSize(160, pixmap.height() + 24))
        if end < len(slides):
            QTimer.singleShot(
                0,
                lambda g=gen, next_start=end: self._render_thumbnail_chunk(
                    g, next_start, chunk_size
                ),
            )

    def _refresh_current_thumbnail(self) -> None:
        idx = self.current_slide_index
        if 0 <= idx < self.thumbnail_list.count():
            s = self.current_slide
            pixmap = render_slide_thumbnail(s, self.presentation, width=160)
            item = self.thumbnail_list.item(idx)
            item.setIcon(thumbnail_icon(pixmap))

    @property
    def is_auto_fit(self) -> bool:
        """Return whether canvas view is in auto-fit mode."""
        return getattr(self.canvas_view, "is_auto_fit", True)

    def set_zoom(self, zoom: float) -> None:
        """Set zoom scale on canvas view (deactivating auto-fit)."""
        self.canvas_view.set_zoom(zoom, auto_fit=False)

    def fit_to_window(self) -> None:
        """Fit slide canvas to current viewport."""
        self.canvas_view.zoom_fit()

    def zoom_in(self) -> None:
        """Zoom in on slide canvas."""
        self.canvas_view.zoom_in()

    def zoom_out(self) -> None:
        """Zoom out on slide canvas."""
        self.canvas_view.zoom_out()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "canvas_view") and self.canvas_view.is_auto_fit:
            self.canvas_view.zoom_fit()

    def _refresh_active_slide(self) -> None:
        if self.presentation.slides:
            cur = self.current_slide
            if self._view_mode != "master":
                self.scene.load_slide(cur)
            self.notes_pane.set_plain_text(cur.notes, emit_signal=False)
            if self.canvas_view.is_auto_fit:
                self.canvas_view.zoom_fit()
            else:
                self.canvas_view.set_zoom(self.canvas_view.zoom, auto_fit=False)
            if hasattr(self, "transition_pane"):
                self.transition_pane.set_slide(cur)
            if hasattr(self, "animation_pane"):
                sel_ids = [
                    it.model.id
                    for it in self.scene.selectedItems()
                    if isinstance(getattr(it, "model", None), Shape)
                ]
                self.animation_pane.set_slide(cur, sel_ids)
        else:
            self.notes_pane.set_plain_text("", emit_signal=False)
            if hasattr(self, "transition_pane"):
                self.transition_pane.set_slide(None)
            if hasattr(self, "animation_pane"):
                self.animation_pane.set_slide(None)

    def _on_thumbnail_clicked(self, row: int) -> None:
        if row < 0:
            return
        if self._view_mode == "master":
            kind = "title" if row == 1 else "slide"
            if kind != self.master_kind:
                if self.master_slide:
                    sync_master_slide(self.presentation, self.master_slide)
                self.enter_master_view(kind)
            return
        if row >= 0 and row != self.current_slide_index:
            self.set_current_slide_index(row)

    @property
    def view_mode(self) -> str:
        return self._view_mode

    def set_view_mode(self, mode: str) -> None:
        """Switch workspace view mode (normal, sorter, notes, reading, master, handouts)."""
        if mode not in (
            "normal",
            "sorter",
            "notes",
            "reading",
            "master",
            "handout_master",
            "notes_master",
        ):
            mode = "normal"
        # Sync slide master back before leaving 'master' mode via menu/action
        if self._view_mode == "master" and mode != "master" and self.master_view.master_slide:
            sync_master_slide(self.presentation, self.master_view.master_slide)
            self.master_view.master_slide = None
            self.master_slide = None
        if mode == "master" and self._view_mode != "master" and self.presentation.slides:
            # Open on the current slide's master, as PowerPoint does.
            design = self.presentation.get_design_for_slide(self.current_slide)
            self.master_view.active_design_id = design.id
        self._view_mode = mode

        if mode == "sorter":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.sorter_view.load_presentation(self.presentation)
            if self.presentation.slides:
                self.sorter_view.select_slide(self.current_slide_index)
            self.center_stack.setCurrentWidget(self.sorter_view)
        elif mode == "notes":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_view.load_presentation(self.presentation)
            self.notes_view.set_current_slide_index(self.current_slide_index)
            self.center_stack.setCurrentWidget(self.notes_view)
        elif mode == "master":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_pane.hide()
            self.center_stack.setCurrentWidget(self.master_view)
            self.enter_master_view(self.master_kind)
        elif mode == "handout_master":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_pane.hide()
            self.handout_master_view.load_presentation(self.presentation)
            self.center_stack.setCurrentWidget(self.handout_master_view)
        elif mode == "notes_master":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_pane.hide()
            self.notes_master_view.load_presentation(self.presentation)
            self.center_stack.setCurrentWidget(self.notes_master_view)
        elif mode == "reading":
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_pane.hide()
            self._refresh_active_slide()
            self.center_stack.setCurrentWidget(self.center_normal_widget)
            self.fit_to_window()
        else:  # "normal"
            self.left_pane.show()
            self.task_pane.setVisible(self.use_embedded_task_pane)
            self.master_close_bar.hide()
            self.notes_pane.show()
            self._restore_normal_thumbnails()
            self._refresh_active_slide()
            self.center_stack.setCurrentWidget(self.center_normal_widget)
        self.view_mode_changed.emit(mode)

    def _on_notes_view_changed(self, index: int, text: str) -> None:
        if 0 <= index < len(self.presentation.slides):
            self.presentation.slides[index].notes = text
            if index == self.current_slide_index:
                self.notes_pane.set_plain_text(text)
            self.content_edited.emit("notes")

    def _on_notes_slide_navigated(self, index: int) -> None:
        # Load the slide (canvas, notes pane, status) as any other slide change does.
        if 0 <= index < len(self.presentation.slides):
            self.set_current_slide_index(index)

    def slides_pane_clipboard(self, op: str) -> None:
        """Cut, copy or paste the current slide from the Slides pane (Normal view)."""
        sorter = self.sorter_view
        if sorter.presentation is not self.presentation:
            sorter.load_presentation(self.presentation)
        if self.presentation.slides:
            sorter.set_selected_indices(self._selected_slide_indices())
        if op == "copy":
            sorter.copy_selected_slides()
        elif op == "cut":
            if len(self.presentation.slides) > 1:
                sorter.cut_selected_slides()
            else:
                sorter.copy_selected_slides()
        elif op == "paste":
            sorter.paste_slides()
            pasted = sorter.get_selected_indices()
            if pasted:
                self.set_current_slide_index(max(pasted))
                self._select_thumbnail_rows(sorted(pasted))

    def _on_sorter_slide_double_clicked(self, index: int) -> None:
        self.set_view_mode("normal")
        self.set_current_slide_index(index)

    def _on_sorter_slides_reordered(self, indices: list[int], target_index: int) -> None:
        self._refresh_thumbnails()
        self.outline_editor.reload(self.presentation)
        self._refresh_active_slide()
        self.content_edited.emit("move_slide")

    def _on_sorter_content_edited(self, kind: str) -> None:
        self._refresh_thumbnails()
        self.outline_editor.reload(self.presentation)
        if self.presentation.slides:
            self.current_slide_index = min(
                self.current_slide_index, len(self.presentation.slides) - 1
            )
            self.scene.load_slide(self.current_slide)
        else:
            self.current_slide_index = 0
            self.scene.load_slide(self.current_slide)
        self.content_edited.emit(kind)

    def set_grid_visible(self, visible: bool) -> None:
        """Show or hide the alignment grid on the canvas."""
        self.show_grid = bool(visible)
        if hasattr(self, "scene") and hasattr(self.scene, "show_grid"):
            self.scene.show_grid = self.show_grid
            self.scene.update()
        if hasattr(self, "canvas_view"):
            self.canvas_view.viewport().update()

    def set_grid_options(self, options: dict[str, Any]) -> None:
        """Apply View > Grid Settings: spacing, snapping, grid lines and guides."""
        self.scene.grid_spacing = max(1.0, float(options["grid_spacing"]))
        self.scene.snap_to_grid = bool(options["snap_to_grid"])
        self.scene.snap_to_objects = bool(options["snap_to_objects"])
        self.scene.show_guides = bool(options["show_guides"])
        self.scene.show_table_gridlines = bool(options["show_table_gridlines"])
        self.set_grid_visible(bool(options["show_grid"]))

    def set_view_color_mode(self, mode: str) -> None:
        """Forward view color mode ('color', 'grayscale', 'bw') to the canvas view."""
        self.view_color_mode = mode if mode in ("color", "grayscale", "bw") else "color"
        if hasattr(self, "canvas_view") and hasattr(self.canvas_view, "set_color_mode"):
            self.canvas_view.set_color_mode(self.view_color_mode)

    def enter_master_view(self, master_kind: str = "slide") -> None:
        """Enter master editing view."""
        self._view_mode = "master"
        self.master_kind = master_kind
        if self.center_stack.currentWidget() is not self.master_view:
            self.center_stack.setCurrentWidget(self.master_view)
            self.left_pane.hide()
            self.task_pane.hide()
            self.master_close_bar.hide()
            self.notes_pane.hide()
        # Drop the master from a previous session: syncing it again would revert design
        # changes made since (e.g. a newly applied template).
        self.master_view.master_slide = None
        self.master_view.refresh_master_list()
        self.master_view.set_master_kind(master_kind)
        self.master_slide = self.master_view.master_slide

    def _on_master_view_kind_changed(self, kind: str) -> None:
        self.master_kind = kind
        self.master_slide = self.master_view.master_slide

    def set_embedded_task_pane_enabled(self, enabled: bool) -> None:
        """Show the built-in task pane in Normal view (off when the host has a dock)."""
        self.use_embedded_task_pane = enabled
        self.task_pane.setVisible(enabled and self._view_mode == "normal")

    # ---- live preview on the canvas ------------------------------------------------
    def preview_transition(self) -> int:
        """Slide Transition pane "Play" / AutoPreview: play it on the canvas."""
        from atboffice.modules.presentation.views.live_preview import preview_overlay

        if not self.presentation.slides or self._view_mode != "normal":
            return 0
        idx = self.current_slide_index
        prev = self.presentation.slides[idx - 1] if idx > 0 else None
        return preview_overlay(self.canvas_view).play_transition(
            self.presentation, self.current_slide, prev
        )

    def preview_animations(self, anim_id: str = "") -> int:
        """Custom Animation pane "Play" (all builds) or AutoPreview of one effect."""
        from atboffice.modules.presentation.views.live_preview import preview_overlay

        if not self.presentation.slides or self._view_mode != "normal":
            return 0
        return preview_overlay(self.canvas_view).play_animations(
            self.presentation, self.current_slide, anim_id or ""
        )

    def exit_master_view(self) -> None:
        """Sync master edits back to design and return to normal view."""
        if self.master_view.master_slide:
            sync_master_slide(self.presentation, self.master_view.master_slide)
        self.master_view.master_slide = None
        self.master_slide = None
        self.set_view_mode("normal")

    def _refresh_master_thumbnails(self) -> None:
        self.thumbnail_list.blockSignals(True)
        self.thumbnail_list.clear()
        design = self.presentation.get_design_for_slide(
            self.current_slide if self.presentation.slides else None
        )

        # 1. Slide master
        sm = build_master_slide(self.presentation, design, master_kind="slide")
        sm_pix = render_slide_thumbnail(sm, self.presentation, width=160)
        item1 = QListWidgetItem(thumbnail_icon(sm_pix), safe_tr("1 幻灯片母版"))
        item1.setSizeHint(QSize(160, sm_pix.height() + 24))
        self.thumbnail_list.addItem(item1)

        # 2. Title master
        tm = build_master_slide(self.presentation, design, master_kind="title")
        tm_pix = render_slide_thumbnail(tm, self.presentation, width=160)
        item2 = QListWidgetItem(thumbnail_icon(tm_pix), safe_tr("2 标题母版"))
        item2.setSizeHint(QSize(160, tm_pix.height() + 24))
        self.thumbnail_list.addItem(item2)

        cur_row = 1 if self.master_kind == "title" else 0
        self.thumbnail_list.setCurrentRow(cur_row)
        self.thumbnail_list.blockSignals(False)

    def _restore_normal_thumbnails(self) -> None:
        self._refresh_thumbnails()
        self.outline_editor.reload(self.presentation)

    def _on_outline_structure_changed(self) -> None:
        """Slides were added or removed in the outline: rebuild thumbnails and the canvas."""
        count = len(self.presentation.slides)
        self.current_slide_index = max(0, min(self.current_slide_index, count - 1))
        self._refresh_thumbnails()
        if self.thumbnail_list.currentRow() != self.current_slide_index:
            self.thumbnail_list.setCurrentRow(self.current_slide_index)
        if hasattr(self, "notes_view"):
            self.notes_view.set_current_slide_index(self.current_slide_index)
        self.slide_changed.emit(self.current_slide_index)

    def _on_outline_content_changed(self) -> None:
        # Refresh current slide scene and thumbnail
        if self.presentation.slides:
            self.scene.load_slide(self.current_slide)
            self._refresh_current_thumbnail()
        self.content_edited.emit("outline")

    def _on_notes_changed(self, text: str) -> None:
        if self.presentation.slides and self.current_slide.notes != text:
            self.current_slide.notes = text
            self.content_edited.emit("notes")

    def _on_canvas_selection_changed(self) -> None:
        items = self.scene.selectedItems()
        sel_shape_ids: list[str] = []
        diagram_shape = None
        for it in items:
            sh = getattr(it, "model", None)
            if isinstance(sh, Shape):
                sel_shape_ids.append(sh.id)
                if sh.is_diagram and diagram_shape is None:
                    diagram_shape = sh
        if diagram_shape is not None:
            self.task_pane.show_pane("smartart")
            self.smartart_pane.set_diagram(diagram_shape)
        if hasattr(self, "animation_pane"):
            self.animation_pane.set_selected_shapes(sel_shape_ids)

    def _on_anim_shape_selection_requested(self, shape_id: str) -> None:
        """Select graphics item corresponding to shape_id when animation item is clicked."""
        for it in self.scene.items():
            sh = getattr(it, "model", None)
            if isinstance(sh, Shape) and sh.id == shape_id:
                it.setSelected(True)
                self.canvas_view.ensureVisible(it)
                break

    def _on_animation_edited(self, *_args: object) -> None:
        self._refresh_current_thumbnail()
        self.content_edited.emit("animation")

    def _on_transition_changed(self, trans: object) -> None:
        self._refresh_current_thumbnail()
        self.content_edited.emit("transition")

    def _on_apply_transition_to_all(self, trans: object) -> None:
        self._refresh_thumbnails()
        self.content_edited.emit("transition")

    def insert_smartart(
        self,
        layout_id: str = "process",
        colors: str = "ocean",
        style: str = "moderate",
    ) -> Shape:
        """Insert a new IntelliArt diagram on the current slide and open editor pane."""
        from atboffice.modules.presentation.smartart.engine import (
            SmartArtEngine,
            relayout,
        )

        eng = SmartArtEngine()
        blank_items = eng.blank(layout_id)
        s_obj = Shape(
            id=f"diagram_{eng.new_id()}",
            type="group",
            name=f"IntelliArt ({layout_id})",
            x=80.0,
            y=80.0,
            w=520.0,
            h=340.0,
            sa={
                "layout": layout_id,
                "colors": colors,
                "style": style,
                "items": [it.to_dict() for it in blank_items],
            },
        )
        relayout(s_obj)
        cur = self.current_slide
        cur.shapes.append(s_obj)
        self.scene.load_slide(cur)
        self.task_pane.show_pane("smartart")
        self.smartart_pane.set_diagram(s_obj)
        self._refresh_current_thumbnail()
        return s_obj

    def _on_smartart_diagram_changed(self, shape: Shape) -> None:
        cur = self.current_slide
        self.scene.load_slide(cur)
        self._refresh_current_thumbnail()

    def _on_smartart_converted_to_shapes(self, shape: Shape) -> None:
        cur = self.current_slide
        self.scene.load_slide(cur)
        self._refresh_current_thumbnail()
        self.task_pane.show_pane("layout")

    def retranslate_ui(self) -> None:
        """Retranslate all workspace controls."""
        self.left_pane.setTabText(0, safe_tr("幻灯片"))
        self.left_pane.setTabText(1, safe_tr("大纲"))
        self.notes_pane.retranslate_ui()
        self.canvas_view.retranslate_ui()
        if hasattr(self, "degraded_banner"):
            self.degraded_banner.retranslate_ui()
        if hasattr(self, "master_close_bar"):
            self.master_close_bar.retranslate_ui()
        if hasattr(self, "sorter_view"):
            self.sorter_view.retranslate_ui()
        if hasattr(self, "notes_view"):
            self.notes_view.retranslate_ui()
        if hasattr(self, "master_view"):
            self.master_view.retranslate_ui()
        if hasattr(self, "handout_master_view"):
            self.handout_master_view.retranslate_ui()
        if hasattr(self, "notes_master_view"):
            self.notes_master_view.retranslate_ui()
        if hasattr(self, "smartart_pane"):
            self.smartart_pane.retranslate_ui()
        if hasattr(self, "transition_pane"):
            self.transition_pane.retranslate_ui()
        if hasattr(self, "animation_pane"):
            self.animation_pane.retranslate_ui()
