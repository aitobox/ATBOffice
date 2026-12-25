# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the ActiveX controls of a slide (``<p:controls>``) through an edit (#950).

Lectern shows the preview picture of a control and does not model the control itself. The
reader notes the entries of ``<p:controls>`` (:class:`SourceControls`); while the slide is
written back to the part it came from, the writer puts them back as they were. A preview
that was moved, resized, renamed or given alternative text takes that along. One that was
deleted takes its control with it, and one changed in a way a control has no words for
(a border, another picture) is written as the picture it now is.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.presentation.io import alternate_content as mce
from atboffice.modules.presentation.io.xml_utils import (
    NS_A,
    NS_P,
    RelationshipBuilder,
    pt_to_emu,
)
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, SourcePackage

logger = logging.getLogger(__name__)

_A = f"{{{NS_A}}}"
_P = f"{{{NS_P}}}"
_R = f"{{{mce.NS_R}}}"
REL_VML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/vmlDrawing"
_SIZE_TOLERANCE = 0.05  # points; the model rounds frames to 0.01
#: What the control can say about its preview, so a change of it is written into the control.
_CARRIED = ("id", "name", "alt", "x", "y", "w", "h")


def _content(shape: Any) -> str:
    data = {key: val for key, val in shape.to_dict().items() if key not in _CARRIED}
    return json.dumps(data, sort_keys=True, default=str)


@dataclass(eq=False)
class SourceControl:
    """One entry of ``<p:controls>``: a ``<p:control>`` or the block with its alternatives."""

    xml: str
    has_preview: bool = False
    content: str = ""
    name: str = ""
    alt: str = ""
    rect: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    def __deepcopy__(self, memo: dict[int, Any]) -> SourceControl:
        return self  # fixed once the deck is loaded

    def note(self, shape: Any) -> None:
        """Remember how the preview ``shape`` was loaded."""
        self.content = _content(shape)
        self.name, self.alt = shape.name, shape.alt
        self.rect = (shape.x, shape.y, shape.w, shape.h)

    def unedited(self, shape: Any) -> bool:
        return self.content == _content(shape)

    def moved(self, shape: Any) -> bool:
        now = (shape.x, shape.y, shape.w, shape.h)
        return any(abs(a - b) > _SIZE_TOLERANCE for a, b in zip(self.rect, now, strict=True))


@dataclass(eq=False)
class SourceControls:
    """The ``<p:controls>`` of the slide part ``slide_part`` in ``package``."""

    package: SourcePackage
    slide_part: str
    entries: list[SourceControl] = field(default_factory=list)

    def __deepcopy__(self, memo: dict[int, Any]) -> SourceControls:
        return self  # never changes, and the package is large


class ControlWriter:
    """Writes the kept controls of one slide."""

    def __init__(
        self,
        slide: Any,
        slide_part: str,
        slide_rels: RelationshipBuilder,
        writer: PackageWriter,
        target: SourcePackage | None,
    ) -> None:
        self._writer = writer
        self._slide_part = slide_part
        self._slide_rels = slide_rels
        self._kept: list[tuple[SourceControl, Any]] = []
        source: SourceControls | None = getattr(slide, "source_controls", None)
        if source is None or target is None or source.slide_part != slide_part:
            return
        previews: dict[int, Any] = {}
        for shape in slide.shapes:
            entry = getattr(shape, "source_control", None)
            if entry is not None:
                previews.setdefault(id(entry), shape)  # a copy of it stays a picture
        source_rels = RelationshipBuilder()
        for rel in source.package.get_relationships(slide_part):
            source_rels.add(rel.type, rel.target, target_mode=rel.target_mode, rel_id=rel.id)
        loaded, now = source_rels.parts(slide_part), slide_rels.parts(slide_part)
        rels = {rid: part for rid, part in loaded.items() if now.get(rid) == part}
        for entry in source.entries:
            shape = previews.get(id(entry))
            if entry.has_preview and (shape is None or not entry.unedited(shape)):
                continue
            if self._parts_kept(entry, source.package, target, rels):
                self._kept.append((entry, shape))

    @staticmethod
    def _parts_kept(
        entry: SourceControl, package: SourcePackage, target: SourcePackage, rels: dict[str, str]
    ) -> bool:
        """True when each relationship of ``entry`` still leads to the part it was loaded with.

        ``rels`` holds the relationships that are the same in the loaded and the saved slide.
        """
        for el in ET.fromstring(entry.xml).iter():
            for key, rid in el.attrib.items():
                if not key.startswith(_R) or not rid:
                    continue
                part = rels.get(rid)
                if part is None or not target.has_part(part):
                    return False
                if target is not package and target.read_part(part) != package.read_part(part):
                    return False
        return True

    def keeps(self, shape: Any) -> bool:
        """True when ``shape`` is the preview of a kept control, not a picture of its own."""
        return any(shape is preview for _entry, preview in self._kept)

    def to_xml(self, id_resolver: Callable[[str], str]) -> str:
        """``<p:controls>``, or nothing when no control is left."""
        if not self._kept:
            return ""
        entries = [
            self._entry_xml(index, entry, shape, id_resolver)
            for index, (entry, shape) in enumerate(self._kept)
        ]
        return f"<p:controls>{''.join(entries)}</p:controls>"

    def _entry_xml(
        self, index: int, entry: SourceControl, shape: Any, id_resolver: Callable[[str], str]
    ) -> str:
        root = ET.fromstring(entry.xml)
        # The other shapes got new ids, so the preview needs one that is free.
        key = shape.id if shape is not None else f"#control{index}"
        for props in root.iter(f"{_P}cNvPr"):
            props.set("id", id_resolver(key))
        if shape is not None:
            self._carry_edits(root, entry, shape)
        return str(ET.tostring(root, encoding="unicode"))

    def _carry_edits(self, root: Any, entry: SourceControl, shape: Any) -> None:
        controls = list(root.iter(f"{_P}control"))
        if shape.name != entry.name:
            for el in [*controls, *root.iter(f"{_P}cNvPr")]:
                el.set("name", shape.name)
        if shape.alt != entry.alt:
            for el in root.iter(f"{_P}cNvPr"):
                el.attrib.pop("descr", None)
                if shape.alt:
                    el.set("descr", shape.alt)
        if not entry.moved(shape):
            return
        for xfrm in root.iterfind(f".//{_P}pic/{_P}spPr/{_A}xfrm"):
            for tag, names, values in (
                ("off", ("x", "y"), (shape.x, shape.y)),
                ("ext", ("cx", "cy"), (shape.w, shape.h)),
            ):
                el = xfrm.find(f"{_A}{tag}")
                if el is not None:
                    for name, value in zip(names, values, strict=True):
                        el.set(name, str(pt_to_emu(value)))
        # PowerPoint 2010 places the control by its VML shape.
        for spid in {el.get("spid") for el in controls} - {None, ""}:
            rect = (shape.x, shape.y, shape.w, shape.h)
            if not move_slide_vml_shape(
                self._writer, self._slide_rels, self._slide_part, str(spid), rect
            ):
                logger.warning("Control %s has no VML shape to move", shape.name)


def move_slide_vml_shape(
    writer: PackageWriter,
    slide_rels: RelationshipBuilder,
    slide_part: str,
    spid: str,
    rect: tuple[float, float, float, float],
) -> bool:
    """Move the shape ``spid`` in the VML drawings of a slide; False when none was moved."""
    for part in slide_rels.parts(slide_part, REL_VML).values():
        try:
            old = writer.read_part(part)
        except KeyError:
            continue  # the file names a drawing it does not have
        new = move_vml_shape(old, spid, rect)
        if new != old:
            writer.set_content(part, new)
            return True
    return False


def move_vml_shape(vml: bytes, spid: str, rect: tuple[float, float, float, float]) -> bytes:
    """``vml`` with the frame of the shape ``spid`` set to ``rect`` (x, y, w, h in points).

    Office writes VML with ``<![if ...]>`` marks, which no XML parser reads, so only the
    ``style`` of the one tag is changed. Latin-1 keeps every other byte.
    """
    number = re.escape(spid.removeprefix("_x0000_s"))
    names = rf"""\s(?:o:spid|id)=["']_x0000_s{number}["']"""
    frame = dict(zip(("left", "top", "width", "height"), rect, strict=True))

    def restyle(style: re.Match[str]) -> str:
        text = style.group(0)
        for prop, value in frame.items():
            text = re.sub(
                rf"(?<![\w-]){prop}\s*:\s*[^;'\"]*", f"{prop}:{round(value, 2):g}pt", text, count=1
            )
        return text

    def tag(match: re.Match[str]) -> str:
        text = match.group(0)
        if not re.search(names, text):
            return text
        return re.sub(r"""\sstyle=(?:'[^']*'|"[^"]*")""", restyle, text, count=1)

    return re.sub(r"<v:shape\s[^>]*>", tag, vml.decode("latin-1")).encode("latin-1")
