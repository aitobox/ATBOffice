# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The sources a document cites: what Manage Sources edits (#986)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

#: Kinds of source the Manage Sources dialog offers -> the element of ``container``.
SOURCE_KINDS: dict[str, str] = {
    "Book": "Publisher",
    "JournalArticle": "JournalName",
    "Report": "Publisher",
    "ConferenceProceedings": "ConferenceName",
    "InternetSite": "URL",
    "Misc": "Publisher",
}
#: The style Quire writes. Word's own name of it varies ("APA", "APA Sixth Edition").
STYLE_NAME = "APA"
STYLE_FILE = "\\APA.XSL"


@dataclass(frozen=True)
class Source:
    """One source. ``author`` holds names as "Last, First", with ";" between people."""

    tag: str
    kind: str = "Book"
    author: str = ""
    title: str = ""
    year: str = ""
    city: str = ""
    container: str = ""  # the publisher, journal, conference or web address
    xml: str = field(default="", repr=False, compare=False)  # as read, with all its details


@dataclass
class Bibliography:
    """The sources of a document and the style their part names."""

    sources: list[Source] = field(default_factory=list)
    style: str = STYLE_NAME

    def find(self, tag: str) -> Source | None:
        return next((s for s in self.sources if s.tag.lower() == tag.lower()), None)

    @property
    def is_ours(self) -> bool:
        """False when the document uses a style Quire cannot write, such as IEEE."""
        return not self.style or "apa" in self.style.lower()


def people(source: Source) -> list[tuple[str, str]]:
    """``(last name, first names)`` of the authors; a name without a comma is all last."""
    out = []
    for name in re.split(r"[;；]", source.author):
        last, _comma, first = name.partition(",")
        if last.strip():
            out.append((last.strip(), first.strip()))
    return out


def new_tag(source: Source, taken: Iterable[str]) -> str:
    """A tag as Word makes them: three letters of the author and two digits of the year."""
    names = people(source)
    word = re.sub(r"\W", "", (names[0][0] if names else source.title) or "Src")
    base = (word[:3].capitalize() or "Src") + source.year.strip()[-2:]
    used = {tag.lower() for tag in taken}
    tag, n = base, 1
    while tag.lower() in used:
        tag, n = f"{base}{n}", n + 1
    return tag
