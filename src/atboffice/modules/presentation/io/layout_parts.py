# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ppt/slideLayouts`` parts of the layouts a person made (#812).

A new layout becomes a new part. A layout that came from the file is patched in place:
only its name, background, placeholder boxes and added or removed objects change, and
everything else PowerPoint wrote (list styles, prompts, extensions) stays.
"""

from __future__ import annotations

import copy
import logging
import posixpath
import re
from collections.abc import Callable
from typing import Any

from atboffice.modules.presentation.io.writer_patch import set_part_background
from atboffice.modules.presentation.io.writer_slide import slide_to_xml
from atboffice.modules.presentation.io.xml_utils import (
    CT_SLIDE_LAYOUT,
    CT_SLIDE_MASTER,
    NS_A,
    NS_P,
    NS_R,
    REL_SLIDE_LAYOUT,
    REL_SLIDE_MASTER,
    XML_DECL,
    RelationshipBuilder,
    pt_to_emu,
)
from atboffice.modules.presentation.models.custom_layouts import CUSTOM_PREFIX, CustomLayout
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.layouts import LAYOUT_MAP, PROMPTS, make_placeholder
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import Paragraph, TextRun
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, SourcePackage

logger = logging.getLogger(__name__)

_A = f"{{{NS_A}}}"
_P = f"{{{NS_P}}}"
_RID = f"{{{NS_R}}}id"
_TRANSITIONAL_ROOT = "http://schemas.openxmlformats.org"
_STRICT_ROOT = "http://purl.oclc.org/ooxml"
_CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
_ROOT_TAG = re.compile(rb"<(?:\w+:)?sldLayout\b[^>]*>")
_LAYOUT_PART = re.compile(r"ppt/slideLayouts/slideLayout(\d+)\.xml$")

#: Master and layout ids share one range, which starts here.
_FIRST_LAYOUT_ID = 2147483648

#: (type, ``sz``, idx, name, default box) of the footers a new layout has.
_FOOTERS = (
    ("dt", "half", 10, "Date Placeholder", (48.0, 491.6, 224.0, 37.5)),
    ("ftr", "quarter", 11, "Footer Placeholder", (328.0, 491.6, 304.0, 37.5)),
    ("sldNum", "quarter", 12, "Slide Number Placeholder", (688.0, 491.6, 224.0, 37.5)),
)

#: Makes the resolver that writes a part's pictures and links and adds its relationships.
ResolverFactory = Callable[[Slide, str, RelationshipBuilder], Callable[[str], str]]


def custom_layout_key(part: str) -> str:
    """The key of the custom layout loaded from ``part``."""
    return f"{CUSTOM_PREFIX}{posixpath.splitext(posixpath.basename(part))[0]}"


def _root_attr(xml_bytes: bytes, name: str) -> str | None:
    tag = _ROOT_TAG.search(xml_bytes)
    hit = (
        re.search(rb"\s" + name.encode() + rb"\s*=\s*[\"']([^\"']*)", tag.group()) if tag else None
    )
    return hit.group(1).decode("utf-8", "replace") if hit else None


def is_custom_layout_part(xml_bytes: bytes) -> bool:
    """Whether a person made this layout: PowerPoint marks it drawn and gives it no type."""
    return _root_attr(xml_bytes, "userDrawn") in ("1", "true") and _root_attr(
        xml_bytes, "type"
    ) in (None, "cust")


# -- layout XML --------------------------------------------------------------------------


def _pseudo_slide(layout: CustomLayout, design: DesignTemplate, frames: list[Any]) -> Slide:
    shapes = []
    for frame in frames:
        shape = make_placeholder(frame, design)
        prompt = PROMPTS.get(frame["type"]) or PROMPTS["body"]
        assert shape.text is not None
        shape.text.paragraphs = [Paragraph(level=0, runs=[TextRun(text=prompt)])]
        shapes.append(shape)
    shapes += copy.deepcopy(layout.shapes)
    return Slide(id=layout.key, layout="blank", design_id=design.id, shapes=shapes, bg=layout.bg)


def _set_box(sp: ET.Element, frame: dict[str, Any]) -> None:
    sp_pr = sp.find(f"{_P}spPr")
    if sp_pr is None:
        return
    xfrm = sp_pr.find(f"{_A}xfrm")
    if xfrm is None:
        xfrm = ET.Element(f"{_A}xfrm")
        sp_pr.insert(0, xfrm)
    for tag, names in (("off", ("x", "y")), ("ext", ("cx", "cy"))):
        el = xfrm.find(f"{_A}{tag}")
        if el is None:
            el = ET.SubElement(xfrm, f"{_A}{tag}")
        for attr, key in zip(names, ("x", "y") if tag == "off" else ("w", "h")):
            el.set(attr, str(pt_to_emu(frame[key])))


def _append_shapes(tree: ET.Element, added: list[ET.Element]) -> None:
    """Put ``added`` last in ``tree``, with ids that no shape there has yet."""
    ids = [int(v) for el in tree.iter(f"{_P}cNvPr") if (v := el.get("id") or "").isdigit()]
    next_id = max(ids, default=1) + 1
    ext_lst = tree.find(f"{_P}extLst")
    for top in added:
        for el in top.iter(f"{_P}cNvPr"):
            el.set("id", str(next_id))
            next_id += 1
        if ext_lst is not None:
            ext_lst.addprevious(top)
        else:
            tree.append(top)


def footer_kinds(design: DesignTemplate) -> list[str]:
    """The footer placeholders (dt, ftr, sldNum) the design's master has."""
    return [kind for kind, *_rest in _FOOTERS if kind in design.placeholder_frames]


def _footer_shapes(design: DesignTemplate, on_master: bool = False) -> list[ET.Element]:
    """The footer placeholders of a layout, or those the design's own master has."""
    out = []
    for ph_type, size, idx, name, default in _FOOTERS:
        if on_master:
            idx -= 8  # PowerPoint numbers them 2 to 4 on a master
            if ph_type not in design.placeholder_frames:
                continue
        body = (
            '<a:p><a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum">'
            '<a:rPr lang="en-US"/><a:t>‹#›</a:t></a:fld></a:p>'
            if ph_type == "sldNum"
            else '<a:p><a:endParaRPr lang="en-US"/></a:p>'
        )
        sp = ET.fromstring(
            f'<p:sp xmlns:p="{NS_P}" xmlns:a="{NS_A}"><p:nvSpPr><p:cNvPr id="0" name="{name}"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="{ph_type}" sz="{size}" idx="{idx}"/></p:nvPr></p:nvSpPr>'
            f"<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>{body}</p:txBody></p:sp>"
        )
        box = design.placeholder_frames.get(ph_type, default)
        _set_box(sp, dict(zip("xywh", box)))
        out.append(sp)
    return out


#: Transitional namespaces and their Strict OOXML names.
_STRICT = tuple(
    (uri.encode(), uri.replace(_TRANSITIONAL_ROOT, _STRICT_ROOT).replace("/2006", "").encode())
    for uri in (NS_P, NS_A, NS_R)
)


def _parse(xml_bytes: bytes) -> tuple[ET.Element, bool]:
    """A part's root in Transitional namespaces, and whether the part was Strict."""
    strict = _STRICT[0][1] in xml_bytes
    if strict:
        for plain, strict_uri in _STRICT:
            xml_bytes = xml_bytes.replace(b'"' + strict_uri + b'"', b'"' + plain + b'"')
    return ET.fromstring(xml_bytes), strict


def sync_master_footers(xml_bytes: bytes, design: DesignTemplate) -> bytes:
    """Give a slide master the footer placeholders its design has, and no others.

    One that is there already stays as it is.
    """
    root, strict = _parse(xml_bytes)
    tree = root.find(f"{_P}cSld/{_P}spTree")
    if tree is None:
        return xml_bytes
    kinds = {kind for kind, *_rest in _FOOTERS}
    here: set[str] = set()
    for sp in tree.findall(f"{_P}sp"):
        at = _placeholder_at(sp)
        if at is None or at[0] not in kinds:
            continue
        if at[0] in design.placeholder_frames:
            here.add(at[0])
        else:
            tree.remove(sp)
    new = [
        sp for sp in _footer_shapes(design, on_master=True) if _placeholder_at(sp)[0] not in here
    ]
    _append_shapes(tree, new)
    return _to_bytes(root, strict)


def _to_bytes(root: ET.Element, strict: bool = False) -> bytes:
    out = f"{XML_DECL}{ET.tostring(root, encoding='unicode')}".encode()
    if strict:
        for plain, strict_uri in _STRICT:
            out = out.replace(b'"' + plain + b'"', b'"' + strict_uri + b'"')
    return out


def build_custom_layout_xml(
    layout: CustomLayout, design: DesignTemplate, resolver: Callable[[str], str] | None = None
) -> bytes:
    """A complete ``<p:sldLayout>`` part for a layout made in Lectern."""
    slide = _pseudo_slide(layout, design, layout.frames)
    root = ET.fromstring(slide_to_xml(slide, design, resolver).encode("utf-8"))
    root.tag = f"{_P}sldLayout"
    root.set("preserve", "1")
    root.set("userDrawn", "1")
    if layout.hides_master:
        root.set("showMasterSp", "0")
    c_sld = root.find(f"{_P}cSld")
    c_sld.set("name", layout.name)
    tree = c_sld.find(f"{_P}spTree")
    _append_shapes(tree, _footer_shapes(design))
    return _to_bytes(root)


def _placeholder_at(sp: ET.Element) -> tuple[str, int] | None:
    ph = sp.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
    if ph is None:
        return None
    idx = ph.get("idx") or "0"
    return ph.get("type") or "body", int(idx) if idx.isdigit() else 0


def patch_layout_xml(
    xml_bytes: bytes,
    layout: CustomLayout,
    original: CustomLayout,
    design: DesignTemplate,
    resolver: Callable[[str], str] | None = None,
) -> bytes:
    """Write what changed between ``original`` and ``layout`` into the layout's own part."""
    root, strict = _parse(xml_bytes)
    c_sld = root.find(f"{_P}cSld")
    tree = c_sld.find(f"{_P}spTree") if c_sld is not None else None
    if c_sld is None or tree is None:
        return xml_bytes
    if layout.name != original.name:
        c_sld.set("name", layout.name)
    if layout.hides_master != original.hides_master:
        if layout.hides_master:
            root.set("showMasterSp", "0")
        else:
            root.attrib.pop("showMasterSp", None)
    if layout.bg is not None and layout.bg != original.bg:
        if layout.bg.type in ("none", "solid", "grad", "patt"):
            set_part_background(root, layout.bg, design)
        else:
            logger.warning("Layout %s: a picture background is not saved", layout.name)
    for sp in tree.findall(f"{_P}sp"):
        at = _placeholder_at(sp)
        old = original.frame(*at) if at is not None else None
        if at is None or old is None:
            continue
        frame = layout.frame(*at)
        if frame is None:
            tree.remove(sp)
        elif any(frame[k] != old[k] for k in "xywh"):
            _set_box(sp, frame)
    new_frames = [f for f in layout.frames if original.frame(f["type"], f["idx"]) is None]
    extra = ET.fromstring(
        slide_to_xml(_pseudo_slide(layout, design, new_frames), design, resolver).encode("utf-8")
    ).find(f"{_P}cSld/{_P}spTree")
    added = [el for el in extra if el.tag not in (f"{_P}nvGrpSpPr", f"{_P}grpSpPr")]
    _append_shapes(tree, added)
    return _to_bytes(root, strict)


# -- the package -------------------------------------------------------------------------


class LayoutPartWriter:
    """Writes a deck's custom layouts and says which part each one is saved in."""

    def __init__(
        self,
        pres: Presentation,
        pkg: PackageWriter,
        source: SourcePackage | None,
        resolver_for: ResolverFactory,
    ) -> None:
        self.pres = pres
        self.pkg = pkg
        self.source = source
        self._resolver_for = resolver_for
        #: Layout key -> its part.
        self.parts: dict[str, str] = {}
        self._loaded: dict[str, dict[str, Any]] = pres.props.get("_layout_parts", {})
        self._added: dict[str, list[str]] = {}  # master part -> new layout parts
        self._dropped: dict[str, list[str]] = {}

    def _write_part(self, part: str, xml: bytes, rels: RelationshipBuilder) -> None:
        self.pkg.replace_part(part, xml, content_type=CT_SLIDE_LAYOUT)
        self.pkg.replace_part(_rels_of(part), rels.to_xml(), content_type=_CT_RELS)

    def write_new(self, master_for: Callable[[DesignTemplate], str | None], first: int) -> None:
        """Write every layout that has no part yet as ``slideLayout<first>.xml`` and up."""
        number = first
        for design in self.pres.designs.values():
            for layout in design.layouts:
                master = master_for(design)
                if layout.key in self.parts:
                    continue
                if master is None:
                    logger.warning("Layout %s is not saved: no slide master", layout.name)
                    continue
                part = f"ppt/slideLayouts/slideLayout{number}.xml"
                number += 1
                rels = RelationshipBuilder()
                rels.add(REL_SLIDE_MASTER, posixpath.relpath(master, "ppt/slideLayouts"))
                slide = _pseudo_slide(layout, design, [])
                resolver = self._resolver_for(slide, part, rels)
                self._write_part(part, build_custom_layout_xml(layout, design, resolver), rels)
                self.parts[layout.key] = part
                self._added.setdefault(master, []).append(part)

    @property
    def added(self) -> list[str]:
        """The new parts, in the order they were numbered."""
        return [part for parts in self._added.values() for part in parts]

    def write_lossless(self) -> None:
        """Patch, add and delete layout parts of a deck that came from a file."""
        assert self.source is not None
        for design in self.pres.designs.values():
            for layout in design.layouts:
                loc = self._loaded.get(layout.key)
                if loc is None or not self.source.has_part(loc["part"]):
                    continue
                self.parts[layout.key] = loc["part"]
                if layout.to_dict() != loc["original"]:
                    self._patch(loc, layout, design)
        for key, loc in self._loaded.items():
            # A design no slide uses any more leaves the deck, but its parts stay in the file.
            if key not in self.parts and loc["design"] in self.pres.designs:
                self.pkg.delete_part(loc["part"])
                self.pkg.delete_part(_rels_of(loc["part"]))
                self._dropped.setdefault(loc["master"], []).append(loc["part"])

        homes = self.pres.props.get("_design_parts", {})
        masters = [m for loc in homes.values() if self.source.has_part(m := loc["master"])]
        numbers = [int(m.group(1)) for p in self.source.parts() if (m := _LAYOUT_PART.search(p))]

        def master_for(design: DesignTemplate) -> str | None:
            own = homes.get(design.id, {}).get("master")
            return own if own in masters else next(iter(masters), None)

        self.write_new(master_for, max(numbers, default=0) + 1)

    def _patch(self, loc: dict[str, Any], layout: CustomLayout, design: DesignTemplate) -> None:
        assert self.source is not None
        rels = RelationshipBuilder()
        for r in self.source.get_relationships(loc["part"]):
            rels.add(r.type, r.target, target_mode=r.target_mode, rel_id=r.id)
        resolver = self._resolver_for(_pseudo_slide(layout, design, []), loc["part"], rels)
        xml = patch_layout_xml(
            self.source.read_part(loc["part"]),
            layout,
            CustomLayout.from_dict(loc["original"]),
            design,
            resolver,
        )
        self._write_part(loc["part"], xml, rels)

    def patch_masters(self) -> None:
        """List the added layouts in their masters and take the deleted ones out."""
        assert self.source is not None
        if not self._added and not self._dropped:
            return
        used = [_FIRST_LAYOUT_ID]
        for part in self.source.parts():
            if part == "ppt/presentation.xml" or re.match(r"ppt/slideMasters/[^/]+\.xml$", part):
                found = re.findall(
                    rb"<\w+:sld(?:Master|Layout)Id\b[^>]*?\sid=\"(\d+)\"",
                    self.source.read_part(part),
                )
                used += [int(v) for v in found]
        next_id = max(used) + 1
        for master in {**self._added, **self._dropped}:
            root, strict = _parse(self.pkg.read_part(master))
            id_lst = root.find(f"{_P}sldLayoutIdLst")
            if id_lst is None:
                id_lst = ET.Element(f"{_P}sldLayoutIdLst")
                root.find(f"{_P}clrMap").addnext(id_lst)
            dropped = self._dropped.get(master, [])
            rels = RelationshipBuilder()
            for r in self.source.get_relationships(master):
                if r.resolve_target(master) in dropped:
                    for entry in [e for e in id_lst if e.get(_RID) == r.id]:
                        id_lst.remove(entry)
                    continue
                rels.add(r.type, r.target, target_mode=r.target_mode, rel_id=r.id)
            for part in self._added.get(master, []):
                rid = rels.add(REL_SLIDE_LAYOUT, posixpath.relpath(part, posixpath.dirname(master)))
                ET.SubElement(id_lst, f"{_P}sldLayoutId", {"id": str(next_id), _RID: rid})
                next_id += 1
            self.pkg.replace_part(master, _to_bytes(root, strict), content_type=CT_SLIDE_MASTER)
            self.pkg.replace_part(_rels_of(master), rels.to_xml(), content_type=_CT_RELS)

    # -- slides ----------------------------------------------------------------------------

    def link_slide(self, slide: Slide, slide_part: str, rels: RelationshipBuilder) -> None:
        """Point a slide's layout relationship at its custom layout, or away from one it left."""
        part = self.parts.get(slide.layout)
        if part is None:
            targets = [
                posixpath.normpath(posixpath.join(posixpath.dirname(slide_part), r.target))
                for r in rels._relationships
                if r.type.endswith("/slideLayout")
            ]
            loc = next((v for v in self._loaded.values() if v["part"] in targets), None)
            part = self._builtin_part(slide.layout, loc["master"]) if loc is not None else None
        if part is not None:
            rels.retarget("slideLayout", posixpath.relpath(part, posixpath.dirname(slide_part)))

    def _builtin_part(self, key: str, master: str) -> str | None:
        """The master's own layout part closest to the built-in layout ``key``."""
        assert self.source is not None
        custom = {loc["part"] for loc in self._loaded.values()}
        by_type: dict[str, str] = {}
        for r in self.source.get_relationships(master):
            part = r.resolve_target(master)
            if (
                r.type.endswith("/slideLayout")
                and part not in custom
                and self.source.has_part(part)
            ):
                by_type.setdefault(_root_attr(self.source.read_part(part), "type") or "", part)
        info = LAYOUT_MAP.get(key)
        wanted = [info.ox if info is not None else "", "obj", "tx"]
        return next(
            (by_type[t] for t in wanted if t in by_type), next(iter(by_type.values()), None)
        )


def _rels_of(part: str) -> str:
    return f"{posixpath.dirname(part)}/_rels/{posixpath.basename(part)}.rels"
