# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Animation schemes (Slide Design > Animation Schemes), as in PowerPoint 2003.

A scheme animates a slide's title and body text, never its footers, date, slide
number or decorative shapes, and may set the slide transition that goes with it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Animation, Slide, Transition


@dataclass(frozen=True)
class SchemeSpec:
    """Entrance effect of a scheme and the transition that comes with it."""

    eff: str
    dir: str | None = None
    start: str = "click"  # how body items start: "click" or "with"
    dur: int = 500
    by_para: bool = False  # body builds one bullet at a time
    dim: bool = False  # the previous bullet dims when the next one appears
    transition: tuple[str, str | None] | None = None  # (type, dir)


SCHEMES: dict[str, SchemeSpec] = {
    "appear": SchemeSpec("appear", by_para=True, dur=0),
    "appear_dim": SchemeSpec("appear", by_para=True, dim=True, dur=0),
    "fade_all": SchemeSpec("fade", start="with", dur=1000),
    "fade_one": SchemeSpec("fade", by_para=True),
    "faded_wipe": SchemeSpec("wipe", "b", dur=1000, transition=("fade", None)),
    "faded_zoom": SchemeSpec("zoom", dur=1000, transition=("fade", None)),
    "dissolve": SchemeSpec("dissolve", dur=1000, transition=("dissolve", None)),
    "random_bars": SchemeSpec("randomBars", "horz", dur=1000),
    "wipe": SchemeSpec("wipe", "b", transition=("wipe", "d")),
    "blinds": SchemeSpec("blinds", "horz", dur=1000, transition=("blinds", "horz")),
    "ascend": SchemeSpec("ascend", dur=1000),
    "descend": SchemeSpec("descend", dur=1000),
    "zoom": SchemeSpec("zoom", dur=1000),
    "expand": SchemeSpec("expand", dur=1000),
    "spinner": SchemeSpec("spinner", dur=1000),
    "peek_in": SchemeSpec("peekIn", "b", dur=1000),
    "fly_in": SchemeSpec("flyIn", "b"),
    "checkerboard": SchemeSpec("checkerboard", "across", dur=1000, transition=("checker", "horz")),
    "wheel": SchemeSpec("wheel", "4", dur=1000, transition=("wedge", None)),
    "plus": SchemeSpec("plus", "out", dur=1000, transition=("plus", None)),
    "diamond": SchemeSpec("diamond", "out", dur=1000, transition=("diamond", None)),
    "box_out": SchemeSpec("box", "out", dur=1000, transition=("zoom", "out")),
}

_TITLE_TYPES = ("title", "ctrTitle")
_SKIPPED_PLACEHOLDERS = ("dt", "ftr", "sldNum", "hdr")
#: How long the previous bullet takes to dim (ms).
_DIM_DUR = 250


def _has_text(shape: Shape) -> bool:
    text = getattr(shape, "text", None)
    return text is not None and bool(text.plain_text.strip())


def scheme_targets(slide: Slide) -> list[Shape]:
    """Shapes a scheme animates: the title first, then body text, in z order.

    Title and body placeholders count even while empty; other shapes count only when
    they hold text, so lines, pictures and plain decorative shapes stay still.
    Footer, date, slide-number and header placeholders never animate.
    """
    titles: list[Shape] = []
    bodies: list[Shape] = []
    for sh in slide.shapes:
        ph = getattr(sh, "placeholder", None)
        kind = getattr(ph, "type", None) if ph is not None else None
        if kind in _SKIPPED_PLACEHOLDERS:
            continue
        if kind in _TITLE_TYPES:
            titles.append(sh)
        elif kind is not None and getattr(sh, "text", None) is not None:
            bodies.append(sh)
        elif _has_text(sh):
            bodies.append(sh)
    return titles + bodies


def _new_id() -> str:
    return f"sch_{uuid.uuid4().hex[:6]}"


def _scheme_animations(slide: Slide, spec: SchemeSpec) -> list[Animation]:
    anims: list[Animation] = []
    for order, sh in enumerate(scheme_targets(slide)):
        # The first target (usually the title) builds automatically on slide entry.
        start = "with" if order == 0 else spec.start
        paragraphs = sh.text.paragraphs if sh.text is not None else []
        filled = [i for i, p in enumerate(paragraphs) if p.plain_text.strip()]
        if order == 0 or not spec.by_para or len(filled) < 2:
            anims.append(
                Animation(
                    id=_new_id(),
                    sid=sh.id,
                    eff=spec.eff,
                    dir=spec.dir,
                    start=start,
                    dur=spec.dur,
                )
            )
            continue
        previous: int | None = None
        for para in filled:
            anims.append(
                Animation(
                    id=_new_id(),
                    sid=sh.id,
                    eff=spec.eff,
                    dir=spec.dir,
                    start=start,
                    dur=spec.dur,
                    para=para,
                )
            )
            if spec.dim and previous is not None:
                anims.append(
                    Animation(
                        id=_new_id(),
                        sid=sh.id,
                        cls="emph",
                        eff="transparency",
                        start="with",
                        dur=_DIM_DUR,
                        para=previous,
                    )
                )
            previous = para
    return anims


def apply_animation_scheme(slide: Slide, scheme_key: str) -> None:
    """Replace ``slide``'s animations with the scheme's (``"none"`` clears them).

    A scheme that comes with a transition sets it; others leave the transition alone.
    """
    slide.animation_scheme = scheme_key  # type: ignore[attr-defined]
    spec = SCHEMES.get(scheme_key)
    if spec is None:
        slide.animations = []
        return
    slide.animations = _scheme_animations(slide, spec)
    if spec.transition is not None:
        kind, direction = spec.transition
        trans = slide.transition or Transition()
        trans.type = kind
        trans.dir = direction
        trans.thruBlk = False
        trans.spokes = None
        trans.orient = None
        slide.transition = trans
