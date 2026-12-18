# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Helpers shared by Quire's command groups (#699).

A Quire command names its target as a :class:`TextRange`: a story (the main
body by default) and ``[paragraph, offset]`` pairs counted inside that story's
paragraphs in reading order, table cells included. Leaving the range out means
"where the caret is", which is what a toolbar button means. These helpers turn
either into paragraph positions and turn a bad address into an
``invalid_params`` error an agent can act on.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import ERROR_FAILED, ERROR_INVALID_PARAMS, CommandError
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.commands.text_history import resolve_story, story_ref
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Story,
    all_paragraphs,
    ilen,
    info,
    paras_between,
    plen,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos, DocRange
from atboffice.modules.writer.models.properties import RunProperties

#: Story kinds a range may name, as :func:`story_ref` names them.
STORY_KINDS = ("main", "hf", "fn", "en", "comments", "drawing")


@dataclass
class TextRange:
    """Where a command acts: ``start`` to ``end`` inside one story.

    ``start`` and ``end`` are ``[paragraph_index, offset]``; ``end`` defaults to
    ``start`` (a caret). ``story_kind`` is ``"main"`` (body), ``"hf"``
    (header/footer), ``"fn"``/``"en"`` (foot/endnote), ``"comments"`` or
    ``"drawing"`` (a text box, by its index), with ``story_id`` naming which.
    """

    start: list[int] = field(default_factory=lambda: [0, 0])
    end: list[int] | None = None
    story_kind: str = "main"
    story_id: str | None = None

    def as_doc_range(self) -> DocRange:
        end = self.end if self.end is not None else self.start
        return DocRange.from_dict(
            {
                "story_kind": self.story_kind,
                "story_id": self.story_id,
                "start": self.start,
                "end": end,
            }
        )


def quire(session: DocumentSession) -> QuireSession:
    """``session`` as a :class:`QuireSession`.

    Raises:
        CommandError: ``failed`` when the session is not a Quire document.
    """
    if not isinstance(session, QuireSession) or not isinstance(session.model, Document):
        raise CommandError(
            ERROR_FAILED,
            f"Session {session.session_id} is not a {WRITER} session",
            detail={"kind": session.kind},
        )
    return session


def fresh(doc: Document) -> Document:
    """``doc`` with its paragraph index up to date."""
    if doc._idx_dirty or not doc._idx:
        reindex(doc)
    return doc


def story_of(doc: Document, kind: str, story_id: str | None) -> Story:
    """The story a range names.

    Raises:
        CommandError: ``invalid_params`` for an unknown kind or id.
    """
    if kind not in STORY_KINDS:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"story_kind must be one of {list(STORY_KINDS)}, not {kind!r}",
            detail={"story_kind": kind},
        )
    key: Any = story_id
    if kind == "drawing":
        try:
            key = int(story_id or 0)
        except ValueError:
            key = -1
    found = resolve_story(doc, (kind, key))
    if found is None and kind in ("fn", "en", "comments", "hf") and story_id is not None:
        # Note ids are kept as text by the readers but may be given as numbers.
        for candidate in (story_id, str(story_id)):
            found = getattr(doc, kind, {}).get(candidate)
            if found is not None:
                break
    if found is None:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No {kind} story {story_id!r}",
            detail={"story_kind": kind, "story_id": story_id},
        )
    return found


def _position(paras: list[Paragraph], pair: tuple[int, int], what: str) -> DocPos:
    index, offset = pair
    if not 0 <= index < len(paras):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{what} paragraph {index} is outside the story (0..{len(paras) - 1})",
            detail={"paragraph": index, "paragraphs": len(paras)},
        )
    para = paras[index]
    if not 0 <= offset <= plen(para):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"{what} offset {offset} is outside paragraph {index} (0..{plen(para)})",
            detail={"paragraph": index, "offset": offset, "length": plen(para)},
        )
    return DocPos(para.id, offset)


def resolve_range(session: QuireSession, rng: TextRange | None) -> tuple[DocPos, DocPos]:
    """``rng`` as ``(start, end)`` positions in reading order; the selection when None."""
    doc = fresh(session.document)
    if rng is None:
        session.clamp_selection()
        return session.selection.ordered_range(doc)
    target = rng.as_doc_range()
    story = story_of(doc, target.story_kind, target.story_id)
    paras = story.paras or [b for b in story.blocks if isinstance(b, Paragraph)]
    start = _position(paras, target.start, "start")
    end = _position(paras, target.end, "end")
    if (target.end[0], target.end[1]) < (target.start[0], target.start[1]):
        start, end = end, start
    return start, end


def paragraph_at(doc: Document, pos: DocPos) -> Paragraph:
    inf = info(doc, pos.para_id)
    if not inf or "p" not in inf:
        raise CommandError(ERROR_FAILED, "The range names a paragraph that no longer exists")
    return inf["p"]  # type: ignore[no-any-return]


def paragraphs_in(doc: Document, start: DocPos, end: DocPos) -> list[Paragraph]:
    """Every paragraph from ``start`` to ``end``, in reading order."""
    pa = paragraph_at(doc, start)
    pb = paragraph_at(doc, end)
    if pa is pb:
        return [pa]
    return list(paras_between(doc, pa, pb))


def doc_range(doc: Document, start: DocPos, end: DocPos | None = None) -> dict[str, Any]:
    """``start``..``end`` as a :class:`TextRange` dictionary an agent can send back."""
    end = start if end is None else end
    fresh(doc)
    inf = info(doc, start.para_id)
    story = inf.get("story") if inf else None
    ref = story_ref(doc, story) if story is not None else None
    kind, key = ref if ref is not None else ("main", None)
    paras = story.paras if story is not None else all_paragraphs(doc)
    index = {p.id: i for i, p in enumerate(paras)}
    return {
        "story_kind": kind,
        "story_id": None if key is None else str(key),
        "start": [index.get(start.para_id, 0), start.offset],
        "end": [index.get(end.para_id, 0), end.offset],
    }


def run_props_at(p: Paragraph, offset: int) -> RunProperties:
    """A copy of the formatting a character typed at ``offset`` would get."""
    cur = 0
    for it in p.runs:
        n = ilen(it)
        if cur <= offset <= cur + n and it.t == "text":
            return copy.deepcopy(it.r_pr)
        cur += n
    return copy.deepcopy(p.runs[-1].r_pr if p.runs else p.r_pr)


def story_blocks_of(doc: Document, para: Paragraph) -> list[Any]:
    """The block list ``para`` sits in (a story's, or a table cell's)."""
    inf = info(doc, para.id)
    cont = (inf or {}).get("cont")
    if cont is not None:
        return cont.blocks  # type: ignore[no-any-return]
    story = (inf or {}).get("story")
    return story.blocks if story is not None else doc.main.blocks
