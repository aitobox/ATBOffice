# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.notes.*`` and ``lectern.comment.*``: speaker notes and review comments (#709)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    shape_of,
    slide_of,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_NOTES, SCOPE_SLIDES
from atboffice.modules.presentation.models.comment import Comment, CommentReply


@dataclass
class SetNotesParams:
    """Replace the speaker notes of slide ``slide`` with ``text``."""

    slide: int
    text: str


def set_notes(session: DocumentSession, params: SetNotesParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    with s.edit(kind="notes"):
        slide.notes = str(params.text)
    return {"slide": params.slide, "notes": slide.notes}


def _author_id(pres: Any, name: str) -> str:
    author = pres.get_or_create_author(name or safe_tr("审阅人"))
    return str(author.id)


def _new_comment_id(slide: Any) -> str:
    used = {c.id for c in slide.comments}
    n = 1
    while f"cm_{n}" in used:
        n += 1
    return f"cm_{n}"


@dataclass
class AddCommentParams:
    """A comment on slide ``slide`` at (``x``, ``y``), or on shape ``shape_id``."""

    slide: int
    text: str
    author: str = ""
    x: float = 20.0
    y: float = 20.0
    shape_id: str | None = None


def add_comment(session: DocumentSession, params: AddCommentParams) -> dict[str, Any]:
    s = lectern(session)
    if not str(params.text).strip():
        raise invalid("a comment needs text")
    slide = slide_of(s.presentation, params.slide)
    x, y = params.x, params.y
    if params.shape_id is not None:
        shape = shape_of(slide, params.shape_id)
        x, y = shape.x + shape.w, shape.y
    with s.edit(kind="canvas") as pres:
        author_id = _author_id(pres, params.author)
        idx = 1 + max((c.idx for c in slide.comments if c.author_id == author_id), default=0)
        comment = Comment(
            id=_new_comment_id(slide),
            author_id=author_id,
            text=str(params.text),
            x=round(x, 2),
            y=round(y, 2),
            idx=idx,
            shape_id=params.shape_id,
        )
        slide.comments.append(comment)
    return {"comment_id": comment.id, "author_id": author_id}


def _comment(slide: Any, comment_id: str) -> Comment:
    for comment in slide.comments:
        if comment.id == comment_id:
            return comment  # type: ignore[no-any-return]
    raise invalid(
        f"slide {slide.id} has no comment {comment_id!r}",
        comments=[c.id for c in slide.comments],
    )


@dataclass
class ReplyCommentParams:
    """Reply ``text`` to comment ``comment_id`` on slide ``slide``."""

    slide: int
    comment_id: str
    text: str
    author: str = ""


def reply_comment(session: DocumentSession, params: ReplyCommentParams) -> dict[str, Any]:
    s = lectern(session)
    if not str(params.text).strip():
        raise invalid("a reply needs text")
    slide = slide_of(s.presentation, params.slide)
    comment = _comment(slide, params.comment_id)
    with s.edit(kind="canvas") as pres:
        used = {r.id for r in comment.replies}
        n = 1
        while f"{comment.id}_r{n}" in used:
            n += 1
        reply = CommentReply.from_dict(
            {"id": f"{comment.id}_r{n}", "authorId": _author_id(pres, params.author)}
        )
        reply.text = str(params.text)
        comment.replies.append(reply)
        comment.is_modern = True  # replies are a modern-comment feature
    return {"comment_id": comment.id, "reply_id": reply.id, "replies": len(comment.replies)}


@dataclass
class DeleteCommentParams:
    """Delete comment ``comment_id`` (with its replies) from slide ``slide``."""

    slide: int
    comment_id: str


def delete_comment(session: DocumentSession, params: DeleteCommentParams) -> dict[str, Any]:
    s = lectern(session)
    slide = slide_of(s.presentation, params.slide)
    comment = _comment(slide, params.comment_id)
    with s.edit(kind="canvas"):
        slide.comments = [c for c in slide.comments if c is not comment]
    return {"deleted": comment.id, "comments": len(slide.comments)}


@dataclass
class DeleteAllCommentsParams:
    """Delete every comment of slide ``slide``, or of the whole deck when it is left out."""

    slide: int | None = None


def delete_all_comments(
    session: DocumentSession, params: DeleteAllCommentsParams
) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    slides = list(pres.slides) if params.slide is None else [slide_of(pres, params.slide)]
    count = sum(len(slide.comments) for slide in slides)
    if count:
        with s.edit(kind="canvas"):
            for slide in slides:
                slide.comments = []
    return {"deleted": count}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SLIDES)
    return [
        spec(
            "lectern.notes.set",
            "键入备注",
            set_notes,
            SetNotesParams,
            "Replace a slide's speaker notes.",
            change_scope=SCOPE_NOTES,
        ),
        spec("lectern.comment.add", "新建批注", add_comment, AddCommentParams, "Add a comment."),
        spec(
            "lectern.comment.reply",
            "答复批注",
            reply_comment,
            ReplyCommentParams,
            "Reply to a comment.",
        ),
        spec(
            "lectern.comment.delete",
            "删除批注",
            delete_comment,
            DeleteCommentParams,
            "Delete a comment and its replies.",
        ),
        spec(
            "lectern.comment.delete_all",
            "删除所有批注",
            delete_all_comments,
            DeleteAllCommentsParams,
            "Delete every comment of a slide or of the deck.",
        ),
    ]
