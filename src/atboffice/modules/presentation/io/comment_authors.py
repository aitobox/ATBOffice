# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ppt/commentAuthors.xml``, the list of who wrote the legacy comments of a deck (#1389).

Its ids are ``xsd:unsignedInt``. Newer decks also list authors in ``ppt/authors.xml``, by GUID;
PowerPoint refuses a deck with such an id in the legacy list.
"""

from __future__ import annotations

from atboffice.modules.presentation.io.pptx_common import _get_attr, _local_tag, safe_int
from atboffice.modules.presentation.io.xml_utils import NS_P, XML_DECL
from atboffice.modules.presentation.models.comment import Comment, CommentAuthor
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Slide
from atboffice.vfs import etree as ET

_MAX_ID = 2**32 - 1


def _is_legacy_id(author_id: str) -> bool:
    return author_id.isascii() and author_id.isdigit() and int(author_id) <= _MAX_ID


def read_author(elem: ET.Element) -> CommentAuthor:
    """The author of a ``p:cmAuthor`` or ``p188:author``."""
    return CommentAuthor(
        id=_get_attr(elem, "id", "") or "",
        name=_get_attr(elem, "name", "") or "Author",
        initials=_get_attr(elem, "initials", "") or "",
        last_idx=safe_int(_get_attr(elem, "lastIdx", "0"), 0),
        color_idx=safe_int(_get_attr(elem, "clrIdx", "0"), 0),
        user_id=_get_attr(elem, "userId", "") or "",
        provider_id=_get_attr(elem, "providerId", "") or "",
    )


class LegacyAuthors:
    """Numbers the authors of ``pres`` for its legacy comments, and writes the list of them."""

    def __init__(self, pres: Presentation) -> None:
        self._pres = pres
        self._ids: dict[str, str] = {}
        self._last_idx: dict[str, int] = {}
        # Every author first, so that none gets a number that is given away below.
        for _slide, comment in pres.all_comments():
            self._author(comment)

    def _author(self, comment: Comment) -> CommentAuthor:
        return self._pres.find_author(comment.author_id) or self._pres.get_or_create_author(
            name=f"Author {comment.author_id}"
        )

    def needs_rewrite(self, slide: Slide) -> bool:
        """True for legacy comments whose author ids, written by older versions, are not numbers."""
        return any(not c.is_modern and not _is_legacy_id(c.author_id) for c in slide.comments)

    def id_for(self, comment: Comment) -> str:
        """The id to write for the author of ``comment``, who is then in the list."""
        author = self._author(comment)
        self._last_idx[author.id] = max(self._last_idx.get(author.id, author.last_idx), comment.idx)
        return self._legacy_id(author.id)

    def _legacy_id(self, author_id: str) -> str:
        if _is_legacy_id(author_id):
            return author_id
        if author_id not in self._ids:
            taken = {a.id for a in self._pres.comment_authors} | set(self._ids.values())
            highest = max((int(i) for i in taken if _is_legacy_id(i)), default=-1)
            self._ids[author_id] = str(highest + 1)
        return self._ids[author_id]

    def part(self, source: bytes | None) -> bytes | None:
        """The list, or None where ``source``, the one in the file, says it all already.

        Authors known from ``ppt/authors.xml`` only are left out unless they wrote a comment
        that went through :meth:`id_for`.
        """
        authors = {
            self._legacy_id(author.id): author
            for author in self._pres.comment_authors
            if _is_legacy_id(author.id) or author.id in self._ids
        }
        root = ET.fromstring(source) if source else ET.Element(f"{{{NS_P}}}cmAuthorLst")
        changed = False
        for elem in [el for el in root if _local_tag(el.tag) == "cmAuthor"]:
            written = read_author(elem)
            author = authors.pop(written.id, None)
            if author is None:
                root.remove(elem)
                changed = True
            else:
                changed |= self._update(elem, written, author)
        for legacy_id, author in authors.items():
            elem = ET.SubElement(root, f"{{{NS_P}}}cmAuthor")
            elem.attrib["id"] = legacy_id
            elem.attrib["name"] = author.name
            elem.attrib["initials"] = author.initials or author.name[:2].upper()
            elem.attrib["lastIdx"] = str(self._last_idx.get(author.id, author.last_idx))
            elem.attrib["clrIdx"] = str(author.color_idx)
            changed = True
        if not changed:
            return None
        return f"{XML_DECL}{ET.tostring(root, encoding='unicode')}".encode()

    def _update(self, elem: ET.Element, written: CommentAuthor, author: CommentAuthor) -> bool:
        """Bring the attributes of ``elem`` up to date, where they differ from ``author``."""
        new = {
            "name": (written.name, author.name),
            "initials": (written.initials, author.initials or author.name[:2].upper()),
            "lastIdx": (written.last_idx, self._last_idx.get(author.id, author.last_idx)),
            "clrIdx": (written.color_idx, author.color_idx),
        }
        changes = {name: str(now) for name, (was, now) in new.items() if was != now}
        for name, value in changes.items():
            elem.set(name, value)
        return bool(changes)


__all__ = ["LegacyAuthors", "read_author"]
