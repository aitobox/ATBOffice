# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The text of citations and bibliographies (#986).

``CITATION`` fields name the sources of the document by tag and a ``BIBLIOGRAPHY`` field
lists them. Quire writes both in the APA way.
"""

from __future__ import annotations

import re

from atboffice.modules.writer.models.field import FieldInstruction, parse_field_instruction
from atboffice.modules.writer.models.sources import Bibliography, Source, people

_CJK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def citation_code(tag: str, pages: str = "") -> str:
    extra = f' \\p "{pages}"' if pages else ""
    return f"CITATION {tag}{extra} \\l 1033"


def cited_tags(instr: str) -> list[str]:
    """The tags a ``CITATION`` field names; ``\\m`` adds more to the first."""
    f = parse_field_instruction(instr)
    if f.type != "CITATION":
        return []
    return [*f.args[:1], *re.findall(r"\\m\s+([^\s\\]+)", instr)]


def _short_names(source: Source) -> str:
    last = [name for name, _first in people(source)]
    if not last:
        return source.title or source.tag  # a placeholder has only a tag
    if len(last) > 2:
        return f"{last[0]} et al."
    return " & ".join(last)


def citation_text(bibliography: Bibliography, instr: str) -> str | None:
    """What a ``CITATION`` field shows, or None when it names a source that is not there."""
    f: FieldInstruction = parse_field_instruction(instr)
    parts = []
    for tag in cited_tags(instr):
        source = bibliography.find(tag)
        if source is None:
            return None
        shown = [] if f.sw.get(r"\n") else [_short_names(source)]
        if not f.sw.get(r"\y"):
            shown.append(source.year or "n.d.")
        parts.append(", ".join(s for s in shown if s))
    if not parts:
        return None
    pages = f.sw.get(r"\p")
    if isinstance(pages, str) and pages:
        parts[0] += f", {'pp' if re.search(r'[-–,]', pages) else 'p'}. {pages}"
    return f"({'; '.join(parts)})"


def _initials(first: str) -> str:
    if _CJK.search(first):
        return first
    return " ".join(f"{word[0].upper()}." for word in re.split(r"[\s.\-]+", first) if word)


def _all_names(source: Source) -> str:
    names = [
        (last + first) if _CJK.search(last) else f"{last}, {_initials(first)}" if first else last
        for last, first in people(source)
    ]
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])}, & {names[-1]}"


def entry_parts(source: Source) -> list[tuple[str, bool]]:
    """One bibliography entry as ``(text, italic)`` pieces."""
    names = _all_names(source)
    title = source.title or ("" if names else source.tag)
    year = f" ({source.year or 'n.d.'}). "
    in_journal = source.kind == "JournalArticle"
    out: list[tuple[str, bool]] = []
    if names:
        out.append((names if names.endswith(".") else f"{names}.", False))
        out += [(year, False), (title, not in_journal), (". ", False)]
    else:  # the title takes the place of the author
        out += [(title, not in_journal), (".", False), (year, False)]
    if in_journal:
        out += [(source.container, True), ("." if source.container else "", False)]
    elif source.kind == "InternetSite":
        out.append((f"Retrieved from {source.container}" if source.container else "", False))
    else:
        place = ": ".join(p for p in (source.city, source.container) if p)
        out.append((f"{place}." if place else "", False))
    out = [(text, italic) for text, italic in out if text]
    out[-1] = (out[-1][0].rstrip(), out[-1][1])
    return out
