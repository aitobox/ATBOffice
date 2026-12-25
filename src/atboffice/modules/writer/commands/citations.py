# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.reference.*``: the sources of a document, citations and the bibliography (#986)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    fresh,
    paragraph_at,
    quire,
    resolve_range,
    story_blocks_of,
)
from atboffice.modules.writer.commands.insert import _insert_at_range, _tracked, field_items
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.layout.citations import (
    BIBLIOGRAPHY_CODE,
    bibliography_fields,
    build_bibliography,
    refresh_citations,
)
from atboffice.modules.writer.layout.figures import after_table
from atboffice.modules.writer.models.bibliography import citation_code, citation_text
from atboffice.modules.writer.models.document import FieldBeginItem, info, reindex
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.sources import SOURCE_KINDS, Bibliography, Source, new_tag


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


@dataclass
class SourceParams:
    """One source. ``author`` is "Last, First", with ";" between people.

    ``kind`` is Book, JournalArticle, Report, ConferenceProceedings, InternetSite or Misc.
    ``container`` is the publisher, journal, conference or web address. Without ``tag``
    the source gets a new one. ``old_tag`` names the source this one replaces when its tag
    changes.
    """

    title: str
    tag: str = ""
    kind: str = "Book"
    author: str = ""
    year: str = ""
    city: str = ""
    container: str = ""
    old_tag: str = ""


@dataclass
class SetSourcesParams:
    """The whole list of sources; one that is left out is removed from the document."""

    sources: list[SourceParams] = field(default_factory=list)


def _empty_text() -> str:
    return safe_tr("当前文档中没有源。")


def _missing_text() -> str:
    return safe_tr("指定的源无效。")


def _plain(p: SourceParams) -> Source:
    return Source(**{k: v for k, v in vars(p).items() if k != "old_tag"})


def _checked(params: SetSourcesParams, now: Bibliography) -> list[Source]:
    known = {s.tag for s in now.sources}
    taken = {p.tag.strip() for p in params.sources if p.tag.strip()}
    out: list[Source] = []
    unused = list(now.sources)
    for p in params.sources:
        # What the file has stays as it is, also a placeholder without a title.
        same = next((s for s in unused if s == _plain(p)), None)
        if same is not None:
            unused.remove(same)
            out.append(same)
            continue
        if not p.title.strip():
            raise _invalid(safe_tr("请输入源的标题"))
        old = now.find(p.old_tag or p.tag) if p.old_tag or p.tag else None
        if p.kind not in SOURCE_KINDS and (old is None or old.kind != p.kind):
            raise _invalid(f"kind must be one of {list(SOURCE_KINDS)}", kind=p.kind)
        tag = p.tag.strip()
        # A file may hold any tag; a new one has to work in a field code.
        if tag and tag not in known and not re.fullmatch(r"[\w.\-]+", tag):
            raise _invalid(safe_tr("标记名称只能包含字母、数字、点、连字符和下划线"), tag=tag)
        source = Source(
            tag=tag,
            kind=p.kind,
            author=p.author.strip(),
            title=p.title.strip(),
            year=p.year.strip(),
            city=p.city.strip(),
            container=p.container.strip(),
            xml=old.xml if old is not None else "",
        )
        if not tag:
            tag = new_tag(source, taken)
            taken.add(tag)
            source = Source(**{**vars(source), "tag": tag})
        if any(s.tag.lower() == tag.lower() for s in out):
            raise _invalid(safe_tr("已有标记为“{0}”的源", tag), tag=tag)
        out.append(source)
    return out


def set_sources(session: DocumentSession, params: SetSourcesParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    sources = _checked(params, doc.bibliography)
    # Another style's citations keep the text they have; Word writes them again.
    refresh = doc.bibliography.is_ours
    before = doc.bibliography.sources
    changed = {s.tag for s in (*sources, *before) if s not in sources or s not in before}

    def mutate() -> None:
        doc.bibliography = Bibliography(sources, doc.bibliography.style)
        if refresh:
            caret = q.pos
            refresh_citations(doc, changed, _empty_text(), _missing_text())
            reindex(doc)
            if not info(doc, caret.para_id):
                q.set_selection(DocPos(bibliography_fields(doc)[0][1].id, 0))

    if sources != doc.bibliography.sources:
        q.edit(mutate, "管理源")
    return {"tags": [s.tag for s in sources], "refreshed": refresh}


@dataclass
class ListSourcesParams:
    """No parameters."""


def list_sources(session: DocumentSession, params: ListSourcesParams) -> dict[str, Any]:
    found = quire(session).document.bibliography
    return {
        "style": found.style,
        "sources": [{k: v for k, v in vars(s).items() if k != "xml"} for s in found.sources],
    }


@dataclass
class CitationParams:
    """Cite the source with ``tag`` at the range; ``pages`` such as "12-14" is optional."""

    tag: str
    pages: str = ""
    range: TextRange | None = None


def insert_citation(session: DocumentSession, params: CitationParams) -> dict[str, Any]:
    q = quire(session)
    found = q.document.bibliography
    source = found.find(params.tag)
    if source is None:
        raise _invalid(_missing_text(), tags=[s.tag for s in found.sources])
    pages = params.pages.strip()
    if re.search(r'["\\]', pages):
        raise _invalid("pages must not hold quotes or backslashes")
    code = citation_code(source.tag, pages)
    text = citation_text(found, code) or _missing_text()
    done = _insert_at_range(
        q,
        params.range,
        lambda r_pr, doc: field_items(code, text, _tracked(doc, r_pr)),
        "插入引文",
    )
    return {**done, "code": code, "text": text}


@dataclass
class BibliographyParams:
    """Insert the list of sources after the paragraph the range starts in."""

    range: TextRange | None = None


def insert_bibliography(session: DocumentSession, params: BibliographyParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    start, _end = resolve_range(q, params.range)
    if (info(doc, start.para_id) or {}).get("story") is not doc.main:
        raise _invalid(safe_tr("书目只能插入到文档正文中"))

    def mutate() -> dict[str, Any]:
        para = paragraph_at(doc, start)
        blocks = story_blocks_of(doc, para)
        begin = FieldBeginItem(field_type="BIBLIOGRAPHY", instr=f" {BIBLIOGRAPHY_CODE} ")
        at = after_table(blocks, para)
        new = build_bibliography(doc, begin, _empty_text())
        blocks[at:at] = new
        reindex(doc)
        first = DocPos(new[0].id, 0)
        q.set_selection(first)
        return doc_range(doc, first)

    where = q.edit(mutate, "插入书目")
    return {"range": where, "sources": len(doc.bibliography.sources)}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str, bool], ...] = (
        (
            "list_sources",
            "管理源",
            list_sources,
            ListSourcesParams,
            "List the sources the document can cite.",
            False,
        ),
        (
            "set_sources",
            "管理源",
            set_sources,
            SetSourcesParams,
            "Replace the list of sources and update the citations and the bibliography.",
            True,
        ),
        (
            "insert_citation",
            "插入引文",
            insert_citation,
            CitationParams,
            "Cite one of the document's sources.",
            True,
        ),
        (
            "insert_bibliography",
            "插入书目",
            insert_bibliography,
            BibliographyParams,
            "Insert a list of the document's sources.",
            True,
        ),
    )
    return [
        CommandSpec(
            name=f"quire.reference.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            **({"scope": "blocks"} if edits else {"read_only": True}),
        )
        for name, label, run, model, summary, edits in rows
    ]
