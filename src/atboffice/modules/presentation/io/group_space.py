# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The child space of a group (``a:chOff``/``a:chExt``) and its place on the slide.

The model keeps the members of a group where they are drawn, in slide coordinates. The file
keeps them in the child space of their group, which is stretched over the group's box.
Office does not shear a turned member of a group stretched unevenly: its box stays a box,
centred where the group puts its centre, and one lying on its side (turned by 45 to 135
degrees) takes the horizontal stretch for its height and the vertical one for its width.

The model keeps hundredths of a point. A child space may be a few hundred EMUs across and
stretched a thousandfold (#1168), so members are placed from their unrounded boxes, and a
box that differs from the one in the file by no more than that rounding is written as it was.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

Box = tuple[float, float, float, float]


def lies_on_its_side(rot: float) -> bool:
    """True for a turn by 45 to 135 degrees, either way."""
    return 45.0 <= rot % 180.0 < 135.0


@dataclass(frozen=True)
class Stretch:
    """Maps one box onto another: ``x' = dx + x * sx``."""

    dx: float
    dy: float
    sx: float
    sy: float

    @classmethod
    def between(cls, source: Box, target: Box) -> Stretch:
        """From ``source`` to ``target``, each (x, y, width, height)."""
        sx = target[2] / source[2] if source[2] > 0.001 else 1.0
        sy = target[3] / source[3] if source[3] > 0.001 else 1.0
        return cls(target[0] - source[0] * sx, target[1] - source[1] * sy, sx, sy)

    def box(self, box: Box, rot: float = 0.0) -> Box:
        """Where a member with ``box``, turned by ``rot`` degrees, goes."""
        x, y, w, h = box
        across, down = (self.sy, self.sx) if lies_on_its_side(rot) else (self.sx, self.sy)
        cx = self.dx + (x + w / 2.0) * self.sx
        cy = self.dy + (y + h / 2.0) * self.sy
        return cx - w * across / 2.0, cy - h * down / 2.0, w * across, h * down


#: Half a hundredth of a point: what rounding a box to the model's grain can change.
_GRAIN = 0.0051


def _is_near(a: Box, b: Box, room: float) -> bool:
    return all(abs(p - q) <= room for p, q in zip(a, b, strict=True))


def note_file_box(shape: Any, box: Box | None) -> None:
    """Keep the unrounded ``box`` that ``shape`` was read from, if it is still there."""
    if box is not None and _is_near(box, (shape.x, shape.y, shape.w, shape.h), _GRAIN):
        shape.src_box = shape._exact_box = box


def place_member(shape: Any, stretch: Stretch) -> None:
    """Move a loaded group member from the child space of its group onto the slide.

    Members of a nested group are already in the space of that group, unturned, and go with
    its box. Mapping only the box left them at the wrong place (#724).
    """
    old: Box = (shape.x, shape.y, shape.w, shape.h)
    exact: Box | None = getattr(shape, "_exact_box", None)
    if exact is not None and _is_near(exact, old, _GRAIN):  # not mirrored since
        old = exact
    new = stretch.box(old, shape.rot)
    shape.x, shape.y, shape.w, shape.h = (round(value, 2) for value in new)
    shape._exact_box = new
    kids = getattr(shape, "kids", None)
    if not kids:
        return
    across, down = (
        (stretch.sy, stretch.sx) if lies_on_its_side(shape.rot) else (stretch.sx, stretch.sy)
    )
    inner = Stretch(new[0] - old[0] * across, new[1] - old[1] * down, across, down)
    for kid in kids:
        place_member(kid, inner)


#: From the slide to the child space of the group whose members are being written.
_CHILD_SPACE: ContextVar[Stretch | None] = ContextVar("pptx_child_space", default=None)


def written_box(shape: Any, turned: bool = True) -> Box:
    """The box of ``shape`` in the coordinates its ``a:xfrm`` is written in.

    ``turned`` is False for a frame, which is written without its rotation.
    """
    box: Box = (shape.x, shape.y, shape.w, shape.h)
    stretch = _CHILD_SPACE.get()
    scale = 1.0
    if stretch is not None:
        box = stretch.box(box, float(getattr(shape, "rot", 0.0) or 0.0) if turned else 0.0)
        scale = max(abs(stretch.sx), abs(stretch.sy))
    kept: Box | None = getattr(shape, "src_box", None)
    # The box and its group's place and size are each rounded.
    return kept if kept is not None and _is_near(kept, box, 3 * _GRAIN * scale + 1e-4) else box


def child_space(group: Any) -> Box:
    """The child space ``group`` is written with: the one it was loaded with, or its box."""
    kept: Box | None = getattr(group, "child_space", None)
    if kept is not None and group.w > 0.001 and group.h > 0.001:
        return kept
    return (group.x, group.y, group.w, group.h)


@contextmanager
def writing_members(group: Any) -> Iterator[None]:
    """While active, shapes are written in the child space of ``group``."""
    here, there = (group.x, group.y, group.w, group.h), child_space(group)
    token = _CHILD_SPACE.set(None if here == there else Stretch.between(here, there))
    try:
        yield
    finally:
        _CHILD_SPACE.reset(token)


__all__ = ["Stretch", "child_space", "lies_on_its_side", "place_member"]
__all__ += ["writing_members", "written_box"]
