# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.page.setup``: paper size, orientation and margins (#699).

Sizes and margins are in points (72 to the inch). The change applies to every
section, as Word's Page Setup does for "Whole document".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import quire
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.models.document import Document, Paragraph, all_paragraphs
from atboffice.modules.writer.models.properties import SectionProperties

#: Named paper sizes, portrait, in points.
PAPER_SIZES: dict[str, tuple[float, float]] = {
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
    "a3": (841.9, 1190.55),
    "a4": (595.3, 841.9),
    "a5": (419.55, 595.3),
    "b5": (498.9, 708.65),
}

#: Smallest and largest page edge Word accepts, in points.
MIN_EDGE, MAX_EDGE = 72.0, 1584.0


@dataclass
class PageSetupParams:
    """Page settings; a field left out keeps its current value."""

    paper: str | None = None
    width: float | None = None
    height: float | None = None
    orientation: Literal["portrait", "landscape"] | None = None
    margin_top: float | None = None
    margin_bottom: float | None = None
    margin_left: float | None = None
    margin_right: float | None = None


def sections(doc: Document) -> list[SectionProperties]:
    """Every section's properties, the last (document) section last."""
    found = [p.sect for p in all_paragraphs(doc) if isinstance(p, Paragraph) and p.sect]
    return [*found, doc.sect]


def _check(params: PageSetupParams) -> None:
    if params.paper is not None and params.paper.lower() not in PAPER_SIZES:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"paper must be one of {sorted(PAPER_SIZES)}, not {params.paper!r}",
        )
    for name in ("width", "height"):
        value = getattr(params, name)
        if value is not None and not MIN_EDGE <= value <= MAX_EDGE:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"{name} must be {MIN_EDGE:g}..{MAX_EDGE:g} pt, not {value}"
            )
    for name in ("margin_top", "margin_bottom", "margin_left", "margin_right"):
        value = getattr(params, name)
        if value is not None and not 0 <= value <= MAX_EDGE / 2:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"{name} must be 0..{MAX_EDGE / 2:g} pt, not {value}"
            )


def apply_page_setup(sect: SectionProperties, params: PageSetupParams) -> None:
    """Change ``sect`` in place."""
    w, h = sect.pg_w, sect.pg_h
    if params.paper is not None:
        w, h = PAPER_SIZES[params.paper.lower()]
        if sect.orient == "landscape":
            w, h = h, w
    w = params.width if params.width is not None else w
    h = params.height if params.height is not None else h
    orient = params.orientation or sect.orient
    if params.orientation is not None and (w > h) != (orient == "landscape"):
        w, h = h, w
    sect.pg_w, sect.pg_h, sect.orient = w, h, orient
    sect.mt = sect.mt if params.margin_top is None else params.margin_top
    sect.mb = sect.mb if params.margin_bottom is None else params.margin_bottom
    sect.ml = sect.ml if params.margin_left is None else params.margin_left
    sect.mr = sect.mr if params.margin_right is None else params.margin_right


def _describe(sect: SectionProperties) -> dict[str, Any]:
    return {
        "width": sect.pg_w,
        "height": sect.pg_h,
        "orientation": sect.orient,
        "margins": {"top": sect.mt, "bottom": sect.mb, "left": sect.ml, "right": sect.mr},
    }


def page_setup(session: DocumentSession, params: PageSetupParams) -> dict[str, Any]:
    q = quire(session)
    _check(params)
    doc = q.document
    for sect in sections(doc):
        trial = SectionProperties(
            pg_w=sect.pg_w,
            pg_h=sect.pg_h,
            orient=sect.orient,
            mt=sect.mt,
            mb=sect.mb,
            ml=sect.ml,
            mr=sect.mr,
        )
        apply_page_setup(trial, params)
        if trial.ml + trial.mr >= trial.pg_w - 36 or trial.mt + trial.mb >= trial.pg_h - 36:
            raise CommandError(
                ERROR_INVALID_PARAMS, "the margins leave less than half an inch for the text"
            )

    def mutate() -> None:
        for sect in sections(doc):
            apply_page_setup(sect, params)

    q.edit(mutate, "页面设置")
    return {"sections": len(sections(doc)), **_describe(doc.sect)}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.page.setup",
            label="页面设置",
            run=page_setup,
            params_model=PageSetupParams,
            kind=WRITER,
            summary="Set paper size, orientation and margins for the whole document.",
            scope="document",
        )
    ]
