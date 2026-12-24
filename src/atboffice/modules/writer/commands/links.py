# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.hyperlink.*``: change or remove the hyperlinks of existing text."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    paragraph_at,
    paragraphs_in,
    quire,
    resolve_range,
)
from atboffice.modules.writer.commands.insert import LinkKind, hyperlink_props, split_runs_at
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, ilen, plen
from atboffice.modules.writer.models.position import DocPos

#: The look ``hyperlink_props`` gives a link, taken off again with it.
_LINK_COLOR, _LINK_UNDERLINE = "0563C1", "single"


@dataclass(frozen=True)
class LinkSpan:
    """The hyperlink around a position: its ends, target and text."""

    start: DocPos
    end: DocPos
    link: dict[str, Any]
    text: str


def _link_of(item: Any) -> dict[str, Any] | None:
    return getattr(getattr(item, "r_pr", None), "link", None)


def _spans(p: Paragraph) -> Iterator[LinkSpan]:
    """The hyperlinks of ``p``: neighbouring runs with the same link are one."""
    pos = begin = 0
    link: dict[str, Any] | None = None
    text = ""
    for item in p.runs:
        size = ilen(item)
        if not size:
            continue
        now = _link_of(item)
        if now != link:
            if link:
                yield LinkSpan(DocPos(p.id, begin), DocPos(p.id, pos), link, text)
            begin, link, text = pos, now, ""
        text += getattr(item, "text", "") if isinstance(item, TextItem) else ""
        pos += size
    if link:
        yield LinkSpan(DocPos(p.id, begin), DocPos(p.id, pos), link, text)


def link_at(doc: Document, pos: DocPos) -> LinkSpan | None:
    """The hyperlink ``pos`` is in (right before it counts, right after does not), or None."""
    spans = _spans(paragraph_at(doc, pos))
    return next((s for s in spans if s.start.offset <= pos.offset < s.end.offset), None)


def _resolve(q: QuireSession, rng: TextRange | None) -> tuple[DocPos, DocPos]:
    """The text to change: ``rng``, or the whole link when it is a caret in one."""
    start, end = resolve_range(q, rng)
    if start == end:
        found = link_at(q.document, start)
        if found is None:
            raise CommandError(ERROR_INVALID_PARAMS, "There is no hyperlink at the range")
        return found.start, found.end
    return start, end


def _items_in(doc: Document, start: DocPos, end: DocPos) -> Iterator[tuple[Paragraph, list[Any]]]:
    """The run items from ``start`` to ``end``, split off at the edges, by paragraph."""
    paras = paragraphs_in(doc, start, end)
    for p in paras:
        first = start.offset if p is paras[0] else 0
        last = end.offset if p is paras[-1] else plen(p)
        split_runs_at(p, last)
        split_runs_at(p, first)
        pos, items = 0, []
        for item in p.runs:
            size = ilen(item)
            if size and first <= pos and pos + size <= last:
                items.append(item)
            pos += size
        yield p, items


def _drop_link_field(p: Paragraph, items: list[Any]) -> None:
    """Remove the HYPERLINK field around ``items``; its result text stays."""
    linked = [k for k, it in enumerate(p.runs) if any(it is i for i in items)]
    if not linked:
        return
    begin = next((k for k in range(linked[0], -1, -1) if p.runs[k].t == "fb"), None)
    end = next((k for k in range(linked[-1], len(p.runs)) if p.runs[k].t == "fe"), None)
    if begin is None or end is None:
        return
    if "HYPERLINK" not in str(getattr(p.runs[begin], "instr", "")).upper():
        return
    p.runs[begin : end + 1] = [
        it for it in p.runs[begin : end + 1] if it.t not in ("fb", "fs", "fe")
    ]


@dataclass
class SetHyperlinkParams:
    """Link existing text to a URL, address or bookmark, keeping its formatting.

    ``range`` is the text; a caret inside a hyperlink means that whole link. ``text``
    replaces it when given.
    """

    target: str
    text: str | None = None
    kind: LinkKind = "url"
    tooltip: str = ""
    range: TextRange | None = None


def set_hyperlink(session: DocumentSession, params: SetHyperlinkParams) -> dict[str, Any]:
    q = quire(session)
    doc, target = q.document, params.target.strip()
    if not target:
        raise CommandError(ERROR_INVALID_PARAMS, "target must not be empty")
    start, end = _resolve(q, params.range)
    if params.text is not None and start.para_id != end.para_id:
        raise CommandError(ERROR_INVALID_PARAMS, "text needs a range inside one paragraph")

    def mutate() -> DocPos:
        after = end
        for p, items in _items_in(doc, start, end):
            _drop_link_field(p, items)
            if params.text and items:
                first = next((it for it in items if isinstance(it, TextItem)), None)
                if first is None:
                    first = TextItem("", items[0].r_pr)
                    p.runs.insert(p.runs.index(items[0]), first)
                if "".join(getattr(it, "text", "") for it in items) != params.text:
                    first.text = params.text
                    p.runs[:] = [
                        it for it in p.runs if it is first or all(it is not i for i in items)
                    ]
                    items = [first]
                    after = DocPos(p.id, start.offset + len(params.text))
            for item in items:
                if hasattr(item, "r_pr"):
                    item.r_pr = hyperlink_props(item.r_pr, target, params.kind, params.tooltip)
        q.set_selection(after)
        return after

    after = q.edit(mutate, "编辑超链接")
    return {"range": doc_range(doc, start, after if isinstance(after, DocPos) else end)}


@dataclass
class RemoveHyperlinkParams:
    """Remove the hyperlinks of ``range``; the text stays. A caret means the link it is in."""

    range: TextRange | None = None


def remove_hyperlink(session: DocumentSession, params: RemoveHyperlinkParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    start, end = _resolve(q, params.range)

    def mutate() -> int:
        count = 0
        for p, items in _items_in(doc, start, end):
            linked = [it for it in items if _link_of(it)]
            _drop_link_field(p, linked)
            for item in linked:
                item.r_pr.link = None
                if str(item.r_pr.color).lstrip("#").upper() == _LINK_COLOR:
                    item.r_pr.color = "auto"
                if item.r_pr.u == _LINK_UNDERLINE:
                    item.r_pr.u = "none"
                if item.r_pr.style == "Hyperlink":
                    item.r_pr.style = None
                count += 1
        return count

    q.edit(mutate, "删除超链接")
    return {"range": doc_range(doc, start, end)}


def commands() -> list[CommandSpec]:
    def spec(name: str, label: str, run: Any, model: type, summary: str) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )

    return [
        spec(
            "quire.hyperlink.set",
            "编辑超链接",
            set_hyperlink,
            SetHyperlinkParams,
            "Link existing text to a target, or change the hyperlink it has.",
        ),
        spec(
            "quire.hyperlink.remove",
            "删除超链接",
            remove_hyperlink,
            RemoveHyperlinkParams,
            "Remove hyperlinks from text; the text stays.",
        ),
    ]
