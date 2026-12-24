# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.review.*``: comments and tracked changes (#699)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    paragraph_at,
    quire,
    resolve_range,
)
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.models.document import reindex
from atboffice.modules.writer.models.editing import revision_stamp
from atboffice.modules.writer.models.revision import (
    accept_all_revisions,
    delete_comment,
    insert_comment,
    is_tracking,
    reject_all_revisions,
    set_tracking,
)

logger = logging.getLogger(__name__)

#: Longest comment one command adds.
MAX_COMMENT = 100_000


@dataclass
class AddCommentParams:
    """A comment with ``text`` on ``range`` (the selection when left out)."""

    text: str
    range: TextRange | None = None
    author: str = ""
    initials: str = ""


def add_comment(session: DocumentSession, params: AddCommentParams) -> dict[str, Any]:
    q = quire(session)
    if len(params.text) > MAX_COMMENT:
        raise CommandError(
            ERROR_INVALID_PARAMS, f"a comment holds at most {MAX_COMMENT} characters"
        )
    start, end = resolve_range(q, params.range)
    doc = q.document
    author = params.author.strip() or str(doc.settings.get("author") or "Author")

    def mutate() -> str:
        pa, pb = paragraph_at(doc, start), paragraph_at(doc, end)
        cmt = insert_comment(
            doc, (pa, start.offset), (pb, end.offset), params.text, author, params.initials
        )
        reindex(doc)
        q.clamp_selection()
        return str(cmt.id)

    comment_id = q.edit(mutate, "插入批注")
    return {"comment_id": comment_id, "range": doc_range(doc, start, end)}


@dataclass
class DeleteCommentParams:
    """Delete comment ``comment_id`` and its replies."""

    comment_id: str


def remove_comment(session: DocumentSession, params: DeleteCommentParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    if str(params.comment_id) not in doc.comments:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"No comment {params.comment_id!r}",
            detail={"comment_ids": sorted(doc.comments)},
        )

    def mutate() -> bool:
        ok = delete_comment(doc, params.comment_id)
        reindex(doc)
        q.clamp_selection()
        return ok

    q.edit(mutate, "删除批注")
    return {"comment_id": str(params.comment_id), "deleted": True}


@dataclass
class TrackingParams:
    """Turn Track Changes on or off."""

    enabled: bool


def set_track_changes(session: DocumentSession, params: TrackingParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    if is_tracking(doc) != params.enabled:
        q.edit(lambda: set_tracking(doc, params.enabled), "修订")
    return {"tracking": is_tracking(doc)}


@dataclass
class ResolveParams:
    """Accept or reject every tracked change in the document."""

    action: Literal["accept", "reject"]


def resolve_all(session: DocumentSession, params: ResolveParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    run = accept_all_revisions if params.action == "accept" else reject_all_revisions

    def mutate() -> int:
        count = run(doc)
        reindex(doc)
        q.clamp_selection()
        return count

    label = "接受所有修订" if params.action == "accept" else "拒绝所有修订"
    count = q.edit(mutate, label)
    return {"action": params.action, "resolved": count or 0}


@dataclass
class CompareParams:
    """Compare the document with its older version, the file ``original``.

    The differences become tracked changes by ``author``; changes tracked before count as
    accepted.
    """

    original: str
    author: str = ""


def compare(session: DocumentSession, params: CompareParams) -> dict[str, Any]:
    from atboffice.modules.writer.io.adapters import read_document
    from atboffice.modules.writer.models.compare import compare_documents

    q = quire(session)
    path = Path(params.original).expanduser()
    try:
        older = read_document(path).model
    except Exception as exc:
        logger.warning("Could not read %s to compare", path, exc_info=True)
        raise CommandError(
            ERROR_INVALID_PARAMS, f"cannot read {path.name}: {exc}", detail={"path": str(path)}
        ) from exc
    stamp = revision_stamp(params.author.strip() or None)
    found = q.edit(lambda: compare_documents(older, q.document, stamp), "比较")
    return {
        "inserted": found.inserted,
        "deleted": found.deleted,
        "unmarked": found.unmarked,
    }


def commands() -> list[CommandSpec]:
    def spec(name: str, label: str, run: Any, model: type, summary: str, scope: str) -> CommandSpec:
        return CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope=scope,
        )

    return [
        spec(
            "quire.review.add_comment",
            "插入批注",
            add_comment,
            AddCommentParams,
            "Add a comment on a range of text.",
            "blocks",
        ),
        spec(
            "quire.review.delete_comment",
            "删除批注",
            remove_comment,
            DeleteCommentParams,
            "Delete a comment and its replies.",
            "blocks",
        ),
        spec(
            "quire.review.track_changes",
            "修订",
            set_track_changes,
            TrackingParams,
            "Turn Track Changes on or off.",
            "document",
        ),
        spec(
            "quire.review.resolve_all",
            "处理修订",
            resolve_all,
            ResolveParams,
            "Accept or reject every tracked change.",
            "blocks",
        ),
        spec(
            "quire.review.compare",
            "比较",
            compare,
            CompareParams,
            "Mark the differences from an older version of the document as tracked changes.",
            "blocks",
        ),
    ]
