# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire line portions layout engine and line height calculation.

Derived from Apache OpenOffice Writer main/sw/source/core/text/porlay.cxx
(SwLineLayout::CalcLine, lcl_HasOnlyBlanks), porrst.cxx (SwBreakPortion,
SwTxtFrm::EmptyHeight) and porfly.cxx (SwFlyCntPortion::SetBase) (Apache License 2.0).

This module implements:
1. Fine-grained paragraph decomposition into line portions (Text, Blank, Tab, Break, Graphic).
2. OpenOffice Writer #i3952: blanks and tabs do not raise a line's height.
3. Microsoft Word paragraph spacing collapse: max(p1.sp.after, p2.sp.before).
4. East Asian document line grid snapping (15.6pt, 18pt pitch) matching Word behavior.
5. Justified text (jc == 'both') with up to 20% inter-word spacing micro-compression.
6. Kinsoku Shori (避头尾规则) for East Asian line breaking.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, NamedTuple

from atboffice.modules.writer.layout import revisions
from atboffice.modules.writer.layout.composed_text import (
    Composed,
    TextPiece,
    compose_eq,
    compose_two_lines,
    fit_text,
)
from atboffice.modules.writer.layout.distribute import distribute_line
from atboffice.modules.writer.layout.horizontal_rule import (
    fit_beside_floats,
    fit_rules,
    rule_alignment,
)
from atboffice.modules.writer.layout.note_marks import NoteMarks, note_marks
from atboffice.modules.writer.layout.wrap import FloatBox, calculate_line_segments, rotated_size
from atboffice.modules.writer.models.asian_layout import EqItem, in_two_lines
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    FieldBeginItem,
    NoteRefItem,
    Paragraph,
    RubyItem,
    RunItem,
    SymbolItem,
    TabItem,
    TextItem,
    ilen,
)
from atboffice.modules.writer.models.drawing import PictureItem, WrapMode
from atboffice.modules.writer.models.omml import OfficeMathItem
from atboffice.modules.writer.models.properties import (
    RunProperties,
    SectionProperties,
    is_dark_color,
)
from atboffice.modules.writer.models.styles import (
    merge_r_props,
    resolve_p_props_readonly,
    resolve_r_props_readonly,
    style_resolution_scope,
)
from atboffice.modules.writer.models.text_effects import text_effects
from atboffice.utils.font_metrics import (
    compute_font_metrics as calibrated_font_metrics,
)
from atboffice.utils.font_metrics import (
    get_calibrated_char_em,
    get_calibrated_em_tables,
    normalize_font_key,
)
from atboffice.utils.font_metrics import (
    get_line_factor as calibrated_line_factor,
)
from atboffice.utils.font_metrics import (
    get_space_em as calibrated_space_em,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Font Line Factors (Single-space line height as multiple of font size)
# Matched to Word / Quire metrics table
# ---------------------------------------------------------------------------

FONT_LINE_FACTORS: dict[str, float] = {
    "calibri": 1.2207,
    "calibri light": 1.2207,
    "cambria": 1.1724,
    "times new roman": 1.149,
    "arial": 1.149,
    "courier new": 1.1328,
    "verdana": 1.2153,
    "georgia": 1.1362,
    "tahoma": 1.2069,
    "trebuchet ms": 1.1611,
    "segoe ui": 1.3301,
    "garamond": 1.1235,
    "comic sans ms": 1.3936,
    "book antiqua": 1.1704,
    "bookman old style": 1.1636,
    "century gothic": 1.2251,
    "palatino linotype": 1.1353,
    "lucida console": 1.0,
    "impact": 1.2197,
    "arial black": 1.41,
    "arial narrow": 1.149,
    "franklin gothic medium": 1.1338,
    "symbol": 1.2275,
    "wingdings": 1.1,
    "aptos": 1.2,
    "helvetica": 1.149,
    # East Asian fonts
    "simsun": 1.17,
    "nsimsun": 1.17,
    "simhei": 1.17,
    "kaiti": 1.17,
    "fangsong": 1.17,
    "microsoft yahei": 1.33,
    "dengxian": 1.25,
    "ms mincho": 1.0,
    "ms pmincho": 1.0,
    "ms gothic": 1.0,
    "ms pgothic": 1.0,
    "ms ui gothic": 1.0,
    "yu mincho": 1.73,
    "yu gothic": 1.73,
    "yu gothic light": 1.73,
    "meiryo": 1.5,
    "malgun gothic": 1.33,
    "batang": 1.15,
    "gulim": 1.15,
    "dotum": 1.15,
}

# Average character width ratios relative to font size for Latin fonts
LATIN_SPACE_EM: dict[str, float] = {
    "times new roman": 0.25,
    "arial": 0.2778,
    "calibri": 0.2261,
    "calibri light": 0.2261,
    "cambria": 0.2197,
    "georgia": 0.2412,
    "verdana": 0.3516,
    "tahoma": 0.3125,
    "courier new": 0.6,
    "garamond": 0.25,
    "book antiqua": 0.25,
    "palatino linotype": 0.25,
    "segoe ui": 0.2744,
    "trebuchet ms": 0.3013,
    "century gothic": 0.2773,
    "helvetica": 0.2778,
    "aptos": 0.2,
}

# East Asian CJK Kinsoku Shori (避头尾规则)
FORBIDDEN_LINE_STARTS: frozenset[str] = frozenset(
    "，。！？、；：）》」』’”·…—～〉】｝］,.!?):;]}>\"'”’»›"
)

# Portion.data of the tab that follows a list number
LABEL_TAB = "label-tab"

# Superscript/subscript glyph size and baseline offsets, as fractions of the run's size
VERT_SIZE_RATIO = 0.65
SUPERSCRIPT_RISE = 1.0 / 3.0
SUBSCRIPT_DROP = 0.2

FORBIDDEN_LINE_ENDS: frozenset[str] = frozenset('（《「『‘“【〈｛［([{"“‘«‹')

# CJK character detection regex (retained for backwards compatibility)
CJK_REGEX = re.compile(
    r"[\u1100-\u11ff\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f"
    r"\uff00-\uff60\uffdd-\uffe7\uffef]"
)


def is_cjk_char(ch: str) -> bool:
    """Return True if character belongs to East Asian CJK Unicode blocks."""
    if not ch:
        return False
    code = ord(ch[0])
    if code < 0x1100:
        return False
    return (
        0x2E80 <= code <= 0x9FFF
        or (0xFF00 <= code <= 0xFFEF and not _is_halfwidth_form(code))
        or 0xAC00 <= code <= 0xD7AF
        or 0x1100 <= code <= 0x11FF
        or 0xF900 <= code <= 0xFAFF
        or 0xFE30 <= code <= 0xFE4F
    )


def _is_halfwidth_form(code: int) -> bool:
    """Halfwidth katakana/hangul and halfwidth symbols are narrow, not 1em CJK glyphs."""
    return 0xFF61 <= code <= 0xFFDC or 0xFFE8 <= code <= 0xFFEE


def _is_ideograph_em(code: int) -> bool:
    """Ideographs, kana and hangul syllables: always one em, no need to measure."""
    return (
        0x3040 <= code <= 0x30FF
        or 0x3400 <= code <= 0x9FFF
        or 0xAC00 <= code <= 0xD7AF
        or 0x1100 <= code <= 0x11FF
        or 0xF900 <= code <= 0xFAFF
    )


# Word's grey form-field shading behind legacy form fields (Developer > Legacy Tools).
FORM_FIELD_SHADING = "#D8D8D8"


def _legacy_checkbox(item: Any) -> tuple[bool, float | None] | None:
    """``(checked, size pt)`` of a legacy FORMCHECKBOX field begin, else None."""
    ff = getattr(item, "ff_data", None)
    if not isinstance(ff, dict) or ff.get("type") != "checkbox":
        return None
    size = ff.get("size")
    return bool(ff.get("checked")), float(size) if size else None


def _ruby_portion(
    ruby: RubyItem,
    item: RunItem,
    r_pr: RunProperties,
    font_sz: float,
    font_family: str,
    char_offset: int,
) -> Portion:
    """Text with a phonetic guide above it: ``ruby``, shown for ``item`` of the paragraph."""
    base_txt = ruby.base or ""
    rt_txt = ruby.rt or ""
    base_sz = (
        ruby.base_r_pr.sz
        if getattr(ruby.base_r_pr, "sz_explicit", False) or ruby.base_r_pr.sz != 12.0
        else font_sz
    )
    base_fam = ruby.base_r_pr.font_ea or ruby.base_r_pr.font or font_family
    rt_sz_hps = (ruby.pr or {}).get("hps")
    if rt_sz_hps:
        try:
            rt_sz = max(4.0, float(rt_sz_hps) / 2.0)
        except ValueError:
            rt_sz = max(5.0, round(base_sz * 0.5, 2))
    elif getattr(ruby.rt_r_pr, "sz_explicit", False) or ruby.rt_r_pr.sz != 12.0:
        rt_sz = ruby.rt_r_pr.sz
    else:
        rt_sz = max(5.0, round(base_sz * 0.5, 2))
    base_w = measure_text_width(base_txt, base_sz, base_fam, bold=bool(r_pr.b))
    rt_w = measure_text_width(rt_txt, rt_sz, base_fam) if rt_txt else 0.0
    base_asc, base_desc = compute_font_metrics(base_sz, base_fam, bold=bool(r_pr.b))
    rt_asc, rt_desc = compute_font_metrics(rt_sz, base_fam) if rt_txt else (0.0, 0.0)
    raise_pt = _ruby_raise(ruby) if rt_txt else None
    if raise_pt is None:
        ascent = base_asc + (rt_asc + rt_desc if rt_txt else 0.0)
    else:
        ascent = max(base_asc, raise_pt + rt_asc)
    return Portion(
        type=PortionType.TEXT,
        text=base_txt,
        width=max(base_w, rt_w),
        ascent=ascent,
        descent=base_desc,
        font_size=base_sz,
        font_family=base_fam,
        bold=bool(r_pr.b),
        italic=bool(r_pr.i),
        color=r_pr.color,
        underline=_norm_underline(r_pr),
        underline_color=_underline_color(r_pr),
        counts_for_height=True,
        char_offset=char_offset,
        length=1,
        data=item,
        ruby_text=rt_txt,
        ruby_font_size=rt_sz,
        ruby_align=(ruby.pr or {}).get("rubyAlign", "distributeSpace"),
        ruby_raise_pt=raise_pt,
    )


def _ruby_raise(ruby: RubyItem) -> float | None:
    """Points from the baseline of the text up to that of the guide, None when not given."""
    try:
        raise_pt = float((ruby.pr or {}).get("hpsRaise") or 0.0) / 2.0
    except ValueError:
        logger.debug("Ignoring malformed w:hpsRaise", exc_info=True)
        return None
    return raise_pt if raise_pt > 0.0 else None


def _composed_portion(
    composed: Composed, text: str, r_pr: Any, size: float, char_offset: int
) -> Portion:
    """The portion that draws ``composed`` for ``text``; one character long."""
    return Portion(
        type=PortionType.TEXT,
        text=text,
        width=composed.width,
        ascent=composed.ascent,
        descent=composed.descent,
        font_size=size,
        font_family=composed.pieces[0].family,
        bold=bool(r_pr.b),
        italic=bool(r_pr.i),
        color=r_pr.color,
        underline=_norm_underline(r_pr),
        underline_color=_underline_color(r_pr),
        highlight=r_pr.highlight,
        strikethrough=bool(r_pr.strike),
        dstrike=bool(r_pr.dstrike),
        char_offset=char_offset,
        length=1,
        pieces=composed.pieces,
    )


def _comment_marker(item: Any) -> tuple[str, str] | None:
    t = getattr(item, "t", "")
    if t in ("cs", "ce"):
        return t, str(getattr(item, "comment_id", ""))
    return None


def _comments_open_at(doc: Any, p: Paragraph) -> frozenset[str]:
    """Comment ranges already open where ``p`` starts (a range may span paragraphs).

    Cached on the document; rebuilt when its paragraphs or comments change in number.
    """
    comments = getattr(doc, "comments", None) or {}
    if not comments:
        return frozenset()
    from atboffice.modules.writer.models.document import reindex

    if getattr(doc, "_idx_dirty", False):
        reindex(doc)
    stories = [doc.main, *doc.hf.values(), *doc.fn.values(), *doc.en.values()]
    # Cheap per-call stamp: a full walk happens only when paragraphs or comments change.
    stamp = (len(comments), tuple((id(s.paras), len(s.paras)) for s in stories))
    cache = getattr(doc, "_comment_open_cache", None)
    if cache is None or cache[0] != stamp:
        open_at: dict[int, frozenset[str]] = {}
        for story in stories:
            active: set[str] = set()
            for para in story.paras:
                open_at[id(para)] = frozenset(active)
                for item in para.runs:
                    marker = _comment_marker(item)
                    if marker is None:
                        continue
                    kind, cid = marker
                    if kind == "cs":
                        active.add(cid)
                    else:
                        active.discard(cid)
        cache = (stamp, open_at)
        doc._comment_open_cache = cache
    return cache[1].get(id(p), frozenset())


def _mark_comment_ranges(
    portions: list[Portion], p: Paragraph, doc: Any, starts: list[tuple[int, Any]]
) -> None:
    """Tag portions inside a comment's range so markup view can shade them (#761).

    ``starts`` holds the first portion index of every shown item, in order. The portions are
    matched by item: their offsets do not tell a list label from the first characters, nor
    follow the items for every kind of content (#959).
    """
    active = set(_comments_open_at(doc, p))
    has_markers = any(_comment_marker(item) for item in p.runs)
    if not active and not has_markers:
        return
    ends = [start for start, _ in starts[1:]] + [len(portions)]
    spans = {id(item): (start, end) for (start, item), end in zip(starts, ends)}
    for item in p.runs:
        marker = _comment_marker(item)
        if marker is not None:
            kind, cid = marker
            if kind == "cs":
                active.add(cid)
            else:
                active.discard(cid)
            continue
        if not active:
            continue
        start, end = spans.get(id(item), (0, 0))
        for pt in portions[start:end]:
            if pt.type in (PortionType.TEXT, PortionType.BLANK, PortionType.GRAPHIC):
                pt.comment_ids = tuple(sorted(active))


_MERGE_FIELD = re.compile(
    r"\s*(MERGEFIELD|ADDRESSBLOCK|GREETINGLINE|MERGEREC|MERGESEQ)\b", re.IGNORECASE
)


def _mark_merge_fields(
    portions: list[Portion], p: Paragraph, starts: list[tuple[int, Any]]
) -> None:
    """Tag the portions of mail merge fields, which the view can highlight (#961)."""
    if not any(item.t == "fb" and _MERGE_FIELD.match(item.instr or "") for item in p.runs):
        return
    ends = [start for start, _ in starts[1:]] + [len(portions)]
    spans = {id(item): (start, end) for (start, item), end in zip(starts, ends)}
    open_fields: list[bool] = []
    for item in p.runs:
        if item.t == "fb":
            open_fields.append(bool(_MERGE_FIELD.match(item.instr or "")))
        elif item.t == "fe" and open_fields:
            open_fields.pop()
        elif any(open_fields):
            start, end = spans.get(id(item), (0, 0))
            for pt in portions[start:end]:
                pt.merge_field = pt.type in (PortionType.TEXT, PortionType.BLANK)


# Word puts about a quarter em between ideographs and adjacent Latin text or digits.
AUTOSPACE_EM = 0.25


def _autospace_kind(ch: str) -> str:
    """Classify ``ch`` for East Asian autospacing: "cjk", "latin", "digit" or ""."""
    code = ord(ch)
    if _is_ideograph_em(code):
        return "cjk"
    if code < 0x2E80:
        if ch.isdigit():
            return "digit" if ch.isascii() else ""
        if ch.isalpha():
            return "latin"
    return ""


def _apply_east_asian_autospace(portions: list[Portion], *, latin: bool, digits: bool) -> None:
    """Widen portions where an ideograph meets Latin text (autoSpaceDE) or a digit (autoSpaceDN).

    Word turns both on by default; the gap sits at the end of the left portion so the
    glyphs keep their positions and line breaking sees the wider text (#759).
    """
    if not (latin or digits):
        return
    prev: Portion | None = None
    for pt in portions:
        if pt.type is not PortionType.TEXT or not pt.text:
            prev = None
            continue
        if prev is not None:
            left = _autospace_kind(prev.text[-1])
            right = _autospace_kind(pt.text[0])
            pair = {left, right}
            other = (pair - {"cjk"}).pop() if "cjk" in pair and len(pair) == 2 else ""
            if (other == "latin" and latin) or (other == "digit" and digits):
                cjk_size = prev.font_size if left == "cjk" else pt.font_size
                gap = round(cjk_size * AUTOSPACE_EM, 4)
                prev.autospace += gap
                prev.width += gap
        prev = pt


def _is_cjk_portion(pt: Portion) -> bool:
    """Return True if ``pt`` is a TEXT portion starting with a CJK character."""
    return pt.type is PortionType.TEXT and bool(pt.text) and is_cjk_char(pt.text[0])


def get_font_key(name: str) -> str:
    """Normalize font family name to lowercase key."""
    return normalize_font_key(name)


def get_line_factor(font_family: str) -> float:
    """Return line height factor for a given font family."""
    return calibrated_line_factor(font_family)


def get_space_em(font_family: str) -> float:
    """Return standard space width as a fraction of font size (em)."""
    return calibrated_space_em(font_family)


# Adobe Symbol encoding for the codes whose glyph differs from ASCII / Latin-1
_SYMBOL_ENCODING: dict[int, str] = {
    **dict(zip(range(0x41, 0x5B), "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ", strict=True)),
    **dict(zip(range(0x61, 0x7B), "αβχδεφγηιϕκλμνοπθρστυϖωξψζ", strict=True)),
    0x22: "∀",
    0x24: "∃",
    0x27: "∋",
    0x2A: "∗",
    0x2D: "−",
    0x40: "≅",
    0x5E: "⊥",
    0xA0: "€",
    0xA1: "ϒ",
    0xA2: "′",
    0xA3: "≤",
    0xA4: "⁄",
    0xA5: "∞",
    0xA6: "ƒ",
    0xA7: "♣",
    0xA8: "♦",
    0xA9: "♥",
    0xAA: "♠",
    0xAB: "↔",
    0xAC: "←",
    0xAD: "↑",
    0xAE: "→",
    0xAF: "↓",
    0xB0: "°",
    0xB1: "±",
    0xB2: "″",
    0xB3: "≥",
    0xB4: "×",
    0xB5: "∝",
    0xB6: "∂",
    0xB7: "•",
    0xB8: "÷",
    0xB9: "≠",
    0xBA: "≡",
    0xBB: "≈",
    0xBC: "…",
    0xBE: "—",
    0xBF: "↵",
    0xC0: "ℵ",
    0xC1: "ℑ",
    0xC2: "ℜ",
    0xC3: "℘",
    0xC4: "⊗",
    0xC5: "⊕",
    0xC6: "∅",
    0xC7: "∩",
    0xC8: "∪",
    0xC9: "⊃",
    0xCA: "⊇",
    0xCB: "⊄",
    0xCC: "⊂",
    0xCD: "⊆",
    0xCE: "∈",
    0xCF: "∉",
    0xD0: "∠",
    0xD1: "∇",
    0xD2: "®",
    0xD3: "©",
    0xD4: "™",
    0xD5: "∏",
    0xD6: "√",
    0xD7: "⋅",
    0xD8: "¬",
    0xD9: "∧",
    0xDA: "∨",
    0xDB: "⇔",
    0xDC: "⇐",
    0xDD: "⇑",
    0xDE: "⇒",
    0xDF: "⇓",
    0xE0: "◊",
    0xE1: "⟨",
    0xE2: "®",
    0xE3: "©",
    0xE4: "™",
    0xE5: "∑",
    0xF1: "⟩",
    0xF2: "∫",
}


def _is_symbol_font(font: str) -> bool:
    low = (font or "").lower()
    return any(k in low for k in ("symbol", "wingdings", "webdings"))


def _is_math_portion(pt: Portion) -> bool:
    return pt.type is PortionType.GRAPHIC and isinstance(pt.data, OfficeMathItem)


def _is_empty_portion(pt: Portion) -> bool:
    return pt.type in (PortionType.BLANK, PortionType.MARK) or (
        pt.type is PortionType.TEXT and not pt.text.strip()
    )


def _math_only_paragraph(portions: list[Portion]) -> bool:
    """True when equations are a paragraph's only content: Word then shows them as display math.

    A space beside an ``m:oMath`` is content too and keeps it in line with the text (#1227);
    an ``m:oMathPara`` is display math all the same.
    """
    has_math = has_inline = has_space = False
    for pt in portions:
        if _is_math_portion(pt):
            has_math = True
            has_inline = has_inline or not pt.data.display
        elif not _is_empty_portion(pt):
            return False
        elif pt.type is not PortionType.MARK and pt.text:
            has_space = True
    return has_math and not (has_inline and has_space)


def _display_math_jc(portions: list[Portion], math_only: bool = False) -> str | None:
    """Alignment of a line that holds only display equations.

    An ``m:oMathPara``, or ``m:oMath`` zones that fill their paragraph alone (#760), are
    display math: Word centres them as a group whatever the paragraph's alignment, unless
    ``m:oMathParaPr/m:jc`` says left or right.
    """
    math_item = None
    for pt in portions:
        if _is_empty_portion(pt):
            continue
        if not _is_math_portion(pt):
            return None
        if not (pt.data.display or math_only):
            return None
        if math_item is not None and not math_only:
            return None
        math_item = math_item or pt.data
    if math_item is None:
        return None
    jc = math_item.jc or "centerGroup"
    return jc if jc in ("left", "right") else "center"


# Webdings code -> Unicode, from Microsoft's mapping that Unicode 7.0 encoded the font's
# pictographs for (alanwood.net/webdings.html). Word draws these from the Webdings face;
# with no Webdings installed Quire draws the Unicode pictograph instead of a bullet (#753).
_WEBDINGS_SOURCE = (
    "21:1F577 22:1F578 23:1F572 24:1F576 25:1F3C6 26:1F396 27:1F587 28:1F5E8 29:1F5E9 "
    "2A:1F5F0 2B:1F5F1 2C:1F336 2D:1F397 2E:1F67E 2F:1F67C 30:1F5D5 31:1F5D6 32:1F5D7 "
    "33:23F4 34:23F5 35:23F6 36:23F7 37:23EA 38:23E9 39:23EE 3A:23ED 3B:23F8 3C:23F9 "
    "3D:23FA 3E:1F5DA 3F:1F5F3 40:1F6E0 41:1F3D7 42:1F3D8 43:1F3D9 44:1F3DA 45:1F3DC "
    "46:1F3ED 47:1F3DB 48:1F3E0 49:1F3D6 4A:1F3DD 4B:1F6E3 4C:1F50D 4D:1F3D4 4E:1F441 "
    "4F:1F442 50:1F3DE 51:1F3D5 52:1F6E4 53:1F3DF 54:1F6F3 55:1F56C 56:1F56B 57:1F568 "
    "58:1F508 59:1F394 5A:1F395 5B:1F5EC 5C:1F67D 5D:1F5ED 5E:1F5EA 5F:1F5EB 60:2B94 "
    "61:2714 62:1F6B2 63:25A1 64:1F6E1 65:1F4E6 66:1F6F1 67:25A0 68:1F691 69:1F6C8 "
    "6A:1F6E9 6B:1F6F0 6C:1F7C8 6D:1F574 6E:26AB 6F:1F6E5 70:1F694 71:1F5D8 72:1F5D9 "
    "73:2753 74:1F6F2 75:1F687 76:1F68D 77:26F3 78:1F6C7 79:2296 7A:1F6AD 7B:1F5EE "
    "7C:007C 7D:1F5EF 7E:1F5F2 80:1F6B9 81:1F6BA 82:1F6C9 83:1F6CA 84:1F6BC 85:1F47D "
    "86:1F3CB 87:26F7 88:1F3C2 89:1F3CC 8A:1F3CA 8B:1F3C4 8C:1F3CD 8D:1F3CE 8E:1F698 "
    "8F:1F5E0 90:1F6E2 91:1F4B0 92:1F3F7 93:1F4B3 94:1F46A 95:1F5E1 96:1F5E2 97:1F5E3 "
    "98:272F 99:1F584 9A:1F585 9B:1F583 9C:1F586 9D:1F5B9 9E:1F5BA 9F:1F5BB A0:1F575 "
    "A1:1F570 A2:1F5BD A3:1F5BE A4:1F4CB A5:1F5D2 A6:1F5D3 A7:1F4D6 A8:1F4DA A9:1F5DE "
    "AA:1F5DF AB:1F5C3 AC:1F5C2 AD:1F5BC AE:1F3AD AF:1F39C B0:1F398 B1:1F399 B2:1F3A7 "
    "B3:1F4BF B4:1F39E B5:1F4F7 B6:1F39F B7:1F3AC B8:1F4FD B9:1F4F9 BA:1F4FE BB:1F4FB "
    "BC:1F39A BD:1F39B BE:1F4FA BF:1F4BB C0:1F5A5 C1:1F5A6 C2:1F5A7 C3:1F579 C4:1F3AE "
    "C5:1F57B C6:1F57C C7:1F4DF C8:1F581 C9:1F580 CA:1F5A8 CB:1F5A9 CC:1F5BF CD:1F5AA "
    "CE:1F5DC CF:1F512 D0:1F513 D1:1F5DD D2:1F4E5 D3:1F4E4 D4:1F573 D5:1F323 D6:1F324 "
    "D7:1F325 D8:1F326 D9:2601 DA:1F327 DB:1F328 DC:1F329 DD:1F32A DE:1F32C DF:1F32B "
    "E0:1F31C E1:1F321 E2:1F6CB E3:1F6CF E4:1F37D E5:1F378 E6:1F6CE E7:1F6CD E8:24C5 "
    "E9:267F EA:1F6C6 EB:1F588 EC:1F393 ED:1F5E4 EE:1F5E5 EF:1F5E6 F0:1F5E7 F1:1F6EA "
    "F2:1F43F F3:1F426 F4:1F41F F5:1F415 F6:1F408 F7:1F66C F8:1F66E F9:1F66D FA:1F66F "
    "FB:1F5FA FC:1F30D FD:1F30F FE:1F30E FF:1F54A "
)
_WEBDINGS: dict[int, str] = {
    int(code, 16): chr(int(cp, 16))
    for code, cp in (pair.split(":") for pair in _WEBDINGS_SOURCE.split())
}


def map_symbol_char(ch: str, font: str = "") -> str:
    """Map Symbol, Wingdings, and private-use bullet glyphs to standard Unicode characters."""
    if not ch:
        return ""
    f = str(font or "").lower()
    code = ord(ch[0]) & 0xFF
    if ord(ch[0]) in (0x20, 0xF020):
        return " "  # every symbol font keeps the space at 0x20

    # Wingdings 2
    if "wingdings" in f and "2" in f:
        if 0x96 <= code <= 0x9D:
            return "●"
        if 0x9E <= code <= 0xA5:
            return "■"
        if 0xA6 <= code <= 0xAD:
            return "◆"
        w2_map = {0x50: "✓", 0x4F: "✗", 0x51: "☒", 0x52: "☑", 0xE9: "★", 0xEA: "★"}
        return w2_map.get(code, "•")

    # Wingdings 3
    if "wingdings" in f and "3" in f:
        w3_map = {
            0x7D: "►",
            0x84: "►",
            0x75: "►",
            0x71: "◄",
            0x70: "▲",
            0x72: "▼",
            0xC6: "➔",
            0xC7: "⬅",
        }
        return w3_map.get(code, "▸")

    # Wingdings (standard)
    if f.startswith("wingdings"):
        w_map = {
            "l": "●",
            "n": "■",
            "q": "❑",
            "u": "◆",
            "v": "❖",
            "Ø": "➢",
            "ü": "✓",
            "§": "▪",
            "o": "❍",
            "p": "□",
            "w": "⬥",
            "Ü": "➢",
            "à": "➔",
            "è": "➜",
            "Þ": "➝",
            "ð": "⇨",
            "ª": "✦",
            "¨": "◻",
            "m": "❍",
            "r": "❒",
            "s": "⬧",
            "t": "⧫",
            "x": "⌧",
            "¡": "○",
            "¤": "◉",
            "«": "★",
            "\uf06e": "■",
            "\uf06c": "●",
            "\uf075": "◆",
            "\uf0fc": "✓",
            "\uf0d8": "➢",
            "\uf0a7": "▪",
            "\uf049": "✋",
            "\uf04a": "☺",
            "\uf04b": "😐",
            "\uf04c": "☹",
            "I": "✋",
            "J": "☺",
            "K": "😐",
            "L": "☹",
            "\uf0b2": "✧",
        }
        if ch in w_map:
            return w_map[ch]
        c_ascii = chr(code)
        if c_ascii in w_map:
            return w_map[c_ascii]
        return "•"

    # Webdings: symbol-encoded like Wingdings; Unicode 7.0 added its pictographs
    if f.startswith("webdings"):
        return _WEBDINGS.get(code, "•")

    # Symbol
    if "symbol" in f:
        sym_map = {"·": "•", "\uf0b7": "•", "Þ": "⇒", "®": "→", "¾": "—"}
        if ch in sym_map:
            return sym_map[ch]
        c_ascii = chr(code)
        if c_ascii in sym_map:
            return sym_map[c_ascii]
        if 0xF000 <= ord(ch[0]) <= 0xF0FF:
            return _SYMBOL_ENCODING.get(code) or (chr(code) if 0x21 <= code <= 0x7E else "•")
        return ch

    # General private-use area characters often used for bullets
    if ch in ("", ""):
        return "•"
    if 0xF000 <= ord(ch[0]) <= 0xF0FF:
        p_map = {
            "\uf06e": "■",
            "\uf06c": "●",
            "\uf075": "◆",
            "\uf0fc": "✓",
            "\uf0d8": "➢",
            "\uf0a7": "▪",
            "\uf0b7": "•",
            "\uf049": "✋",
            "\uf04a": "☺",
            "\uf04b": "😐",
            "\uf04c": "☹",
            "\uf0b2": "✧",
        }
        return p_map.get(ch, "•")

    return ch


_COMPLEX_SCRIPT_RE = re.compile("[֐-׿؀-ۿ܀-ݏݐ-ݿހ-޿ࢠ-ࣿיִ-﷿ﹰ-﻿]")


def _uses_complex_script(r_pr: Any, item: Any) -> bool:
    """A run Word formats with its complex-script font and size: w:rtl, or Hebrew/Arabic text."""
    if getattr(r_pr, "rtl", False):
        return True
    text = getattr(item, "text", None)
    return bool(text) and _COMPLEX_SCRIPT_RE.search(text) is not None


def num_def(doc: Any, num_id: str | int) -> dict[str, Any] | None:
    """Lookup concrete num and abstractNum definitions, following ``numStyleLink``."""
    numbering = getattr(doc, "numbering", {}) or {}
    nums = numbering.get("nums", {})
    abs_map = numbering.get("abs", {})
    entry = nums.get(str(num_id))
    if not entry:
        return None
    abs_id = str(entry.get("abs", ""))
    abs_entry = abs_map.get(abs_id)
    if not abs_entry:
        return None

    # Resolve w:numStyleLink -> numbering style -> target num -> target abstractNum
    seen: set[str] = {abs_id}
    styles = getattr(doc, "styles", None) or {}
    cur_abs = abs_entry
    while isinstance(cur_abs, dict):
        s_link = cur_abs.get("style_link") or cur_abs.get("styleLink")
        if not s_link:
            break
        st = styles.get(s_link)
        st_num = getattr(getattr(st, "p_pr", None), "num", None) if st is not None else None
        if st_num is None or getattr(st_num, "id", None) is None:
            break
        target_num = nums.get(str(st_num.id))
        if not target_num:
            break
        target_abs_id = str(target_num.get("abs", ""))
        if not target_abs_id or target_abs_id in seen:
            break
        target_abs = abs_map.get(target_abs_id)
        if not target_abs:
            break
        seen.add(target_abs_id)
        cur_abs = target_abs

    return {"num": entry, "abs": cur_abs}


def num_level_def(doc: Any, num_id: str | int, lvl: int) -> dict[str, Any]:
    """Retrieve level definition, applying overrides if present."""
    d = num_def(doc, num_id)
    if not d:
        return {}
    ov_map = d["num"].get("ov", {}) or {}
    ov = ov_map.get(lvl) if lvl in ov_map else ov_map.get(str(lvl))
    levels = d["abs"].get("levels", [])
    base = levels[lvl] if (0 <= lvl < len(levels)) else (levels[-1] if levels else {})
    if not isinstance(base, dict):
        base = {}
    if ov and isinstance(ov, dict) and "lvl" in ov:
        return ov["lvl"]
    if ov and isinstance(ov, dict):
        merged = dict(base)
        for k in ("start", "fmt", "text"):
            if k in ov and ov[k] is not None:
                merged[k] = ov[k]
        if ov.get("fmt") is not None:  # the w:format goes with the w:numFmt it is on
            merged["format"] = ov.get("format")
        return merged
    return base


def compute_lists(doc: Any, stories: list[Any] | None = None) -> dict[int, dict[str, Any]]:
    """Walk paragraphs in reading order and compute list labels and counters.

    Matches the reference implementation in Quire (dmodel.js:562-616).
    Updates each paragraph's `label` attribute and returns a dict mapping
    paragraph.id to label metadata.
    """
    from atboffice.modules.writer.layout.pagination import format_number
    from atboffice.modules.writer.models.document import Paragraph, plen

    labels: dict[int, dict[str, Any]] = {}
    counters: dict[str, list[int | None]] = {}  # absId -> int[9]
    seen_num: set[str] = set()
    style_has_num: dict[str, bool] = {}

    def _style_defines_num(sid: str) -> bool:
        cached = style_has_num.get(sid)
        if cached is not None:
            return cached
        from atboffice.modules.writer.models.styles import style_chain

        has = any(s.p_pr.num is not None for s in style_chain(doc, sid))
        style_has_num[sid] = has
        return has

    def visit(p: Paragraph) -> None:
        direct_p = p.p_pr
        if direct_p.num is None and not _style_defines_num(direct_p.style or "Normal"):
            p.label = ""
            return
        p_pr = resolve_p_props_readonly(doc, p)
        num = getattr(p_pr, "num", None)
        if num is None or getattr(num, "id", None) is None or str(num.id) in ("0", ""):
            p.label = ""
            return

        # Word neither shows nor counts a number on an empty paragraph that only
        # carries a section break
        if getattr(p, "sect", None) is not None and plen(p) == 0:
            p.label = ""
            p._lists_checked = True
            # Picture bullets have an empty label too, so mark the paragraph explicitly
            p._list_suppressed = True
            return

        definition = num_def(doc, num.id)
        if not definition or not definition.get("abs"):
            p.label = ""
            p._lists_checked = True
            return

        raw_lvl = getattr(num, "lvl", 0)
        lvl = max(0, min(int(raw_lvl if raw_lvl is not None else 0), 8))
        abs_id = str(definition["num"].get("abs", ""))

        if abs_id not in counters:
            counters[abs_id] = [None] * 9
        c = counters[abs_id]

        if str(num.id) not in seen_num:
            seen_num.add(str(num.id))
            ov = definition["num"].get("ov", {}) or {}
            for k, val in ov.items():
                if val and isinstance(val, dict) and val.get("start") is not None:
                    try:
                        k_int = int(k)
                        if 0 <= k_int < 9:
                            c[k_int] = None
                            for j in range(k_int + 1, 9):
                                c[j] = None
                    except (ValueError, TypeError):
                        pass  # Non-numeric keys are not cache slots.

        lv_def = num_level_def(doc, num.id, lvl)

        def start_of(l_idx: int) -> int:
            ov = definition["num"].get("ov", {}) or {}
            ov_val = ov.get(l_idx) or ov.get(str(l_idx))
            if ov_val and isinstance(ov_val, dict) and ov_val.get("start") is not None:
                return int(ov_val["start"])
            d_l = num_level_def(doc, num.id, l_idx)
            if d_l and d_l.get("start") is not None:
                return int(d_l["start"])
            return 1

        for j in range(lvl):
            if c[j] is None:
                c[j] = start_of(j)

        saved_counters = None if revisions.counts_in_numbering(doc, p) else list(c)
        c[lvl] = start_of(lvl) if c[lvl] is None else (c[lvl] + 1)

        for j in range(lvl + 1, 9):
            d_j = num_level_def(doc, num.id, j)
            restart = d_j.get("restart") if d_j else None
            if not d_j or restart is None or restart > lvl:
                c[j] = None

        pic_bullet = lv_def.get("pic_bullet")
        fmt = lv_def.get("fmt", "decimal")
        r_pr = lv_def.get("r_pr")
        font_name = getattr(r_pr, "font", None) if r_pr else None

        if pic_bullet:
            text = ""
        elif fmt == "bullet":
            raw_text = lv_def.get("text", "•") or "•"
            text = map_symbol_char(raw_text, font_name or "Symbol")
        else:
            raw_pattern = str(
                lv_def.get("text") if lv_def.get("text") is not None else f"%{lvl + 1}."
            )

            def repl(m: re.Match[str]) -> str:
                digit = int(m.group(1))
                k = digit - 1
                if k > lvl or k < 0:
                    return ""
                ld = lv_def if k == lvl else num_level_def(doc, num.id, k)
                is_lgl = bool(lv_def.get("is_lgl"))
                sub_fmt = "decimal" if (is_lgl and k < lvl) else ld.get("fmt", "decimal")
                val = c[k] if c[k] is not None else start_of(k)
                return format_number(val, sub_fmt, ld.get("format"))

            text = re.sub(r"%(\d)", repl, raw_pattern)
            # Remove any trailing unmatched percent tokens
            text = re.sub(r"%\d+", "", text)
            text = text.replace("%", "")

        if saved_counters is not None:
            # A tracked-deleted (or, in the Original views, inserted) item shows its number
            # but the items after it are numbered as if it were not there (#758).
            c[:] = saved_counters
        p.label = text
        p._lists_checked = True
        p._list_suppressed = False
        labels[p.id] = {
            "text": text,
            "lv": lv_def,
            "num_id": str(num.id),
            "lvl": lvl,
            "value": c[lvl],
            "pic_bullet": pic_bullet,
        }

    def walk_shape(item: Any) -> None:
        story = getattr(item, "story", None)
        if story is not None:
            walk_blocks(getattr(story, "blocks", []))
        for child in getattr(item, "children", None) or ():
            walk_shape(getattr(child, "item", child))

    def clear_hidden(blocks: list[Any]) -> None:
        for b in blocks:
            if isinstance(b, Paragraph):
                b.label = ""
                b._lists_checked = True
            else:
                for r in getattr(b, "rows", []):
                    for cell in getattr(r, "cells", []):
                        clear_hidden(getattr(cell, "blocks", []))

    def walk_blocks(blocks: list[Any]) -> None:
        for b in blocks:
            if isinstance(b, Paragraph):
                visit(b)
                # Lists in text boxes get their labels too, as "> [Job Title]" (#762).
                for item in b.runs:
                    if getattr(item, "story", None) is not None or getattr(item, "children", None):
                        walk_shape(item)
            elif hasattr(b, "rows"):
                for r in getattr(b, "rows", []):
                    for cell in getattr(r, "cells", []):
                        if getattr(cell.tc_pr, "v_merge", None) == "continue":
                            # Word neither shows nor counts what is in the covered part of
                            # a merged cell (#1200).
                            clear_hidden(getattr(cell, "blocks", []))
                            continue
                        walk_blocks(getattr(cell, "blocks", []))

    with style_resolution_scope(doc):
        walk_blocks(getattr(getattr(doc, "main", None), "blocks", []))
        if stories:
            for s in stories:
                walk_blocks(getattr(s, "blocks", []))

    return labels


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


class PortionType(Enum):
    """Classification of an atomic layout portion."""

    TEXT = "text"
    BLANK = "blank"
    TAB = "tab"
    BREAK = "break"
    GRAPHIC = "graphic"
    MARK = "mark"


@dataclass
class Portion:
    """An atomic inline fragment of content with font metrics and dimensions."""

    type: PortionType
    text: str = ""
    width: float = 0.0
    ascent: float = 0.0
    descent: float = 0.0
    font_size: float = 12.0
    font_family: str = "Times New Roman"
    bold: bool = False
    italic: bool = False
    color: str | None = None
    underline: str | None = None
    highlight: str | None = None
    strikethrough: bool = False
    dstrike: bool = False
    caps: bool = False
    small_caps: bool = False
    rtl: bool = False
    counts_for_height: bool = True
    char_offset: int = 0
    length: int = 0
    data: Any = None
    # Points the glyphs are drawn above (+) or below (-) the line baseline (super/subscript).
    baseline_shift: float = 0.0
    # Drawn with tracked-change markup, so its line gets a change bar in the margin.
    revised: bool = False
    # w:spacing character spacing in points, added after every character (may be negative).
    letter_spacing: float = 0.0
    # Run shading (w:rPr/w:shd) painted behind the portion, as #RRGGBB.
    shading: str | None = None
    # Character border (w:rPr/w:bdr): (line style, width pt, #RRGGBB or "auto").
    border: tuple[str, float, str] | None = None
    # Gap added after the portion by w:autoSpaceDE / w:autoSpaceDN (already in ``width``).
    autospace: float = 0.0
    # Comments whose commentRangeStart/End span covers the portion (shaded in markup).
    comment_ids: tuple[str, ...] = ()
    merge_field: bool = False  # part of a mail merge field (#961)
    # Horizontal glyph scale factor from w:rPr/w:w (1.0 = 100%).
    h_scale: float = 1.0
    # East Asian ruby phonetic guide (w:ruby) rendered above the base text.
    ruby_text: str = ""
    ruby_font_size: float = 0.0
    ruby_align: str = "distributeSpace"
    # Baseline of the guide above that of the text (w:hpsRaise, or \up in a field); None:
    # right above the text (#1049).
    ruby_raise_pt: float | None = None
    # Texts drawn in place of ``text``, which keeps the characters (layout/composed_text.py).
    pieces: tuple[TextPiece, ...] = ()
    # Outline, shadow, glow... of the letters, from the w14 markup (models/text_effects.py).
    text_fx: dict[str, Any] | None = None
    # Colour of the underline (w:u/@w:color) as #RRGGBB; None: that of the text (#1106).
    underline_color: str | None = None
    # The part of ``letter_spacing`` that the last letter of a distributed line does not have
    # after it, so that the line ends with the letter (#1159). Not in ``width``.
    tail_spacing: float = 0.0

    @property
    def height(self) -> float:
        """Return raw physical height of the portion."""
        return self.ascent + self.descent


@dataclass
class LayoutLine:
    """A single wrapped or formatted line in a paragraph."""

    portions: list[Portion] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0
    ascent: float = 0.0
    descent: float = 0.0
    baseline: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    is_last_line: bool = False
    is_hard_break: bool = False
    indent_left: float = 0.0
    indent_right: float = 0.0
    extra_space_per_blank: float = 0.0
    extra_space_per_cjk_gap: float = 0.0
    is_rtl: bool = False
    jc: str = "left"
    # Exact line spacing cut off an inline object taller than the line (#567).
    clip_graphics: bool = False

    @property
    def baseline_offset(self) -> float:
        """Return baseline vertical offset relative to line.top."""
        return self.baseline - self.top


class AnchorPlace(NamedTuple):
    """Place of an object's anchor from the paragraph's text corner, and its line."""

    x: float
    y: float
    line: int


@dataclass
class ParagraphLayout:
    """Complete layout result for a single paragraph."""

    lines: list[LayoutLine] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0
    space_before: float = 0.0
    space_after: float = 0.0
    effective_space_before: float = 0.0
    effective_space_after: float = 0.0
    # Spacing came from w:beforeAutospacing / w:afterAutospacing (dropped at a cell's edges)
    before_auto: bool = False
    after_auto: bool = False
    # w:contextualSpacing and the paragraph's own style id, for same-style spacing suppression
    contextual: bool = False
    style_id: str = "Normal"
    # In a table cell: where the paragraph's floating objects are anchored, by id(item).
    float_places: dict[int, AnchorPlace] = field(default_factory=dict)


# Word's "Auto" paragraph spacing (HTML-style autospacing) in points
AUTO_SPACING_PT = 14.0


def spacing_between(
    prev: ParagraphLayout,
    cur: ParagraphLayout,
    prev_after: float | None = None,
    cur_before: float | None = None,
) -> float:
    """Gap between two adjacent paragraphs, as Word draws it.

    The larger of the previous space after and this space before separates them; a
    contextual paragraph next to one of the same style contributes none. ``prev_after`` /
    ``cur_before`` override the layouts' own values (cell edges, split paragraphs).
    """
    same_style = prev.style_id == cur.style_id
    after = prev.space_after if prev_after is None else prev_after
    before = cur.space_before if cur_before is None else cur_before
    if prev.contextual and same_style:
        after = 0.0
    if cur.contextual and same_style:
        before = 0.0
    return max(after, before)


def resolved_paragraph_spacing(sp: Any) -> tuple[float, float]:
    """Space before/after in points, with Word's Auto spacing turned into 14pt."""
    before = AUTO_SPACING_PT if getattr(sp, "before_auto", False) else float(sp.before or 0.0)
    after = AUTO_SPACING_PT if getattr(sp, "after_auto", False) else float(sp.after or 0.0)
    return before, after


# ---------------------------------------------------------------------------
# Measurement & Metric Functions
# ---------------------------------------------------------------------------

_fm_cache: dict[tuple[str, float, bool, bool], Any] = {}


def _get_font_metrics(
    font_family: str, font_size: float, bold: bool = False, italic: bool = False
) -> Any:
    """Retrieve cached QFontMetricsF if a GUI application instance is active."""
    try:
        from PySide6.QtGui import QFont, QFontMetricsF, QGuiApplication

        if QGuiApplication.instance() is None:
            return None
        key = (get_font_key(font_family), float(font_size), bool(bold), bool(italic))
        if key in _fm_cache:
            return _fm_cache[key]
        f = QFont(font_family)
        f.setPointSizeF(font_size)
        if bold:
            f.setBold(True)
        if italic:
            f.setItalic(True)
        fm = QFontMetricsF(f)
        _fm_cache[key] = fm
        return fm
    except Exception:
        return None


_EM_PX = 1000
_em_cache: dict[tuple[str, bool, bool], Any] = {}
_em_char_cache: dict[tuple[str, bool, bool], dict[str, float]] = {}
# Faces measured from the bundled metric-compatible font (same advances as the Office face).
# Every other face is measured with the face Qt paints; calibrated estimates apply only
# when no GUI application exists.
_BUNDLED_METRICS = {
    "calibri": "Carlito",
    "carlito": "Carlito",
    "cambria": "Caladea",
    "caladea": "Caladea",
    "times new roman": "Tinos",
    "times": "Tinos",
    "tinos": "Tinos",
    "liberation serif": "Tinos",
}


_measured_family_cache: dict[str, str] = {}


def _measured_family(font_family: str) -> str | None:
    """Family whose advances layout measures: the bundled stand-in, else what Qt paints.

    Unbundled faces resolve exactly as the canvas resolves them, so layout and paint
    measure the same glyphs. ``None`` when there is no stand-in and no GUI application.
    """
    bundled = _BUNDLED_METRICS.get(get_font_key(font_family))
    if bundled is not None:
        return bundled
    cached = _measured_family_cache.get(font_family)
    if cached is not None:
        return cached
    qt = _get_qt_gui_imports()
    if qt is None:
        return None
    _QFont, _QFontDatabase, _QFontMetricsF, QGuiApplication, register_bundled_fonts = qt
    if QGuiApplication.instance() is None or not register_bundled_fonts():
        return None
    from atboffice.utils.font_registry import (
        document_font_families,
        resolve_font_family,
        scan_system_fonts,
    )

    available = set(scan_system_fonts())
    if available:
        for cand in document_font_families(font_family):
            if cand in available:
                # A stand-in that is itself an installed Office face (Times New Roman on
                # macOS and Windows) is measured as that face is.
                cand = _BUNDLED_METRICS.get(get_font_key(cand), cand)
                _measured_family_cache[font_family] = cand
                return cand
    resolved = resolve_font_family(font_family)
    _measured_family_cache[font_family] = resolved
    return resolved


def forget_measured_families(names: Iterable[str]) -> None:
    """Look up the stand-ins of ``names`` again: a font table said more about them."""
    for name in names:
        _measured_family_cache.pop(name, None)


def _em_cache_key(
    font_family: str, bold: bool = False, italic: bool = False
) -> tuple[str, bool, bool] | None:
    """Return ``(measured_family, bold, italic)`` or ``None`` when Qt cannot measure it."""
    family = _measured_family(font_family)
    if family is None:
        return None
    return (family, bool(bold), bool(italic))


_QT_GUI_IMPORTS: tuple[Any, Any, Any, Any, Any] | None = None
_QT_GUI_IMPORT_FAILED = False


def _get_qt_gui_imports() -> tuple[Any, Any, Any, Any, Any] | None:
    global _QT_GUI_IMPORTS, _QT_GUI_IMPORT_FAILED
    if _QT_GUI_IMPORTS is not None:
        return _QT_GUI_IMPORTS
    if _QT_GUI_IMPORT_FAILED:
        return None
    try:
        from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF, QGuiApplication

        from atboffice.utils.font_registry import register_bundled_fonts

        _QT_GUI_IMPORTS = (
            QFont,
            QFontDatabase,
            QFontMetricsF,
            QGuiApplication,
            register_bundled_fonts,
        )
        return _QT_GUI_IMPORTS
    except Exception:
        _QT_GUI_IMPORT_FAILED = True
        return None


def _em_metrics(font_family: str, bold: bool = False, italic: bool = False) -> Any:
    """Unhinted QFontMetricsF at a 1000 px em of the measured family, or None.

    None when no GUI application exists. Advances divided by 1000 are em fractions,
    independent of screen DPI and hinting.
    """
    key = _em_cache_key(font_family, bold, italic)
    if key is None:
        return None
    cached = _em_cache.get(key)
    if cached is not None:
        return cached
    qt = _get_qt_gui_imports()
    if qt is None:
        return None
    QFont, QFontDatabase, QFontMetricsF, QGuiApplication, register_bundled_fonts = qt
    bundled = key[0]
    try:
        if QGuiApplication.instance() is None or not register_bundled_fonts():
            return None
        if bundled in _BUNDLED_METRICS.values() and not QFontDatabase.hasFamily(bundled):
            return None
        f = QFont(bundled)
        f.setPixelSize(_EM_PX)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        f.setBold(bool(bold))
        f.setItalic(bool(italic))
        fm = QFontMetricsF(f)
    except Exception:
        return None
    _em_cache[key] = fm
    return fm


def _fm_char_em(key: tuple[str, bool, bool], fm: Any, ch: str) -> float:
    """Return cached unhinted em width for ``ch`` keyed by ``(bundled, bold, italic)``."""
    adv_map = _em_char_cache.get(key)
    if adv_map is None:
        adv_map = {}
        _em_char_cache[key] = adv_map
    em = adv_map.get(ch)
    if em is None:
        em = fm.horizontalAdvance(ch) / _EM_PX
        adv_map[ch] = em
    return em


_NARROW_LATIN = frozenset("ijlI!|;:'.,")
_WIDE_LATIN = frozenset("mwMW@#%&")
_DIGITS = frozenset("0123456789")


def measure_char_width(
    ch: str, font_size: float, font_family: str, bold: bool = False, italic: bool = False
) -> float:
    """Character width in points: Qt font advances when available, else estimates."""
    if ch == "\t":
        # Tabs are handled by tab-stop calculation
        return 0.0
    if _is_ideograph_em(ord(ch[0])):
        return font_size
    fm = _em_metrics(font_family, bold, italic)
    if fm is None and is_cjk_char(ch):
        # Without Qt, CJK punctuation and fullwidth forms are estimated at 1.0 em
        return font_size
    if fm is not None:
        key = _em_cache_key(font_family, bold, italic) or (
            get_font_key(font_family),
            bool(bold),
            bool(italic),
        )
        return _fm_char_em(key, fm, ch) * font_size
    calibrated_em = get_calibrated_char_em(ch, font_family, bold=bold, italic=italic)
    if calibrated_em is not None:
        return font_size * calibrated_em
    if ch in (" ", "\u00a0"):
        return font_size * get_space_em(font_family)
    # Proportional Latin widths
    fkey = get_font_key(font_family)
    if "courier" in fkey or "console" in fkey:
        return font_size * 0.60
    # Standard variable-width Latin approximations
    if ch in _NARROW_LATIN:
        return font_size * 0.28
    if ch in _WIDE_LATIN:
        return font_size * 0.85
    if ch.isupper() or ch in _DIGITS:
        return font_size * 0.58
    return font_size * 0.50


def measure_text_width(
    text: str, font_size: float, font_family: str, bold: bool = False, italic: bool = False
) -> float:
    """Calculate the total layout width of a string in points."""
    if not text:
        return 0.0
    fm = _em_metrics(font_family, bold, italic)
    if fm is not None:
        key = _em_cache_key(font_family, bold, italic) or (
            get_font_key(font_family),
            bool(bold),
            bool(italic),
        )
        adv_map = _em_char_cache.get(key)
        if adv_map is None:
            adv_map = {}
            _em_char_cache[key] = adv_map
        total = 0.0
        for ch in text:
            code = ord(ch)
            if code >= 0x1100 and _is_ideograph_em(code):
                total += font_size
            elif ch != "\t":
                em = adv_map.get(ch)
                if em is None:
                    em = fm.horizontalAdvance(ch) / _EM_PX
                    adv_map[ch] = em
                total += em * font_size
        return total

    cal = get_calibrated_em_tables(font_family, bold=bold, italic=italic)
    fkey = get_font_key(font_family)
    is_mono = "courier" in fkey or "console" in fkey
    space_w = font_size * get_space_em(font_family)
    w_mono = font_size * 0.60
    w_narrow = font_size * 0.28
    w_wide = font_size * 0.85
    w_upper = font_size * 0.58
    w_default = font_size * 0.50
    total = 0.0
    if cal is not None:
        ascii_em, extra_em = cal
        for ch in text:
            code = ord(ch)
            if 0x20 <= code <= 0x7E:
                total += ascii_em[code - 0x20] * font_size
            elif code >= 0x1100 and is_cjk_char(ch):
                total += font_size
            elif ch != "\t":
                em = extra_em.get(ch)
                if em is not None:
                    total += em * font_size
                elif ch == "\u00a0":
                    total += space_w
                elif is_mono:
                    total += w_mono
                elif ch in _NARROW_LATIN:
                    total += w_narrow
                elif ch in _WIDE_LATIN:
                    total += w_wide
                elif ch.isupper() or ch in _DIGITS:
                    total += w_upper
                else:
                    total += w_default
        return total

    for ch in text:
        code = ord(ch)
        if code >= 0x1100 and is_cjk_char(ch):
            total += font_size
        elif ch == "\t":
            continue
        elif ch == " " or ch == "\u00a0":
            total += space_w
        elif is_mono:
            total += w_mono
        elif ch in _NARROW_LATIN:
            total += w_narrow
        elif ch in _WIDE_LATIN:
            total += w_wide
        elif ch.isupper() or ch in _DIGITS:
            total += w_upper
        else:
            total += w_default
    return total


def compute_font_metrics(
    font_size: float, font_family: str, bold: bool = False, italic: bool = False
) -> tuple[float, float]:
    """Calculate (ascent, descent) in points using calibrated font parameters."""
    return calibrated_font_metrics(font_size, font_family, bold=bold, italic=italic)


# ---------------------------------------------------------------------------
# Word Spacing Collapse & Line Grid Calculations
# ---------------------------------------------------------------------------


def collapse_paragraph_spacing(
    sp_after_prev: float,
    sp_before_curr: float,
    is_page_top: bool = False,
) -> float:
    """Strict Microsoft Word paragraph spacing collapse rule.

    1. Between adjacent paragraphs, spacing collapses to max(p1.sp.after, p2.sp.before).
    2. At the top of a page or column (or after a page break), space before is dropped to 0.
    """
    if is_page_top:
        return 0.0
    return max(float(sp_after_prev), float(sp_before_curr))


def compute_grid_line_height(
    pitch: float,
    mult: float,
    font_size: float,
    font_family: str,
) -> float:
    """Calculate the line height on an East Asian document line grid (e.g., 15.6pt, 18pt).

    Formula (matches Quire R.gridLine / Word for Mac / Windows):
      natural_line = font_size * line_factor(font)
      needed_pitches = ceil(natural_line / pitch - 0.02)
      effective_pitches = max(1.0, mult, needed_pitches)
      line_height = pitch * effective_pitches
    """
    factor = get_line_factor(font_family)
    natural_line = font_size * factor
    needed = math.ceil((natural_line / pitch) - 0.02)
    effective_pitches = max(1.0, float(mult), float(needed))
    return round(pitch * effective_pitches, 4)


# ---------------------------------------------------------------------------
# Portion Decomposition
# ---------------------------------------------------------------------------


def _norm_underline(r_pr: Any) -> str | None:
    """Return normalised underline style string or None when no underline."""
    u = getattr(r_pr, "u", None)
    if not u or u == "none":
        return None
    return u


def _underline_color(r_pr: Any) -> str | None:
    """The underline's own colour as ``#RRGGBB``, None when it is drawn in the text's."""
    color = r_pr.u_color
    return color if color and color != "auto" and _norm_underline(r_pr) else None


def decompose_paragraph_to_portions(
    p: Paragraph,
    doc: Document | None = None,
    table_context: dict[str, Any] | None = None,
    *,
    _p_pr: Any = None,
) -> list[Portion]:
    """Decompose a Paragraph into atomic portions (Text, Blank, Tab, Break, Graphic)."""
    portions: list[Portion] = []
    d = doc or Document()
    p_pr = _p_pr if _p_pr is not None else resolve_p_props_readonly(d, p, context=table_context)
    p_shd = getattr(p_pr, "shd", None)
    para_bg = (p_shd.effective_fill() if p_shd is not None else None) or (
        table_context.get("cell_bg") if table_context else None
    )
    char_offset = 0
    # Sequential fallback counter for footnote/endnote references whose note_id is "0"
    _fn_seq: list[int] = [0]

    # Numbering & Bullet Portion Synthesis
    # Markers are not document text: they occupy no model characters (length=0).
    num = getattr(p_pr, "num", None)
    if (
        num is not None
        and getattr(d, "numbering", None)
        and str(getattr(num, "id", "0")) not in ("0", "")
    ):
        if not getattr(p, "label", "") and not getattr(p, "_lists_checked", False):
            compute_lists(d)
            p._lists_checked = True

        definition = num_def(d, num.id)
        if definition and not getattr(p, "_list_suppressed", False):
            lvl_idx = num.lvl if num.lvl is not None else 0
            lvl = num_level_def(d, num.id, lvl_idx)
            pic_bullet = lvl.get("pic_bullet")
            # The number takes the paragraph mark's formatting with the level's rPr on top,
            # without underline or highlight (the original's render.js label run).
            lvl_r_pr = lvl.get("r_pr")
            label_r_pr = resolve_r_props_readonly(d, p, None, context=table_context)
            if getattr(p, "mark", None) is not None:
                label_r_pr = merge_r_props(label_r_pr, p.mark)
            if isinstance(lvl_r_pr, RunProperties):
                label_r_pr = merge_r_props(label_r_pr, lvl_r_pr)
            font_f = label_r_pr.font or "Times New Roman"
            if lvl.get("fmt") == "bullet" and any(
                k in font_f.lower() for k in ("symbol", "wingdings", "webdings")
            ):
                # The glyph is mapped to Unicode, so it is drawn in a text face
                font_f = "Arial"
            font_s = label_r_pr.sz or 10.0
            color = label_r_pr.color if label_r_pr.color not in (None, "auto") else "#000000"
            rev_color, label_u, label_strike = revisions.label_markup(d, p)
            if rev_color:
                color = rev_color
            label_bold = bool(label_r_pr.b)
            label_italic = bool(label_r_pr.i)

            # 1. Picture Bullet
            if pic_bullet and pic_bullet.get("image_part"):
                w_pt = float(pic_bullet.get("width", 11.25))
                h_pt = float(pic_bullet.get("height", 11.25))
                pic_item = PictureItem(
                    width=w_pt,
                    height=h_pt,
                    image_part=pic_bullet["image_part"],
                )
                portions.append(
                    Portion(
                        type=PortionType.GRAPHIC,
                        text="",
                        width=w_pt,
                        ascent=h_pt,
                        descent=0.0,
                        font_size=font_s,
                        font_family=font_f,
                        color=color,
                        counts_for_height=True,
                        char_offset=0,
                        length=0,
                        data=pic_item,
                    )
                )
            elif p.label:
                glyph = p.label
                w_glyph = measure_text_width(
                    glyph, font_s, font_f, bold=label_bold, italic=label_italic
                )
                b_ascent, b_descent = compute_font_metrics(
                    font_s, font_f, bold=label_bold, italic=label_italic
                )
                portions.append(
                    Portion(
                        type=PortionType.TEXT,
                        text=glyph,
                        width=w_glyph,
                        ascent=b_ascent,
                        descent=b_descent,
                        font_size=font_s,
                        font_family=font_f,
                        bold=label_bold,
                        italic=label_italic,
                        color=color,
                        underline="single" if label_u else None,
                        strikethrough=label_strike,
                        revised=bool(rev_color),
                        counts_for_height=True,
                        char_offset=0,
                        length=0,
                    )
                )

            # Suffix tab or space
            if pic_bullet or p.label:
                suff = lvl.get("suff", "tab")
                if suff == "tab":
                    portions.append(
                        Portion(
                            type=PortionType.TAB,
                            text="\t",
                            width=0.0,
                            ascent=0.0,
                            descent=0.0,
                            font_size=font_s,
                            font_family=font_f,
                            counts_for_height=False,
                            char_offset=0,
                            length=0,
                            data=LABEL_TAB,
                        )
                    )
                elif suff == "space":
                    sp_w = measure_text_width(" ", font_s, font_f)
                    b_ascent, b_descent = compute_font_metrics(font_s, font_f)
                    portions.append(
                        Portion(
                            type=PortionType.BLANK,
                            text=" ",
                            width=sp_w,
                            ascent=b_ascent,
                            descent=b_descent,
                            font_size=font_s,
                            font_family=font_f,
                            counts_for_height=False,
                            char_offset=0,
                            length=0,
                        )
                    )

    # (first portion index, baseline shift) per run, applied once all portions exist
    vert_spans: list[tuple[int, float]] = []
    append_portion = portions.append
    _new_obj = object.__new__
    _Portion = Portion
    _PT_TEXT = PortionType.TEXT
    _PT_BLANK = PortionType.BLANK
    _PT_BREAK = PortionType.BREAK
    # (first portion index, shown with revision markup) per run
    rev_spans: list[tuple[int, bool]] = []
    # (first portion index, item) per shown item
    item_starts: list[tuple[int, Any]] = []
    # (first portion, end, w:fitText attributes) per fitted run
    fit_spans: list[tuple[int, int, dict[str, str]]] = []
    marks = note_marks(d) if d.fn or d.en else NoteMarks()
    own_mark = None if getattr(p, "_is_tail", False) else marks.in_notes.get(p.id)
    for item in p.runs if own_mark is None else (own_mark, *p.runs):
        base_r_pr = resolve_r_props_readonly(d, p, item, context=table_context)
        r_pr = revisions.apply(d, item, base_r_pr)
        if r_pr is revisions.HIDE:
            # Hidden by the Display for Review mode: keep character offsets aligned
            char_offset += ilen(item) if item is not own_mark else 0
            continue
        if getattr(r_pr, "vanish", False):
            # Hidden text (w:rPr/w:vanish): omit from visible portions, keep offsets aligned
            char_offset += ilen(item) if item is not own_mark else 0
            continue
        font_sz = r_pr.sz
        font_family = r_pr.font
        if _uses_complex_script(r_pr, item):
            # Word draws right-to-left and complex-script text with w:cs / w:szCs
            font_family = r_pr.font_cs or font_family
            font_sz = r_pr.sz_cs or font_sz
        base_font_sz = font_sz
        vert = r_pr.vert
        pos_shift = float(getattr(r_pr, "position", 0.0) or 0.0)
        if vert in ("superscript", "subscript") and not isinstance(item, NoteRefItem):
            # Matches the original's CSS: 65% size, vertical-align super (+1/3) / sub (-1/5).
            font_sz = round(base_font_sz * VERT_SIZE_RATIO, 2)
            shift = (
                base_font_sz * (SUPERSCRIPT_RISE if vert == "superscript" else -SUBSCRIPT_DROP)
                + pos_shift
            )
            vert_spans.append((len(portions), shift))
        else:
            vert_spans.append((len(portions), pos_shift))
        rev_spans.append((len(portions), r_pr is not base_r_pr))
        item_starts.append((len(portions), item))

        if isinstance(item, TextItem):
            text = item.text or ""
            if not text:
                continue
            run_start = len(portions)

            # Hoist run-invariant attributes and font metrics outside character loops
            r_bold = bool(r_pr.b)
            r_italic = bool(r_pr.i)
            r_color = r_pr.color
            r_underline = _norm_underline(r_pr)
            r_strike = bool(r_pr.strike)
            r_dstrike = bool(r_pr.dstrike)
            r_caps = bool(r_pr.caps)
            r_small_caps = bool(r_pr.small_caps)
            r_highlight = r_pr.highlight
            r_rtl = bool(r_pr.rtl)
            r_is_upper = r_caps or r_small_caps

            eff_font_sz = round(font_sz * 0.8, 2) if r_small_caps else font_sz
            cjk_font_family = r_pr.font_ea or font_family
            cjk_tpl: dict[str, Any] | None = None
            latin_metrics: tuple[float, float] | None = None

            composed = (
                compose_two_lines(
                    text,
                    r_pr,
                    font_sz,
                    lambda t, s, f: measure_text_width(t, s, f, bold=r_bold, italic=r_italic),
                    lambda s, f: compute_font_metrics(s, f, bold=r_bold, italic=r_italic),
                )
                if in_two_lines(r_pr)
                else None
            )
            if composed is not None:
                append_portion(_composed_portion(composed, text, r_pr, font_sz, char_offset))
                portions[-1].length = len(text)
                char_offset += len(text)

            # Split text by newlines and spaces/words/CJK
            lines = text.split("\n") if composed is None else []
            for line_idx, line_str in enumerate(lines):
                if line_idx > 0:
                    # Explicit line break within text item
                    append_portion(
                        _Portion(
                            type=_PT_BREAK,
                            text="\n",
                            width=0.0,
                            ascent=0.0,
                            descent=0.0,
                            font_size=font_sz,
                            font_family=font_family,
                            counts_for_height=False,
                            char_offset=char_offset,
                            length=1,
                        )
                    )
                    char_offset += 1

                # Tokenize line_str into words, blanks, and CJK characters
                pos = 0
                line_len = len(line_str)
                while pos < line_len:
                    ch = line_str[pos]
                    if ch == " " or ch == "\u00a0":
                        # Accumulate consecutive blanks
                        start = pos
                        pos += 1
                        while pos < line_len and (
                            line_str[pos] == " " or line_str[pos] == "\u00a0"
                        ):
                            pos += 1
                        blanks = line_str[start:pos]
                        w = measure_text_width(
                            blanks, font_sz, font_family, bold=r_bold, italic=r_italic
                        )
                        # OpenOffice #i3952: blanks do not count for raising line height
                        append_portion(
                            _Portion(
                                _PT_BLANK,
                                blanks,
                                w,
                                0.0,
                                0.0,
                                font_sz,
                                font_family,
                                r_bold,
                                r_italic,
                                r_color,
                                r_underline,
                                r_highlight,
                                r_strike,
                                r_dstrike,
                                r_caps,
                                r_small_caps,
                                r_rtl,
                                False,
                                char_offset + start,
                                pos - start,
                            )
                        )
                    else:
                        code = ord(ch)
                        if code >= 0x1100 and is_cjk_char(ch):
                            # CJK characters can break individually
                            if cjk_tpl is None:
                                ascent, descent = compute_font_metrics(
                                    eff_font_sz,
                                    cjk_font_family,
                                    bold=r_bold,
                                    italic=r_italic,
                                )
                                cjk_tpl = {
                                    "type": _PT_TEXT,
                                    "text": "",
                                    "width": eff_font_sz,
                                    "ascent": ascent,
                                    "descent": descent,
                                    "font_size": eff_font_sz,
                                    "font_family": cjk_font_family,
                                    "bold": r_bold,
                                    "italic": r_italic,
                                    "color": r_color,
                                    "underline": r_underline,
                                    "highlight": r_highlight,
                                    "strikethrough": r_strike,
                                    "dstrike": r_dstrike,
                                    "caps": r_caps,
                                    "small_caps": r_small_caps,
                                    "rtl": r_rtl,
                                    "counts_for_height": True,
                                    "char_offset": 0,
                                    "length": 1,
                                    "data": None,
                                    "baseline_shift": 0.0,
                                    "letter_spacing": 0.0,
                                    "shading": None,
                                    "h_scale": 1.0,
                                    "ruby_text": "",
                                    "ruby_font_size": 0.0,
                                    "ruby_align": "distributeSpace",
                                    "ruby_raise_pt": None,
                                    "pieces": (),
                                    "text_fx": None,
                                    "underline_color": None,
                                }
                            p_obj = _new_obj(_Portion)
                            d_obj = cjk_tpl.copy()
                            d_obj["text"] = ch.upper() if r_is_upper else ch
                            d_obj["char_offset"] = char_offset + pos
                            p_obj.__dict__ = d_obj
                            append_portion(p_obj)
                            pos += 1
                        else:
                            # Latin / non-CJK word
                            start = pos
                            while pos < line_len:
                                c = line_str[pos]
                                if c == " " or c == "\u00a0" or c == "\t":
                                    break
                                c_code = ord(c)
                                if c_code >= 0x1100 and (
                                    0x2E80 <= c_code <= 0x9FFF
                                    or 0xFF00 <= c_code <= 0xFFEF
                                    or 0xAC00 <= c_code <= 0xD7AF
                                    or 0x1100 <= c_code <= 0x11FF
                                    or 0xF900 <= c_code <= 0xFAFF
                                    or 0xFE30 <= c_code <= 0xFE4F
                                ):
                                    break
                                pos += 1
                            if pos == start:
                                # A tab (or other separator) stored inside a text run: take it
                                # as one character so the scan always advances.
                                pos += 1
                            word = line_str[start:pos]
                            # Apply caps / small_caps: uppercase the display text only
                            display_word = word.upper() if r_is_upper else word
                            w = measure_text_width(
                                display_word,
                                eff_font_sz,
                                font_family,
                                bold=r_bold,
                                italic=r_italic,
                            )
                            if latin_metrics is None:
                                latin_metrics = compute_font_metrics(
                                    eff_font_sz, font_family, bold=r_bold, italic=r_italic
                                )
                            ascent, descent = latin_metrics
                            append_portion(
                                _Portion(
                                    _PT_TEXT,
                                    display_word,
                                    w,
                                    ascent,
                                    descent,
                                    eff_font_sz,
                                    font_family,
                                    r_bold,
                                    r_italic,
                                    r_color,
                                    r_underline,
                                    r_highlight,
                                    r_strike,
                                    r_dstrike,
                                    r_caps,
                                    r_small_caps,
                                    r_rtl,
                                    True,
                                    char_offset + start,
                                    pos - start,
                                )
                            )
                char_offset += line_len
            r_spacing = r_pr.spacing
            if r_spacing and composed is None:
                for po in portions[run_start:]:
                    if po.type is _PT_TEXT or po.type is _PT_BLANK:
                        po.letter_spacing = r_spacing
                        po.width += r_spacing * len(po.text)
            r_w_scale = getattr(r_pr, "w_scale", 100)
            if r_w_scale and r_w_scale != 100 and composed is None:
                h_scale = max(0.01, float(r_w_scale) / 100.0)
                for po in portions[run_start:]:
                    if po.type is _PT_TEXT or po.type is _PT_BLANK:
                        po.h_scale = h_scale
                        po.width *= h_scale
            if r_pr.fit_text and composed is None:
                fit_spans.append((run_start, len(portions), r_pr.fit_text))
            if r_pr.w14:
                run_fx = text_effects(r_pr.w14, getattr(d, "theme_colors", None))
                if r_pr is not base_r_pr:  # shown in the colour of its revision
                    run_fx = {k: v for k, v in run_fx.items() if k != "fill"}
                for po in portions[run_start:] if run_fx else ():
                    if po.type is _PT_TEXT:
                        po.text_fx = run_fx
            r_underline_color = _underline_color(r_pr)
            if r_underline_color:
                for po in portions[run_start:]:
                    po.underline_color = r_underline_color
            run_bdr = getattr(r_pr, "bdr", None)
            if run_bdr is not None and run_bdr.val not in ("none", "nil"):
                bdr_color = str(run_bdr.color or "auto")
                if len(bdr_color) == 6 and all(c in "0123456789abcdefABCDEF" for c in bdr_color):
                    bdr_color = f"#{bdr_color}"
                box = (run_bdr.val, float(run_bdr.sz or 0.5), bdr_color)
                for po in portions[run_start:]:
                    if po.type is _PT_TEXT or po.type is _PT_BLANK:
                        po.border = box
            run_bg = r_pr.shd.effective_fill() if r_pr.shd is not None else None
            # Automatic text colour turns white on a dark run or paragraph background.
            auto_white = r_pr.color in (None, "", "auto") and is_dark_color(run_bg or para_bg)
            if run_bg or auto_white:
                for po in portions[run_start:]:
                    if po.type is _PT_TEXT or po.type is _PT_BLANK:
                        if run_bg:
                            po.shading = run_bg
                        if auto_white:
                            po.color = "#FFFFFF"

        elif isinstance(item, RubyItem):
            portions.append(_ruby_portion(item, item, r_pr, font_sz, font_family, char_offset))
            char_offset += 1

        elif isinstance(item, EqItem) and (guide := item.as_ruby(r_pr, font_sz)) is not None:
            portions.append(_ruby_portion(guide, item, r_pr, font_sz, font_family, char_offset))
            char_offset += 1

        elif isinstance(item, EqItem):
            eq_bold, eq_italic = bool(r_pr.b), bool(r_pr.i)
            composed = compose_eq(
                item,
                r_pr,
                font_sz,
                lambda t, s, f, b=eq_bold, i=eq_italic: measure_text_width(  # type: ignore[misc]
                    t, s, f, bold=b, italic=i
                ),
                lambda s, f, b=eq_bold, i=eq_italic: compute_font_metrics(  # type: ignore[misc]
                    s, f, bold=b, italic=i
                ),
            )
            if composed is not None:
                portions.append(
                    _composed_portion(composed, item.shown(), r_pr, font_sz, char_offset)
                )
            char_offset += 1

        elif isinstance(item, FieldBeginItem) and _legacy_checkbox(item) is not None:
            # A legacy FORMCHECKBOX field has no result text: Word draws the box itself,
            # with form-field shading (#764). It takes no character position.
            checked, box_sz = _legacy_checkbox(item)  # type: ignore[misc]
            box_sz = box_sz or font_sz
            glyph = "\u2612" if checked else "\u2610"
            ascent, descent = compute_font_metrics(box_sz, font_family)
            portions.append(
                Portion(
                    type=PortionType.TEXT,
                    text=glyph,
                    width=measure_text_width(glyph, box_sz, font_family),
                    ascent=ascent,
                    descent=descent,
                    font_size=box_sz,
                    font_family=font_family,
                    counts_for_height=True,
                    char_offset=char_offset,
                    length=0,
                    shading=FORM_FIELD_SHADING,
                    data=item,
                )
            )

        elif isinstance(item, TabItem):
            # Tab portion: does not count for raising line height
            ptab_info = getattr(item, "ptab", None)
            portions.append(
                Portion(
                    type=PortionType.TAB,
                    text="\t",
                    width=0.0,  # Computed during layout based on tab stops
                    ascent=0.0,
                    descent=0.0,
                    font_size=font_sz,
                    font_family=font_family,
                    counts_for_height=False,
                    char_offset=char_offset,
                    length=1,
                    data={"ptab": ptab_info} if ptab_info else None,
                )
            )
            char_offset += 1

        elif isinstance(item, BreakItem):
            # Manual line or page break
            portions.append(
                Portion(
                    type=PortionType.BREAK,
                    text="\n",
                    width=0.0,
                    ascent=0.0,
                    descent=0.0,
                    font_size=font_sz,
                    font_family=font_family,
                    counts_for_height=False,
                    char_offset=char_offset,
                    length=1,
                    data=item.break_type,
                )
            )
            char_offset += 1

        elif isinstance(item, SymbolItem):
            char = getattr(item, "char", "") or ""
            sym_font = getattr(item, "font", "") or font_family
            is_sym_face = _is_symbol_font(sym_font)
            if char and (
                0xF000 <= ord(char[0]) <= 0xF0FF or (is_sym_face and ord(char[0]) <= 0xFF)
            ):
                # w:sym codes sit in the private-use area (or 0x20..0xFF) of the symbol font;
                # map to the Unicode equivalent in a text face so it never paints as a box.
                webdings = sym_font.lower().startswith("webdings")
                char = map_symbol_char(char, sym_font)
                sym_font = font_family if not _is_symbol_font(font_family) else "Times New Roman"
                if webdings:
                    from atboffice.utils.font_registry import can_draw_char

                if webdings and not can_draw_char(char, sym_font):
                    # No installed face has the pictograph: a bullet, not a missing-glyph box.
                    char = "•"
            elif is_sym_face:
                sym_font = font_family if not _is_symbol_font(font_family) else "Times New Roman"
            w = measure_char_width(char, font_sz, sym_font)
            ascent, descent = compute_font_metrics(font_sz, sym_font)
            portions.append(
                Portion(
                    type=PortionType.TEXT,
                    text=char,
                    width=w,
                    ascent=ascent,
                    descent=descent,
                    font_size=font_sz,
                    font_family=sym_font,
                    bold=bool(r_pr.b),
                    italic=bool(r_pr.i),
                    color=r_pr.color,
                    underline=_norm_underline(r_pr),
                    underline_color=_underline_color(r_pr),
                    strikethrough=bool(r_pr.strike),
                    dstrike=bool(r_pr.dstrike),
                    counts_for_height=True,
                    char_offset=char_offset,
                    length=len(char),
                    data=item,
                )
            )
            char_offset += len(char)

        elif isinstance(item, OfficeMathItem):
            from atboffice.modules.writer.layout.math_layout import layout_math_item

            layout_math_item(item, font_sz, font_family)
            portions.append(
                Portion(
                    type=PortionType.GRAPHIC,
                    text="",
                    width=item.width,
                    ascent=item.ascent,
                    descent=item.descent,
                    font_size=font_sz,
                    font_family=font_family,
                    counts_for_height=True,
                    char_offset=char_offset,
                    length=1,
                    data=item,
                )
            )
            char_offset += 1

        elif isinstance(item, PictureItem) or getattr(item, "t", "") in ("picture", "img"):
            float_pr = getattr(item, "float_pr", None)
            is_floating = float_pr is not None and getattr(float_pr, "wrap", None) not in (
                WrapMode.INLINE,
                "inline",
                None,
            )
            if is_floating:
                # Floating anchor: zero width in inline text stream
                portions.append(
                    Portion(
                        type=PortionType.GRAPHIC,
                        text="",
                        width=0.0,
                        ascent=0.0,
                        descent=0.0,
                        font_size=font_sz,
                        font_family=font_family,
                        counts_for_height=False,
                        char_offset=char_offset,
                        length=1,
                        data=item,
                    )
                )
                char_offset += 1
            elif getattr(item, "empty_container", False):
                # An empty <w:pict> (#753): kept in the text so it saves, but it takes
                # no room and draws nothing, as in Word.
                portions.append(
                    Portion(
                        type=PortionType.GRAPHIC,
                        text="",
                        width=0.0,
                        ascent=0.0,
                        descent=0.0,
                        font_size=font_sz,
                        font_family=font_family,
                        counts_for_height=False,
                        char_offset=char_offset,
                        length=1,
                        data=item,
                    )
                )
                char_offset += 1
            else:
                w = float(getattr(item, "width", 0.0) or getattr(item, "w", 0.0) or 72.0)
                h = float(getattr(item, "height", 0.0) or getattr(item, "h", 0.0) or 72.0)
                # A rotated inline object takes the room of its rotated bounds (#567).
                w, h = rotated_size(w, h, float(getattr(item, "rotation", 0.0) or 0.0))
                portions.append(
                    Portion(
                        type=PortionType.GRAPHIC,
                        text="",
                        width=w,
                        ascent=h,
                        descent=0.0,
                        font_size=font_sz,
                        font_family=font_family,
                        counts_for_height=True,
                        char_offset=char_offset,
                        length=1,
                        data=item,
                    )
                )
                char_offset += 1

        elif isinstance(item, NoteRefItem):
            # Determine display text for the footnote/endnote reference mark.
            # Priority: custom_mark > valid non-zero note_id > sequential counter
            if item.custom_mark:
                ref_str = item.custom_mark
            elif item.note_id and str(item.note_id) not in ("0", ""):
                ref_str = marks.text(item.kind, item.note_id)
            else:
                # Fallback: use a sequential counter tracked across this paragraph
                _fn_seq[0] += 1
                ref_str = marks.text(item.kind, _fn_seq[0])
            # The mark before the text of a note is as its run says: w:vertAlign may be unset.
            raised = item is not own_mark or vert == "superscript"
            fn_font_sz = (
                max(6.0, round(base_font_sz * VERT_SIZE_RATIO, 2)) if raised else base_font_sz
            )
            w = measure_text_width(
                ref_str, fn_font_sz, font_family, bold=bool(r_pr.b), italic=bool(r_pr.i)
            )
            ascent, descent = compute_font_metrics(
                fn_font_sz, font_family, bold=bool(r_pr.b), italic=bool(r_pr.i)
            )
            shift = round(font_sz * 0.35, 2) if raised else 0.0
            # One character of the paragraph however long the mark is, and none before a note.
            length = 0 if item is own_mark else 1
            portions.append(
                Portion(
                    type=PortionType.TEXT,
                    text=ref_str,
                    width=w,
                    ascent=ascent + shift,
                    descent=0.0 if raised else descent,
                    font_size=fn_font_sz,
                    font_family=font_family,
                    bold=bool(r_pr.b),
                    italic=bool(r_pr.i),
                    counts_for_height=True,
                    char_offset=char_offset,
                    length=length,
                    data=item,
                    baseline_shift=shift,
                )
            )
            char_offset += length

        else:
            # Inline graphic, shape, or custom object
            float_pr = getattr(item, "float_pr", None)
            is_floating = float_pr is not None and getattr(float_pr, "wrap", None) not in (
                WrapMode.INLINE,
                "inline",
                None,
            )
            if is_floating:
                # Floating anchor: zero width in inline text stream
                portions.append(
                    Portion(
                        type=PortionType.GRAPHIC,
                        text="",
                        width=0.0,
                        ascent=0.0,
                        descent=0.0,
                        font_size=font_sz,
                        font_family=font_family,
                        counts_for_height=False,
                        char_offset=char_offset,
                        length=1,
                        data=item,
                    )
                )
                char_offset += 1
            else:
                w = getattr(item, "w", 0.0) or getattr(item, "width", 0.0) or 0.0
                h = getattr(item, "h", 0.0) or getattr(item, "height", 0.0) or 0.0
                if w > 0.0 or h > 0.0:
                    portions.append(
                        Portion(
                            type=PortionType.GRAPHIC,
                            text="",
                            width=float(w),
                            ascent=float(h),
                            descent=0.0,
                            font_size=font_sz,
                            font_family=font_family,
                            counts_for_height=True,
                            char_offset=char_offset,
                            length=1,
                            data=item,
                        )
                    )
                    char_offset += 1
                elif item.t == "cr":  # takes a position but shows nothing (#959)
                    char_offset += ilen(item)

    if fit_spans:
        fit_text(portions, fit_spans)

    # Raise/lower super- and subscript runs inside the line their own size would give it
    for span_i, (start, shift) in enumerate(vert_spans):
        if not shift:
            continue
        end = vert_spans[span_i + 1][0] if span_i + 1 < len(vert_spans) else len(portions)
        for pt in portions[start:end]:
            if pt.type not in (PortionType.TEXT, PortionType.BLANK):
                continue
            pt.baseline_shift = shift
            if pt.counts_for_height:
                pt.ascent = max(0.0, pt.ascent + shift)
                pt.descent = max(0.0, pt.descent - shift)

    for span_i, (start, revised) in enumerate(rev_spans):
        if revised:
            end = rev_spans[span_i + 1][0] if span_i + 1 < len(rev_spans) else len(portions)
            for pt in portions[start:end]:
                pt.revised = True

    _mark_comment_ranges(portions, p, d, item_starts)
    _mark_merge_fields(portions, p, item_starts)
    _apply_east_asian_autospace(
        portions,
        latin=getattr(p_pr, "auto_space_de", None) is not False,
        digits=getattr(p_pr, "auto_space_dn", None) is not False,
    )

    # Empty paragraph or paragraph with no text: provide a Mark portion
    if not portions:
        mark_r_pr = getattr(p, "mark", None) or getattr(p, "r_pr", None)
        mark_sz = getattr(mark_r_pr, "sz", 12.0) if mark_r_pr else 12.0
        mark_font = (
            getattr(mark_r_pr, "font", "Times New Roman") if mark_r_pr else "Times New Roman"
        )
        ascent, descent = compute_font_metrics(mark_sz, mark_font)
        portions.append(
            Portion(
                type=PortionType.MARK,
                text="",
                width=0.0,
                ascent=ascent,
                descent=descent,
                font_size=mark_sz,
                font_family=mark_font,
                counts_for_height=True,
                char_offset=0,
                length=0,
            )
        )

    return portions


# ---------------------------------------------------------------------------
# Paragraph Layout Engine
# ---------------------------------------------------------------------------


def find_next_tab_stop(
    current_x: float,
    left_margin: float,
    tabs: list[Any],
    default_tab_pitch: float = 36.0,
) -> tuple[float, Any]:
    """Find the next tab stop position in points and the tab stop object if any."""
    rel_x = current_x - left_margin
    tabs = [tab for tab in tabs if getattr(tab, "align", None) != "clear"]
    # Check explicit paragraph tab stops
    positions = [getattr(tab, "pos", None) for tab in tabs]
    for tab, pos in zip(tabs, positions, strict=True):
        if pos is not None and pos > rel_x + 0.1:
            return left_margin + pos, tab

    # Fall back to default regular tab stops (e.g. 0.5 in = 36 pt), which Word only sets
    # after the last custom stop
    pitch = default_tab_pitch if default_tab_pitch > 0 else 36.0
    last_custom = max((p for p in positions if p is not None), default=0.0)
    next_tab = (math.floor(max(rel_x, last_custom) / pitch) + 1.0) * pitch
    while next_tab <= rel_x + 0.1:
        next_tab += pitch
    return left_margin + next_tab, None


def default_tab_pitch(doc: Any) -> float:
    """w:defaultTabStop in points (36pt when the document sets none)."""
    settings = getattr(doc, "settings", None) or {}
    raw = settings.get("defaultTabStop") if isinstance(settings, dict) else None
    try:
        pitch = float(raw) / 20.0 if raw not in (None, True) else 36.0
    except (TypeError, ValueError):
        pitch = 36.0
    return pitch if pitch > 0 else 36.0


def compute_next_tab_stop(
    current_x: float,
    left_margin: float,
    tabs: list[Any],
    default_tab_pitch: float = 36.0,
) -> float:
    """Find the next tab stop position in points."""
    pos, _ = find_next_tab_stop(current_x, left_margin, tabs, default_tab_pitch)
    return pos


def _text_metrics(
    portions: list[Portion], fallback_ascent: float, fallback_descent: float
) -> tuple[float, float]:
    """Largest ascent / descent of a line's text, ignoring inline objects."""
    asc = desc = 0.0
    found = False
    for po in portions:
        if po.counts_for_height and po.type is not PortionType.GRAPHIC:
            asc = max(asc, po.ascent)
            desc = max(desc, po.descent)
            found = True
    return (asc, desc) if found else (fallback_ascent, fallback_descent)


def layout_paragraph(
    p: Paragraph,
    container_width: float,
    section_props: SectionProperties | None = None,
    doc: Document | None = None,
    prev_paragraph: Paragraph | None = None,
    is_page_top: bool = False,
    float_boxes: list[FloatBox] | None = None,
    y_offset: float = 0.0,
    col_left: float = 0.0,
    start_char_offset: int = 0,
    table_context: dict[str, Any] | None = None,
    *,
    _p_pr: Any = None,
) -> ParagraphLayout:
    """Layout a paragraph into lines with OpenOffice portions and Word typography rules."""
    d = doc or Document()
    p_pr = _p_pr if _p_pr is not None else resolve_p_props_readonly(d, p, context=table_context)
    sect = section_props or SectionProperties()
    portions = decompose_paragraph_to_portions(p, d, table_context=table_context, _p_pr=p_pr)
    math_only = _math_only_paragraph(portions)
    if start_char_offset > 0:
        # Rebuild from source metrics when a continuation enters a different-width
        # column. Already justified portions carry expanded spaces and cannot be reused.
        portions = [pt for pt in portions if pt.char_offset + pt.length > start_char_offset]
        if portions and portions[0].char_offset < start_char_offset:
            first = portions[0]
            consumed = start_char_offset - first.char_offset
            first.text = first.text[consumed:]
            first.length -= consumed
            first.char_offset = start_char_offset
            first.width = measure_text_width(
                first.text,
                first.font_size,
                first.font_family,
                bold=first.bold,
                italic=first.italic,
            ) + first.letter_spacing * len(first.text)

    # Tab stops: the document's default pitch and the list level's own number tab
    tab_pitch = default_tab_pitch(d)
    label_tab_pos: float | None = None
    lvl_jc = "left"
    in_list = False
    num = getattr(p_pr, "num", None)
    if (
        num is not None
        and getattr(d, "numbering", None)
        and str(getattr(num, "id", "0")) not in ("0", "")
    ):
        lvl_def = num_level_def(d, num.id, num.lvl if num.lvl is not None else 0)
        in_list = bool(lvl_def)
        if isinstance(lvl_def, dict):
            if lvl_def.get("tab_pos") is not None:
                label_tab_pos = float(lvl_def["tab_pos"])
            lvl_jc = str(lvl_def.get("jc") or "left").lower()

    # Indentations (resolve_p_props already layers the numbering level's indents)
    ind_left = p_pr.ind.left
    ind_right = p_pr.ind.right
    ind_first = p_pr.ind.first_line

    if start_char_offset > 0:
        ind_first = 0.0
    elif (
        lvl_jc in ("right", "center")
        and portions
        and portions[0].char_offset == 0
        and portions[0].length == 0
        and portions[0].counts_for_height
        and portions[0].width > 0.0
    ):
        # Right/center-aligned list labels hang left of the number position (Word / render.js)
        lbl_w = portions[0].width
        ind_first -= lbl_w if lvl_jc == "right" else (lbl_w / 2.0)

    # The indents of a right-to-left list count from the right margin, where its numbers are
    # (#1202). Tab stops keep counting from the side the line starts on.
    from_right = bool(getattr(p_pr, "bidi", False)) and in_list

    first_line_available = max(10.0, container_width - ind_left - ind_right - ind_first)
    subsequent_line_available = max(10.0, container_width - ind_left - ind_right)
    fit_rules(portions, first_line_available, subsequent_line_available)

    lines: list[LayoutLine] = []
    current_portions: list[Portion] = []
    current_width = 0.0
    line_idx = 0
    cur_line_top = 0.0
    tab_overhang_limit = 0.0
    # Free horizontal spans of the current row beside floats, and the one being filled.
    row_seg_index = 0
    row_seg_count = 0
    row_height = 0.0

    # Paragraph mark metrics for empty lines & picture minimum heights
    mark_r_pr = resolve_r_props_readonly(d, p, None, context=table_context)
    if getattr(p, "mark", None) is not None:
        mark_r_pr = merge_r_props(mark_r_pr, p.mark)
    mark_sz = getattr(mark_r_pr, "sz", 12.0) or 12.0
    mark_font = getattr(mark_r_pr, "font", "Times New Roman") or "Times New Roman"
    mark_ascent, mark_descent = compute_font_metrics(mark_sz, mark_font)
    mark_line_factor = get_line_factor(mark_font)
    mark_natural_height = mark_sz * mark_line_factor
    has_floats = bool(float_boxes)
    is_bidi_p = bool(getattr(p_pr, "bidi", False))
    p_jc = p_pr.jc
    sp = p_pr.sp
    line_rule = sp.line_rule
    line_mult = sp.line
    doc_grid_active = (
        p_pr.snap_to_grid is not False
        and sect.doc_grid.type in ("lines", "linesAndChars", "snapToChars")
        and sect.doc_grid.line_pitch > 0
    )
    doc_grid_pitch = sect.doc_grid.line_pitch
    # Line height used to test lines against floats before they are packed: the tallest
    # text of the paragraph, so no line's real extent reaches into an obstacle (#515).
    est_line_h = mark_natural_height or 14.0
    line_inset = 0.0  # leading above and below the text of such a line
    if has_floats:
        for po in portions:
            if po.counts_for_height and po.type is PortionType.TEXT:
                est_line_h = max(
                    est_line_h,
                    po.font_size * get_line_factor(po.font_family),
                    po.ascent + po.descent,
                )
        est_text_h = est_line_h
        if line_rule == "exact":
            est_line_h = line_mult
        elif line_rule == "atLeast":
            est_line_h = max(est_line_h, line_mult)
        else:
            est_line_h *= line_mult
            if doc_grid_active and doc_grid_pitch > 0:  # lines snap up to the grid pitch
                est_line_h = doc_grid_pitch * max(1, math.ceil(est_line_h / doc_grid_pitch - 0.02))
        line_inset = max(0.0, (est_line_h - est_text_h) / 2.0)

    def get_line_constraints() -> tuple[float, float]:
        nonlocal cur_line_top, row_seg_count, row_seg_index
        base_avail = first_line_available if line_idx == 0 else subsequent_line_available
        base_indent = ind_left + (ind_first if line_idx == 0 else 0.0)
        end_indent = ind_right
        if from_right:
            base_indent, end_indent = end_indent, base_indent

        if not has_floats:
            return base_avail, base_indent

        est_h = est_line_h
        # Each turn passes below at least one more object.
        for _ in range(len(float_boxes or ()) + 10):
            line_abs_y = y_offset + cur_line_top
            segs = calculate_line_segments(
                col_left=col_left,
                col_right=col_left + container_width,
                y=line_abs_y,
                line_height=est_h,
                float_boxes=float_boxes,
                text_inset=line_inset,
            )
            if not segs:
                # No usable span beside the obstacle(s): continue below them, never on top.
                overlapping_bottoms = [
                    (fb.wrap_rect()[3] + fb.dist.bottom) - y_offset
                    for fb in float_boxes
                    if fb.wrap_mode not in (WrapMode.BEHIND, WrapMode.IN_FRONT, WrapMode.INLINE)
                    and (
                        line_abs_y + est_h > fb.wrap_rect()[1] - fb.dist.top
                        and line_abs_y < fb.wrap_rect()[3] + fb.dist.bottom
                    )
                ]
                row_seg_index = row_seg_count = 0
                if overlapping_bottoms:
                    cur_line_top = max(cur_line_top + 0.01, max(overlapping_bottoms))
                else:
                    cur_line_top += est_h
            else:
                # Text flows into every free span of the row, left to right (WrapSide.BOTH);
                # side / largest restrictions are already applied by the segment calculation.
                segs = sorted(segs)
                row_seg_count = len(segs)
                seg_l, seg_r = segs[min(row_seg_index, row_seg_count - 1)]
                if seg_l <= col_left + 0.01:
                    line_left = col_left + base_indent
                else:
                    # The indent counts from the paragraph's own edge, not from the object.
                    line_left = max(seg_l, col_left + base_indent)
                line_right = min(seg_r, col_left + container_width - end_indent)
                avail_w = max(10.0, line_right - line_left)
                indent_l = max(0.0, line_left - col_left)
                return avail_w, indent_l

        return base_avail, base_indent

    def target_available_width() -> float:
        if not has_floats:
            return first_line_available if line_idx == 0 else subsequent_line_available
        w, _ = get_line_constraints()
        return w

    def skip_narrow_spans(needed: float) -> float:
        """Move on to the first free span beside the floats that takes ``needed`` points.

        Word never breaks a word to fit a gap beside an object, nor runs it over the
        object: it tries the row's next gap, then lower rows (#835). Returns the width
        found; a word wider than the whole line stays where it is, to be broken.
        """
        nonlocal cur_line_top, row_seg_index, row_seg_count, row_height
        avail = target_available_width()
        open_w = first_line_available if line_idx == 0 else subsequent_line_available
        if needed > open_w:
            return avail
        # Lines keep to the document grid; without one a small step finds the closest fit.
        step = est_line_h if doc_grid_active else max(1.0, est_line_h / 4.0)
        for _ in range(200):
            if needed <= avail:
                break
            if row_seg_index + 1 < row_seg_count:
                row_seg_index += 1
            else:
                cur_line_top += row_height if row_height > 0.0 else step
                row_seg_index = row_seg_count = 0
                row_height = 0.0
            avail = target_available_width()
        return avail

    def _word_width_at(start: int) -> float:
        """Width of the unbreakable word starting at portion ``start``, across run changes."""
        total = 0.0
        for po in portions[start:]:
            if po.type is not PortionType.TEXT or not po.text:
                break
            if total > 0.0 and is_cjk_char(po.text[0]):
                break
            total += po.width
            if is_cjk_char(po.text[-1]):
                break
        return total

    def target_indent_left() -> float:
        if not has_floats or from_right:
            return ind_left + (ind_first if line_idx == 0 else 0.0)
        _, ind = get_line_constraints()
        return ind

    squeezed_by = 0.0

    def finalize_line(is_last: bool, is_hard: bool) -> LayoutLine:
        nonlocal line_idx, cur_line_top, tab_overhang_limit, squeezed_by
        nonlocal row_seg_index, row_seg_count, row_height
        tab_overhang_limit = 0.0
        if not has_floats:
            avail_w = first_line_available if line_idx == 0 else subsequent_line_available
            indent_l = ind_right if from_right else target_indent_left()
        else:
            avail_w, indent_l = get_line_constraints()

        # Trim trailing blank portions from line width calculation
        trim_end = len(current_portions)
        while trim_end > 0 and current_portions[trim_end - 1].type is PortionType.BLANK:
            trim_end -= 1
        trimmed_portions = (
            current_portions if trim_end == len(current_portions) else current_portions[:trim_end]
        )

        # Single-pass width, ascent, descent, max_sz, dominant font, and blank collection
        actual_content_width = 0.0
        ascent = 0.0
        descent = 0.0
        max_sz = 0.0
        has_counting = False
        has_only_pictures = True
        first_counting: Portion | None = None
        blank_portions: list[Portion] | None = (
            [] if (p_jc in ("both", "distribute") and not is_last and trimmed_portions) else None
        )

        for pt_i in trimmed_portions:
            actual_content_width += pt_i.width
            if blank_portions is not None and pt_i.type is PortionType.BLANK:
                blank_portions.append(pt_i)
            if pt_i.counts_for_height:
                if not has_counting:
                    has_counting = True
                    first_counting = pt_i
                    ascent = pt_i.ascent
                    descent = pt_i.descent
                    max_sz = pt_i.font_size
                else:
                    if pt_i.ascent > ascent:
                        ascent = pt_i.ascent
                    if pt_i.descent > descent:
                        descent = pt_i.descent
                    if pt_i.font_size > max_sz:
                        max_sz = pt_i.font_size
                if pt_i.type is not PortionType.GRAPHIC:
                    has_only_pictures = False

        # Handle Justification (jc == 'both') and Horizontal Alignment (center / right)
        line_jc = _display_math_jc(trimmed_portions, math_only) or p_jc
        line_jc = rule_alignment(trimmed_portions) or line_jc
        slack = avail_w - actual_content_width
        if slack < 0.0:
            slack = 0.0
        extra_per_blank = 0.0
        extra_per_cjk_gap = 0.0
        resolved_jc = "left"
        if (
            line_jc == "distribute"
            and squeezed_by <= 0.0
            and distribute_line(trimmed_portions, slack)
        ):
            resolved_jc = "distribute"
            actual_content_width = avail_w
        elif line_jc in ("both", "distribute") and not is_last and trimmed_portions:
            resolved_jc = "both"
            has_tab = any(p.type is PortionType.TAB for p in trimmed_portions)
            has_cjk = any(_is_cjk_portion(p) for p in trimmed_portions)
            if has_cjk and not has_tab and slack > 0.0:
                cjk_gaps = sum(
                    1
                    for i in range(len(trimmed_portions) - 1)
                    if trimmed_portions[i].type is PortionType.TEXT
                    and trimmed_portions[i + 1].type is PortionType.TEXT
                    and (
                        _is_cjk_portion(trimmed_portions[i])
                        or _is_cjk_portion(trimmed_portions[i + 1])
                    )
                )
                n_slots = (len(blank_portions) if blank_portions else 0) + cjk_gaps
                if n_slots > 0:
                    per_slot = slack / float(n_slots)
                    if blank_portions:
                        for pt_b in blank_portions:
                            pt_b.width += per_slot
                        extra_per_blank = per_slot
                    if cjk_gaps > 0:
                        extra_per_cjk_gap = per_slot
                    actual_content_width = avail_w
            elif blank_portions:
                extra_per_blank = slack / float(len(blank_portions))
                for pt_b in blank_portions:
                    pt_b.width += extra_per_blank
                actual_content_width = avail_w
                if squeezed_by > 0.0 and slack <= 0.0:
                    # Spaces were narrowed to fit the last word: mark the line as
                    # justified so it is drawn to the margin, not at natural widths.
                    extra_per_blank = -squeezed_by / float(len(blank_portions))
            if is_bidi_p and slack > 0.0 and not extra_per_blank and not extra_per_cjk_gap:
                # Nothing to spread: the line stays on the side it starts on (#1202).
                resolved_jc = "right"
                indent_l += slack
        elif line_jc == "center":
            resolved_jc = "center"
            indent_l += slack / 2.0
        elif line_jc == "right" or (line_jc in ("both", "distribute") and is_last and is_bidi_p):
            resolved_jc = "right"
            indent_l += slack

        squeezed_by = 0.0

        # Line height & baseline calculations
        if not has_counting:
            # Empty paragraph or only blanks/tabs -> OpenOffice EmptyHeight
            ascent = mark_ascent
            descent = mark_descent
            has_only_pictures = False

        # Baseline & line height by line rule
        clip_graphics = False
        if line_rule == "exact":
            height = line_mult
            if ascent + descent > height + 0.01 and any(
                p_i.type is PortionType.GRAPHIC and p_i.counts_for_height
                for p_i in trimmed_portions
            ):
                # Word keeps the text baseline where the text alone would put it and cuts
                # off whatever of a taller inline object reaches above the line (#567).
                t_asc, t_desc = _text_metrics(trimmed_portions, mark_ascent, mark_descent)
                if t_asc + t_desc > height:
                    baseline = height * t_asc / max(t_asc + t_desc, 0.01)
                else:
                    baseline = t_asc + (height - (t_asc + t_desc)) / 2.0
                clip_graphics = True
            else:
                half_leading = max(0.0, (height - (ascent + descent)) / 2.0)
                baseline = ascent + half_leading
        elif line_rule == "atLeast":
            natural = ascent + descent
            if has_only_pictures:
                natural = max(natural, mark_natural_height)
            height = max(line_mult, natural)
            half_leading = max(0.0, (height - (ascent + descent)) / 2.0)
            baseline = ascent + half_leading
        else:
            # Auto line spacing
            if doc_grid_active:
                # East Asian line grid snapping
                dominant_font = first_counting.font_family if first_counting else mark_font
                eff_max_sz = max_sz if has_counting else mark_sz
                pitch = doc_grid_pitch
                height = compute_grid_line_height(pitch, line_mult, eff_max_sz, dominant_font)
                natural_content = ascent + descent
                if natural_content > height:
                    grid_steps = max(1, int(math.ceil(natural_content / pitch - 0.02)))
                    height = max(height, grid_steps * pitch)
                natural_line = eff_max_sz * get_line_factor(dominant_font)
                top_padding = max(0.0, (height - natural_line) / 2.0)
                # The padding centres the text height; under a picture taller than the text
                # it would push the baseline out of the line, into the next one (#832).
                baseline = max(ascent, min(top_padding + ascent, height - descent))
            else:
                dominant_font = first_counting.font_family if first_counting else mark_font
                dominant_sz = first_counting.font_size if first_counting else mark_sz
                factor = get_line_factor(dominant_font)
                natural_font_line = dominant_sz * factor
                content_h = ascent + descent
                single_h = max(content_h, natural_font_line)
                natural = single_h * line_mult
                if has_only_pictures:
                    natural = max(natural, mark_natural_height)
                height = natural
                half_leading = max(0.0, (height - (ascent + descent)) / 2.0)
                baseline = (
                    height if (has_only_pictures and height > ascent) else (ascent + half_leading)
                )

        line = LayoutLine(
            portions=current_portions,
            width=actual_content_width,
            height=round(height, 4),
            ascent=ascent,
            descent=descent,
            baseline=round(baseline, 4),
            top=round(cur_line_top, 4),
            bottom=round(cur_line_top + height, 4),
            is_last_line=is_last,
            is_hard_break=is_hard,
            indent_left=indent_l,
            indent_right=target_indent_left() if from_right else ind_right,
            extra_space_per_blank=extra_per_blank,
            extra_space_per_cjk_gap=extra_per_cjk_gap,
            is_rtl=is_bidi_p,
            jc=resolved_jc,
            clip_graphics=clip_graphics,
        )
        line_idx += 1
        if has_floats and row_seg_index + 1 < row_seg_count:
            # Another free span remains on this row: the next line starts there, same top.
            row_seg_index += 1
            row_height = max(row_height, height)
        else:
            cur_line_top += max(row_height, height)
            row_seg_index = row_seg_count = 0
            row_height = 0.0
        return line

    # Word wrap & portion packing loop
    tab_at_edge = False  # the last tab went to a left stop at the right margin or beyond it
    idx = 0
    num_portions = len(portions)
    cur_avail_w = first_line_available if not has_floats else 0.0

    def _seg_width_after_tab(tab_idx: int, *, up_to_decimal: bool = False) -> float:
        """Measure width of portions after ``tab_idx`` up to next TAB/BREAK (or decimal '.')."""
        seg_w = 0.0
        for look_idx in range(tab_idx + 1, num_portions):
            look_pt = portions[look_idx]
            if look_pt.type in (PortionType.TAB, PortionType.BREAK):
                break
            if up_to_decimal and look_pt.type is PortionType.TEXT and "." in look_pt.text:
                dot_pos = look_pt.text.find(".")
                prefix = look_pt.text[:dot_pos]
                if prefix:
                    h_sc = float(getattr(look_pt, "h_scale", 1.0) or 1.0)
                    pw = (
                        measure_text_width(
                            prefix,
                            look_pt.font_size,
                            look_pt.font_family,
                            bold=look_pt.bold,
                            italic=look_pt.italic,
                        )
                        * h_sc
                    )
                    seg_w += pw + float(getattr(look_pt, "letter_spacing", 0.0) or 0.0) * len(
                        prefix
                    )
                break
            seg_w += look_pt.width
        return seg_w

    def _absorb_following_forbidden_starts() -> None:
        nonlocal idx, current_width
        while (
            idx < num_portions
            and portions[idx].type is PortionType.TEXT
            and portions[idx].text
            and portions[idx].text[0] in FORBIDDEN_LINE_STARTS
        ):
            current_portions.append(portions[idx])
            current_width += portions[idx].width
            idx += 1

    def _break_equation(room: float) -> bool:
        """End the line within portion ``idx``, an equation wider than a whole line (#1387)."""
        nonlocal current_portions, current_width, cur_avail_w, tab_overhang_limit
        whole_line = subsequent_line_available
        if not current_portions and line_idx == 0:
            whole_line = first_line_available
        math_pt = portions[idx]
        if not _is_math_portion(math_pt) or math_pt.data.display or math_pt.width <= whole_line:
            return False
        from atboffice.modules.writer.layout.math_wrap import split_math

        parts = split_math(math_pt, room, anywhere=not current_portions)
        if parts is None:
            return False
        current_portions.append(parts[0])
        lines.append(finalize_line(is_last=False, is_hard=False))
        current_portions = []
        current_width = 0.0
        cur_avail_w = subsequent_line_available
        tab_overhang_limit = 0.0
        portions[idx] = parts[1]
        return True

    while idx < num_portions:
        pt = portions[idx]
        pt_type = pt.type

        if pt_type is PortionType.BREAK:
            # Explicit break ends line immediately
            lines.append(finalize_line(is_last=False, is_hard=True))
            current_portions = []
            current_width = 0.0
            cur_avail_w = subsequent_line_available
            tab_overhang_limit = 0.0
            idx += 1
            continue

        if pt_type is PortionType.TAB:
            # Tab advance. Stops are measured from the column's left edge (Word / the
            # original's render.js): custom stops, the hanging indent, then default stops.
            line_indent_l = target_indent_left()
            cur_x = line_indent_l + current_width
            is_label_tab = pt.data == LABEL_TAB
            ptab_info = pt.data.get("ptab") if isinstance(pt.data, dict) else None
            if ptab_info:
                from atboffice.modules.writer.models.properties import TabStop

                p_al = str(ptab_info.get("alignment") or "left").lower()
                p_rel = str(ptab_info.get("relativeTo") or "margin").lower()
                p_ldr = str(ptab_info.get("leader") or "none")
                rel_l = ind_left if p_rel == "indent" else 0.0
                rel_r = (container_width - ind_right) if p_rel == "indent" else container_width
                if p_al == "center":
                    next_x = (rel_l + rel_r) / 2.0
                elif p_al == "right":
                    next_x = rel_r
                else:
                    next_x = rel_l
                tab_obj = TabStop(pos=next_x, align=p_al, leader=p_ldr)
            else:
                stop: tuple[float, Any] | None = None
                if is_label_tab and label_tab_pos is not None and label_tab_pos > cur_x + 0.1:
                    stop = (label_tab_pos, None)
                if stop is None:
                    stop = next(
                        (
                            (t.pos, t)
                            for t in p_pr.tabs
                            if getattr(t, "pos", None) is not None
                            and t.pos > cur_x + 0.1
                            and getattr(t, "align", None) != "clear"
                        ),
                        None,
                    )
                if (
                    line_idx == 0
                    and ind_first < 0.0
                    and cur_x + 0.1 < ind_left
                    and (stop is None or ind_left < stop[0])
                ):
                    stop = (ind_left, None)
                if stop is None:
                    stop = find_next_tab_stop(cur_x, 0.0, p_pr.tabs, tab_pitch)
                next_x, tab_obj = stop
                if is_label_tab and next_x - cur_x < 1.0:
                    # The tab after a list number never collapses below a space
                    next_x = cur_x + max(tab_pitch - (cur_x % tab_pitch), 4.0)
            pt.data = tab_obj
            align = str(getattr(tab_obj, "align", "left") if tab_obj else "left").lower()
            if align == "right":
                rem_w = _seg_width_after_tab(idx, up_to_decimal=False)
                pt.width = max(0.0, next_x - cur_x - rem_w)
            elif align == "center":
                rem_w = _seg_width_after_tab(idx, up_to_decimal=False)
                pt.width = max(0.0, next_x - cur_x - (rem_w / 2.0))
            elif align == "decimal":
                dec_w = _seg_width_after_tab(idx, up_to_decimal=True)
                pt.width = max(0.0, next_x - cur_x - dec_w)
            else:
                pt.width = max(0.0, next_x - cur_x)

            right_limit = container_width - ind_right
            after_tab = bool(current_portions) and current_portions[-1].type is PortionType.TAB
            to_left = not ptab_info and align in ("left", "start")
            if after_tab and tab_at_edge and to_left and cur_x >= right_limit - 0.5:
                # More tabs after one that filled the line stay there without a width. On a
                # line of their own each would fill it again with its leader (#1176).
                pt.width = 0.0
            else:
                tab_at_edge = to_left and tab_obj is not None and next_x >= right_limit - 0.5
                if (
                    tab_at_edge
                    and next_x > right_limit
                    and idx + 1 < num_portions
                    and portions[idx + 1].type is PortionType.TAB
                ):
                    pt.width = max(0.0, right_limit - cur_x)

            # Right/center/decimal stops set at or beyond the right indent (e.g. TOC page
            # numbers) allow the tabbed segment to overhang to the stop without wrapping.
            if align in ("right", "center", "decimal") and next_x >= right_limit - 0.5:
                full_seg_w = _seg_width_after_tab(idx, up_to_decimal=False)
                end_x = cur_x + pt.width + full_seg_w
                if end_x <= max(next_x, right_limit) + full_seg_w + 0.5:
                    tab_overhang_limit = max(tab_overhang_limit, end_x - line_indent_l + 0.5)
            else:
                tab_overhang_limit = 0.0

        avail_w = max(
            target_available_width() if has_floats else cur_avail_w,
            tab_overhang_limit,
        )

        if current_portions and _break_equation(avail_w - current_width):
            continue

        # Check if adding pt overflows the line. A tab to a stop right at the margin ends
        # there, though the sum of the widths may come out a hair more (#1176).
        slack = 0.01 if pt_type is PortionType.TAB else 0.0
        if current_portions and (current_width + pt.width > avail_w + slack):
            # Kinsoku Shori: check if pt starts with forbidden character
            if pt.text and pt.text[0] in FORBIDDEN_LINE_STARTS:
                # Keep on current line with preceding portion to avoid forbidden line start
                _absorb_following_forbidden_starts()
                lines.append(finalize_line(is_last=False, is_hard=False))
                current_portions = []
                current_width = 0.0
                cur_avail_w = subsequent_line_available
                tab_overhang_limit = 0.0
                continue

            # Check for up to 20% justification micro-compression
            if p_jc in ("both", "distribute"):
                blank_portions = [
                    p_item for p_item in current_portions if p_item.type is PortionType.BLANK
                ]
                if blank_portions:
                    overflow = (current_width + pt.width) - avail_w
                    total_space_width = sum(b.width for b in blank_portions)
                    max_compression = total_space_width * 0.20
                    if 0.0 < overflow <= max_compression:
                        # Compress spaces and fit onto current line
                        compress_ratio = 1.0 - (overflow / total_space_width)
                        for b in blank_portions:
                            b.width *= compress_ratio
                        squeezed_by = overflow
                        current_portions.append(pt)
                        current_width = avail_w
                        idx += 1
                        _absorb_following_forbidden_starts()
                        # The spaces after the squeezed-in word hang on this line, as at
                        # any other wrap, so the next line starts at the margin.
                        while idx < num_portions and portions[idx].type is PortionType.BLANK:
                            current_portions.append(portions[idx])
                            idx += 1
                        lines.append(finalize_line(is_last=False, is_hard=False))
                        current_portions = []
                        current_width = 0.0
                        cur_avail_w = subsequent_line_available
                        continue

            # Trailing whitespace over margin per Word rules
            if pt_type is PortionType.BLANK:
                all_remaining_blank = all(
                    rem_pt.type is PortionType.BLANK
                    for rem_pt in portions[idx:]
                    if rem_pt.type is not PortionType.BREAK
                )
                if all_remaining_blank:
                    # Retain trailing blanks hanging over margin without forcing line wrap
                    current_portions.append(pt)
                    current_width += pt.width
                    idx += 1
                    continue
                else:
                    # The whole run of spaces before the wrapped word hangs on the current
                    # line over the margin (Word); none of it starts the next line.
                    while idx < num_portions and portions[idx].type is PortionType.BLANK:
                        current_portions.append(portions[idx])
                        idx += 1
                    _absorb_following_forbidden_starts()
                    lines.append(finalize_line(is_last=False, is_hard=False))
                    current_portions = []
                    current_width = 0.0
                    cur_avail_w = subsequent_line_available
                    continue

            # Keep contiguous non-CJK word portions atomic across run style changes
            roll_back = 0
            if pt_type is PortionType.TEXT and pt.text and not is_cjk_char(pt.text[0]):
                for prev in reversed(current_portions):
                    if (
                        prev.type is PortionType.TEXT
                        and prev.text
                        and not is_cjk_char(prev.text[-1])
                    ):
                        roll_back += 1
                    else:
                        break
            # Kinsoku Shori: do not strand forbidden line-end characters (e.g. （ 《 「 “)
            # at the end of a wrapped line; pull them onto the next line with the following text.
            if roll_back < len(current_portions):
                rem_len = len(current_portions) - roll_back
                for i in range(rem_len - 1, -1, -1):
                    prev = current_portions[i]
                    if (
                        prev.type is PortionType.TEXT
                        and prev.text
                        and prev.text[-1] in FORBIDDEN_LINE_ENDS
                    ):
                        roll_back += 1
                    else:
                        break
            if 0 < roll_back < len(current_portions):
                current_portions = current_portions[:-roll_back]
                lines.append(finalize_line(is_last=False, is_hard=False))
                current_portions = []
                current_width = 0.0
                cur_avail_w = subsequent_line_available
                idx -= roll_back
                continue

            # Wrap to next line
            lines.append(finalize_line(is_last=False, is_hard=False))
            current_portions = []
            current_width = 0.0
            cur_avail_w = subsequent_line_available

            # If wrapped to new line and this portion is just a leading space, drop it
            if pt_type is PortionType.BLANK:
                idx += 1
                continue
            if has_floats:
                avail_w = target_available_width()  # the new line's, not the last one's

        if has_floats and not current_portions:
            fit_beside_floats(pt, avail_w)
        if has_floats and not current_portions and pt_type is PortionType.TEXT:
            avail_w = max(skip_narrow_spans(_word_width_at(idx)), tab_overhang_limit)

        if not current_portions and _break_equation(
            avail_w if has_floats else max(cur_avail_w, tab_overhang_limit)
        ):
            continue

        # If a single word on an empty line exceeds available width, break it character-by-character
        if (
            not current_portions
            and pt.width > avail_w
            and len(pt.text) > 1
            and pt_type is PortionType.TEXT
            and not (pt.pieces or pt.ruby_text)
        ):
            sub_chars: list[str] = []
            sub_w = 0.0
            for c in pt.text:
                cw = (
                    measure_text_width(
                        c, pt.font_size, pt.font_family, bold=pt.bold, italic=pt.italic
                    )
                    + pt.letter_spacing
                )
                if sub_chars and (sub_w + cw > avail_w):
                    break
                sub_chars.append(c)
                sub_w += cw
            if not sub_chars:
                sub_chars = [pt.text[0]]
                sub_w = (
                    measure_text_width(
                        pt.text[0], pt.font_size, pt.font_family, bold=pt.bold, italic=pt.italic
                    )
                    + pt.letter_spacing
                )

            # Word breaks an over-long hyphenated word after its hyphen ("Turn-" /
            # "Around"), not in the middle of a part (#762).
            hyphen_at = max(
                (
                    i
                    for i, c in enumerate(
                        sub_chars[:-1] if len(sub_chars) == len(pt.text) else sub_chars
                    )
                    if c in "-\u2010" and i > 0
                ),
                default=-1,
            )
            if 0 < hyphen_at + 1 < len(pt.text) and hyphen_at + 1 < len(sub_chars):
                sub_chars = sub_chars[: hyphen_at + 1]
                sub_w = measure_text_width(
                    "".join(sub_chars),
                    pt.font_size,
                    pt.font_family,
                    bold=pt.bold,
                    italic=pt.italic,
                ) + pt.letter_spacing * len(sub_chars)
            head_text = "".join(sub_chars)
            tail_text = pt.text[len(sub_chars) :]

            head_pt = Portion(
                type=pt.type,
                text=head_text,
                width=sub_w,
                ascent=pt.ascent,
                descent=pt.descent,
                font_size=pt.font_size,
                font_family=pt.font_family,
                bold=pt.bold,
                italic=pt.italic,
                color=pt.color,
                underline=pt.underline,
                underline_color=pt.underline_color,
                strikethrough=pt.strikethrough,
                dstrike=pt.dstrike,
                caps=pt.caps,
                small_caps=pt.small_caps,
                highlight=pt.highlight,
                rtl=pt.rtl,
                counts_for_height=pt.counts_for_height,
                char_offset=pt.char_offset,
                length=len(head_text),
                letter_spacing=pt.letter_spacing,
                shading=pt.shading,
                border=pt.border,
                text_fx=pt.text_fx,
            )
            tail_pt = Portion(
                type=pt.type,
                text=tail_text,
                width=measure_text_width(
                    tail_text, pt.font_size, pt.font_family, bold=pt.bold, italic=pt.italic
                )
                + pt.letter_spacing * len(tail_text),
                ascent=pt.ascent,
                descent=pt.descent,
                font_size=pt.font_size,
                font_family=pt.font_family,
                bold=pt.bold,
                italic=pt.italic,
                color=pt.color,
                underline=pt.underline,
                underline_color=pt.underline_color,
                strikethrough=pt.strikethrough,
                dstrike=pt.dstrike,
                caps=pt.caps,
                small_caps=pt.small_caps,
                highlight=pt.highlight,
                rtl=pt.rtl,
                counts_for_height=pt.counts_for_height,
                char_offset=pt.char_offset + len(head_text),
                length=len(tail_text),
                letter_spacing=pt.letter_spacing,
                shading=pt.shading,
                border=pt.border,
                text_fx=pt.text_fx,
            )
            current_portions.append(head_pt)
            current_width += sub_w
            lines.append(finalize_line(is_last=False, is_hard=False))
            current_portions = []
            current_width = 0.0
            cur_avail_w = subsequent_line_available
            portions[idx] = tail_pt
            continue

        # Add portion to current line
        current_portions.append(pt)
        current_width += pt.width
        idx += 1

    # Finalize trailing line
    if current_portions or not lines:
        lines.append(finalize_line(is_last=True, is_hard=False))

    # Calculate vertical positions of lines
    for line in lines:
        line.baseline = line.top + line.baseline

    total_height = max((line.bottom for line in lines), default=0.0)
    total_width = max((line.width for line in lines), default=0.0)

    # Word Spacing Collapse
    sp_before, sp_after = resolved_paragraph_spacing(p_pr.sp)
    prev_after = (
        resolved_paragraph_spacing(
            resolve_p_props_readonly(d, prev_paragraph, context=table_context).sp
        )[1]
        if prev_paragraph
        else 0.0
    )
    eff_before = collapse_paragraph_spacing(prev_after, sp_before, is_page_top=is_page_top)

    return ParagraphLayout(
        lines=lines,
        width=total_width,
        height=total_height,
        space_before=sp_before,
        space_after=sp_after,
        effective_space_before=eff_before,
        effective_space_after=sp_after,
        before_auto=bool(p_pr.sp.before_auto),
        after_auto=bool(p_pr.sp.after_auto),
        contextual=bool(p_pr.contextual),
        style_id=(p.p_pr.style if p.p_pr else None) or "Normal",
    )
