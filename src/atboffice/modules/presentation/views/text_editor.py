# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-place rich text editor, outline list indent, and Text AutoFit for Lectern shapes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsTextItem,
    QMenu,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.designs import apply_color_mods, split_color_token
from atboffice.modules.presentation.models.placeholder_resolver import evaluate_field_text
from atboffice.modules.presentation.models.text import (
    BODY_BULLETS,
    BODY_INDENT,
    BODY_MARL,
    BODY_SIZES,
    Paragraph,
    TextBody,
    TextRun,
)

if TYPE_CHECKING:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem


# Custom QTextFormat property keys
PROP_OUTLINE_LEVEL = QTextFormat.Property.UserProperty + 1
PROP_BULLET_TYPE = QTextFormat.Property.UserProperty + 2
PROP_BULLET_CHAR = QTextFormat.Property.UserProperty + 3
PROP_TEXT_SHADOW = QTextFormat.Property.UserProperty + 4

STANDARD_FONT_SIZES = [
    8.0,
    9.0,
    10.0,
    11.0,
    12.0,
    14.0,
    16.0,
    18.0,
    20.0,
    24.0,
    28.0,
    32.0,
    36.0,
    40.0,
    44.0,
    48.0,
    54.0,
    60.0,
    66.0,
    72.0,
    80.0,
    88.0,
    96.0,
]


def clamp_outline_level(level: int) -> int:
    """Clamp an outline level between 0 and 8 (PowerPoint 9 levels)."""
    return max(0, min(8, int(level)))


def calculate_autofit_scale(
    need_height: float,
    avail_height: float,
    current_scale: float = 1.0,
    min_scale: float = 0.25,
    max_scale: float = 1.0,
) -> float:
    """Calculate PowerPoint-style shrink text on overflow factor.

    Reference: .vibeoffice/public/lectern/js/textedit.js shrinkToFit
    - When need_height <= avail_height and current_scale is 1.0, returns 1.0.
    - When need_height > avail_height, quantizes scale down to 0.05 step
      down to min_scale (default 0.25).
    - When need_height < avail_height and current_scale < 1.0, scales back up.
    """
    if need_height <= 0.0 or avail_height <= 0.0:
        return 1.0

    if need_height <= avail_height + 1.0 and abs(current_scale - 1.0) < 0.01:
        return 1.0

    raw_ratio = current_scale * (avail_height / need_height)
    # Quantize to 0.05 increments: Math.floor(x * 20) / 20
    stepped = math.floor(raw_ratio * 20.0) / 20.0

    if need_height > avail_height + 1.0:
        scale = max(min_scale, stepped)
    elif current_scale < 1.0:
        scale = min(max_scale, stepped)
    else:
        scale = current_scale

    if scale >= 0.99:
        return 1.0
    return round(scale, 3)


def calculate_shape_autofit_size(
    content_width: float,
    content_height: float,
    insets: tuple[float, float, float, float] = (7.2, 3.6, 7.2, 3.6),
    min_width: float = 18.0,
    min_height: float = 10.0,
    wrap: bool = True,
) -> tuple[float, float]:
    """Calculate shape auto-size dimensions when autofit == 'shape'."""
    ins_left, ins_top, ins_right, ins_bottom = insets
    h = max(min_height, content_height + ins_top + ins_bottom)
    w = max(min_width, content_width + ins_left + ins_right + (1.0 if not wrap else 0.0))
    return round(w, 2), round(h, 2)


def measure_text_body_height(
    text_body: TextBody,
    avail_w: float,
    font_scale: float = 1.0,
    ln_spc_reduction: float = 0.0,
) -> float:
    """Measure the rendered height of a TextBody at a given scale and line reduction."""
    if not text_body or text_body.is_empty() or avail_w <= 0.0:
        return 0.0

    app = QApplication.instance()
    if app is None:
        try:
            import sys

            app = QApplication(sys.argv if sys.argv else [""])
        except Exception:
            pass

    doc = QTextDocument()
    doc.setDocumentMargin(0.0)
    doc.setTextWidth(max(10.0, avail_w))

    cursor = QTextCursor(doc)
    cursor.beginEditBlock()

    paragraphs = text_body.paragraphs if text_body.paragraphs else [Paragraph(level=0)]
    for p_idx, para in enumerate(paragraphs):
        if p_idx > 0:
            cursor.insertBlock()

        level = clamp_outline_level(para.level)
        block_fmt = QTextBlockFormat()

        # Alignment
        algn = para.props.get("algn", "l")
        if algn == "ctr":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif algn == "r":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
        elif algn == "just":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
        else:
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

        mar_l_raw = para.props.get("marL")
        mar_l = (
            float(mar_l_raw)
            if isinstance(mar_l_raw, (int, float))
            and not isinstance(mar_l_raw, bool)
            and math.isfinite(mar_l_raw)
            else BODY_MARL[level]
        ) * font_scale
        indent_raw = para.props.get("indent")
        indent = (
            float(indent_raw)
            if isinstance(indent_raw, (int, float))
            and not isinstance(indent_raw, bool)
            and math.isfinite(indent_raw)
            else BODY_INDENT[level]
        ) * font_scale
        block_fmt.setLeftMargin(mar_l)
        block_fmt.setTextIndent(indent)

        # Line spacing & reduction
        first_run_sz = (
            para.runs[0].size
            if (para.runs and para.runs[0].size is not None)
            else BODY_SIZES[level]
        ) * font_scale
        ln_spc = para.props.get("lnSpc")
        if ln_spc and isinstance(ln_spc, dict):
            if "pct" in ln_spc and ln_spc["pct"] is not None:
                ln_pct = float(ln_spc["pct"]) / 100.0
                factor = max(0.5, ln_pct * (1.0 - ln_spc_reduction))
                block_fmt.setLineHeight(
                    factor * 100.0,
                    QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
                )
            elif "pts" in ln_spc and ln_spc["pts"] is not None:
                ln_pts = max(4.0, float(ln_spc["pts"]) * (1.0 - ln_spc_reduction) * font_scale)
                block_fmt.setLineHeight(
                    ln_pts,
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )
        elif ln_spc_reduction > 0.0:
            factor = max(0.5, 1.0 - ln_spc_reduction)
            block_fmt.setLineHeight(
                factor * 100.0,
                QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
            )

        # Spacing before / after
        if p_idx > 0:
            spc_bef = para.props.get("spcBef")
            if spc_bef and isinstance(spc_bef, dict):
                if "pts" in spc_bef and spc_bef["pts"] is not None:
                    block_fmt.setTopMargin(float(spc_bef["pts"]) * font_scale)
                elif "pct" in spc_bef and spc_bef["pct"] is not None:
                    block_fmt.setTopMargin((float(spc_bef["pct"]) / 100.0) * first_run_sz)

        spc_aft = para.props.get("spcAft")
        if spc_aft and isinstance(spc_aft, dict):
            if "pts" in spc_aft and spc_aft["pts"] is not None:
                block_fmt.setBottomMargin(float(spc_aft["pts"]) * font_scale)
            elif "pct" in spc_aft and spc_aft["pct"] is not None:
                block_fmt.setBottomMargin((float(spc_aft["pct"]) / 100.0) * first_run_sz)

        cursor.setBlockFormat(block_fmt)

        # Bullet prefix
        bu_info = para.props.get("bu")
        bu_type = bu_info.get("t", "none") if isinstance(bu_info, dict) else "none"
        bu_char = (
            bu_info.get("ch", BODY_BULLETS[level])
            if isinstance(bu_info, dict)
            else BODY_BULLETS[level]
        )

        runs = para.runs if para.runs else [TextRun()]
        for r_idx, run in enumerate(runs):
            char_fmt = QTextCharFormat()
            fam = run.font or "Tahoma"
            if hasattr(char_fmt, "setFontFamilies"):
                char_fmt.setFontFamilies([fam])
            else:
                char_fmt.setFontFamily(fam)

            sz = (run.size if run.size is not None else BODY_SIZES[level]) * font_scale
            char_fmt.setFontPointSize(max(1.0, sz))
            if run.bold:
                char_fmt.setFontWeight(QFont.Weight.Bold)
            if run.italic:
                char_fmt.setFontItalic(True)

            prefix = ""
            if r_idx == 0 and bu_type == "char" and bu_char:
                prefix = f"{bu_char} "

            cursor.insertText(prefix + run.text, char_fmt)

    cursor.endEditBlock()
    return float(doc.size().height())


def solve_norm_autofit_scale(
    text_body: TextBody,
    avail_w: float,
    avail_h: float,
    min_scale: float = 0.25,
    max_scale: float = 1.0,
    tolerance: float = 1.0,
) -> tuple[float, float]:
    """Calculate the precise normAutofit fontScale and lnSpcReduction.

    Preserves relative font sizes across all paragraphs and runs.
    Uses binary search measurement with QTextDocument (documentMargin=0.0).

    Returns:
        tuple (font_scale, ln_spc_reduction)
    """
    if not text_body or text_body.is_empty() or avail_h <= 0.0 or avail_w <= 0.0:
        return 1.0, 0.0

    # 1. Check if it already fits at 1.0
    h_at_1 = measure_text_body_height(text_body, avail_w, font_scale=1.0, ln_spc_reduction=0.0)
    if h_at_1 <= avail_h + tolerance:
        return 1.0, 0.0

    # 2. Binary search for optimal font scale
    low = min_scale
    high = max_scale
    best_scale = min_scale
    best_red = min(0.20, max(0.0, (1.0 - min_scale) * 0.4))

    for _ in range(12):  # 12 iterations gives precision < 0.0002
        mid = (low + high) / 2.0
        ln_red = min(0.20, max(0.0, (1.0 - mid) * 0.4))
        h = measure_text_body_height(text_body, avail_w, font_scale=mid, ln_spc_reduction=ln_red)
        if h <= avail_h + tolerance:
            best_scale = mid
            best_red = ln_red
            low = mid
        else:
            high = mid

    final_scale = max(min_scale, math.floor(best_scale * 1000.0) / 1000.0)
    final_red = max(0.0, min(0.20, round(best_red, 3)))
    for _ in range(13):
        if final_scale <= min_scale:
            break
        h = measure_text_body_height(
            text_body, avail_w, font_scale=final_scale, ln_spc_reduction=final_red
        )
        if h <= avail_h + tolerance:
            break
        final_scale = max(min_scale, round(final_scale - 0.005, 3))

    if final_scale >= 0.99:
        return 1.0, 0.0
    return final_scale, final_red


def resolve_color(color_name: str | None) -> QColor:
    """Resolve color name or hex code to QColor."""
    if not color_name:
        return QColor("#000000")
    if color_name.startswith("#") or color_name.startswith("rgb"):
        return QColor(color_name)
    preset_map = {
        "tx1": "#000000",
        "tx2": "#595959",
        "bg1": "#FFFFFF",
        "bg2": "#EBEBEB",
        "accent1": "#2B579A",
        "accent2": "#D24726",
        "accent3": "#008A00",
        "accent4": "#825A2C",
        "accent5": "#002050",
        "accent6": "#E2B200",
        "white": "#FFFFFF",
        "black": "#000000",
        "red": "#FF0000",
        "blue": "#0000FF",
        "green": "#008000",
    }
    base, mods = split_color_token(color_name)
    hex_val = preset_map.get(base.lower(), "#000000")
    return QColor(apply_color_mods(hex_val, mods) if mods else hex_val)


def balance_column_height(doc: QTextDocument, col_w: float, max_h: float, num_cols: int) -> float:
    """Return the balanced column height for a multi-column text body.

    Matches the reference renderer's CSS ``column-count`` (``column-fill:
    balance``): the smallest height at which the text fits in ``num_cols``
    columns, capped at ``max_h``. Leaves ``doc`` paginated at that height.
    """
    doc.setTextWidth(col_w)
    doc.setPageSize(QSizeF(col_w, max_h))
    if num_cols <= 1 or doc.pageCount() > num_cols:
        return max_h  # one column, or the text overflows every column anyway
    # Content height when laid out as a single tall column.
    doc.setPageSize(QSizeF(col_w, -1.0))
    content_h = doc.size().height()
    # A column must hold at least its tallest line, or that line is split.
    tallest = 1.0
    block = doc.begin()
    while block.isValid():
        layout = block.layout()
        for i in range(layout.lineCount()):
            tallest = max(tallest, layout.lineAt(i).height())
        block = block.next()
    lo = min(max_h, max(tallest, content_h / num_cols))
    hi = max_h
    doc.setPageSize(QSizeF(col_w, lo))
    if doc.pageCount() <= num_cols:
        hi = lo
    else:
        while hi - lo > 0.5:
            mid = (lo + hi) / 2.0
            doc.setPageSize(QSizeF(col_w, mid))
            if doc.pageCount() <= num_cols:
                hi = mid
            else:
                lo = mid
    doc.setPageSize(QSizeF(col_w, hi))
    return hi


class ShapeTextEditorItem(QGraphicsTextItem):
    """In-place interactive rich text editor attached to a ShapeGraphicsItem."""

    editingFinished = Signal(str, object)  # (shape_id, TextBody)
    formatChanged = Signal()

    def __init__(
        self,
        shape_item: ShapeGraphicsItem,
        parent: QGraphicsItem | None = None,
    ) -> None:
        import copy

        super().__init__(parent or shape_item)
        self.shape_item = shape_item
        self.model = shape_item.model
        self._is_finishing = False
        self._orig_text_body = copy.deepcopy(self.model.text) if self.model.text else None

        self.setZValue(200.0)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setTabChangesFocus(False)  # Intercept Tab for outline demote/promote

        # Layout positioning
        self._sync_geometry_from_shape()

        # Load text model into document
        self.load_from_text_body(self.model.text)

        # Connect contents change
        self.document().contentsChanged.connect(self._on_contents_changed)

    def _sync_geometry_from_shape(self) -> None:
        """Update editor position and bounds matching shape insets and vertical anchor."""
        w = max(10.0, self.model.w)
        h = max(10.0, self.model.h)
        insets = self.model.text.insets if self.model.text else (7.2, 3.6, 7.2, 3.6)
        ins_l, ins_t, ins_r, ins_b = insets

        avail_w = max(10.0, w - ins_l - ins_r)
        avail_h = max(10.0, h - ins_t - ins_b)

        doc = self.document()
        doc.setDocumentMargin(0.0)
        doc.setTextWidth(avail_w)

        doc_h = doc.size().height()
        dy = 0.0
        anchor = self.model.text.anchor if self.model.text else "t"
        if anchor == "ctr":
            dy = max(0.0, (avail_h - doc_h) / 2.0)
        elif anchor == "b":
            dy = max(0.0, avail_h - doc_h)

        self.setPos(ins_l, ins_t + dy)
        self.setTextWidth(avail_w)

    # ------------------------------------------------------------------
    # Static Rendering Helper
    # ------------------------------------------------------------------
    @staticmethod
    def render_static_text(
        painter: QPainter,
        text_body: TextBody,
        text_rect: QRectF,
        color_resolver: Any = resolve_color,
        slide_index: int = 0,
        presentation: Any = None,
        autofit_cache_host: Any = None,
    ) -> None:
        """Render formatted multiline text for static canvas painting."""
        if not text_body or text_body.is_empty():
            return

        app = QApplication.instance()
        if app is None:
            try:
                import sys

                app = QApplication(sys.argv if sys.argv else [""])
            except Exception:
                pass

        vert = getattr(text_body, "vert", None)
        if vert in ("eaVert", "wordArtVert"):
            ShapeTextEditorItem._render_vertical_ea_text(
                painter,
                text_body,
                text_rect,
                color_resolver,
                slide_index=slide_index,
                presentation=presentation,
                rtl_cols=(vert == "eaVert"),
            )
            return

        doc = QTextDocument()
        doc.setDocumentMargin(0.0)
        avail_w = max(10.0, text_rect.width())
        avail_h = max(10.0, text_rect.height())
        rotated_vert = vert in ("vert", "vert270")
        layout_w = avail_h if rotated_vert else avail_w
        layout_h = avail_w if rotated_vert else avail_h

        num_cols = getattr(text_body, "cols", 1)
        col_gap = getattr(text_body, "col_gap", 0.0)
        rtl_col = getattr(text_body, "rtl_col", False)

        if not text_body.wrap:
            opt = doc.defaultTextOption()
            opt.setWrapMode(QTextOption.WrapMode.NoWrap)
            doc.setDefaultTextOption(opt)

        if num_cols > 1:
            col_w = max(10.0, (layout_w - (num_cols - 1) * col_gap) / num_cols)
            doc.setTextWidth(col_w)
            doc.setPageSize(QSizeF(col_w, layout_h))
        else:
            doc.setTextWidth(layout_w)

        font_scale = text_body.font_scale if text_body.font_scale else 1.0
        ln_spc_red = text_body.ln_spc_reduction if text_body.ln_spc_reduction else 0.0

        if text_body.autofit == "norm":
            if getattr(text_body, "has_explicit_font_scale", False) or (0.0 < font_scale < 0.999):
                # Honor explicit font scale and line spacing reduction stored in PPTX
                pass
            else:
                run_sig = tuple(
                    (
                        p.level,
                        tuple((r.size, r.bold, r.font, len(r.text)) for r in p.runs),
                    )
                    for p in text_body.paragraphs
                )
                cache_key = (
                    text_body.plain_text,
                    len(text_body.paragraphs),
                    round(avail_w, 1),
                    round(avail_h, 1),
                    run_sig,
                )
                cached = (
                    getattr(autofit_cache_host, "_cached_autofit", None)
                    if autofit_cache_host is not None
                    else None
                )
                if cached is not None and cached[0] == cache_key:
                    solved_scale, solved_red = float(cached[1]), float(cached[2])
                else:
                    solved_scale, solved_red = solve_norm_autofit_scale(text_body, avail_w, avail_h)
                    if autofit_cache_host is not None:
                        autofit_cache_host._cached_autofit = (cache_key, solved_scale, solved_red)
                # If font_scale is default (1.0) or solved_scale indicates overflow,
                # use solved scale
                if abs(font_scale - 1.0) < 0.001 or solved_scale < font_scale:
                    font_scale = solved_scale
                    ln_spc_red = max(ln_spc_red, solved_red)

        cursor = QTextCursor(doc)
        cursor.beginEditBlock()

        paragraphs = text_body.paragraphs if text_body.paragraphs else [Paragraph(level=0)]
        prev_spc_aft = 0.0
        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                cursor.insertBlock()

            level = clamp_outline_level(para.level)
            block_fmt = QTextBlockFormat()

            # Alignment
            algn = para.props.get("algn", "l")
            if algn == "ctr":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            elif algn == "r":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
            elif algn == "just":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
            else:
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

            # Bullet info & margins
            bu_info = para.props.get("bu")
            bu_type = bu_info.get("t", "none") if isinstance(bu_info, dict) else "none"
            bu_char = (
                bu_info.get("ch", BODY_BULLETS[level])
                if isinstance(bu_info, dict)
                else BODY_BULLETS[level]
            )
            has_bullet = bu_type == "char" and bool(bu_char)

            if has_bullet:
                mar_l_raw = para.props.get("marL")
                mar_l = (
                    float(mar_l_raw)
                    if isinstance(mar_l_raw, (int, float))
                    and not isinstance(mar_l_raw, bool)
                    and math.isfinite(mar_l_raw)
                    else BODY_MARL[level]
                ) * font_scale
                indent_raw = para.props.get("indent")
                indent = (
                    float(indent_raw)
                    if isinstance(indent_raw, (int, float))
                    and not isinstance(indent_raw, bool)
                    and math.isfinite(indent_raw)
                    else BODY_INDENT[level]
                ) * font_scale
                block_fmt.setLeftMargin(mar_l)
                block_fmt.setTextIndent(indent)
                block_fmt.setTabPositions([QTextOption.Tab(mar_l, QTextOption.TabType.LeftTab)])
            else:
                mar_l_raw = para.props.get("marL")
                mar_l_val = (
                    float(mar_l_raw)
                    if isinstance(mar_l_raw, (int, float))
                    and not isinstance(mar_l_raw, bool)
                    and math.isfinite(mar_l_raw)
                    else 0.0
                )
                block_fmt.setLeftMargin(mar_l_val * font_scale)
                block_fmt.setTextIndent(0.0)

            # Runs without an explicit size (including the empty run of an
            # empty paragraph) render at this size; size the line from it too.
            fallback_sz = (
                18.0
                if level == 0 and not getattr(text_body, "_is_placeholder", False)
                else BODY_SIZES[level]
            )

            # Line spacing & reduction (matching .vibeoffice 1.2x factor in FixedHeight)
            first_run_sz = (
                para.runs[0].size
                if (para.runs and para.runs[0].size is not None)
                else (BODY_SIZES[level] if para.runs else fallback_sz)
            ) * font_scale
            ln_spc = para.props.get("lnSpc")
            if ln_spc and isinstance(ln_spc, dict):
                if "pct" in ln_spc and ln_spc["pct"] is not None:
                    ln_pct = float(ln_spc["pct"]) / 100.0
                    factor = max(0.3, ln_pct * 1.2 * (1.0 - ln_spc_red))
                    block_fmt.setLineHeight(
                        max(4.0, first_run_sz * factor),
                        QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                    )
                elif "pts" in ln_spc and ln_spc["pts"] is not None:
                    ln_pts = max(4.0, float(ln_spc["pts"]) * (1.0 - ln_spc_red) * font_scale)
                    block_fmt.setLineHeight(
                        ln_pts,
                        QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                    )
            elif ln_spc_red > 0.0:
                factor = max(0.3, 1.2 * (1.0 - ln_spc_red))
                block_fmt.setLineHeight(
                    max(4.0, first_run_sz * factor),
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )
            else:
                block_fmt.setLineHeight(
                    max(4.0, first_run_sz * 1.2),
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )

            # Spacing before / after with CSS margin collapsing
            curr_spc_bef = 0.0
            spc_bef = para.props.get("spcBef")
            if spc_bef and isinstance(spc_bef, dict):
                if "pts" in spc_bef and spc_bef["pts"] is not None:
                    curr_spc_bef = float(spc_bef["pts"]) * font_scale
                elif "pct" in spc_bef and spc_bef["pct"] is not None:
                    curr_spc_bef = (float(spc_bef["pct"]) / 100.0) * first_run_sz

            curr_spc_aft = 0.0
            spc_aft = para.props.get("spcAft")
            if spc_aft and isinstance(spc_aft, dict):
                if "pts" in spc_aft and spc_aft["pts"] is not None:
                    curr_spc_aft = float(spc_aft["pts"]) * font_scale
                elif "pct" in spc_aft and spc_aft["pct"] is not None:
                    curr_spc_aft = (float(spc_aft["pct"]) / 100.0) * first_run_sz

            if p_idx > 0:
                block_fmt.setTopMargin(max(prev_spc_aft, curr_spc_bef))
            else:
                block_fmt.setTopMargin(0.0)
            block_fmt.setBottomMargin(0.0)
            prev_spc_aft = curr_spc_aft

            cursor.setBlockFormat(block_fmt)

            runs = para.runs if para.runs else [TextRun()]
            for r_idx, run in enumerate(runs):
                char_fmt = QTextCharFormat()
                fam = run.font or "Tahoma"
                if hasattr(char_fmt, "setFontFamilies"):
                    char_fmt.setFontFamilies([fam])
                else:
                    char_fmt.setFontFamily(fam)

                sz = (run.size if run.size is not None else fallback_sz) * font_scale
                char_fmt.setFontPointSize(max(1.0, sz * 72.0 / 96.0))
                if run.bold:
                    char_fmt.setFontWeight(QFont.Weight.Bold)
                if run.italic:
                    char_fmt.setFontItalic(True)
                if run.underline or bool(run.link):
                    char_fmt.setFontUnderline(True)
                if run.strike:
                    char_fmt.setFontStrikeOut(True)
                if run.link:
                    char_fmt.setForeground(color_resolver("hlink"))
                else:
                    char_fmt.setForeground(color_resolver(run.color))

                prefix = ""
                if r_idx == 0 and has_bullet:
                    prefix = f"{bu_char}\t"

                display_text = evaluate_field_text(run, slide_index, presentation)
                cursor.insertText(prefix + display_text, char_fmt)

        cursor.endEditBlock()

        painter.save()
        if rotated_vert:
            if text_body.wrap:
                painter.setClipRect(text_rect)
            cx = text_rect.center().x()
            cy = text_rect.center().y()
            painter.translate(cx, cy)
            painter.rotate(-90.0 if vert == "vert270" else 90.0)
            doc_h = doc.size().height()
            dy = 0.0
            if text_body.anchor == "ctr":
                dy = max(0.0, (layout_h - doc_h) / 2.0)
            elif text_body.anchor == "b":
                dy = max(0.0, layout_h - doc_h)
            painter.translate(-layout_w / 2.0, -layout_h / 2.0 + dy)
            draw_w = layout_w if text_body.wrap else max(layout_w, doc.size().width())
            doc.drawContents(painter, QRectF(0.0, 0.0, draw_w, max(layout_h, doc_h)))
            painter.restore()
            return

        if text_body.wrap:
            painter.setClipRect(text_rect)

        if num_cols > 1:
            col_w = max(10.0, (avail_w - (num_cols - 1) * col_gap) / num_cols)
            col_h = balance_column_height(doc, col_w, avail_h, num_cols)
            for c in range(min(num_cols, doc.pageCount())):
                col_x = (num_cols - 1 - c) * (col_w + col_gap) if rtl_col else c * (col_w + col_gap)
                col_clip = QRectF(text_rect.x() + col_x, text_rect.y(), col_w, col_h)
                painter.save()
                painter.setClipRect(col_clip)
                painter.translate(text_rect.x() + col_x, text_rect.y() - c * col_h)
                doc.drawContents(painter, QRectF(0.0, c * col_h, col_w, col_h))
                painter.restore()
        else:
            doc_h = doc.size().height()
            dy = 0.0
            if text_body.anchor == "ctr":
                dy = max(0.0, (avail_h - doc_h) / 2.0)
            elif text_body.anchor == "b":
                dy = max(0.0, avail_h - doc_h)

            painter.translate(text_rect.x(), text_rect.y() + dy)
            # drawContents() replaces the clip with this rect; let no-wrap
            # lines keep their full width so they overflow the box like Office.
            draw_w = avail_w if text_body.wrap else max(avail_w, doc.size().width())
            doc.drawContents(painter, QRectF(0.0, 0.0, draw_w, max(avail_h, doc_h)))

        painter.restore()

    @staticmethod
    def _render_vertical_ea_text(
        painter: QPainter,
        text_body: TextBody,
        text_rect: QRectF,
        color_resolver: Any,
        slide_index: int = 0,
        presentation: Any = None,
        rtl_cols: bool = True,
    ) -> None:
        """Render upright East-Asian vertical text (``eaVert`` / ``wordArtVert``)."""
        avail_w = max(10.0, text_rect.width())
        avail_h = max(10.0, text_rect.height())
        font_scale = text_body.font_scale if text_body.font_scale else 1.0
        is_ph = bool(getattr(text_body, "_is_placeholder", False))

        columns: list[tuple[float, float, str, list[tuple[str, QFont, QColor, float]]]] = []
        paragraphs = text_body.paragraphs if text_body.paragraphs else [Paragraph(level=0)]

        for para in paragraphs:
            level = clamp_outline_level(para.level)
            fallback_sz = 18.0 if level == 0 and not is_ph else BODY_SIZES[level]
            algn = para.props.get("algn", "l")

            col_glyphs: list[tuple[str, QFont, QColor, float]] = []
            col_w = 0.0
            col_h = 0.0

            def _flush_col() -> None:
                nonlocal col_glyphs, col_w, col_h
                columns.append((max(col_w, fallback_sz * font_scale), col_h, algn, col_glyphs))
                col_glyphs = []
                col_w = 0.0
                col_h = 0.0

            for run in para.runs:
                fam = run.font_ea or run.font or "Tahoma"
                sz = max(1.0, (run.size if run.size is not None else fallback_sz) * font_scale)
                font = QFont(fam)
                font.setPixelSize(max(1, int(round(sz))))
                if run.bold:
                    font.setBold(True)
                if run.italic:
                    font.setItalic(True)
                if run.underline or bool(run.link):
                    font.setUnderline(True)
                if run.strike:
                    font.setStrikeOut(True)

                color = color_resolver("hlink") if run.link else color_resolver(run.color)
                text = evaluate_field_text(run, slide_index, presentation)
                fm = QFontMetricsF(font)
                for ch in text:
                    if ch == "\n":
                        _flush_col()
                        continue
                    char_w = max(sz, fm.horizontalAdvance(ch))
                    step_h = sz
                    if text_body.wrap and col_glyphs and col_h + step_h > avail_h + 0.5:
                        _flush_col()
                    col_glyphs.append((ch, font, color, step_h))
                    col_h += step_h
                    col_w = max(col_w, char_w)

            _flush_col()

        if not columns:
            return

        col_steps = [cw * 1.15 for cw, _, _, _ in columns]
        total_w = sum(col_steps)
        if text_body.anchor == "ctr":
            block_x = text_rect.x() + (avail_w - total_w) / 2.0
        elif (rtl_cols and text_body.anchor == "b") or (not rtl_cols and text_body.anchor != "b"):
            block_x = text_rect.x()
        else:
            block_x = text_rect.x() + (avail_w - total_w)

        painter.save()
        if text_body.wrap:
            painter.setClipRect(text_rect)

        cursor_x = block_x + total_w if rtl_cols else block_x
        for (col_w, col_h, algn, glyphs), step_w in zip(columns, col_steps):
            if rtl_cols:
                cursor_x -= step_w
                col_x = cursor_x + (step_w - col_w) / 2.0
            else:
                col_x = cursor_x + (step_w - col_w) / 2.0
                cursor_x += step_w

            if algn == "ctr":
                gy = text_rect.y() + (avail_h - col_h) / 2.0
            elif algn == "r":
                gy = text_rect.y() + (avail_h - col_h)
            else:
                gy = text_rect.y()

            for ch, font, color, step_h in glyphs:
                painter.setFont(font)
                painter.setPen(color)
                painter.drawText(
                    QRectF(col_x, gy, col_w, step_h),
                    Qt.AlignmentFlag.AlignCenter,
                    ch,
                )
                gy += step_h

        painter.restore()

    # ------------------------------------------------------------------
    # Document <-> TextBody Serialization
    # ------------------------------------------------------------------
    def load_from_text_body(self, text_body: TextBody | None) -> None:
        """Populate QTextDocument from a TextBody model."""
        tb = text_body or TextBody.create_empty()
        font_scale = tb.font_scale if tb else 1.0
        ln_spc_red = tb.ln_spc_reduction if tb else 0.0

        doc = self.document()
        doc.setDocumentMargin(0.0)
        doc.clear()

        cursor = QTextCursor(doc)
        cursor.beginEditBlock()

        paragraphs = tb.paragraphs if (tb and tb.paragraphs) else [Paragraph(level=0)]

        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                cursor.insertBlock()

            level = clamp_outline_level(para.level)
            block_fmt = QTextBlockFormat()

            # Outline level & margins
            block_fmt.setProperty(PROP_OUTLINE_LEVEL, level)
            mar_l_raw = para.props.get("marL")
            mar_l = (
                float(mar_l_raw)
                if isinstance(mar_l_raw, (int, float))
                and not isinstance(mar_l_raw, bool)
                and math.isfinite(mar_l_raw)
                else BODY_MARL[level]
            ) * font_scale
            indent_raw = para.props.get("indent")
            indent = (
                float(indent_raw)
                if isinstance(indent_raw, (int, float))
                and not isinstance(indent_raw, bool)
                and math.isfinite(indent_raw)
                else BODY_INDENT[level]
            ) * font_scale
            block_fmt.setLeftMargin(mar_l)
            block_fmt.setTextIndent(indent)

            # Alignment
            algn = para.props.get("algn", "l")
            if algn == "ctr":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            elif algn == "r":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
            elif algn == "just":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
            else:
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

            # Line spacing & line spacing reduction (matching .vibeoffice default 1.2x factor)
            first_run_sz = (
                para.runs[0].size
                if (para.runs and para.runs[0].size is not None)
                else BODY_SIZES[level]
            ) * font_scale
            ln_spc = para.props.get("lnSpc")
            if ln_spc and isinstance(ln_spc, dict):
                if "pct" in ln_spc and ln_spc["pct"] is not None:
                    ln_pct = float(ln_spc["pct"]) / 100.0
                    factor = max(0.3, ln_pct * 1.2 * (1.0 - ln_spc_red))
                    block_fmt.setLineHeight(
                        factor * 100.0,
                        QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
                    )
                elif "pts" in ln_spc and ln_spc["pts"] is not None:
                    ln_pts = max(4.0, float(ln_spc["pts"]) * (1.0 - ln_spc_red) * font_scale)
                    block_fmt.setLineHeight(
                        ln_pts,
                        QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                    )
            elif ln_spc_red > 0.0:
                factor = max(0.3, 1.2 * (1.0 - ln_spc_red))
                block_fmt.setLineHeight(
                    factor * 100.0,
                    QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
                )
            else:
                block_fmt.setLineHeight(
                    120.0,
                    QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
                )

            # Spacing before / after
            if p_idx > 0:
                spc_bef = para.props.get("spcBef")
                if spc_bef and isinstance(spc_bef, dict):
                    if "pts" in spc_bef and spc_bef["pts"] is not None:
                        block_fmt.setTopMargin(float(spc_bef["pts"]) * font_scale)
                    elif "pct" in spc_bef and spc_bef["pct"] is not None:
                        block_fmt.setTopMargin((float(spc_bef["pct"]) / 100.0) * first_run_sz)

            spc_aft = para.props.get("spcAft")
            if spc_aft and isinstance(spc_aft, dict):
                if "pts" in spc_aft and spc_aft["pts"] is not None:
                    block_fmt.setBottomMargin(float(spc_aft["pts"]) * font_scale)
                elif "pct" in spc_aft and spc_aft["pct"] is not None:
                    block_fmt.setBottomMargin((float(spc_aft["pct"]) / 100.0) * first_run_sz)

            # Bullets
            bu_info = para.props.get("bu")
            bu_type = bu_info.get("t", "none") if isinstance(bu_info, dict) else "none"
            bu_char = (
                bu_info.get("ch", BODY_BULLETS[level])
                if isinstance(bu_info, dict)
                else BODY_BULLETS[level]
            )
            block_fmt.setProperty(PROP_BULLET_TYPE, bu_type)
            block_fmt.setProperty(PROP_BULLET_CHAR, bu_char)

            cursor.setBlockFormat(block_fmt)
            cursor.block().setUserState(level)

            # Runs
            runs = para.runs if para.runs else [TextRun()]
            for run in runs:
                char_fmt = QTextCharFormat()
                family = run.font or "Tahoma"
                if hasattr(char_fmt, "setFontFamilies"):
                    char_fmt.setFontFamilies([family])
                else:
                    char_fmt.setFontFamily(family)

                fallback_sz = (
                    18.0
                    if level == 0 and not getattr(text_body, "_is_placeholder", False)
                    else BODY_SIZES[level]
                )
                sz = (run.size if run.size is not None else fallback_sz) * font_scale
                char_fmt.setFontPointSize(max(1.0, sz))

                if run.bold:
                    char_fmt.setFontWeight(QFont.Weight.Bold)
                if run.italic:
                    char_fmt.setFontItalic(True)
                if run.underline:
                    char_fmt.setFontUnderline(True)
                if run.strike:
                    char_fmt.setFontStrikeOut(True)

                c = resolve_color(run.color)
                char_fmt.setForeground(c)

                if run.text:
                    cursor.insertText(run.text, char_fmt)
                else:
                    cursor.setCharFormat(char_fmt)

        cursor.endEditBlock()

        # Set caret at end
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)

    def to_text_body(self) -> TextBody:
        """Convert QTextDocument contents back to an ATBOffice TextBody model."""
        orig_tb = self.model.text
        anchor = orig_tb.anchor if orig_tb else "t"
        wrap = orig_tb.wrap if orig_tb else True
        autofit = orig_tb.autofit if orig_tb else "none"
        insets = orig_tb.insets if orig_tb else (7.2, 3.6, 7.2, 3.6)
        vert = orig_tb.vert if orig_tb else None
        font_scale = orig_tb.font_scale if orig_tb else 1.0

        paragraphs: list[Paragraph] = []
        doc = self.document()

        p_idx = 0
        block = doc.begin()
        while block.isValid():
            block_fmt = block.blockFormat()
            level = clamp_outline_level(
                block_fmt.property(PROP_OUTLINE_LEVEL)
                if block_fmt.hasProperty(PROP_OUTLINE_LEVEL)
                else block.userState()
            )

            # Alignment
            qt_align = block_fmt.alignment()
            if qt_align & Qt.AlignmentFlag.AlignCenter:
                algn = "ctr"
            elif qt_align & Qt.AlignmentFlag.AlignRight:
                algn = "r"
            elif qt_align & Qt.AlignmentFlag.AlignJustify:
                algn = "just"
            else:
                algn = "l"

            props: dict[str, Any] = {"algn": algn}
            if orig_tb and p_idx < len(orig_tb.paragraphs):
                orig_p = orig_tb.paragraphs[p_idx]
                for k in ("lnSpc", "spcBef", "spcAft", "marL", "indent"):
                    if k in orig_p.props:
                        props[k] = orig_p.props[k]

            bu_type = block_fmt.property(PROP_BULLET_TYPE) or "none"
            bu_char = block_fmt.property(PROP_BULLET_CHAR) or BODY_BULLETS[level]
            if bu_type != "none":
                props["bu"] = {"t": bu_type, "ch": bu_char}

            runs: list[TextRun] = []
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    txt = frag.text()
                    cf = frag.charFormat()
                    raw_sz = cf.fontPointSize()
                    norm_sz = round(raw_sz / font_scale, 1) if raw_sz > 0 else BODY_SIZES[level]
                    color_hex = cf.foreground().color().name().upper()

                    fam = None
                    # fontFamilies() crashes in PySide6 when the property is unset
                    # (e.g. text typed into an empty box), so check it first.
                    if cf.hasProperty(QTextFormat.Property.FontFamilies):
                        families = cf.fontFamilies()
                        if families:
                            fam = families[0]
                    if not fam:
                        fam = (
                            cf.font().family()
                            if cf.hasProperty(QTextFormat.Property.FontFamily)
                            else None
                        ) or "Tahoma"

                    runs.append(
                        TextRun(
                            text=txt,
                            font=fam,
                            size=norm_sz,
                            color=color_hex,
                            bold=cf.fontWeight() >= QFont.Weight.Bold,
                            italic=cf.fontItalic(),
                            underline=cf.fontUnderline(),
                            strike=cf.fontStrikeOut(),
                        )
                    )
                it += 1

            if not runs and block.length() <= 1:
                runs = []

            paragraphs.append(Paragraph(level=level, props=props, runs=runs))
            p_idx += 1
            block = block.next()

        ln_spc_reduction = orig_tb.ln_spc_reduction if orig_tb else 0.0
        return TextBody(
            anchor=anchor,
            wrap=wrap,
            autofit=autofit,
            insets=insets,
            paragraphs=paragraphs,
            vert=vert,
            font_scale=font_scale,
            ln_spc_reduction=ln_spc_reduction,
        )

    # ------------------------------------------------------------------
    # Formatting APIs
    # ------------------------------------------------------------------
    def set_bold(self, enabled: bool | None = None) -> None:
        """Toggle or set bold weight on selected text or current word."""
        cursor = self.textCursor()
        cf = cursor.charFormat()
        current_bold = cf.fontWeight() >= QFont.Weight.Bold
        new_val = (not current_bold) if enabled is None else bool(enabled)

        new_fmt = QTextCharFormat()
        new_fmt.setFontWeight(QFont.Weight.Bold if new_val else QFont.Weight.Normal)
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def set_italic(self, enabled: bool | None = None) -> None:
        """Toggle or set italic style on selected text."""
        cursor = self.textCursor()
        cf = cursor.charFormat()
        new_val = (not cf.fontItalic()) if enabled is None else bool(enabled)

        new_fmt = QTextCharFormat()
        new_fmt.setFontItalic(new_val)
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def set_underline(self, enabled: bool | None = None) -> None:
        """Toggle or set underline on selected text."""
        cursor = self.textCursor()
        cf = cursor.charFormat()
        new_val = (not cf.fontUnderline()) if enabled is None else bool(enabled)

        new_fmt = QTextCharFormat()
        new_fmt.setFontUnderline(new_val)
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def set_font_size(self, size: float) -> None:
        """Set font point size for selected text."""
        if size <= 0:
            return
        font_scale = self.model.text.font_scale if self.model.text else 1.0
        new_fmt = QTextCharFormat()
        new_fmt.setFontPointSize(size * font_scale)
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def step_font_size(self, direction: int) -> None:
        """Step font size up (+1) or down (-1) through standard size ladder."""
        cursor = self.textCursor()
        cur_sz = cursor.charFormat().fontPointSize() or 18.0
        font_scale = self.model.text.font_scale if self.model.text else 1.0
        base_sz = cur_sz / font_scale

        if direction > 0:
            next_sz = next((s for s in STANDARD_FONT_SIZES if s > base_sz + 0.1), base_sz + 4.0)
        else:
            next_sz = next(
                (s for s in reversed(STANDARD_FONT_SIZES) if s < base_sz - 0.1),
                max(6.0, base_sz - 2.0),
            )
        self.set_font_size(next_sz)

    def selectAll(self) -> None:
        """Select all text in document."""
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self.setTextCursor(cursor)

    def cut(self) -> None:
        """Cut selected text to system clipboard."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            app = QApplication.instance()
            if app:
                app.clipboard().setText(cursor.selectedText())
            cursor.removeSelectedText()

    def copy(self) -> None:
        """Copy selected text to system clipboard."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            app = QApplication.instance()
            if app:
                app.clipboard().setText(cursor.selectedText())

    def paste(self) -> None:
        """Paste text from system clipboard."""
        app = QApplication.instance()
        if app:
            clip_text = app.clipboard().text()
            if clip_text:
                self.textCursor().insertText(clip_text)

    def set_font_family(self, family: str) -> None:
        """Set font family for selected text."""
        new_fmt = QTextCharFormat()
        if hasattr(new_fmt, "setFontFamilies"):
            new_fmt.setFontFamilies([family])
        else:
            new_fmt.setFontFamily(family)
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def set_font_color(self, color_name: str) -> None:
        """Set text color for selected text."""
        c = resolve_color(color_name)
        new_fmt = QTextCharFormat()
        new_fmt.setForeground(c)
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def set_text_shadow(self, enabled: bool) -> None:
        """Set shadow metadata for selected text."""
        new_fmt = QTextCharFormat()
        new_fmt.setProperty(PROP_TEXT_SHADOW, bool(enabled))
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def reset_formatting(self) -> None:
        """Reset character formatting back to level default."""
        cursor = self.textCursor()
        block = cursor.block()
        level = clamp_outline_level(block.userState())
        font_scale = self.model.text.font_scale if self.model.text else 1.0

        new_fmt = QTextCharFormat()
        new_fmt.setFontFamily("Tahoma")
        new_fmt.setFontPointSize(BODY_SIZES[level] * font_scale)
        new_fmt.setFontWeight(QFont.Weight.Normal)
        new_fmt.setFontItalic(False)
        new_fmt.setFontUnderline(False)
        new_fmt.setFontStrikeOut(False)
        new_fmt.setForeground(QColor("#000000"))
        cursor.setCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    # ------------------------------------------------------------------
    # Outline & List Indent (Demote / Promote)
    # ------------------------------------------------------------------
    def demote(self) -> None:
        """Increase indent / decrease outline rank (Tab / Alt+Shift+Right)."""
        self.indent(1)

    def promote(self) -> None:
        """Decrease indent / increase outline rank (Shift+Tab / Alt+Shift+Left)."""
        self.indent(-1)

    def indent(self, delta: int) -> None:
        """Adjust outline level of all paragraphs spanned by selection."""
        cursor = self.textCursor()
        doc = self.document()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()

        start_block = doc.findBlock(start)
        end_block = doc.findBlock(end)

        cursor.beginEditBlock()
        font_scale = self.model.text.font_scale if self.model.text else 1.0

        block = start_block
        while block.isValid():
            cur_level = clamp_outline_level(block.userState())
            new_level = clamp_outline_level(cur_level + delta)

            block_fmt = block.blockFormat()
            block_fmt.setProperty(PROP_OUTLINE_LEVEL, new_level)
            block_fmt.setLeftMargin(BODY_MARL[new_level] * font_scale)
            block_fmt.setTextIndent(BODY_INDENT[new_level] * font_scale)

            # Auto-update bullet character for the new level if char bullet is active
            bu_type = block_fmt.property(PROP_BULLET_TYPE) or "char"
            if bu_type == "char":
                block_fmt.setProperty(PROP_BULLET_CHAR, BODY_BULLETS[new_level])

            temp_cursor = QTextCursor(block)
            temp_cursor.setBlockFormat(block_fmt)
            block.setUserState(new_level)

            # Update font sizes within block if using standard level size
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    cf = frag.charFormat()
                    cur_sz = cf.fontPointSize()
                    # If matches old level size or default, update to new level size
                    old_expected = BODY_SIZES[cur_level] * font_scale
                    if abs(cur_sz - old_expected) < 0.5 or cur_sz <= 0:
                        cf.setFontPointSize(BODY_SIZES[new_level] * font_scale)
                        frag_cursor = QTextCursor(doc)
                        frag_cursor.setPosition(frag.position())
                        frag_cursor.setPosition(
                            frag.position() + frag.length(),
                            QTextCursor.MoveMode.KeepAnchor,
                        )
                        frag_cursor.setCharFormat(cf)
                it += 1

            if block == end_block:
                break
            block = block.next()

        cursor.endEditBlock()
        self.formatChanged.emit()

    def set_alignment(self, align: str) -> None:
        """Set paragraph alignment ('l', 'ctr', 'r', 'just' or long names)."""
        alias = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}
        code = alias.get(align, align)
        cursor = self.textCursor()
        block_fmt = cursor.blockFormat()
        if code == "ctr":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif code == "r":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
        elif code == "just":
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
        else:
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)
        cursor.setBlockFormat(block_fmt)
        self.formatChanged.emit()

    def set_bullet_type(self, bu_type: str, char: str | None = None) -> None:
        """Toggle or set bullet formatting ('none', 'char', 'num')."""
        alias = {"bullet": "char", "number": "num"}
        bu_code = alias.get(bu_type, bu_type)
        cursor = self.textCursor()
        block = cursor.block()
        level = clamp_outline_level(block.userState())

        block_fmt = block.blockFormat()
        block_fmt.setProperty(PROP_BULLET_TYPE, bu_code)
        if char:
            block_fmt.setProperty(PROP_BULLET_CHAR, char)
        elif bu_code == "char":
            block_fmt.setProperty(PROP_BULLET_CHAR, BODY_BULLETS[level])

        cursor.setBlockFormat(block_fmt)
        self.formatChanged.emit()

    # ------------------------------------------------------------------
    # AutoFit Execution
    # ------------------------------------------------------------------
    def apply_autofit(self, mode: str | None = None) -> None:
        """Calculate and apply Text AutoFit scaling or shape auto-sizing."""
        af_mode = mode or (self.model.text.autofit if self.model.text else "norm")
        insets = self.model.text.insets if self.model.text else (7.2, 3.6, 7.2, 3.6)
        ins_l, ins_t, ins_r, ins_b = insets

        avail_h = max(10.0, self.model.h - ins_t - ins_b)
        need_h = self.document().size().height()

        if af_mode == "norm":
            cur_scale = self.model.text.font_scale if self.model.text else 1.0
            cur_red = self.model.text.ln_spc_reduction if self.model.text else 0.0
            avail_w = max(10.0, self.model.w - ins_l - ins_r)
            cur_tb = self.to_text_body()
            new_scale, new_red = solve_norm_autofit_scale(cur_tb, avail_w, avail_h)
            if new_scale >= 0.99 and need_h > avail_h:
                new_scale = calculate_autofit_scale(need_h, avail_h, cur_scale)

            if abs(new_scale - cur_scale) > 0.005 or abs(new_red - cur_red) > 0.005:
                if self.model.text:
                    self.model.text.font_scale = new_scale
                    self.model.text.ln_spc_reduction = new_red
                # Re-scale document fonts
                if cur_scale > 0.001:
                    self._rescale_document(new_scale / cur_scale)
        elif af_mode == "shape":
            avail_w = self.document().idealWidth()
            new_w, new_h = calculate_shape_autofit_size(
                avail_w,
                need_h,
                insets,
                wrap=self.model.text.wrap if self.model.text else True,
            )
            self.model.w = new_w
            self.model.h = new_h
            self.shape_item.update()

    def _rescale_document(self, ratio: float) -> None:
        """Multiply all font sizes and margins in the document by ratio."""
        doc = self.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()

        block = doc.begin()
        while block.isValid():
            bf = block.blockFormat()
            bf.setLeftMargin(bf.leftMargin() * ratio)
            bf.setTextIndent(bf.textIndent() * ratio)
            tc = QTextCursor(block)
            tc.setBlockFormat(bf)

            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    cf = frag.charFormat()
                    sz = cf.fontPointSize()
                    if sz > 0:
                        cf.setFontPointSize(round(sz * ratio, 1))
                        frag_cursor = QTextCursor(doc)
                        frag_cursor.setPosition(frag.position())
                        frag_cursor.setPosition(
                            frag.position() + frag.length(),
                            QTextCursor.MoveMode.KeepAnchor,
                        )
                        frag_cursor.setCharFormat(cf)
                it += 1
            block = block.next()

        cursor.endEditBlock()

    # ------------------------------------------------------------------
    # Lifecycle & Commit
    # ------------------------------------------------------------------
    def commit_and_finish(self) -> None:
        """Sync changes back to shape.text model and end in-place editing."""
        if self._is_finishing:
            return
        self._is_finishing = True

        import shiboken6

        if not shiboken6.isValid(self) or not shiboken6.isValid(self.shape_item):
            return
        sc = self.scene()
        if sc is None or getattr(sc, "_is_loading_slide", False):
            self.shape_item.is_editing_text = False
            self.shape_item._text_editor = None
            return

        updated_tb = self.to_text_body()
        self.model.text = updated_tb

        # Run AutoFit before closing
        self.apply_autofit()

        # Emit completion signal
        self.editingFinished.emit(self.model.id, self.model.text)
        if hasattr(sc, "contentEdited"):
            sc.contentEdited.emit()

        # Notify parent shape item
        if shiboken6.isValid(self.shape_item):
            self.shape_item.finish_text_editing()

    def cancel_editing(self) -> None:
        """Cancel editing without committing newly typed changes."""
        if self._is_finishing:
            return
        self._is_finishing = True

        import shiboken6

        if not shiboken6.isValid(self) or not shiboken6.isValid(self.shape_item):
            return
        if self._orig_text_body is not None:
            self.model.text = self._orig_text_body
        sc = self.scene()
        if sc is None or getattr(sc, "_is_loading_slide", False):
            self.shape_item.is_editing_text = False
            self.shape_item._text_editor = None
            return
        self.shape_item.finish_text_editing()

    def _on_contents_changed(self) -> None:
        """Handle real-time document typing changes."""
        if self.model.text and self.model.text.autofit == "shape":
            self.apply_autofit("shape")

    # ------------------------------------------------------------------
    # Event Overrides
    # ------------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        modifiers = event.modifiers()

        # 1. Escape: Commit edit, exit text editing, and keep shape selected
        if key == Qt.Key.Key_Escape:
            import shiboken6

            event.accept()
            parent_item = self.shape_item
            sc = self.scene()
            self.commit_and_finish()
            if shiboken6.isValid(parent_item):
                parent_item.setSelected(True)
            if sc is not None and sc.views():
                sc.views()[0].setFocus()
            return

        # 2. Tab & Shift+Tab: Demote / Promote
        if key == Qt.Key.Key_Tab:
            event.accept()
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self.promote()
            else:
                self.demote()
            return

        # 3. Backspace: If at start of paragraph and level > 0, promote
        if key == Qt.Key.Key_Backspace and not modifiers:
            cursor = self.textCursor()
            if cursor.atBlockStart() and not cursor.hasSelection():
                level = clamp_outline_level(cursor.block().userState())
                if level > 0:
                    event.accept()
                    self.promote()
                    return

        # 4. Standard shortcuts (Ctrl+B, Ctrl+I, Ctrl+U)
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_B:
                event.accept()
                self.set_bold()
                return
            if key == Qt.Key.Key_I:
                event.accept()
                self.set_italic()
                return
            if key == Qt.Key.Key_U:
                event.accept()
                self.set_underline()
                return

        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Auto-commit when losing focus."""
        import shiboken6

        if not shiboken6.isValid(self):
            return
        super().focusOutEvent(event)
        if not shiboken6.isValid(self) or self._is_finishing:
            return
        sc = self.scene()
        if sc is None or getattr(sc, "_is_loading_slide", False):
            return
        if self._focus_moved_to_formatting_control(event):
            # Picking a font/size/colour from a toolbar must act on this editor,
            # so keep the session alive. Clicking elsewhere on the slide, switching
            # slides or saving still commits the text.
            return
        self.commit_and_finish()

    @staticmethod
    def _focus_moved_to_formatting_control(event: QFocusEvent) -> bool:
        """Return True when focus left for a popup, toolbar, or Ribbon formatting control."""
        if event.reason() == Qt.FocusReason.PopupFocusReason:
            return True
        from PySide6.QtWidgets import QApplication, QToolBar

        from atboffice.ui.components.ribbon_bar import RibbonBar

        widget = QApplication.focusWidget()
        while widget is not None:
            if isinstance(widget, (QToolBar, RibbonBar)):
                return True
            if widget.objectName() == "ribbonToolbarHost":
                return True
            widget = widget.parentWidget()
        return False

    def contextMenuEvent(self, event: Any) -> None:
        """Display rich text formatting context menu."""
        menu = QMenu()
        self._populate_context_menu(menu)
        menu.exec(event.screenPos())

    def _populate_context_menu(self, menu: QMenu) -> None:
        """Build context menu with i18n support."""
        act_cut = menu.addAction(safe_tr("Cut"))
        act_cut.triggered.connect(self.cut)
        act_copy = menu.addAction(safe_tr("Copy"))
        act_copy.triggered.connect(self.copy)
        act_paste = menu.addAction(safe_tr("Paste"))
        act_paste.triggered.connect(self.paste)
        menu.addSeparator()

        act_bold = menu.addAction(safe_tr("Bold"))
        act_bold.triggered.connect(lambda: self.set_bold())
        act_italic = menu.addAction(safe_tr("Italic"))
        act_italic.triggered.connect(lambda: self.set_italic())
        act_underline = menu.addAction(safe_tr("Underline"))
        act_underline.triggered.connect(lambda: self.set_underline())
        menu.addSeparator()

        act_inc_sz = menu.addAction(safe_tr("Increase Font Size"))
        act_inc_sz.triggered.connect(lambda: self.step_font_size(1))
        act_dec_sz = menu.addAction(safe_tr("Decrease Font Size"))
        act_dec_sz.triggered.connect(lambda: self.step_font_size(-1))
        menu.addSeparator()

        act_demote = menu.addAction(safe_tr("Increase Indent"))
        act_demote.triggered.connect(self.demote)
        act_promote = menu.addAction(safe_tr("Decrease Indent"))
        act_promote.triggered.connect(self.promote)
        menu.addSeparator()

        act_reset = menu.addAction(safe_tr("Reset Formatting"))
        act_reset.triggered.connect(self.reset_formatting)
