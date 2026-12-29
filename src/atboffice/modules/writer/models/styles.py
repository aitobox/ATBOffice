# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 Built-in styles and cascade resolution engine for Quire document model."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.properties import (
    IndentProperties,
    NumberingRef,
    ParagraphProperties,
    RunProperties,
    SpacingProperties,
    TabStop,
    jc_side,
)


@dataclass
class Style:
    """Style definition (paragraph, character, table, or numbering)."""

    id: str
    name: str
    style_type: str = "paragraph"  # "paragraph", "character", "table", "numbering"
    based_on: str | None = None
    next_style: str | None = None
    p_pr: ParagraphProperties = field(default_factory=ParagraphProperties)
    r_pr: RunProperties = field(default_factory=RunProperties)
    tbl_pr: dict[str, Any] = field(default_factory=dict)
    tc_pr: dict[str, Any] = field(default_factory=dict)
    cond: dict[str, dict[str, Any]] = field(default_factory=dict)
    builtin: bool = True
    is_default: bool = False


def builtin_styles() -> dict[str, Style]:
    """Return dictionary of standard built-in Word 2003 styles."""
    styles: dict[str, Style] = {}

    def add(
        s_id: str,
        name: str,
        s_type: str = "paragraph",
        based_on: str | None = None,
        next_s: str | None = None,
        p_pr: ParagraphProperties | None = None,
        r_pr: RunProperties | None = None,
        is_default: bool = False,
    ) -> Style:
        if s_type == "paragraph" and based_on is None and s_id != "Normal":
            based_on = "Normal"
        st = Style(
            id=s_id,
            name=name,
            style_type=s_type,
            based_on=based_on,
            next_style=next_s,
            p_pr=p_pr or ParagraphProperties(),
            r_pr=r_pr or RunProperties(),
            builtin=True,
            is_default=is_default,
        )
        styles[s_id] = st
        return st

    # Paragraph Styles
    add("Normal", "Normal", "paragraph", based_on=None, is_default=True)
    add(
        "Heading1",
        "heading 1",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(
            keep_next=True,
            sp=SpacingProperties(before=12.0, after=3.0),
            outline_level=0,
        ),
        r_pr=RunProperties(font="Arial", b=True, sz=16.0, kern=16.0),
    )
    add(
        "Heading2",
        "heading 2",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(
            keep_next=True,
            sp=SpacingProperties(before=12.0, after=3.0),
            outline_level=1,
        ),
        r_pr=RunProperties(font="Arial", b=True, i=True, sz=14.0),
    )
    add(
        "Heading3",
        "heading 3",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(
            keep_next=True,
            sp=SpacingProperties(before=12.0, after=3.0),
            outline_level=2,
        ),
        r_pr=RunProperties(font="Arial", b=True, sz=13.0),
    )
    for i in range(4, 10):
        add(
            f"Heading{i}",
            f"heading {i}",
            "paragraph",
            based_on="Normal",
            next_s="Normal",
            p_pr=ParagraphProperties(
                keep_next=True,
                sp=SpacingProperties(before=12.0, after=3.0),
                outline_level=i - 1,
            ),
            r_pr=RunProperties(font="Arial", b=True, sz=12.0),
        )

    add(
        "Title",
        "Title",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(
            jc="center",
            sp=SpacingProperties(before=12.0, after=3.0),
            outline_level=0,
        ),
        r_pr=RunProperties(font="Arial", b=True, sz=16.0, kern=14.0),
    )
    add(
        "Subtitle",
        "Subtitle",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(jc="center", sp=SpacingProperties(after=3.0), outline_level=1),
        r_pr=RunProperties(font="Arial"),
    )
    add(
        "BodyText",
        "Body Text",
        "paragraph",
        p_pr=ParagraphProperties(sp=SpacingProperties(after=6.0)),
    )
    add(
        "Quote",
        "Quote",
        "paragraph",
        p_pr=ParagraphProperties(
            ind=IndentProperties(left=36.0, right=36.0),
            sp=SpacingProperties(after=6.0),
        ),
        r_pr=RunProperties(i=True),
    )
    add("PlainText", "Plain Text", "paragraph", r_pr=RunProperties(font="Courier New", sz=10.0))

    # TOC Styles
    for i in range(1, 10):
        add(
            f"TOC{i}",
            f"toc {i}",
            "paragraph",
            based_on="Normal",
            next_s="Normal",
            p_pr=ParagraphProperties(
                ind=IndentProperties(left=(i - 1) * 11.0),
                sp=SpacingProperties(after=2.0),
            ),
        )

    add(
        "TableofFigures",
        "table of figures",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(sp=SpacingProperties(after=2.0)),
    )

    add("IndexHeading", "index heading", "paragraph", next_s="Index1", r_pr=RunProperties(b=True))
    for i in range(1, 10):
        add(
            f"Index{i}",
            f"index {i}",
            "paragraph",
            based_on="Normal",
            next_s="Normal",
            p_pr=ParagraphProperties(ind=IndentProperties(left=i * 12.0, first_line=-12.0)),
        )
    add(
        "Bibliography",
        "Bibliography",
        "paragraph",
        based_on="Normal",
        next_s="Normal",
        p_pr=ParagraphProperties(ind=IndentProperties(left=36.0, first_line=-36.0)),
    )

    # Lists
    add(
        "ListBullet",
        "List Bullet",
        "paragraph",
        p_pr=ParagraphProperties(num=NumberingRef(id="__bul", lvl=0)),
    )
    add(
        "ListNumber",
        "List Number",
        "paragraph",
        p_pr=ParagraphProperties(num=NumberingRef(id="__num", lvl=0)),
    )

    # Character Styles
    add(
        "DefaultParagraphFont",
        "Default Paragraph Font",
        "character",
        based_on=None,
        is_default=True,
    )
    add(
        "Hyperlink",
        "Hyperlink",
        "character",
        based_on=None,
        r_pr=RunProperties(color="0000FF", u="single"),
    )
    add("Strong", "Strong", "character", based_on=None, r_pr=RunProperties(b=True))
    add("Emphasis", "Emphasis", "character", based_on=None, r_pr=RunProperties(i=True))

    # Table Styles
    plain = add("TableNormal", "Normal Table", "table", based_on=None, is_default=True)
    plain.tbl_pr = {"cell_mar": {"t": 0.0, "b": 0.0, "l": 5.4, "r": 5.4}}
    add("TableGrid", "Table Grid", "table", based_on="TableNormal")

    return styles


def ensure_builtin_style(doc: Any, style_id: str) -> str:
    """The id of a built-in style in ``doc``, which gets the style when it has none.

    A file may hold the style under another id, so it is looked up by name too.
    """
    if style_id in doc.styles:
        # A placeholder the reader adds is not saved with the file until it is used (#986).
        doc.styles[style_id].builtin = False
        return style_id
    style = builtin_styles()[style_id]
    for found in doc.styles.values():
        if found.style_type == style.style_type and found.name.lower() == style.name.lower():
            return found.id
    style.builtin = False
    doc.styles[style_id] = style
    return style_id


def style_chain(doc: Any, style_id: str) -> list[Style]:
    """Ascend based_on hierarchy and return style list from root ancestor to target style."""
    cache: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)
    if cache is not None:
        cached = cache.chains.get(style_id)
        if cached is not None:
            return cached
    chain: list[Style] = []
    seen: set[str] = set()
    styles = getattr(doc, "styles", {})
    cur_id: str | None = style_id
    while cur_id:
        cur_id = canonical_style_id(doc, cur_id)
        if cur_id not in styles or cur_id in seen:
            break
        s = styles[cur_id]
        chain.append(s)
        seen.add(cur_id)
        cur_id = s.based_on
    chain.reverse()
    if cache is not None:
        cache.chains[style_id] = chain
    return chain


# Built-in style IDs that stand for "the document's default style" of their type.
_BUILTIN_DEFAULT_IDS = {
    "Normal": "paragraph",
    "DefaultParagraphFont": "character",
    "TableNormal": "table",
}


def canonical_style_id(doc: Any, style_id: str) -> str:
    """Map a built-in default style ID onto the document's own ``w:default="1"`` style.

    WPS and localized Word exports name their defaults ``"1"``, ``"2"``, ... instead of
    ``Normal``; paragraphs without ``w:pStyle`` (stored as ``"Normal"``) and styles based
    on ``Normal`` must still pick up that document default. A ``Normal`` the document
    itself defines is left alone, and the stored ``styleId`` is never rewritten.
    """
    style_type = _BUILTIN_DEFAULT_IDS.get(style_id)
    if style_type is None:
        return style_id
    styles = getattr(doc, "styles", {}) or {}
    own = styles.get(style_id)
    if own is not None and not getattr(own, "builtin", True):
        return style_id
    default_id = _default_style_id(doc, style_type)
    return default_id if default_id in styles else style_id


def _clone_p_props(p: ParagraphProperties) -> ParagraphProperties:
    """Fast clone of ``ParagraphProperties`` avoiding generic deepcopy overhead."""
    res = object.__new__(ParagraphProperties)
    res.__dict__ = p.__dict__.copy()
    ind = object.__new__(IndentProperties)
    ind.__dict__ = p.ind.__dict__.copy()
    res.ind = ind
    sp = object.__new__(SpacingProperties)
    sp.__dict__ = p.sp.__dict__.copy()
    res.sp = sp
    if p.tabs:
        res.tabs = [
            TabStop(t.pos, t.align, t.leader) if type(t) is TabStop else copy.copy(t)
            for t in p.tabs
        ]
    else:
        res.tabs = []
    if p.num is not None:
        num = object.__new__(NumberingRef)
        num.__dict__ = p.num.__dict__.copy()
        res.num = num
    else:
        res.num = None
    res.borders = copy.deepcopy(p.borders) if p.borders else {}
    res.frame_pr = dict(p.frame_pr) if p.frame_pr is not None else None
    res.chg = copy.deepcopy(p.chg) if p.chg is not None else None
    res.sdts = copy.deepcopy(p.sdts) if p.sdts else []
    res.sdte = list(p.sdte) if p.sdte else []
    return res


def _clone_r_props(r: RunProperties) -> RunProperties:
    """Fast clone of ``RunProperties`` avoiding generic deepcopy overhead."""
    res = object.__new__(RunProperties)
    d = r.__dict__.copy()
    if r.link is not None:
        d["link"] = copy.deepcopy(r.link)
    if r.ins is not None:
        d["ins"] = copy.deepcopy(r.ins)
    if r.del_rev is not None:
        d["del_rev"] = copy.deepcopy(r.del_rev)
    if r.chg is not None:
        d["chg"] = copy.deepcopy(r.chg)
    res.__dict__ = d
    return res


# Tri-state East Asian typography switches (None = inherit), cascaded like snapToGrid.
_ASIAN_TYPOGRAPHY_FIELDS = (
    "kinsoku",
    "word_wrap",
    "overflow_punct",
    "top_line_punct",
    "auto_space_de",
    "auto_space_dn",
)


def _merge_p_props_into(
    res: ParagraphProperties, over: ParagraphProperties | None
) -> ParagraphProperties:
    """Apply ``over`` paragraph properties in-place onto ``res`` and return ``res``."""
    if not over:
        return res

    if over.style != "Normal":
        res.style = over.style
    if over.jc != "left" or over.jc_explicit:
        res.jc = over.jc
        res.jc_explicit = True
        res.jc_src = over.jc_src
    if over.bidi is not None:
        res.bidi = over.bidi
    if over.adjust_right_ind is not None:
        res.adjust_right_ind = over.adjust_right_ind
    if over.contextual is not None:
        res.contextual = over.contextual
    if over.snap_to_grid is not None:
        res.snap_to_grid = over.snap_to_grid
    for name in _ASIAN_TYPOGRAPHY_FIELDS:
        value = getattr(over, name)
        if value is not None:
            setattr(res, name, value)
    if over.borders:
        # Each w:pBdr side inherits on its own.
        res.borders = {**res.borders, **over.borders}
    if over.shd is not None:
        res.shd = over.shd
    if over.keep_next or over.keep_next_off:
        res.keep_next = over.keep_next
    if over.keep_lines or over.keep_lines_off:
        res.keep_lines = over.keep_lines
    if over.page_break_before or over.page_break_before_off:
        res.page_break_before = over.page_break_before
    if not over.widow_control or over.widow_control_explicit:
        res.widow_control = over.widow_control
    if over.outline_level is not None:
        res.outline_level = over.outline_level

    # Indent
    o_ind = over.ind
    r_ind = res.ind
    if o_ind.left != 0.0 or o_ind.left_explicit:
        r_ind.left = o_ind.left
        r_ind.left_explicit = True
    if o_ind.right != 0.0 or o_ind.right_explicit:
        r_ind.right = o_ind.right
        r_ind.right_explicit = True
    if o_ind.first_line != 0.0 or o_ind.first_line_explicit:
        r_ind.first_line = o_ind.first_line
        r_ind.first_line_explicit = True
    elif o_ind.first_line_chars_zero:
        num = over.num if over.num is not None else res.num
        if num is None or str(num.id) in ("0", "") or r_ind.first_line >= 0.0:
            r_ind.first_line = 0.0
            r_ind.first_line_explicit = True

    # Spacing
    o_sp = over.sp
    r_sp = res.sp
    if o_sp.before != 0.0 or o_sp.before_explicit:
        r_sp.before = o_sp.before
        r_sp.before_explicit = True
    if o_sp.after != 0.0 or o_sp.after_explicit:
        r_sp.after = o_sp.after
        r_sp.after_explicit = True
    if o_sp.line != 1.0 or o_sp.line_explicit:
        r_sp.line = o_sp.line
        r_sp.line_explicit = True
    if o_sp.line_rule != "auto" or o_sp.line_rule_explicit:
        r_sp.line_rule = o_sp.line_rule
        r_sp.line_rule_explicit = True
    if o_sp.before_auto or o_sp.before_auto_explicit:
        r_sp.before_auto = o_sp.before_auto
        r_sp.before_auto_explicit = True
    if o_sp.after_auto or o_sp.after_auto_explicit:
        r_sp.after_auto = o_sp.after_auto
        r_sp.after_auto_explicit = True

    # Tabs
    if over.tabs:
        # A paragraph's own stop stays where it clears an inherited one, whatever their order.
        cleared = {t.pos for t in over.tabs if t.is_clear}
        tab_map = {t.pos: t for t in res.tabs if t.pos not in cleared}
        tab_map |= {t.pos: t for t in over.tabs if not t.is_clear}
        res.tabs = sorted(tab_map.values(), key=lambda x: x.pos)

    # Numbering
    if over.num is not None:
        num = object.__new__(NumberingRef)
        num.__dict__ = over.num.__dict__.copy()
        res.num = num

    # Frame properties (framePr)
    if over.frame_pr is not None:
        if res.frame_pr is None:
            res.frame_pr = dict(over.frame_pr)
        else:
            res.frame_pr.update(over.frame_pr)

    return res


def merge_p_props(
    base: ParagraphProperties, over: ParagraphProperties | None
) -> ParagraphProperties:
    """Merge override paragraph properties on top of base properties."""
    return _merge_p_props_into(_clone_p_props(base), over)


def _merge_r_props_into(res: RunProperties, over: RunProperties | None) -> RunProperties:
    """Apply ``over`` run properties in-place onto ``res`` and return ``res``."""
    if not over:
        return res

    res_d = res.__dict__
    if over.style:
        res_d["style"] = over.style
    if over.font != "Times New Roman" or over.font_explicit:
        res_d["font"] = over.font
    if over.font_ea != "SimSun" or over.font_ea_explicit:
        res_d["font_ea"] = over.font_ea
    if over.font_cs != "Times New Roman" or over.font_cs_explicit:
        res_d["font_cs"] = over.font_cs
    if over.sz != 12.0 or over.sz_explicit:
        res_d["sz"] = over.sz
        if res_d.get("_sz_tracking"):
            res_d["sz_explicit"] = True
    if over.sz_ea is not None:
        res_d["sz_ea"] = over.sz_ea
    if over.b:
        res_d["b"] = True
        res_d["b_off"] = False
    elif over.b_off:
        res_d["b"] = False
        res_d["b_off"] = True
    if over.i:
        res_d["i"] = True
        res_d["i_off"] = False
    elif over.i_off:
        res_d["i"] = False
        res_d["i_off"] = True
    if over.lang_explicit:
        res_d["lang"] = over.lang
        res_d["lang_explicit"] = True
    if over.lang_ea_explicit:
        res_d["lang_ea"] = over.lang_ea
        res_d["lang_ea_explicit"] = True
    if over.u != "none" or over.u_explicit:
        # w:u is one element, so its colour comes and goes with it (#1106).
        res_d["u"] = over.u
        res_d["u_explicit"] = True
        res_d["u_color"] = over.u_color
        res_d["u_color_src"] = over.u_color_src
    if over.color != "auto":
        res_d["color"] = over.color
    if over.vert != "baseline" or getattr(over, "vert_explicit", False):
        res_d["vert"] = over.vert
        res_d["vert_explicit"] = True
    if over.highlight is not None:
        res_d["highlight"] = over.highlight
    if over.shd is not None:
        res_d["shd"] = over.shd
    if getattr(over, "bdr", None) is not None:
        res_d["bdr"] = over.bdr
    if over.ea_layout is not None:
        res_d["ea_layout"] = over.ea_layout
    if over.fit_text is not None:
        res_d["fit_text"] = over.fit_text
    if over.w14 is not None:
        res_d["w14"] = {**(res_d.get("w14") or {}), **over.w14}
    if over.strike:
        res_d["strike"] = True
        res_d["strike_off"] = False
    elif over.strike_off:
        res_d["strike"] = False
        res_d["strike_off"] = True
    if over.dstrike:
        res_d["dstrike"] = True
        res_d["dstrike_off"] = False
    elif over.dstrike_off:
        res_d["dstrike"] = False
        res_d["dstrike_off"] = True
    if over.caps:
        res_d["caps"] = True
        res_d["caps_off"] = False
    elif over.caps_off:
        res_d["caps"] = False
        res_d["caps_off"] = True
    if over.small_caps:
        res_d["small_caps"] = True
        res_d["small_caps_off"] = False
    elif over.small_caps_off:
        res_d["small_caps"] = False
        res_d["small_caps_off"] = True
    if over.kern is not None:
        res_d["kern"] = over.kern
    if over.spacing != 0.0 or over.spacing_explicit:
        res_d["spacing"] = over.spacing
        res_d["spacing_explicit"] = True
    if getattr(over, "w_scale", 100) != 100 or getattr(over, "w_scale_explicit", False):
        res_d["w_scale"] = over.w_scale
        res_d["w_scale_explicit"] = True
    if getattr(over, "position", 0.0) != 0.0 or getattr(over, "position_explicit", False):
        res_d["position"] = over.position
        res_d["position_explicit"] = True
    if getattr(over, "vanish", False):
        res_d["vanish"] = True
        res_d["vanish_off"] = False
    elif getattr(over, "vanish_off", False):
        res_d["vanish"] = False
        res_d["vanish_off"] = True
    if over.rtl or over.rtl_off:
        res_d["rtl"] = over.rtl
        res_d["rtl_off"] = not over.rtl

    return res


def merge_r_props(base: RunProperties, over: RunProperties | None) -> RunProperties:
    """Merge override run properties on top of base properties."""
    return _merge_r_props_into(_clone_r_props(base), over)


class _StyleResolutionCache:
    """Short-lived per-document style cascade cache scoped to a layout/pagination pass."""

    __slots__ = (
        "doc",
        "styles",
        "default_p",
        "default_r",
        "default_para_sid",
        "default_table_sid",
        "chains",
        "p_base_cache",
        "r_base_cache",
        "_refs",
        "depth",
    )

    def __init__(self, doc: Any) -> None:
        self.doc = doc
        self.styles: dict[str, Any] = getattr(doc, "styles", {}) or {}
        defaults = getattr(doc, "defaults", {}) or {}
        self.default_p: ParagraphProperties | None = defaults.get("p_pr")
        self.default_r: RunProperties | None = defaults.get("r_pr")
        self.default_para_sid: str = _compute_default_style_id(self.styles, "paragraph")
        self.default_table_sid: str = _compute_default_style_id(self.styles, "table")
        self.chains: dict[str, list[Style]] = {}
        self.p_base_cache: dict[tuple[str, int], ParagraphProperties] = {}
        self.r_base_cache: dict[tuple[str, int, str | None], RunProperties] = {}
        self._refs: list[Any] = []
        self.depth: int = 0


@contextmanager
def style_resolution_scope(doc: Any) -> Iterator[None]:
    """Enable per-document style cascade caching for the duration of a layout pass.

    Nested scopes reuse the outer cache; when the outermost scope exits the cache
    is cleared so subsequent style mutations are never shadowed by stale entries.
    """
    existing: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)
    if existing is not None:
        existing.depth += 1
        try:
            yield
        finally:
            existing.depth -= 1
        return

    cache = _StyleResolutionCache(doc)
    cache.depth = 1
    doc._style_cache = cache
    try:
        yield
    finally:
        cache.depth -= 1
        if cache.depth <= 0 and getattr(doc, "_style_cache", None) is cache:
            doc._style_cache = None


def _compute_default_style_id(styles: dict[str, Any], style_type: str) -> str:
    defaults = [
        s
        for s in styles.values()
        if getattr(s, "style_type", "") == style_type and getattr(s, "is_default", False)
    ]
    defaults.sort(key=lambda s: bool(getattr(s, "builtin", True)))
    if defaults:
        return defaults[0].id
    return {"paragraph": "Normal", "character": "DefaultParagraphFont"}.get(
        style_type, "TableNormal"
    )


def _default_style_id(doc: Any, style_type: str) -> str:
    """Return the document's default style ID for a given style type."""
    cache: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)
    if cache is not None:
        if style_type == "paragraph":
            return cache.default_para_sid
        if style_type == "table":
            return cache.default_table_sid
    styles = getattr(doc, "styles", {}) or {}
    return _compute_default_style_id(styles, style_type)


def _is_default_para_style(doc: Any, sid: str) -> bool:
    """Return True if sid is absent or matches the document's default paragraph style."""
    sid = canonical_style_id(doc, sid)
    cache: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)
    if cache is not None:
        return sid not in cache.styles or sid == cache.default_para_sid
    styles = getattr(doc, "styles", {}) or {}
    return sid not in styles or sid == _default_style_id(doc, "paragraph")


def _extract_tbl_context(
    context: Any,
) -> tuple[ParagraphProperties | None, RunProperties | None]:
    """Extract optional table-style (p_pr, r_pr) from a layout/style context."""
    if not context:
        return None, None
    if isinstance(context, dict):
        return context.get("tbl_p_pr"), context.get("tbl_r_pr")
    return getattr(context, "tbl_p_pr", None), getattr(context, "tbl_r_pr", None)


_NUM_LEVEL_DEF: Any = None


def _get_num_level_def() -> Any:
    """Return cached ``num_level_def`` helper without repeated lazy-import overhead."""
    global _NUM_LEVEL_DEF
    if _NUM_LEVEL_DEF is None:
        from atboffice.modules.writer.layout.portions import num_level_def

        _NUM_LEVEL_DEF = num_level_def
    return _NUM_LEVEL_DEF


def _has_direct_p_overrides(over: ParagraphProperties | None, base_style: str) -> bool:
    """Return True if direct paragraph properties carry any non-default override."""
    if over is None:
        return False
    if over.style != "Normal" and over.style != base_style:
        return True
    if (
        over.jc != "left"
        or over.jc_explicit
        or over.bidi is not None
        or over.contextual is not None
        or over.snap_to_grid is not None
        or any(getattr(over, name) is not None for name in _ASIAN_TYPOGRAPHY_FIELDS)
        or over.borders
        or over.shd is not None
        or over.keep_next
        or over.keep_next_off
        or over.keep_lines
        or over.keep_lines_off
        or over.page_break_before
        or over.page_break_before_off
        or not over.widow_control
        or over.widow_control_explicit
        or over.outline_level is not None
        or over.tabs
        or over.num is not None
        or over.frame_pr is not None
    ):
        return True
    ind = over.ind
    if (
        ind.left != 0.0
        or ind.left_explicit
        or ind.right != 0.0
        or ind.right_explicit
        or ind.first_line != 0.0
        or ind.first_line_explicit
        or ind.first_line_chars_zero
    ):
        return True
    sp = over.sp
    if (
        sp.before != 0.0
        or sp.before_explicit
        or sp.after != 0.0
        or sp.after_explicit
        or sp.line != 1.0
        or sp.line_explicit
        or sp.line_rule != "auto"
        or sp.line_rule_explicit
        or sp.before_auto
        or sp.before_auto_explicit
        or sp.after_auto
        or sp.after_auto_explicit
    ):
        return True
    return False


def _has_direct_r_overrides(over: RunProperties | None) -> bool:
    """Return True if direct run properties carry any non-default override (excluding style)."""
    if over is None:
        return False
    return bool(
        over.font != "Times New Roman"
        or over.font_explicit
        or over.font_ea != "SimSun"
        or over.font_ea_explicit
        or over.font_cs != "Times New Roman"
        or over.font_cs_explicit
        or over.sz != 12.0
        or over.sz_explicit
        or over.sz_ea is not None
        or over.b
        or over.b_off
        or over.i
        or over.i_off
        or over.u != "none"
        or over.u_explicit
        or over.lang_explicit
        or over.lang_ea_explicit
        or over.color != "auto"
        or over.vert != "baseline"
        or getattr(over, "vert_explicit", False)
        or over.highlight is not None
        or over.shd is not None
        or over.bdr is not None
        or over.ea_layout is not None
        or over.fit_text is not None
        or over.w14 is not None
        or over.strike
        or over.strike_off
        or over.dstrike
        or over.dstrike_off
        or over.caps
        or over.caps_off
        or over.small_caps
        or over.small_caps_off
        or over.kern is not None
        or over.spacing != 0.0
        or over.spacing_explicit
        or getattr(over, "w_scale", 100) != 100
        or getattr(over, "w_scale_explicit", False)
        or getattr(over, "position", 0.0) != 0.0
        or getattr(over, "position_explicit", False)
        or getattr(over, "vanish", False)
        or getattr(over, "vanish_off", False)
        or over.rtl
        or over.rtl_off
    )


def _apply_numbering_indent(
    doc: Any,
    para: Any,
    chain: list[Style],
    base: ParagraphProperties,
    *,
    clone_on_modify: bool = True,
) -> ParagraphProperties:
    """Merge the list level's w:ind over the styles (the original's dmodel.js D.pProps).

    When the numbering comes from the paragraph style, indents set in the style that brings
    the numbering (or in styles derived from it) still win over the level's.
    """
    direct = getattr(para, "p_pr", None)
    direct_num = getattr(direct, "num", None) if direct is not None else None
    num = direct_num if direct_num is not None else base.num
    if (
        num is None
        or str(getattr(num, "id", "0")) in ("0", "")
        or not getattr(doc, "numbering", None)
    ):
        return base
    lvl = _get_num_level_def()(doc, num.id, num.lvl if num.lvl is not None else 0)
    lvl_ind = lvl.get("ind") if isinstance(lvl, dict) else None
    if not lvl_ind:
        return base
    res = _clone_p_props(base) if clone_on_modify else base
    if lvl_ind.get("l") is not None:
        res.ind.left = float(lvl_ind["l"])
        res.ind.left_explicit = True
    if lvl_ind.get("fl") is not None:
        res.ind.first_line = float(lvl_ind["fl"])
        res.ind.first_line_explicit = True
    if direct_num is None:
        k = max((i for i, s in enumerate(chain) if s.p_pr.num is not None), default=-1)
        if k >= 0:
            style_ind = ParagraphProperties()
            for s in chain[k:]:
                _merge_p_props_into(style_ind, ParagraphProperties(ind=s.p_pr.ind))
            _merge_p_props_into(res, style_ind)
    return res


def _build_p_style_base(
    doc: Any,
    sid: str,
    tbl_p_pr: ParagraphProperties | None,
    chain: list[Style],
    default_p: ParagraphProperties | None,
) -> ParagraphProperties:
    base = _clone_p_props(default_p) if default_p is not None else ParagraphProperties()
    if tbl_p_pr is not None:
        if _is_default_para_style(doc, sid):
            own = chain[-1].p_pr if chain else None
            if own is not None:
                _merge_p_props_into(base, own)
            _merge_p_props_into(base, tbl_p_pr)
            if len(chain) > 1:
                anc_merged = ParagraphProperties()
                for anc in chain[:-1]:
                    _merge_p_props_into(anc_merged, anc.p_pr)
                # Only ancestor properties NOT overridden by own still inherit over tbl_p_pr.
                if own is not None:
                    if own.sp.before != 0.0 or getattr(own.sp, "before_explicit", False):
                        anc_merged.sp.before = 0.0
                        anc_merged.sp.before_explicit = False
                    if own.sp.after != 0.0 or getattr(own.sp, "after_explicit", False):
                        anc_merged.sp.after = 0.0
                        anc_merged.sp.after_explicit = False
                    if own.sp.line != 1.0 or getattr(own.sp, "line_explicit", False):
                        anc_merged.sp.line = 1.0
                        anc_merged.sp.line_explicit = False
                    if own.sp.line_rule != "auto" or getattr(own.sp, "line_rule_explicit", False):
                        anc_merged.sp.line_rule = "auto"
                        anc_merged.sp.line_rule_explicit = False
                _merge_p_props_into(base, anc_merged)
        else:
            _merge_p_props_into(base, tbl_p_pr)
            for s in chain:
                _merge_p_props_into(base, s.p_pr)
    else:
        for s in chain:
            _merge_p_props_into(base, s.p_pr)
    return base


def _side_of_jc(p_pr: ParagraphProperties) -> str:
    """The side merged properties align to, now that the direction is known (#1107)."""
    if not p_pr.jc_explicit:
        return "right" if p_pr.bidi else p_pr.jc
    src = p_pr.jc_src
    if src is None or src[0] != p_pr.jc:
        return p_pr.jc
    return jc_side(src[1], bool(p_pr.bidi)) or p_pr.jc


def _resolve_p_props_impl(
    doc: Any,
    para: Any,
    context: Any = None,
    *,
    readonly: bool = False,
) -> ParagraphProperties:
    direct = getattr(para, "p_pr", None)
    sid = getattr(direct, "style", "Normal") or "Normal"
    tbl_p_pr, _ = _extract_tbl_context(context)
    cache: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)
    chain = style_chain(doc, sid)

    from_cache = False
    if cache is not None:
        tbl_key = id(tbl_p_pr) if tbl_p_pr is not None else 0
        cache_key = (sid, tbl_key)
        base = cache.p_base_cache.get(cache_key)
        if base is None:
            if tbl_p_pr is not None:
                cache._refs.append(tbl_p_pr)
            base = _build_p_style_base(doc, sid, tbl_p_pr, chain, cache.default_p)
            cache.p_base_cache[cache_key] = base
        from_cache = True
    else:
        defaults = getattr(doc, "defaults", {})
        default_p = defaults.get("p_pr")
        base = _build_p_style_base(doc, sid, tbl_p_pr, chain, default_p)

    # Check if we can return the cached style base directly (zero allocations)
    has_direct = _has_direct_p_overrides(direct, base.style)
    direct_num = getattr(direct, "num", None) if direct is not None else None
    num = direct_num if direct_num is not None else base.num
    has_num = (
        num is not None
        and str(getattr(num, "id", "0")) not in ("0", "")
        and bool(getattr(doc, "numbering", None))
    )
    if readonly and from_cache and not has_direct and not has_num and _side_of_jc(base) == base.jc:
        return base

    if from_cache:
        base = _clone_p_props(base)

    # Numbering level indents sit between the styles and direct formatting
    if has_num:
        base = _apply_numbering_indent(doc, para, chain, base, clone_on_modify=False)

    # Direct paragraph formatting
    if has_direct:
        _merge_p_props_into(base, direct)
    side = _side_of_jc(base)
    if side != base.jc:
        base.jc = side
        base.jc_src = None
    return base


def resolve_p_props(doc: Any, para: Any, context: Any = None) -> ParagraphProperties:
    """Resolve full cascading paragraph properties for a paragraph."""
    return _resolve_p_props_impl(doc, para, context=context, readonly=False)


def resolve_p_props_readonly(doc: Any, para: Any, context: Any = None) -> ParagraphProperties:
    """Resolve cascading paragraph properties for read-only layout inspection."""
    return _resolve_p_props_impl(doc, para, context=context, readonly=True)


def _build_r_style_base(
    doc: Any,
    sid: str,
    tbl_r_pr: RunProperties | None,
    char_sid: str | None,
    default_r: RunProperties | None,
) -> RunProperties:
    base = _clone_r_props(default_r) if default_r is not None else RunProperties()
    chain = style_chain(doc, sid)
    if tbl_r_pr is not None:
        _merge_r_props_into(base, tbl_r_pr)
        for s in chain:
            _merge_r_props_into(base, s.r_pr)
        if _is_default_para_style(doc, sid) and (tbl_r_pr.sz != 12.0 or tbl_r_pr.sz_explicit):
            base.__dict__["sz"] = tbl_r_pr.sz
            if base.__dict__.get("_sz_tracking"):
                base.__dict__["sz_explicit"] = True
    else:
        for s in chain:
            _merge_r_props_into(base, s.r_pr)

    if char_sid:
        for cs in style_chain(doc, char_sid):
            if cs.style_type == "character":
                _merge_r_props_into(base, cs.r_pr)
        base.__dict__["style"] = char_sid

    return base


def _resolve_r_props_impl(
    doc: Any,
    para: Any,
    item: Any = None,
    context: Any = None,
    *,
    readonly: bool = False,
) -> RunProperties:
    sid = getattr(para.p_pr, "style", "Normal") or "Normal"
    _, tbl_r_pr = _extract_tbl_context(context)
    rp = item.r_pr if item and hasattr(item, "r_pr") else getattr(para, "r_pr", None)
    char_sid = getattr(rp, "style", None) if rp else None
    cache: _StyleResolutionCache | None = getattr(doc, "_style_cache", None)

    from_cache = False
    if cache is not None:
        tbl_key = id(tbl_r_pr) if tbl_r_pr is not None else 0
        cache_key = (sid, tbl_key, char_sid)
        base = cache.r_base_cache.get(cache_key)
        if base is None:
            if tbl_r_pr is not None:
                cache._refs.append(tbl_r_pr)
            base = _build_r_style_base(doc, sid, tbl_r_pr, char_sid, cache.default_r)
            cache.r_base_cache[cache_key] = base
        from_cache = True
    else:
        defaults = getattr(doc, "defaults", {})
        default_r = defaults.get("r_pr")
        base = _build_r_style_base(doc, sid, tbl_r_pr, char_sid, default_r)

    has_direct = _has_direct_r_overrides(rp)
    if readonly and from_cache and not has_direct:
        return base

    if from_cache:
        base = _clone_r_props(base)

    if has_direct and rp is not None:
        _merge_r_props_into(base, rp)

    return base


def resolve_r_props(doc: Any, para: Any, item: Any = None, context: Any = None) -> RunProperties:
    """Resolve full cascading run properties for an inline item or paragraph mark."""
    return _resolve_r_props_impl(doc, para, item=item, context=context, readonly=False)


def resolve_r_props_readonly(
    doc: Any, para: Any, item: Any = None, context: Any = None
) -> RunProperties:
    """Resolve cascading run properties for read-only layout inspection."""
    return _resolve_r_props_impl(doc, para, item=item, context=context, readonly=True)
