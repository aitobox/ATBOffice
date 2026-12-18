# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Positions inside a Quire document.

``DocPos`` and ``Selection`` address paragraphs by id and are what the caret
controller edits.  ``DocRange`` is the serializable form that commands and the
MCP layer use to name a span without a live view.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.modules.writer.models.document import Document, info

__all__ = ["DocPos", "DocRange", "Selection"]


@dataclass(frozen=True)
class DocPos:
    """Document position addressing a specific paragraph and character offset."""

    para_id: int
    offset: int

    def __repr__(self) -> str:
        return f"DocPos(para_id={self.para_id}, offset={self.offset})"


@dataclass
class Selection:
    """Selection model holding anchor and focus document positions."""

    anchor: DocPos
    focus: DocPos

    @property
    def is_collapsed(self) -> bool:
        """Return True if anchor and focus point to the same document location."""
        return self.anchor.para_id == self.focus.para_id and self.anchor.offset == self.focus.offset

    def ordered_range(self, doc: Document) -> tuple[DocPos, DocPos]:
        """Return (start, end) where start <= end in document reading order."""
        if self.anchor.para_id == self.focus.para_id:
            if self.anchor.offset <= self.focus.offset:
                return self.anchor, self.focus
            return self.focus, self.anchor

        ia = info(doc, self.anchor.para_id)
        ib = info(doc, self.focus.para_id)
        idx_a = ia["p"]._o if ia and "p" in ia else 0
        idx_b = ib["p"]._o if ib and "p" in ib else 0

        if idx_a < idx_b:
            return self.anchor, self.focus
        if idx_a > idx_b:
            return self.focus, self.anchor
        if self.anchor.offset <= self.focus.offset:
            return self.anchor, self.focus
        return self.focus, self.anchor


@dataclass(frozen=True)
class DocRange:
    """A span of text addressed without a live view.

    ``story_kind`` names the story (``"main"``, ``"header"``, ``"footer"``,
    ``"footnote"``, ``"endnote"``, ``"comment"``), ``story_id`` picks one of
    several stories of that kind, and ``start``/``end`` are
    ``(paragraph_index, offset)`` pairs inside that story's paragraphs.
    """

    story_kind: str
    story_id: str | None
    start: tuple[int, int]
    end: tuple[int, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "story_kind": self.story_kind,
            "story_id": self.story_id,
            "start": list(self.start),
            "end": list(self.end),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DocRange:
        start = data.get("start", (0, 0))
        end = data.get("end", start)
        return cls(
            story_kind=str(data.get("story_kind", "main")),
            story_id=None if data.get("story_id") is None else str(data["story_id"]),
            start=(int(start[0]), int(start[1])),
            end=(int(end[0]), int(end[1])),
        )
