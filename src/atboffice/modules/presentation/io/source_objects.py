# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the frames of embedded and linked files (``<p:oleObj>``) through an edit (#973).

PowerPoint writes such a file twice, for VML and for DrawingML, or only for VML, and the
model holds one picture and the file. The reader notes the frame (:class:`SourceObject`);
while the slide is written back to the part it came from, the writer puts the frame back as
it was. An object that was moved, resized, renamed, hidden or given alternative text takes
that along. A copy, and one changed in another way, is written anew from the model.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from atboffice.modules.presentation.io.group_space import written_box
from atboffice.modules.presentation.io.source_controls import move_slide_vml_shape
from atboffice.modules.presentation.io.xml_utils import (
    NS_A,
    NS_P,
    NS_R,
    RelationshipBuilder,
    pt_to_emu,
)
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, SourcePackage, resolve_part_uri

logger = logging.getLogger(__name__)

_A = f"{{{NS_A}}}"
_P = f"{{{NS_P}}}"
_R = f"{{{NS_R}}}"
_TOLERANCE = 0.05  # points; the model rounds frames to 0.01
_EMU = 12700.0
#: What the frame can say itself, so a change of it is written into the kept markup.
_CARRIED = ("id", "name", "alt", "hidden", "x", "y", "w", "h")

Rect = tuple[float, float, float, float]


def object_elements(graphic_data: Any | None) -> list[Any]:
    """Every ``<p:oleObj>`` of a frame: its own, or one for each ``mc:AlternateContent`` branch."""
    found: list[Any] = []
    for child in graphic_data if graphic_data is not None else ():
        if not isinstance(child.tag, str):
            continue  # a comment
        if child.tag.endswith("}oleObj"):
            found.append(child)
        elif child.tag.endswith("}AlternateContent"):
            found += [el for branch in child for el in branch if str(el.tag).endswith("}oleObj")]
    return found


def vml_picture_rid(vml: bytes, spid: str) -> str:
    """The relationship id of the picture the VML shape ``spid`` shows, or "".

    Office writes VML with ``<![if ...]>`` marks, which no XML parser reads.
    """
    for shape in re.finditer(r"<v:shape\s[^>]*>.*?</v:shape>", vml.decode("latin-1"), re.DOTALL):
        head = shape.group(0).partition(">")[0]
        if not re.search(rf"""\s(?:o:spid|id)=["']{re.escape(spid)}["']""", head):
            continue
        image = re.search(r"""<v:imagedata\s[^>]*?o:relid=["']([^"']+)["']""", shape.group(0))
        return image.group(1) if image else ""
    return ""


def _content(shape: Any) -> str:
    data = {key: val for key, val in shape.to_dict().items() if key not in _CARRIED}
    return json.dumps(data, sort_keys=True, default=str)


def _rect(shape: Any) -> Rect:
    return (shape.x, shape.y, shape.w, shape.h)


def _differ(a: Rect, b: Rect) -> bool:
    return any(abs(p - q) > _TOLERANCE for p, q in zip(a, b, strict=True))


@dataclass(eq=False)
class SourceObject:
    """The ``<p:graphicFrame>`` an object was loaded from."""

    xml: str
    package: SourcePackage
    slide_part: str
    content: str = ""
    name: str = ""
    alt: str = ""
    hidden: bool = False
    rect: Rect = (0.0, 0.0, 0.0, 0.0)

    def __deepcopy__(self, memo: dict[int, Any]) -> SourceObject:
        return self  # fixed once the deck is loaded, and the package is large

    def note(self, shape: Any) -> None:
        """Remember how ``shape`` was loaded."""
        self.content = _content(shape)
        self.name, self.alt, self.hidden = shape.name, shape.alt, shape.hidden
        self.rect = _rect(shape)

    def unedited(self, shape: Any) -> bool:
        return self.content == _content(shape)


class ObjectFrameWriter:
    """Writes the kept objects of one slide."""

    def __init__(
        self,
        slide_part: str,
        slide_rels: RelationshipBuilder,
        writer: PackageWriter,
        target: SourcePackage | None,
    ) -> None:
        self._slide_part = slide_part
        self._slide_rels = slide_rels
        self._writer = writer
        self._target = target
        self._written: set[int] = set()

    def to_xml(self, shape: Any, id_resolver: Callable[[str], str]) -> str | None:
        """The loaded frame of ``shape``; None when it must be written anew."""
        source: SourceObject | None = shape.source_object
        if (
            source is None
            or self._target is None
            or source.slide_part != self._slide_part
            or id(source) in self._written  # a copy; the file and VML shape have one owner
            or not source.unedited(shape)
        ):
            return None
        root = ET.fromstring(source.xml)
        if not self._links_kept(root, source.package, self._target):
            return None
        self._written.add(id(source))
        self._carry_edits(root, source, shape, id_resolver(shape.id))
        return str(ET.tostring(root, encoding="unicode"))

    def _links_kept(self, root: Any, package: SourcePackage, target: SourcePackage) -> bool:
        """True when each relationship the frame uses still leads to what it was loaded with."""
        loaded = {r.id: r for r in package.get_relationships(self._slide_part)}
        now = {r.id: r for r in self._slide_rels._relationships}
        for rid in {v for el in root.iter() for k, v in el.attrib.items() if k.startswith(_R)}:
            old, new = loaded.get(rid), now.get(rid)
            if old is None or new is None:
                if old is not new:
                    return False
                continue
            if (old.type, old.target, old.target_mode) != (new.type, new.target, new.target_mode):
                return False
            if not old.is_external and target is not package:
                try:
                    part = str(resolve_part_uri(self._slide_part, old.target))
                except ValueError:
                    return False  # leads out of the package
                if not package.has_part(part) or not target.has_part(part):
                    return False
                if package.read_part(part) != target.read_part(part):
                    return False
        return True

    def _carry_edits(self, root: Any, source: SourceObject, shape: Any, shape_id: str) -> None:
        props = root.find(f"{_P}nvGraphicFramePr/{_P}cNvPr")
        if props is not None:
            props.set("id", shape_id)
            if shape.name != source.name:
                props.set("name", shape.name)
            if shape.alt != source.alt:
                props.attrib.pop("descr", None)
                if shape.alt:
                    props.set("descr", shape.alt)
            if shape.hidden != source.hidden:
                props.attrib.pop("hidden", None)
                if shape.hidden:
                    props.set("hidden", "1")
        frames = root.findall(f"{_P}xfrm") + root.findall(f".//{_P}pic/{_P}spPr/{_A}xfrm")
        # Not only a move: a group places its members anew when it is written.
        here = written_box(shape, turned=False)
        if frames and _differ(_xfrm_rect(frames[0]), here):
            for xfrm in frames:
                _place(xfrm, here)
        if _differ(source.rect, _rect(shape)):
            # PowerPoint 2007 and 2010 place the object by its VML shape.
            for spid in {el.get("spid") for el in root.iter(f"{_P}oleObj")} - {None, ""}:
                if not move_slide_vml_shape(
                    self._writer, self._slide_rels, self._slide_part, str(spid), _rect(shape)
                ):
                    logger.warning("Object %s has no VML shape to move", shape.name)


def _xfrm_rect(xfrm: Any) -> Rect:
    off, ext = xfrm.find(f"{_A}off"), xfrm.find(f"{_A}ext")
    values = [
        float(el.get(name, 0)) / _EMU if el is not None else 0.0
        for el, names in ((off, ("x", "y")), (ext, ("cx", "cy")))
        for name in names
    ]
    return (values[0], values[1], values[2], values[3])


def _place(xfrm: Any, rect: Rect) -> None:
    for tag, names, values in (("off", ("x", "y"), rect[:2]), ("ext", ("cx", "cy"), rect[2:])):
        el = xfrm.find(f"{_A}{tag}")
        if el is not None:
            for name, value in zip(names, values, strict=True):
                el.set(name, str(pt_to_emu(value)))


#: Writes the objects of the slide being saved; None where frames are always written anew.
OBJECT_FRAMES: ContextVar[ObjectFrameWriter | None] = ContextVar("pptx_object_frames", default=None)
