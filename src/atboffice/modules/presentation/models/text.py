# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text and typography models for Lectern presentations."""

from __future__ import annotations

import copy
import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any

from atboffice.drawing.effect_list import effects_from_dict


@dataclass
class BulletInfo:
    """Bullet formatting for paragraphs."""

    type: str = "none"  # "none", "char", "auto", "num", "blip"
    char: str = "•"
    color: str | None = None
    scheme: str | None = None
    start: int = 1
    # What the file said about the bullet when it read as this one (io.source_bullets).
    src: dict[str, Any] | None = field(default=None, repr=False, compare=False)
    # The picture of a "blip" bullet (io.picture_bullets).
    pic: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"t": self.type}
        if self.type == "blip" and self.pic:
            d["pic"] = dict(self.pic)
        if self.type == "char":
            d["ch"] = self.char
        if self.type in ("auto", "num"):
            if self.scheme:
                d["scheme"] = self.scheme
            if self.start != 1:
                d["start"] = self.start
        if self.color:
            d["c"] = self.color
        if self.src:
            d["src"] = dict(self.src)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> BulletInfo:
        if not data:
            return cls(type="none")
        t = data.get("t", "none")
        ch = data.get("ch", "•")
        c = data.get("c")
        scheme = data.get("scheme")
        try:
            start = int(data.get("start", 1))
        except (TypeError, ValueError):
            start = 1
        pic = data.get("pic") if t == "blip" else None
        return cls(
            type=t,
            char=ch,
            color=c,
            scheme=scheme,
            start=start,
            src=data.get("src"),
            pic=dict(pic) if isinstance(pic, dict) else None,
        )


@dataclass
class TextStyleLevel:
    """Paragraph and character formatting defaults for an outline level."""

    algn: str = "l"  # "l", "ctr", "r", "just"
    mar_l: float = 0.0
    indent: float = 0.0
    ln_spc: float = 1.0  # Percentage or multiple
    spc_bef: float = 0.0
    spc_aft: float = 0.0
    bullet: BulletInfo = field(default_factory=BulletInfo)
    r_pr: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "algn": self.algn,
            "marL": self.mar_l,
            "indent": self.indent,
            "lnSpc": {"pct": int(self.ln_spc * 100)},
            "spcBef": {"pct": int(self.spc_bef * 100)},
            "spcAft": {"pct": int(self.spc_aft * 100)},
            "bu": self.bullet.to_dict(),
            "rPr": dict(self.r_pr),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TextStyleLevel:
        if not data:
            return cls()
        ln_obj = data.get("lnSpc")
        ln_pct = ln_obj.get("pct", 100) if isinstance(ln_obj, dict) else 100
        bef_obj = data.get("spcBef")
        bef_pct = bef_obj.get("pct", 0) if isinstance(bef_obj, dict) else 0
        aft_obj = data.get("spcAft")
        aft_pct = aft_obj.get("pct", 0) if isinstance(aft_obj, dict) else 0
        return cls(
            algn=data.get("algn", "l"),
            mar_l=float(data.get("marL", 0.0)),
            indent=float(data.get("indent", 0.0)),
            ln_spc=ln_pct / 100.0,
            spc_bef=bef_pct / 100.0,
            spc_aft=aft_pct / 100.0,
            bullet=BulletInfo.from_dict(data.get("bu")),
            r_pr=dict(data.get("rPr", {})),
        )


# Default text formatting for PowerPoint 2003 master
BODY_BULLETS = ["•", "–", "•", "–", "»", "•", "•", "•", "•"]
BODY_SIZES = [32.0, 28.0, 24.0, 20.0, 20.0, 20.0, 20.0, 20.0, 20.0]
BODY_MARL = [27.0, 58.5, 90.0, 126.0, 162.0, 198.0, 234.0, 270.0, 306.0]
BODY_INDENT = [-27.0, -22.5, -18.0, -18.0, -18.0, -18.0, -18.0, -18.0, -18.0]


def get_default_title_style() -> list[TextStyleLevel]:
    return [
        TextStyleLevel(
            algn="ctr",
            mar_l=0.0,
            indent=0.0,
            ln_spc=1.0,
            spc_bef=0.0,
            spc_aft=0.0,
            bullet=BulletInfo(type="none"),
            r_pr={"font": "+mj", "sz": 44.0, "color": "tx2"},
        )
    ]


def get_default_body_styles() -> list[TextStyleLevel]:
    styles: list[TextStyleLevel] = []
    for i in range(9):
        styles.append(
            TextStyleLevel(
                algn="l",
                mar_l=BODY_MARL[i],
                indent=BODY_INDENT[i],
                ln_spc=1.0,
                spc_bef=0.2,
                spc_aft=0.0,
                bullet=BulletInfo(type="char", char=BODY_BULLETS[i]),
                r_pr={"font": "+mn", "sz": BODY_SIZES[i], "color": "tx1"},
            )
        )
    return styles


def get_default_other_styles() -> list[TextStyleLevel]:
    styles: list[TextStyleLevel] = []
    for i in range(9):
        styles.append(
            TextStyleLevel(
                algn="l",
                mar_l=float(i * 36),
                indent=0.0,
                ln_spc=1.0,
                spc_bef=0.0,
                spc_aft=0.0,
                bullet=BulletInfo(type="none"),
                r_pr={"font": "+mn", "sz": 18.0, "color": "tx1"},
            )
        )
    return styles


@dataclass
class TextRun:
    """Individual formatted span of text within a paragraph."""

    text: str = ""
    font: str | None = None
    font_ea: str | None = None
    size: float | None = None
    color: str | None = None
    # How opaque the plain ``color`` is (a:solidFill a:alpha, 0..1). Whatever gives the run
    # another colour sets it back to 1.
    alpha: float = 1.0
    bold: bool = False
    # a:rPr b="0": the run itself says it is not bold, whatever its style or table says.
    bold_off: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    field: str | None = None  # "dt", "sldNum", "ftr"
    link: str | None = None
    baseline: int = 0
    shadow: bool = False
    # Proofing language tag (a:rPr lang), e.g. "fr-FR"; None writes the default.
    lang: str | None = None
    # a:rPr cap: "all" (shown in capitals), "small" (small capitals), "none" (set to
    # none on the run itself, so no inherited cap applies); None when unset.
    cap: str | None = None
    # a:rPr spc: extra space after each character, in points; None when unset.
    spc: float | None = None
    # a:rPr u when not a plain single line ("heavy", "dbl", "dotted", ...), and the
    # a:uLn compound line type ("dbl", "thickThin", "thinThick", "tri"); "" when unset.
    u_style: str = ""
    u_cmpd: str = ""
    # a:rPr a:gradFill text fill: {"stops": [[pos 0..1, colour], ...], "ang": degrees}.
    # ``color`` then holds a representative stop for places that paint one colour.
    # Picture-filled text (a:blipFill) has a "pic" there as well: {"media": key, "xml": markup}.
    # See-through stops, paths and tiling are there too: see io.text_gradient_fill.
    grad: dict[str, Any] | None = None
    # a:rPr a:ln glyph outline: {"w": width in points, "color": colour token or hex}, and
    # where the file says so "alpha" (0..1), "cap", "dash" and "join" as DrawingML names them,
    # and "lim", the limit it gives a "miter" ("" for none).
    # {"none": True} is a:noFill: text that says it has no outline.
    outline: dict[str, Any] | None = None
    # The run's ``a:outerShdw`` (a models.shape.Shadow); None keeps the default drop shadow.
    shadow_fx: Any = dataclasses.field(default=None, compare=False)
    # The other effects of the run (glow, reflection, ...) as markup by element name; they
    # are kept for saving and not drawn. See atboffice.drawing.effect_list.
    effects: dict[str, str] | None = None
    # OfficeMathItem when this run is an OMML math zone (text holds its linear form).
    math: Any = dataclasses.field(default=None, repr=False, compare=False)
    # The font the run took from its layout, master or theme on load. While ``font`` is still
    # that one, saving the slide leaves it out, so the text keeps following the theme (#1042).
    # Not in to_dict(): a copy pasted elsewhere would inherit another font.
    font_inherited: str | None = dataclasses.field(default=None, repr=False, compare=False)
    # The size the run took from its layout, master or presentation on load. While ``size`` is
    # still that one, saving writes no size, so the text keeps following its styles (#1142),
    # and WordArt text (a:bodyPr fromWordArt) keeps filling its warp (#1119).
    size_inherited: float | None = dataclasses.field(default=None, repr=False, compare=False)
    # What the inherited size belongs to (``inherited_size_source``): text moved to another
    # placeholder or level would inherit another one, so there its size is written. Not in
    # to_dict(), as with ``font_inherited``.
    size_source: str | None = dataclasses.field(default=None, repr=False, compare=False)
    # The a:cs typeface that came with the a:latin of the run, "" for none (#1332). It is
    # written while ``font`` is still ``cs_latin``; a run with another font gets one for both.
    font_cs: str = dataclasses.field(default="", repr=False, compare=False)
    cs_latin: str | None = dataclasses.field(default=None, repr=False, compare=False)

    @property
    def fills_warp(self) -> bool:
        """True while a run of ``fromWordArt`` text has no size of its own."""
        return self.size is None or self.size == self.size_inherited

    @property
    def equation(self) -> Any | None:
        """The run's formula, or None once its text was edited and no longer says the same."""
        if self.math is None or not hasattr(self.math, "nodes"):
            return None
        from atboffice.modules.writer.models.math_linear import nodes_to_linear

        same = self.text in (self.math.plain_text(), nodes_to_linear(self.math.nodes))
        return self.math if same else None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"t": self.text}
        if self.font:
            d["font"] = self.font
        if self.font_ea:
            d["fontEA"] = self.font_ea
        if self.cs_latin:
            d["cs"] = [self.cs_latin, self.font_cs]
        if self.size is not None:
            d["sz"] = self.size
            if self.size == self.size_inherited:
                d["szInherited"] = True
        if self.color:
            d["color"] = self.color
            if self.alpha != 1.0:
                d["a"] = self.alpha
        if self.bold:
            d["b"] = True
        elif self.bold_off:
            d["bOff"] = True
        if self.italic:
            d["i"] = True
        if self.underline:
            d["u"] = True
            if self.u_style:
                d["uStyle"] = self.u_style
            if self.u_cmpd:
                d["uCmpd"] = self.u_cmpd
        if self.strike:
            d["strike"] = True
        if self.field:
            d["fld"] = self.field
        if self.link:
            d["link"] = self.link
        if self.baseline != 0:
            d["base"] = self.baseline
        if self.lang:
            d["lang"] = self.lang
        if self.cap:
            d["cap"] = self.cap
        if self.spc is not None:
            d["spc"] = self.spc
        if self.grad:
            d["grad"] = {
                "stops": [list(st) for st in self.grad.get("stops", [])],
                "ang": self.grad.get("ang", 0.0),
            }
            for key in ("alphas", "path", "focus", "tile", "xml"):
                if self.grad.get(key):
                    d["grad"][key] = copy.copy(self.grad[key])
            if self.grad.get("pic"):
                d["grad"]["pic"] = dict(self.grad["pic"])
        if self.outline:
            d["ln"] = dict(self.outline)
        if self.shadow:
            d["shd"] = True
            if self.shadow_fx is not None:
                d["shdFx"] = self.shadow_fx.to_dict()
        if self.effects:
            d["fx"] = dict(self.effects)
        if self.equation is not None:
            d["math"] = _math_to_xml(self.math)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TextRun:
        if not data:
            return cls()
        size = float(data["sz"]) if "sz" in data and data["sz"] is not None else None
        cs = data.get("cs")
        cs_latin, font_cs = map(str, cs) if isinstance(cs, list) and len(cs) == 2 else (None, "")
        return cls(
            text=str(data.get("t", "")),
            font=data.get("font"),
            font_ea=data.get("fontEA"),
            font_cs=font_cs,
            cs_latin=cs_latin,
            size=size,
            size_inherited=size if data.get("szInherited") else None,
            color=data.get("color"),
            alpha=_opacity(data.get("a")),
            bold=bool(data.get("b", False)),
            bold_off=bool(data.get("bOff", False)),
            italic=bool(data.get("i", False)),
            underline=bool(data.get("u", False)),
            strike=bool(data.get("strike", False)),
            field=data.get("fld"),
            link=data.get("link"),
            baseline=int(data.get("base", 0)),
            shadow=bool(data.get("shd", data.get("shadow", False))),
            lang=str(data["lang"]) if data.get("lang") else None,
            cap=str(data["cap"]) if data.get("cap") in ("all", "small", "none") else None,
            spc=float(data["spc"]) if data.get("spc") is not None else None,
            u_style=str(data.get("uStyle") or ""),
            u_cmpd=str(data.get("uCmpd") or ""),
            grad=grad_from_dict(data.get("grad")),
            outline=outline_from_dict(data.get("ln")),
            shadow_fx=_shadow_from_dict(data.get("shdFx")),
            effects=effects_from_dict(data.get("fx")),
            math=_math_from_xml(data.get("math"), data.get("sz")),
        )


def inherited_size_source(placeholder: Any | None, level: int) -> str:
    """Names the styles that text of ``level`` in ``placeholder`` (None: a plain shape) has."""
    where = f"{placeholder.type}:{placeholder.idx}" if placeholder is not None else ""
    return f"{where}:{level}"


def _opacity(value: Any) -> float:
    try:
        opacity = float(1.0 if value is None else value)
    except (TypeError, ValueError):
        return 1.0
    return opacity if 0.0 <= opacity <= 1.0 else 1.0


def _math_to_xml(item: Any) -> str:
    from atboffice.modules.writer.models.omml import serialize_omml
    from atboffice.vfs import etree as ET

    return str(ET.tostring(serialize_omml(item), encoding="unicode"))


def _math_from_xml(xml: Any, size: Any) -> Any | None:
    if not xml:
        return None
    from atboffice.modules.writer.models.omml import parse_omml

    item = parse_omml(str(xml))
    if size:
        item.font_size = float(size)
    return item


#: The words a run outline may use, as ``a:ln`` has them.
OUTLINE_CHOICES: dict[str, tuple[str, ...]] = {
    "cap": ("rnd", "sq", "flat"),
    "dash": (
        "solid",
        "dot",
        "dash",
        "lgDash",
        "dashDot",
        "lgDashDot",
        "lgDashDotDot",
        "sysDash",
        "sysDot",
        "sysDashDot",
        "sysDashDotDot",
    ),
    "join": ("round", "bevel", "miter"),
}


def outline_from_dict(data: Any) -> dict[str, Any] | None:
    """Validate a run outline dict (see ``TextRun.outline``), or None."""
    if not isinstance(data, dict) or not (data.get("color") or data.get("none")):
        return None
    try:
        width = float(0.75 if data.get("w") is None else data["w"])
    except (TypeError, ValueError):
        width = 0.75
    outline: dict[str, Any] = {"w": max(0.0, width)}
    if data.get("none"):
        outline["none"] = True
    else:
        outline["color"] = str(data["color"])
        try:
            alpha = float(data.get("alpha", 1.0))
        except (TypeError, ValueError):
            alpha = 1.0
        if 0.0 <= alpha < 1.0:
            outline["alpha"] = alpha
    for key, allowed in OUTLINE_CHOICES.items():
        if data.get(key) in allowed:
            outline[key] = data[key]
    if outline.get("join") == "miter" and isinstance(data.get("lim"), str):
        outline["lim"] = data["lim"]
    return outline


def drawn_outline(run: Any) -> dict[str, Any] | None:
    """The outline of ``run`` when there is one to see."""
    outline = run.outline
    return outline if outline and outline.get("color") and not outline.get("none") else None


def grad_from_dict(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    stops: list[list[Any]] = []
    for st in data.get("stops") or []:
        try:
            stops.append([float(st[0]), str(st[1])])
        except (TypeError, ValueError, IndexError):
            continue
    if len(stops) < 2:
        return None
    try:
        ang = float(data.get("ang", 0.0) or 0.0)
    except (TypeError, ValueError):
        ang = 0.0
    from atboffice.modules.presentation.io.text_gradient_fill import details_from_dict

    grad: dict[str, Any] = {"stops": stops, "ang": ang, **details_from_dict(data, len(stops))}
    pic = data.get("pic")
    if isinstance(pic, dict) and pic.get("media") and pic.get("xml"):
        grad["pic"] = {"media": str(pic["media"]), "xml": str(pic["xml"])}
    return grad


def grad_mid_color(grad: dict[str, Any] | None) -> str | None:
    """Return the stop colour in the middle of a run gradient.

    Used as the run's plain colour, so tools that cannot paint a gradient
    (outline, search highlight, export to formats without text gradients)
    still show a colour from the fill.
    """
    if not grad:
        return None
    stops = grad.get("stops") or []
    if not stops:
        return None
    return str(stops[len(stops) // 2][1])


def _shadow_from_dict(data: Any) -> Any:
    if not isinstance(data, dict):
        return None
    from atboffice.modules.presentation.models.shape import Shadow

    return Shadow.from_dict(data)


Run = TextRun


TAB_ALIGNMENTS = ("l", "ctr", "r", "dec")


@dataclass(frozen=True)
class TabStop:
    """A paragraph's tab stop: ``pos_pt`` points from the edge of the text box."""

    pos_pt: float
    algn: str = "l"  # "l", "ctr", "r", "dec"

    def to_dict(self) -> dict[str, Any]:
        return {"pos": self.pos_pt, "algn": self.algn}

    @classmethod
    def from_dict(cls, data: Any) -> TabStop | None:
        """The tab stop ``data`` describes, or None when it has no usable position."""
        if not isinstance(data, dict):
            return None
        try:
            pos = float(data["pos"])
        except (KeyError, TypeError, ValueError):
            return None
        algn = data.get("algn")
        return cls(pos, algn if algn in TAB_ALIGNMENTS else "l") if math.isfinite(pos) else None


@dataclass
class Paragraph:
    """Paragraph with an outline level (0-8), properties, and runs."""

    level: int = 0
    props: dict[str, Any] = field(default_factory=dict)
    runs: list[TextRun] = field(default_factory=list)
    end_props: dict[str, Any] = field(default_factory=dict)

    @property
    def rtl(self) -> bool | None:
        """Whether the paragraph runs right to left; None when the file leaves it open.

        Kept in ``props["rtl"]``, so it goes wherever the paragraph's formatting goes.
        """
        value = self.props.get("rtl")
        return None if value is None else bool(value)

    @rtl.setter
    def rtl(self, value: bool | None) -> None:
        if value is None:
            self.props.pop("rtl", None)
        else:
            self.props["rtl"] = bool(value)

    @property
    def tab_stops(self) -> list[TabStop]:
        """The paragraph's own or inherited tab stops, kept in ``props["tabLst"]``."""
        stops = (TabStop.from_dict(d) for d in self.props.get("tabLst") or [])
        return [s for s in stops if s is not None]

    @tab_stops.setter
    def tab_stops(self, stops: list[TabStop]) -> None:
        self.props["tabLst"] = [s.to_dict() for s in stops]

    @property
    def plain_text(self) -> str:
        return "".join(r.text for r in self.runs)

    def to_plain_text(self) -> str:
        return self.plain_text

    def to_dict(self) -> dict[str, Any]:
        return {
            "lvl": self.level,
            "pp": dict(self.props),
            "rs": [r.to_dict() for r in self.runs],
            "end": dict(self.end_props),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Paragraph:
        if not data:
            return cls()
        return cls(
            level=int(data.get("lvl", 0)),
            props=dict(data.get("pp", {})),
            runs=[TextRun.from_dict(r) for r in data.get("rs", [])],
            end_props=dict(data.get("end", {})),
        )


@dataclass
class TextBody:
    """Text container for shapes and placeholders."""

    anchor: str = "t"  # "t", "ctr", "b"
    anchor_ctr: bool = False
    wrap: bool = True
    autofit: str = "none"  # "none", "norm", "shape"
    insets: tuple[float, float, float, float] = (7.2, 3.6, 7.2, 3.6)  # left, top, right, bottom pt
    paragraphs: list[Paragraph] = field(default_factory=list)
    # a:bodyPr vert: "eaVert", "vert", "vert270", "wordArtVert", ...; None is horizontal.
    # "horz" is kept only where it overrides a vertical layout.
    vert: str | None = None
    # a:bodyPr rot: degrees the text is turned against its shape, clockwise; None when unset.
    body_rot: float | None = None
    # a:bodyPr upright: the text stays level however the shape is turned (#1304); None when unset.
    upright: bool | None = None
    font_scale: float = 1.0  # Dynamic font scale factor (AutoFit)
    ln_spc_reduction: float = 0.0  # Line spacing reduction factor (AutoFit)
    has_explicit_font_scale: bool = False
    # The file says a:noAutofit, so with ``autofit`` "none" the layout's fitting does not apply.
    no_autofit: bool = False
    # Which of ``insets`` the file states; the others come from the layout and master.
    own_insets: tuple[bool, bool, bool, bool] = dataclasses.field(
        default=(False, False, False, False), repr=False, compare=False
    )
    cols: int = 1
    col_gap: float = 0.0
    rtl_col: bool = False
    # The shape's own bodyPr sets numCol, so a layout's columns are not inherited
    # (numCol="1" on a slide over a two-column layout).
    has_explicit_cols: bool = False
    # a:prstTxWarp: preset name ("textArchUp", ...) and its guide values.
    warp: str | None = None
    warp_adj: dict[str, float] = field(default_factory=dict)
    # The file says prstTxWarp "textNoShape": no warp, kept for saving (#1168).
    says_no_warp: bool = False
    # a:bodyPr fromWordArt: text without a size of its own fills the shape.
    from_wordart: bool = False
    # a:bodyPr a:scene3d and a:sp3d, the 3-D look of the text itself: as Shape.scene3d.
    scene3d: dict[str, Any] | None = None
    # Edit-view prompt for an empty placeholder: the run style it inherits from
    # layout/master, plus the layout's custom prompt text when it has one.
    # Transient — never serialized, so saving a file is unaffected.
    prompt_run: TextRun | None = field(default=None, repr=False, compare=False)
    # The p:txBody of loaded WordArt and the values it was read as (io.source_text, #1367).
    source: tuple[str, dict[str, Any]] | None = field(default=None, repr=False, compare=False)

    def turn_in_shape(self, flip_v: bool = False) -> float:
        """Degrees to turn the text by when it is painted into its shape (#1167).

        A vertical flip turns the text half round in PowerPoint. Files that keep it upright
        say ``rot="10800000"``, so the two are taken together. Without a rotation of its own
        the text is painted level.
        """
        if not self.body_rot:
            return 0.0
        return (self.body_rot + (180.0 if flip_v else 0.0)) % 360.0

    @property
    def columns(self) -> int:
        return self.cols

    @columns.setter
    def columns(self, value: int) -> None:
        self.cols = int(value)

    @property
    def plain_text(self) -> str:
        return "\n".join(p.plain_text for p in self.paragraphs)

    def to_plain_text(self) -> str:
        return self.plain_text

    def is_empty(self) -> bool:
        return not self.paragraphs or all(len(p.plain_text) == 0 for p in self.paragraphs)

    def set_plain_text(self, text: str) -> None:
        lines = str(text).split("\n")
        self.paragraphs = [
            Paragraph(level=0, runs=[TextRun(text=line)] if line else []) for line in lines
        ]

    @classmethod
    def create_empty(cls) -> TextBody:
        return cls(paragraphs=[Paragraph(level=0, runs=[])])

    @classmethod
    def from_plain_text(cls, text: str, anchor: str = "t", wrap: bool = True) -> TextBody:
        tb = cls(anchor=anchor, wrap=wrap)
        tb.set_plain_text(text)
        return tb

    @classmethod
    def from_text(cls, text: str, anchor: str = "t", wrap: bool = True) -> TextBody:
        """Alias for from_plain_text."""
        return cls.from_plain_text(text, anchor=anchor, wrap=wrap)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "anchor": self.anchor,
            "wrap": self.wrap,
            "autofit": self.autofit,
            "ins": list(self.insets),
            "ps": [p.to_dict() for p in self.paragraphs],
        }
        if self.anchor_ctr:
            d["anchorCtr"] = True
        if self.has_explicit_font_scale:
            d["hasExplicitFontScale"] = True
        if self.no_autofit:
            d["noAutofit"] = True
        if abs(self.font_scale - 1.0) > 0.001:
            d["fontScale"] = self.font_scale
        if self.ln_spc_reduction > 0.001:
            d["lnSpcReduction"] = self.ln_spc_reduction
        if self.vert:
            d["vert"] = self.vert
        if self.body_rot is not None:
            d["bodyRot"] = self.body_rot
        if self.upright is not None:
            d["upright"] = self.upright
        if self.cols > 1:
            d["cols"] = self.cols
        if self.col_gap > 0.001:
            d["colGap"] = self.col_gap
        if self.rtl_col:
            d["rtlCol"] = True
        if self.has_explicit_cols:
            d["explicitCols"] = True
        if self.warp:
            d["warp"] = self.warp
            if self.warp_adj:
                d["warpAdj"] = dict(self.warp_adj)
        elif self.says_no_warp:
            d["noWarp"] = True
        if self.from_wordart:
            d["fromWordArt"] = True
        if self.scene3d:
            d["scene3d"] = dict(self.scene3d)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TextBody:
        if not data:
            return cls.create_empty()
        ins = tuple(data.get("ins", [7.2, 3.6, 7.2, 3.6]))
        font_scale = float(data.get("fontScale", 1.0))
        ln_spc_red = float(data.get("lnSpcReduction", 0.0))
        anchor_ctr = bool(data.get("anchorCtr", False))
        has_explicit_fs = bool(data.get("hasExplicitFontScale", "fontScale" in data))
        cols = int(data.get("cols", data.get("columns", 1)))
        col_gap = float(data.get("colGap", data.get("col_gap", 0.0)))
        rtl_col = bool(data.get("rtlCol", data.get("rtl_col", False)))
        return cls(
            anchor=data.get("anchor", "t"),
            anchor_ctr=anchor_ctr,
            wrap=bool(data.get("wrap", True)),
            autofit=data.get("autofit", "none"),
            insets=(float(ins[0]), float(ins[1]), float(ins[2]), float(ins[3])),
            paragraphs=[Paragraph.from_dict(p) for p in data.get("ps", [])],
            vert=data.get("vert"),
            body_rot=float(data["bodyRot"]) if data.get("bodyRot") is not None else None,
            upright=bool(data["upright"]) if data.get("upright") is not None else None,
            font_scale=font_scale,
            ln_spc_reduction=ln_spc_red,
            has_explicit_font_scale=has_explicit_fs,
            no_autofit=bool(data.get("noAutofit", False)),
            cols=cols,
            col_gap=col_gap,
            rtl_col=rtl_col,
            has_explicit_cols=bool(data.get("explicitCols", False)),
            warp=data.get("warp") or None,
            warp_adj={str(k): float(v) for k, v in (data.get("warpAdj") or {}).items()},
            says_no_warp=bool(data.get("noWarp", False)),
            from_wordart=bool(data.get("fromWordArt", False)),
            scene3d=dict(data["scene3d"]) if isinstance(data.get("scene3d"), dict) else None,
        )
