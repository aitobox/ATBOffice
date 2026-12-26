# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide layouts a person made, next to the built-in ones (#812).

A :class:`CustomLayout` belongs to a :class:`DesignTemplate`, as a layout belongs to its
master in PowerPoint. ``layout_frames()`` resolves its key like a built-in layout's, so
new slides, the layout pane and design changes treat both alike.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.presentation.models.shape import Fill, Shape
from atboffice.modules.presentation.models.text import TextBody

#: Every custom layout's key starts with this; no built-in key does.
CUSTOM_PREFIX = "custom:"

#: Placeholder types Insert Placeholder offers.
PLACEHOLDER_TYPES = ("obj", "body", "pic", "chart", "tbl")

#: PowerPoint numbers the placeholders a person adds from 13; 10-12 are the footers.
FIRST_CUSTOM_IDX = 13

_BOX = ("x", "y", "w", "h")


def is_custom_key(key: str | None) -> bool:
    """Whether ``key`` names a custom layout."""
    return bool(key) and str(key).startswith(CUSTOM_PREFIX)


def new_layout_key() -> str:
    return f"{CUSTOM_PREFIX}{uuid.uuid4().hex[:8]}"


def same_box(a: Any, b: Any, tolerance: float = 0.5) -> bool:
    """Whether two frames (dicts) lie in the same place."""
    return all(abs(float(a[k]) - float(b[k])) < tolerance for k in _BOX)


@dataclass
class CustomLayout:
    """One layout: placeholder frames plus the graphics every slide on it shows."""

    key: str
    name: str
    #: Placeholders as ``layout_frames()`` returns them: type, idx, x, y, w, h and vert.
    frames: list[dict[str, Any]] = field(default_factory=list)
    #: Graphics added in Lectern, editable in Slide Master view.
    shapes: list[Shape] = field(default_factory=list)
    #: Graphics of a layout loaded from a file: shown, and kept as they are on save.
    decorations: list[Shape] = field(default_factory=list)
    hides_master: bool = False
    bg: Fill | None = None
    #: The empty text body a layout loaded from a file gives a placeholder, by type and idx:
    #: paragraph formatting and ``prompt_run``. It comes from the file and is not saved (#1033).
    prompts: dict[tuple[str, int], TextBody] = field(default_factory=dict, compare=False)

    def frame(self, ph_type: str, idx: int) -> dict[str, Any] | None:
        return next((f for f in self.frames if f["type"] == ph_type and f["idx"] == idx), None)

    def next_idx(self) -> int:
        return max([FIRST_CUSTOM_IDX - 1, *(int(f["idx"]) for f in self.frames)]) + 1

    def graphics(self) -> list[Shape]:
        """Copies of what a slide on this layout draws behind its own shapes."""
        return copy.deepcopy([*self.decorations, *self.shapes])

    def scale(self, sx: float, sy: float) -> None:
        for f in self.frames:
            f.update(
                x=round(f["x"] * sx, 2),
                y=round(f["y"] * sy, 2),
                w=round(f["w"] * sx, 2),
                h=round(f["h"] * sy, 2),
            )
        for sh in [*self.decorations, *self.shapes]:
            sh.scale(sx, sy)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "key": self.key,
            "name": self.name,
            "frames": copy.deepcopy(self.frames),
        }
        if self.shapes:
            d["shapes"] = [s.to_dict() for s in self.shapes]
        if self.decorations:
            d["deco"] = [s.to_dict() for s in self.decorations]
        if self.hides_master:
            d["hidesMaster"] = True
        if self.bg is not None:
            d["bg"] = self.bg.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CustomLayout:
        return cls(
            key=str(data.get("key") or new_layout_key()),
            name=str(data.get("name", "")),
            frames=copy.deepcopy(data.get("frames", [])),
            shapes=[Shape.from_dict(s) for s in data.get("shapes", [])],
            decorations=[Shape.from_dict(s) for s in data.get("deco", [])],
            hides_master=bool(data.get("hidesMaster", False)),
            bg=Fill.from_dict(data["bg"]) if data.get("bg") else None,
        )
