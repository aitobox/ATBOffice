# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.insert.*``: text, paragraphs, breaks, fields, bookmarks and links (#699).

Each command acts at a :class:`~._common.TextRange` (the selection when left
out). Inserting over a non-empty range replaces it, as typing over a selection
does. With Track Changes on, inserted text is marked as an insertion and
replaced text as a deletion. The caret ends after what was inserted.

The model-level functions here (``insert_items_at``, ``add_bookmark_range``
and friends) are what ``views.doc_actions`` calls for the same menu items.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    paragraph_at,
    quire,
    resolve_range,
    run_props_at,
    story_blocks_of,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import (
    BookmarkEndItem,
    BookmarkStartItem,
    BreakItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    TabItem,
    TextItem,
    ilen,
    reindex,
)
from atboffice.modules.writer.models.editing import (
    delete_span,
    is_tracking,
    revision_stamp,
    split_paragraph,
    track_delete_span,
)
from atboffice.modules.writer.models.merge_rules import rule_kind
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RunProperties

#: Longest text one insert accepts, so a runaway agent cannot stall the window.
MAX_TEXT = 1_000_000


# -- model-level helpers --------------------------------------------------------


def split_runs_at(p: Paragraph, offset: int) -> int:
    """Split ``p``'s runs so a run boundary falls at ``offset``; return its run index."""
    cur = 0
    for i, it in enumerate(p.runs):
        n = ilen(it)
        if offset == cur:
            return i
        if isinstance(it, TextItem) and cur < offset < cur + n:
            local = offset - cur
            tail = TextItem(it.text[local:], copy.deepcopy(it.r_pr))
            it.text = it.text[:local]
            p.runs.insert(i + 1, tail)
            return i + 1
        cur += n
    return len(p.runs)


def clear_range(doc: Document, start: DocPos, end: DocPos, *, author: str | None = None) -> DocPos:
    """Remove ``start``..``end`` (a tracked deletion with Track Changes on); return ``start``."""
    if start != end:
        if is_tracking(doc):
            track_delete_span(doc, start, end, revision_stamp(author))
        else:
            delete_span(doc, start, end)
            reindex(doc)
    return start


def insert_items_at(doc: Document, pos: DocPos, items: list[Any]) -> DocPos:
    """Insert inline run items at ``pos``; returns the position after them."""
    p = paragraph_at(doc, pos)
    idx = split_runs_at(p, pos.offset)
    while idx < len(p.runs) and (
        p.runs[idx].t == "fe" or rule_kind(getattr(p.runs[idx], "instr", ""))
    ):
        # Behind a field that ends here, not in its result, and behind the rules of a mail
        # merge that show nothing: they work in the order they stand in.
        if p.runs[idx].t == "fe":
            idx += 1
            continue
        end = next((i for i in range(idx, len(p.runs)) if p.runs[i].t == "fe"), None)
        if end is None or any(ilen(it) for it in p.runs[idx:end]):
            break
        idx = end + 1
    for k, item in enumerate(items):
        p.runs.insert(idx + k, item)
    return DocPos(p.id, pos.offset + sum(ilen(it) for it in items))


def text_items(text: str, r_pr: RunProperties) -> list[Any]:
    """``text`` as run items, a tab or line break where the text has one."""
    items: list[Any] = []
    for piece in re.split(r"(\t|\n)", text):
        if not piece:
            continue
        if piece == "\n":
            items.append(BreakItem("line", r_pr=copy.deepcopy(r_pr)))
        elif piece == "\t":
            items.append(TabItem(r_pr=copy.deepcopy(r_pr)))
        else:
            items.append(TextItem(piece, copy.deepcopy(r_pr)))
    return items


def add_paragraphs_after(
    doc: Document, para: Paragraph, texts: list[str], style: str | None = None
) -> Paragraph:
    """Insert paragraphs after ``para`` with its formatting; returns the last one."""
    blocks = story_blocks_of(doc, para)
    idx = next((i for i, b in enumerate(blocks) if b is para), len(blocks) - 1) + 1
    last = para
    for k, text in enumerate(texts):
        np = Paragraph(p_pr=copy.deepcopy(para.p_pr), r_pr=copy.deepcopy(para.r_pr))
        np.p_pr.num = None
        if style:
            np.p_pr.style = style
        if text:
            np.runs.append(TextItem(text, copy.deepcopy(para.r_pr)))
        blocks.insert(idx + k, np)
        last = np
    reindex(doc)
    return last


def new_bookmark_id(doc: Document) -> int:
    ids = [
        getattr(it, "bookmark_id", 0)
        for p in doc.all_paras()
        for it in p.runs
        if getattr(it, "t", "") == "bs"
    ]
    return (max(ids) + 1) if ids else 1


def bookmark_names(doc: Document) -> list[str]:
    return [
        it.name
        for p in doc.all_paras()
        for it in p.runs
        if isinstance(it, BookmarkStartItem) and it.name
    ]


def clean_bookmark_name(name: str) -> str:
    return re.sub(r"\s+", "_", name.strip())


def add_bookmark_range(doc: Document, start: DocPos, end: DocPos, name: str) -> bool:
    """Wrap ``start``..``end`` (or mark ``start``) with bookmark ``name``.

    Returns False when the name is empty or already used.
    """
    name = clean_bookmark_name(name)
    if not name or name in bookmark_names(doc):
        return False
    bid = new_bookmark_id(doc)
    p_start = paragraph_at(doc, start)
    p_end = paragraph_at(doc, end)
    p_end.runs.insert(split_runs_at(p_end, end.offset), BookmarkEndItem(bookmark_id=bid))
    p_start.runs.insert(
        split_runs_at(p_start, start.offset), BookmarkStartItem(name=name, bookmark_id=bid)
    )
    return True


def remove_bookmark(doc: Document, name: str) -> bool:
    """Remove bookmark ``name`` (its text stays). False when there is none."""
    bid = None
    for p in doc.all_paras():
        for it in list(p.runs):
            if isinstance(it, BookmarkStartItem) and it.name == name:
                bid = it.bookmark_id
                p.runs.remove(it)
    if bid is None:
        return False
    for p in doc.all_paras():
        p.runs[:] = [
            it
            for it in p.runs
            if not (getattr(it, "t", "") == "be" and getattr(it, "bookmark_id", None) == bid)
        ]
    return True


def field_items(code: str, result: str, r_pr: RunProperties, field_type: str = "") -> list[Any]:
    """A complex field (begin / code / separate / cached result / end)."""
    name = field_type or (code.strip().split() or [""])[0].upper()
    return [
        FieldBeginItem(field_type=name, instr=f" {code.strip()} ", r_pr=copy.deepcopy(r_pr)),
        FieldSeparateItem(r_pr=copy.deepcopy(r_pr)),
        TextItem(result, copy.deepcopy(r_pr)),
        FieldEndItem(r_pr=copy.deepcopy(r_pr)),
    ]


def hyperlink_props(base: RunProperties, target: str, kind: str = "", tooltip: str = "") -> Any:
    """``base`` made into a hyperlink run's formatting; returns (props, target used)."""
    link: dict[str, Any] = {"tooltip": tooltip}
    if kind == "bookmark" or target.startswith("#"):
        link["anchor"] = target.lstrip("#")
    else:
        if kind == "email" and not target.lower().startswith("mailto:"):
            target = f"mailto:{target}"
        link["url"] = target
    r_pr = copy.deepcopy(base)
    r_pr.link = link
    r_pr.color = "#0563C1"
    r_pr.u = "single"
    return r_pr


# -- commands ----------------------------------------------------------------------


def _insert_at_range(
    q: QuireSession, rng: TextRange | None, make_items: Any, label: str
) -> dict[str, Any]:
    start, end = resolve_range(q, rng)
    doc = q.document

    def mutate() -> DocPos:
        pos = clear_range(doc, start, end)
        p = paragraph_at(doc, pos)
        items = make_items(run_props_at(p, pos.offset), doc)
        after = insert_items_at(doc, pos, items)
        q.set_selection(after)
        return after

    after = q.edit(mutate, label)
    return {"range": doc_range(doc, start, after if isinstance(after, DocPos) else start)}


def _tracked(doc: Document, r_pr: RunProperties) -> RunProperties:
    r_pr = copy.deepcopy(r_pr)
    if is_tracking(doc):
        r_pr.del_rev = None
        r_pr.ins = revision_stamp()
    return r_pr


@dataclass
class InsertTextParams:
    """Insert ``text`` (tabs and line breaks kept) at the range, replacing it."""

    text: str
    range: TextRange | None = None


def insert_text(session: DocumentSession, params: InsertTextParams) -> dict[str, Any]:
    q = quire(session)
    if len(params.text) > MAX_TEXT:
        raise CommandError(ERROR_INVALID_PARAMS, f"text is longer than {MAX_TEXT} characters")
    if not params.text:
        raise CommandError(ERROR_INVALID_PARAMS, "text must not be empty")
    return _insert_at_range(
        q, params.range, lambda r_pr, doc: text_items(params.text, _tracked(doc, r_pr)), "插入文本"
    )


@dataclass
class InsertParagraphsParams:
    """Add paragraphs after the paragraph the range ends in."""

    texts: list[str] = field(default_factory=lambda: [""])
    style: str | None = None
    range: TextRange | None = None


def insert_paragraphs(session: DocumentSession, params: InsertParagraphsParams) -> dict[str, Any]:
    q = quire(session)
    if not params.texts:
        raise CommandError(ERROR_INVALID_PARAMS, "texts must name at least one paragraph")
    if sum(len(t) for t in params.texts) > MAX_TEXT:
        raise CommandError(ERROR_INVALID_PARAMS, f"texts are longer than {MAX_TEXT} characters")
    _start, end = resolve_range(q, params.range)
    doc = q.document

    def mutate() -> tuple[DocPos, DocPos]:
        para = paragraph_at(doc, end)
        last = add_paragraphs_after(doc, para, params.texts, params.style)
        blocks = story_blocks_of(doc, last)
        first_index = next(i for i, b in enumerate(blocks) if b is last) - len(params.texts) + 1
        first = blocks[first_index]
        after = DocPos(last.id, sum(ilen(it) for it in last.runs))
        q.set_selection(after)
        return DocPos(first.id, 0), after

    first, after = q.edit(mutate, "插入段落")
    return {"range": doc_range(doc, first, after), "paragraphs": len(params.texts)}


BreakKind = Literal["page", "column", "line", "section"]
SectionStart = Literal["nextPage", "continuous", "oddPage", "evenPage"]


@dataclass
class InsertBreakParams:
    """A page, column or line break, or a section break that starts ``section_start``."""

    kind: BreakKind = "page"
    section_start: SectionStart = "nextPage"
    range: TextRange | None = None


def insert_break(session: DocumentSession, params: InsertBreakParams) -> dict[str, Any]:
    q = quire(session)
    if params.kind != "section":
        value = {"line": "line", "page": "page", "column": "column"}[params.kind]
        return _insert_at_range(q, params.range, lambda r_pr, doc: [BreakItem(value)], "插入分隔符")
    start, end = resolve_range(q, params.range)
    doc = q.document

    def mutate() -> DocPos:
        pos = clear_range(doc, start, end)
        p = paragraph_at(doc, pos)
        tail = split_paragraph(p, pos.offset)
        blocks = story_blocks_of(doc, p)
        idx = next((i for i, b in enumerate(blocks) if b is p), len(blocks) - 1) + 1
        blocks.insert(idx, tail)
        sect = copy.deepcopy(doc.sect)
        sect.sect_type = params.section_start
        p.sect = sect
        reindex(doc)
        after = DocPos(tail.id, 0)
        q.set_selection(after)
        return after

    after = q.edit(mutate, "插入分隔符")
    return {"range": doc_range(doc, after)}


@dataclass
class InsertFieldParams:
    """A field such as ``PAGE`` or ``DATE \\@ "yyyy-MM-dd"`` showing ``result`` until updated."""

    code: str
    result: str = ""
    range: TextRange | None = None


def insert_field(session: DocumentSession, params: InsertFieldParams) -> dict[str, Any]:
    q = quire(session)
    code = params.code.strip()
    if not code:
        raise CommandError(ERROR_INVALID_PARAMS, "code must not be empty")
    return _insert_at_range(
        q,
        params.range,
        lambda r_pr, doc: field_items(code, params.result, _tracked(doc, r_pr)),
        "插入域",
    )


@dataclass
class BookmarkParams:
    """Add bookmark ``name`` around the range (or at the caret)."""

    name: str
    range: TextRange | None = None


def add_bookmark(session: DocumentSession, params: BookmarkParams) -> dict[str, Any]:
    q = quire(session)
    name = clean_bookmark_name(params.name)
    doc = q.document
    if not name:
        raise CommandError(ERROR_INVALID_PARAMS, "name must not be empty")
    if name in bookmark_names(doc):
        raise CommandError(
            ERROR_INVALID_PARAMS, f"A bookmark named {name!r} already exists", detail={"name": name}
        )
    start, end = resolve_range(q, params.range)
    q.edit(lambda: add_bookmark_range(doc, start, end, name), "书签")
    return {"name": name, "range": doc_range(doc, start, end)}


@dataclass
class DeleteBookmarkParams:
    name: str


def delete_bookmark(session: DocumentSession, params: DeleteBookmarkParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    if params.name not in bookmark_names(doc):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No bookmark named {params.name!r}",
            detail={"name": params.name, "bookmarks": bookmark_names(doc)},
        )
    q.edit(lambda: remove_bookmark(doc, params.name), "删除书签")
    return {"name": params.name}


LinkKind = Literal["url", "email", "bookmark"]


@dataclass
class HyperlinkParams:
    """Insert ``text`` (``target`` when empty) linking to a URL, address or bookmark."""

    target: str
    text: str = ""
    kind: LinkKind = "url"
    tooltip: str = ""
    range: TextRange | None = None


def insert_hyperlink(session: DocumentSession, params: HyperlinkParams) -> dict[str, Any]:
    q = quire(session)
    target = params.target.strip()
    if not target:
        raise CommandError(ERROR_INVALID_PARAMS, "target must not be empty")
    text = params.text.strip() or target

    def make(r_pr: RunProperties, doc: Document) -> list[Any]:
        link = hyperlink_props(_tracked(doc, r_pr), target, params.kind, params.tooltip)
        return [TextItem(text, link)]

    return _insert_at_range(q, params.range, make, "插入超链接")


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
            "quire.insert.text",
            "插入文本",
            insert_text,
            InsertTextParams,
            "Insert text at a range, replacing what the range covers.",
        ),
        spec(
            "quire.insert.paragraphs",
            "插入段落",
            insert_paragraphs,
            InsertParagraphsParams,
            "Add paragraphs (optionally with a style) after the paragraph a range ends in.",
        ),
        spec(
            "quire.insert.break",
            "插入分隔符",
            insert_break,
            InsertBreakParams,
            "Insert a page, column, line or section break at a range.",
        ),
        spec(
            "quire.insert.field",
            "插入域",
            insert_field,
            InsertFieldParams,
            "Insert a field (PAGE, DATE, REF ...) with its shown result.",
        ),
        spec(
            "quire.insert.bookmark",
            "书签",
            add_bookmark,
            BookmarkParams,
            "Add a named bookmark around a range.",
        ),
        spec(
            "quire.insert.delete_bookmark",
            "删除书签",
            delete_bookmark,
            DeleteBookmarkParams,
            "Remove a bookmark by name; its text stays.",
        ),
        spec(
            "quire.insert.hyperlink",
            "插入超链接",
            insert_hyperlink,
            HyperlinkParams,
            "Insert a link to a web address, e-mail address or bookmark.",
        ),
    ]
