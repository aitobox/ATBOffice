# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-place rich text editor, outline list indent, and Text AutoFit for Lectern shapes."""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
import math
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QMimeData, QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextDocumentFragment,
    QTextFormat,
    QTextLine,
    QTextOption,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsSceneDragDropEvent,
    QGraphicsTextItem,
    QMenu,
    QStyle,
    QStyleOptionGraphicsItem,
)

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.read_only import edits
from atboffice.drawing.bullets import bullet_glyph, format_bullet_number
from atboffice.drawing.preset_geometries.text_rect import (
    lies_across,
    preset_text_rect,
    text_area,
    upright_text_rect,
)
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
    drawn_outline,
    grad_from_dict,
    grad_mid_color,
    outline_from_dict,
)
from atboffice.modules.presentation.views.editor_blocks import (
    PROP_PARA_EXTRA,
    bullet_start,
    clear_wide_bullets,
    fit_line_heights,
    set_bullet_indent,
)
from atboffice.modules.presentation.views.equation_paint import paint_equations
from atboffice.modules.presentation.views.picture_bullet_paint import (
    PICTURE_PREFIX,
    bullet_picture,
    bullet_picture_size,
    insert_picture_bullet,
)
from atboffice.modules.presentation.views.tab_stops import (
    line_cursor_x,
    qt_tab_positions,
    settle_decimal_tabs,
)
from atboffice.modules.presentation.views.text_direction import (
    apply_direction,
    fix_alignment,
    is_right_to_left,
    set_start_margin,
    start_margin,
)
from atboffice.modules.presentation.views.text_effects import (
    has_text_effects,
    paint_text_effects,
    tag_text_effects,
)
from atboffice.modules.presentation.views.text_picture_brush import (
    media_of,
    run_color,
    text_gradient_brush,
    text_outline_pen,
    text_picture_brush,
)
from atboffice.modules.presentation.views.text_spacing import (
    apply_letter_spacing,
    distribute_lines,
    is_distributed,
    letter_spacing_from_format,
    mark_distributed,
)
from atboffice.modules.presentation.views.text_underline import (
    clear_underline_style,
    paint_custom_underlines,
    reveal_untagged_underlines,
    tag_editable_underline,
    tag_underline,
    underline_attrs,
)
from atboffice.modules.presentation.views.text_warp import paint_warped_text
from atboffice.modules.presentation.views.vertical_editing import VerticalEditing
from atboffice.modules.presentation.views.vertical_layout import (
    COLUMN_MODES,
    render_vertical_text,
)
from atboffice.utils.font_registry import (
    font_style_hint,
    slide_font_families,
    stand_in_scale,
    stand_in_stretch,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem


# Custom QTextFormat property keys
PROP_OUTLINE_LEVEL = QTextFormat.Property.UserProperty + 1
PROP_BULLET_TYPE = QTextFormat.Property.UserProperty + 2
PROP_BULLET_CHAR = QTextFormat.Property.UserProperty + 3
PROP_TEXT_SHADOW = QTextFormat.Property.UserProperty + 4
PROP_LOGICAL_FONT_SIZE = QTextFormat.Property.UserProperty + 5
PROP_TEXT_LINK = QTextFormat.Property.UserProperty + 6
PROP_TEXT_FIELD = QTextFormat.Property.UserProperty + 7
PROP_TEXT_MATH = QTextFormat.Property.UserProperty + 8
PROP_TEXT_FONT_EA = QTextFormat.Property.UserProperty + 9
PROP_TEXT_BASELINE = QTextFormat.Property.UserProperty + 10
PROP_BULLET_SCHEME = QTextFormat.Property.UserProperty + 11
PROP_BULLET_START = QTextFormat.Property.UserProperty + 12
PROP_BULLET_COLOR = QTextFormat.Property.UserProperty + 13
PROP_END_PROPS = QTextFormat.Property.UserProperty + 15
PROP_TEXT_COLOR_TOKEN = QTextFormat.Property.UserProperty + 16
PROP_TEXT_LANG = QTextFormat.Property.UserProperty + 17
PROP_TEXT_GRAD = QTextFormat.Property.UserProperty + 18
PROP_TEXT_OUTLINE = QTextFormat.Property.UserProperty + 40
PROP_TEXT_EFFECTS = QTextFormat.Property.UserProperty + 44  # 41-43: text_underline
PROP_BULLET_SOURCE = QTextFormat.Property.UserProperty + 46  # 45: text_effects
PROP_TEXT_FONT_INHERITED = QTextFormat.Property.UserProperty + 47
PROP_TEXT_SIZE_INHERITED = QTextFormat.Property.UserProperty + 49
PROP_TEXT_CAP = QTextFormat.Property.UserProperty + 19
PROP_TEXT_SIZE_SOURCE = QTextFormat.Property.UserProperty + 50
PROP_TEXT_BOLD_OFF = QTextFormat.Property.UserProperty + 48
PROP_BULLET_PICTURE = QTextFormat.Property.UserProperty + 51
PROP_TEXT_FONT_CS = QTextFormat.Property.UserProperty + 52  # with the font it belongs to

#: The bullets a paragraph can have: a character, a number (two names) or a picture.
BULLETED = ("char", "num", "auto", "blip")

_PT_TO_SCENE_SCALE = 72.0 / 96.0


def pt_to_scene_pt(size_pt: float) -> float:
    """Convert logical PowerPoint point size to QTextDocument scene points (96->72 DPI)."""
    return max(1.0, float(size_pt) * _PT_TO_SCENE_SCALE)


def scene_pt_to_pt(scene_pt: float) -> float:
    """Convert QTextDocument scene points back to logical PowerPoint points."""
    return round(float(scene_pt) / _PT_TO_SCENE_SCALE, 1)


def _set_run_families(
    char_fmt: QTextCharFormat, family: str, *, weight: bool = False, replaces: bool = False
) -> None:
    """Give a run's format its face plus same-design and per-script fallbacks.

    The run's own face stays first, so it is what is saved back; when it isn't installed
    a face of the same kind is used (a monospace face for Courier New, Carlito for
    Calibri) rather than whatever the platform's default happens to be. A stand-in for a
    black face is stretched to its width, and with ``weight`` bold; ``replaces`` says the
    format takes the place of one that may be stretched.
    """
    stretch = stand_in_stretch(family)
    if stretch != 100 or replaces:
        char_fmt.setFontStretch(stretch)
    if weight and stretch != 100:
        char_fmt.setFontWeight(QFont.Weight.Bold)
    char_fmt.setFontFamilies(slide_font_families(family))
    char_fmt.setFontStyleHint(font_style_hint(family))
    # Hinted advances are whole pixels, so on Windows a line held more text than in
    # PowerPoint and wrapped elsewhere. Lay slide text out with the font's own widths.
    char_fmt.setFontHintingPreference(QFont.HintingPreference.PreferNoHinting)


def _run_shadow_key(run: Any) -> Any:
    """A hashable identity for a run's text shadow (None: the default drop shadow)."""
    fx = getattr(run, "shadow_fx", None)
    if fx is None:
        return None
    named = ((k, str(v)) for k, v in fx.to_dict().items() if k != "src")
    return (*sorted(named), ("skew", str(fx.skew)))


def _shadow_ink(fx: Any, color_resolver: Any) -> QColor:
    """The colour a text shadow is drawn in, with the shadow's own alpha."""
    if fx is None:
        return QColor(0, 0, 0, 110)
    try:
        color = QColor(color_resolver(fx.color or "#000000"))
    except Exception:
        logger.debug("Unresolvable text shadow colour %r", fx.color, exc_info=True)
        color = QColor(0, 0, 0)
    if not color.isValid():
        color = QColor(0, 0, 0)
    color.setAlphaF(max(0.0, min(1.0, color.alphaF() * float(fx.alpha))))
    return color


def _gaussian_blur_taps() -> tuple[tuple[float, float, float], ...]:
    """(x, y, weight) stamps, x and y as fractions of the blur radius, weights summing to 1.

    The centre and two rings (half and full radius) sample a Gaussian with sigma of half
    the radius, which is how far Office's blurRad softens an edge.
    """
    taps = [(0.0, 0.0, 1.0)]
    for ring, count in ((0.5, 8), (1.0, 8)):
        weight = math.exp(-((ring / 0.5) ** 2) / 2.0)
        for k in range(count):
            a = 2.0 * math.pi * (k + (0.5 if ring == 1.0 else 0.0)) / count
            taps.append((ring * math.cos(a), ring * math.sin(a), weight))
    total = sum(w for _, _, w in taps)
    return tuple((x, y, w / total) for x, y, w in taps)


_BLUR_TAPS = _gaussian_blur_taps()


def _shadow_taps(fx: Any) -> list[tuple[float, float, float]]:
    """(dx, dy, opacity) stamps that paint an ``a:outerShdw`` offset by dist along dir.

    A blurred shadow is approximated by stamps spread over the whole blur radius with
    Gaussian weights. Their opacities add up to the shadow's own alpha, so a glyph
    stroke thinner than the blur comes out lighter and softer, as Office draws it,
    rather than as a dark second copy of the text.
    """
    if fx is None:
        return [(1.0, 1.0, 1.0)]
    angle = math.radians(float(fx.angle))
    dx = float(fx.dist) * math.cos(angle)
    dy = float(fx.dist) * math.sin(angle)
    blur = max(0.0, float(fx.blur))
    if blur < 0.75:
        return [(dx, dy, 1.0)]
    return [(dx + ox * blur, dy + oy * blur, w) for ox, oy, w in _BLUR_TAPS]


def shadow_shape(fx: Any) -> QTransform:
    """How an ``a:outerShdw`` is scaled and slanted, about the point :func:`_shadow_anchor`."""
    sx, sy = abs(float(fx.sx)), float(fx.sy)
    if abs(sx - 1.0) <= 1e-3 and abs(sy - 1.0) <= 1e-3 and fx.skew == (0.0, 0.0):
        return QTransform()
    kx, ky = (math.tan(math.radians(angle)) for angle in fx.skew)
    return QTransform(sx, ky, kx, sy, 0.0, 0.0)


def _shadow_anchor(rect: QRectF, algn: str | None) -> tuple[float, float]:
    """The point an ``a:outerShdw``'s sx/sy scale is taken about (its ``algn``)."""
    a = algn or "b"
    if a in ("tl", "l", "bl"):
        x = rect.left()
    elif a in ("tr", "r", "br"):
        x = rect.right()
    else:
        x = rect.center().x()
    if a in ("tl", "t", "tr"):
        y = rect.top()
    elif a in ("bl", "b", "br"):
        y = rect.bottom()
    else:
        y = rect.center().y()
    return x, y


def compute_paragraph_prefixes(paragraphs: list[Paragraph]) -> list[tuple[str, str]]:
    """Compute (bu_type, prefix_text) for each paragraph, numbering per outline level."""
    counters: dict[int, int] = {}
    # A list restarts when its numbering scheme or start value changes.
    styles: dict[int, tuple[str | None, int]] = {}
    results: list[tuple[str, str]] = []
    for para in paragraphs:
        level = clamp_outline_level(para.level)
        bu_info = para.props.get("bu")
        bu_type = bu_info.get("t", "none") if isinstance(bu_info, dict) else "none"
        if bu_type == "char":
            bu_char = bu_info.get("ch", BODY_BULLETS[level]) if isinstance(bu_info, dict) else "•"
            for lv in [k for k in counters if k >= level]:
                del counters[lv]
            results.append(("char", bullet_glyph(bu_char)))
        elif bu_type in ("num", "auto"):
            for lv in [k for k in counters if k > level]:
                del counters[lv]
            scheme = bu_info.get("scheme") if isinstance(bu_info, dict) else None
            try:
                start_at = int((bu_info.get("start", 1) if isinstance(bu_info, dict) else 1) or 1)
            except (TypeError, ValueError):
                start_at = 1
            if level not in counters or styles.get(level) != (scheme, start_at):
                counters[level] = start_at
            else:
                counters[level] += 1
            styles[level] = (scheme, start_at)
            results.append((bu_type, format_bullet_number(counters[level], scheme)))
        else:
            # Plain text ends the lists at its level and below it; an outer one goes on (#1042).
            for lv in [k for k in counters if k >= level]:
                del counters[lv]
            results.append(("blip", PICTURE_PREFIX) if bu_type == "blip" else ("none", ""))
    return results


def drawn_paragraph_prefixes(paragraphs: list[Paragraph]) -> list[tuple[str, str]]:
    """``compute_paragraph_prefixes`` without those of empty paragraphs.

    PowerPoint draws no bullet or number there (#1166); an empty paragraph still counts.
    """
    return [
        found if any(run.text or run.field for run in para.runs) else ("none", "")
        for para, found in zip(paragraphs, compute_paragraph_prefixes(paragraphs), strict=True)
    ]


def bullet_color(para: Paragraph) -> str | None:
    """The colour a paragraph's bullet has of its own (``a:buClr``), or None."""
    bullet = para.props.get("bu")
    color = bullet.get("c") if isinstance(bullet, dict) else None
    return str(color) if color else None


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


def keep_bullets_inline(doc: QTextDocument, bullets: dict[int, int]) -> None:
    """Keep a bullet on the line of its text when the first word is wider than that line (#1043).

    ``bullets`` maps the number of each block that starts with a bullet or number to the length
    of that prefix, its tab included. Qt breaks such a line after the tab, whatever follows it;
    PowerPoint breaks the word. So the word gets a chance to break where the line is full.
    """
    if not bullets:
        return
    doc.size()  # lays the document out, so that its lines can be read
    for number, length in bullets.items():
        block = doc.findBlockByNumber(number)
        if is_right_to_left(block.blockFormat()):
            continue  # the measuring below runs from the left
        layout = block.layout()
        if layout.lineCount() < 2 or layout.lineAt(0).textLength() > length:
            continue
        if block.text()[length : length + 1] in ("", "\u2028"):
            continue  # the line ends there by itself
        first, second = layout.lineAt(0), layout.lineAt(1)
        room = first.x() + first.width() - line_cursor_x(first, length)
        limit = line_cursor_x(second, length) + room
        at = second.textStart() + second.textLength()
        if line_cursor_x(second, at) > limit:
            at = second.xToCursor(limit, QTextLine.CursorPosition.CursorOnCharacter)
        if at <= length:
            continue  # not even one character fits beside the bullet
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + at)
        cursor.joinPreviousEditBlock()  # part of filling the document, not an edit
        cursor.insertText("\u200b")  # a zero-width space
        cursor.endEditBlock()


def spacing_points(spacing: Any, size: float, font_scale: float) -> float:
    """An ``a:spcBef`` or ``a:spcAft`` in points, beside text of ``size``."""
    if not isinstance(spacing, dict):
        return 0.0
    if spacing.get("pts") is not None:
        return float(spacing["pts"]) * font_scale
    return float(spacing["pct"]) / 100.0 * size if spacing.get("pct") is not None else 0.0


def empty_paragraph_size(para: Paragraph, default: float) -> float:
    """The size of a paragraph without runs, from its ``a:endParaRPr`` (#1209).

    ``default`` is that of one whose end says none, and of paragraphs with text.
    """
    size = None if para.runs else para.end_props.get("sz")
    valid = isinstance(size, (int, float)) and math.isfinite(size) and size > 0.0
    return float(size) if valid else default


def fit_single_line_heights(doc: QTextDocument, paragraphs: list[Paragraph]) -> None:
    """Give a one-line paragraph the height of its largest run, as PowerPoint does (#954).

    ``doc`` holds ``paragraphs`` with line heights that come from their first runs. A larger
    run after a small one would then run into the line above, as in a two-line seal or badge.
    Exact spacing (``spcPts``) stays, and so do paragraphs that wrap.
    """
    if doc.blockCount() != len(paragraphs):
        return  # a line break in a run made a block of its own
    block = doc.begin()
    laid_out = False
    for para in paragraphs:
        sizes = [run.size for run in para.runs if run.text and not run.baseline]
        first = para.runs[0].size if para.runs else None
        tallest = max((size for size in sizes if size is not None), default=0.0)
        exact = (para.props.get("lnSpc") or {}).get("pts") is not None
        if first and tallest > first and not exact:
            if not laid_out:
                doc.size()  # lays the document out, so that its lines can be counted
                laid_out = True
            if block.layout().lineCount() == 1:
                fmt = block.blockFormat()
                fmt.setLineHeight(fmt.lineHeight() * tallest / first, fmt.lineHeightType())
                QTextCursor(block).setBlockFormat(fmt)
        block = block.next()


def centered_block_shift(doc: QTextDocument, width: float) -> float:
    """How far to move the lines of ``doc`` along themselves for ``anchorCtr`` (#1167).

    The text is as wide as its longest line, and that block is centred in ``width``.
    """
    doc.size()  # lays the document out, so that its lines can be read
    left, right = math.inf, -math.inf
    block = doc.begin()
    while block.isValid():
        layout = block.layout()
        for i in range(layout.lineCount()):
            ink = layout.lineAt(i).naturalTextRect().translated(layout.position())
            left, right = min(left, ink.left()), max(right, ink.right())
        block = block.next()
    return (width - (right - left)) / 2.0 - left if left < right else 0.0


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
            pass  # Another QApplication is starting; QTextDocument works without one.

    doc = QTextDocument()
    doc.setDocumentMargin(0.0)
    doc.setTextWidth(max(10.0, avail_w))
    apply_default_tab_stop(doc, text_body.paragraphs)

    cursor = QTextCursor(doc)
    cursor.beginEditBlock()

    paragraphs = text_body.paragraphs if text_body.paragraphs else [Paragraph(level=0)]
    prefixes = drawn_paragraph_prefixes(paragraphs)
    bullets: dict[int, int] = {}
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
        elif algn in ("just", "dist"):
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
            mark_distributed(block_fmt, algn)
        else:
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

        bu_type, bu_prefix = prefixes[p_idx]
        has_bullet = bu_type in BULLETED and bool(bu_prefix)

        mar_l_raw = para.props.get("marL")
        if (
            isinstance(mar_l_raw, (int, float))
            and not isinstance(mar_l_raw, bool)
            and math.isfinite(mar_l_raw)
        ):
            mar_l = float(mar_l_raw)
        elif has_bullet:
            mar_l = BODY_MARL[level]
        else:
            mar_l = 0.0

        indent_raw = para.props.get("indent")
        if (
            isinstance(indent_raw, (int, float))
            and not isinstance(indent_raw, bool)
            and math.isfinite(indent_raw)
        ):
            indent = float(indent_raw)
        elif has_bullet:
            indent = BODY_INDENT[level]
        else:
            indent = 0.0
        block_fmt.setLeftMargin(mar_l)
        block_fmt.setTextIndent(indent)
        if has_bullet or para.tab_stops:
            block_fmt.setTabPositions(
                qt_tab_positions(para.tab_stops, mar_l, indent, bullet_prefix=has_bullet)
            )
        apply_direction(block_fmt, para.rtl)

        # Line spacing & reduction
        first_run_sz = (
            para.runs[0].size
            if (para.runs and para.runs[0].size is not None)
            else empty_paragraph_size(para, BODY_SIZES[level])
        ) * font_scale
        ln_spc = para.props.get("lnSpc")
        if ln_spc and isinstance(ln_spc, dict):
            if "pct" in ln_spc and ln_spc["pct"] is not None:
                ln_pct = float(ln_spc["pct"]) / 100.0
                factor = max(0.3, ln_pct * 1.2 * (1.0 - ln_spc_reduction))
                block_fmt.setLineHeight(
                    max(4.0, first_run_sz * factor),
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )
            elif "pts" in ln_spc and ln_spc["pts"] is not None:
                ln_pts = max(4.0, float(ln_spc["pts"]) * (1.0 - ln_spc_reduction) * font_scale)
                block_fmt.setLineHeight(
                    ln_pts,
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )
        elif ln_spc_reduction > 0.0:
            factor = max(0.3, 1.2 * (1.0 - ln_spc_reduction))
            block_fmt.setLineHeight(
                max(4.0, first_run_sz * factor),
                QTextBlockFormat.LineHeightTypes.FixedHeight.value,
            )
        else:
            block_fmt.setLineHeight(
                max(4.0, first_run_sz * 1.2),
                QTextBlockFormat.LineHeightTypes.FixedHeight.value,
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

        runs = para.runs if para.runs else [TextRun()]
        for r_idx, run in enumerate(runs):
            char_fmt = QTextCharFormat()
            fam = run.font or "Tahoma"
            _set_run_families(char_fmt, fam, weight=True)

            sz = (
                run.size if run.size is not None else empty_paragraph_size(para, BODY_SIZES[level])
            ) * font_scale
            char_fmt.setFontPointSize(pt_to_scene_pt(sz))
            if run.bold:
                char_fmt.setFontWeight(QFont.Weight.Bold)
            if run.italic:
                char_fmt.setFontItalic(True)
            apply_letter_spacing(char_fmt, run.spc, font_scale)

            prefix = ""
            if r_idx == 0 and bu_type == "blip":
                bullet = para.props["bu"]
                height = bullet_picture_size(bullet, sz, font_scale)
                bullets[cursor.blockNumber()] = insert_picture_bullet(
                    cursor, bullet, char_fmt, height, -indent
                )
            elif r_idx == 0 and has_bullet:
                prefix = f"{bu_prefix}\t"
                bullets[cursor.blockNumber()] = len(prefix)

            cursor.insertText(prefix + run.text, char_fmt)

    cursor.endEditBlock()
    keep_bullets_inline(doc, bullets)
    fit_single_line_heights(doc, paragraphs)
    settle_decimal_tabs(doc)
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


def _apply_run_cap_and_grad(
    char_fmt: QTextCharFormat,
    run: TextRun,
    color_resolver: Any,
    font_scale: float = 1.0,
    picture_brush: Callable[[TextRun], QBrush | None] = lambda _run: None,
) -> None:
    """Show a run's capitals setting, gradient text fill and glyph outline."""
    if run.cap == "all":
        char_fmt.setFontCapitalization(QFont.Capitalization.AllUppercase)
    elif run.cap == "small":
        char_fmt.setFontCapitalization(QFont.Capitalization.SmallCaps)
    if run.cap:
        char_fmt.setProperty(PROP_TEXT_CAP, str(run.cap))
    if run.grad and not run.link:
        char_fmt.setForeground(picture_brush(run) or text_gradient_brush(run.grad, color_resolver))
        char_fmt.setProperty(PROP_TEXT_GRAD, json.dumps(run.grad))
    outline = drawn_outline(run)
    if outline:
        width = pt_to_scene_pt(float(outline.get("w", 0.75)) * font_scale)
        char_fmt.setTextOutline(text_outline_pen(outline, color_resolver, width))
    if run.outline:
        char_fmt.setProperty(PROP_TEXT_OUTLINE, json.dumps(run.outline))


def _effects_from_prop(cf: QTextCharFormat) -> dict[str, str] | None:
    """Read back the effects that are only kept for saving (#974)."""
    raw = str(cf.property(PROP_TEXT_EFFECTS)) if cf.hasProperty(PROP_TEXT_EFFECTS) else ""
    return json.loads(raw) if raw else None


def _outline_from_prop(cf: QTextCharFormat) -> dict[str, Any] | None:
    """Read back the run outline stored on a character format."""
    raw = str(cf.property(PROP_TEXT_OUTLINE)) if cf.hasProperty(PROP_TEXT_OUTLINE) else ""
    if not raw:
        return None
    try:
        return outline_from_dict(json.loads(raw))
    except ValueError:
        logger.debug("Ignoring unreadable text outline", exc_info=True)
        return None


def _grad_from_prop(cf: QTextCharFormat) -> dict[str, Any] | None:
    """Read back the run gradient stored on a character format."""
    raw = str(cf.property(PROP_TEXT_GRAD)) if cf.hasProperty(PROP_TEXT_GRAD) else ""
    if not raw:
        return None
    try:
        return grad_from_dict(json.loads(raw))
    except ValueError:
        logger.debug("Ignoring unreadable text gradient", exc_info=True)
        return None


def _cap_from_format(cf: QTextCharFormat) -> str | None:
    """Read back the run's capitals setting from a character format."""
    caps = cf.fontCapitalization()
    if caps == QFont.Capitalization.AllUppercase:
        return "all"
    if caps == QFont.Capitalization.SmallCaps:
        return "small"
    stored = cf.property(PROP_TEXT_CAP) if cf.hasProperty(PROP_TEXT_CAP) else None
    return "none" if stored == "none" else None


def _complex_font(cf: QTextCharFormat) -> tuple[str | None, str]:
    """``TextRun.cs_latin`` and ``font_cs`` as stored on a character format."""
    raw = cf.property(PROP_TEXT_FONT_CS)
    latin, font_cs = json.loads(str(raw)) if raw else (None, "")
    return latin, font_cs


def _run_look(cf: QTextCharFormat, size: float) -> TextRun:
    """The formatting of ``cf`` as a run without text, for the Font dialog."""
    families = cf.fontFamilies()
    family = families[0] if isinstance(families, list) and families else cf.font().family()
    token = cf.property(PROP_TEXT_COLOR_TOKEN) if cf.hasProperty(PROP_TEXT_COLOR_TOKEN) else ""
    baseline = cf.property(PROP_TEXT_BASELINE) if cf.hasProperty(PROP_TEXT_BASELINE) else 0
    u_style, u_cmpd = underline_attrs(cf)
    return TextRun(
        font=family,
        font_ea=str(cf.property(PROP_TEXT_FONT_EA) or "") or None,
        size=size,
        color=str(token or "") or cf.foreground().color().name(),
        bold=cf.fontWeight() >= QFont.Weight.Bold,
        italic=cf.fontItalic(),
        underline=cf.fontUnderline(),
        u_style=u_style,
        u_cmpd=u_cmpd,
        strike=cf.fontStrikeOut(),
        baseline=int(baseline or 0),
        cap=_cap_from_format(cf),
        spc=letter_spacing_from_format(cf),
    )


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


def _first_line_rise(doc: QTextDocument) -> float:
    """How far the face of the first line reaches above the text, for lines of a set height."""
    layout = doc.begin().layout()
    line = layout.lineAt(0)
    return max(0.0, -(layout.position().y() + line.y())) if line.isValid() else 0.0


def anchor_offset(anchor: str, box_h: float, text_h: float) -> float:
    """How far below the top of its box text ``text_h`` high starts.

    Centred text taller than the box runs out of it above and below alike (#1208).
    """
    if anchor == "ctr":
        return (box_h - text_h) / 2.0
    return max(0.0, box_h - text_h) if anchor == "b" else 0.0


def overflow_clip(text_rect: QRectF) -> QRectF:
    """Clip for wrapped text: rows past the bottom are cut, glyphs wider than the box are not.

    PowerPoint lets a glyph wider than a narrow text box (a 115 pt character in
    a 50 pt column) spill out at the sides instead of cutting it in half.
    """
    spill = 100000.0
    return QRectF(
        text_rect.x() - spill, text_rect.y(), text_rect.width() + 2 * spill, text_rect.height()
    )


def center_overflowing_lines(doc: QTextDocument, box_w: float) -> None:
    """Centre a wrapped line wider than its box on the box, as PowerPoint does.

    A line holding one unbreakable glyph or word wider than the box is pinned to
    the left edge by Qt; a centred (or right-aligned) paragraph keeps it centred
    (or flush right) and lets it run out of the box.
    """
    doc.size()  # lay the document out so its lines exist
    block = doc.begin()
    while block.isValid():
        align = block.blockFormat().alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        if align & (Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignRight):
            layout = block.layout()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                natural = line.naturalTextWidth()
                if natural <= box_w + 0.01:
                    continue
                over = natural - box_w
                x = -over / 2.0 if align & Qt.AlignmentFlag.AlignHCenter else -over
                line.setPosition(QPointF(x, line.position().y()))
        block = block.next()


DEFAULT_TAB_STOP_PT = 72.0  # DrawingML defTabSz default (914400 EMU)


def default_tab_stop(paragraphs: list[Paragraph] | None) -> float:
    """The default tab stop distance of a text body, in points.

    PowerPoint keeps ``defTabSz`` per paragraph; Qt has one distance per
    document, so the first paragraph that sets it wins.
    """
    for para in paragraphs or []:
        raw = para.props.get("defTabSz")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            if math.isfinite(raw) and raw > 0:
                return float(raw)
    return DEFAULT_TAB_STOP_PT


def apply_default_tab_stop(doc: QTextDocument, paragraphs: list[Paragraph] | None) -> None:
    """Give ``doc`` PowerPoint's tab spacing instead of Qt's 80 px default."""
    opt = doc.defaultTextOption()
    opt.setTabStopDistance(default_tab_stop(paragraphs))
    doc.setDefaultTextOption(opt)


def center_unwrapped_lines(doc: QTextDocument, box_w: float) -> float:
    """Lay out non-wrapping text wider than its box the way PowerPoint does.

    Qt pins a line that overflows its text width to the left edge, whatever its
    alignment. PowerPoint keeps a centred line centred on the box and lets it run
    out on both sides (a right-aligned line runs out on the left). The document is
    widened to its longest line, and the returned x shift puts the box's centre
    back under the document's centre; left- and right-aligned blocks get margins
    that keep them on the box's own edges.
    """
    ideal = doc.idealWidth()
    if ideal <= box_w + 0.01:
        return 0.0
    shift = (ideal - box_w) / 2.0
    block = doc.begin()
    while block.isValid():
        fmt = block.blockFormat()
        align = fmt.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        if align & Qt.AlignmentFlag.AlignHCenter:
            pass
        elif align & Qt.AlignmentFlag.AlignRight:
            fmt.setRightMargin(fmt.rightMargin() + shift)
        else:
            fmt.setLeftMargin(fmt.leftMargin() + shift)
        QTextCursor(block).setBlockFormat(fmt)
        block = block.next()
    doc.setTextWidth(ideal)
    return -shift


def fill_columns(doc: QTextDocument, col_w: float, height: float) -> None:
    """Break ``doc`` into columns as PowerPoint does: each is filled before the next begins.

    PowerPoint does not even the columns out (#1217). Each page of ``doc`` is one column.
    """
    doc.setTextWidth(col_w)
    doc.setPageSize(QSizeF(col_w, height))


class ShapeTextEditorItem(VerticalEditing, QGraphicsTextItem):
    """In-place interactive rich text editor attached to a ShapeGraphicsItem."""

    editingFinished = Signal(str, object)  # (shape_id, TextBody)
    formatChanged = Signal()

    def __init__(
        self,
        shape_item: ShapeGraphicsItem,
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent or shape_item)
        self.shape_item = shape_item
        self.model = shape_item.model
        self._is_finishing = False
        self._orig_text_body = copy.deepcopy(self.model.text) if self.model.text else None
        self._math_refs: dict[str, Any] = {}
        self._is_fitting = False

        self.setZValue(200.0)
        self._read_only: bool = shape_item.is_read_only()
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            if self._read_only
            else Qt.TextInteractionFlag.TextEditorInteraction
        )
        self.setTabChangesFocus(False)  # Intercept Tab for outline demote/promote

        # Load text model into document first, then align geometry with vertical anchor
        self.load_from_text_body(self.model.text)
        self._sync_geometry_from_shape()

        # Filling in the text was no edit: undoing it would empty the shape.
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)

        # Connect contents change
        self.document().contentsChanged.connect(self._on_contents_changed)

    def is_read_only(self) -> bool:
        """Whether the text was opened only to select and copy it."""
        return self._read_only

    def _text_frame(self, w: float, h: float) -> QRectF:
        """The part of a ``w`` x ``h`` shape like this one that holds its text."""
        shape = self.model
        frame = preset_text_rect(shape.geom, w, h, shape.flip_h, shape.flip_v, shape.adj)
        return upright_text_rect(frame, shape.rot) if self._is_upright() else frame

    def _is_upright(self) -> bool:
        return bool(self.model.text and self.model.text.upright)

    def _box_size(self, w: float, h: float) -> tuple[float, float]:
        """``w`` and ``h`` of the shape as its text sees them, or back again."""
        return (h, w) if self._is_upright() and lies_across(self.model.rot) else (w, h)

    def _sync_geometry_from_shape(self) -> None:
        """Update editor position and bounds matching shape insets and vertical anchor."""
        w = max(10.0, self.model.w)
        h = max(10.0, self.model.h)
        insets = self.model.text.insets if self.model.text else (7.2, 3.6, 7.2, 3.6)
        frame = self._text_frame(w, h)
        area = text_area(frame, insets, *self._box_size(w, h))
        avail_w, avail_h = area.width(), area.height()

        doc = self.document()
        doc.setDocumentMargin(0.0)
        doc.setTextWidth(avail_w)
        if self.is_vertical():
            # The columns find their own places in the room there is for text (#1370).
            self._column_room = (avail_w, avail_h)
            self.setPos(area.topLeft())
            if self._is_upright():
                self.setTransformOriginPoint(frame.center() - self.pos())
                self.setRotation(-self.model.rot)
            self._refresh_columns()
            return

        doc_h = doc.size().height()
        anchor = self.model.text.anchor if self.model.text else "t"
        dy = anchor_offset(anchor, avail_h, doc_h)

        body = self.model.text
        along = 0.0
        if body and body.anchor_ctr and body.wrap and not body.vert and body.cols <= 1:
            along = centered_block_shift(doc, avail_w)
        self.setPos(area.x() + along, area.y() + dy)
        self.setTextWidth(avail_w)
        if self._is_upright():
            self.setTransformOriginPoint(frame.center() - self.pos())
            self.setRotation(-self.model.rot)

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
        turn: float = 0.0,
    ) -> None:
        """Render formatted multiline text for static canvas painting.

        ``turn`` degrees turn the text, laid out for ``text_rect``, about the centre of it.
        """
        if not text_body or text_body.is_empty():
            return
        if turn:
            center = text_rect.center()
            painter.save()
            painter.translate(center)
            painter.rotate(turn)
            painter.translate(-center)
            ShapeTextEditorItem.render_static_text(
                painter,
                text_body,
                text_rect,
                color_resolver,
                slide_index,
                presentation,
                autofit_cache_host,
            )
            painter.restore()
            return

        app = QApplication.instance()
        if app is None:
            try:
                import sys

                app = QApplication(sys.argv if sys.argv else [""])
            except Exception:
                pass  # Another QApplication is starting; QTextDocument works without one.

        vert = getattr(text_body, "vert", None)
        media = media_of(presentation)
        if paint_warped_text(painter, text_body, text_rect, color_resolver, media):
            return
        if not vert and paint_equations(painter, text_body, text_rect, color_resolver):
            return
        if vert in COLUMN_MODES:
            render_vertical_text(
                painter, text_body, text_rect, color_resolver, slide_index, presentation
            )
            return

        doc = QTextDocument()
        doc.setDocumentMargin(0.0)
        avail_w = max(10.0, text_rect.width())
        avail_h = max(10.0, text_rect.height())
        rotated_vert = vert in ("vert", "vert270")
        layout_w = avail_h if rotated_vert else avail_w
        layout_h = avail_w if rotated_vert else avail_h

        text_box = QRectF(0.0, 0.0, layout_w, layout_h)
        num_cols = getattr(text_body, "cols", 1)
        col_gap = getattr(text_body, "col_gap", 0.0)
        rtl_col = getattr(text_body, "rtl_col", False)

        apply_default_tab_stop(doc, text_body.paragraphs)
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
                        tuple((r.size, r.bold, r.font, r.spc, len(r.text)) for r in p.runs),
                        empty_paragraph_size(p, 0.0),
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
        prefixes = drawn_paragraph_prefixes(paragraphs)
        # One layer per distinct a:outerShdw: each holds the whole text laid out the same way,
        # with only that shadow's runs inked, and is painted offset (and blurred) under the text.
        shadow_layers: dict[Any, tuple[Any, QTextDocument, QTextCursor]] = {}
        for p in paragraphs:
            for r in p.runs:
                if not getattr(r, "shadow", False):
                    continue
                key = _run_shadow_key(r)
                if key in shadow_layers:
                    continue
                layer_doc = QTextDocument()
                layer_doc.setDocumentMargin(0.0)
                layer_doc.setDefaultTextOption(doc.defaultTextOption())
                layer_doc.setTextWidth(doc.textWidth())
                if num_cols > 1:
                    layer_doc.setPageSize(doc.pageSize())
                layer_cursor = QTextCursor(layer_doc)
                layer_cursor.beginEditBlock()
                shadow_layers[key] = (getattr(r, "shadow_fx", None), layer_doc, layer_cursor)

        bullets: dict[int, int] = {}  # block number -> length of its bullet and tab
        prev_spc_aft = 0.0
        ink_pad = 0.0  # centres scaled stand-in characters in their cells
        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                cursor.insertBlock()
                for _fx, _ldoc, layer_cursor in shadow_layers.values():
                    layer_cursor.insertBlock()

            level = clamp_outline_level(para.level)
            block_fmt = QTextBlockFormat()

            # Alignment
            algn = para.props.get("algn", "l")
            if algn == "ctr":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            elif algn == "r":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
            elif algn in ("just", "dist"):
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
                mark_distributed(block_fmt, algn)
            else:
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

            # Bullet / Numbering info & margins
            bu_type, bu_prefix = prefixes[p_idx]
            has_bullet = bu_type in BULLETED and bool(bu_prefix)

            if has_bullet:
                mar_l_raw = para.props.get("marL")
                mar_l = (
                    float(mar_l_raw)
                    if isinstance(mar_l_raw, (int, float))
                    and not isinstance(mar_l_raw, bool)
                    and math.isfinite(mar_l_raw)
                    else BODY_MARL[level]
                )
                indent_raw = para.props.get("indent")
                indent = (
                    float(indent_raw)
                    if isinstance(indent_raw, (int, float))
                    and not isinstance(indent_raw, bool)
                    and math.isfinite(indent_raw)
                    else BODY_INDENT[level]
                )
                block_fmt.setLeftMargin(mar_l)
                block_fmt.setTextIndent(indent)
                block_fmt.setTabPositions(
                    qt_tab_positions(para.tab_stops, mar_l, indent, bullet_prefix=True)
                )
            else:
                mar_l_raw = para.props.get("marL")
                mar_l_val = (
                    float(mar_l_raw)
                    if isinstance(mar_l_raw, (int, float))
                    and not isinstance(mar_l_raw, bool)
                    and math.isfinite(mar_l_raw)
                    else 0.0
                )
                block_fmt.setLeftMargin(mar_l_val)
                block_fmt.setTextIndent(0.0)
                if para.tab_stops:
                    block_fmt.setTabPositions(qt_tab_positions(para.tab_stops, mar_l_val, 0.0))
            apply_direction(block_fmt, para.rtl)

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
                else (BODY_SIZES[level] if para.runs else empty_paragraph_size(para, fallback_sz))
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
                block_fmt.setTopMargin(prev_spc_aft + curr_spc_bef)
            else:
                block_fmt.setTopMargin(0.0)
            block_fmt.setBottomMargin(0.0)
            prev_spc_aft = curr_spc_aft

            cursor.setBlockFormat(block_fmt)
            for _fx, _ldoc, layer_cursor in shadow_layers.values():
                layer_cursor.setBlockFormat(block_fmt)

            runs = para.runs if para.runs else [TextRun()]
            for r_idx, run in enumerate(runs):
                char_fmt = QTextCharFormat()
                fam = run.font or "Tahoma"
                _set_run_families(char_fmt, fam, weight=True)

                sz = (
                    run.size if run.size is not None else empty_paragraph_size(para, fallback_sz)
                ) * font_scale
                char_fmt.setFontPointSize(pt_to_scene_pt(sz))
                if run.bold:
                    char_fmt.setFontWeight(QFont.Weight.Bold)
                if run.italic:
                    char_fmt.setFontItalic(True)
                if run.underline or bool(run.link):
                    char_fmt.setFontUnderline(True)
                    tag_underline(char_fmt, run)
                if run.strike:
                    char_fmt.setFontStrikeOut(True)
                if run.baseline > 0:
                    char_fmt.setVerticalAlignment(
                        QTextCharFormat.VerticalAlignment.AlignSuperScript
                    )
                elif run.baseline < 0:
                    char_fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSubScript)
                if run.link:
                    char_fmt.setForeground(color_resolver("hlink"))
                else:
                    char_fmt.setForeground(run_color(run, color_resolver))
                _apply_run_cap_and_grad(
                    char_fmt,
                    run,
                    color_resolver,
                    font_scale,
                    lambda r: text_picture_brush(r.grad, media, text_box),
                )
                spc = run.spc
                ink_scale = stand_in_scale(run.font_ea or run.font)
                if ink_scale < 1.0:
                    # Draw the stand-in smaller, but keep the advance of the real face.
                    char_fmt.setFontPointSize(pt_to_scene_pt(sz * ink_scale))
                    spc = (spc or 0.0) + sz * (1.0 - ink_scale) / font_scale
                    ink_pad = max(ink_pad, sz * (1.0 - ink_scale) / 2.0)
                apply_letter_spacing(char_fmt, spc, font_scale)

                prefix = ""
                if r_idx == 0 and bu_type == "blip":
                    bullet = para.props["bu"]
                    height = bullet_picture_size(bullet, sz, font_scale)
                    picture = bullet_picture(bullet, media)
                    bullets[cursor.blockNumber()] = insert_picture_bullet(
                        cursor, bullet, char_fmt, height, -indent, picture
                    )
                    for _fx, _ldoc, layer_cursor in shadow_layers.values():
                        insert_picture_bullet(
                            layer_cursor, bullet, char_fmt, height, -indent, picture, visible=False
                        )
                elif r_idx == 0 and has_bullet:
                    prefix = f"{bu_prefix}\t"
                    bullets[cursor.blockNumber()] = len(prefix)

                display_text = evaluate_field_text(run, slide_index, presentation)
                tag_text_effects(char_fmt, run.effects)
                own_color = bullet_color(para) if prefix else None
                if own_color:
                    prefix_fmt = QTextCharFormat(char_fmt)
                    prefix_fmt.setForeground(color_resolver(own_color))
                    cursor.insertText(prefix, prefix_fmt)
                    cursor.insertText(display_text, char_fmt)
                else:
                    cursor.insertText(prefix + display_text, char_fmt)
                run_key = _run_shadow_key(run) if getattr(run, "shadow", False) else None
                for key, (fx, _ldoc, layer_cursor) in shadow_layers.items():
                    shd_fmt = QTextCharFormat(char_fmt)
                    if key == run_key:
                        shd_fmt.setForeground(_shadow_ink(fx, color_resolver))
                    else:
                        shd_fmt.setForeground(QColor(0, 0, 0, 0))
                    shd_fmt.setFontUnderline(char_fmt.fontUnderline() and key == run_key)
                    layer_cursor.insertText(prefix + display_text, shd_fmt)

        cursor.endEditBlock()
        keep_bullets_inline(doc, bullets)
        fit_single_line_heights(doc, paragraphs)
        settle_decimal_tabs(doc)
        for _fx, layer_doc, layer_cursor in shadow_layers.values():
            layer_cursor.endEditBlock()
            keep_bullets_inline(layer_doc, bullets)
            fit_single_line_heights(layer_doc, paragraphs)
            settle_decimal_tabs(layer_doc)

        if text_body.wrap and any(p.props.get("algn") == "dist" for p in paragraphs):
            distribute_lines(doc)
            for _fx, layer_doc, _lc in shadow_layers.values():
                distribute_lines(layer_doc)

        x_shift = 0.0
        if not text_body.wrap and not rotated_vert and num_cols <= 1:
            x_shift = center_unwrapped_lines(doc, layout_w)
            for _fx, layer_doc, _lc in shadow_layers.values():
                center_unwrapped_lines(layer_doc, layout_w)
        elif not rotated_vert and num_cols <= 1:
            center_overflowing_lines(doc, layout_w)
            for _fx, layer_doc, _lc in shadow_layers.values():
                center_overflowing_lines(layer_doc, layout_w)
            if text_body.anchor_ctr:
                x_shift = centered_block_shift(doc, layout_w)  # of left text too (#1361)

        inked = [r for p in paragraphs for r in p.runs if r.text.strip()]
        if ink_pad and all(stand_in_scale(r.font_ea or r.font) < 1.0 for r in inked):
            x_shift += ink_pad

        glows = has_text_effects(doc)
        along = 0.0
        if rotated_vert and text_body.anchor_ctr and text_body.wrap:
            along = centered_block_shift(doc, layout_w)

        def _paint_doc_layout(
            target_doc: QTextDocument, dx: float = 0.0, dy_off: float = 0.0
        ) -> None:
            effects = glows and target_doc is doc
            painter.save()
            if rotated_vert:
                if text_body.wrap:
                    painter.setClipRect(text_rect)
                cx = text_rect.center().x()
                cy = text_rect.center().y()
                painter.translate(cx + dx, cy + dy_off)
                painter.rotate(-90.0 if vert == "vert270" else 90.0)
                doc_h = target_doc.size().height()
                dy = anchor_offset(text_body.anchor, layout_h, doc_h)
                painter.translate(-layout_w / 2.0 + along, -layout_h / 2.0 + dy)
                draw_w = layout_w if text_body.wrap else max(layout_w, target_doc.size().width())
                if effects:
                    paint_text_effects(painter, target_doc, color_resolver)
                target_doc.drawContents(painter, QRectF(0.0, 0.0, draw_w, max(layout_h, doc_h)))
                paint_custom_underlines(painter, target_doc)
                painter.restore()
                return

            if text_body.wrap:
                painter.setClipRect(overflow_clip(text_rect))

            if num_cols > 1:
                col_w = max(10.0, (avail_w - (num_cols - 1) * col_gap) / num_cols)
                col_h = avail_h
                fill_columns(target_doc, col_w, col_h)
                for c in range(min(num_cols, target_doc.pageCount())):
                    col_x = (
                        (num_cols - 1 - c) * (col_w + col_gap) if rtl_col else c * (col_w + col_gap)
                    )
                    col_clip = QRectF(text_rect.x() + col_x, text_rect.y(), col_w, col_h)
                    painter.save()
                    painter.setClipRect(col_clip)
                    painter.translate(
                        text_rect.x() + col_x + dx, text_rect.y() - c * col_h + dy_off
                    )
                    if effects:
                        paint_text_effects(painter, target_doc, color_resolver)
                    target_doc.drawContents(painter, QRectF(0.0, c * col_h, col_w, col_h))
                    paint_custom_underlines(painter, target_doc)
                    painter.restore()
            else:
                doc_h = target_doc.size().height()
                dy = anchor_offset(text_body.anchor, avail_h, doc_h)

                painter.translate(text_rect.x() + dx + x_shift, text_rect.y() + dy + dy_off)
                # drawContents() replaces the clip with this rect; let no-wrap
                # lines keep their full width so they overflow the box like Office.
                # A wrapped line may hold one glyph wider than the box; let it
                # spill out at the sides (overflow_clip keeps the bottom edge).
                spill = 0.0 if not text_body.wrap else avail_w
                draw_w = avail_w if text_body.wrap else max(avail_w, target_doc.size().width())
                # A face taller than its line (#976) keeps the tops of its capitals.
                rise = _first_line_rise(target_doc)
                if effects:
                    painter.save()
                    # What hangs below the last line may leave the box; rows past it do not show.
                    painter.setClipping(False)
                    paint_text_effects(
                        painter,
                        target_doc,
                        color_resolver,
                        avail_h - min(dy, 0.0) if text_body.wrap else math.inf,
                    )
                    painter.restore()
                target_doc.drawContents(
                    painter,
                    QRectF(-spill, -rise, draw_w + 2 * spill, max(avail_h, doc_h) + rise),
                )
                paint_custom_underlines(painter, target_doc)
            painter.restore()

        def _paint_scaled_shadow_lines(
            target_doc: QTextDocument, fx: Any, dx: float, dy: float
        ) -> None:
            # Office scales and slants a text shadow (sx/sy and kx/ky, e.g. a shadow lying flat
            # under the words) about each line's own box, at the corner or edge its algn names.
            shape = shadow_shape(fx)
            doc_h = target_doc.size().height()
            off_y = anchor_offset(text_body.anchor, avail_h, doc_h)
            painter.save()
            if text_body.wrap:
                over = min(off_y, 0.0)  # the shadow of centred text that overflows shows too
                painter.setClipRect(overflow_clip(text_rect).adjusted(0.0, over, 0.0, -over))
            painter.translate(text_rect.x() + x_shift, text_rect.y() + off_y)
            block = target_doc.begin()
            while block.isValid():
                layout = block.layout()
                origin = layout.position()
                for i in range(layout.lineCount()):
                    line = layout.lineAt(i)
                    box = line.naturalTextRect().translated(origin)
                    ax, ay = _shadow_anchor(box, fx.algn)
                    painter.save()
                    painter.translate(ax + dx, ay + dy)
                    painter.setTransform(shape, True)
                    painter.translate(-ax, -ay)
                    line.draw(painter, origin)
                    painter.restore()
                block = block.next()
            painter.restore()

        for fx, layer_doc, _lc in shadow_layers.values():
            scaled = fx is not None and not shadow_shape(fx).isIdentity()
            for dx, dy_off, opacity in _shadow_taps(fx):
                painter.save()
                painter.setOpacity(painter.opacity() * opacity)
                if scaled and not rotated_vert and num_cols <= 1:
                    _paint_scaled_shadow_lines(layer_doc, fx, dx, dy_off)
                else:
                    _paint_doc_layout(layer_doc, dx=dx, dy_off=dy_off)
                painter.restore()
        _paint_doc_layout(doc)

    # ------------------------------------------------------------------
    # Document <-> TextBody Serialization
    # ------------------------------------------------------------------
    def load_from_text_body(self, text_body: TextBody | None) -> None:
        """Populate QTextDocument from a TextBody model."""
        tb = text_body or TextBody.create_empty()
        font_scale = tb.font_scale if tb else 1.0
        ln_spc_red = tb.ln_spc_reduction if tb else 0.0
        self._math_refs.clear()

        doc = self.document()
        doc.setDocumentMargin(0.0)
        doc.clear()
        apply_default_tab_stop(doc, tb.paragraphs if tb else None)

        cursor = QTextCursor(doc)
        cursor.beginEditBlock()

        paragraphs = tb.paragraphs if (tb and tb.paragraphs) else [Paragraph(level=0)]

        prev_spc_aft = 0.0
        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                cursor.insertBlock()

            level = clamp_outline_level(para.level)
            block_fmt = QTextBlockFormat()

            # Outline level & margins
            block_fmt.setProperty(PROP_OUTLINE_LEVEL, level)

            # Bullets
            bu_info = para.props.get("bu")
            bu_type = bu_info.get("t", "none") if isinstance(bu_info, dict) else "none"
            bu_char = (
                bu_info.get("ch", BODY_BULLETS[level])
                if isinstance(bu_info, dict)
                else BODY_BULLETS[level]
            )
            has_bullet = bu_type in BULLETED
            block_fmt.setProperty(PROP_BULLET_TYPE, bu_type)
            block_fmt.setProperty(PROP_BULLET_CHAR, bu_char)
            if isinstance(bu_info, dict):
                if bu_info.get("scheme"):
                    block_fmt.setProperty(PROP_BULLET_SCHEME, str(bu_info["scheme"]))
                if bu_info.get("start") is not None:
                    block_fmt.setProperty(PROP_BULLET_START, int(bu_info["start"]))
                if bu_info.get("c"):
                    block_fmt.setProperty(PROP_BULLET_COLOR, str(bu_info["c"]))
                if bu_info.get("src"):
                    block_fmt.setProperty(PROP_BULLET_SOURCE, json.dumps(bu_info["src"]))
                if bu_info.get("pic"):
                    block_fmt.setProperty(PROP_BULLET_PICTURE, json.dumps(bu_info["pic"]))

            mar_l_raw = para.props.get("marL")
            if (
                isinstance(mar_l_raw, (int, float))
                and not isinstance(mar_l_raw, bool)
                and math.isfinite(mar_l_raw)
            ):
                mar_l = float(mar_l_raw)
            elif has_bullet:
                mar_l = BODY_MARL[level]
            else:
                mar_l = 0.0

            indent_raw = para.props.get("indent")
            if (
                isinstance(indent_raw, (int, float))
                and not isinstance(indent_raw, bool)
                and math.isfinite(indent_raw)
            ):
                indent = float(indent_raw)
            elif has_bullet:
                indent = BODY_INDENT[level]
            else:
                indent = 0.0
            block_fmt.setLeftMargin(mar_l)
            set_bullet_indent(block_fmt, indent)
            if para.tab_stops:
                block_fmt.setTabPositions(qt_tab_positions(para.tab_stops, mar_l, 0.0))

            extra_props = {k: v for k, v in (para.props or {}).items() if k not in ("algn", "bu")}
            if isinstance(bu_info, dict) and bu_type == "none":
                extra_props["bu"] = dict(bu_info)  # no bullet, rather than an inherited one (#1253)
            if extra_props:
                block_fmt.setProperty(PROP_PARA_EXTRA, json.dumps(extra_props))
            if para.end_props:
                block_fmt.setProperty(PROP_END_PROPS, json.dumps(para.end_props))

            # Alignment
            algn = para.props.get("algn", "l")
            if algn == "ctr":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
            elif algn == "r":
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
            elif algn in ("just", "dist"):
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
                mark_distributed(block_fmt, algn)
            else:
                block_fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)

            apply_direction(block_fmt, para.rtl)

            # Size of the first run, which spacing in percent is measured in
            fallback_sz = (
                18.0
                if level == 0 and not getattr(tb, "_is_placeholder", False)
                else BODY_SIZES[level]
            )
            first_run_sz = (
                para.runs[0].size
                if (para.runs and para.runs[0].size is not None)
                else (BODY_SIZES[level] if para.runs else empty_paragraph_size(para, fallback_sz))
            ) * font_scale
            # Exact line spacing; any other follows the text (fit_line_heights below)
            ln_spc = para.props.get("lnSpc")
            exact = ln_spc.get("pts") if isinstance(ln_spc, dict) else None
            if exact is not None and ln_spc.get("pct") is None:
                block_fmt.setLineHeight(
                    max(4.0, float(exact) * (1.0 - ln_spc_red) * font_scale),
                    QTextBlockFormat.LineHeightTypes.FixedHeight.value,
                )

            # Spacing before and after, added up between paragraphs as on the slide
            before = spacing_points(para.props.get("spcBef"), first_run_sz, font_scale)
            block_fmt.setTopMargin(prev_spc_aft + before if p_idx > 0 else 0.0)
            prev_spc_aft = spacing_points(para.props.get("spcAft"), first_run_sz, font_scale)

            cursor.setBlockFormat(block_fmt)
            cursor.block().setUserState(level)

            # Runs
            runs = para.runs if para.runs else [self._starting_run(tb)]
            for run in runs:
                char_fmt = QTextCharFormat()
                family = run.font or "Tahoma"
                _set_run_families(char_fmt, family)

                logical_sz = (
                    run.size if run.size is not None else empty_paragraph_size(para, fallback_sz)
                )
                sz = logical_sz * font_scale
                char_fmt.setFontPointSize(pt_to_scene_pt(sz))
                char_fmt.setProperty(PROP_LOGICAL_FONT_SIZE, round(float(logical_sz), 2))

                if run.bold:
                    char_fmt.setFontWeight(QFont.Weight.Bold)
                if run.bold_off:
                    char_fmt.setProperty(PROP_TEXT_BOLD_OFF, True)
                if run.italic:
                    char_fmt.setFontItalic(True)
                if run.underline or bool(run.link):
                    char_fmt.setFontUnderline(True)
                    tag_editable_underline(char_fmt, run)
                if run.strike:
                    char_fmt.setFontStrikeOut(True)
                if getattr(run, "shadow", False):
                    char_fmt.setProperty(PROP_TEXT_SHADOW, True)
                if run.effects:
                    char_fmt.setProperty(PROP_TEXT_EFFECTS, json.dumps(run.effects))
                if run.font_ea:
                    char_fmt.setProperty(PROP_TEXT_FONT_EA, str(run.font_ea))
                if run.cs_latin:
                    pair = json.dumps([run.cs_latin, run.font_cs])
                    char_fmt.setProperty(PROP_TEXT_FONT_CS, pair)
                if run.font_inherited:
                    char_fmt.setProperty(PROP_TEXT_FONT_INHERITED, str(run.font_inherited))
                if run.size_inherited is not None:
                    char_fmt.setProperty(PROP_TEXT_SIZE_INHERITED, float(run.size_inherited))
                    char_fmt.setProperty(PROP_TEXT_SIZE_SOURCE, run.size_source or "")
                if run.field:
                    char_fmt.setProperty(PROP_TEXT_FIELD, str(run.field))
                if run.link:
                    char_fmt.setProperty(PROP_TEXT_LINK, str(run.link))
                if run.lang:
                    char_fmt.setProperty(PROP_TEXT_LANG, str(run.lang))
                if run.baseline:
                    char_fmt.setProperty(PROP_TEXT_BASELINE, int(run.baseline))
                    if run.baseline > 0:
                        char_fmt.setVerticalAlignment(
                            QTextCharFormat.VerticalAlignment.AlignSuperScript
                        )
                    else:
                        char_fmt.setVerticalAlignment(
                            QTextCharFormat.VerticalAlignment.AlignSubScript
                        )
                if run.math is not None:
                    m_key = f"m_{uuid.uuid4().hex[:10]}"
                    self._math_refs[m_key] = run.math
                    char_fmt.setProperty(PROP_TEXT_MATH, m_key)

                if run.color and not str(run.color).startswith("#"):
                    char_fmt.setProperty(PROP_TEXT_COLOR_TOKEN, str(run.color))
                if run.link and not run.color:
                    char_fmt.setForeground(resolve_color("hlink"))
                else:
                    char_fmt.setForeground(run_color(run, resolve_color))
                _apply_run_cap_and_grad(
                    char_fmt, run, resolve_color, font_scale, self._run_picture_brush
                )
                apply_letter_spacing(char_fmt, run.spc, font_scale)

                if run.text:
                    cursor.insertText(run.text, char_fmt)
                else:
                    cursor.setCharFormat(char_fmt)
                    if cursor.block().length() <= 1:  # typing into it starts in this format
                        cursor.setBlockCharFormat(char_fmt)

        cursor.endEditBlock()
        clear_wide_bullets(
            doc, [prefix for _type, prefix in compute_paragraph_prefixes(paragraphs)]
        )
        self._fit_line_heights()
        settle_decimal_tabs(doc)

        # Set caret at end
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)

    def _fit_line_heights(self) -> None:
        """Keep the lines as high as they are on the slide, whatever was typed or set."""
        if self._is_fitting:
            return

        def size_of(fmt: QTextCharFormat) -> float:
            size = fmt.fontPointSize()
            return scene_pt_to_pt(size) if size > 0 else 18.0

        self._is_fitting = True
        try:
            reduction = float(getattr(self.model.text, "ln_spc_reduction", 0.0) or 0.0)
            fit_line_heights(self.document(), reduction, size_of)
        finally:
            self._is_fitting = False

    def _run_picture_brush(self, run: TextRun) -> QBrush | None:
        """The picture of a picture-filled run, laid over the shape."""
        media = media_of(getattr(self.scene(), "presentation", None))
        return text_picture_brush(run.grad, media, QRectF(0.0, 0.0, self.model.w, self.model.h))

    def _starting_run(self, text_body: TextBody) -> TextRun:
        """The format typing starts in: an empty placeholder has the style of its prompt."""
        prompt = text_body.prompt_run if text_body.is_empty() else None
        if prompt is not None:
            return dataclasses.replace(prompt, text="", field=None, link=None, math=None)
        return TextRun(color=self.shape_item.light_placeholder_color())

    def to_text_body(self) -> TextBody:
        """Convert QTextDocument contents back to an ATBOffice TextBody model."""
        orig_tb = self.model.text
        anchor = orig_tb.anchor if orig_tb else "t"
        anchor_ctr = orig_tb.anchor_ctr if orig_tb else False
        wrap = orig_tb.wrap if orig_tb else True
        autofit = orig_tb.autofit if orig_tb else "none"
        insets = orig_tb.insets if orig_tb else (7.2, 3.6, 7.2, 3.6)
        vert = orig_tb.vert if orig_tb else None
        font_scale = orig_tb.font_scale if orig_tb else 1.0
        has_explicit_fs = orig_tb.has_explicit_font_scale if orig_tb else False
        cols = orig_tb.cols if orig_tb else 1
        col_gap = orig_tb.col_gap if orig_tb else 0.0
        rtl_col = orig_tb.rtl_col if orig_tb else False
        prompt_run = orig_tb.prompt_run if orig_tb else None

        paragraphs: list[Paragraph] = []
        doc = self.document()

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
                algn = "dist" if is_distributed(block_fmt) else "just"
            else:
                algn = "l"

            props: dict[str, Any] = {}
            extra_raw = block_fmt.property(PROP_PARA_EXTRA)
            if isinstance(extra_raw, str) and extra_raw:
                try:
                    loaded_extra = json.loads(extra_raw)
                    if isinstance(loaded_extra, dict):
                        props.update(loaded_extra)
                except ValueError:
                    logger.debug("Ignoring malformed stored run properties", exc_info=True)
            props["algn"] = algn

            end_props: dict[str, Any] = {}
            end_raw = block_fmt.property(PROP_END_PROPS)
            if isinstance(end_raw, str) and end_raw:
                try:
                    loaded_end = json.loads(end_raw)
                    if isinstance(loaded_end, dict):
                        end_props = loaded_end
                except ValueError:
                    logger.debug(
                        "Ignoring malformed stored end-of-paragraph properties", exc_info=True
                    )

            bu_type = block_fmt.property(PROP_BULLET_TYPE) or "none"
            bu_char = block_fmt.property(PROP_BULLET_CHAR) or BODY_BULLETS[level]
            if bu_type != "none":
                bu_dict: dict[str, Any] = {"t": bu_type}
                if bu_type == "char":
                    bu_dict["ch"] = bu_char
                elif bu_type in ("num", "auto"):
                    bu_dict["ch"] = bu_char or "1."
                    scheme = block_fmt.property(PROP_BULLET_SCHEME)
                    if scheme:
                        bu_dict["scheme"] = str(scheme)
                    start_val = block_fmt.property(PROP_BULLET_START)
                    if start_val is not None and int(start_val) != 1:
                        bu_dict["start"] = int(start_val)
                elif bu_type == "blip":
                    bu_dict["pic"] = json.loads(
                        str(block_fmt.property(PROP_BULLET_PICTURE) or "{}")
                    )
                bu_clr = block_fmt.property(PROP_BULLET_COLOR)
                if bu_clr:
                    bu_dict["c"] = str(bu_clr)
                bu_src = block_fmt.property(PROP_BULLET_SOURCE)
                if bu_src:
                    bu_dict["src"] = json.loads(str(bu_src))
                props["bu"] = bu_dict

            runs: list[TextRun] = []
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    txt = frag.text()
                    cf = frag.charFormat()
                    raw_sz = cf.fontPointSize()
                    if cf.hasProperty(PROP_LOGICAL_FONT_SIZE):
                        logical_val = float(cf.property(PROP_LOGICAL_FONT_SIZE))
                        if (
                            raw_sz <= 0
                            or abs(pt_to_scene_pt(logical_val * font_scale) - raw_sz) < 0.6
                        ):
                            norm_sz = round(logical_val, 1)
                        else:
                            norm_sz = round(scene_pt_to_pt(raw_sz) / font_scale, 1)
                    else:
                        norm_sz = (
                            round(scene_pt_to_pt(raw_sz) / font_scale, 1)
                            if raw_sz > 0
                            else BODY_SIZES[level]
                        )

                    grad_val = _grad_from_prop(cf)
                    color_hex = cf.foreground().color().name().upper()
                    if grad_val is not None:
                        # A gradient brush has no single colour; keep the stored one.
                        color_hex = resolve_color(grad_mid_color(grad_val)).name().upper()
                    tok = (
                        cf.property(PROP_TEXT_COLOR_TOKEN)
                        if cf.hasProperty(PROP_TEXT_COLOR_TOKEN)
                        else None
                    )
                    if isinstance(tok, str) and tok:
                        if resolve_color(tok).name().upper() == color_hex:
                            color_val = tok
                        else:
                            color_val = color_hex
                    else:
                        color_val = color_hex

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

                    font_ea = (
                        str(cf.property(PROP_TEXT_FONT_EA))
                        if cf.hasProperty(PROP_TEXT_FONT_EA)
                        else None
                    )
                    field_val = (
                        str(cf.property(PROP_TEXT_FIELD))
                        if cf.hasProperty(PROP_TEXT_FIELD)
                        else None
                    )
                    link_val = (
                        str(cf.property(PROP_TEXT_LINK)) if cf.hasProperty(PROP_TEXT_LINK) else None
                    )
                    lang_val = (
                        str(cf.property(PROP_TEXT_LANG)) or None
                        if cf.hasProperty(PROP_TEXT_LANG)
                        else None
                    )
                    base_val = (
                        int(cf.property(PROP_TEXT_BASELINE))
                        if cf.hasProperty(PROP_TEXT_BASELINE)
                        else 0
                    )
                    math_key = (
                        str(cf.property(PROP_TEXT_MATH)) if cf.hasProperty(PROP_TEXT_MATH) else None
                    )
                    math_obj = self._math_refs.get(math_key) if math_key else None
                    shd_val = (
                        bool(cf.property(PROP_TEXT_SHADOW))
                        if cf.hasProperty(PROP_TEXT_SHADOW)
                        else False
                    )

                    u_style, u_cmpd = underline_attrs(cf)
                    cs_latin, font_cs = _complex_font(cf)
                    runs.append(
                        TextRun(
                            text=txt,
                            font=fam,
                            font_ea=font_ea,
                            size=norm_sz,
                            color=color_val,
                            alpha=round(cf.foreground().color().alphaF(), 4)
                            if grad_val is None
                            else 1.0,
                            bold=cf.fontWeight() >= QFont.Weight.Bold,
                            bold_off=cf.fontWeight() < QFont.Weight.Bold
                            and bool(cf.property(PROP_TEXT_BOLD_OFF)),
                            italic=cf.fontItalic(),
                            underline=cf.fontUnderline(),
                            u_style=u_style,
                            u_cmpd=u_cmpd,
                            strike=cf.fontStrikeOut(),
                            field=field_val,
                            link=link_val,
                            baseline=base_val,
                            shadow=shd_val,
                            lang=lang_val,
                            math=math_obj,
                            cap=_cap_from_format(cf),
                            spc=letter_spacing_from_format(cf),
                            grad=grad_val,
                            outline=_outline_from_prop(cf),
                            effects=_effects_from_prop(cf),
                            font_inherited=cf.property(PROP_TEXT_FONT_INHERITED) or None,
                            font_cs=font_cs,
                            cs_latin=cs_latin,
                            size_inherited=cf.property(PROP_TEXT_SIZE_INHERITED) or None,
                            size_source=cf.property(PROP_TEXT_SIZE_SOURCE) or None,
                        )
                    )
                it += 1

            if not runs and block.length() <= 1:
                runs = []

            paragraphs.append(Paragraph(level=level, props=props, runs=runs, end_props=end_props))
            block = block.next()

        ln_spc_reduction = orig_tb.ln_spc_reduction if orig_tb else 0.0
        tb_out = TextBody(
            anchor=anchor,
            anchor_ctr=anchor_ctr,
            wrap=wrap,
            autofit=autofit,
            insets=insets,
            paragraphs=paragraphs,
            vert=vert,
            body_rot=orig_tb.body_rot if orig_tb else None,
            upright=orig_tb.upright if orig_tb else None,
            font_scale=font_scale,
            ln_spc_reduction=ln_spc_reduction,
            has_explicit_font_scale=has_explicit_fs,
            cols=cols,
            col_gap=col_gap,
            rtl_col=rtl_col,
            prompt_run=prompt_run,
            no_autofit=orig_tb.no_autofit if orig_tb else False,
            warp=orig_tb.warp if orig_tb else None,
            warp_adj=dict(orig_tb.warp_adj) if orig_tb else {},
            says_no_warp=orig_tb.says_no_warp if orig_tb else False,
            from_wordart=orig_tb.from_wordart if orig_tb else False,
            scene3d=orig_tb.scene3d if orig_tb else None,
        )
        if orig_tb is not None and getattr(orig_tb, "_is_placeholder", False):
            setattr(tb_out, "_is_placeholder", True)
        return tb_out

    # ------------------------------------------------------------------
    # Formatting APIs
    # ------------------------------------------------------------------
    @edits()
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

    @edits()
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

    @edits()
    def set_underline(self, enabled: bool | None = None) -> None:
        """Toggle or set underline on selected text."""
        cursor = self.textCursor()
        cf = cursor.charFormat()
        new_val = (not cf.fontUnderline()) if enabled is None else bool(enabled)

        new_fmt = QTextCharFormat()
        new_fmt.setFontUnderline(new_val)
        if not new_val:
            # Switching on again gives a plain line; "on" keeps the style text already has.
            clear_underline_style(new_fmt)
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def current_font_size(self) -> float:
        """Return logical PowerPoint font size (pt) at current text cursor."""
        return self._size_at(self.textCursor())

    def _size_at(self, cursor: QTextCursor) -> float:
        cf = cursor.charFormat()
        font_scale = (
            self.model.text.font_scale if (self.model.text and self.model.text.font_scale) else 1.0
        )
        raw_sz = cf.fontPointSize()
        if cf.hasProperty(PROP_LOGICAL_FONT_SIZE):
            logical = float(cf.property(PROP_LOGICAL_FONT_SIZE))
            if raw_sz <= 0 or abs(pt_to_scene_pt(logical * font_scale) - raw_sz) < 0.6:
                return round(logical, 1)
        if raw_sz > 0:
            return round(scene_pt_to_pt(raw_sz) / font_scale, 1)
        return 18.0

    @edits()
    def set_font_size(self, size: float) -> None:
        """Set font point size for selected text."""
        if size <= 0:
            return
        font_scale = self.model.text.font_scale if self.model.text else 1.0
        new_fmt = QTextCharFormat()
        new_fmt.setFontPointSize(pt_to_scene_pt(float(size) * font_scale))
        new_fmt.setProperty(PROP_LOGICAL_FONT_SIZE, round(float(size), 2))
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @edits()
    def step_font_size(self, direction: int) -> None:
        """Step font size up (+1) or down (-1) through standard size ladder."""
        base_sz = self.current_font_size()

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

    @edits()
    def cut(self) -> None:
        """Cut selected text (plain and formatted) to the system clipboard."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            self.copy()
            cursor.removeSelectedText()
            self.setTextCursor(cursor)

    def copy(self) -> None:
        """Copy selected text to the system clipboard: plain text with newlines, plus HTML."""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return
        fragment = cursor.selection()
        # Other programs draw a plain underline where the editor paints its own strokes.
        plain = QTextDocument()
        plain_cursor = QTextCursor(plain)
        plain_cursor.insertFragment(fragment)
        plain_cursor.select(QTextCursor.SelectionType.Document)
        visible = QTextCharFormat()
        clear_underline_style(visible)
        plain_cursor.mergeCharFormat(visible)
        mime = QMimeData()
        mime.setText(fragment.toPlainText().replace("\u2029", "\n").replace("\u2028", "\n"))
        mime.setHtml(plain_cursor.selection().toHtml())
        clipboard.setMimeData(mime)

    @edits()
    def paste(self) -> None:
        """Paste from the system clipboard, keeping character formatting of rich text.

        Pasted paragraphs take the outline level and bullets of the paragraph they land
        in (as PowerPoint does); bold, italics, colours and fonts of the source are kept.
        """
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData() if clipboard is not None else None
        if mime is None:
            return
        cursor = self.textCursor()
        if mime.hasHtml() and mime.html().strip():
            self._paste_html(cursor, mime.html())
        elif mime.hasText() and mime.text():
            cursor.insertText(mime.text().replace("\r\n", "\n"))
        else:
            return
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    def _paste_html(self, cursor: QTextCursor, html: str) -> None:
        source = QTextDocument()
        source.setHtml(html)
        reveal_untagged_underlines(source)
        # Pictures and tables from other applications have no place in slide text.
        found = source.find("\ufffc", 0)
        while not found.isNull():
            found.removeSelectedText()
            found = source.find("\ufffc", found)
        block_fmt = cursor.blockFormat()
        user_state = cursor.block().userState()
        dest_fmt = cursor.charFormat()
        font_scale = self.model.text.font_scale if self.model.text else 1.0
        cursor.beginEditBlock()
        if cursor.hasSelection():
            cursor.removeSelectedText()
        start = cursor.position()
        cursor.insertFragment(QTextDocumentFragment(source))
        end = cursor.position()
        doc = self.document()
        block = doc.findBlock(start)
        last = doc.findBlock(end)
        while block.isValid():
            fix = QTextCursor(block)
            fix.setBlockFormat(block_fmt)
            block.setUserState(user_state)
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                lo = max(frag.position(), start)
                hi = min(frag.position() + frag.length(), end)
                if frag.isValid() and hi > lo:
                    extra = self._pasted_char_defaults(frag.charFormat(), dest_fmt, font_scale)
                    if not extra.isEmpty():
                        rng = QTextCursor(doc)
                        rng.setPosition(lo)
                        rng.setPosition(hi, QTextCursor.MoveMode.KeepAnchor)
                        rng.mergeCharFormat(extra)
                it += 1
            if block == last:
                break
            block = block.next()
        cursor.endEditBlock()

    def selected_runs(self) -> list[TextRun]:
        """The runs the selection touches, or how text typed at the caret will look."""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return [_run_look(cursor.charFormat(), self.current_font_size())]
        looks: list[TextRun] = []
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        block = self.document().findBlock(start)
        while block.isValid() and block.position() < end:
            it = block.begin()
            while not it.atEnd():
                piece = it.fragment()
                it += 1
                if piece.position() < end and piece.position() + piece.length() > start:
                    probe = QTextCursor(self.document())
                    probe.setPosition(max(start, piece.position()) + 1)
                    looks.append(_run_look(piece.charFormat(), self._size_at(probe)))
            block = block.next()
        return looks or [_run_look(cursor.charFormat(), self.current_font_size())]

    @edits()
    def set_run_values(self, values: dict[str, Any]) -> None:
        """Give the selected text the ``TextRun`` fields in ``values``, as one edit."""
        font_scale = self.model.text.font_scale if self.model.text else 1.0
        fmt = QTextCharFormat()
        if "font" in values:
            _set_run_families(fmt, values["font"], replaces=True)
        if "font_ea" in values:
            fmt.setProperty(PROP_TEXT_FONT_EA, str(values["font_ea"]))
        if "size" in values:
            size = float(values["size"])
            fmt.setFontPointSize(pt_to_scene_pt(size * font_scale))
            fmt.setProperty(PROP_LOGICAL_FONT_SIZE, round(size, 2))
        if "bold" in values:
            fmt.setFontWeight(QFont.Weight.Bold if values["bold"] else QFont.Weight.Normal)
        if "italic" in values:
            fmt.setFontItalic(bool(values["italic"]))
        if "strike" in values:
            fmt.setFontStrikeOut(bool(values["strike"]))
        if "underline" in values:
            fmt.setFontUnderline(bool(values["underline"]))
            clear_underline_style(fmt)
            style = TextRun(underline=values["underline"], u_style=values.get("u_style", ""))
            tag_editable_underline(fmt, style)
        if "color" in values:
            color = str(values["color"])
            fmt.setForeground(resolve_color(color))
            fmt.setProperty(PROP_TEXT_COLOR_TOKEN, "" if color.startswith("#") else color)
            fmt.setProperty(PROP_TEXT_GRAD, "")  # a plain colour replaces a gradient fill
        if "baseline" in values:
            baseline = int(values["baseline"])
            align = QTextCharFormat.VerticalAlignment
            fmt.setProperty(PROP_TEXT_BASELINE, baseline)
            fmt.setVerticalAlignment(
                align.AlignSuperScript
                if baseline > 0
                else align.AlignSubScript
                if baseline < 0
                else align.AlignNormal
            )
        if "cap" in values:
            fmt.setFontCapitalization(QFont.Capitalization.MixedCase)
            _apply_run_cap_and_grad(fmt, TextRun(cap=values["cap"]), resolve_color)
        if "spc" in values:
            fmt.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
            fmt.setFontLetterSpacing(0.0)
            apply_letter_spacing(fmt, values["spc"], font_scale)
        cursor = self.textCursor()
        cursor.mergeCharFormat(fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @edits()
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

    @edits()
    def set_font_color(self, color_name: str) -> None:
        """Set text color for selected text."""
        c = resolve_color(color_name)
        new_fmt = QTextCharFormat()
        new_fmt.setForeground(c)
        # A plain colour replaces any gradient text fill.
        new_fmt.setProperty(PROP_TEXT_GRAD, "")
        if (
            color_name
            and not str(color_name).startswith("#")
            and not str(color_name).startswith("rgb")
        ):
            new_fmt.setProperty(PROP_TEXT_COLOR_TOKEN, str(color_name))
        else:
            new_fmt.setProperty(PROP_TEXT_COLOR_TOKEN, "")
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @edits()
    def set_text_shadow(self, enabled: bool) -> None:
        """Set shadow metadata for selected text."""
        new_fmt = QTextCharFormat()
        new_fmt.setProperty(PROP_TEXT_SHADOW, bool(enabled))
        cursor = self.textCursor()
        cursor.mergeCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @edits()
    def toggle_text_shadow(self) -> None:
        """Toggle text shadow metadata on selected text."""
        cursor = self.textCursor()
        cur = bool(cursor.charFormat().property(PROP_TEXT_SHADOW))
        self.set_text_shadow(not cur)

    @edits()
    def reset_formatting(self) -> None:
        """Reset character formatting back to level default."""
        cursor = self.textCursor()
        block = cursor.block()
        level = clamp_outline_level(block.userState())
        font_scale = self.model.text.font_scale if self.model.text else 1.0

        family, color = self._theme_text_defaults()
        new_fmt = QTextCharFormat()
        _set_run_families(new_fmt, family, replaces=True)
        new_fmt.setFontPointSize(pt_to_scene_pt(BODY_SIZES[level] * font_scale))
        new_fmt.setProperty(PROP_LOGICAL_FONT_SIZE, BODY_SIZES[level])
        new_fmt.setFontWeight(QFont.Weight.Normal)
        new_fmt.setFontItalic(False)
        new_fmt.setFontUnderline(False)
        new_fmt.setFontStrikeOut(False)
        new_fmt.setFontCapitalization(QFont.Capitalization.MixedCase)
        new_fmt.setProperty(PROP_TEXT_CAP, "")
        new_fmt.setProperty(PROP_TEXT_GRAD, "")
        new_fmt.setProperty(PROP_TEXT_SHADOW, False)
        new_fmt.setProperty(PROP_TEXT_COLOR_TOKEN, "")
        new_fmt.setForeground(QColor(color))
        cursor.setCharFormat(new_fmt)
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @staticmethod
    def _pasted_char_defaults(
        cf: QTextCharFormat, dest: QTextCharFormat, font_scale: float
    ) -> QTextCharFormat:
        """Fill what pasted rich text leaves unset (size, font, colour) from the text it
        lands in, and give every size the logical point value the model stores."""
        extra = QTextCharFormat()
        if cf.fontPointSize() > 0:
            if not cf.hasProperty(PROP_LOGICAL_FONT_SIZE):
                logical = round(scene_pt_to_pt(cf.fontPointSize()) / font_scale, 1)
                extra.setProperty(PROP_LOGICAL_FONT_SIZE, logical)
        elif dest.fontPointSize() > 0:
            extra.setFontPointSize(dest.fontPointSize())
            if dest.hasProperty(PROP_LOGICAL_FONT_SIZE):
                extra.setProperty(PROP_LOGICAL_FONT_SIZE, dest.property(PROP_LOGICAL_FONT_SIZE))
            else:
                extra.setProperty(
                    PROP_LOGICAL_FONT_SIZE,
                    round(scene_pt_to_pt(dest.fontPointSize()) / font_scale, 1),
                )
        if not cf.hasProperty(QTextFormat.Property.FontFamilies) and dest.hasProperty(
            QTextFormat.Property.FontFamilies
        ):
            extra.setProperty(
                QTextFormat.Property.FontFamilies,
                dest.property(QTextFormat.Property.FontFamilies),
            )
        if not cf.hasProperty(QTextFormat.Property.ForegroundBrush) and dest.hasProperty(
            QTextFormat.Property.ForegroundBrush
        ):
            extra.setForeground(dest.foreground())
            if dest.hasProperty(PROP_TEXT_COLOR_TOKEN):
                extra.setProperty(PROP_TEXT_COLOR_TOKEN, dest.property(PROP_TEXT_COLOR_TOKEN))
        return extra

    def _theme_text_defaults(self) -> tuple[str, str]:
        """(font, colour) the slide's design gives this shape's text.

        Titles use the heading font and title colour; everything else the body font
        and dark text colour.
        """
        family, color = "Arial", "#000000"
        sc = self.scene()
        pres = getattr(sc, "presentation", None)
        slide = getattr(sc, "slide", None)
        design = pres.get_design_for_slide(slide) if pres is not None else None
        if design is None:
            return family, color
        ph = getattr(self.model, "placeholder", None)
        is_title = getattr(ph, "type", None) in ("title", "ctrTitle")
        fonts = getattr(design, "fonts", {}) or {}
        family = fonts.get("major" if is_title else "minor") or fonts.get("minor") or family
        colors = getattr(design, "colors", None)
        dk1 = getattr(colors, "dk1", None) or color
        color = (getattr(colors, "dk2", None) or dk1) if is_title else dk1
        return family, color

    # ------------------------------------------------------------------
    # Outline & List Indent (Demote / Promote)
    # ------------------------------------------------------------------
    @edits()
    def demote(self) -> None:
        """Increase indent / decrease outline rank (Tab / Alt+Shift+Right)."""
        self.indent(1)

    @edits()
    def promote(self) -> None:
        """Decrease indent / increase outline rank (Shift+Tab / Alt+Shift+Left)."""
        self.indent(-1)

    @edits()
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
            set_start_margin(block_fmt, BODY_MARL[new_level], is_right_to_left(block_fmt))
            set_bullet_indent(block_fmt, BODY_INDENT[new_level])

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
                    old_expected = pt_to_scene_pt(BODY_SIZES[cur_level] * font_scale)
                    if abs(cur_sz - old_expected) < 0.5 or cur_sz <= 0:
                        cf.setFontPointSize(pt_to_scene_pt(BODY_SIZES[new_level] * font_scale))
                        cf.setProperty(PROP_LOGICAL_FONT_SIZE, BODY_SIZES[new_level])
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

    @edits()
    def set_alignment(self, align: str) -> None:
        """Set paragraph alignment ('l', 'ctr', 'r', 'just' or long names) via mergeBlockFormat."""
        alias = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}
        code = alias.get(align, align)
        cursor = self.textCursor()
        fmt = QTextBlockFormat()
        if code == "ctr":
            fmt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif code == "r":
            fmt.setAlignment(Qt.AlignmentFlag.AlignRight)
        elif code in ("just", "dist"):
            fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
            mark_distributed(fmt, code)
        else:
            fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)
        cursor.mergeBlockFormat(fmt)
        block = self.document().findBlock(cursor.selectionStart())
        while block.isValid() and block.position() <= cursor.selectionEnd():
            if is_right_to_left(block.blockFormat()):
                own = block.blockFormat()
                fix_alignment(own)
                step = QTextCursor(block)
                step.joinPreviousEditBlock()  # one step to undo, with the alignment
                step.setBlockFormat(own)
                step.endEditBlock()
            block = block.next()
        self.setTextCursor(cursor)
        self.formatChanged.emit()

    @edits()
    def set_bullet_type(self, bu_type: str, char: str | None = None) -> None:
        """Toggle or set bullet formatting ('none', 'char', 'num') across selected blocks."""
        alias = {"bullet": "char", "number": "num"}
        bu_code = alias.get(bu_type, bu_type)
        cursor = self.textCursor()
        doc = self.document()
        start_block = doc.findBlock(cursor.selectionStart())
        end_block = doc.findBlock(cursor.selectionEnd())
        cursor.beginEditBlock()
        block = start_block
        while block.isValid():
            level = clamp_outline_level(block.userState())
            fmt = QTextBlockFormat()
            fmt.setProperty(PROP_BULLET_TYPE, bu_code)
            rtl = is_right_to_left(block.blockFormat())
            if bu_code == "char":
                fmt.setProperty(PROP_BULLET_CHAR, char or BODY_BULLETS[level])
                if start_margin(block.blockFormat()) <= 0.0:
                    set_start_margin(fmt, BODY_MARL[level], rtl)
                    set_bullet_indent(fmt, BODY_INDENT[level])
            elif bu_code in ("num", "auto"):
                fmt.setProperty(PROP_BULLET_CHAR, "1.")
                if not block.blockFormat().hasProperty(PROP_BULLET_SCHEME):
                    fmt.setProperty(PROP_BULLET_SCHEME, "arabicPeriod")
                if start_margin(block.blockFormat()) <= 0.0:
                    set_start_margin(fmt, BODY_MARL[level], rtl)
                    set_bullet_indent(fmt, BODY_INDENT[level])
            else:
                set_start_margin(fmt, 0.0, rtl)
                set_bullet_indent(fmt, 0.0)
            QTextCursor(block).mergeBlockFormat(fmt)
            if block == end_block:
                break
            block = block.next()
        cursor.endEditBlock()
        self.formatChanged.emit()

    # ------------------------------------------------------------------
    # AutoFit Execution
    # ------------------------------------------------------------------
    @edits()
    def apply_autofit(self, mode: str | None = None) -> None:
        """Calculate and apply Text AutoFit scaling or shape auto-sizing."""
        if self.is_vertical():
            return  # measured in level lines; columns are fitted when they are painted
        af_mode = mode or (self.model.text.autofit if self.model.text else "norm")
        insets = self.model.text.insets if self.model.text else (7.2, 3.6, 7.2, 3.6)
        ins_l, ins_t, ins_r, ins_b = insets

        frame = self._text_frame(self.model.w, self.model.h)
        avail_h = max(10.0, frame.height() - ins_t - ins_b)
        need_h = self.document().size().height()

        if af_mode == "norm":
            cur_scale = self.model.text.font_scale if self.model.text else 1.0
            cur_red = self.model.text.ln_spc_reduction if self.model.text else 0.0
            avail_w = max(10.0, frame.width() - ins_l - ins_r)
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
            # The share of the shape its text gets; an arrow may leave none at all.
            w, h = max(1.0, self.model.w), max(1.0, self.model.h)
            own = self._text_frame(w, h)
            across, down = self._box_size(w, h)
            share_w, share_h = own.width() / across, own.height() / down
            new_w /= share_w if share_w > 0.05 else 1.0
            new_h /= share_h if share_h > 0.05 else 1.0
            new_w, new_h = self._box_size(new_w, new_h)
            if abs(new_w - self.model.w) > 0.01 or abs(new_h - self.model.h) > 0.01:
                self.model.w = new_w
                self.model.h = new_h
                # Tell the scene the item's bounds change so handles and hit-testing follow.
                self.shape_item.update_from_model()

    def _rescale_document(self, ratio: float) -> None:
        """Multiply all font sizes in the document by ratio (AutoFit keeps the indents)."""
        doc = self.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()

        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    cf = frag.charFormat()
                    sz = cf.fontPointSize()
                    if sz > 0:
                        cf.setFontPointSize(round(sz * ratio, 1))
                        if cf.fontLetterSpacing():
                            cf.setFontLetterSpacing(cf.fontLetterSpacing() * ratio)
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
    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        """Paint editable text plus visual bullet/number prefixes in hanging margins."""
        if self.is_vertical():
            self.paint_vertical(painter)
            return
        if option is None:
            option = QStyleOptionGraphicsItem()
        # Qt would draw its dashed focus rectangle round the lines of text; the shape's own
        # frame shows what is being edited (#1171).
        plain = QStyleOptionGraphicsItem(option)
        plain.state &= ~(QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_Selected)
        super().paint(painter, plain, widget)
        doc = self.document()
        paint_custom_underlines(painter, doc)
        counters: dict[int, int] = {}
        styles: dict[int, tuple[str | None, int]] = {}
        block = doc.begin()
        while block.isValid():
            bf = block.blockFormat()
            level = clamp_outline_level(
                bf.property(PROP_OUTLINE_LEVEL)
                if bf.hasProperty(PROP_OUTLINE_LEVEL)
                else block.userState()
            )
            bu_type = bf.property(PROP_BULLET_TYPE) or "none"
            prefix = ""
            if bu_type == "char":
                for lv in [k for k in counters if k >= level]:
                    del counters[lv]
                prefix = bullet_glyph(bf.property(PROP_BULLET_CHAR) or BODY_BULLETS[level])
            elif bu_type in ("num", "auto"):
                for lv in [k for k in counters if k > level]:
                    del counters[lv]
                scheme = bf.property(PROP_BULLET_SCHEME)
                try:
                    start_at = int(bf.property(PROP_BULLET_START) or 1)
                except (TypeError, ValueError):
                    start_at = 1
                style = (str(scheme) if scheme else None, start_at)
                if level not in counters or styles.get(level) != style:
                    counters[level] = start_at
                else:
                    counters[level] += 1
                styles[level] = style
                prefix = format_bullet_number(counters[level], style[0])
            else:
                for lv in [k for k in counters if k >= level]:
                    del counters[lv]
                if bu_type == "blip":
                    self._paint_picture_bullet(painter, block)

            if prefix:
                layout = block.layout()
                if layout and layout.lineCount() > 0:
                    line0 = layout.lineAt(0)
                    bpos = layout.position()
                    rtl = is_right_to_left(bf)
                    px = bullet_start(bf)
                    baseline = bpos.y() + line0.y() + line0.ascent()
                    it = block.begin()
                    cf = it.fragment().charFormat() if not it.atEnd() else block.charFormat()
                    font = cf.font()
                    bu_clr = bf.property(PROP_BULLET_COLOR)
                    # The slide's own resolver knows its theme
                    themed = getattr(self.shape_item, "_resolve_color", resolve_color)
                    color = themed(str(bu_clr)) if bu_clr else cf.foreground().color()
                    painter.save()
                    painter.setFont(font)
                    painter.setPen(color)
                    if rtl:
                        px = doc.size().width() - px - QFontMetricsF(font).horizontalAdvance(prefix)
                    painter.drawText(QPointF(px, baseline), prefix)
                    painter.restore()
            block = block.next()

    def _paint_picture_bullet(self, painter: QPainter, block: QTextBlock) -> None:
        """The picture bullet of ``block``, on the line of its text (#1327)."""
        layout, bf = block.layout(), block.blockFormat()
        bullet = {"pic": json.loads(str(bf.property(PROP_BULLET_PICTURE) or "{}"))}
        picture = bullet_picture(bullet, media_of(getattr(self.scene(), "presentation", None)))
        if picture is None or layout is None or layout.lineCount() == 0:
            return
        line = layout.lineAt(0)
        it = block.begin()
        cf = it.fragment().charFormat() if not it.atEnd() else block.charFormat()
        scale = float(getattr(self.model.text, "font_scale", 1.0) or 1.0)
        height = bullet_picture_size(bullet, scene_pt_to_pt(cf.fontPointSize()), scale)
        width = height * picture.width() / picture.height()
        x = bullet_start(bf)
        if is_right_to_left(bf):
            x = self.document().size().width() - x - width
        base = layout.position().y() + line.y() + line.ascent()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRectF(x, base - height, width, height), picture, QRectF(picture.rect()))
        painter.restore()

    @edits()
    def sync_to_model(self) -> None:
        """Write current editor contents back to the underlying shape model."""
        updated_tb = self.to_text_body()
        self.model.text = updated_tb
        if not updated_tb.is_empty() and hasattr(self.shape_item, "promote_if_inherited"):
            self.shape_item.promote_if_inherited()

    def commit_and_finish(self) -> None:
        """Sync changes back to shape.text model and end in-place editing."""
        if self._read_only:
            self.cancel_editing()
            return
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

        # Promote inherited placeholder into slide.shapes if text was entered/changed
        changed_from_orig = self.model.text != self._orig_text_body
        if (not self.model.text.is_empty() or changed_from_orig) and hasattr(
            self.shape_item, "promote_if_inherited"
        ):
            self.shape_item.promote_if_inherited()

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
        if self._is_fitting:
            return  # part of the edit that is being handled
        self._fit_line_heights()
        if self.is_vertical():
            self._refresh_columns()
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

        if self.is_vertical() and self.move_in_columns(event):
            return

        if self._read_only:
            if event.matches(QKeySequence.StandardKey.Copy):
                self.copy()
            elif event.matches(QKeySequence.StandardKey.SelectAll):
                self.selectAll()
            else:
                super().keyPressEvent(event)  # moves and extends the selection
            return

        # 2. Tab & Shift+Tab (or Backtab): Demote / Promote
        #    Only bulleted (list) paragraphs change level; elsewhere, such as a title or
        #    a plain text box, Tab types a tab character as in PowerPoint.
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            event.accept()
            backwards = key == Qt.Key.Key_Backtab or bool(
                modifiers & Qt.KeyboardModifier.ShiftModifier
            )
            bu_type = self.textCursor().blockFormat().property(PROP_BULLET_TYPE)
            if bu_type in BULLETED:
                if backwards:
                    self.promote()
                else:
                    self.demote()
            elif not backwards:
                self.textCursor().insertText("\t")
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

        # 5. Tools > Options > Edit: smart quotes, AutoCorrect and sentence capitals.
        typed = event.text()
        plain_char = (
            len(typed) == 1
            and typed.isprintable()
            and not modifiers
            & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
        )
        if plain_char and self._type_smart_quote(typed):
            event.accept()
            return
        super().keyPressEvent(event)
        if plain_char:
            self._autocorrect_after_typing(typed)

    def _type_smart_quote(self, typed: str) -> bool:
        """Insert a curly quote for a typed straight quote when Smart quotes is on."""
        if typed not in "\"'":
            return False
        from atboffice.modules.presentation.options import lectern_option

        if not bool(lectern_option("smart_quotes")):
            return False
        cursor = self.textCursor()
        before = cursor.block().text()[: cursor.positionInBlock()]
        prev = before[-1] if before else ""
        if typed == '"':
            quote = "“" if not prev or prev in " \t([{—–/-" else "”"
        else:
            quote = "‘" if not prev or prev in " \t([{—–/-" else "’"
        cursor.insertText(quote)
        self.setTextCursor(cursor)
        return True

    def _autocorrect_after_typing(self, typed: str) -> None:
        """Apply AutoCorrect replacements and sentence capitals after a typed character."""
        from atboffice.modules.presentation.options import lectern_options

        opts = lectern_options()
        cursor = self.textCursor()
        if cursor.hasSelection():
            return
        block = cursor.block()
        before = block.text()[: cursor.positionInBlock()]
        if bool(opts["autocorrect"]):
            from atboffice.modules.writer.autocorrect import AutoCorrectEngine

            engine = AutoCorrectEngine()
            # Lectern's own option decides; the Quire-wide switches do not apply here.
            engine.is_enabled = lambda _key, default=True: True  # type: ignore[method-assign]
            hit = engine.process_typing(before, typed)
            if hit is not None:
                start, end, replacement = hit
                fix = QTextCursor(block)
                fix.setPosition(block.position() + start)
                fix.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
                fix.insertText(replacement)
                before = block.text()[: self.textCursor().positionInBlock()]
        if bool(opts["cap_sentence"]) and typed in " .!?":
            self._capitalize_sentence_start(block, before)

    @staticmethod
    def _capitalize_sentence_start(block: Any, before: str) -> None:
        """Capitalize the word just finished when it starts a sentence."""
        import re

        m = re.search(r"([A-Za-z][\w']*)\W$", before)
        if m is None or not m.group(1)[0].islower():
            return
        lead = before[: m.start(1)].rstrip()
        if lead and lead[-1] not in ".!?":
            return
        fix = QTextCursor(block)
        fix.setPosition(block.position() + m.start(1))
        fix.setPosition(block.position() + m.start(1) + 1, QTextCursor.MoveMode.KeepAnchor)
        fix.insertText(m.group(1)[0].upper())

    def dropEvent(self, event: QGraphicsSceneDragDropEvent) -> None:
        """Keep underlines visible on text dragged within or between text boxes."""
        super().dropEvent(event)
        reveal_untagged_underlines(self.document())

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
        if self._read_only:
            menu.addAction(safe_tr("复制")).triggered.connect(self.copy)
            menu.addAction(safe_tr("全选")).triggered.connect(self.selectAll)
            return
        act_cut = menu.addAction(safe_tr("剪切"))
        act_cut.triggered.connect(self.cut)
        act_copy = menu.addAction(safe_tr("复制"))
        act_copy.triggered.connect(self.copy)
        act_paste = menu.addAction(safe_tr("粘贴"))
        act_paste.triggered.connect(self.paste)
        menu.addSeparator()

        act_bold = menu.addAction(safe_tr("加粗"))
        act_bold.triggered.connect(lambda: self.set_bold())
        act_italic = menu.addAction(safe_tr("倾斜"))
        act_italic.triggered.connect(lambda: self.set_italic())
        act_underline = menu.addAction(safe_tr("下划线"))
        act_underline.triggered.connect(lambda: self.set_underline())
        menu.addSeparator()

        act_inc_sz = menu.addAction(safe_tr("增大字号"))
        act_inc_sz.triggered.connect(lambda: self.step_font_size(1))
        act_dec_sz = menu.addAction(safe_tr("减小字号"))
        act_dec_sz.triggered.connect(lambda: self.step_font_size(-1))
        menu.addSeparator()

        act_demote = menu.addAction(safe_tr("增加缩进量"))
        act_demote.triggered.connect(self.demote)
        act_promote = menu.addAction(safe_tr("减少缩进量"))
        act_promote.triggered.connect(self.promote)
        menu.addSeparator()

        act_reset = menu.addAction(safe_tr("重置格式"))
        act_reset.triggered.connect(self.reset_formatting)
        menu.addSeparator()

        registry = self._action_registry()
        bu_type = self.textCursor().blockFormat().property(PROP_BULLET_TYPE)
        entries = (
            ("字体(&F)...", "format_font", None),
            ("段落(&P)...", "format_paragraph", None),
            ("项目符号(&B)", "format_bullets", bu_type in ("char", "blip")),
            ("超链接(&H)...", "hyperlink", None),
        )
        for label, action_id, checked in entries:
            act = menu.addAction(safe_tr(label))
            act.setObjectName(action_id)
            if checked is not None:
                act.setCheckable(True)
                act.setChecked(checked)
            act.setEnabled(registry is not None)
            if registry is not None:
                act.triggered.connect(lambda _=False, a=action_id: registry.trigger_action(a))

    def _action_registry(self) -> Any:
        """The window's command registry, so menu entries run the same commands."""
        sc = self.scene()
        for view in sc.views() if sc is not None else []:
            registry = getattr(editor_window(view), "action_registry", None)
            if registry is not None:
                return registry
        return None
