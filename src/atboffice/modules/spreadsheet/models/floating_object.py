# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Floating objects (shapes, pictures, charts, controls) anchored over a sheet.

Plain data with no Qt, so the file readers and writers and the commands can
use them; :mod:`atboffice.modules.spreadsheet.views.object_layer` draws them
(#694, Epic #687 L7).
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetGeometry


class AnchorType(Enum):
    """DrawingML anchor binding mode."""

    TWO_CELL = "twoCell"
    ONE_CELL = "oneCell"
    ABSOLUTE = "absolute"


@dataclass
class CellAnchorPoint:
    """Cell anchor coordinate: 0-based column & row plus pixel offsets."""

    col: int = 0
    col_off: int = 0  # pixel offset from column left edge
    row: int = 0
    row_off: int = 0  # pixel offset from row top edge

    def to_dict(self) -> dict[str, int]:
        return {
            "col": self.col,
            "col_off": self.col_off,
            "row": self.row,
            "row_off": self.row_off,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CellAnchorPoint:
        if not data:
            return cls()
        return cls(
            col=int(data.get("col", 0)),
            col_off=int(data.get("col_off", 0)),
            row=int(data.get("row", 0)),
            row_off=int(data.get("row_off", 0)),
        )


def _plain_effects(effects: dict[str, Any] | None) -> dict[str, Any]:
    """WordArt styling without its fill, which is not plain data."""
    return {k: dict(v) for k, v in (effects or {}).items() if k != "fill"}


def _plain_runs(text_runs: dict[str, Any]) -> dict[str, Any]:
    def plain(fmt: dict[str, Any]) -> dict[str, Any]:
        effects = _plain_effects(fmt.get("effects"))
        rest = {k: v for k, v in fmt.items() if k != "effects"}
        return {**rest, "effects": effects} if effects else rest

    lines = [{**line, "runs": [plain(r) for r in line["runs"]]} for line in text_runs["lines"]]
    return {"base": plain(text_runs["base"]), "lines": lines}


@dataclass
class FloatingObject:
    """Floating graphic element anchored over a worksheet."""

    id: int = 1
    name: str = "Shape 1"
    # "rect", "roundRect", "oval", "arrow", "line", "textbox", "image", "chart", "diagram"
    kind: str = "rect"
    anchor_type: AnchorType = AnchorType.TWO_CELL
    from_point: CellAnchorPoint = field(default_factory=CellAnchorPoint)
    to_point: CellAnchorPoint = field(default_factory=CellAnchorPoint)
    abs_rect: tuple[int, int, int, int] = (0, 0, 120, 80)  # (x, y, w, h)
    fill_color: str = "#4F81BD"
    fill_alpha: float = 1.0
    line_color: str = "#385D8A"
    line_width: float = 1.0
    text: str = ""
    text_color: str = "#000000"
    font_size: int = 11
    font_family: str = "Calibri"
    image_data: bytes | None = None
    image_mime: str = "image/png"
    z_index: int = 0
    chart_data: dict[str, Any] | None = None
    # DrawingML shape details (populated by the XLSX reader)
    geometry: str = ""  # preset name ("rightArrow", "ellipse"...) or "custom"
    geometry_adj: dict[str, Any] = field(default_factory=dict)
    custom_path: dict[str, Any] | None = None
    fill_type: str = "solid"  # "solid", "none", "gradient", "pattern", "blip"
    gradient_stops: list[tuple[float, str, float]] = field(default_factory=list)
    gradient_angle: float = 0.0
    gradient_type: str = "lin"  # "lin", "circle", "rect", "shape"
    gradient_fill_to_rect: tuple[float, float, float, float] | None = None
    pattern: str = ""
    pattern_bg: str = "#FFFFFF"
    pattern_bg_alpha: float = 1.0
    blip_tile: bool = False
    line_visible: bool = True
    line_alpha: float = 1.0
    line_dash: str = "solid"
    line_custom_dash: list[float] | None = None
    line_cap: str = "flat"
    line_join: str = "miter"
    line_cmpd: str = "sng"
    head_end: str = ""
    tail_end: str = ""
    head_end_spec: dict[str, str] | None = None
    tail_end_spec: dict[str, str] | None = None
    shadow: dict[str, Any] | None = None
    glow: dict[str, Any] | None = None
    flip_h: bool = False
    flip_v: bool = False
    lock_aspect: bool = False
    rotation: float = 0.0  # degrees clockwise about the centre
    # Text box / shape text formatting (bold, italic, "left" | "center" | "right")
    text_bold: bool = False
    text_italic: bool = False
    # Lines through a form control's caption; shapes keep theirs in ``text_runs``
    text_underline: bool = False
    text_strike: bool = False
    text_align: str = "left"
    text_valign: str = "top"
    text_upright: bool = False
    text_vert: str = "horz"
    text_insets: tuple[int, int, int, int] | None = None
    # bodyPr wrap="none": one line per paragraph, drawn past the box rather than wrapped
    text_wrap: bool = True
    # WordArt styling of the text (#772): "fill" (a DmlFill), "line" (colour, alpha,
    # width px), "shadow", "glow". to_dict() leaves out the fill, which is not plain data.
    text_effects: dict[str, Any] | None = None
    # Runs of text that differ in font, size or colour (models.shape_text); None when the
    # fields above describe all of the text.
    text_runs: dict[str, Any] | None = None
    # Extent of a rotated object before its rotation, in pixels (unrotated_size); None when
    # its anchor is taken as that extent
    xfrm_size: tuple[float, float] | None = None
    # Form controls (#637): 0 unchecked, 1 checked, 2 mixed
    checked: int = 0
    # Group shapes: children are laid out in fractions of the parent frame.
    children: list[FloatingObject] = field(default_factory=list)
    group_frac: tuple[float, float, float, float] | None = None
    # Excel 2010 slicer (kind "slicer"): an io.xlsx_slicers.SlicerInfo
    slicer: Any = None
    # SmartArt (kind "diagram", drawn from ``children``) and other graphic frames we do not
    # edit: {"xml", "part": its drawing part, "rids": relationships of that part it needs}
    frame: dict[str, Any] | None = None
    # Picture adjustments made here: the picture before them, and what is applied to it
    # ("brightness", "contrast", "recolor", "effect", "crop"). A save keeps only the result.
    # The crop of a file (a:srcRect) is here too, but not cut out yet: see ``source_crop``.
    image_original: bytes | None = None
    image_adjust: dict[str, Any] = field(default_factory=dict)
    # Hidden in the Selection pane: kept in the file, not drawn, clicked or printed
    hidden: bool = False
    # Which anchor of the file's drawing part the object was read from; None for a new one
    file_anchor: int | None = None
    # Hyperlink on the object: {"target", "location", "tooltip"}; None without one
    hyperlink: dict[str, str] | None = None
    # False until the layer has derived abs_rect from from/to cells (twoCellAnchor
    # with editAs="oneCell"/"absolute"); the layer caches the result in abs_rect.
    anchor_resolved: bool = True

    @property
    def source_crop(self) -> tuple[float, float, float, float] | None:
        """The fractions (left, top, right, bottom) of ``image_data`` that are not shown.

        None when nothing is left to cut: a crop made here is applied to ``image_data``, and
        ``image_original`` keeps the whole picture. Negative ones leave room at that side.
        """
        crop = self.image_adjust.get("crop")
        if not crop or self.image_original is not None or not any(crop):
            return None
        left, top, right, bottom = (float(side) for side in crop)
        return left, top, right, bottom

    def clone(self) -> FloatingObject:
        """Create a deep copy of this floating object."""
        return copy.deepcopy(self)

    def to_dict(self) -> dict[str, Any]:
        """Serialize object metadata to dictionary."""
        d = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "anchor_type": self.anchor_type.value,
            "from_point": self.from_point.to_dict(),
            "to_point": self.to_point.to_dict(),
            "abs_rect": list(self.abs_rect),
            "fill_color": self.fill_color,
            "fill_alpha": self.fill_alpha,
            "line_color": self.line_color,
            "line_width": self.line_width,
            "text": self.text,
            "text_color": self.text_color,
            "font_size": self.font_size,
            "font_family": self.font_family,
            "image_mime": self.image_mime,
            "z_index": self.z_index,
        }
        if self.chart_data is not None:
            d["chart_data"] = self.chart_data
        if self.geometry:
            d["geometry"] = self.geometry
            d["geometry_adj"] = dict(self.geometry_adj)
        if self.custom_path is not None:
            d["custom_path"] = self.custom_path
        if self.fill_type != "solid":
            d["fill_type"] = self.fill_type
            d["gradient_stops"] = [list(s) for s in self.gradient_stops]
            d["gradient_angle"] = self.gradient_angle
            if self.gradient_type != "lin":
                d["gradient_type"] = self.gradient_type
            if self.gradient_fill_to_rect is not None:
                d["gradient_fill_to_rect"] = list(self.gradient_fill_to_rect)
            d["pattern"] = self.pattern
            d["pattern_bg"] = self.pattern_bg
            if self.pattern_bg_alpha != 1.0:
                d["pattern_bg_alpha"] = self.pattern_bg_alpha
            if self.blip_tile:
                d["blip_tile"] = True
        if not self.line_visible:
            d["line_visible"] = False
        if self.line_alpha != 1.0:
            d["line_alpha"] = self.line_alpha
        if self.line_dash and self.line_dash != "solid":
            d["line_dash"] = self.line_dash
        if self.line_custom_dash:
            d["line_custom_dash"] = list(self.line_custom_dash)
        if self.line_cap and self.line_cap != "flat":
            d["line_cap"] = self.line_cap
        if self.line_join and self.line_join != "miter":
            d["line_join"] = self.line_join
        if self.line_cmpd and self.line_cmpd != "sng":
            d["line_cmpd"] = self.line_cmpd
        for key in ("head_end", "tail_end"):
            if getattr(self, key):
                d[key] = getattr(self, key)
        if self.head_end_spec:
            d["head_end_spec"] = dict(self.head_end_spec)
        if self.tail_end_spec:
            d["tail_end_spec"] = dict(self.tail_end_spec)
        if self.shadow:
            d["shadow"] = dict(self.shadow)
        if self.glow:
            d["glow"] = dict(self.glow)
        for key in ("flip_h", "flip_v", "lock_aspect", "hidden"):
            if getattr(self, key):
                d[key] = True
        if self.rotation:
            d["rotation"] = self.rotation
        if self.hyperlink:
            d["hyperlink"] = dict(self.hyperlink)
        if self.text_bold:
            d["text_bold"] = True
        if self.text_italic:
            d["text_italic"] = True
        if self.text_underline:
            d["text_underline"] = True
        if self.text_strike:
            d["text_strike"] = True
        if self.text_align != "left":
            d["text_align"] = self.text_align
        if self.text_valign != "top":
            d["text_valign"] = self.text_valign
        if self.text_upright:
            d["text_upright"] = True
        if self.text_vert and self.text_vert != "horz":
            d["text_vert"] = self.text_vert
        if self.text_insets is not None:
            d["text_insets"] = list(self.text_insets)
        if not self.text_wrap:
            d["text_wrap"] = False
        if self.text_runs is not None:
            d["text_runs"] = _plain_runs(self.text_runs)
        effects = _plain_effects(self.text_effects)
        if effects:
            d["text_effects"] = effects
        if self.xfrm_size is not None:
            d["xfrm_size"] = list(self.xfrm_size)
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        if self.group_frac is not None:
            d["group_frac"] = list(self.group_frac)
        if not self.anchor_resolved:
            d["anchor_resolved"] = False
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FloatingObject:
        """Construct FloatingObject from dictionary representation."""
        anchor_type_str = data.get("anchor_type", "twoCell")
        try:
            anchor_type = AnchorType(anchor_type_str)
        except ValueError:
            anchor_type = AnchorType.TWO_CELL

        return cls(
            id=int(data.get("id", 1)),
            name=str(data.get("name", "Shape")),
            kind=str(data.get("kind", "rect")),
            anchor_type=anchor_type,
            from_point=CellAnchorPoint.from_dict(data.get("from_point")),
            to_point=CellAnchorPoint.from_dict(data.get("to_point")),
            abs_rect=tuple(data.get("abs_rect", [0, 0, 120, 80])),  # type: ignore
            fill_color=str(data.get("fill_color", "#4F81BD")),
            fill_alpha=float(data.get("fill_alpha", 1.0)),
            line_color=str(data.get("line_color", "#385D8A")),
            line_width=float(data.get("line_width", 1.0)),
            text=str(data.get("text", "")),
            text_color=str(data.get("text_color", "#000000")),
            font_size=int(data.get("font_size", 11)),
            font_family=str(data.get("font_family", "Calibri")),
            image_mime=str(data.get("image_mime", "image/png")),
            z_index=int(data.get("z_index", 0)),
            chart_data=data.get("chart_data"),
            geometry=str(data.get("geometry", "")),
            geometry_adj=dict(data.get("geometry_adj") or {}),
            custom_path=data.get("custom_path"),
            fill_type=str(data.get("fill_type", "solid")),
            gradient_stops=[
                (float(p), str(c), float(a)) for p, c, a in data.get("gradient_stops") or []
            ],
            gradient_angle=float(data.get("gradient_angle", 0.0)),
            gradient_type=str(data.get("gradient_type", "lin")),
            gradient_fill_to_rect=(
                tuple(float(v) for v in data["gradient_fill_to_rect"])  # type: ignore[arg-type]
                if data.get("gradient_fill_to_rect")
                else None
            ),
            pattern=str(data.get("pattern", "")),
            pattern_bg=str(data.get("pattern_bg", "#FFFFFF")),
            pattern_bg_alpha=float(data.get("pattern_bg_alpha", 1.0)),
            blip_tile=bool(data.get("blip_tile", False)),
            line_visible=bool(data.get("line_visible", True)),
            line_alpha=float(data.get("line_alpha", 1.0)),
            line_dash=str(data.get("line_dash", "solid")),
            line_custom_dash=[float(x) for x in data["line_custom_dash"]]
            if data.get("line_custom_dash")
            else None,
            line_cap=str(data.get("line_cap", "flat")),
            line_join=str(data.get("line_join", "miter")),
            line_cmpd=str(data.get("line_cmpd", "sng")),
            head_end=str(data.get("head_end", "")),
            tail_end=str(data.get("tail_end", "")),
            head_end_spec=dict(data["head_end_spec"]) if data.get("head_end_spec") else None,
            tail_end_spec=dict(data["tail_end_spec"]) if data.get("tail_end_spec") else None,
            shadow=dict(data["shadow"]) if data.get("shadow") else None,
            glow=dict(data["glow"]) if data.get("glow") else None,
            flip_h=bool(data.get("flip_h", False)),
            rotation=float(data.get("rotation", 0.0) or 0.0),
            hyperlink=dict(data["hyperlink"]) if data.get("hyperlink") else None,
            text_bold=bool(data.get("text_bold", False)),
            text_italic=bool(data.get("text_italic", False)),
            text_underline=bool(data.get("text_underline", False)),
            text_strike=bool(data.get("text_strike", False)),
            text_align=str(data.get("text_align", "left")),
            text_valign=str(data.get("text_valign", "top")),
            text_upright=bool(data.get("text_upright", False)),
            text_vert=str(data.get("text_vert", "horz") or "horz"),
            text_wrap=bool(data.get("text_wrap", True)),
            text_runs=copy.deepcopy(data.get("text_runs")),
            text_effects=copy.deepcopy(data.get("text_effects")),
            text_insets=(
                tuple(int(v) for v in data["text_insets"])  # type: ignore[arg-type]
                if data.get("text_insets")
                else None
            ),
            xfrm_size=(
                tuple(float(v) for v in data["xfrm_size"])  # type: ignore[arg-type]
                if data.get("xfrm_size")
                else None
            ),
            flip_v=bool(data.get("flip_v", False)),
            lock_aspect=bool(data.get("lock_aspect", False)),
            hidden=bool(data.get("hidden", False)),
            children=[cls.from_dict(c) for c in data.get("children") or []],
            group_frac=tuple(data["group_frac"]) if data.get("group_frac") else None,  # type: ignore
            anchor_resolved=bool(data.get("anchor_resolved", True)),
        )


def anchor_point_xy(point: CellAnchorPoint, geometry: SheetGeometry) -> tuple[int, int]:
    """Sheet pixels of an anchor point. Its offsets stop at the cell's edge, as in Excel:
    a file may store larger ones, left from when the row or column was bigger."""
    return (
        geometry.col_pos(point.col) + min(point.col_off, geometry.col_size(point.col)),
        geometry.row_pos(point.row) + min(point.row_off, geometry.row_size(point.row)),
    )


def frame_is_swapped(rotation: float) -> bool:
    """Whether the cells of a two-cell anchor hold a turned object's frame on its side.

    Excel anchors the unrotated frame up to 45 degrees either way from upright, and that
    frame turned by 90 degrees about its centre from there on (#1113).
    """
    return 45.0 <= rotation % 180.0 < 135.0


def _misfit(size: tuple[float, float], other: tuple[float, float]) -> float:
    return abs(size[0] - other[0]) + abs(size[1] - other[1])


def unrotated_size(obj: FloatingObject, w: int, h: int) -> tuple[int, int]:
    """The size of ``obj`` before its rotation, when its anchor covers ``w`` x ``h`` pixels."""
    if not obj.rotation or obj.xfrm_size is None:
        return w, h
    pw, ph = obj.xfrm_size
    if pw <= 0 and ph <= 0:
        return w, h
    size = (float(w), float(h))
    swapped = frame_is_swapped(obj.rotation)
    if obj.anchor_type != AnchorType.TWO_CELL:
        # Only a frame that came from two cells (editAs="oneCell") can be on its side.
        swapped = swapped and _misfit(size, (ph, pw)) < _misfit(size, (pw, ph))
        return (h, w) if swapped else (w, h)
    cos_a = abs(math.cos(math.radians(obj.rotation)))
    sin_a = abs(math.sin(math.radians(obj.rotation)))
    bounds = (pw * cos_a + ph * sin_a, pw * sin_a + ph * cos_a)
    stored = (ph, pw) if swapped else (pw, ph)
    off = _misfit(size, bounds)
    if off < _misfit(size, stored) and off <= 4 + 0.1 * (bounds[0] + bounds[1]):
        # Some programs anchor the box around the turned object instead.
        if pw <= 0:
            return 0, max(1, round(w / sin_a if sin_a >= cos_a else h / cos_a))
        if ph <= 0:
            return max(1, round(h / sin_a if sin_a >= cos_a else w / cos_a)), 0
        scale = min(w / bounds[0], h / bounds[1])
        return max(1, round(pw * scale)), max(1, round(ph * scale))
    if swapped:
        w, h = h, w
    return (0 if pw <= 0 else w), (0 if ph <= 0 else h)


def _centred(x: int, y: int, w: int, h: int, new_w: int, new_h: int) -> tuple[int, int]:
    """Top left of a ``new_w`` x ``new_h`` box with the centre of (x, y, w, h).

    Rounds towards zero, so that swapping the sides twice ends where it began.
    """
    return x + int((w - new_w) / 2), y + int((h - new_h) / 2)


def object_sheet_rect(obj: FloatingObject, geometry: SheetGeometry) -> tuple[int, int, int, int]:
    """The object's frame (x, y, w, h) in sheet pixels, whatever its anchor type.

    For a rotated object it is the frame before the rotation about its centre.
    """
    x, y, w, h = _anchor_sheet_rect(obj, geometry)
    new_w, new_h = unrotated_size(obj, w, h)
    if (new_w, new_h) == (w, h):
        return x, y, w, h
    return (*_centred(x, y, w, h, new_w, new_h), new_w, new_h)


def _anchor_sheet_rect(obj: FloatingObject, geometry: SheetGeometry) -> tuple[int, int, int, int]:
    # An imported frame not resolved yet is still given by its two cells.
    if obj.anchor_type == AnchorType.ABSOLUTE and obj.anchor_resolved:
        x, y, w, h = obj.abs_rect
        return (int(x), int(y), int(w), int(h))
    x1, y1 = anchor_point_xy(obj.from_point, geometry)
    if obj.anchor_type == AnchorType.ONE_CELL and obj.anchor_resolved:
        return (int(x1), int(y1), int(obj.abs_rect[2]), int(obj.abs_rect[3]))
    x2, y2 = anchor_point_xy(obj.to_point, geometry)
    return (int(min(x1, x2)), int(min(y1, y2)), int(abs(x2 - x1)), int(abs(y2 - y1)))


def _sheet_point(geometry: SheetGeometry, x: int, y: int) -> CellAnchorPoint:
    c = geometry.find_col_at(x)
    r = geometry.find_row_at(y)
    return CellAnchorPoint(
        col=c,
        col_off=max(0, x - geometry.col_pos(c)),
        row=r,
        row_off=max(0, y - geometry.row_pos(r)),
    )


def set_object_sheet_rect(
    obj: FloatingObject, geometry: SheetGeometry, x: int, y: int, w: int, h: int
) -> None:
    """Place the object at sheet pixels (x, y, w, h), keeping anchors and abs_rect in step.

    All three representations stay consistent, so changing the anchor type later
    (Format Object > Properties) never moves the object. For a rotated object the frame is
    the one before its rotation, as :func:`object_sheet_rect` gives it.
    """
    x, y, w, h = int(x), int(y), max(0, int(w)), max(0, int(h))
    obj.xfrm_size = None
    if obj.rotation:
        # A turned line keeps its side without extent, though its anchor covers a few pixels.
        obj.xfrm_size = (float(w), float(h))
        x, y = _centred(x, y, w, h, max(4, w), max(4, h))
    w, h = max(4, w), max(4, h)
    if obj.rotation and obj.anchor_type == AnchorType.TWO_CELL and frame_is_swapped(obj.rotation):
        left, top = _centred(x, y, w, h, h, w)
        if left >= 0 and top >= 0:
            x, y, w, h = left, top, h, w
        else:
            obj.xfrm_size = None  # no room on its side at the sheet's edge: anchor it upright
    x, y = max(0, x), max(0, y)
    obj.from_point = _sheet_point(geometry, x, y)
    obj.to_point = _sheet_point(geometry, x + w, y + h)
    obj.abs_rect = (x, y, w, h)
    obj.anchor_resolved = True


def rotate_object(obj: FloatingObject, geometry: SheetGeometry, rotation: float) -> None:
    """Turn the object to ``rotation`` degrees about its centre, its size unchanged."""
    x, y, w, h = object_sheet_rect(obj, geometry)
    obj.rotation = rotation % 360.0
    set_object_sheet_rect(obj, geometry, x, y, w, h)
