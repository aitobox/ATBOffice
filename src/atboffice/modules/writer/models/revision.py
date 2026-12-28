# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Revision tracking (Track Changes), comments, and reviewing models for Quire."""

from __future__ import annotations

import copy
import datetime
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import (
    CommentRangeEnd,
    CommentRangeStart,
    CommentRefItem,
    Document,
    MoveRangeItem,
    Paragraph,
    Row,
    RunItem,
    Story,
    Table,
    TextItem,
    all_stories,
    ilen,
    info,
    normalize,
    plain_text,
    plen,
    reindex,
    split_at,
)
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties
from atboffice.modules.writer.models.table import blocks_holding, delete_rows

# ---------------------------------------------------------------------------
# Author Colors (Deterministic Palette matching Word / Quire .vibeoffice)
# ---------------------------------------------------------------------------
AUTHOR_COLORS: list[str] = [
    "#C00000",  # Dark Red
    "#1F4FBF",  # Royal Blue
    "#2E8B37",  # Forest Green
    "#9B3FB0",  # Violet Purple
    "#C06000",  # Amber Orange
    "#008080",  # Deep Teal
    "#7F6000",  # Dark Olive
    "#B03060",  # Crimson Maroon
]

_known_authors: list[str] = []


def author_color(name: str | None) -> str:
    """Return a consistent color for the reviewer author name."""
    clean = (name or "Unknown").strip()
    if clean not in _known_authors:
        _known_authors.append(clean)
    idx = _known_authors.index(clean)
    return AUTHOR_COLORS[idx % len(AUTHOR_COLORS)]


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------
@dataclass
class RevisionItem:
    """A single revision entry in story order."""

    type: str  # "ins", "del", "chg", "pchg", "mins", "mdel", "rins", "rdel"
    stamp: RevisionStamp
    para: Paragraph
    start: int
    end: int
    text: str = ""
    # Of a table row added or removed as a whole ("rins", "rdel"); ``para`` is its first one.
    table: Table | None = None
    row: Row | None = None


class Comment:
    """Comment annotation container."""

    def __init__(
        self,
        id: str,
        author: str = "Author",
        initials: str = "",
        date: str = "",
        blocks: list[Paragraph] | None = None,
        paras: list[Paragraph] | None = None,
        parent: str | None = None,
        kind: str = "cmt",
        text: str = "",
    ) -> None:
        self.id = str(id)
        self.author = author
        self.initials = initials or (author[:2].upper() if author else "AU")
        self.date = date or datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if blocks is not None:
            self.blocks = blocks
        elif text:
            self.blocks = [Paragraph(runs=[TextItem(text=line)]) for line in text.split("\n")]
        else:
            self.blocks = [Paragraph()]
        self.paras = paras or []
        self.parent = parent
        self.kind = kind

    @property
    def text(self) -> str:
        """Plain text content of the comment."""
        lines: list[str] = []
        for b in self.blocks:
            if isinstance(b, Paragraph):
                lines.append(plain_text(b))
        return "\n".join(lines)

    @text.setter
    def text(self, val: str) -> None:
        self.blocks = [
            Paragraph(runs=[TextItem(text=line)]) for line in (val.split("\n") if val else [""])
        ]


@dataclass
class BalloonItem:
    """Input for balloon stacking layout."""

    id: str
    anchor_x: float
    anchor_y: float
    end_x: float = 0.0
    end_y: float = 0.0
    height: float = 60.0
    author: str = "Author"
    initials: str = ""
    date: str = ""
    text: str = ""
    reply: bool = False


@dataclass
class BalloonPlacement:
    """Position and connector geometry for a laid out comment balloon."""

    id: str
    y: float
    height: float
    color: str
    author: str
    initials: str
    date: str
    text: str
    reply: bool
    connector_lines: list[tuple[float, float, float, float]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Tracking State Management
# ---------------------------------------------------------------------------
def is_tracking(doc: Document) -> bool:
    """Return whether Track Changes is active."""
    return bool(doc.settings.get("track", False))


def set_tracking(doc: Document, enabled: bool) -> None:
    """Enable or disable Track Changes."""
    doc.settings["track"] = bool(enabled)


def toggle_tracking(doc: Document) -> bool:
    """Toggle Track Changes state and return new state."""
    new_state = not is_tracking(doc)
    set_tracking(doc, new_state)
    return new_state


# ---------------------------------------------------------------------------
# Revision Listing & Inspection
# ---------------------------------------------------------------------------
def _rev_of_item(item: RunItem) -> tuple[str, RevisionStamp] | None:
    rp = getattr(item, "r_pr", None)
    if not rp:
        return None
    if rp.ins:
        return ("ins", rp.ins)
    if rp.del_rev:
        return ("del", rp.del_rev)
    if rp.chg:
        return ("chg", rp.chg)
    return None


def list_revisions(doc: Document, story: Story | None = None) -> list[RevisionItem]:
    """Return all tracked changes in story order, merging adjacent matching runs."""
    reindex(doc)
    return _story_revisions(story or doc.main)


def _story_revisions(st: Story) -> list[RevisionItem]:
    """The tracked changes of ``st``, whose document has just been indexed."""
    out: list[RevisionItem] = []
    rows = _row_revisions(st)

    for p in st.paras:
        out.extend(rows.get(p.id, ()))
        o = 0
        cur: RevisionItem | None = None
        for it in p.runs:
            n = ilen(it)
            rv = _rev_of_item(it) if n > 0 else None
            if (
                rv
                and cur
                and cur.type == rv[0]
                and cur.stamp.author == rv[1].author
                and cur.stamp.date == rv[1].date
                and cur.stamp.move == rv[1].move
                and cur.end == o
            ):
                cur.end = o + n
                cur.text += getattr(it, "text", " " if it.t == "tab" else "")
            elif rv:
                run_text = getattr(it, "text", "\t" if it.t == "tab" else "[object]")
                cur = RevisionItem(
                    type=rv[0],
                    stamp=rv[1],
                    para=p,
                    start=o,
                    end=o + n,
                    text=run_text,
                )
                out.append(cur)
            elif n > 0:
                cur = None
            o += n

        if p.p_pr.chg:
            out.append(
                RevisionItem(
                    type="pchg",
                    stamp=p.p_pr.chg,
                    para=p,
                    start=0,
                    end=plen(p),
                    text="Paragraph formatting",
                )
            )
        if p.mark_ins:
            out.append(
                RevisionItem(
                    type="mins",
                    stamp=p.mark_ins,
                    para=p,
                    start=plen(p),
                    end=plen(p),
                    text="¶",
                )
            )
        if p.mark_del:
            out.append(
                RevisionItem(
                    type="mdel",
                    stamp=p.mark_del,
                    para=p,
                    start=plen(p),
                    end=plen(p),
                    text="¶",
                )
            )

    return out


def _marked_rows(blocks: list[Any]) -> Iterator[tuple[Table, Row]]:
    """The table rows below ``blocks`` that a tracked change added or removed."""
    for block in blocks:
        if isinstance(block, Table):
            for row in block.rows:
                if row.tr_pr.ins is not None or row.tr_pr.del_rev is not None:
                    yield block, row
                for cell in row.cells:
                    yield from _marked_rows(cell.blocks)


def _first_para(blocks: list[Any]) -> Paragraph | None:
    for block in blocks:
        if isinstance(block, Paragraph):
            return block
        if isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    found = _first_para(cell.blocks)
                    if found is not None:
                        return found
    return None


def _row_revisions(st: Story) -> dict[int, list[RevisionItem]]:
    """The tracked rows of ``st`` by the id of the first paragraph in the row (#1174)."""
    out: dict[int, list[RevisionItem]] = {}
    for table, row in _marked_rows(st.blocks):
        para = next((p for p in (_first_para(c.blocks) for c in row.cells) if p), None)
        if para is None:
            continue
        for kind, stamp in (("rins", row.tr_pr.ins), ("rdel", row.tr_pr.del_rev)):
            if stamp is not None:
                out.setdefault(para.id, []).append(
                    RevisionItem(kind, stamp, para, start=0, end=0, table=table, row=row)
                )
    return out


def has_revisions(doc: Document) -> bool:
    """True when any story holds a tracked insertion, deletion or formatting change."""
    for st in all_stories(doc):
        for p in st.paras:
            if p.mark_ins or p.mark_del or p.p_pr.chg:
                return True
            for it in p.runs:
                rp = getattr(it, "r_pr", None)
                if rp is not None and (rp.ins or rp.del_rev or rp.chg):
                    return True
        if next(_marked_rows(st.blocks), None) is not None:
            return True
    return False


def revision_near(
    doc: Document, para: Paragraph, offset: int, forward: bool = True
) -> RevisionItem | None:
    """The revision at ``(para, offset)``, else the next (or previous) one in its story."""
    inf = info(doc, para)
    story = inf["story"] if inf else doc.main
    revs = list_revisions(doc, story)
    if not revs:
        return None
    key = (para._o, offset)
    for r in revs:
        if r.para is para and (r.start <= offset < r.end or r.start == r.end == offset):
            return r
    ordered = sorted(revs, key=lambda r: (r.para._o, r.start))
    if forward:
        return next((r for r in ordered if (r.para._o, r.start) >= key), ordered[0])
    return next((r for r in reversed(ordered) if (r.para._o, r.start) <= key), ordered[-1])


def list_authors(doc: Document) -> list[str]:
    """Return all unique authors who contributed revisions or comments."""
    authors: set[str] = set()
    # Once for all stories: a book with a header and footer per section has hundreds (#1017).
    reindex(doc)
    for st in all_stories(doc):
        for r in _story_revisions(st):
            if r.stamp.author:
                authors.add(r.stamp.author)
    for c in doc.comments.values():
        if isinstance(c, Comment) and c.author:
            authors.add(c.author)
        elif isinstance(c, dict) and c.get("author"):
            authors.add(c["author"])
    return sorted(authors)


def revision_at(doc: Document, para: Paragraph, offset: int) -> RevisionItem | None:
    """Return the revision item at the specified position if one exists."""
    revs = list_revisions(doc)
    for r in revs:
        if r.para is para:
            if r.type in {"mins", "mdel"} and offset == r.start:
                return r
            if r.start <= offset < r.end:
                return r
    return None


# ---------------------------------------------------------------------------
# Revision Resolution (Accept / Reject)
# ---------------------------------------------------------------------------
def _join_with_next(doc: Document, p: Paragraph, *, keep_format: bool = True) -> None:
    """Append the next paragraph to ``p``.

    ``keep_format`` False is for a paragraph that goes away as a whole: what is left is the
    next one, so it keeps its own formatting and section break.
    """
    inf = info(doc, p)
    if not inf:
        return
    cont = inf.get("cont")
    idx = inf.get("i", -1)
    if not cont or idx < 0:
        return
    blocks = getattr(cont, "blocks", [])
    if idx + 1 < len(blocks) and isinstance(blocks[idx + 1], Paragraph):
        next_p = blocks[idx + 1]
        if not keep_format and (plen(p) or plen(next_p)):
            p.p_pr, p.r_pr, p.sect = next_p.p_pr, next_p.r_pr, next_p.sect
            p.mark_ins, p.mark_del = next_p.mark_ins, next_p.mark_del
        p.runs.extend(next_p.runs)
        del blocks[idx + 1]
        normalize(p)
        doc._idx_dirty = True
        reindex(doc)


def _drop_empty_move_ranges(doc: Document) -> None:
    """Remove the marks of move ranges that hold no moved text any more."""
    reindex(doc)
    for story in all_stories(doc):
        starts: list[MoveRangeItem] = []
        running: list[MoveRangeItem] = []
        ends: dict[int, MoveRangeItem] = {}
        filled: set[int] = set()
        for p in getattr(story, "paras", []):
            touched = list(running)
            for it in p.runs:
                if isinstance(it, MoveRangeItem) and it.is_start:
                    for marks in (starts, running, touched):
                        marks.append(it)
                elif isinstance(it, MoveRangeItem):
                    number = it.attrs.get("id")
                    for start in reversed(running):
                        if start.side == it.side and start.attrs.get("id") == number:
                            ends[id(start)] = it
                            running = [r for r in running if r is not start]
                            break
                else:
                    filled |= {id(m) for m in running if _is_moved(it.r_pr, m.side)}
            for stamp, side in ((p.mark_del, "moveFrom"), (p.mark_ins, "moveTo")):
                if stamp is not None and stamp.move:
                    filled |= {id(m) for m in touched if m.side == side}
        gone = {id(m) for m in starts if id(m) not in filled}
        gone |= {id(ends[key]) for key in list(gone) if key in ends}
        if gone:
            for p in story.paras:
                p.runs = [it for it in p.runs if id(it) not in gone]


def _is_moved(r_pr: RunProperties, side: str) -> bool:
    stamp = r_pr.del_rev if side == "moveFrom" else r_pr.ins
    return stamp is not None and stamp.move


def resolve_revision(doc: Document, r: RevisionItem, accept: bool) -> None:
    """Accept or reject a single revision record."""
    _resolve(doc, r, accept)
    if r.stamp.move:
        _drop_empty_move_ranges(doc)


def _resolve_row(doc: Document, r: RevisionItem, accept: bool) -> None:
    """Accept or reject the insertion or deletion of a whole table row (#1174)."""
    table, row = r.table, r.row
    if table is None or row is None:
        return
    index = next((i for i, other in enumerate(table.rows) if other is row), None)
    if index is None:
        return  # the row went with another change
    if (r.type == "rdel") != accept:  # the row stays
        if r.type == "rins":
            row.tr_pr.ins = None
        else:
            row.tr_pr.del_rev = None
        return
    if len(table.rows) > 1:
        delete_rows(table, index, index)
    else:
        blocks = blocks_holding(doc, table)
        if blocks is None:
            return
        at = next(i for i, block in enumerate(blocks) if block is table)
        del blocks[at]
        if not blocks or not isinstance(blocks[-1], Paragraph):
            blocks.append(Paragraph())  # a story or cell ends with a paragraph
    doc._idx_dirty = True


def _resolve_all(doc: Document, revs: list[RevisionItem], accept: bool) -> None:
    """Resolve ``revs`` from the end to the beginning, so that their offsets remain valid."""
    # A row goes after the changes inside it: what is left of it may move to the row below.
    revs.sort(key=lambda r: (r.para._o, r.start, r.row is None), reverse=True)
    for r in revs:
        _resolve(doc, r, accept)
    if any(r.stamp.move for r in revs):
        _drop_empty_move_ranges(doc)


def _resolve(doc: Document, r: RevisionItem, accept: bool) -> None:
    if r.row is not None:
        _resolve_row(doc, r, accept)
        return
    p = r.para

    if r.type == "pchg":
        if p.p_pr.chg is not r.stamp:
            return  # the paragraph went, and this is the formatting of the next one (#1001)
        if accept:
            p.p_pr.chg = None
        else:
            old_data = r.stamp.old or {}
            # Restore previous paragraph formatting
            for k, v in old_data.items():
                if hasattr(p.p_pr, k):
                    setattr(p.p_pr, k, copy.deepcopy(v))
            p.p_pr.chg = None
        return

    if r.type in {"mins", "mdel"}:
        joining = (r.type == "mins" and not accept) or (r.type == "mdel" and accept)
        p.mark_ins = None
        p.mark_del = None
        if joining:
            stamp = "ins" if r.type == "mins" else "del_rev"
            whole = all(getattr(it.r_pr, stamp, None) for it in p.runs if ilen(it) > 0)
            _join_with_next(doc, p, keep_format=not whole)  # of two empty ones the first stays
        return

    i0 = split_at(p, r.start)
    i1 = split_at(p, r.end)
    keep: list[RunItem] = []

    for i, it in enumerate(p.runs):
        if i < i0 or i >= i1 or ilen(it) == 0:
            keep.append(it)
            continue

        rp = it.r_pr
        if r.type == "ins":
            if accept:
                rp.ins = None
                keep.append(it)
            # If rejected, insertion disappears (not kept)
        elif r.type == "del":
            if not accept:
                rp.del_rev = None
                keep.append(it)
            # If accepted, deleted text disappears (not kept)
        elif r.type == "chg":
            if accept:
                rp.chg = None
            else:
                old = copy.deepcopy(r.stamp.old) if r.stamp.old else {}
                for k, v in old.items():
                    if hasattr(rp, k):
                        setattr(rp, k, copy.deepcopy(v))
                rp.chg = None
            keep.append(it)

    p.runs = keep
    if not p.runs:
        p.runs.append(TextItem(text=""))
    normalize(p)
    doc._idx_dirty = True


def accept_revision(doc: Document, r: RevisionItem) -> None:
    """Accept a tracked change."""
    resolve_revision(doc, r, accept=True)


def reject_revision(doc: Document, r: RevisionItem) -> None:
    """Reject a tracked change."""
    resolve_revision(doc, r, accept=False)


def accept_all_revisions(doc: Document, story: Story | None = None) -> int:
    """Accept all tracked revisions in story or document; return count resolved."""
    revs = list_revisions(doc, story)
    count = len(revs)
    _resolve_all(doc, revs, accept=True)
    return count


def reject_all_revisions(doc: Document, story: Story | None = None) -> int:
    """Reject all tracked revisions in story or document; return count resolved."""
    revs = list_revisions(doc, story)
    count = len(revs)
    _resolve_all(doc, revs, accept=False)
    return count


# ---------------------------------------------------------------------------
# Comments Management
# ---------------------------------------------------------------------------
def insert_comment(
    doc: Document,
    start_pos: tuple[Paragraph, int],
    end_pos: tuple[Paragraph, int],
    text: str = "",
    author: str = "Author",
    initials: str = "",
) -> Comment:
    """Insert a new comment anchoring across start_pos to end_pos."""
    p_start, o_start = start_pos
    p_end, o_end = end_pos

    # Determine unique string ID
    cid = 0
    while str(cid) in doc.comments:
        cid += 1
    str_id = str(cid)

    # Insert end marker first so start offset remains stable
    i_end = split_at(p_end, o_end)
    p_end.runs.insert(i_end, CommentRangeEnd(comment_id=str_id))
    has_ref = any(isinstance(r, CommentRefItem) and str(r.comment_id) == str_id for r in p_end.runs)
    if not has_ref:
        p_end.runs.insert(i_end + 1, CommentRefItem(comment_id=str_id))

    i_start = split_at(p_start, o_start)
    p_start.runs.insert(i_start, CommentRangeStart(comment_id=str_id))

    cmt = Comment(
        id=str_id,
        author=author,
        initials=initials or (author[:2].upper() if author else "AU"),
        blocks=[Paragraph(runs=[TextItem(text=text)]) if text else Paragraph()],
    )
    doc.comments[str_id] = cmt
    doc._idx_dirty = True
    return cmt


def delete_comment(doc: Document, comment_id: str) -> bool:
    """Delete comment by id and all its replies, removing markers from document."""
    str_id = str(comment_id)
    if str_id not in doc.comments:
        return False

    # Find replies
    kids = [k for k, c in doc.comments.items() if getattr(c, "parent", None) == str_id]
    to_delete = {str_id, *kids}

    for cid in to_delete:
        doc.comments.pop(cid, None)

    # Remove markers from document
    reindex(doc)
    for st in all_stories(doc):
        for b in getattr(st, "blocks", []):
            if isinstance(b, Paragraph):
                b.runs = [
                    it
                    for it in b.runs
                    if not (
                        isinstance(it, (CommentRangeStart, CommentRangeEnd, CommentRefItem))
                        and str(it.comment_id) in to_delete
                    )
                ]
                normalize(b)
        for para in getattr(st, "paras", []):
            para.runs = [
                it
                for it in para.runs
                if not (
                    isinstance(it, (CommentRangeStart, CommentRangeEnd, CommentRefItem))
                    and str(it.comment_id) in to_delete
                )
            ]
            normalize(para)

    doc._idx_dirty = True
    return True


def delete_all_comments(doc: Document) -> int:
    """Delete all comments and markers; returns count deleted."""
    count = len(doc.comments)
    doc.comments.clear()
    reindex(doc)
    for st in all_stories(doc):
        for b in getattr(st, "blocks", []):
            if isinstance(b, Paragraph):
                b.runs = [
                    it
                    for it in b.runs
                    if not isinstance(it, (CommentRangeStart, CommentRangeEnd, CommentRefItem))
                ]
                normalize(b)
        for p in getattr(st, "paras", []):
            p.runs = [
                it
                for it in p.runs
                if not isinstance(it, (CommentRangeStart, CommentRangeEnd, CommentRefItem))
            ]
            normalize(p)
    doc._idx_dirty = True
    return count


def comment_text(cmt: object) -> str:
    """Plain text of a comment: a ``Comment``, a loaded comment ``Story`` or a dict."""
    if isinstance(cmt, dict):
        return str(cmt.get("text", ""))
    blocks = getattr(cmt, "blocks", None)
    if blocks is not None:
        return "\n".join(plain_text(b) for b in blocks if isinstance(b, Paragraph))
    return str(getattr(cmt, "text", "") or "")


def edit_comment(doc: Document, comment_id: str, new_text: str) -> bool:
    """Update text of an existing comment (created here or loaded from a file)."""
    str_id = str(comment_id)
    cmt = doc.comments.get(str_id)
    if cmt is None:
        return False
    if isinstance(cmt, dict):
        cmt["text"] = new_text
        return True
    style = None
    old_blocks = getattr(cmt, "blocks", None) or []
    first = next((b for b in old_blocks if isinstance(b, Paragraph)), None)
    if first is not None:
        style = first.p_pr.style
    paras = [Paragraph(runs=[TextItem(text=line)]) for line in (new_text.split("\n") or [""])]
    for para in paras:
        if style:
            para.p_pr.style = style
    cmt.blocks = paras  # type: ignore[attr-defined]
    doc._idx_dirty = True
    return True


def reply_comment(
    doc: Document,
    parent_id: str,
    text: str = "",
    author: str = "Author",
    initials: str = "",
) -> Comment | None:
    """Create a reply to an existing comment."""
    str_parent = str(parent_id)
    parent = doc.comments.get(str_parent)
    if not parent:
        return None

    cid = 0
    while str(cid) in doc.comments:
        cid += 1
    str_id = str(cid)

    # Reply shares parent's anchor range markers
    reply = Comment(
        id=str_id,
        author=author,
        initials=initials or (author[:2].upper() if author else "AU"),
        blocks=[Paragraph(runs=[TextItem(text=text)]) if text else Paragraph()],
        parent=str_parent,
    )
    doc.comments[str_id] = reply
    doc._idx_dirty = True
    return reply


def comment_at(doc: Document, para: Paragraph, offset: int) -> str | None:
    """Return active comment ID at paragraph offset, or None."""
    open_cids: set[str] = set()
    pos = 0
    for it in para.runs:
        if isinstance(it, CommentRangeStart):
            open_cids.add(str(it.comment_id))
        elif isinstance(it, CommentRangeEnd):
            open_cids.discard(str(it.comment_id))

        n = ilen(it)
        if pos <= offset < pos + n and open_cids:
            return next(iter(open_cids))
        pos += n

    return None


def comment_order(doc: Document) -> dict[str, int]:
    """Map each comment id to its 1-based number in main-story reading order.

    Counts comments anchored anywhere in the main story, table cells included, by
    their first range mark or reference.
    """
    if doc._idx_dirty or not doc._idx:
        reindex(doc)
    order: dict[str, int] = {}
    for p in doc.main.paras:
        for it in p.runs:
            c_id = getattr(it, "comment_id", None)
            if c_id is None:
                continue
            key = str(c_id)
            if key in doc.comments and key not in order:
                order[key] = len(order) + 1
    return order


def comment_number(doc: Document, comment_id: str) -> int:
    """Return 1-based sequential number of comment in document reading order."""
    str_id = str(comment_id)
    num = comment_order(doc).get(str_id)
    if num is not None:
        return num
    try:
        return int(str_id) + 1
    except ValueError:
        return 1


# ---------------------------------------------------------------------------
# Sequential Navigation (Previous / Next Revision or Comment)
# ---------------------------------------------------------------------------
@dataclass
class NavItem:
    """Unified navigation item."""

    para: Paragraph
    start: int
    end: int
    kind: str  # "rev" or "cmt"
    id: str | None = None
    rev: RevisionItem | None = None


def list_nav_items(doc: Document, story: Story | None = None) -> list[NavItem]:
    """Collect all revisions and comments in reading order for navigation."""
    reindex(doc)
    st = story or doc.main
    items: list[NavItem] = []

    for r in list_revisions(doc, st):
        items.append(
            NavItem(
                para=r.para,
                start=r.start,
                end=r.end,
                kind="rev",
                rev=r,
            )
        )

    for p in st.paras:
        o = 0
        for it in p.runs:
            if isinstance(it, CommentRangeStart) and str(it.comment_id) in doc.comments:
                items.append(
                    NavItem(
                        para=p,
                        start=o,
                        end=o,
                        kind="cmt",
                        id=str(it.comment_id),
                    )
                )
            o += ilen(it)

    items.sort(key=lambda x: (x.para._o, x.start))
    return items


def navigate_revision(
    doc: Document,
    cur_para: Paragraph,
    cur_offset: int,
    direction: int = 1,
) -> NavItem | None:
    """Move to next (direction=+1) or previous (direction=-1) revision/comment."""
    items = list_nav_items(doc)
    if not items:
        return None

    if direction > 0:
        for it in items:
            if it.para._o > cur_para._o or (it.para._o == cur_para._o and it.start > cur_offset):
                return it
    else:
        for it in reversed(items):
            if it.para._o < cur_para._o or (it.para._o == cur_para._o and it.end < cur_offset):
                return it

    return None


# ---------------------------------------------------------------------------
# Balloon Stacking Layout Algorithm
# ---------------------------------------------------------------------------
def layout_balloons(
    items: list[BalloonItem],
    page_top: float = 72.0,
    page_bottom: float = 720.0,
    min_gap: float = 6.0,
    page_width: float = 595.3,
) -> list[BalloonPlacement]:
    """Calculate non-overlapping vertical positions and connector lines for comment balloons."""
    sorted_items = sorted(items, key=lambda it: it.anchor_y)
    placements: list[BalloonPlacement] = []
    current_bottom = page_top

    for it in sorted_items:
        # Place balloon at max(anchor_y - 2, current_bottom + min_gap)
        y = max(it.anchor_y - 2.0, current_bottom + min_gap)
        color = author_color(it.author)

        # Connector geometry:
        # 1. Horizontal segment from anchor (or right margin) to balloon margin
        # 2. Vertical riser if y differs significantly from anchor_y
        connector: list[tuple[float, float, float, float]] = []
        anchor_y = it.anchor_y + 8.0
        balloon_y = y + 10.0

        connector.append((it.anchor_x, anchor_y, page_width - 10.0, anchor_y))
        if abs(anchor_y - balloon_y) > 2.0:
            top_y = min(anchor_y, balloon_y)
            bot_y = max(anchor_y, balloon_y)
            connector.append((page_width - 10.0, top_y, page_width - 10.0, bot_y))
            connector.append((page_width - 10.0, balloon_y, page_width + 4.0, balloon_y))

        placements.append(
            BalloonPlacement(
                id=it.id,
                y=y,
                height=it.height,
                color=color,
                author=it.author,
                initials=it.initials,
                date=it.date,
                text=it.text,
                reply=it.reply,
                connector_lines=connector,
            )
        )
        current_bottom = y + it.height

    return placements
