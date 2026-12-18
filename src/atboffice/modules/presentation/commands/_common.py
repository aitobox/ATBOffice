# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What every ``lectern.*`` command shares: finding the session, slide and shape (#709).

Commands name a slide by its position in the deck, counted from 0, and a
shape by its ``id`` (unique on its slide since #708; ``lectern.read.get_slide``
lists them). Every edit runs inside :meth:`LecternSession.edit`, so it is one
undo step and a failure leaves the deck as it was.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from atboffice.control.commands import (
    ERROR_FAILED,
    ERROR_INVALID_PARAMS,
    CommandError,
    CommandSpec,
)
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands.session import PRESENTATION, LecternSession
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Fill, Line, Shape, iter_shapes
from atboffice.modules.presentation.models.slide import Slide


def lectern(session: DocumentSession) -> LecternSession:
    """``session`` as a :class:`LecternSession`.

    Raises:
        CommandError: ``failed`` when the session is not a Lectern deck.
    """
    if not isinstance(session, LecternSession) or not isinstance(session.model, Presentation):
        raise CommandError(
            ERROR_FAILED,
            f"Session {session.session_id} is not a {PRESENTATION} session",
            detail={"kind": session.kind},
        )
    return session


def invalid(message: str, **detail: Any) -> CommandError:
    """An ``invalid_params`` error with ``detail``."""
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


def slide_index(pres: Presentation, index: int, *, allow_end: bool = False) -> int:
    """``index`` checked against the deck (``allow_end`` also accepts ``len(slides)``)."""
    last = len(pres.slides) if allow_end else len(pres.slides) - 1
    if not 0 <= index <= last:
        raise invalid(
            f"slide {index} does not exist; the deck has {len(pres.slides)} slide(s)",
            slide=index,
            slides=len(pres.slides),
        )
    return index


def slide_of(pres: Presentation, index: int) -> Slide:
    """The slide at ``index``; raises ``invalid_params`` when there is none."""
    return pres.slides[slide_index(pres, index)]


def shape_of(slide: Slide, shape_id: str) -> Shape:
    """The shape ``shape_id`` on ``slide`` (group members included)."""
    for shape in iter_shapes(slide.shapes):
        if shape.id == shape_id:
            return shape
    raise invalid(
        f"slide {slide.id} has no shape {shape_id!r}",
        shape_id=shape_id,
        shapes=[s.id for s in iter_shapes(slide.shapes)],
    )


def container_of(slide: Slide, shape: Shape) -> list[Shape]:
    """The list that holds ``shape``: the slide's shapes or a group's members."""
    if any(s is shape for s in slide.shapes):
        return slide.shapes
    for group in iter_shapes(slide.shapes):
        if any(k is shape for k in group.kids):
            return group.kids
    raise invalid(f"shape {shape.id!r} is not on slide {slide.id}", shape_id=shape.id)


def new_shape_id(slide: Slide, prefix: str) -> str:
    """An id no shape on ``slide`` has: ``<prefix>_<n>`` with the smallest free ``n``."""
    used = {s.id for s in iter_shapes(slide.shapes)}
    n = 1
    while f"{prefix}_{n}" in used:
        n += 1
    return f"{prefix}_{n}"


def shape_summary(shape: Shape) -> dict[str, Any]:
    """What a command returns about a shape it made or changed."""
    return {
        "shape_id": shape.id,
        "type": shape.type,
        "x": shape.x,
        "y": shape.y,
        "w": shape.w,
        "h": shape.h,
    }


def apply_fields(target: Any, values: dict[str, Any], allowed: tuple[str, ...], what: str) -> None:
    """Set each of ``values`` on ``target``; a key outside ``allowed`` is an error."""
    unknown = sorted(set(values) - set(allowed))
    if unknown:
        raise invalid(
            f"{what} has no field(s) {', '.join(unknown)}", unknown=unknown, allowed=list(allowed)
        )
    for key, value in values.items():
        setattr(target, key, value)


FILL_FIELDS = ("type", "color", "alpha", "angle", "pattern", "fg", "bg", "stops")
LINE_FIELDS = ("type", "color", "alpha", "width", "dash", "cap", "join", "cmpd")


def make_fill(values: dict[str, Any] | None) -> Fill | None:
    """A :class:`Fill` from ``values`` (None stays None)."""
    if values is None:
        return None
    fill = Fill()
    apply_fields(fill, values, FILL_FIELDS, "a fill")
    return fill


def make_line(values: dict[str, Any] | None) -> Line | None:
    """A :class:`Line` from ``values`` (None stays None)."""
    if values is None:
        return None
    line = Line()
    apply_fields(line, values, LINE_FIELDS, "a line")
    return line


def spec_factory(scope: str) -> Callable[..., CommandSpec]:
    """A helper that builds a Lectern :class:`CommandSpec` reporting ``scope``."""

    def spec(
        name: str,
        label: str,
        run: Any,
        model: type | None,
        summary: str,
        *,
        change_scope: str | None = None,
    ) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=PRESENTATION,
            summary=summary,
            scope=change_scope or scope,
        )

    return spec
