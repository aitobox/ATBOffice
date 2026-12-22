# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sections and custom slide shows: named lists of a deck's slides (#805, #807).

Both name slides by ``Slide.id``. A section is a run of consecutive slides, so
after slides were added, deleted or moved :func:`normalize_sections` gives every
slide the section it now stands in.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.presentation import Presentation


def new_guid() -> str:
    """A section id as PowerPoint writes it: an upper-case GUID in braces."""
    return "{" + str(uuid.uuid4()).upper() + "}"


@dataclass
class Section:
    """A named run of slides."""

    name: str
    id: str = field(default_factory=new_guid)
    slides: list[str] = field(default_factory=list)


@dataclass
class CustomShow:
    """A named selection of slides, in the order they are shown."""

    name: str
    id: int = 0
    slides: list[str] = field(default_factory=list)


def _runs(owners: list[int | None], count: int) -> list[int]:
    """A section number per slide, never decreasing, that moves as few slides as possible."""
    costs = [0] * count
    choices: list[list[int]] = []
    for own in owners:
        best = 0
        came_from = []
        for j in range(count):
            if costs[j] < costs[best]:
                best = j
            came_from.append(best)
        costs = [costs[came_from[j]] + (own is not None and own != j) for j in range(count)]
        choices.append(came_from)
    if not owners:
        return []
    ties = [j for j in range(count) if costs[j] == min(costs)]
    pick = ties[0] if owners[-1] is None else ties[-1]
    out = []
    for came_from in reversed(choices):
        out.append(pick)
        pick = came_from[pick]
    return out[::-1]


def normalize_sections(pres: Presentation) -> None:
    """Make the sections a partition of the deck into consecutive runs.

    A slide keeps its section while the order allows it; a new slide, or one moved
    into another section's run, takes the section of the slides around it.
    """
    if not pres.sections:
        return
    owner = {sid: i for i, sec in enumerate(pres.sections) for sid in sec.slides}
    numbers = _runs([owner.get(s.id) for s in pres.slides], len(pres.sections))
    for i, sec in enumerate(pres.sections):
        sec.slides = [s.id for s, n in zip(pres.slides, numbers) if n == i]


def section_index_of(pres: Presentation, slide_index: int) -> int | None:
    """Which section holds the slide at ``slide_index``, or None without sections."""
    normalize_sections(pres)
    if not 0 <= slide_index < len(pres.slides):
        return None
    sid = pres.slides[slide_index].id
    return next((i for i, sec in enumerate(pres.sections) if sid in sec.slides), None)


def section_starts(pres: Presentation) -> dict[int, str]:
    """``{slide position: section name}`` for the first slide of every section."""
    normalize_sections(pres)
    position = {s.id: i for i, s in enumerate(pres.slides)}
    return {position[sec.slides[0]]: sec.name for sec in pres.sections if sec.slides}


def custom_show_order(pres: Presentation, name: str) -> list[int]:
    """Slide positions of the custom show ``name``; empty when there is no such show."""
    position = {s.id: i for i, s in enumerate(pres.slides)}
    show = next((c for c in pres.custom_shows if c.name == name), None)
    return [position[sid] for sid in show.slides if sid in position] if show else []


__all__ = [
    "CustomShow",
    "Section",
    "custom_show_order",
    "new_guid",
    "normalize_sections",
    "section_index_of",
    "section_starts",
]
