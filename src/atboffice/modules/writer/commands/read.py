# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.read.*``: what a document holds, without changing it (#701).

Every place these commands report is a ``range`` dictionary (story plus
``[paragraph, offset]`` pairs) that the editing commands take back as their
``range`` parameter, so an agent can find "the second heading" or "every
'TODO'" and then format, replace or comment on exactly that text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    fresh,
    paragraph_at,
    quire,
    resolve_range,
    run_props_at,
    story_of,
)
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.commands.tables import main_tables
from atboffice.modules.writer.models.document import (
    BookmarkStartItem,
    Document,
    Paragraph,
    Story,
    Table,
    ilen,
    info,
    plain_text,
    plen,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.models.revision import is_tracking, list_revisions

#: Most paragraphs one ``quire.read.text`` call returns.
MAX_PARAGRAPHS = 2000
#: Most matches one ``quire.read.find`` call returns.
MAX_MATCHES = 1000
_HEADING_STYLE = re.compile(r"(?i)heading\s*([1-9])$")
_OBJECT = "\ufffc"


# -- helpers ------------------------------------------------------------------------


def offset_text(p: Paragraph) -> tuple[str, list[int]]:
    """``p``'s text and, for each character, its caret offset in the paragraph.

    Tabs read as ``\\t``, line breaks as ``\\n`` and pictures or other objects
    as U+FFFC, so a match can be mapped back to the exact caret offsets.
    """
    chars: list[str] = []
    offsets: list[int] = []
    cur = 0
    for it in p.runs:
        n = ilen(it)
        if it.t == "text":
            text = getattr(it, "text", "")
            chars.extend(text)
            offsets.extend(range(cur, cur + len(text)))
        elif n > 0:
            if it.t == "tab":
                chars.append("\t")
            elif it.t == "br":
                kind = getattr(it, "break_type", "line")
                chars.append("\n" if kind == "line" else "\f" if kind == "page" else "\v")
            else:
                chars.append(_OBJECT)
            offsets.append(cur)
        cur += n
    return "".join(chars), offsets


def heading_level(doc: Document, p: Paragraph) -> int | None:
    """``p``'s outline level, 1..9, or None for body text."""
    style = p.p_pr.style or ""
    m = _HEADING_STYLE.match(style)
    if m:
        return int(m.group(1))
    if p.p_pr.outline_level is not None and 0 <= p.p_pr.outline_level < 9:
        return p.p_pr.outline_level + 1
    style_def = doc.styles.get(style) if style else None
    level = getattr(getattr(style_def, "p_pr", None), "outline_level", None)
    if level is not None and 0 <= level < 9:
        return int(level) + 1
    return None


def _story_paragraphs(story: Story) -> list[Paragraph]:
    return story.paras or [b for b in story.blocks if isinstance(b, Paragraph)]


def _whole(doc: Document, p: Paragraph) -> dict[str, Any]:
    return doc_range(doc, DocPos(p.id, 0), DocPos(p.id, plen(p)))


def _run_summary(r_pr: RunProperties) -> dict[str, Any]:
    out: dict[str, Any] = {
        "bold": bool(r_pr.b),
        "italic": bool(r_pr.i),
        "underline": r_pr.u or None,
        "font": r_pr.font or None,
        "size": r_pr.sz or None,
        "color": r_pr.color or None,
    }
    if r_pr.link:
        out["link"] = dict(r_pr.link)
    return out


# -- quire.read.outline ---------------------------------------------------------------


@dataclass
class OutlineParams:
    """Headings down to ``max_level`` (1..9) and the document's parts."""

    max_level: int = 9


def read_outline(session: DocumentSession, params: OutlineParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    paras = doc.main.paras
    headings: list[dict[str, Any]] = []
    bookmarks: list[dict[str, Any]] = []
    starts: dict[int, tuple[str, DocPos]] = {}
    sections: list[dict[str, Any]] = []
    for idx, p in enumerate(paras):
        level = heading_level(doc, p)
        if level is not None and level <= params.max_level and plain_text(p).strip():
            headings.append(
                {"level": level, "text": plain_text(p).strip(), "range": _whole(doc, p)}
            )
        cur = 0
        for it in p.runs:
            if isinstance(it, BookmarkStartItem) and it.name and not it.name.startswith("_"):
                starts[it.bookmark_id] = (it.name, DocPos(p.id, cur))
            elif it.t == "be" and getattr(it, "bookmark_id", None) in starts:
                name, start = starts.pop(it.bookmark_id)  # type: ignore[attr-defined]
                bookmarks.append({"name": name, "range": doc_range(doc, start, DocPos(p.id, cur))})
            cur += ilen(it)
        if p.sect is not None:
            inf = info(doc, p.id) or {}
            if not inf.get("parents"):
                sections.append(_section(p.sect, idx))
    for name, start in starts.values():
        bookmarks.append({"name": name, "range": doc_range(doc, start)})
    sections.append(_section(doc.sect, len(paras) - 1))
    tables = []
    for t_idx, table in enumerate(main_tables(doc)):
        before = _paragraph_before(doc, table)
        tables.append(
            {
                "table": t_idx,
                "rows": len(table.rows),
                "cols": len(table.grid) or max((len(r.cells) for r in table.rows), default=0),
                "after_paragraph": before,
            }
        )
    comments = [
        {
            "comment_id": str(cid),
            "author": getattr(c, "author", ""),
            "text": "\n".join(plain_text(p) for p in _story_paragraphs(c)),
        }
        for cid, c in doc.comments.items()
    ]
    return {
        "paragraphs": len(paras),
        "headings": headings,
        "sections": sections,
        "bookmarks": bookmarks,
        "tables": tables,
        "comments": comments,
        "tracking": is_tracking(doc),
        "revisions": len(list_revisions(doc)),
        "stories": _stories(doc),
    }


def _section(sect: Any, last_paragraph: int) -> dict[str, Any]:
    return {
        "ends_at_paragraph": last_paragraph,
        "start": sect.sect_type,
        "width": sect.pg_w,
        "height": sect.pg_h,
        "orientation": sect.orient,
        "margins": {"top": sect.mt, "bottom": sect.mb, "left": sect.ml, "right": sect.mr},
        "columns": getattr(sect.cols, "num", 1),
    }


def _paragraph_before(doc: Document, table: Table) -> int | None:
    """Index of the last main-story paragraph before ``table`` (None at the top)."""
    found: int | None = None
    for block in doc.main.blocks:
        if block is table:
            return found
        if isinstance(block, Paragraph):
            found = block._o
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    for b in cell.blocks:
                        if isinstance(b, Paragraph):
                            found = b._o
    return found


def _stories(doc: Document) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {"story_kind": "main", "story_id": None, "paragraphs": len(doc.main.paras)}
    ]
    for kind in ("hf", "fn", "en", "comments"):
        for key, story in getattr(doc, kind, {}).items():
            out.append(
                {
                    "story_kind": kind,
                    "story_id": str(key),
                    "paragraphs": len(_story_paragraphs(story)),
                }
            )
    return out


# -- quire.read.text ------------------------------------------------------------------


@dataclass
class ReadTextParams:
    """Text of ``range``, or of ``count`` paragraphs from ``paragraph``, or of table ``table``.

    ``story_kind``/``story_id`` pick the story for ``paragraph``/``count``
    (the main text by default).
    """

    range: TextRange | None = None
    paragraph: int = 0
    count: int = 200
    story_kind: str = "main"
    story_id: str | None = None
    table: int | None = None


def read_text(session: DocumentSession, params: ReadTextParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    if params.table is not None:
        return _read_table(doc, params.table)
    if params.range is not None:
        start, end = resolve_range(q, params.range)
        return _read_range(doc, start, end)
    if params.count < 1 or params.paragraph < 0:
        raise CommandError(ERROR_INVALID_PARAMS, "paragraph must be >= 0 and count >= 1")
    story = story_of(doc, params.story_kind, params.story_id)
    paras = _story_paragraphs(story)
    count = min(params.count, MAX_PARAGRAPHS)
    chunk = paras[params.paragraph : params.paragraph + count]
    out = []
    for k, p in enumerate(chunk):
        entry: dict[str, Any] = {"index": params.paragraph + k, "text": plain_text(p)}
        if p.p_pr.style:
            entry["style"] = p.p_pr.style
        level = heading_level(doc, p)
        if level is not None:
            entry["level"] = level
        if (info(doc, p.id) or {}).get("parents"):
            entry["in_table"] = True
        out.append(entry)
    return {
        "story_kind": params.story_kind,
        "story_id": params.story_id,
        "paragraphs": out,
        "total": len(paras),
        "more": params.paragraph + len(chunk) < len(paras),
    }


def _read_range(doc: Document, start: DocPos, end: DocPos) -> dict[str, Any]:
    pa, pb = paragraph_at(doc, start), paragraph_at(doc, end)
    if pa is pb:
        text, offsets = offset_text(pa)
        lines = [_slice(text, offsets, start.offset, end.offset)]
    else:
        inf = info(doc, pa.id) or {}
        story = inf.get("story")
        paras = _story_paragraphs(story) if story is not None else doc.main.paras
        i0, i1 = paras.index(pa), paras.index(pb)
        if i1 - i0 + 1 > MAX_PARAGRAPHS:
            raise CommandError(
                ERROR_INVALID_PARAMS, f"a range read covers at most {MAX_PARAGRAPHS} paragraphs"
            )
        lines = []
        for k, p in enumerate(paras[i0 : i1 + 1]):
            text, offsets = offset_text(p)
            lo = start.offset if k == 0 else 0
            hi = end.offset if p is pb else plen(p)
            lines.append(_slice(text, offsets, lo, hi))
    return {"range": doc_range(doc, start, end), "text": "\n".join(lines), "paragraphs": lines}


def _slice(text: str, offsets: list[int], lo: int, hi: int) -> str:
    return "".join(ch for ch, off in zip(text, offsets, strict=True) if lo <= off < hi)


def _read_table(doc: Document, index: int) -> dict[str, Any]:
    tables = main_tables(doc)
    if not 0 <= index < len(tables):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"table {index} does not exist; the document has {len(tables)} table(s)",
        )
    table = tables[index]
    cells = [
        [
            "\n".join(plain_text(b) for b in cell.blocks if isinstance(b, Paragraph))
            for cell in row.cells
        ]
        for row in table.rows
    ]
    return {"table": index, "rows": len(table.rows), "cells": cells}


# -- quire.read.find ------------------------------------------------------------------


@dataclass
class FindParams:
    """Find ``query`` (text, or a regular expression with ``regex``) in one story."""

    query: str
    regex: bool = False
    match_case: bool = False
    whole_word: bool = False
    story_kind: str = "main"
    story_id: str | None = None
    limit: int = 100


def read_find(session: DocumentSession, params: FindParams) -> dict[str, Any]:
    q = quire(session)
    if not params.query:
        raise CommandError(ERROR_INVALID_PARAMS, "query must not be empty")
    pattern = params.query if params.regex else re.escape(params.query)
    if params.whole_word:
        pattern = rf"\b(?:{pattern})\b"
    try:
        rx = re.compile(pattern, 0 if params.match_case else re.IGNORECASE)
    except re.error as err:
        raise CommandError(ERROR_INVALID_PARAMS, f"bad regular expression: {err}") from err
    doc = fresh(q.document)
    story = story_of(doc, params.story_kind, params.story_id)
    limit = max(1, min(params.limit, MAX_MATCHES))
    matches: list[dict[str, Any]] = []
    more = False
    for p in _story_paragraphs(story):
        text, offsets = offset_text(p)
        for m in rx.finditer(text):
            if m.end() == m.start():
                continue
            if len(matches) >= limit:
                more = True
                break
            start = DocPos(p.id, offsets[m.start()])
            end = DocPos(p.id, offsets[m.end() - 1] + 1)
            matches.append(
                {
                    "text": m.group(0),
                    "range": doc_range(doc, start, end),
                    "context": text[max(0, m.start() - 30) : m.end() + 30],
                }
            )
        if more:
            break
    return {"matches": matches, "count": len(matches), "more": more}


# -- quire.read.selection ----------------------------------------------------------------


def read_selection(session: DocumentSession, _params: Any) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    q.clamp_selection()
    start, end = q.selection.ordered_range(doc)
    result = _read_range(doc, start, end)
    p = paragraph_at(doc, q.pos)
    result.update(
        {
            "collapsed": start == end,
            "style": p.p_pr.style or None,
            "level": heading_level(doc, p),
            "format": _run_summary(run_props_at(p, q.pos.offset)),
        }
    )
    return result


def commands() -> list[CommandSpec]:
    def spec(name: str, label: str, run: Any, model: type | None, summary: str) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            read_only=True,
        )

    return [
        spec(
            "quire.read.outline",
            "大纲",
            read_outline,
            OutlineParams,
            "Headings, sections, bookmarks, tables, comments and stories, with ranges.",
        ),
        spec(
            "quire.read.text",
            "读取文本",
            read_text,
            ReadTextParams,
            "Read the text of a range, of paragraphs of a story, or of a table's cells.",
        ),
        spec(
            "quire.read.find",
            "查找",
            read_find,
            FindParams,
            "Find text or a regular expression; each match comes with its range.",
        ),
        spec(
            "quire.read.selection",
            "读取选区",
            read_selection,
            None,
            "The selection's range and text, and the formatting at the caret.",
        ),
    ]
