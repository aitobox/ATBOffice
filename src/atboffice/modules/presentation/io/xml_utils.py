# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""XML and OpenXML DrawingML utilities for PresentationML serialization."""

from __future__ import annotations

import html
from typing import Any

from atboffice.drawing.effect_list import merged_effects_xml
from atboffice.drawing.picture_effects import split_effects
from atboffice.drawing.picture_tile import tile_to_xml
from atboffice.modules.presentation.io.group_space import written_box
from atboffice.modules.presentation.io.source_shadow import kept_shadow_attrs
from atboffice.modules.presentation.models.designs import (
    DesignTemplate,
    resolve_color,
    split_color_token,
)
from atboffice.modules.presentation.models.shape import Fill, Line, Shadow, glow_radius
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import resolve_part_uri

# Standard Namespaces
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
NS_P188 = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
NS_ATB = "http://schemas.atboffice.org/presentationml/2026/main"
ATB_HANDOUT_EXT_URI = "{A7B0FF1C-4A2D-4B8E-9C1A-000000000001}"
ATB_HF_EXT_URI = "{A7B0FF1C-4A2D-4B8E-9C1A-000000000002}"

ET.register_namespace("p", NS_P)
ET.register_namespace("a", NS_A)
ET.register_namespace("r", NS_R)
ET.register_namespace("p14", NS_P14)
ET.register_namespace("p188", NS_P188)
ET.register_namespace("atb", NS_ATB)

# Relationship Types
REL_OFFICE_DOCUMENT = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
)
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_HANDOUT_MASTER = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/handoutMaster"
)
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
REL_VIDEO = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/video"
REL_OLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject"
REL_PACKAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package"
REL_AUDIO = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/audio"
REL_MEDIA = "http://schemas.microsoft.com/office/2007/relationships/media"
REL_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
REL_DIAGRAM_DATA = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramData"
REL_DIAGRAM_LAYOUT = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramLayout"
)
REL_DIAGRAM_COLORS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramColors"
)
REL_DIAGRAM_STYLE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramQuickStyle"
)
REL_COMMENT_AUTHORS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentAuthors"
)
REL_PRES_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps"
REL_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
REL_AUTHORS_MODERN = "http://schemas.microsoft.com/office/2018/10/relationships/authors"
REL_COMMENTS_MODERN = "http://schemas.microsoft.com/office/2018/10/relationships/comments"

# Content Types
CT_PRESENTATION = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
)
CT_SLIDESHOW = "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml"
CT_TEMPLATE = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
CT_PRESENTATION_MACRO = "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"
CT_SLIDESHOW_MACRO = "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml"
CT_TEMPLATE_MACRO = "application/vnd.ms-powerpoint.template.macroEnabled.main+xml"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_SLIDE_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
CT_SLIDE_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_NOTES_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
CT_HANDOUT_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.handoutMaster+xml"
CT_PRES_PROPS = "application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"
CT_VIEW_PROPS = "application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"
CT_TABLE_STYLES = "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"
CT_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
CT_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
CT_DIAGRAM_DATA = "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml"
CT_DIAGRAM_LAYOUT = "application/vnd.openxmlformats-officedocument.drawingml.diagramLayout+xml"
CT_DIAGRAM_COLORS = "application/vnd.openxmlformats-officedocument.drawingml.diagramColors+xml"
CT_DIAGRAM_STYLE = "application/vnd.openxmlformats-officedocument.drawingml.diagramStyle+xml"
CT_COMMENT_AUTHORS = (
    "application/vnd.openxmlformats-officedocument.presentationml.commentAuthors+xml"
)
CT_COMMENTS = "application/vnd.openxmlformats-officedocument.presentationml.comments+xml"
CT_AUTHORS_MODERN = "application/vnd.ms-powerpoint.authors+xml"
CT_COMMENTS_MODERN = "application/vnd.ms-powerpoint.comments+xml"

EMUS_PER_PT = 12700.0
XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS_DECL = f'xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"'

SCHEME_COLORS = {
    "bg1",
    "tx1",
    "bg2",
    "tx2",
    "dk1",
    "lt1",
    "dk2",
    "lt2",
    "accent1",
    "accent2",
    "accent3",
    "accent4",
    "accent5",
    "accent6",
    "hlink",
    "folHlink",
    "phClr",
}


def pt_to_emu(pt: float | int | None, default: int = 0) -> int:
    """Convert points to EMUs (1 pt = 12700 EMUs)."""
    if pt is None:
        return default
    try:
        return int(round(float(pt) * EMUS_PER_PT))
    except (ValueError, TypeError):
        return default


def emu_to_pt(emu: float | int | None, default: float = 0.0) -> float:
    """Convert EMUs to points."""
    if emu is None:
        return default
    try:
        return round(float(emu) / EMUS_PER_PT, 2)
    except (ValueError, TypeError):
        return default


def escape_xml(text: str | None) -> str:
    """Escape text for XML content or attribute values."""
    if text is None:
        return ""
    return html.escape(str(text), quote=True)


class RelationshipBuilder:
    """Helper to collect and build package/part relationships XML."""

    def __init__(self, start_id: int = 1) -> None:
        self._rels: list[dict[str, str]] = []
        self._next_id = start_id

    def has_type(self, rel_type: str) -> bool:
        """Check if a relationship with the given type is already registered."""
        return any(r["type"] == rel_type for r in self._rels)

    @property
    def _relationships(self) -> list[Any]:
        """Compatibility property exposing objects with .type, .target, .id."""

        class _RelProxy:
            def __init__(self, d: dict[str, str]) -> None:
                self.id = d["id"]
                self.type = d["type"]
                self.target = d["target"]
                self.target_mode = d.get("target_mode", "Internal")

        return [_RelProxy(r) for r in self._rels]

    def add(
        self,
        rel_type: str,
        target: str,
        target_mode: str = "Internal",
        rel_id: str | None = None,
    ) -> str:
        """Add relationship and return its relationship ID (e.g. rId1)."""
        if not rel_id:
            # Skip ids already taken by relationships copied with explicit ids.
            taken = {r["id"] for r in self._rels}
            while f"rId{self._next_id}" in taken:
                self._next_id += 1
            rel_id = f"rId{self._next_id}"
            self._next_id += 1
        self._rels.append(
            {
                "id": rel_id,
                "type": rel_type,
                "target": target,
                "target_mode": target_mode,
            }
        )
        return rel_id

    def parts(self, owner: str, rel_type: str | None = None) -> dict[str, str]:
        """The part each internal relationship of ``owner`` leads to, by id.

        A target that leads out of the package is left out rather than failing the save.
        """
        found: dict[str, str] = {}
        for r in self._rels:
            if r["target_mode"] != "Internal" or rel_type not in (None, r["type"]):
                continue
            try:
                found[r["id"]] = str(resolve_part_uri(owner, r["target"]))
            except ValueError:
                continue
        return found

    def targets_of(self, rel_type: str) -> list[str]:
        """Targets of every relationship of ``rel_type``."""
        return [r["target"] for r in self._rels if r["type"] == rel_type]

    def retarget(self, kind: str, target: str) -> None:
        """Point the relationship whose type ends in ``/kind`` at ``target``."""
        for r in self._rels:
            if r["type"].endswith(f"/{kind}"):
                r["target"] = target
                return

    def remove_type(self, rel_type: str) -> list[str]:
        """Drop every relationship of ``rel_type``; return their targets."""
        removed = self.targets_of(rel_type)
        self._rels = [r for r in self._rels if r["type"] != rel_type]
        return removed

    def remove_target(self, rel_type: str, part: str, owner: str) -> None:
        """Drop the relationships of ``rel_type`` from ``owner`` to the part ``part``."""
        self._rels = [
            r
            for r in self._rels
            if r["type"] != rel_type or resolve_part_uri(owner, r["target"]) != part
        ]

    def to_xml(self) -> bytes:
        """Serialize relationship list into .rels XML bytes."""
        root = ET.Element(f"{{{NS_RELS}}}Relationships", nsmap={None: NS_RELS})
        for r in self._rels:
            attrib = {"Id": r["id"], "Type": r["type"], "Target": r["target"]}
            if r["target_mode"] != "Internal":
                attrib["TargetMode"] = r["target_mode"]
            ET.SubElement(root, f"{{{NS_RELS}}}Relationship", **attrib)
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def color_to_xml(
    color: str | None,
    alpha: float | None = None,
    design: DesignTemplate | None = None,
) -> str:
    """Generate <a:srgbClr> or <a:schemeClr> XML element."""
    alpha_xml = ""
    if alpha is not None and 0.0 <= alpha < 1.0:
        alpha_val = int(round(alpha * 100000))
        alpha_xml = f'<a:alpha val="{alpha_val}"/>'

    c = color or "#000000"
    if "|" in c:
        base, mods = split_color_token(c)
        if base in SCHEME_COLORS:
            mods_xml = "".join(
                f'<a:{m["name"]} val="{int(m["val"])}"/>' for m in mods if m["name"].isalnum()
            )
            return f'<a:schemeClr val="{base}">{mods_xml}{alpha_xml}</a:schemeClr>'
    if c and not c.startswith("#") and c in SCHEME_COLORS:
        return (
            f'<a:schemeClr val="{c}">{alpha_xml}</a:schemeClr>'
            if alpha_xml
            else f'<a:schemeClr val="{c}"/>'
        )

    if design is not None:
        resolved = resolve_color(c, design).replace("#", "").upper()
    else:
        resolved = c.replace("#", "").upper()

    if len(resolved) != 6:
        resolved = "000000"

    return (
        f'<a:srgbClr val="{resolved}">{alpha_xml}</a:srgbClr>'
        if alpha_xml
        else f'<a:srgbClr val="{resolved}"/>'
    )


def fill_to_xml(
    fill: Fill | None,
    design: DesignTemplate | None = None,
    embed_rid: str | None = None,
) -> str:
    """Generate DrawingML fill XML (<a:solidFill>, <a:noFill>, etc.)."""
    if not fill or fill.type == "none":
        return "<a:noFill/>"

    if fill.type == "solid":
        clr_elem = color_to_xml(fill.color, fill.alpha, design)
        return f"<a:solidFill>{clr_elem}</a:solidFill>"

    if fill.type == "grad":
        stops = sorted(fill.stops, key=lambda s: s.get("p", 0.0))
        if len(stops) < 2:
            stops = [{"p": 0.0, "c": "#FFFFFF"}, {"p": 1.0, "c": "#000000"}]
        gs_items: list[str] = []
        for s in stops:
            pos = int(round(min(1.0, max(0.0, float(s.get("p", 0.0)))) * 100000))
            color = s.get("c", "#000000")
            # The theme colour the stop was read from, as long as that is what it looks like.
            source = s.get("src")
            if isinstance(source, str) and resolve_color(source, design, "") == color:
                color = source
            c_xml = color_to_xml(color, s.get("a", 1.0), design)
            gs_items.append(f'<a:gs pos="{pos}">{c_xml}</a:gs>')
        gs_lst = "".join(gs_items)
        path_kind = getattr(fill, "path", "lin") or "lin"
        if path_kind in ("circle", "rect", "shape"):
            ftr = getattr(fill, "fill_to_rect", None)
            ftr_xml = ""
            if ftr is not None:
                ftr_xml = (
                    f'<a:fillToRect l="{round(ftr[0] * 100000)}" t="{round(ftr[1] * 100000)}" '
                    f'r="{round(ftr[2] * 100000)}" b="{round(ftr[3] * 100000)}"/>'
                )
            grad_geom = f'<a:path path="{escape_xml(path_kind)}">{ftr_xml}</a:path>'
        else:
            ang_val = int(round((((fill.angle % 360) + 360) % 360) * 60000))
            grad_geom = f'<a:lin ang="{ang_val}" scaled="1"/>'
        rot = "1" if getattr(fill, "rot_with_shape", True) else "0"
        flip = f'flip="{fill.tile_flip}" ' if fill.tile_flip else ""
        if fill.tile_rect is not None:
            sides = zip("ltrb", (round(v * 100000) for v in fill.tile_rect), strict=True)
            grad_geom += "<a:tileRect" + "".join(f' {k}="{v}"' for k, v in sides if v) + "/>"
        return (
            f'<a:gradFill {flip}rotWithShape="{rot}">'
            f"<a:gsLst>{gs_lst}</a:gsLst>{grad_geom}</a:gradFill>"
        )

    if fill.type == "patt":
        prst = fill.pattern or "pct50"
        fg_clr = color_to_xml(fill.fg or "#000000", design=design)
        bg_clr = color_to_xml(fill.bg or "#FFFFFF", getattr(fill, "bg_alpha", 1.0), design=design)
        return (
            f'<a:pattFill prst="{prst}">'
            f"<a:fgClr>{fg_clr}</a:fgClr>"
            f"<a:bgClr>{bg_clr}</a:bgClr>"
            "</a:pattFill>"
        )

    if fill.type == "img" and embed_rid:
        ftr = getattr(fill, "fill_to_rect", None)
        fill_rect = "<a:fillRect/>"
        if ftr is not None:
            fill_rect = (
                f'<a:fillRect l="{round(ftr[0] * 100000)}" t="{round(ftr[1] * 100000)}" '
                f'r="{round(ftr[2] * 100000)}" b="{round(ftr[3] * 100000)}"/>'
            )
        effects, extensions = split_effects(fill.blip_effects)
        if fill.alpha < 1.0:
            amount = round(max(0.0, fill.alpha) * 100000)
            effects += f'<a:alphaModFix amt="{amount}"/>'
        inner = effects + extensions
        blip = f'<a:blip r:embed="{embed_rid}"' + (f">{inner}</a:blip>" if inner else "/>")
        if fill.src_rect is not None:
            sides = zip("ltrb", (round(v * 100000) for v in fill.src_rect), strict=True)
            blip += "<a:srcRect" + "".join(f' {k}="{v}"' for k, v in sides if v) + "/>"
        mode = tile_to_xml(fill.tile_attrs) if fill.tile else f"<a:stretch>{fill_rect}</a:stretch>"
        return f'<a:blipFill dpi="0" rotWithShape="1">{blip}{mode}</a:blipFill>'

    return ""


def line_to_xml(
    line: Line | None,
    design: DesignTemplate | None = None,
    tag: str = "a:ln",
) -> str:
    """Generate DrawingML line XML (<a:ln>)."""
    # A width of 0 is a hairline, the thinnest line there is, not a missing one (#1278).
    if not line or line.type == "none" or line.width < 0:
        return f"<{tag}><a:noFill/></{tag}>"

    w_emu = pt_to_emu(line.width, default=9525)
    attrs = [f'w="{w_emu}"']
    cap = getattr(line, "cap", None)
    if cap:
        attrs.append(f'cap="{cap}"')
    cmpd = getattr(line, "cmpd", None)
    if cmpd and cmpd != "sng":
        attrs.append(f'cmpd="{cmpd}"')

    attr_str = " ".join(attrs)
    alpha = getattr(line, "alpha", 1.0)
    c_xml = color_to_xml(line.color, alpha, design)
    inner = f"<a:solidFill>{c_xml}</a:solidFill>"
    grad = getattr(line, "grad", None)
    if grad is not None:
        inner = line.grad_xml or fill_to_xml(grad, design)

    custom_dash = getattr(line, "custom_dash", None)
    if custom_dash:
        ds_xml = "".join(
            f'<a:ds d="{int(round(float(custom_dash[i]) * 100000))}" '
            f'sp="{int(round(float(custom_dash[i + 1] if i + 1 < len(custom_dash) else custom_dash[i]) * 100000))}"/>'  # noqa: E501
            for i in range(0, len(custom_dash), 2)
        )
        inner += f"<a:custDash>{ds_xml}</a:custDash>"
    elif line.dash and line.dash != "solid":
        inner += f'<a:prstDash val="{line.dash}"/>'

    join = getattr(line, "join", None)
    if join in ("round", "bevel", "miter") and join != "miter":
        inner += f"<a:{join}/>"

    # Schema order: ... prstDash/custDash, (round|bevel|miter), headEnd, tailEnd
    for end_tag, end in (("a:headEnd", line.head), ("a:tailEnd", line.tail)):
        if isinstance(end, dict) and end.get("type") and end["type"] != "none":
            end_attrs = f'type="{end["type"]}"'
            for key in ("w", "len"):
                if end.get(key):
                    end_attrs += f' {key}="{end[key]}"'
            inner += f"<{end_tag} {end_attrs}/>"

    return f"<{tag} {attr_str}>{inner}</{tag}>"


def shadow_to_xml(
    shadow: Shadow | None,
    design: DesignTemplate | None = None,
    glow: dict[str, Any] | None = None,
    kept: dict[str, str] | None = None,
) -> str:
    """Generate DrawingML effects XML (<a:effectLst> with outerShdw and/or glow).

    ``kept`` holds the effects without a model (:mod:`atboffice.drawing.effect_list`).
    """
    parts: dict[str, str] = {}
    if isinstance(glow, dict):
        rad_emu = pt_to_emu(glow_radius(glow), default=50800)
        g_clr = color_to_xml(
            str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)), design
        )
        rad_attr = f' rad="{rad_emu}"' if rad_emu else ""  # 0 is what leaving it out means
        parts["glow"] = f"<a:glow{rad_attr}>{g_clr}</a:glow>"
    if shadow:
        kept_attrs = kept_shadow_attrs(shadow)
        dist_emu = pt_to_emu(shadow.dist, default=12700)
        blur_emu = pt_to_emu(shadow.blur, default=25400)
        dir_val = int(round((((shadow.angle % 360) + 360) % 360) * 60000))
        clr_xml = color_to_xml(shadow.color, shadow.alpha, design)
        # algn only places the sx/sy scale, so an unscaled shadow keeps the plain "tl".
        sx = float(getattr(shadow, "sx", 1.0))
        sy = float(getattr(shadow, "sy", 1.0))
        scale = ""
        algn = "tl"
        if sx != 1.0 or sy != 1.0:
            scale = f' sx="{int(round(sx * 100000))}" sy="{int(round(sy * 100000))}"'
            algn = getattr(shadow, "algn", "b") or "b"
        attrs = (
            f'blurRad="{blur_emu}" dist="{dist_emu}" '
            f'dir="{dir_val}"{scale} algn="{algn}" rotWithShape="0"'
        )
        if kept_attrs is not None:
            attrs = " ".join(f'{name}="{escape_xml(v)}"' for name, v in kept_attrs.items())
        head = f"a:outerShdw {attrs}" if attrs else "a:outerShdw"
        parts["outerShdw"] = f"<{head}>{clr_xml}</a:outerShdw>"
    return merged_effects_xml(parts, kept)


def transform_to_xml(
    shape: Any,
    tag: str = "a:xfrm",
    extra: str = "",
) -> str:
    """Generate transform element (<a:xfrm> or <p:xfrm>)."""
    attrs: list[str] = []
    if tag != "p:xfrm":
        if getattr(shape, "rot", 0.0):
            rot_val = int(round((((shape.rot % 360) + 360) % 360) * 60000))
            attrs.append(f'rot="{rot_val}"')
        if getattr(shape, "flip_h", False):
            attrs.append('flipH="1"')
        if getattr(shape, "flip_v", False):
            attrs.append('flipV="1"')

    attr_str = f" {' '.join(attrs)}" if attrs else ""
    x, y, w, h = written_box(shape, turned=tag != "p:xfrm")
    x_emu = pt_to_emu(x)
    y_emu = pt_to_emu(y)
    w_emu = max(0, pt_to_emu(w))
    h_emu = max(0, pt_to_emu(h))

    return (
        f"<{tag}{attr_str}>"
        f'<a:off x="{x_emu}" y="{y_emu}"/>'
        f'<a:ext cx="{w_emu}" cy="{h_emu}"/>'
        f"{extra}"
        f"</{tag}>"
    )


def geometry_to_xml(shape: Any) -> str:
    """Generate preset or custom geometry XML (<a:prstGeom> or <a:custGeom>)."""
    geom = getattr(shape, "geom", "rect") or "rect"
    if geom in ("poly", "freeform") and getattr(shape, "poly", None):
        sx = float(getattr(shape, "x", 0.0) or 0.0)
        sy = float(getattr(shape, "y", 0.0) or 0.0)
        w_emu = max(1, pt_to_emu(max(1.0, float(getattr(shape, "w", 1.0) or 1.0))))
        h_emu = max(1, pt_to_emu(max(1.0, float(getattr(shape, "h", 1.0) or 1.0))))
        cmds: list[str] = []
        for idx, pt in enumerate(shape.poly):
            px_emu = pt_to_emu(float(pt[0]) - sx)
            py_emu = pt_to_emu(float(pt[1]) - sy)
            tag = "a:moveTo" if idx == 0 else "a:lnTo"
            cmds.append(f'<{tag}><a:pt x="{px_emu}" y="{py_emu}"/></{tag}>')
        return (
            "<a:custGeom>"
            "<a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/>"
            '<a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="{w_emu}" h="{h_emu}">{"".join(cmds)}</a:path></a:pathLst>'
            "</a:custGeom>"
        )
    if geom == "custom" and getattr(shape, "custom_path", None):
        paths = shape.custom_path.get("paths") or []
        p_xml: list[str] = []
        for p_info in paths:
            pw_emu = max(1, pt_to_emu(float(p_info.get("w", getattr(shape, "w", 100.0)) or 100.0)))
            ph_emu = max(1, pt_to_emu(float(p_info.get("h", getattr(shape, "h", 100.0)) or 100.0)))
            cmds = []
            for cmd in p_info.get("cmds", []):
                op = cmd[0]
                if op == "M" and len(cmd) >= 3:
                    x_e, y_e = pt_to_emu(cmd[1]), pt_to_emu(cmd[2])
                    cmds.append(f'<a:moveTo><a:pt x="{x_e}" y="{y_e}"/></a:moveTo>')
                elif op == "L" and len(cmd) >= 3:
                    cmds.append(
                        f'<a:lnTo><a:pt x="{pt_to_emu(cmd[1])}" y="{pt_to_emu(cmd[2])}"/></a:lnTo>'
                    )
                elif op == "C" and len(cmd) >= 7:
                    pts = "".join(
                        f'<a:pt x="{pt_to_emu(cmd[i])}" y="{pt_to_emu(cmd[i + 1])}"/>'
                        for i in (1, 3, 5)
                    )
                    cmds.append(f"<a:cubicBezTo>{pts}</a:cubicBezTo>")
                elif op == "Q" and len(cmd) >= 5:
                    pts = "".join(
                        f'<a:pt x="{pt_to_emu(cmd[i])}" y="{pt_to_emu(cmd[i + 1])}"/>'
                        for i in (1, 3)
                    )
                    cmds.append(f"<a:quadBezTo>{pts}</a:quadBezTo>")
                elif op == "A" and len(cmd) >= 5:
                    wr_e = pt_to_emu(cmd[1])
                    hr_e = pt_to_emu(cmd[2])
                    st_a = int(round(float(cmd[3]) * 60000.0))
                    sw_a = int(round(float(cmd[4]) * 60000.0))
                    cmds.append(f'<a:arcTo wR="{wr_e}" hR="{hr_e}" stAng="{st_a}" swAng="{sw_a}"/>')
                elif op == "Z":
                    cmds.append("<a:close/>")
            p_xml.append(f'<a:path w="{pw_emu}" h="{ph_emu}">{"".join(cmds)}</a:path>')
        return (
            "<a:custGeom>"
            "<a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/>"
            '<a:rect l="0" t="0" r="r" b="b"/>'
            f"<a:pathLst>{''.join(p_xml)}</a:pathLst>"
            "</a:custGeom>"
        )
    adj_dict = getattr(shape, "adj", None) or {}
    gds = "".join(
        f'<a:gd name="{escape_xml(str(k))}" fmla="val {int(round(float(v)))}"/>'
        for k, v in adj_dict.items()
        if isinstance(v, (int, float))
    )
    av_xml = f"<a:avLst>{gds}</a:avLst>" if gds else "<a:avLst/>"
    return f'<a:prstGeom prst="{geom}">{av_xml}</a:prstGeom>'


def hf_ext_to_xml(hf: Any) -> str:
    """Serialize HeaderFooterSettings into a <p:extLst><p:ext><atb:hf .../></p:ext></p:extLst>."""
    if hf is None:
        return ""
    attrs = [
        f'dt="{"1" if getattr(hf, "dt", False) else "0"}"',
        f'dtAuto="{"1" if getattr(hf, "dt_auto", True) else "0"}"',
        f'dtFmt="{escape_xml(str(getattr(hf, "dt_fmt", "datetime1") or "datetime1"))}"',
        f'dtText="{escape_xml(str(getattr(hf, "dt_text", "") or ""))}"',
        f'num="{"1" if getattr(hf, "num", False) else "0"}"',
        f'ftr="{"1" if getattr(hf, "ftr", False) else "0"}"',
        f'ftrText="{escape_xml(str(getattr(hf, "ftr_text", "") or ""))}"',
        f'notOnTitle="{"1" if getattr(hf, "not_on_title", False) else "0"}"',
    ]
    return (
        f'<p:extLst><p:ext uri="{ATB_HF_EXT_URI}">'
        f'<atb:hf xmlns:atb="{NS_ATB}" {" ".join(attrs)}/>'
        "</p:ext></p:extLst>"
    )
