# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.text.*``: replace and format the text of a shape (#709).

Paragraphs are counted from 0 within the shape; ``paragraphs`` left empty
means every paragraph.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    shape_of,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SHAPES
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

#: Run attributes ``lectern.text.format_run`` sets.
RUN_FIELDS = (
    "bold",
    "italic",
    "underline",
    "u_style",
    "strike",
    "size",
    "color",
    "font",
    "font_ea",
    "baseline",
    "cap",
    "spc",
)
#: Paragraph alignments.
ALIGNMENTS = ("l", "ctr", "r", "just", "dist")
BULLET_TYPES = ("none", "char", "num")


def _text_body(shape: Shape) -> TextBody:
    if shape.type in ("table", "chart", "group", "image", "line"):
        raise invalid(f"shape {shape.id!r} ({shape.type}) holds no text of its own")
    if shape.text is None:
        shape.text = TextBody.create_empty()
    return shape.text


def _paragraphs(body: TextBody, wanted: list[int]) -> list[Paragraph]:
    if not wanted:
        return list(body.paragraphs)
    count = len(body.paragraphs)
    bad = [i for i in wanted if not 0 <= i < count]
    if bad:
        raise invalid(
            f"the shape has {count} paragraph(s); no paragraph {bad[0]}", paragraphs=count
        )
    return [body.paragraphs[i] for i in dict.fromkeys(wanted)]


@dataclass
class SetTextParams:
    """Replace the text of a shape with ``text`` (``\\n`` starts a new paragraph).

    The first run's formatting and each paragraph's level and alignment carry
    over to the new text where there is a paragraph to take them from.
    """

    slide: int
    shape_id: str
    text: str


def set_text(session: DocumentSession, params: SetTextParams) -> dict[str, Any]:
    s = lectern(session)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    with s.edit(kind="canvas"):
        body = _text_body(shape)
        old = list(body.paragraphs)
        template = next((r for p in old for r in p.runs), None)
        new: list[Paragraph] = []
        for k, line in enumerate(str(params.text).split("\n")):
            src = old[min(k, len(old) - 1)] if old else None
            run = (
                dataclasses.replace(template, text=line, field=None)
                if template is not None
                else TextRun(text=line)
            )
            new.append(
                Paragraph(
                    level=src.level if src else 0,
                    props=dict(src.props) if src else {},
                    runs=[run],
                    end_props=dict(src.end_props) if src else {},
                )
            )
        body.paragraphs = new
    return {"shape_id": shape.id, "paragraphs": len(new), "text": body.plain_text}


@dataclass
class FormatRunParams:
    """Set character formatting on the text of a shape.

    ``format`` holds any of ``bold``, ``italic``, ``underline``, ``strike``
    (true/false), ``size`` (points), ``color`` (``#RRGGBB`` or a theme slot),
    ``font``, ``font_ea``, ``u_style`` (``dbl``, ``dotted``, ``dash``, ``wavy``),
    ``baseline`` (30000 raises, -25000 lowers), ``cap`` (``all``, ``small``,
    ``none``) and ``spc`` (points between letters). ``match`` limits the change to runs that contain
    that text; it is split out into a run of its own first.
    """

    slide: int
    shape_id: str
    format: dict[str, Any]
    paragraphs: list[int] = field(default_factory=list)
    match: str = ""


def _split_matches(para: Paragraph, needle: str) -> list[TextRun]:
    """Split ``para``'s runs so every occurrence of ``needle`` is a run; return those runs."""
    hits: list[TextRun] = []
    runs: list[TextRun] = []
    for run in para.runs:
        text = run.text
        start = 0
        while needle and (at := text.find(needle, start)) != -1:
            if at > start:
                runs.append(dataclasses.replace(run, text=text[start:at]))
            hit = dataclasses.replace(run, text=needle)
            runs.append(hit)
            hits.append(hit)
            start = at + len(needle)
        if start == 0:
            runs.append(run)
        elif start < len(text):
            runs.append(dataclasses.replace(run, text=text[start:]))
    para.runs = runs
    return hits


def format_run(session: DocumentSession, params: FormatRunParams) -> dict[str, Any]:
    s = lectern(session)
    unknown = sorted(set(params.format) - set(RUN_FIELDS))
    if unknown or not params.format:
        raise invalid(
            "format sets one or more of " + ", ".join(RUN_FIELDS),
            unknown=unknown,
            allowed=list(RUN_FIELDS),
        )
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    changed = 0
    with s.edit(kind="canvas"):
        body = _text_body(shape)
        for para in _paragraphs(body, params.paragraphs):
            runs = _split_matches(para, params.match) if params.match else para.runs
            for run in runs:
                for key, value in params.format.items():
                    setattr(run, key, value)
                if "color" in params.format:
                    # A plain, opaque colour replaces a gradient or picture fill.
                    run.grad, run.alpha = None, 1.0
                changed += 1
    if params.match and not changed:
        raise invalid(f"the shape's text does not contain {params.match!r}", match=params.match)
    return {"shape_id": shape.id, "runs": changed}


@dataclass
class FormatParagraphParams:
    """Set paragraph formatting: ``align`` (l, ctr, r, just, dist), ``level`` (0-8),
    ``space_before`` / ``space_after`` (points) and ``line_spacing`` (multiple, e.g. 1.5)."""

    slide: int
    shape_id: str
    paragraphs: list[int] = field(default_factory=list)
    align: str | None = None
    level: int | None = None
    space_before: float | None = None
    space_after: float | None = None
    line_spacing: float | None = None


def format_paragraph(session: DocumentSession, params: FormatParagraphParams) -> dict[str, Any]:
    s = lectern(session)
    if params.align is not None and params.align not in ALIGNMENTS:
        raise invalid(f"unknown alignment {params.align!r}", allowed=list(ALIGNMENTS))
    if params.level is not None and not 0 <= params.level <= 8:
        raise invalid("level is 0..8", level=params.level)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    with s.edit(kind="canvas"):
        paras = _paragraphs(_text_body(shape), params.paragraphs)
        for para in paras:
            if params.align is not None:
                para.props["algn"] = params.align
            if params.level is not None:
                para.level = params.level
            if params.space_before is not None:
                para.props["spcBef"] = {"pts": float(params.space_before)}
            if params.space_after is not None:
                para.props["spcAft"] = {"pts": float(params.space_after)}
            if params.line_spacing is not None:
                para.props["lnSpc"] = {"pct": round(float(params.line_spacing) * 100.0, 3)}
    return {"shape_id": shape.id, "paragraphs": len(paras)}


@dataclass
class SetBulletsParams:
    """Bullets for paragraphs: ``type`` none, char (with ``char``) or num (with ``scheme``)."""

    slide: int
    shape_id: str
    type: str = "char"
    char: str = "•"
    scheme: str = "arabicPeriod"
    start: int = 1
    paragraphs: list[int] = field(default_factory=list)


def set_bullets(session: DocumentSession, params: SetBulletsParams) -> dict[str, Any]:
    s = lectern(session)
    if params.type not in BULLET_TYPES:
        raise invalid(f"unknown bullet type {params.type!r}", allowed=list(BULLET_TYPES))
    bullet: dict[str, Any] = {"t": params.type}
    if params.type == "char":
        bullet["ch"] = params.char or "•"
    elif params.type == "num":
        bullet["ch"] = "1."
        bullet["scheme"] = params.scheme
        if params.start != 1:
            bullet["start"] = int(params.start)
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    with s.edit(kind="canvas"):
        paras = _paragraphs(_text_body(shape), params.paragraphs)
        for para in paras:
            para.props["bu"] = dict(bullet)
    return {"shape_id": shape.id, "paragraphs": len(paras)}


ANCHORS = ("t", "ctr", "b")
#: Values of ``a:bodyPr vert`` that the text painter draws.
TEXT_DIRECTIONS = ("horz", "eaVert", "vert", "vert270", "wordArtVert")
MAX_COLUMNS = 16


@dataclass
class SetTextBodyParams:
    """Text box layout: vertical ``anchor`` (t, ctr, b) and number of ``columns``.

    ``vert`` turns the text: horz, eaVert (upright East Asian columns), vert, vert270
    or wordArtVert.
    """

    slide: int
    shape_id: str
    anchor: str | None = None
    columns: int | None = None
    column_gap: float | None = None
    vert: str | None = None


def set_text_body(session: DocumentSession, params: SetTextBodyParams) -> dict[str, Any]:
    """Home > Paragraph > Align Text and Columns (#727)."""
    s = lectern(session)
    if params.anchor is not None and params.anchor not in ANCHORS:
        raise invalid(f"unknown text anchor {params.anchor!r}", allowed=list(ANCHORS))
    if params.columns is not None and not 1 <= params.columns <= MAX_COLUMNS:
        raise invalid(f"columns is 1..{MAX_COLUMNS}", columns=params.columns)
    if params.column_gap is not None and params.column_gap < 0:
        raise invalid("column gap cannot be negative", column_gap=params.column_gap)
    if params.vert is not None and params.vert not in TEXT_DIRECTIONS:
        raise invalid(f"unknown text direction {params.vert!r}", allowed=list(TEXT_DIRECTIONS))
    shape = shape_of(slide_of(s.presentation, params.slide), params.shape_id)
    with s.edit(kind="canvas"):
        body = _text_body(shape)
        if params.anchor is not None:
            body.anchor = params.anchor
        if params.vert is not None:
            body.vert = None if params.vert == "horz" else params.vert
        if params.columns is not None:
            body.cols = int(params.columns)
            body.has_explicit_cols = True
        if params.column_gap is not None:
            body.col_gap = float(params.column_gap)
    return {
        "shape_id": shape.id,
        "anchor": body.anchor,
        "columns": body.cols,
        "column_gap": body.col_gap,
    }


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SHAPES)
    return [
        spec("lectern.text.set", "编辑文本", set_text, SetTextParams, "Replace a shape's text."),
        spec(
            "lectern.text.format_run",
            "字体",
            format_run,
            FormatRunParams,
            "Set bold, italic, size, colour or font on a shape's text, or on matching text.",
        ),
        spec(
            "lectern.text.format_paragraph",
            "段落",
            format_paragraph,
            FormatParagraphParams,
            "Set alignment, level and spacing of a shape's paragraphs.",
        ),
        spec(
            "lectern.text.set_bullets",
            "项目符号和编号",
            set_bullets,
            SetBulletsParams,
            "Set or remove bullets or numbering on a shape's paragraphs.",
        ),
        spec(
            "lectern.text.set_body",
            "文本框布局",
            set_text_body,
            SetTextBodyParams,
            "Set a text box's vertical alignment and number of columns.",
        ),
    ]
