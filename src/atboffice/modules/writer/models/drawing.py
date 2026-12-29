# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML and Word 2003 drawing object models for Quire word processing module.

Includes data models for inline and floating pictures, shapes, text boxes,
positioning, text wrapping modes, manipulation handles, and linked text boxes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from atboffice.modules.writer.models.document import RunItem, Story
from atboffice.modules.writer.models.properties import RunProperties


class WrapMode(StrEnum):
    """Text wrapping mode around a drawing object."""

    INLINE = "inline"
    SQUARE = "square"
    TIGHT = "tight"
    BEHIND = "behind"
    IN_FRONT = "inFront"
    TOP_BOTTOM = "topBottom"
    THROUGH = "through"


class WrapSide(StrEnum):
    """Side on which text wraps around a floating obstacle."""

    BOTH = "both"
    LEFT = "left"
    RIGHT = "right"
    LARGEST = "largest"


class AnchorHandle(StrEnum):
    """8-point selection/resize and rotation anchor handles."""

    NW = "nw"
    N = "n"
    NE = "ne"
    E = "e"
    SE = "se"
    S = "s"
    SW = "sw"
    W = "w"
    ROT = "rot"


@dataclass
class WrapDist:
    """Distance padding between floating obstacle and wrapped text (points)."""

    top: float = 0.0
    bottom: float = 0.0
    left: float = 9.0
    right: float = 9.0


@dataclass
class PositionH:
    """Horizontal positioning properties for a floating object.

    rel choices: page, margin, column, character, leftMargin, rightMargin,
                 insideMargin, outsideMargin
    """

    rel: str = "column"
    align: str | None = None  # left, center, right, inside, outside
    offset: float = 0.0  # offset in points
    percent: float | None = None


@dataclass
class PositionV:
    """Vertical positioning properties for a floating object.

    rel choices: page, margin, topMargin, bottomMargin, paragraph, line,
                 insideMargin, outsideMargin
    """

    rel: str = "paragraph"
    align: str | None = None  # top, center, bottom, inside, outside
    offset: float = 0.0  # offset in points
    percent: float | None = None


@dataclass
class FloatProperties:
    """Floating layout properties for anchored objects."""

    wrap: WrapMode = WrapMode.SQUARE
    side: WrapSide = WrapSide.BOTH
    dist: WrapDist = field(default_factory=WrapDist)
    pos_h: PositionH = field(default_factory=PositionH)
    pos_v: PositionV = field(default_factory=PositionV)
    z_index: int = 0
    behind: bool = False
    # wp:anchor flags, as Word writes them for a new object.
    layout_in_cell: bool = True
    allow_overlap: bool = True
    locked: bool = False
    # simplePos="1": the object sits at ``simple_pos`` (x, y points from the page corner)
    # instead of positionH / positionV.
    use_simple_pos: bool = False
    simple_pos: tuple[float, float] = (0.0, 0.0)
    # wp14:sizeRelH / sizeRelV: size as (relativeFrom, fraction) of a page area, or None.
    size_rel_h: tuple[str, float] | None = None
    size_rel_v: tuple[str, float] | None = None
    # wp:wrapPolygon of tight / through wrapping, as (x, y) fractions of the extent.
    wrap_polygon: list[tuple[float, float]] | None = None
    wrap_polygon_edited: bool = False  # the person moved its points (wp:wrapPolygon edited)
    # wp:effectExtent: how far shadows, glow or rotation reach beyond the extent (points).
    effect_extent: WrapDist = field(default_factory=lambda: WrapDist(0.0, 0.0, 0.0, 0.0))


@dataclass
class Crop:
    """Fractional cropping offsets (0.0 to 1.0) on picture edges."""

    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0


@dataclass
class LinkedTextBoxChain:
    """Pointer and sequence info for story-linked text boxes."""

    chain_id: str = ""
    seq: int = 0
    next_chain_id: str | None = None


@dataclass
class DrawingObject(RunItem):
    """Base class for inline and floating drawing objects."""

    id: int = 0
    name: str = ""
    width: float = 72.0
    height: float = 72.0
    rotation: float = 0.0
    float_pr: FloatProperties | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)
    raw_xml: str | None = None
    hidden: bool = False  # wp:docPr/@hidden: kept in the file but not drawn (#871)

    def __init__(
        self,
        id: int = 0,
        name: str = "",
        width: float = 72.0,
        height: float = 72.0,
        rotation: float = 0.0,
        float_pr: FloatProperties | None = None,
        r_pr: RunProperties | None = None,
        raw_data: dict[str, Any] | None = None,
        t: str = "drawing",
        raw_xml: str | None = None,
    ) -> None:
        super().__init__(t=t, r_pr=r_pr or RunProperties())
        self.id = id
        self.name = name
        self.width = float(width)
        self.height = float(height)
        self.rotation = float(rotation)
        self.float_pr = float_pr
        self.raw_data = raw_data or {}
        self.raw_xml = raw_xml

    def plain_text(self) -> str:
        """Extract plain text from embedded textbox content if present."""
        if not self.raw_xml or "txbxContent" not in self.raw_xml:
            return ""
        try:
            import re

            from atboffice.vfs import etree as ET

            xml_str = self.raw_xml
            if "Fallback" in xml_str:
                xml_str = re.sub(
                    r"<[^>]*Fallback\b.*?</[^>]*Fallback>", "", xml_str, flags=re.DOTALL
                )

            root = ET.fromstring(xml_str)
            texts: list[str] = []
            for elem in root.iter():
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                if tag == "t" and elem.text:
                    texts.append(elem.text)
            return "".join(texts)
        except Exception:
            return ""


@dataclass
class PictureItem(DrawingObject):
    """Picture / Image drawing object."""

    #: A ``<w:pict>``/``<w:object>`` with nothing in it. Word draws nothing and takes
    #: no room for it, so layout gives it no size (#753); the XML is still saved.
    empty_container = False

    image_part: str = ""
    alt_text: str = ""
    crop: Crop = field(default_factory=Crop)
    natural_width: float = 72.0
    natural_height: float = 72.0
    brightness: float = 0.0
    contrast: float = 0.0
    grayscale: bool = False
    washout: bool = False
    flip_h: bool = False  # a:xfrm/@flipH: mirrored left to right, before the rotation
    flip_v: bool = False

    def __init__(
        self,
        id: int = 0,
        name: str = "",
        width: float = 72.0,
        height: float = 72.0,
        rotation: float = 0.0,
        float_pr: FloatProperties | None = None,
        r_pr: RunProperties | None = None,
        raw_data: dict[str, Any] | None = None,
        image_part: str = "",
        alt_text: str = "",
        crop: Crop | None = None,
        natural_width: float | None = None,
        natural_height: float | None = None,
        brightness: float = 0.0,
        contrast: float = 0.0,
        grayscale: bool = False,
        washout: bool = False,
        raw_xml: str | None = None,
        flip_h: bool = False,
        flip_v: bool = False,
    ) -> None:
        super().__init__(
            id=id,
            name=name,
            width=width,
            height=height,
            rotation=rotation,
            float_pr=float_pr,
            r_pr=r_pr,
            raw_data=raw_data,
            t="picture",
            raw_xml=raw_xml,
        )
        self.image_part = image_part
        self.alt_text = alt_text
        self.crop = crop or Crop()
        self.natural_width = float(natural_width if natural_width is not None else width)
        self.natural_height = float(natural_height if natural_height is not None else height)
        self.brightness = float(brightness)
        self.contrast = float(contrast)
        self.grayscale = bool(grayscale)
        self.flip_h = bool(flip_h)
        self.flip_v = bool(flip_v)
        self.washout = bool(washout)


@dataclass
class TextBoxItem(DrawingObject):
    """Text box drawing object that contains its own Story."""

    story: Story = field(default_factory=Story)
    chain: LinkedTextBoxChain | None = None
    internal_margins: tuple[float, float, float, float] = (7.2, 3.6, 7.2, 3.6)
    autofit: bool = False
    vertical_align: str = "top"  # top, center, bottom

    def __init__(
        self,
        id: int = 0,
        name: str = "",
        width: float = 72.0,
        height: float = 72.0,
        rotation: float = 0.0,
        float_pr: FloatProperties | None = None,
        r_pr: RunProperties | None = None,
        raw_data: dict[str, Any] | None = None,
        story: Story | None = None,
        chain: LinkedTextBoxChain | None = None,
        internal_margins: tuple[float, float, float, float] = (7.2, 3.6, 7.2, 3.6),
        autofit: bool = False,
        vertical_align: str = "top",
    ) -> None:
        super().__init__(
            id=id,
            name=name,
            width=width,
            height=height,
            rotation=rotation,
            float_pr=float_pr,
            r_pr=r_pr,
            raw_data=raw_data,
            t="textbox",
        )
        self.story = story or Story()
        self.chain = chain
        self.internal_margins = internal_margins
        self.autofit = autofit
        self.vertical_align = vertical_align


class ChartItem(PictureItem):
    """Embedded DrawingML chart (``c:chart``).

    ``chart`` is a ``presentation.chart.model.ChartData``. A ``PictureItem`` subclass so
    layout, wrapping and the verbatim ``raw_xml`` round-trip treat it like any drawing.
    """

    chart: Any = None

    def __init__(self, chart: Any = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.t = "chart"
        self.chart = chart

    @property
    def is_invisible(self) -> bool:
        """A chart always shows, as a member of a group too (#1223)."""
        return False


@dataclass
class ShapeChild:
    """A member of a group shape, placed in the group's box (points, unrotated)."""

    item: ShapeItem | ChartItem
    x: float = 0.0
    y: float = 0.0


@dataclass
class ShapeItem(PictureItem):
    """DrawingML / VML shape (``wps:wsp``, ``wpg:wgp``, ``v:rect`` ...) with optional text.

    A ``PictureItem`` subclass so layout, wrapping and the verbatim ``raw_xml``
    round-trip treat it like any other drawing; only painting differs.
    ``fill`` is a ``drawing.dml.DmlFill`` and ``line`` a ``drawing.shape_style.DmlLine``.
    """

    geometry: str = "rect"
    adjustments: dict[str, Any] = field(default_factory=dict)
    custom_path: dict[str, Any] | None = None
    fill: Any = None
    line: Any = None
    flip_h: bool = False
    flip_v: bool = False
    story: Story | None = None
    insets: tuple[float, float, float, float] = (7.2, 3.6, 7.2, 3.6)  # l, t, r, b
    v_anchor: str = "t"  # t, ctr, b
    text_color: str | None = None
    children: list[ShapeChild] = field(default_factory=list)
    text_wrap: str = "square"  # bodyPr/@wrap: "square" wraps at the inset box, "none" never wraps
    autofit: str = "none"  # "none", "shape" (a:spAutoFit) or "norm" (a:normAutofit)
    text_dir: str = "horz"  # "horz", "vert", "eaVert", "vert270", "mongolianVert"
    chain: LinkedTextBoxChain | None = None

    def __init__(self, **kwargs: Any) -> None:
        own = {
            k: kwargs.pop(k)
            for k in (
                "geometry",
                "adjustments",
                "custom_path",
                "fill",
                "line",
                "flip_h",
                "flip_v",
                "story",
                "insets",
                "v_anchor",
                "text_color",
                "children",
                "text_wrap",
                "autofit",
                "text_dir",
                "chain",
            )
            if k in kwargs
        }
        super().__init__(**kwargs)
        self.t = "shape"
        self.geometry = own.get("geometry", "rect") or "rect"
        self.adjustments = dict(own.get("adjustments") or {})
        self.custom_path = own.get("custom_path")
        self.fill = own.get("fill")
        self.line = own.get("line")
        self.flip_h = bool(own.get("flip_h", False))
        self.flip_v = bool(own.get("flip_v", False))
        self.story = own.get("story")
        self.insets = tuple(own.get("insets", (7.2, 3.6, 7.2, 3.6)))  # type: ignore[assignment]
        self.v_anchor = own.get("v_anchor", "t") or "t"
        self.text_color = own.get("text_color")
        self.children = list(own.get("children") or [])
        self.text_wrap = own.get("text_wrap", "square") or "square"
        self.autofit = own.get("autofit", "none") or "none"
        self.text_dir = own.get("text_dir", "horz") or "horz"
        self.chain = own.get("chain")

    @property
    def is_group(self) -> bool:
        return bool(self.children)

    def has_text(self) -> bool:
        """True when the text box holds any non-whitespace text."""
        if self.story is None:
            return False
        from atboffice.modules.writer.models.document import Paragraph, plain_text

        for block in self.story.blocks:
            if isinstance(block, Paragraph):
                if plain_text(block).strip():
                    return True
            elif getattr(block, "rows", None):  # a table counts as content
                return True
        return False

    @property
    def is_invisible(self) -> bool:
        """No fill, no outline, no text and no children: nothing to paint."""
        if self.children:
            return all(c.item.is_invisible and not c.item.image_part for c in self.children)
        fill_visible = self.fill is not None and getattr(self.fill, "kind", "none") != "none"
        line_visible = self.line is not None and bool(getattr(self.line, "visible", False))
        return not (fill_visible or line_visible or self.has_text())


# ---------------------------------------------------------------------------
# Object Manipulation & Transformation Utilities
# ---------------------------------------------------------------------------


def resize_object(
    obj: DrawingObject,
    new_w: float,
    new_h: float,
    lock_aspect: bool = False,
) -> None:
    """Resize drawing object with optional aspect ratio preservation."""
    min_dim = 2.0
    w0 = max(min_dim, obj.width)
    h0 = max(min_dim, obj.height)

    nw = max(min_dim, float(new_w))
    nh = max(min_dim, float(new_h))

    if lock_aspect:
        ratio = max(nw / w0, nh / h0)
        nw = max(min_dim, round(w0 * ratio, 2))
        nh = max(min_dim, round(h0 * ratio, 2))
    else:
        nw = round(nw, 2)
        nh = round(nh, 2)

    obj.width = nw
    obj.height = nh


def drag_handle_resize(
    obj: DrawingObject,
    handle: AnchorHandle,
    dx: float,
    dy: float,
    lock_aspect: bool = False,
) -> tuple[float, float, float, float]:
    """Calculate new dimensions and origin offsets when dragging a handle.

    Returns:
        (new_width, new_height, delta_x, delta_y)
    """
    min_dim = 2.0
    w0 = max(min_dim, obj.width)
    h0 = max(min_dim, obj.height)
    h_str = handle.value

    # Horizontal delta
    if "e" in h_str:
        nw = w0 + dx
    elif "w" in h_str:
        nw = w0 - dx
    else:
        nw = w0

    # Vertical delta
    if "s" in h_str:
        nh = h0 + dy
    elif "n" in h_str:
        nh = h0 - dy
    else:
        nh = h0

    is_corner = len(h_str) == 2
    if is_corner and lock_aspect:
        ratio = max(nw / w0, nh / h0)
        nw = w0 * ratio
        nh = h0 * ratio

    nw = max(min_dim, round(nw, 2))
    nh = max(min_dim, round(nh, 2))

    # Origin offset when dragging west or north handles
    dxl = round(w0 - nw, 2) if "w" in h_str else 0.0
    dyt = round(h0 - nh, 2) if "n" in h_str else 0.0

    obj.width = nw
    obj.height = nh

    if obj.float_pr and (dxl != 0.0 or dyt != 0.0):
        obj.float_pr.pos_h.offset = round(obj.float_pr.pos_h.offset + dxl, 2)
        obj.float_pr.pos_v.offset = round(obj.float_pr.pos_v.offset + dyt, 2)

    return nw, nh, dxl, dyt


def rotate_object(
    obj: DrawingObject,
    delta_degrees: float,
    snap_15: bool = False,
) -> None:
    """Rotate drawing object by delta degrees with optional 15-degree snapping."""
    ang = (obj.rotation + delta_degrees) % 360.0
    if snap_15:
        ang = round(ang / 15.0) * 15.0
    ang = (ang % 360.0 + 360.0) % 360.0
    obj.rotation = round(ang, 1)


def crop_object(
    pic: PictureItem,
    left: float = 0.0,
    top: float = 0.0,
    right: float = 0.0,
    bottom: float = 0.0,
) -> None:
    """Set fractional cropping offsets on picture edges [0.0, 0.99]."""
    pic.crop.left = max(0.0, min(0.99, float(left)))
    pic.crop.top = max(0.0, min(0.99, float(top)))
    pic.crop.right = max(0.0, min(0.99 - pic.crop.left, float(right)))
    pic.crop.bottom = max(0.0, min(0.99 - pic.crop.top, float(bottom)))


def get_visible_dimensions(pic: PictureItem) -> tuple[float, float]:
    """Return visible width and height of picture after cropping."""
    c = pic.crop
    fw = max(0.01, 1.0 - c.left - c.right)
    fh = max(0.01, 1.0 - c.top - c.bottom)
    return round(pic.width * fw, 2), round(pic.height * fh, 2)
