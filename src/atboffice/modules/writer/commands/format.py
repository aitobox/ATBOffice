# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.format.*``: character and paragraph formatting (#699).

Each command acts on a :class:`~._common.TextRange`, or on the selection when
the range is left out. Character formatting changes only the text inside the
range (runs are split at its ends); paragraph formatting changes every
paragraph the range touches.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    paragraphs_in,
    quire,
    resolve_range,
)
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.models.asian_layout import format_item
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    normalize,
    plen,
    split_at,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties

_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")

Underline = Literal["none", "single", "double", "dotted", "dashed", "wave"]
VertAlign = Literal["baseline", "superscript", "subscript"]
Alignment = Literal["left", "center", "right", "both", "distribute"]
LineRule = Literal["auto", "exact", "atLeast"]


def format_runs(
    doc: Document, start: DocPos, end: DocPos, apply: Any, *, empty_paragraphs: bool = True
) -> int:
    """Call ``apply(run_props)`` on every text run from ``start`` to ``end``.

    Runs are split at both ends first, so only the text inside the range
    changes. An empty range formats nothing. Returns how many runs changed.
    """
    count = 0
    for p in paragraphs_in(doc, start, end):
        s = start.offset if p.id == start.para_id else 0
        e = end.offset if p.id == end.para_id else plen(p)
        if s >= e:
            if empty_paragraphs and plen(p) == 0 and start != end:
                apply(p.r_pr)  # the paragraph mark, so new text keeps the format
            continue
        i0 = split_at(p, s)
        i1 = split_at(p, e)
        for i in range(i0, i1):
            item = p.runs[i]
            if getattr(item, "t", "") == "text":
                if item.r_pr is None:
                    item.r_pr = RunProperties()
                apply(item.r_pr)
                count += 1
            elif format_item(item, apply):
                count += 1
        normalize(p)
    return count


@dataclass
class RunFormatParams:
    """Character formatting to set; a field left out stays as it is."""

    range: TextRange | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: Underline | None = None
    strike: bool | None = None
    vert_align: VertAlign | None = None
    font: str | None = None
    font_east_asian: str | None = None
    size: float | None = None
    color: str | None = None
    highlight: str | None = None
    caps: bool | None = None
    small_caps: bool | None = None
    hidden: bool | None = None


def _check_run_params(params: RunFormatParams) -> None:
    if params.size is not None and not 1 <= params.size <= 1638:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"size must be between 1 and 1638 points, not {params.size}",
            detail={"size": params.size},
        )
    if params.color is not None and params.color != "auto" and not _HEX.match(params.color):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"color must be 'auto' or six hex digits such as 'FF0000', not {params.color!r}",
            detail={"color": params.color},
        )
    for name in ("font", "font_east_asian"):
        value = getattr(params, name)
        if value is not None and not value.strip():
            raise CommandError(ERROR_INVALID_PARAMS, f"{name} must not be empty")


def _run_setter(params: RunFormatParams) -> Any:
    def apply(r: RunProperties) -> None:
        if params.bold is not None:
            r.b = params.bold
            r.b_off = not params.bold
        if params.italic is not None:
            r.i = params.italic
            r.i_off = not params.italic
        if params.underline is not None:
            r.u = params.underline
        if params.strike is not None:
            r.strike = params.strike
            r.strike_off = not params.strike
        if params.vert_align is not None:
            r.vert = params.vert_align
            r.vert_explicit = True
        if params.font is not None:
            r.font = params.font.strip()
            r.font_explicit = True
        if params.font_east_asian is not None:
            r.font_ea = params.font_east_asian.strip()
            r.font_ea_explicit = True
        if params.size is not None:
            r.sz = float(params.size)
        if params.color is not None:
            r.color = params.color.upper() if params.color != "auto" else "auto"
        if params.highlight is not None:
            r.highlight = None if params.highlight in ("", "none") else params.highlight
        if params.caps is not None:
            r.caps = params.caps
        if params.small_caps is not None:
            r.small_caps = params.small_caps
        if params.hidden is not None:
            r.vanish = params.hidden

    return apply


def format_run(session: DocumentSession, params: RunFormatParams) -> dict[str, Any]:
    q = quire(session)
    _check_run_params(params)
    start, end = resolve_range(q, params.range)
    if start == end:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            "range is empty; select the text to format",
            detail={"range": doc_range(q.document, start)},
        )
    apply = _run_setter(params)
    changed = q.edit(lambda: format_runs(q.document, start, end, apply), "字体格式")
    return {"range": doc_range(q.document, start, end), "runs": changed or 0}


@dataclass
class ParagraphFormatParams:
    """Paragraph formatting to set (points for lengths); a field left out stays."""

    range: TextRange | None = None
    alignment: Alignment | None = None
    indent_left: float | None = None
    indent_right: float | None = None
    first_line: float | None = None
    space_before: float | None = None
    space_after: float | None = None
    line_spacing: float | None = None
    line_rule: LineRule | None = None
    keep_with_next: bool | None = None
    keep_lines_together: bool | None = None
    page_break_before: bool | None = None
    outline_level: int | None = None


def apply_paragraph_format(p: Paragraph, params: ParagraphFormatParams) -> None:
    """Set the fields of ``params`` that were given on ``p``."""
    if p.p_pr is None:
        p.p_pr = ParagraphProperties()
    pp = p.p_pr
    if params.alignment is not None:
        pp.jc = params.alignment
        pp.jc_explicit = True
    if params.indent_left is not None:
        pp.ind.left = float(params.indent_left)
        pp.ind.left_explicit = True
    if params.indent_right is not None:
        pp.ind.right = float(params.indent_right)
        pp.ind.right_explicit = True
    if params.first_line is not None:
        pp.ind.first_line = float(params.first_line)
        pp.ind.first_line_explicit = True
    if params.space_before is not None:
        pp.sp.before = float(params.space_before)
        pp.sp.before_explicit = True
    if params.space_after is not None:
        pp.sp.after = float(params.space_after)
        pp.sp.after_explicit = True
    if params.line_spacing is not None:
        pp.sp.line = float(params.line_spacing)
        pp.sp.line_explicit = True
    if params.line_rule is not None:
        pp.sp.line_rule = params.line_rule
        pp.sp.line_rule_explicit = True
    if params.keep_with_next is not None:
        pp.keep_next = params.keep_with_next
    if params.keep_lines_together is not None:
        pp.keep_lines = params.keep_lines_together
    if params.page_break_before is not None:
        pp.page_break_before = params.page_break_before
    if params.outline_level is not None:
        pp.outline_level = params.outline_level if params.outline_level >= 0 else None


def format_paragraph(session: DocumentSession, params: ParagraphFormatParams) -> dict[str, Any]:
    q = quire(session)
    for name in ("space_before", "space_after"):
        value = getattr(params, name)
        if value is not None and value < 0:
            raise CommandError(ERROR_INVALID_PARAMS, f"{name} must not be negative")
    if params.line_spacing is not None and params.line_spacing <= 0:
        raise CommandError(ERROR_INVALID_PARAMS, "line_spacing must be greater than 0")
    if params.outline_level is not None and params.outline_level > 8:
        raise CommandError(ERROR_INVALID_PARAMS, "outline_level must be 0..8, or -1 for body text")
    start, end = resolve_range(q, params.range)

    def mutate() -> int:
        paras = paragraphs_in(q.document, start, end)
        for p in paras:
            apply_paragraph_format(p, params)
        return len(paras)

    count = q.edit(mutate, "段落")
    return {"range": doc_range(q.document, start, end), "paragraphs": count or 0}


@dataclass
class StyleParams:
    """Apply the paragraph style ``style`` (its id, e.g. ``"Heading1"``)."""

    style: str
    range: TextRange | None = None


def apply_style(session: DocumentSession, params: StyleParams) -> dict[str, Any]:
    from atboffice.modules.writer.models.styles import builtin_styles

    q = quire(session)
    style_id = params.style.strip()
    doc = q.document
    builtins = builtin_styles()
    if style_id not in doc.styles and style_id not in builtins:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No style named {style_id!r}",
            detail={"style": style_id, "styles": sorted(set(doc.styles) | set(builtins))[:200]},
        )
    start, end = resolve_range(q, params.range)

    def mutate() -> int:
        if style_id not in doc.styles:
            doc.styles[style_id] = copy.deepcopy(builtins[style_id])
        paras = paragraphs_in(doc, start, end)
        for p in paras:
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            p.p_pr.style = style_id
        return len(paras)

    count = q.edit(mutate, "样式")
    return {"range": doc_range(doc, start, end), "paragraphs": count or 0, "style": style_id}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.format.run",
            label="字体格式",
            run=format_run,
            params_model=RunFormatParams,
            kind=WRITER,
            summary="Set bold, italic, underline, font, size, colour and similar on a text range.",
            scope="blocks",
        ),
        CommandSpec(
            name="quire.format.paragraph",
            label="段落",
            run=format_paragraph,
            params_model=ParagraphFormatParams,
            kind=WRITER,
            summary="Set alignment, indents, spacing and pagination options of paragraphs.",
            scope="blocks",
        ),
        CommandSpec(
            name="quire.format.style",
            label="样式",
            run=apply_style,
            params_model=StyleParams,
            kind=WRITER,
            summary="Apply a paragraph style (such as Heading1) to the paragraphs of a range.",
            scope="styles",
        ),
    ]
