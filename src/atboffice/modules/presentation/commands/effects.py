# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.transition.*`` and ``lectern.animation.*``: transitions and animations (#709)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    shape_of,
    slide_index,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_ANIMATIONS
from atboffice.modules.presentation.models.slide import Animation, Transition, default_amount
from atboffice.modules.presentation.tools.transition_sounds import TRANSITION_SOUNDS

SPEEDS = ("fast", "med", "slow")
ANIMATION_CLASSES = ("entr", "emph", "exit", "path")
STARTS = ("click", "with", "after")
#: Animation fields ``lectern.animation.update`` changes.
ANIMATION_FIELDS = (
    "cls",
    "eff",
    "dir",
    "start",
    "dur",
    "delay",
    "by",
    "repeat",
    "amount",
    "trigger_sid",
)


@dataclass
class SetTransitionParams:
    """The transition into ``slides`` (every slide when ``all`` is set).

    ``type`` is an effect such as none, fade, push, wipe, split, cover or zoom;
    ``after`` advances automatically after that many seconds. ``sound`` is a built-in
    sound (applause, chime, click, explosion, laser, whoosh), "" for none, or the name of
    the sound the slide already has.
    """

    type: str = "fade"
    speed: str = "med"
    dir: str | None = None
    click: bool = True
    after: float | None = None
    duration_ms: int | None = None
    sound: str = ""
    thru_black: bool = False
    spokes: int | None = None
    orient: str | None = None
    slides: list[int] = field(default_factory=list)
    all: bool = False


def set_transition(session: DocumentSession, params: SetTransitionParams) -> dict[str, Any]:
    s = lectern(session)
    if params.speed not in SPEEDS:
        raise invalid(f"unknown speed {params.speed!r}", allowed=list(SPEEDS))
    if params.after is not None and params.after < 0:
        raise invalid("after cannot be negative")
    if params.duration_ms is not None and params.duration_ms < 0:
        raise invalid("duration_ms cannot be negative")
    pres = s.presentation
    if params.all:
        picked = list(range(len(pres.slides)))
    else:
        wanted = params.slides or [s.selection.slide_index]
        picked = sorted({slide_index(pres, i) for i in wanted})
    if params.sound not in TRANSITION_SOUNDS:
        for i in picked:
            if pres.slides[i].transition.sound != params.sound:
                raise invalid(
                    f"unknown sound {params.sound!r}", allowed=[n for n in TRANSITION_SOUNDS if n]
                )
    with s.edit(kind="transition") as deck:
        for i in picked:
            old = deck.slides[i].transition
            deck.slides[i].transition = Transition(
                type=params.type or "none",
                speed=params.speed,
                click=bool(params.click),
                after=params.after,
                dir=params.dir,
                dur=params.duration_ms,
                thruBlk=bool(params.thru_black),
                spokes=params.spokes,
                orient=params.orient,
                sound=params.sound,
                sound_key=old.sound_key if params.sound == old.sound else "",
                # The writer keeps the file's own markup while the effect stays the same.
                source=old.source,
            )
    return {"slides": picked, "type": params.type}


def _check_animation(values: dict[str, Any]) -> None:
    if values.get("cls") is not None and values["cls"] not in ANIMATION_CLASSES:
        raise invalid(f"unknown animation class {values['cls']!r}", allowed=list(ANIMATION_CLASSES))
    if values.get("start") is not None and values["start"] not in STARTS:
        raise invalid(f"unknown start {values['start']!r}", allowed=list(STARTS))
    for key in ("dur", "delay"):
        if values.get(key) is not None and int(values[key]) < 0:
            raise invalid(f"{key} cannot be negative")
    if values.get("amount") is not None and float(values["amount"]) <= 0:
        raise invalid("amount must be positive")


def _new_animation_id(slide: Any) -> str:
    used = {a.id for a in slide.animations}
    n = 1
    while f"anim_{n}" in used:
        n += 1
    return f"anim_{n}"


@dataclass
class AddAnimationParams:
    """Animate shape ``shape_id``: ``cls`` entr/emph/exit/path with effect ``eff``.

    It plays on ``start`` (click, with or after the previous one), lasting ``dur``
    ms after ``delay`` ms; it is added at ``index`` in the slide's order (last when omitted).
    """

    slide: int
    shape_id: str
    eff: str = "fade"
    cls: str = "entr"
    dir: str | None = None
    start: str = "click"
    dur: int = 500
    delay: int = 0
    index: int | None = None


def add_animation(session: DocumentSession, params: AddAnimationParams) -> dict[str, Any]:
    s = lectern(session)
    _check_animation(vars(params))
    slide = slide_of(s.presentation, params.slide)
    shape_of(slide, params.shape_id)
    with s.edit(kind="animation"):
        anim = Animation(
            id=_new_animation_id(slide),
            sid=params.shape_id,
            cls=params.cls,
            eff=params.eff,
            dir=params.dir,
            start=params.start,
            dur=int(params.dur),
            delay=int(params.delay),
        )
        at = len(slide.animations) if params.index is None else params.index
        slide.animations.insert(max(0, min(at, len(slide.animations))), anim)
    return {"animation_id": anim.id, "order": [a.id for a in slide.animations]}


def _animation(slide: Any, animation_id: str) -> Animation:
    for anim in slide.animations:
        if anim.id == animation_id:
            return anim  # type: ignore[no-any-return]
    raise invalid(
        f"slide {slide.id} has no animation {animation_id!r}",
        animations=[a.id for a in slide.animations],
    )


@dataclass
class UpdateAnimationParams:
    """Change fields of animation ``animation_id`` (cls, eff, dir, start, dur, delay, ...);
    ``index`` moves it in the slide's order."""

    slide: int
    animation_id: str
    values: dict[str, Any] = field(default_factory=dict)
    index: int | None = None


def update_animation(session: DocumentSession, params: UpdateAnimationParams) -> dict[str, Any]:
    s = lectern(session)
    unknown = sorted(set(params.values) - set(ANIMATION_FIELDS))
    if unknown:
        raise invalid(
            f"unknown animation field(s) {', '.join(unknown)}", allowed=list(ANIMATION_FIELDS)
        )
    _check_animation(params.values)
    slide = slide_of(s.presentation, params.slide)
    if params.values.get("trigger_sid"):
        shape_of(slide, params.values["trigger_sid"])
    anim = _animation(slide, params.animation_id)
    with s.edit(kind="animation"):
        for key, value in params.values.items():
            setattr(anim, key, value)
        if "eff" in params.values and params.values.get("amount") is None:
            anim.amount = default_amount(anim.eff)
        if params.index is not None:
            slide.animations.remove(anim)
            slide.animations.insert(max(0, min(params.index, len(slide.animations))), anim)
    return {"animation_id": anim.id, "order": [a.id for a in slide.animations]}


@dataclass
class RemoveAnimationsParams:
    """Remove animations ``animation_ids`` from slide ``slide``."""

    slide: int
    animation_ids: list[str]


def remove_animations(session: DocumentSession, params: RemoveAnimationsParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    gone = [_animation(slide, aid) for aid in dict.fromkeys(params.animation_ids)]
    if not gone:
        raise invalid("name at least one animation")
    with s.edit(kind="animation"):
        slide.animations = [a for a in slide.animations if all(a is not g for g in gone)]
    return {"removed": [a.id for a in gone], "order": [a.id for a in slide.animations]}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_ANIMATIONS)
    return [
        spec(
            "lectern.transition.set",
            "切换效果",
            set_transition,
            SetTransitionParams,
            "Set the transition into slides, and when they advance.",
        ),
        spec(
            "lectern.animation.add",
            "添加动画",
            add_animation,
            AddAnimationParams,
            "Animate a shape (entrance, emphasis, exit or motion path).",
        ),
        spec(
            "lectern.animation.update",
            "编辑动画",
            update_animation,
            UpdateAnimationParams,
            "Change an animation's effect, timing or place in the order.",
        ),
        spec(
            "lectern.animation.remove",
            "删除动画",
            remove_animations,
            RemoveAnimationsParams,
            "Remove animations from a slide.",
        ),
    ]
