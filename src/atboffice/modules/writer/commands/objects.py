# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.object.*``: list, show, name, group and embed drawing objects (#871).

An object is named by its position among the drawing objects of the document, counted
from 0 in reading order; ``quire.object.list`` lists them. The number changes when
objects are added, removed or grouped, so list again after such a command.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import TextRange, fresh, quire, resolve_range
from atboffice.modules.writer.commands.insert import insert_items_at
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    all_paragraphs,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    DrawingObject,
    PictureItem,
    ShapeChild,
    ShapeItem,
)
from atboffice.modules.writer.models.groups import as_member, as_object, member_place, shifted


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


def anchored_objects(doc: Document) -> Iterator[tuple[Paragraph, DrawingObject]]:
    """``(anchor paragraph, object)`` of every drawing object, in reading order."""
    for para in all_paragraphs(doc):
        for run in para.runs:
            if isinstance(run, DrawingObject):
                yield para, run


def object_kind(item: DrawingObject) -> str:
    if isinstance(item, ChartItem):
        return "chart"
    if isinstance(item, ShapeItem):
        if item.children:
            return "group"
        return "text_box" if item.story is not None and item.geometry == "rect" else "shape"
    raw = item.raw_data if isinstance(item.raw_data, dict) else {}
    if raw.get("ole") or "OLEObject" in (item.raw_xml or ""):
        return "embedded"
    return "picture" if isinstance(item, PictureItem) else "text_box"


def _pick(doc: Document, indexes: list[int]) -> list[tuple[Paragraph, DrawingObject]]:
    found = list(anchored_objects(doc))
    if not indexes:
        raise _invalid("say which objects")
    for index in indexes:
        if not 0 <= index < len(found):
            raise _invalid(f"object {index} does not exist; there are {len(found)}", object=index)
    return [found[i] for i in sorted(set(indexes))]


def _boxes(q: QuireSession) -> dict[int, tuple[int, Any]]:
    """``id(object) -> (page index, box)`` of the floating objects as laid out."""
    out: dict[int, tuple[int, Any]] = {}
    for index, page in enumerate(q.layout.pagination.pages):
        for area in (page, page.header, page.footer):
            for box in getattr(area, "float_boxes", ()) or ():
                out.setdefault(id(box.item), (index, box))
    return out


def _summary(index: int, item: DrawingObject, page: int | None) -> dict[str, Any]:
    return {
        "object": index,
        "kind": object_kind(item),
        "name": item.name,
        "width": item.width,
        "height": item.height,
        "floating": item.float_pr is not None,
        "visible": not item.hidden,
        "page": page,
    }


@dataclass
class ListObjectsParams:
    """No parameters."""


def list_objects(session: DocumentSession, params: ListObjectsParams) -> dict[str, Any]:
    q = quire(session)
    boxes = _boxes(q)
    rows = []
    for index, (_para, item) in enumerate(anchored_objects(fresh(q.document))):
        page = boxes[id(item)][0] + 1 if id(item) in boxes else None
        rows.append(_summary(index, item, page))
    return {"objects": rows}


@dataclass
class ShowObjectsParams:
    """Show or hide floating objects. A hidden object stays in the file."""

    objects: list[int]
    visible: bool = True


def show_objects(session: DocumentSession, params: ShowObjectsParams) -> dict[str, Any]:
    q = quire(session)
    items = [item for _p, item in _pick(fresh(q.document), params.objects)]
    if any(item.float_pr is None for item in items):
        raise _invalid("only a floating object can be hidden, not one in line with text")

    def mutate() -> bool:
        changed = [i for i in items if i.hidden == params.visible]
        for item in changed:
            item.hidden = not params.visible
        return bool(changed)

    q.edit(mutate, "选择和可见性")
    return {"visible": params.visible, "objects": params.objects}


@dataclass
class RenameObjectParams:
    """Give an object the name shown in the Selection Pane."""

    object: int
    name: str


def rename_object(session: DocumentSession, params: RenameObjectParams) -> dict[str, Any]:
    from atboffice.modules.writer.io.drawing_patch import NAME, mark_raw_edit

    q = quire(session)
    ((_para, item),) = _pick(fresh(q.document), [params.object])
    name = params.name.strip()
    if not name:
        raise _invalid("the name is empty")

    def mutate() -> bool:
        if item.name == name:
            return False
        item.name = name
        mark_raw_edit(item, NAME)
        return True

    q.edit(mutate, "重命名")
    return {"object": params.object, "name": name}


@dataclass
class GroupObjectsParams:
    """Group two or more floating objects of one page into one object."""

    objects: list[int]


def _bounds(box: Any, item: DrawingObject) -> tuple[float, float, float, float]:
    from atboffice.modules.writer.layout.wrap import rotation_pad

    dx, dy = rotation_pad(box.w, box.h, item.rotation)
    return box.x - dx, box.y - dy, box.x + box.w + dx, box.y + box.h + dy


def group_objects(session: DocumentSession, params: GroupObjectsParams) -> dict[str, Any]:
    from atboffice.modules.writer.layout.shape_text import shape_view

    q = quire(session)
    doc = fresh(q.document)
    picked = _pick(doc, params.objects)
    if len(picked) < 2:
        raise _invalid("a group needs two or more objects")
    boxes = _boxes(q)
    for _para, item in picked:
        if item.float_pr is None or id(item) not in boxes:
            raise _invalid(f"{item.name or 'the object'} is in line with text; make it float first")
        if object_kind(item) in ("chart", "embedded"):
            raise _invalid(f"{item.name or 'the object'} cannot be part of a group")
    if len({boxes[id(item)][0] for _p, item in picked}) > 1:
        raise _invalid("the objects are on different pages")
    if len({id((doc._idx.get(p.id) or {}).get("story")) for p, _i in picked}) > 1:
        raise _invalid("the objects are in different parts of the document")

    placed = sorted(
        ((item, boxes[id(item)][1]) for _p, item in picked), key=lambda pair: pair[1].z_index
    )
    corners = [_bounds(box, item) for item, box in placed]
    left, top = min(c[0] for c in corners), min(c[1] for c in corners)
    right, bottom = max(c[2] for c in corners), max(c[3] for c in corners)
    anchor, first = picked[0]
    first_box = boxes[id(first)][1]

    def mutate() -> int:
        assert first.float_pr is not None  # checked above
        place = shifted(
            first.float_pr, first_box.x, first_box.y, left - first_box.x, top - first_box.y
        )
        place.z_index = max(box.z_index for _item, box in placed)
        group = ShapeItem(
            name=f"Group {sum(1 for _ in anchored_objects(doc)) + 1}",
            width=round(right - left, 2),
            height=round(bottom - top, 2),
            r_pr=first.r_pr,
            float_pr=place,
            children=[
                ShapeChild(
                    as_member(shape_view(item) if object_kind(item) == "text_box" else item),
                    round(box.x - left, 2),
                    round(box.y - top, 2),
                )
                for item, box in placed
            ],
        )
        at = next(i for i, r in enumerate(anchor.runs) if r is first)
        anchor.runs[at] = group
        gone = {id(item) for item, _box in placed}
        for para, _item in picked:
            para.runs = [r for r in para.runs if id(r) not in gone]
        reindex(doc)
        return next(i for i, (_p, item) in enumerate(anchored_objects(doc)) if item is group)

    return {"object": q.edit(mutate, "组合")}


@dataclass
class UngroupObjectsParams:
    """Take groups apart; their members stay where they are on the page."""

    objects: list[int]


def ungroup_objects(session: DocumentSession, params: UngroupObjectsParams) -> dict[str, Any]:
    from atboffice.modules.writer.io.drawing_patch import FLIP, mark_raw_edit
    from atboffice.modules.writer.io.object_parts import split_group_xml

    q = quire(session)
    doc = fresh(q.document)
    picked = [
        (p, g) for p, g in _pick(doc, params.objects) if isinstance(g, ShapeItem) and g.children
    ]
    if not picked:
        raise _invalid("none of the objects is a group")
    if any(group.float_pr is None for _p, group in picked):
        raise _invalid("the group is in line with text; make it float first")
    boxes = _boxes(q)

    def mutate() -> list[int]:
        freed: list[Any] = []
        for para, group in picked:
            box = boxes[id(group)][1] if id(group) in boxes else None
            x, y = (box.x, box.y) if box is not None else (0.0, 0.0)
            out = []
            stored = split_group_xml(group)
            for order, (child, xml) in enumerate(zip(group.children, stored, strict=True)):
                dx, dy = member_place(group, child)
                item = as_object(child.item)
                item.raw_xml = xml or item.raw_xml
                assert group.float_pr is not None  # checked above
                place = shifted(group.float_pr, x, y, dx, dy)
                place.z_index = group.float_pr.z_index + order
                item.float_pr = place
                item.rotation = (item.rotation + group.rotation) % 360.0
                item.flip_h ^= group.flip_h
                item.flip_v ^= group.flip_v
                if group.flip_h or group.flip_v:
                    mark_raw_edit(item, FLIP)
                item.r_pr = group.r_pr
                out.append(item)
            at = next(i for i, r in enumerate(para.runs) if r is group)
            para.runs[at : at + 1] = out
            freed += out
        reindex(doc)
        ids = {id(item) for item in freed}
        return [i for i, (_p, item) in enumerate(anchored_objects(doc)) if id(item) in ids]

    return {"objects": q.edit(mutate, "取消组合")}


@dataclass
class InsertObjectParams:
    """Insert the Office file at ``path`` as an object, a copy of it or a ``link`` to it."""

    path: str
    link: bool = False
    range: TextRange | None = None


#: Size of the picture that stands for an object, in points.
OBJECT_SIZE = (96.0, 72.0)


def insert_object(session: DocumentSession, params: InsertObjectParams) -> dict[str, Any]:
    from atboffice.modules.presentation.tools.embedded_objects import (
        OBJECT_TYPES,
        object_picture,
        object_type,
    )

    q = quire(session)
    path = Path(params.path).expanduser()
    ext = object_type(path.name)
    if ext is None:
        raise _invalid(f"{path.name} cannot be inserted as an object", types=list(OBJECT_TYPES))
    try:
        data = path.read_bytes()  # also proves that a linked file is there
    except OSError as exc:
        raise _invalid(f"cannot read {path.name}: {exc.strerror or exc}", path=str(path)) from exc
    _start, end = resolve_range(q, params.range)
    doc = fresh(q.document)
    ole: dict[str, Any] = {"ext": ext, "name": path.name}
    if params.link:
        ole["link"] = path.resolve().as_uri()
    else:
        ole["data"] = data
    count = sum(1 for _ in anchored_objects(doc))
    item = PictureItem(
        name=f"Object {count + 1}",
        width=OBJECT_SIZE[0],
        height=OBJECT_SIZE[1],
        alt_text=path.name,
        raw_data={"bytes": object_picture(path.name), "ext": "png", "ole": ole},
    )

    def mutate() -> int:
        q.set_selection(insert_items_at(doc, end, [item]))
        reindex(doc)
        return next(i for i, (_p, found) in enumerate(anchored_objects(doc)) if found is item)

    return {"object": q.edit(mutate, "插入对象"), "name": path.name, "link": params.link}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str, bool], ...] = (
        (
            "list",
            "列出对象",
            list_objects,
            ListObjectsParams,
            "List the pictures, shapes, groups and other drawing objects.",
            True,
        ),
        (
            "set_visible",
            "选择和可见性",
            show_objects,
            ShowObjectsParams,
            "Show or hide floating objects.",
            False,
        ),
        ("rename", "重命名", rename_object, RenameObjectParams, "Rename a drawing object.", False),
        ("group", "组合", group_objects, GroupObjectsParams, "Group floating objects.", False),
        (
            "ungroup",
            "取消组合",
            ungroup_objects,
            UngroupObjectsParams,
            "Take groups of drawing objects apart.",
            False,
        ),
        (
            "insert",
            "插入对象",
            insert_object,
            InsertObjectParams,
            "Embed an Office file in the text, or link to it.",
            False,
        ),
    )
    return [
        CommandSpec(
            name=f"quire.object.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            **({"read_only": True} if read_only else {"scope": "blocks"}),
        )
        for name, label, run, model, summary, read_only in rows
    ]
