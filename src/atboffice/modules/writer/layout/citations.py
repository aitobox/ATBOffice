# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The paragraphs of a ``BIBLIOGRAPHY`` field and the text of the citations (#986)."""

from __future__ import annotations

import copy
from collections.abc import Collection
from typing import Any

from atboffice.modules.writer.layout.figures import fields_where, replace_entries
from atboffice.modules.writer.models.bibliography import citation_text, cited_tags, entry_parts
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    RunItem,
    Story,
    TextItem,
)
from atboffice.modules.writer.models.field import field_result_r_pr, parse_field_instruction
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties
from atboffice.modules.writer.models.styles import ensure_builtin_style

BIBLIOGRAPHY_CODE = "BIBLIOGRAPHY \\l 1033"


def bibliography_fields(doc: Document) -> list[tuple[list[Any], Paragraph, FieldBeginItem]]:
    return fields_where(
        doc, lambda item: parse_field_instruction(item.instr).type == "BIBLIOGRAPHY"
    )


def build_bibliography(doc: Document, begin: FieldBeginItem, empty_text: str) -> list[Paragraph]:
    """One paragraph for each source, sorted by author, with the field around them."""
    style = ensure_builtin_style(doc, "Bibliography")
    entries = [entry_parts(source) for source in doc.bibliography.sources]
    entries.sort(key=lambda parts: "".join(text for text, _italic in parts).casefold())
    out = []
    for parts in entries:
        runs: list[RunItem] = [TextItem(text, RunProperties(i=italic)) for text, italic in parts]
        out.append(Paragraph(runs=runs, p_pr=ParagraphProperties(style=style)))
    if not out:
        out = [Paragraph(runs=[TextItem(empty_text, RunProperties(b=True))])]
        out[0].p_pr.style = style
    out[0].runs[0:0] = [begin, FieldSeparateItem()]
    out[-1].runs.append(FieldEndItem())
    return out


def _stories(doc: Document) -> list[Story]:
    return [doc.main, *doc.hf.values(), *doc.fn.values(), *doc.en.values()]


def citations(doc: Document) -> list[tuple[Paragraph, FieldBeginItem]]:
    """Every ``CITATION`` field, notes included."""
    return [
        (p, item)
        for story in _stories(doc)
        for p in story.paras
        for item in p.runs
        if isinstance(item, FieldBeginItem) and cited_tags(item.instr)
    ]


def _show(p: Paragraph, begin: FieldBeginItem, text: str) -> None:
    """Replace the result of the citation ``begin`` starts."""
    start = next(i for i, item in enumerate(p.runs) if item is begin)
    sep = next((i for i in range(start, len(p.runs)) if p.runs[i].t == "fs"), None)
    end = next((i for i in range(start, len(p.runs)) if p.runs[i].t == "fe"), None)
    if sep is None or end is None or end < sep:
        return
    if "".join(getattr(item, "text", "") for item in p.runs[sep + 1 : end]) == text:
        return
    r_pr = copy.deepcopy(field_result_r_pr(p.runs, sep + 1, end, begin.r_pr))
    p.runs[sep + 1 : end] = [TextItem(text, r_pr)]


def refresh_citations(
    doc: Document, changed: Collection[str], empty_text: str, missing_text: str
) -> None:
    """Show the sources as they are now in every bibliography and the citations of ``changed``.

    The other citations keep their text, also one whose source is not in the file.
    """
    wanted = {tag.lower() for tag in changed}
    for p, begin in citations(doc):
        if not wanted.isdisjoint(tag.lower() for tag in cited_tags(begin.instr)):
            _show(p, begin, citation_text(doc.bibliography, begin.instr) or missing_text)
    for blocks, first, begin in bibliography_fields(doc):
        replace_entries(blocks, first, begin, build_bibliography(doc, begin, empty_text))
