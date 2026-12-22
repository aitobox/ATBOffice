# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Compare: what another copy of a deck changed, one change at a time (#812).

:func:`compare` lists the differences as :class:`Change` objects. Each holds what it
needs to be applied, so changes can be accepted in any order.
"""

from __future__ import annotations

import copy
import dataclasses
from dataclasses import dataclass
from typing import Any

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide

SLIDE_ADDED = "slide_added"
SLIDE_REMOVED = "slide_removed"
SHAPE_ADDED = "shape_added"
SHAPE_REMOVED = "shape_removed"
SHAPE_CHANGED = "shape_changed"
NOTES_CHANGED = "notes_changed"


@dataclass
class Change:
    """One difference; ``slide_id`` and ``shape_id`` name things in the deck being reviewed."""

    kind: str
    slide_id: str
    shape_id: str = ""
    name: str = ""
    before: str = ""
    after: str = ""
    payload: Any = dataclasses.field(default=None, repr=False)


def _text(shape: Shape) -> str:
    return shape.text.plain_text if shape.text else ""


def _content(shape: Shape) -> dict[str, Any]:
    """The shape without its id, which a save renumbers."""

    def strip(data: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in data.items() if k not in ("id", "media", "media_item")}
        if "kids" in out:
            out["kids"] = [strip(kid) for kid in out["kids"]]
        return out

    return strip(shape.to_dict())


def _slide_key(slide: Slide) -> tuple[str, ...]:
    return (slide.get_title(), *sorted(s.name for s in slide.shapes))


def _match_slides(mine: list[Slide], theirs: list[Slide]) -> list[tuple[int | None, int | None]]:
    """Pair the slides of both decks: by their file number, else by title and objects."""
    pairs: dict[int, int] = {}
    free = list(range(len(theirs)))
    numbers = {s.pres_slide_id: j for j, s in enumerate(theirs) if s.pres_slide_id is not None}
    for i, slide in enumerate(mine):
        j = numbers.get(slide.pres_slide_id)
        if j in free:
            pairs[i] = j  # type: ignore[assignment]
            free.remove(j)  # type: ignore[arg-type]
    for i, slide in enumerate(mine):
        if i in pairs:
            continue
        j = next((k for k in free if _slide_key(theirs[k]) == _slide_key(slide)), None)
        if j is not None:
            pairs[i] = j
            free.remove(j)
    out: list[tuple[int | None, int | None]] = [(i, pairs.get(i)) for i in range(len(mine))]
    out += [(None, j) for j in free]
    return out


def _match_shapes(
    mine: list[Shape], theirs: list[Shape]
) -> list[tuple[Shape | None, Shape | None]]:
    free = list(theirs)
    out: list[tuple[Shape | None, Shape | None]] = []
    for shape in mine:
        same = [s for s in free if s.type == shape.type]
        other = next((s for s in same if s.id == shape.id and s.name == shape.name), None)
        other = other or next((s for s in same if s.name == shape.name), None)
        if other is not None:
            free.remove(other)
        out.append((shape, other))
    return out + [(None, s) for s in free]


def compare(mine: Any, theirs: Any) -> list[Change]:
    """What turns the deck ``mine`` into ``theirs``, slide by slide."""
    changes: list[Change] = []
    previous = ""
    for i, j in _match_slides(mine.slides, theirs.slides):
        if i is None:
            assert j is not None
            slide = theirs.slides[j]
            payload = (copy.deepcopy(slide), j)
            title = slide.get_title()
            changes.append(Change(SLIDE_ADDED, previous, name=title, payload=payload))
            continue
        here = mine.slides[i]
        previous = here.id
        if j is None:
            changes.append(Change(SLIDE_REMOVED, here.id, name=here.get_title()))
            continue
        there = theirs.slides[j]
        for old, new in _match_shapes(here.shapes, there.shapes):
            if old is None and new is not None:
                changes.append(
                    Change(
                        SHAPE_ADDED,
                        here.id,
                        name=new.name,
                        after=_text(new),
                        payload=copy.deepcopy(new),
                    )
                )
            elif old is not None and new is None:
                changes.append(
                    Change(SHAPE_REMOVED, here.id, old.id, name=old.name, before=_text(old))
                )
            elif old is not None and new is not None and _content(old) != _content(new):
                changes.append(
                    Change(
                        SHAPE_CHANGED,
                        here.id,
                        old.id,
                        old.name,
                        _text(old),
                        _text(new),
                        copy.deepcopy(new),
                    )
                )
        if here.notes.strip() != there.notes.strip():
            changes.append(
                Change(
                    NOTES_CHANGED,
                    here.id,
                    before=here.notes,
                    after=there.notes,
                    payload=there.notes,
                )
            )
    return changes


def _bring_media(pres: Any, source: dict[str, bytes], shape: Shape) -> None:
    """Copy the media ``shape`` shows from the other deck, under a name free in this one."""
    media = pres.props.setdefault("_media_map", {})
    for one in (shape, *shape.kids):
        data = source.get(one.media or "")
        if data is None or media.get(one.media) == data:
            continue
        stem, _dot, ext = str(one.media).rpartition(".")
        n = 1
        while f"{stem}_{n}.{ext}" in media:
            n += 1
        one.media = f"{stem}_{n}.{ext}"
        if one.media_item is not None:
            one.media_item.media_path = one.media
        media[one.media] = data


def apply_change(pres: Any, change: Change, source: dict[str, bytes] | None = None) -> bool:
    """Make ``change`` in ``pres``; False when what it changes is gone.

    ``source`` is the other deck's media, for pictures that come with the change.
    """
    slide = next((s for s in pres.slides if s.id == change.slide_id), None)
    if change.kind == SLIDE_ADDED:
        new, position = copy.deepcopy(change.payload)
        taken = {s.id for s in pres.slides}
        n = 1
        while (new_id := f"{new.id}_m{n}") in taken:
            n += 1
        new.id = new_id
        new.pres_slide_id = None
        new.design_id = pres.get_design_for_slide(None).id
        for shape in new.shapes:
            _bring_media(pres, source or {}, shape)
        pres.slides.insert(min(position, len(pres.slides)), new)
        return True
    if slide is None:
        return False
    if change.kind == SLIDE_REMOVED:
        if len(pres.slides) < 2:
            return False
        pres.slides.remove(slide)
        return True
    if change.kind == NOTES_CHANGED:
        slide.notes = change.payload
        return True
    if change.kind == SHAPE_ADDED:
        new = copy.deepcopy(change.payload)
        _bring_media(pres, source or {}, new)
        slide.shapes.append(new)  # its id is made unique when the edit is recorded
        return True
    index = next((i for i, s in enumerate(slide.shapes) if s.id == change.shape_id), None)
    if index is None:
        return False
    if change.kind == SHAPE_REMOVED:
        del slide.shapes[index]
        slide.animations = [a for a in slide.animations if a.sid != change.shape_id]
        return True
    new = copy.deepcopy(change.payload)
    new.id = change.shape_id
    _bring_media(pres, source or {}, new)
    slide.shapes[index] = new
    return True


__all__ = [
    "NOTES_CHANGED",
    "SHAPE_ADDED",
    "SHAPE_CHANGED",
    "SHAPE_REMOVED",
    "SLIDE_ADDED",
    "SLIDE_REMOVED",
    "Change",
    "apply_change",
    "compare",
]
