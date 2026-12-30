# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Groups, embedded objects and theme effects in a saved package (#871).

The functions take the :class:`DocxWriter` that is saving: it owns the relationships,
the media parts and the builders of single shapes and pictures.
"""

from __future__ import annotations

import copy
import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.io.docx_reader import normalize_strict_namespaces
from atboffice.modules.writer.io.drawing_patch import (
    NS_A,
    NS_O,
    NS_PIC,
    NS_V,
    NS_WP,
    PICTURE,
    RAW_EDITS_KEY,
    effect_list,
    patch_drawing_geometry,
)
from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import Relationship, resolve_part_uri

if TYPE_CHECKING:
    from atboffice.modules.writer.io.docx_writer import DocxWriter

logger = logging.getLogger(__name__)

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
NS_WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
REL_THEME = NS_R + "/theme"
REL_IMAGE = NS_R + "/image"
REL_PACKAGE = NS_R + "/package"
REL_OLE = NS_R + "/oleObject"
PICTURE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "tif": "image/tiff",
    "emf": "image/x-emf",
    "wmf": "image/x-wmf",
}
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"

#: ``Document.settings`` key: the theme effects chosen in Quire, a THEME_EFFECTS key.
THEME_EFFECTS_KEY = "themeEffects"

_MEMBER_TAGS = (
    f"{{{NS_WPS}}}wsp",
    f"{{{NS_PIC}}}pic",
    f"{{{NS_WPG}}}wgp",
    f"{{{NS_WPG}}}grpSp",
)
_FILLS = ("noFill", "solidFill", "gradFill", "blipFill", "pattFill")


def _emu(points: float) -> str:
    return str(int(round(float(points) * 12700)))


def _a(tag: str) -> str:
    return f"{{{NS_A}}}{tag}"


def _wpg(tag: str) -> str:
    return f"{{{NS_WPG}}}{tag}"


# -- groups ------------------------------------------------------------------------------


def _props_of(member: Any) -> Any:
    """The ``spPr`` / ``grpSpPr`` of a group member."""
    return next(c for c in member if ET.QName(c).localname in ("spPr", "grpSpPr"))


def _place(member: Any, x: float, y: float, width: float, height: float) -> None:
    """Put a member at ``x``, ``y`` with the given size, in the group's points."""
    props = _props_of(member)
    xfrm = props.find(_a("xfrm"))
    if xfrm is None:
        xfrm = ET.Element(_a("xfrm"))
        props.insert(0, xfrm)
    for tag, names, values in (
        ("off", ("x", "y"), (x, y)),
        ("ext", ("cx", "cy"), (width, height)),
    ):
        el = xfrm.find(_a(tag))
        if el is None:
            el = ET.Element(_a(tag))
            xfrm.insert(0 if tag == "off" else 1, el)
        for name, value in zip(names, values, strict=True):
            el.set(name, _emu(value))


def _own_drawing(writer: DocxWriter, item: Any) -> Any:
    """The drawing ``item`` would be saved as on its own."""
    if item.raw_xml:
        elem = writer._stored_drawing(item)
        if next(elem.iter(*_MEMBER_TAGS), None) is not None:
            return elem
        item = copy.copy(item)  # VML: written from the model
        item.raw_xml = None
    if item.image_part and not getattr(item, "children", None):
        return writer._build_picture_drawing_elem(item)
    return writer._build_shape_drawing_elem(item)


def _member(writer: DocxWriter, item: Any) -> Any | None:
    drawing = _own_drawing(writer, item)
    member = next(drawing.iter(*_MEMBER_TAGS), None) if drawing is not None else None
    if member is None:
        logger.warning("Left out %s, which cannot be saved inside a group", item.name)
        return None
    name = item.name or "Shape"
    if member.tag == _wpg("wgp"):
        member.tag = _wpg("grpSp")
        if member.find(_wpg("cNvPr")) is None:
            member.insert(0, ET.Element(_wpg("cNvPr")))
        head = member.find(_wpg("cNvPr"))
    elif member.tag == f"{{{NS_WPS}}}wsp":
        head = member.find(f"{{{NS_WPS}}}cNvPr")
        if head is None:
            head = ET.Element(f"{{{NS_WPS}}}cNvPr")
            member.insert(0, head)
    else:
        head = next(member.iter(f"{{{NS_PIC}}}cNvPr"), None)
    if head is not None:
        head.set("id", str(writer._alloc_drawing_id(int(item.id or 0))))
        head.set("name", name)
        if item.hidden:
            head.set("hidden", "1")
    return member


def build_group(writer: DocxWriter, group: ShapeItem) -> Any:
    """``<w:drawing>`` with a ``wpg:wgp`` for a group made in Quire."""
    doc_id = writer._alloc_drawing_id(int(group.id or 0))
    name = group.name or f"Group {doc_id}"
    drawing, data = writer._build_drawing_container(group, doc_id, name, group.alt_text or "")
    data.set("uri", NS_WPG)
    wgp = ET.SubElement(data, _wpg("wgp"))
    ET.SubElement(wgp, _wpg("cNvGrpSpPr"))
    xfrm = ET.SubElement(ET.SubElement(wgp, _wpg("grpSpPr")), _a("xfrm"))
    if group.rotation:
        xfrm.set("rot", _angle(group.rotation))
    for flag, on in (("flipH", group.flip_h), ("flipV", group.flip_v)):
        if on:
            xfrm.set(flag, "1")
    size = {"cx": _emu(group.width), "cy": _emu(group.height)}
    ET.SubElement(xfrm, _a("off"), x="0", y="0")
    ET.SubElement(xfrm, _a("ext"), **size)
    ET.SubElement(xfrm, _a("chOff"), x="0", y="0")
    ET.SubElement(xfrm, _a("chExt"), **size)
    effects = effect_list(group)
    if len(effects):
        xfrm.getparent().append(effects)
    for child in group.children:
        member = _member(writer, child.item)
        if member is not None:
            _place(member, child.x, child.y, child.item.width, child.item.height)
            wgp.append(member)
    return drawing


def _angle(degrees: float) -> str:
    return str(int(round(float(degrees) * 60000)) % 21600000)


def split_group_xml(group: ShapeItem) -> list[str | None]:
    """The XML each member of a group read from a file needs to stand on its own.

    One entry per member, in order; None where the member is saved from the model, as for
    a VML group. A member filled by its group takes the group's fill along.
    """
    none: list[str | None] = [None] * len(group.children)
    if not group.raw_xml:
        return none
    root = ET.fromstring(normalize_strict_namespaces(group.raw_xml) or group.raw_xml)
    wgp = next(root.iter(_wpg("wgp")), None)
    if wgp is None:
        return none
    members = [m for m in wgp if m.tag in _MEMBER_TAGS or ET.QName(m).localname == "cxnSp"]
    if len(members) != len(group.children):
        # Charts and diagrams are members as well, once they could be read (#1223).
        members = [
            m
            for m in wgp
            if m.tag in _MEMBER_TAGS or ET.QName(m).localname in ("cxnSp", "graphicFrame")
        ]
    if len(members) != len(group.children):
        logger.warning("Group %s has members Quire does not show; rebuilding them", group.name)
        return none
    container = next(
        a for a in wgp.iterancestors() if ET.QName(a).localname in ("anchor", "inline")
    )
    group_fill = next((f for f in _props_of(wgp) if ET.QName(f).localname in _FILLS), None)
    out: list[str | None] = []
    for member, child in zip(members, group.children, strict=True):
        drawing = ET.Element(f"{{{NS_W}}}drawing")
        own = copy.deepcopy(container)
        drawing.append(own)
        data = next(own.iter(_a("graphicData")))
        for old in list(data):
            data.remove(old)
        member = copy.deepcopy(member)
        for inherited in list(member.iter(_a("grpFill"))):
            if group_fill is not None:
                inherited.getparent().replace(inherited, copy.deepcopy(group_fill))
        if member.tag == _wpg("graphicFrame"):
            framed = next(member.iter(_a("graphicData")))
            data.set("uri", framed.get("uri", ""))
            data.extend(list(framed))
        else:
            _place(member, 0.0, 0.0, child.item.width, child.item.height)
            data.append(member)
        if member.tag == _wpg("grpSp"):
            member.tag = _wpg("wgp")
            head = member.find(_wpg("cNvPr"))
            if head is not None:
                member.remove(head)
            data.set("uri", NS_WPG)
        elif member.tag != _wpg("graphicFrame"):
            data.set("uri", NS_PIC if member.tag == f"{{{NS_PIC}}}pic" else NS_WPS)
        extent = own.find(f"{{{NS_WP}}}extent")
        if extent is not None:
            extent.set("cx", _emu(child.item.width))
            extent.set("cy", _emu(child.item.height))
        doc_pr = own.find(f"{{{NS_WP}}}docPr")
        if doc_pr is not None:
            doc_pr.set("name", child.item.name or doc_pr.get("name", ""))
            for attr in ("descr", "title", "hidden"):
                doc_pr.attrib.pop(attr, None)
        out.append(ET.tostring(drawing, encoding="unicode"))
    return out


# -- pictures changed or compressed --------------------------------------------------------


def picture_was_changed(item: Any) -> bool:
    """True when a picture read from a file now shows other bytes (#872)."""
    raw = getattr(item, "raw_data", None)
    return (
        isinstance(raw, dict) and bool(raw.get("bytes")) and PICTURE in raw.get(RAW_EDITS_KEY, ())
    )


def relink_picture(writer: DocxWriter, elem: Any, item: PictureItem) -> None:
    """Store the new bytes of ``item`` and point the picture in ``elem`` at them."""
    ext = str(item.raw_data.get("ext") or "png")
    target = _add_part(
        writer,
        "media/image",
        ext,
        bytes(item.raw_data["bytes"]),
        PICTURE_TYPES.get(ext, "image/png"),
    )
    r_id = _relate(writer, REL_IMAGE, target)
    for blip in elem.iter(_a("blip")):
        blip.set(f"{{{NS_R}}}embed", r_id)
        blip.attrib.pop(f"{{{NS_R}}}link", None)
        for ext_lst in blip.findall(_a("extLst")):  # an SVG or a layered copy of the old one
            blip.remove(ext_lst)
    for image in elem.iter(f"{{{NS_V}}}imagedata"):
        image.set(f"{{{NS_R}}}id", r_id)


# -- embedded and linked objects -----------------------------------------------------------


def is_new_object(item: Any) -> bool:
    """True for a file inserted in this session, which is saved from ``raw_data["ole"]``."""
    raw = getattr(item, "raw_data", None)
    return isinstance(raw, dict) and isinstance(raw.get("ole"), dict)


def _part_name(writer: DocxWriter, target: str) -> str:
    return str(resolve_part_uri(writer._main_path, target))


def _add_part(writer: DocxWriter, stem: str, ext: str, data: bytes, content_type: str) -> str:
    """Add a part under a free name; returns its target relative to the document."""
    index = 1
    while True:
        target = f"{stem}{index}.{ext}"
        path = _part_name(writer, target)
        in_source = writer.source_pkg is not None and writer.source_pkg.has_part(path)
        if not in_source and path not in writer._added_media:
            writer._added_media[path] = (data, content_type)
            return target
        index += 1


def _relate(writer: DocxWriter, kind: str, target: str, mode: str = "Internal") -> str:
    r_id = writer._gen_r_id()
    writer.rels.append(Relationship(id=r_id, type=kind, target=target, target_mode=mode))
    return r_id


def build_object(writer: DocxWriter, item: PictureItem) -> Any:
    """``<w:object>``: the picture of an embedded or linked file and the file itself."""
    from atboffice.modules.presentation.tools.embedded_objects import OBJECT_TYPES, PACKAGE_TYPES

    ole = item.raw_data["ole"]
    ext = str(ole["ext"])
    prog_id, content_type = OBJECT_TYPES[ext]
    picture = _add_part(writer, "media/image", "png", bytes(item.raw_data["bytes"]), "image/png")
    picture_id = _relate(writer, REL_IMAGE, picture)
    link = str(ole.get("link") or "")
    if link:
        file_id = _relate(writer, REL_OLE, link, "External")
    else:
        target = _add_part(writer, "embeddings/object", ext, bytes(ole["data"]), content_type)
        file_id = _relate(writer, REL_PACKAGE if ext in PACKAGE_TYPES else REL_OLE, target)

    number = writer._alloc_drawing_id(int(item.id or 0))
    shape_id = f"_x0000_i{1024 + number}"
    elem = ET.Element(f"{{{NS_W}}}object")
    elem.set(f"{{{NS_W}}}dxaOrig", str(round(item.width * 20)))
    elem.set(f"{{{NS_W}}}dyaOrig", str(round(item.height * 20)))
    shape = ET.SubElement(elem, f"{{{NS_V}}}shape")
    shape.set("id", shape_id)
    shape.set("style", f"width:{item.width:g}pt;height:{item.height:g}pt")
    shape.set(f"{{{NS_O}}}ole", "")
    if item.alt_text:
        shape.set("alt", item.alt_text)
    image = ET.SubElement(shape, f"{{{NS_V}}}imagedata")
    image.set(f"{{{NS_R}}}id", picture_id)
    image.set(f"{{{NS_O}}}title", item.alt_text or "")
    entry = ET.SubElement(elem, f"{{{NS_O}}}OLEObject")
    for name, value in (
        ("Type", "Link" if link else "Embed"),
        ("ProgID", prog_id),
        ("ShapeID", shape_id),
        ("DrawAspect", "Icon"),
        ("ObjectID", f"_{1500000000 + number}"),
    ):
        entry.set(name, value)
    entry.set(f"{{{NS_R}}}id", file_id)
    if link:
        entry.set("UpdateMode", "Always")
        ET.SubElement(entry, f"{{{NS_O}}}LockedField").text = "false"
    patch_drawing_geometry(elem, item)
    return elem


# -- theme effects ---------------------------------------------------------------------------


def _effect_rows(settings: dict[str, Any]) -> list[Any] | None:
    from atboffice.modules.presentation.models.theme_effects import THEME_EFFECTS

    entry = THEME_EFFECTS.get(str(settings.get(THEME_EFFECTS_KEY) or ""))
    return entry[1] if entry is not None else None


def sync_theme_rel(writer: DocxWriter) -> None:
    """Relate a theme part when effects were chosen for a document without a theme."""
    if _effect_rows(writer.doc.settings) is not None and not any(
        r.type == REL_THEME for r in writer.rels
    ):
        _relate(writer, REL_THEME, "theme/theme1.xml")


def theme_part(writer: DocxWriter) -> tuple[str, bytes] | None:
    """``(part name, XML)`` of the theme with the chosen effects; None when untouched."""
    from atboffice.modules.presentation.io.writer_patch import effect_styles_xml
    from atboffice.modules.presentation.io.writer_templates import build_theme_xml
    from atboffice.modules.writer.io.docx_shapes import load_theme_colors

    rows = _effect_rows(writer.doc.settings)
    rel = next((r for r in writer.rels if r.type == REL_THEME), None)
    if rows is None or rel is None:
        return None
    path = _part_name(writer, rel.target)
    if writer.source_pkg is not None and writer.source_pkg.has_part(path):
        root = ET.fromstring(writer.source_pkg.read_part(path))
    else:
        colors = {**load_theme_colors(None), **writer.doc.theme_colors}
        design: Any = SimpleNamespace(
            colors=SimpleNamespace(**colors),
            fonts={"major": "Cambria", "minor": "Calibri"},
            effects=rows,
        )
        root = ET.fromstring(build_theme_xml(design))
    old = root.find(f".//{_a('effectStyleLst')}")
    if old is None:
        logger.warning("The theme has no effect styles; its effects stay as they are")
        return None
    new = effect_styles_xml(SimpleNamespace(effects=rows))  # type: ignore[arg-type]
    old.getparent().replace(
        old,
        ET.fromstring(new.replace("<a:effectStyleLst>", f'<a:effectStyleLst xmlns:a="{NS_A}">', 1)),
    )
    return path, ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
