# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shape, line, fill, shadow and geometry models for Lectern."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from atboffice.drawing.effect_list import effects_from_dict
from atboffice.drawing.gradient_markup import clean_gradient
from atboffice.drawing.picture_effects import clean_effects, has_effects
from atboffice.drawing.picture_tile import clean_tile
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.text import TextBody


def glow_radius(glow: dict[str, Any]) -> float:
    """The radius of a shape's glow in points; 4 for a glow that does not name one."""
    radius = glow.get("rad")
    return 4.0 if radius is None else max(0.0, float(radius))


#: The values of ``flip`` on a gradient or a tiled picture (``ST_TileFlipMode``).
TILE_FLIPS = ("none", "x", "y", "xy")


@dataclass
class Fill:
    """Shape fill style."""

    type: str = "solid"  # "none", "solid", "grad", "patt"
    color: str = "accent1"
    alpha: float = 1.0
    stops: list[dict[str, Any]] = field(default_factory=list)  # [{"p": 0.0, "c": "#FFF", "a": 1.0}]
    angle: float = 90.0
    path: str = "lin"  # "lin", "circle", "rect", "shape"
    fill_to_rect: tuple[float, float, float, float] | None = None
    pattern: str = ""
    fg: str = ""
    bg: str = ""
    bg_alpha: float = 1.0
    image_path: str = ""
    tile: bool = False
    # Attributes of a loaded a:tile (offset, scale, flip, alignment); None for a new fill.
    tile_attrs: dict[str, str] | None = None
    # The children of a loaded a:blip (recolouring, extensions) but its opacity, as markup.
    blip_effects: str = ""
    # Cropped edges (l, t, r, b) of a loaded a:srcRect as fractions; None for a new fill.
    src_rect: tuple[float, float, float, float] | None = None
    image_bytes: bytes | None = field(default=None, repr=False, compare=False)
    # False (rotWithShape="0"): a gradient keeps its direction when the shape is flipped.
    rot_with_shape: bool = True
    # a:tileRect (l, t, r, b as fractions) and "flip" of a loaded gradient; None without them.
    tile_rect: tuple[float, float, float, float] | None = None
    tile_flip: str | None = None

    @classmethod
    def none(cls) -> Fill:
        return cls(type="none", color="")

    @classmethod
    def solid(cls, color: str, alpha: float = 1.0) -> Fill:
        return cls(type="solid", color=color, alpha=alpha)

    @classmethod
    def gradient(
        cls,
        stops: list[dict[str, Any]],
        angle: float = 90.0,
        path: str = "lin",
        fill_to_rect: tuple[float, float, float, float] | None = None,
    ) -> Fill:
        return cls(type="grad", stops=stops, angle=angle, path=path, fill_to_rect=fill_to_rect)

    @classmethod
    def pattern_fill(cls, prst: str, fg: str, bg: str, bg_alpha: float = 1.0) -> Fill:
        return cls(type="patt", pattern=prst, fg=fg, bg=bg, bg_alpha=bg_alpha)

    @classmethod
    def image_fill(
        cls, image_path: str, tile: bool = False, image_bytes: bytes | None = None
    ) -> Fill:
        return cls(type="img", image_path=image_path, tile=tile, image_bytes=image_bytes)

    @property
    def alters_picture(self) -> bool:
        """True when the picture is shown recoloured or cropped."""
        return has_effects(self.blip_effects) or any(self.src_rect or ())

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"t": self.type}
        if self.type == "solid":
            d["c"] = self.color
            if self.alpha != 1.0:
                d["a"] = self.alpha
        elif self.type == "grad":
            d["stops"] = copy.deepcopy(self.stops)
            d["ang"] = self.angle
            d["path"] = self.path
            if self.fill_to_rect is not None:
                d["fill_to_rect"] = list(self.fill_to_rect)
            if not self.rot_with_shape:
                d["rot_with_shape"] = False
            if self.tile_rect is not None:
                d["tile_rect"] = list(self.tile_rect)
            if self.tile_flip is not None:
                d["tile_flip"] = self.tile_flip
        elif self.type == "patt":
            d["prst"] = self.pattern
            d["fg"] = self.fg
            d["bg"] = self.bg
            if self.bg_alpha != 1.0:
                d["bg_a"] = self.bg_alpha
        elif self.type == "img":
            d["image_path"] = self.image_path
            d["media"] = self.image_path
            d["tile"] = self.tile
            if self.tile_attrs is not None:
                d["tile_attrs"] = dict(self.tile_attrs)
            if self.blip_effects:
                d["blip_effects"] = self.blip_effects
            if self.src_rect is not None:
                d["src_rect"] = list(self.src_rect)
            if self.alpha != 1.0:
                d["a"] = self.alpha
            if self.fill_to_rect is not None:
                d["fill_to_rect"] = list(self.fill_to_rect)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Fill:
        if not data:
            return cls.none()
        t = data.get("t", "solid")
        if t == "none":
            return cls.none()
        if t == "grad":
            ftr, tile = data.get("fill_to_rect"), data.get("tile_rect")
            flip = data.get("tile_flip")
            return cls(
                type="grad",
                stops=data.get("stops", []),
                angle=float(data.get("ang", 90.0)),
                path=data.get("path", "lin"),
                fill_to_rect=tuple(float(v) for v in ftr) if ftr else None,  # type: ignore[arg-type]
                rot_with_shape=bool(data.get("rot_with_shape", True)),
                tile_rect=tuple(float(v) for v in tile) if tile else None,  # type: ignore[arg-type]
                tile_flip=flip if flip in TILE_FLIPS else None,
            )
        if t == "patt":
            return cls(
                type="patt",
                pattern=data.get("prst", ""),
                fg=data.get("fg", ""),
                bg=data.get("bg", ""),
                bg_alpha=float(data.get("bg_a", 1.0)),
            )
        if t == "img":
            return cls(
                type="img",
                image_path=str(data.get("image_path", data.get("media", ""))),
                tile=bool(data.get("tile", False)),
                tile_attrs=(
                    clean_tile(data["tile_attrs"])
                    if isinstance(data.get("tile_attrs"), dict)
                    else None
                ),
                blip_effects=clean_effects(data.get("blip_effects")),
                src_rect=(
                    tuple(float(v) for v in data["src_rect"])  # type: ignore[arg-type]
                    if data.get("src_rect")
                    else None
                ),
                alpha=float(data.get("a", 1.0)),
                fill_to_rect=(
                    tuple(float(v) for v in data["fill_to_rect"])  # type: ignore[arg-type]
                    if data.get("fill_to_rect")
                    else None
                ),
            )
        return cls(
            type="solid",
            color=data.get("c", "accent1"),
            alpha=float(data.get("a", 1.0)),
        )


@dataclass
class Line:
    """Shape outline / line style."""

    type: str = "solid"  # "none", "solid"
    color: str = "tx1"
    alpha: float = 1.0
    width: float = 0.75  # in points
    dash: str = "solid"  # "solid", "dash", "dot", "lgDashDotDot", etc.
    custom_dash: list[float] | None = None
    cap: str = "flat"  # "flat", "rnd", "sq"
    join: str = "miter"  # "miter", "round", "bevel"
    cmpd: str = "sng"  # "sng", "dbl", "thickThin", "thinThick", "tri"
    tail: dict[str, Any] | None = None
    head: dict[str, Any] | None = None
    # a:ln a:gradFill (#1303), and its markup where that can be saved as it is. ``color`` then
    # holds a middle stop for places that paint one colour; whatever gives the line another
    # colour calls ``set_color``, which drops the gradient.
    grad: Fill | None = None
    grad_xml: str = field(default="", repr=False)

    def set_color(self, color: str) -> None:
        """Give the line one plain colour in place of the one or the gradient it has."""
        self.color = color
        self.grad, self.grad_xml = None, ""

    def set_gradient(self, fill: Fill, xml: str = "") -> None:
        """Paint the line with the gradient ``fill``, saved as ``xml`` where that is given."""
        self.grad, self.grad_xml = fill, xml
        self.color = str(fill.stops[len(fill.stops) // 2].get("c") or "tx1")
        self.alpha = 1.0

    @property
    def is_visible(self) -> bool:
        """False without a line, and for one that is see-through all along."""
        if self.type == "none":
            return False
        if self.grad is not None:
            return any(float(stop.get("a", 1.0)) > 0.0 for stop in self.grad.stops)
        return self.alpha > 0.0

    @classmethod
    def none(cls) -> Line:
        return cls(type="none", color="")

    def to_dict(self) -> dict[str, Any]:
        if self.type == "none":
            return {"t": "none"}
        d: dict[str, Any] = {"c": self.color, "w": self.width, "dash": self.dash}
        if self.alpha != 1.0:
            d["a"] = self.alpha
        if self.cap and self.cap != "flat":
            d["cap"] = self.cap
        if self.join and self.join != "miter":
            d["join"] = self.join
        if self.cmpd and self.cmpd != "sng":
            d["cmpd"] = self.cmpd
        if self.custom_dash:
            d["custom_dash"] = list(self.custom_dash)
        if self.tail:
            d["tail"] = dict(self.tail)
        if self.head:
            d["head"] = dict(self.head)
        if self.grad is not None:
            d["grad"] = self.grad.to_dict()
            if self.grad_xml:
                d["grad_xml"] = self.grad_xml
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Line:
        if not data or data.get("t") == "none":
            return cls.none()
        grad = data.get("grad")
        return cls(
            type="solid",
            grad=Fill.from_dict(grad) if isinstance(grad, dict) and grad.get("stops") else None,
            grad_xml=clean_gradient(data.get("grad_xml")),
            color=data.get("c", "tx1"),
            alpha=float(data.get("a", 1.0)),
            width=float(data.get("w", 0.75)),
            dash=data.get("dash", "solid"),
            cap=str(data.get("cap", "flat") or "flat"),
            join=str(data.get("join", "miter") or "miter"),
            cmpd=str(data.get("cmpd", "sng") or "sng"),
            custom_dash=[float(x) for x in data["custom_dash"]] if "custom_dash" in data else None,
            tail=dict(data.get("tail")) if data.get("tail") else None,
            head=dict(data.get("head")) if data.get("head") else None,
        )


@dataclass
class Shadow:
    """Drop shadow effect."""

    blur: float = 3.0
    dist: float = 1.0
    alpha: float = 0.28
    color: str = "#000000"
    angle: float = 90.0
    # Horizontal/vertical scale (1.0 = 100%) and the point it is taken about (a:outerShdw algn).
    sx: float = 1.0
    sy: float = 1.0
    algn: str = "b"
    # The a:outerShdw attributes the shadow was read from ("attrs") and what they were read
    # as ("read"), so that those nobody changed are saved as they were (#1170).
    src: dict[str, Any] | None = field(default=None, repr=False, compare=False)

    @property
    def skew(self) -> tuple[float, float]:
        """``kx`` and ``ky`` of the file in degrees: how far the shadow leans (#1366)."""
        attrs = (self.src or {}).get("attrs")
        angles = []
        for name in ("kx", "ky"):
            raw = attrs.get(name) if isinstance(attrs, dict) else None
            try:
                angle = float(raw or 0.0) / 60000.0
            except (TypeError, ValueError):
                angle = 0.0
            angles.append(angle if abs(angle) < 89.0 else 0.0)
        return angles[0], angles[1]

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "blur": self.blur,
            "dist": self.dist,
            "a": self.alpha,
            "c": self.color,
            "ang": self.angle,
        }
        if self.sx != 1.0:
            d["sx"] = self.sx
        if self.sy != 1.0:
            d["sy"] = self.sy
        if self.algn != "b":
            d["algn"] = self.algn
        if self.src:
            d["src"] = copy.deepcopy(self.src)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Shadow | None:
        if not data:
            return None
        return cls(
            blur=float(data.get("blur", 3.0)),
            dist=float(data.get("dist", 1.0)),
            alpha=float(data.get("a", 0.28)),
            color=data.get("c", "#000000"),
            angle=float(data.get("ang", 90.0)),
            sx=float(data.get("sx", 1.0)),
            sy=float(data.get("sy", 1.0)),
            algn=str(data.get("algn", "b")),
            src=copy.deepcopy(data["src"]) if isinstance(data.get("src"), dict) else None,
        )


class _UnsetFill(Fill):
    """Marks a shape built without a fill until its type picks the default."""


class _UnsetLine(Line):
    """Marks a shape built without an outline until its type picks the default."""


@dataclass
class PlaceholderInfo:
    """Master placeholder descriptor."""

    # "title", "ctrTitle", "subTitle", "body", "obj", "tbl", "chart", "dt", "ftr", "sldNum"
    type: str
    idx: int = 0
    # p:ph sz: "half" or "quarter"; "" for the full size, which files leave out.
    sz: str = ""

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"type": self.type, "idx": self.idx}
        if self.sz:
            d["sz"] = self.sz
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PlaceholderInfo | None:
        if not data or "type" not in data:
            return None
        return cls(
            type=str(data["type"]), idx=int(data.get("idx", 0)), sz=str(data.get("sz") or "")
        )


@dataclass
class Shape:
    """Universal shape model representing rectangles, text boxes, lines, images, tables, etc."""

    id: str
    type: str = "shape"  # "shape", "text", "line", "image", "table", "group"
    name: str = "Shape"
    geom: str = "rect"
    x: float = 0.0
    y: float = 0.0
    w: float = 100.0
    h: float = 100.0
    rot: float = 0.0
    flip_h: bool = False
    flip_v: bool = False
    # Left out, a text box has neither (as in PowerPoint) and other shapes the theme's.
    fill: Fill = field(default_factory=_UnsetFill)
    line: Line = field(default_factory=_UnsetLine)
    shadow: Shadow | None = None
    glow: dict[str, Any] | None = None
    # The other effects (reflection, soft edges, ...) as markup by element name; they are kept
    # for saving and not drawn. See atboffice.drawing.effect_list.
    effects: dict[str, str] | None = None
    placeholder: PlaceholderInfo | None = None
    text: TextBody | None = None
    adj: dict[str, Any] | None = None
    kids: list[Shape] = field(default_factory=list)
    # The a:chOff/a:chExt a group was loaded with (x, y, width, height), when it is not the
    # group's own box; ``kids`` are always in slide coordinates. See io.group_space.
    child_space: tuple[float, float, float, float] | None = None
    # The box the shape had in its file, for a member of a group in the child space it was in:
    # unrounded points. Saved again while the shape is still there (io.group_space).
    src_box: tuple[float, float, float, float] | None = field(
        default=None, repr=False, compare=False
    )
    media: str | None = None
    media_item: MediaItem | None = None
    crop: dict[str, float] | None = None
    # A place for a picture in a diagram that has none yet (#1394).
    picture_slot: bool = False
    tbl: dict[str, Any] | None = None
    link: dict[str, Any] | None = None
    # Alternative text (p:cNvPr descr) for accessibility and web export
    alt: str = ""
    sa: dict[str, Any] | None = None
    chart: dict[str, Any] | None = None
    poly: list[list[float]] | None = None
    custom_path: dict[str, Any] | None = None
    cxn_start: dict[str, Any] | None = None
    cxn_end: dict[str, Any] | None = None
    # Loaded from a p:cxnSp, and saved as one whatever its geometry and ends are.
    cxn: bool = False
    # Picture "Set Transparent Color": hex colour rendered fully transparent (a:clrChange)
    clr_change: str | None = None
    # Picture color adjustments: brightness/contrast in [-1.0, 1.0],
    # color_mode in auto/gray/bw/washout
    brightness: float = 0.0
    contrast: float = 0.0
    color_mode: str = "auto"
    # a:biLevel thresh: the lightness (0 to 1) from which "bw" turns a pixel white.
    bilevel_thresh: float = 0.5
    # WordArt inserted as a rendered picture: text/style/warp so it can be re-rendered
    wordart: dict[str, Any] | None = None
    # Embedded or linked file (OLE object) this picture stands for; see tools.embedded_objects.
    ole: dict[str, Any] | None = None
    # Lock aspect ratio when resizing from a corner; None means the default for the type
    # (on for pictures, off for everything else).
    lock_aspect: bool | None = None
    # AltContentSource when loaded from an mc:AlternateContent block (verbatim write-back).
    # Not drawn (cNvPr hidden="1"); the Selection Pane shows and hides objects.
    hidden: bool = False
    # Theme effect style the shape follows (effectRef idx 1..3); 0 when it follows none.
    effect_ref: int = 0
    alt_content: Any = field(default=None, repr=False, compare=False)
    # SourceFrame of a loaded chart or diagram: its parts are kept while nobody edits it.
    source_frame: Any = field(default=None, repr=False, compare=False)
    # SourceObject of a loaded embedded or linked file: its frame is kept while nobody edits it.
    source_object: Any = field(default=None, repr=False, compare=False)
    # SourceControl this picture is the preview of: the ActiveX control is saved, not the picture.
    source_control: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        bare = self.type == "text"
        if isinstance(self.fill, _UnsetFill):
            self.fill = Fill.none() if bare else Fill()
        if isinstance(self.line, _UnsetLine):
            self.line = Line.none() if bare else Line()

    def translate(self, dx: float, dy: float) -> None:
        self.x = round(self.x + dx, 2)
        self.y = round(self.y + dy, 2)
        if self.poly:
            self.poly = [[pt[0] + dx, pt[1] + dy] for pt in self.poly]
        if isinstance(self.adj, dict):
            for k in ("p1", "p2"):
                if isinstance(self.adj.get(k), (list, tuple)) and len(self.adj[k]) >= 2:
                    self.adj[k] = [round(self.adj[k][0] + dx, 2), round(self.adj[k][1] + dy, 2)]
        for kid in self.kids:
            kid.translate(dx, dy)

    def scale(self, sx: float, sy: float) -> None:
        self.x *= sx
        self.y *= sy
        self.w *= sx
        self.h *= sy
        if self.text:
            # Scale text insets
            ins = self.text.insets
            self.text.insets = (ins[0] * sx, ins[1] * sy, ins[2] * sx, ins[3] * sy)
            # Scale run font sizes if needed
            k = min(sx, sy)
            if abs(k - 1.0) > 0.01:
                for p in self.text.paragraphs:
                    for r in p.runs:
                        if r.size is not None:
                            r.size = round(r.size * k, 1)
        for kid in self.kids:
            kid.scale(sx, sy)

    def clone(self) -> Shape:
        return copy.deepcopy(self)

    @property
    def keeps_aspect(self) -> bool:
        """True when corner resizing keeps the width:height ratio."""
        if self.lock_aspect is not None:
            return self.lock_aspect
        return self.type in ("image", "picture") or self.media_item is not None

    @property
    def is_diagram(self) -> bool:
        return self.type == "group" and bool(self.sa)

    @property
    def is_chart(self) -> bool:
        return self.type == "chart" or bool(self.chart)

    @property
    def is_connector(self) -> bool:
        return self.type == "line" or self.geom in (
            "line",
            "straightConnector1",
            "bentConnector2",
            "bentConnector3",
            "bentConnector4",
            "bentConnector5",
            "curvedConnector2",
            "curvedConnector3",
            "curvedConnector4",
            "curvedConnector5",
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "geom": self.geom,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "w": round(self.w, 2),
            "h": round(self.h, 2),
            "rot": self.rot,
            "fill": self.fill.to_dict(),
            "line": self.line.to_dict(),
        }
        if self.flip_h:
            d["flipH"] = True
        if self.flip_v:
            d["flipV"] = True
        if self.shadow:
            d["shadow"] = self.shadow.to_dict()
        if self.hidden:
            d["hidden"] = True
        if self.effect_ref:
            d["effectRef"] = self.effect_ref
        if self.glow:
            d["glow"] = dict(self.glow)
        if self.effects:
            d["fx"] = dict(self.effects)
        if self.placeholder:
            d["ph"] = self.placeholder.to_dict()
        if self.text:
            d["tx"] = self.text.to_dict()
        if self.adj:
            d["adj"] = dict(self.adj)
        if self.kids:
            d["kids"] = [k.to_dict() for k in self.kids]
            if self.child_space is not None:
                d["child_space"] = list(self.child_space)
        if self.src_box is not None:
            d["src_box"] = list(self.src_box)
        if self.media:
            d["media"] = self.media
        if self.media_item:
            d["media_item"] = self.media_item.to_dict()
        if self.crop:
            d["crop"] = dict(self.crop)
        if self.tbl:
            d["tbl"] = copy.deepcopy(self.tbl)
        if self.picture_slot:
            d["picture_slot"] = True
        if self.link:
            d["link"] = copy.deepcopy(self.link)
        if self.alt:
            d["alt"] = self.alt
        if self.sa:
            d["sa"] = copy.deepcopy(self.sa)
        if self.chart:
            d["chart"] = copy.deepcopy(self.chart)
        if self.poly:
            d["poly"] = [list(pt) for pt in self.poly]
        if self.custom_path:
            d["custom_path"] = copy.deepcopy(self.custom_path)
        if self.cxn_start:
            d["cxn_start"] = copy.deepcopy(self.cxn_start)
        if self.cxn_end:
            d["cxn_end"] = copy.deepcopy(self.cxn_end)
        if self.cxn:
            d["cxn"] = True
        if self.clr_change:
            d["clr_change"] = self.clr_change
        if abs(self.brightness) > 1e-4:
            d["brightness"] = round(self.brightness, 3)
        if abs(self.contrast) > 1e-4:
            d["contrast"] = round(self.contrast, 3)
        if self.color_mode and self.color_mode != "auto":
            d["color_mode"] = self.color_mode
        if self.bilevel_thresh != 0.5:
            d["bilevel_thresh"] = self.bilevel_thresh
        if self.wordart:
            d["wordart"] = copy.deepcopy(self.wordart)
        if self.ole:
            d["ole"] = dict(self.ole)
        if self.lock_aspect is not None:
            d["lock_aspect"] = self.lock_aspect
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Shape:
        return cls(
            id=str(data.get("id", "")),
            type=data.get("type", "shape"),
            name=data.get("name", "Shape"),
            geom=data.get("geom", "rect"),
            x=float(data.get("x", 0.0)),
            y=float(data.get("y", 0.0)),
            w=float(data.get("w", 100.0)),
            h=float(data.get("h", 100.0)),
            rot=float(data.get("rot", 0.0)),
            flip_h=bool(data.get("flipH", False)),
            flip_v=bool(data.get("flipV", False)),
            fill=Fill.from_dict(data.get("fill")),
            line=Line.from_dict(data.get("line")),
            shadow=Shadow.from_dict(data.get("shadow")),
            effect_ref=int(data.get("effectRef") or 0),
            hidden=bool(data.get("hidden", False)),
            glow=dict(data["glow"]) if data.get("glow") else None,
            effects=effects_from_dict(data.get("fx")),
            placeholder=PlaceholderInfo.from_dict(data.get("ph")),
            text=TextBody.from_dict(data.get("tx")) if "tx" in data else None,
            adj=dict(data.get("adj")) if data.get("adj") else None,
            kids=[cls.from_dict(k) for k in data.get("kids", [])],
            src_box=(
                tuple(float(v) for v in data["src_box"])  # type: ignore[arg-type]
                if data.get("src_box")
                else None
            ),
            child_space=(
                tuple(float(v) for v in data["child_space"])  # type: ignore[arg-type]
                if data.get("child_space")
                else None
            ),
            media=data.get("media"),
            media_item=MediaItem.from_dict(data.get("media_item")),
            crop=dict(data.get("crop")) if data.get("crop") else None,
            picture_slot=bool(data.get("picture_slot", False)),
            tbl=copy.deepcopy(data.get("tbl")),
            link=copy.deepcopy(data.get("link")),
            alt=str(data.get("alt", "") or ""),
            sa=copy.deepcopy(data.get("sa")),
            chart=copy.deepcopy(data.get("chart")),
            poly=[list(pt) for pt in data["poly"]] if "poly" in data and data["poly"] else None,
            custom_path=copy.deepcopy(data.get("custom_path")),
            cxn_start=copy.deepcopy(data.get("cxn_start")) if data.get("cxn_start") else None,
            cxn_end=copy.deepcopy(data.get("cxn_end")) if data.get("cxn_end") else None,
            cxn=bool(data.get("cxn", False)),
            clr_change=data.get("clr_change"),
            brightness=float(data.get("brightness", 0.0) or 0.0),
            contrast=float(data.get("contrast", 0.0) or 0.0),
            color_mode=str(data.get("color_mode", "auto") or "auto"),
            bilevel_thresh=float(data.get("bilevel_thresh", 0.5)),
            wordart=copy.deepcopy(data.get("wordart")),
            ole=dict(data["ole"]) if data.get("ole") else None,
            lock_aspect=(
                bool(data["lock_aspect"]) if data.get("lock_aspect") is not None else None
            ),
        )


def iter_shapes(shapes: Any) -> Any:
    """Every shape in ``shapes``, group members included, in document order."""
    for shape in shapes or []:
        yield shape
        yield from iter_shapes(getattr(shape, "kids", None))


def ensure_unique_shape_ids(shapes: Any, used: set[str] | None = None) -> int:
    """Give every shape (group members included) an id no other shape has (#708).

    The first shape with an id keeps it; a later shape with the same id, or a
    shape without one, gets ``<id or type>_<n>`` with the smallest free ``n``,
    so a command can address each shape by id and repeated loads of one file
    give the same ids. ``used`` holds ids already taken elsewhere and gains
    every id in ``shapes``. Returns how many shapes were renamed.
    """
    taken = used if used is not None else set()
    renamed = 0
    for shape in iter_shapes(shapes):
        current = str(getattr(shape, "id", "") or "")
        if current and current not in taken:
            taken.add(current)
            continue
        base = current or str(getattr(shape, "type", "") or "shape")
        n = 2 if current else 1
        while f"{base}_{n}" in taken:
            n += 1
        shape.id = f"{base}_{n}"
        taken.add(shape.id)
        renamed += 1
    return renamed
