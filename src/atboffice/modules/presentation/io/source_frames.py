# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the parts of charts and SmartArt diagrams nobody edited (#912, #913).

The model holds only part of what a chart or diagram says, so writing it anew loses the
rest. The reader notes where each one came from (:class:`SourceFrame`); while its content
still reads the same, the writer points the slide back at those parts. A copy, on this
slide or another, gets its own byte-for-byte copy of them, because PowerPoint expects
every frame to own its parts.
"""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass, replace
from typing import Any

from atboffice.modules.presentation.io.xml_utils import RelationshipBuilder
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import PackageWriter, SourcePackage, get_rels_path, resolve_part_uri

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
DRAWING = "drawing"
_NS_DSP = "http://schemas.microsoft.com/office/drawing/2008/diagram"
_EXT_TAG = f"{{{_NS_DSP}}}dataModelExt"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
#: Relationship kinds that lead back into the deck, such as a hyperlink to a slide.
_DECK_KINDS = (
    "/slide",
    "/slideLayout",
    "/slideMaster",
    "/notesSlide",
    "/notesMaster",
    "/handoutMaster",
    "/officeDocument",
)
_SIZE_TOLERANCE = 0.05  # points; the model rounds frames to 0.01


def _resolve(owner: str, target: str) -> str:
    return str(resolve_part_uri(owner, target))


def _item_content(item: Any) -> Any:
    data = item if isinstance(item, dict) else item.to_dict()
    return [
        str(data.get("text", "")),
        data.get("fmt") or {},
        [_item_content(kid) for kid in data.get("kids") or []],
        bool(data.get("asst")),
        str(data.get("branch") or ""),
    ]


def content_key(shape: Any) -> str:
    """The chart or diagram content of ``shape`` as text, without its place on the slide."""
    from atboffice.modules.presentation.chart.model import ChartData

    if shape.sa:
        sa = shape.sa
        # Theme colours and fonts in ``sa`` only paint it, and item ids are made up on load.
        content: Any = [
            sa.get("layout"),
            sa.get("colors"),
            sa.get("style"),
            bool(sa.get("rtl")),
            [_item_content(item) for item in sa.get("items") or []],
        ]
    elif shape.chart:
        chart = shape.chart
        content = (chart if isinstance(chart, ChartData) else ChartData.from_dict(chart)).to_dict()
        content.pop("embedded_workbook", None)
    else:
        content = None
    return json.dumps(content, sort_keys=True, default=str)


@dataclass(frozen=True, eq=False)
class SourceFrame:
    """The parts a chart or diagram was loaded from.

    ``parts`` maps a role ("chart", or "dm", "lo", "qs", "cs" and "drawing") to the
    relationship type and the part name.
    """

    package: SourcePackage
    slide_part: str
    parts: dict[str, tuple[str, str]]
    content: str = ""
    size: tuple[float, float] = (0.0, 0.0)

    def __deepcopy__(self, memo: dict[int, Any]) -> SourceFrame:
        return self  # never changes, and the package is large

    def sized(self, shape: Any) -> SourceFrame:
        """The same source with the size ``shape`` has now as the loaded one."""
        return replace(self, size=(shape.w, shape.h))

    def unedited(self, shape: Any) -> bool:
        return self.content == content_key(shape)

    def resized(self, shape: Any) -> bool:
        return any(
            abs(a - b) > _SIZE_TOLERANCE for a, b in zip(self.size, (shape.w, shape.h), strict=True)
        )


def source_frame(
    shape: Any, package: SourcePackage, slide_part: str, rels: dict[str, Any]
) -> SourceFrame | None:
    """Note where ``shape`` was loaded from; ``rels`` maps roles to slide relationships.

    None when a part is missing or outside the file, so the writer makes new ones.
    """
    parts: dict[str, tuple[str, str]] = {}
    for role, rel in rels.items():
        if rel is None or rel.is_external:
            return None
        part = _resolve(slide_part, rel.target)
        if not package.has_part(part):
            return None
        parts[role] = (rel.type, part)
    if not parts:
        return None
    return SourceFrame(package, slide_part, parts, content_key(shape), (shape.w, shape.h))


class SourceFrameWriter:
    """Writes :class:`SourceFrame` parts for one save."""

    def __init__(self, writer: PackageWriter, target: SourcePackage | None) -> None:
        self._writer = writer
        self._target = target
        self._claimed: set[str] = set()
        self._stale: list[tuple[str, str, str]] = []  # slide, relationship type, part

    def relationships(
        self, shape: Any, slide_part: str, slide_rels: RelationshipBuilder
    ) -> dict[str, str] | None:
        """Relationship ids by role for an unedited frame; None when it must be written anew."""
        frame: SourceFrame | None = getattr(shape, "source_frame", None)
        if frame is None or not frame.unedited(shape):
            return None
        return self.link_parts(frame, slide_part, slide_rels, resized=frame.resized(shape))

    def link_parts(
        self,
        frame: SourceFrame,
        slide_part: str,
        slide_rels: RelationshipBuilder,
        *,
        resized: bool = False,
    ) -> dict[str, str]:
        """Relationship ids by role to the parts of ``frame``, or to copies of them."""
        # The drawing is a picture of the diagram at its old size. PowerPoint lays the
        # diagram out itself when there is none.
        stale = DRAWING in frame.parts and resized
        if not stale and self._in_place(frame, slide_part):
            self._claimed.update(part for _type, part in frame.parts.values())
            return {
                role: self._link(slide_rels, slide_part, rel_type, part)
                for role, (rel_type, part) in frame.parts.items()
            }
        return self._copy(frame, slide_part, slide_rels, drop_drawing=stale)

    def finish_slide(self, slide_part: str, slide_rels: RelationshipBuilder) -> None:
        """Drop the drawings of resized diagrams, once every frame of the slide is written.

        The diagram a resized copy was made from may still use the drawing.
        """
        for owner, rel_type, part in self._stale:
            if owner == slide_part and part not in self._claimed:
                slide_rels.remove_target(rel_type, part, slide_part)
        self._stale = [entry for entry in self._stale if entry[0] != slide_part]

    def _in_place(self, frame: SourceFrame, slide_part: str) -> bool:
        """True when the file being saved holds these very parts and nothing else took them."""
        return slide_part == frame.slide_part and all(
            part not in self._claimed and self._same_part(frame.package, part)
            for _type, part in frame.parts.values()
        )

    @staticmethod
    def _link(rels: RelationshipBuilder, slide_part: str, rel_type: str, part: str) -> str:
        for rel in rels._relationships:
            if rel.target_mode == "Internal" and rel.type == rel_type:
                if _resolve(slide_part, rel.target) == part:
                    return str(rel.id)
        return rels.add(rel_type, posixpath.relpath(part, posixpath.dirname(slide_part)))

    def _copy(
        self,
        frame: SourceFrame,
        slide_part: str,
        slide_rels: RelationshipBuilder,
        *,
        drop_drawing: bool,
    ) -> dict[str, str]:
        copied: dict[str, str] = {}
        rids: dict[str, str] = {}
        for role, (rel_type, part) in frame.parts.items():
            if role == DRAWING and drop_drawing:
                if slide_part == frame.slide_part:
                    self._stale.append((slide_part, rel_type, part))
                continue
            new_part = self._copy_part(frame.package, part, copied)
            rids[role] = self._link(slide_rels, slide_part, rel_type, new_part)
        if DRAWING in frame.parts:
            # The data part names the drawing by the slide's relationship id.
            data_part = copied[frame.parts["dm"][1]]
            data = _with_drawing(self._writer.read_part(data_part), rids.get(DRAWING))
            self._writer.set_content(data_part, data)
        return rids

    def _copy_part(self, package: SourcePackage, part: str, copied: dict[str, str]) -> str:
        """Copy ``part`` and everything it refers to; return the new part's name."""
        if part in copied:
            return copied[part]
        stem, ext = posixpath.splitext(part)
        taken = {name.lower() for name in self._writer.part_names()}
        number = 2
        while f"{stem}_{number}{ext}".lower() in taken:
            number += 1
        new_part = copied[part] = f"{stem}_{number}{ext}"
        self._writer.replace_part(
            new_part, package.read_part(part), content_type=package.get_content_type(part)
        )
        rels = RelationshipBuilder()
        dropped: set[str] = set()
        for rel in package.get_relationships(part):
            target = rel.target
            if not rel.is_external:
                child = _resolve(part, rel.target)
                if not package.has_part(child):
                    continue
                if rel.type.endswith(_DECK_KINDS):
                    if not self._same_part(package, child):
                        dropped.add(rel.id)  # a link into the deck this was copied from
                        continue
                else:
                    child = self._copy_part(package, child, copied)
                target = posixpath.relpath(child, posixpath.dirname(new_part))
            rels.add(rel.type, target, target_mode=rel.target_mode, rel_id=rel.id)
        if rels._relationships:
            self._writer.replace_part(get_rels_path(new_part), rels.to_xml(), content_type=CT_RELS)
        if dropped:
            data = _without_links(self._writer.read_part(new_part), dropped)
            self._writer.set_content(new_part, data)
        return new_part

    def _same_part(self, package: SourcePackage, part: str) -> bool:
        """True when the file being saved was loaded with this very part."""
        target = self._target
        return (
            target is not None
            and target.has_part(part)
            and target.read_part(part) == package.read_part(part)
        )


def _without_links(data: bytes, rids: set[str]) -> bytes:
    """``data`` without the hyperlinks that use one of the relationships ``rids``."""
    root = ET.fromstring(data)
    for el in list(root.iter()):
        if el.get(f"{{{_NS_R}}}id") in rids and "}hlink" in str(el.tag):
            el.getparent().remove(el)
    return bytes(ET.tostring(root, encoding="UTF-8", xml_declaration=True))


def _with_drawing(data: bytes, rid: str | None) -> bytes:
    """A diagram's data part naming ``rid`` as its drawing, or none at all."""
    root = ET.fromstring(data)
    for ext in list(root.iter(_EXT_TAG)):
        if rid is not None:
            ext.set("relId", rid)
            continue
        holder = ext.getparent()
        holder.remove(ext)
        ext_list = holder.getparent()
        if len(holder) == 0 and ext_list is not None:
            ext_list.remove(holder)
            if len(ext_list) == 0 and ext_list.getparent() is not None:
                ext_list.getparent().remove(ext_list)
    return bytes(ET.tostring(root, encoding="UTF-8", xml_declaration=True))
