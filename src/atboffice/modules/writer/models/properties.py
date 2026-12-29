# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Typography, dimensions, and formatting property models for Quire document model."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Standard Paper Sizes in Points (width, height)
PAPER_SIZES: dict[str, tuple[float, float]] = {
    "Letter": (612.0, 792.0),
    "Legal": (612.0, 1008.0),
    "Executive": (522.0, 756.0),
    "A4": (595.3, 841.9),
    "A5": (419.55, 595.3),
    "A3": (841.9, 1190.55),
    "B5": (515.9, 728.5),
    "Tabloid": (792.0, 1224.0),
    "Statement": (396.0, 612.0),
    "Envelope #10": (684.0, 297.0),
    "Envelope DL": (623.6, 311.8),
    "Envelope C5": (649.15, 459.2),
    "Envelope Monarch": (540.0, 279.0),
}


def pt_to_dxa(pt: float | int) -> int:
    """Convert points to twips (1/20th of a point)."""
    return round(float(pt) * 20.0)


def dxa_to_pt(dxa: float | int) -> float:
    """Convert twips to points."""
    return float(dxa) / 20.0


def parse_length(s: str | float | int, default_unit: str = "in") -> float | None:
    """Parse a length string (e.g., '72pt', '1in', '2.54cm', '25.4mm') into points."""
    if isinstance(s, (int, float)):
        return float(s)
    match = re.search(
        r"(-?\d*\.?\d+)\s*(cm|mm|pt|pi|in|\"|li|line|lines)?",
        str(s).strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    val = float(match.group(1))
    unit = (match.group(2) or default_unit).lower()
    factors = {
        "cm": 28.3465,
        "mm": 2.83465,
        "pt": 1.0,
        "pi": 12.0,
        "in": 72.0,
        '"': 72.0,
        "li": 12.0,
        "line": 12.0,
        "lines": 12.0,
    }
    return val * factors.get(unit, 72.0)


def format_length(pt: float | int, unit: str = "in") -> str:
    """Format points into a readable string with unit."""
    val = float(pt)
    unit = unit.lower()
    if unit == "cm":
        return f"{round(val / 28.3465, 2)} cm"
    if unit == "mm":
        return f"{round(val / 2.83465, 1)} mm"
    if unit == "pt":
        return f"{round(val, 1):g} pt"
    if unit == "pi":
        return f"{round(val / 12.0, 2)} pi"
    return f'{round(val / 72.0, 2):g}"'


@dataclass
class DocGridProperties:
    """East Asian document line grid properties."""

    type: str = "lines"  # "lines", "linesAndChars", "snapToChars", "default", "none"
    line_pitch: float = 15.6  # Default 15.6 pt (or 18 pt)
    char_space: int = 0  # signed, in 1/4096 pt as in the file (ECMA-376 17.6.5)
    # w:docGrid attributes as read, written back while the grid is unedited (#926)
    src: dict[str, str] | None = field(default=None, repr=False, compare=False)


@dataclass
class ColumnsProperties:
    """Section columns layout configuration."""

    num: int = 1
    space: float = 36.0  # 0.5 in
    sep: bool = False
    equal_width: bool = True
    widths: list[float] = field(default_factory=list)
    spaces: list[float] = field(default_factory=list)  # Gap after each explicit column.


@dataclass
class PageNumberProperties:
    """Section page numbering settings."""

    fmt: str = "decimal"  # "decimal", "upperRoman", "lowerRoman", etc.
    start: int | None = None
    # w:chapStyle and w:chapSep (chapter numbers in page numbers), kept as read (#982)
    chap_style: str | None = None
    chap_sep: str | None = None
    # True when w:fmt was written, so an explicit "decimal" survives the round trip (#982)
    fmt_explicit: bool = field(default=False, repr=False, compare=False)


@dataclass
class SectionProperties:
    """Section page layout and paper geometry."""

    pg_w: float = 612.0  # Letter default
    pg_h: float = 792.0
    orient: str = "portrait"  # "portrait", "landscape"
    mt: float = 72.0  # 1 in
    mb: float = 72.0
    ml: float = 90.0  # 1.25 in
    mr: float = 90.0
    gutter: float = 0.0
    rtl_gutter: bool = False  # w:rtlGutter: the gutter is at the right (#1158)
    hdr: float = 36.0  # 0.5 in
    ftr: float = 36.0
    cols: ColumnsProperties = field(default_factory=ColumnsProperties)
    doc_grid: DocGridProperties = field(default_factory=DocGridProperties)
    title_pg: bool = False
    v_align: str = "top"  # "top", "center", "both", "bottom"
    pg_num: PageNumberProperties = field(default_factory=PageNumberProperties)
    refs: dict[str, dict[str, str]] = field(default_factory=lambda: {"hdr": {}, "ftr": {}})
    sect_type: str = "nextPage"  # "nextPage", "continuous", "oddPage", "evenPage"
    # w:pgBorders: side -> border, drawn ``space`` points outside the text area (#520).
    pg_borders: dict[str, BorderProperties] = field(default_factory=dict)
    # w:pgBorders/@w:offsetFrom: "text" measures ``space`` from the text area, "page"
    # from the page edge (#763).
    pg_borders_offset_from: str = "text"
    # w:display and w:zOrder of w:pgBorders as read, kept for the round trip (#1047)
    pg_borders_display: str | None = None
    pg_borders_z_order: str | None = None
    # w:lnNumType (Page Layout > Line Numbers): countBy, start, distance (twips) and
    # restart (newPage / newSection / continuous) as written; None for no numbers.
    ln_num: dict[str, str] | None = None
    # True when the element was written, so one that only says the default is kept (#982)
    sect_type_explicit: bool = field(default=False, repr=False, compare=False)
    pg_num_explicit: bool = field(default=False, repr=False, compare=False)
    v_align_explicit: bool = field(default=False, repr=False, compare=False)
    # w:pgSz/@w:code, the printer's number for the paper, and the size it was read with. It
    # is written back while the paper still has that size (#982).
    pg_sz_code: str | None = None
    pg_sz_code_size: tuple[float, float] | None = field(default=None, repr=False, compare=False)
    form_prot: bool | None = None  # w:formProt, None = unset
    text_direction: str | None = None  # w:textDirection, None = unset
    # Section elements without a model (w:footnotePr, w:paperSrc, ...) by name, as XML (#982)
    kept_xml: dict[str, str] = field(default_factory=dict, repr=False)

    def gutter_sides(self) -> tuple[float, float]:
        """The gutter at the left and at the right of a page that is not mirrored."""
        gutter = self.gutter or 0.0
        return (0.0, gutter) if self.rtl_gutter else (gutter, 0.0)

    def paper_code(self) -> str | None:
        """``pg_sz_code`` while the paper has the size it stands for, turned or not."""
        if not self.pg_sz_code or self.pg_sz_code_size is None:
            return self.pg_sz_code
        now, read = sorted((self.pg_w, self.pg_h)), sorted(self.pg_sz_code_size)
        same = all(abs(a - b) <= 0.5 for a, b in zip(now, read))
        return self.pg_sz_code if same else None


@dataclass
class IndentProperties:
    """Paragraph indentation in points."""

    left: float = 0.0
    right: float = 0.0
    first_line: float = 0.0  # Positive: first line indent; Negative: hanging indent
    # True when the value was written on w:ind, so an explicit 0 still overrides an
    # inherited indent (0.0 above doubles as "unset").
    left_explicit: bool = field(default=False, repr=False, compare=False)
    right_explicit: bool = field(default=False, repr=False, compare=False)
    first_line_explicit: bool = field(default=False, repr=False, compare=False)
    # True for a w:firstLineChars="0" without a w:firstLine or w:hanging. It takes back an
    # indent of the style, but not the hanging indent of a list (#985).
    first_line_chars_zero: bool = field(default=False, repr=False, compare=False)


@dataclass
class SpacingProperties:
    """Paragraph spacing before/after and line spacing."""

    before: float = 0.0
    after: float = 0.0
    line: float = 1.0  # Multiplier or exact points
    line_rule: str = "auto"  # "auto", "exact", "atLeast"
    before_auto: bool = False
    after_auto: bool = False
    before_explicit: bool = field(default=False, repr=False, compare=False)
    after_explicit: bool = field(default=False, repr=False, compare=False)
    line_explicit: bool = field(default=False, repr=False, compare=False)
    line_rule_explicit: bool = field(default=False, repr=False, compare=False)
    before_auto_explicit: bool = field(default=False, repr=False, compare=False)
    after_auto_explicit: bool = field(default=False, repr=False, compare=False)

    @property
    def space_before(self) -> float:
        return self.before

    @space_before.setter
    def space_before(self, val: float) -> None:
        self.before = float(val)

    @property
    def space_after(self) -> float:
        return self.after

    @space_after.setter
    def space_after(self, val: float) -> None:
        self.after = float(val)


@dataclass
class TabStop:
    """Paragraph tab stop position and alignment."""

    pos: float = 0.0
    # "left", "center", "right", "decimal", "bar"; "clear" takes away the inherited stop here
    align: str = "left"
    leader: str = "none"  # "none", "dot", "hyphen", "underscore"

    @property
    def is_clear(self) -> bool:
        """True for ``w:val="clear"``: no stop of its own, only the end of an inherited one."""
        return self.align == "clear"


@dataclass
class NumberingRef:
    """Reference to a list numbering definition."""

    id: str = "0"
    lvl: int = 0


@dataclass
class RevisionStamp:
    """Track Changes revision author and timestamp record."""

    author: str = "Author"
    date: str = ""  # ISO 8601 string, e.g. "2026-10-26T12:00:00Z"
    id: int = 0
    old: dict[str, Any] = field(default_factory=dict)
    # Read from w:moveFrom / w:moveTo: Word marks moved text green with double lines.
    # Saved as a move while both of its sides are there (io/move_marks.py).
    move: bool = field(default=False, compare=False)


def jc_side(written: str, bidi: bool) -> str | None:
    """The side of the page a w:jc value means, None for one that names no side (#1107).

    "left" is where the text starts, so it is the right side of a right-to-left paragraph.
    """
    if written in ("left", "start"):
        return "right" if bidi else "left"
    if written in ("right", "end"):
        return "left" if bidi else "right"
    return None


@dataclass
class ParagraphProperties:
    """Paragraph formatting and layout properties."""

    style: str = "Normal"
    jc: str = "left"  # "left", "center", "right", "both", "distribute"
    ind: IndentProperties = field(default_factory=IndentProperties)
    sp: SpacingProperties = field(default_factory=SpacingProperties)
    keep_next: bool = False
    keep_lines: bool = False
    page_break_before: bool = False
    widow_control: bool = True
    outline_level: int | None = None
    tabs: list[TabStop] = field(default_factory=list)
    num: NumberingRef | None = None
    # w:pBdr sides (top, left, bottom, right, between, bar) -> BorderProperties
    borders: dict[str, Any] = field(default_factory=dict)
    shd: ShadingProperties | None = None
    frame_pr: dict[str, str] | None = None
    bidi: bool | None = None
    # w:contextualSpacing: no space between paragraphs of the same style (None = unset)
    contextual: bool | None = None
    # w:snapToGrid: False keeps the paragraph off the section's docGrid (None = unset)
    snap_to_grid: bool | None = None
    # Asian typography (Paragraph > 中文版式), None = unset: w:kinsoku, w:wordWrap,
    # w:overflowPunct, w:topLinePunct, w:autoSpaceDE, w:autoSpaceDN.
    kinsoku: bool | None = None
    word_wrap: bool | None = None
    overflow_punct: bool | None = None
    top_line_punct: bool | None = None
    auto_space_de: bool | None = None
    auto_space_dn: bool | None = None
    # w:adjustRightInd (None = unset), kept for the round trip (#983)
    adjust_right_ind: bool | None = None
    # True when the flag is written as off (or widow control as on), which overrides the
    # style (#1000).
    keep_next_off: bool = field(default=False, repr=False)
    keep_lines_off: bool = field(default=False, repr=False)
    page_break_before_off: bool = field(default=False, repr=False)
    widow_control_explicit: bool = field(default=False, repr=False)
    # Elements without a model (w:textDirection, w:suppressLineNumbers, ...), as XML (#1000)
    kept_xml: tuple[str, ...] = field(default=(), repr=False)
    # These two take part in equality: aligning may change nothing else, and an edit that
    # leaves the document equal has no undo step (#1107).
    jc_explicit: bool = field(default=False, repr=False)
    # ``jc`` and the w:jc it was read from, written back while ``jc`` is unedited (#983).
    # ``jc`` is a side of the page, w:jc counts from where the text starts. The direction may
    # be set in another place (a style) than the alignment, so ``jc`` is worked out again
    # from the source once the two are merged (#1107).
    jc_src: tuple[str, str] | None = field(default=None, repr=False)
    # w:cnfStyle attributes (paragraph, row and cell), kept for the round trip (#792)
    cnf: dict[str, str] | None = field(default=None, repr=False, compare=False)
    chg: RevisionStamp | None = None
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)

    def align(self, jc: str) -> None:
        """Align the paragraph itself, left and right being sides of the page (#1107)."""
        self.jc = jc
        self.jc_explicit = True
        self.jc_src = None

    @property
    def style_id(self) -> str:
        return self.style

    @style_id.setter
    def style_id(self, val: str) -> None:
        self.style = str(val or "Normal")

    @property
    def num_id(self) -> str | None:
        return self.num.id if self.num else None

    @num_id.setter
    def num_id(self, val: Any) -> None:
        if val is None:
            self.num = None
        else:
            if self.num is None:
                self.num = NumberingRef(id=str(val), lvl=0)
            else:
                self.num.id = str(val)

    @property
    def num_level(self) -> int:
        return self.num.lvl if self.num else 0

    @num_level.setter
    def num_level(self, val: int) -> None:
        if self.num is not None:
            self.num.lvl = int(val)
        else:
            self.num = NumberingRef(id="0", lvl=int(val))


@dataclass
class RunProperties:
    """Character and inline run formatting properties."""

    style: str | None = None
    font: str = "Times New Roman"
    font_ea: str = "SimSun"
    font_cs: str = "Times New Roman"
    sz: float = 12.0  # pt
    sz_ea: float | None = None
    sz_cs: float | None = None
    b: bool = False
    i: bool = False
    u: str = "none"  # "none", "single", "double", "dotted", "dashed", "wave"
    color: str = "auto"  # "RRGGBB" or "auto"
    vert: str = "baseline"  # "baseline", "superscript", "subscript"
    highlight: str | None = None
    shd: ShadingProperties | None = None
    # w:rPr/w:bdr: the box Word draws around the text (Home > Font > Character Border).
    bdr: BorderProperties | None = None
    # w:eastAsianLayout (two lines in one, horizontal in vertical) and w:fitText: their
    # attributes by local name. Replaced as a whole, never changed in place.
    ea_layout: dict[str, str] | None = None
    fit_text: dict[str, str] | None = None
    # The w14 text effects by local name, as XML (models/text_effects.py).
    w14: dict[str, str] | None = None
    strike: bool = False
    dstrike: bool = False
    caps: bool = False
    small_caps: bool = False
    kern: float | None = None
    spacing: float = 0.0
    w_scale: int = 100  # w:rPr/w:w horizontal text scaling percentage (100 = normal)
    position: float = 0.0  # w:rPr/w:position vertical offset in pt (positive = raised)
    vanish: bool = False  # w:rPr/w:vanish hidden text
    # w:webHidden (None = unset) and w:rFonts/@w:hint, kept for the round trip (#958)
    web_hidden: bool | None = None
    font_hint: str | None = None
    # The w:ascii and w:hAnsi faces as read, when they are not one and the same. They are
    # written back while ``font`` is still the face they were read as (#958).
    font_src: tuple[str, str | None, str | None] | None = field(default=None, repr=False)
    # The w:rFonts attributes as read, when one is a theme font, behind the three faces they
    # were read as. Each is written back while its face is unedited (#983).
    font_theme: tuple[tuple[str | None, ...], tuple[tuple[str, str], ...]] | None = field(
        default=None, repr=False
    )
    # The w:color attributes of a theme colour or a written "auto", which overrides the style,
    # behind the colour they were read as. Written back while that is unedited (#983).
    color_src: tuple[str, tuple[tuple[str, str], ...]] | None = field(default=None, repr=False)
    # w:u/@w:color as "#RRGGBB" or "auto", None = unset: the line takes the text colour. The
    # source holds the attributes a theme colour was read from, as ``color_src`` (#1106).
    u_color: str | None = None
    u_color_src: tuple[str | None, tuple[tuple[str, str], ...]] | None = field(
        default=None, repr=False
    )
    # w:noProof, w:bCs and w:iCs, None = unset. Kept for the round trip (#983).
    no_proof: bool | None = None
    b_cs: bool | None = None
    i_cs: bool | None = None
    lang: str = "en-US"
    lang_ea: str = "zh-CN"
    lang_bidi: str | None = None  # w:lang/@w:bidi, kept for the round trip (#983)
    rtl: bool = False
    rtl_off: bool = field(default=False, repr=False)  # w:rtl written as off (#998)
    # Elements without a model (w:em, w:outline, w:shadow, w:emboss, ...), as XML. Runs that
    # differ in them stay apart (#1000).
    kept_xml: tuple[str, ...] = field(default=(), repr=False)
    link: dict[str, Any] | None = None
    ins: RevisionStamp | None = None
    del_rev: RevisionStamp | None = None
    chg: RevisionStamp | None = None
    # True when the face was set by w:rFonts, so a set "Times New Roman" / "SimSun" still
    # overrides an inherited face (the defaults above double as "unset").
    font_explicit: bool = field(default=False, repr=False, compare=False)
    font_ea_explicit: bool = field(default=False, repr=False, compare=False)
    font_cs_explicit: bool = field(default=False, repr=False, compare=False)
    w_scale_explicit: bool = field(default=False, repr=False, compare=False)
    # Part of equality, so normalize() does not join a run that takes back the style's value
    # with one that inherits it (#1000).
    spacing_explicit: bool = field(default=False, repr=False)
    position_explicit: bool = field(default=False, repr=False)
    vert_explicit: bool = field(default=False, repr=False)
    # True when w:lang set the language (val / eastAsia), so it cascades like other
    # properties even when it equals the default (#764). Part of equality, so normalize()
    # does not spread or drop a language (#983).
    lang_explicit: bool = field(default=False, repr=False)
    lang_ea_explicit: bool = field(default=False, repr=False)
    # True when w:u was set, so an explicit w:u="none" clears a style's underline (#762).
    u_explicit: bool = field(default=False, repr=False)
    # True when a toggle (strike, bold, italic, caps, ...) is explicitly off, so the run
    # clears the value inherited from a style.
    # These take part in equality so normalize() keeps such runs apart from unset neighbors.
    strike_off: bool = field(default=False, repr=False)
    dstrike_off: bool = field(default=False, repr=False)
    b_off: bool = field(default=False, repr=False)
    i_off: bool = field(default=False, repr=False)
    caps_off: bool = field(default=False, repr=False)
    small_caps_off: bool = field(default=False, repr=False)
    vanish_off: bool = field(default=False, repr=False)
    # True once sz is assigned after construction (w:sz, the font dialog, the toolbar), so an
    # explicit 12pt still overrides an inherited size — 12.0 above doubles as "unset".
    sz_explicit: bool = field(default=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_sz_tracking", True)

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        if name == "sz" and self.__dict__.get("_sz_tracking"):
            object.__setattr__(self, "sz_explicit", True)
        elif (
            name == "color" and self.w14 and "textFill" in self.w14 and "_sz_tracking" in vars(self)
        ):
            # w14:textFill would win over a colour chosen now, in Word and here.
            rest = {k: v for k, v in self.w14.items() if k != "textFill"}
            object.__setattr__(self, "w14", rest or None)

    @property
    def bold(self) -> bool:
        return self.b

    @bold.setter
    def bold(self, val: bool) -> None:
        self.b = bool(val)

    @property
    def italic(self) -> bool:
        return self.i

    @italic.setter
    def italic(self, val: bool) -> None:
        self.i = bool(val)

    @property
    def underline(self) -> str:
        return self.u

    @underline.setter
    def underline(self, val: str | None) -> None:
        self.u = str(val or "none")

    @property
    def vert_align(self) -> str:
        return self.vert

    @vert_align.setter
    def vert_align(self, val: str | None) -> None:
        self.vert = str(val or "baseline")

    @property
    def font_family(self) -> str:
        return self.font

    @font_family.setter
    def font_family(self, val: str) -> None:
        self.font = str(val or "Times New Roman")

    @property
    def font_size(self) -> float:
        return self.sz

    @font_size.setter
    def font_size(self, val: float) -> None:
        self.sz = float(val)


@dataclass
class BorderProperties:
    """Table / Cell border properties."""

    val: str = "none"  # "none", "single", "double", etc.
    sz: float = 0.5  # pt
    color: str = "auto"
    space: float = 0.0
    # w:shadow and w:frame; page borders are painted with their shadow (#1047)
    shadow: bool = False
    frame: bool = False


@dataclass
class ShadingProperties:
    """Background shading (w:shd) of a table cell, paragraph or run."""

    val: str = "clear"
    color: str = "auto"
    fill: str = "auto"
    # Theme attributes (themeFill, themeFillTint, ...) kept verbatim for round-trip.
    theme_attrs: dict[str, str] = field(default_factory=dict)
    # True when w:shd was written, so one that only resets the shading is kept (#957)
    explicit: bool = field(default=False, repr=False, compare=False)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def effective_fill(self) -> str | None:
        """Painted background as ``#RRGGBB``, or None when the shading is transparent.

        ``clear`` shows the fill, ``solid`` the pattern colour, and ``pctN`` blends the
        pattern colour over the fill by N percent (auto pattern = black, auto fill = white).
        Other patterns are approximated by their fill.
        """
        val = (self.val or "clear").lower()
        if val in ("nil", "none"):
            return None
        fill = _hex_or_none(self.fill)
        if val == "clear":
            return fill
        pattern = _hex_or_none(self.color) or "#000000"
        if val == "solid":
            return pattern
        if val.startswith("pct"):
            try:
                pct = max(0.0, min(100.0, float(val[3:]))) / 100.0
            except ValueError:
                return fill
            return _blend(pattern, fill or "#FFFFFF", pct)
        return fill

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)


def _hex_or_none(value: str | None) -> str | None:
    if not value or value.lower() == "auto":
        return None
    v = value.lstrip("#")
    if len(v) != 6:
        return None
    try:
        int(v, 16)
    except ValueError:
        return None
    return f"#{v.upper()}"


def _blend(top: str, base: str, amount: float) -> str:
    t = [int(top[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(base[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(bc + (tc - bc) * amount) for tc, bc in zip(t, b)]
    return "#" + "".join(f"{c:02X}" for c in mixed)


def is_dark_color(hex_color: str | None) -> bool:
    """True when ``#RRGGBB`` is dark enough that automatic text turns white (Word rule)."""
    h = _hex_or_none(hex_color)
    if h is None:
        return False
    r, g, b = (int(h[i : i + 2], 16) for i in (1, 3, 5))
    return r + 2 * g + b < 255  # [MS-OI29500] 2.1.60 (#1160)


@dataclass
class TableProperties:
    """Table layout and formatting properties."""

    style: str = "TableNormal"
    jc: str = "left"  # "left", "center", "right"
    jc_explicit: bool = field(default=False, repr=False, compare=False)
    w: float = 0.0
    w_type: str = "auto"  # "auto", "dxa", "pct"
    # True when w:tblW was written, so a zero ("auto") width survives the round trip (#957)
    w_explicit: bool = field(default=False, repr=False, compare=False)
    ind: float | None = None  # w:tblInd (pt); None = inherit from table style
    borders: dict[str, BorderProperties] = field(default_factory=dict)
    shd: ShadingProperties = field(default_factory=ShadingProperties)
    look: dict[str, bool] = field(default_factory=dict)
    # w:tblLook attributes as read, written back while ``look`` is unedited (#793)
    look_src: dict[str, str] | None = field(default=None, repr=False, compare=False)
    row_band: int = 1
    col_band: int = 1
    cell_mar: dict[str, float] = field(
        default_factory=lambda: {"t": 0.0, "b": 0.0, "l": 5.4, "r": 5.4}
    )
    cell_mar_explicit: bool = field(default=False, repr=False, compare=False)
    cell_spacing: float = 0.0  # w:tblCellSpacing (pt); 0 = none
    bidi_visual: bool | None = None  # w:bidiVisual: columns run right to left; None = unset
    # w:tblCaption and other elements without a model, as XML (#998)
    kept_xml: tuple[str, ...] = field(default=(), repr=False)
    layout: str = "autofit"  # w:tblLayout: "autofit" or "fixed"
    # w:tblpPr attributes by local name (tblpX, vertAnchor, leftFromText, ...); None when
    # the table flows with the text. Distances and offsets stay in twips as in the file.
    tblp: dict[str, str] | None = None
    overlap: str = ""  # w:tblOverlap: "never" keeps floating tables apart; "" = unset
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)


@dataclass
class RowProperties:
    """Table row formatting properties."""

    h: float | None = None
    h_rule: str = "auto"  # "auto", "exact", "atLeast"
    tbl_header: bool = False
    cant_split: bool = False
    grid_before: int = 0
    grid_after: int = 0
    # w:wBefore / w:wAfter: width of the columns skipped by grid_before / grid_after (pt,
    # fiftieths of a percent for "pct"); None = not written (#927)
    w_before: float | None = None
    w_before_type: str = "dxa"
    w_after: float | None = None
    w_after_type: str = "dxa"
    # w:ins / w:del of the row itself: Track Changes added or removed the row (#1174)
    ins: RevisionStamp | None = None
    del_rev: RevisionStamp | None = None
    cnf: dict[str, str] | None = field(default=None, repr=False, compare=False)
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)


@dataclass
class CellProperties:
    """Table cell formatting properties."""

    w: float = 0.0
    w_type: str = "dxa"
    # True when w:tcW was written, so a zero ("auto") width survives the round trip (#927)
    w_explicit: bool = field(default=False, repr=False, compare=False)
    grid_span: int = 1
    v_merge: str | None = None  # "restart", "continue", None
    v_align: str = "top"  # "top", "center", "bottom"
    v_align_explicit: bool = field(default=False, repr=False, compare=False)
    borders: dict[str, BorderProperties] = field(default_factory=dict)
    shd: ShadingProperties = field(default_factory=ShadingProperties)
    tc_mar: dict[str, float] = field(default_factory=dict)
    # w:noWrap and w:hideMark, None = unset. Kept for the round trip (#957).
    no_wrap: bool | None = None
    hide_mark: bool | None = None
    text_direction: str | None = None  # w:textDirection, None = unset (#998)
    cnf: dict[str, str] | None = field(default=None, repr=False, compare=False)
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)

    @property
    def span(self) -> int:
        return self.grid_span

    @span.setter
    def span(self, val: int) -> None:
        self.grid_span = int(val)
