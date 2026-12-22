# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Undo recording for typing and deleting in Quire.

Copying the whole document for every keystroke would make typing slow in long
documents, so each step stores only the top-level blocks of one story that the
edit touched. Before an edit, the recorder copies the blocks around the caret
and the selection (one block of margin each side, for paragraph merges); after
it, the blocks that differ by identity or lie in that window form the changed
slice. Undo puts the old slice back, redo the new one.

Edits that span two stories fall back to a snapshot of the whole document.
Consecutive typing in one paragraph is merged into one step, ending at a word
boundary, as in Word.

The recorder works on a :class:`TextEditHost`: the canvas while a window shows
the document, or a :class:`~atboffice.modules.writer.commands.session.QuireSession`
on its own, so typing recorded by an agent and by a person produce identical
steps.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Protocol

from atboffice.core.i18n import safe_tr
from atboffice.core.undo import AppliedCommand, UndoService
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Story,
    drawing_stories,
    info,
    plen,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos, Selection

#: QUndoCommand id shared by mergeable typing steps.
TYPING_MERGE_ID = 0x5157_0001

#: Labels whose steps merge with the next step of the same kind.
_MERGEABLE = frozenset({"键入"})

StoryRef = tuple[str, Any]
CellStep = tuple[int, int, int]  # (table_block_idx, row_idx, cell_idx)
CellPath = tuple[CellStep, ...]


@dataclass(frozen=True)
class Caret:
    """Caret and selection, restored with the document."""

    anchor: DocPos
    focus: DocPos
    pos: DocPos

    @property
    def selection(self) -> Selection:
        return Selection(self.anchor, self.focus)


@dataclass
class SliceEdit:
    """``container.blocks[start:start + len(before)]`` became ``after``."""

    story: StoryRef
    start: int
    before: list[Any]
    after: list[Any]
    caret_before: Caret
    caret_after: Caret
    label: str
    text: str = ""
    parts_before: dict[str, Any] = field(default_factory=dict)
    parts_after: dict[str, Any] = field(default_factory=dict)
    cell_path: CellPath = ()


@dataclass
class _Pending:
    label: str
    caret: Caret
    parts: dict[str, Any] = field(default_factory=dict)
    story: StoryRef | None = None
    cell_path: CellPath = ()
    in_place: bool = False
    old_blocks: list[Any] = field(default_factory=list)
    saved: dict[int, Any] = field(default_factory=dict)
    snapshot: dict[str, Any] | None = None


class TextEditHost(Protocol):
    """What :class:`TextEditRecorder` needs from whoever owns the document."""

    @property
    def doc(self) -> Document: ...

    @property
    def history(self) -> UndoService: ...

    def text_caret(self) -> Caret:
        """The caret and selection as they stand now."""
        ...

    def snapshot_doc(self) -> dict[str, Any]:
        """A deep copy of every document part an edit may change."""
        ...

    def apply_text_caret(
        self,
        caret: Caret,
        *,
        dirty_para_ids: set[int] | None = None,
        structural: bool = True,
    ) -> None:
        """Put the caret back after undo/redo and refresh whatever shows the document."""
        ...


def story_ref(doc: Document, story: Any) -> StoryRef | None:
    """A stable name for ``story`` (survives whole-document snapshot restores)."""
    if story is doc.main:
        return ("main", None)
    for attr in ("hf", "fn", "en", "comments"):
        for key, value in getattr(doc, attr).items():
            if value is story:
                return (attr, key)
    # Shape / text box stories: their index in document order is stable across copies.
    for i, (_owner, value) in enumerate(drawing_stories(doc)):
        if value is story:
            return ("drawing", i)
    return None


def resolve_story(doc: Document, ref: StoryRef) -> Story | None:
    attr, key = ref
    if attr == "main":
        return doc.main
    if attr == "drawing":
        found = drawing_stories(doc)
        return found[key][1] if isinstance(key, int) and 0 <= key < len(found) else None
    return getattr(doc, attr, {}).get(key)


def _build_cell_path(doc: Document, story: Story, parents: list[dict[str, Any]]) -> CellPath | None:
    """Resolve a ``parents`` chain of tables/rows/cells into stable integer indices."""
    container: Any = story
    steps: list[CellStep] = []
    tbls = getattr(doc, "_tbls", {})
    for level in parents:
        tbl = level["tbl"]
        row = level["row"]
        cell = level["cell"]
        blocks = getattr(container, "blocks", [])
        tbl_idx: int | None = None
        tbl_inf = tbls.get(tbl.id)
        if tbl_inf is not None and tbl_inf.get("cont") is container:
            cand = tbl_inf.get("i")
            if isinstance(cand, int) and 0 <= cand < len(blocks) and blocks[cand] is tbl:
                tbl_idx = cand
        if tbl_idx is None:
            for idx, blk in enumerate(blocks):
                if blk is tbl:
                    tbl_idx = idx
                    break
        if tbl_idx is None:
            return None
        row_idx: int | None = None
        for idx, r in enumerate(tbl.rows):
            if r is row:
                row_idx = idx
                break
        if row_idx is None:
            return None
        cell_idx: int | None = None
        for idx, c in enumerate(row.cells):
            if c is cell:
                cell_idx = idx
                break
        if cell_idx is None:
            return None
        steps.append((tbl_idx, row_idx, cell_idx))
        container = cell
    return tuple(steps)


def resolve_container(doc: Document, ref: StoryRef, cell_path: CellPath = ()) -> Any | None:
    """Resolve ``(story_ref, cell_path)`` to a Story or Cell owning ``.blocks``."""
    container: Any = resolve_story(doc, ref)
    if container is None:
        return None
    for tbl_idx, row_idx, cell_idx in cell_path:
        blocks = getattr(container, "blocks", None)
        if not blocks or not (0 <= tbl_idx < len(blocks)):
            return None
        tbl = blocks[tbl_idx]
        rows = getattr(tbl, "rows", None)
        if not rows or not (0 <= row_idx < len(rows)):
            return None
        cells = getattr(rows[row_idx], "cells", None)
        if not cells or not (0 <= cell_idx < len(cells)):
            return None
        container = cells[cell_idx]
    return container


class TextEditRecorder:
    """Turns text edits into undo steps on ``host.history``."""

    def __init__(self, host: TextEditHost) -> None:
        self.host = host
        self._depth = 0
        self._pending: _Pending | None = None

    # -- capture ---------------------------------------------------------------

    @property
    def _doc(self) -> Document:
        return self._replay_host().doc

    def _replay_host(self) -> TextEditHost:
        """The host a step is replayed on; a canvas may hand over to another (#789)."""
        hand_over = getattr(self.host, "undo_host", None)
        return hand_over() if hand_over is not None else self.host

    @property
    def view(self) -> TextEditHost:
        """The host, under the name the canvas-only recorder used."""
        return self.host

    def _caret(self) -> Caret:
        return self.host.text_caret()

    def begin(
        self,
        label: str,
        parts: tuple[str, ...] = (),
        *,
        in_place: bool = False,
    ) -> None:
        self._depth += 1
        if self._depth > 1:
            return
        if not self.host.history.is_recording:
            self._pending = None
            return
        self._pending = self._capture(label, in_place=in_place)
        if self._pending.snapshot is None:
            doc = self._doc
            self._pending.parts = {name: copy.deepcopy(getattr(doc, name)) for name in parts}

    def end(self) -> None:
        self._depth -= 1
        if self._depth > 0:
            return
        pending, self._pending = self._pending, None
        if pending is not None:
            self._commit(pending)

    def _capture(self, label: str, *, in_place: bool = False) -> _Pending:
        doc = self._doc
        caret = self._caret()
        pending = _Pending(label=label, caret=caret)
        same_para = caret.anchor.para_id == caret.focus.para_id == caret.pos.para_id
        collapsed = caret.anchor == caret.focus == caret.pos

        # Fast O(1) single-paragraph path (works for BOTH top-level and table-cell paragraphs,
        # avoiding deep-copying an entire surrounding Table on every keystroke inside a cell).
        if same_para:
            inf = info(doc, caret.pos.para_id)
            if inf is not None:
                p = inf["p"]
                can_in_place = in_place
                if not can_in_place and label == "删除":
                    if not collapsed:
                        can_in_place = True
                    elif caret.pos.offset > 0 and caret.pos.offset < plen(p):
                        can_in_place = True
                if can_in_place:
                    ref = story_ref(doc, inf["story"])
                    story = resolve_story(doc, ref) if ref is not None else None
                    if story is not None:
                        parents = inf.get("parents") or []
                        cell_path = _build_cell_path(doc, story, parents) if parents else ()
                        if cell_path is not None:
                            cont = inf["cont"]
                            cont_blocks = cont.blocks
                            p_idx = inf.get("i")
                            if (
                                isinstance(p_idx, int)
                                and 0 <= p_idx < len(cont_blocks)
                                and cont_blocks[p_idx] is p
                            ):
                                pending.story = ref
                                pending.cell_path = cell_path
                                pending.in_place = True
                                pending.old_blocks = list(cont_blocks)
                                pending.saved = {p_idx: copy.deepcopy(p)}
                                return pending

        stories: set[StoryRef | None] = set()
        top_candidates: list[tuple[Any, int | None]] = []
        cur_para: Paragraph | None = None
        for pos in {caret.anchor, caret.focus, caret.pos}:
            inf = info(doc, pos.para_id)
            if not inf:
                continue
            stories.add(story_ref(doc, inf["story"]))
            parents = inf.get("parents") or []
            if parents:
                tbl = parents[0]["tbl"]
                tbl_inf = getattr(doc, "_tbls", {}).get(tbl.id)
                cand_idx = (
                    tbl_inf["i"]
                    if tbl_inf is not None and tbl_inf.get("story") is inf["story"]
                    else None
                )
                top_candidates.append((tbl, cand_idx))
            else:
                top_candidates.append((inf["p"], inf.get("i")))
            if pos == caret.pos:
                cur_para = inf["p"]
        ref = stories.pop() if len(stories) == 1 else None
        story = resolve_story(doc, ref) if ref is not None else None
        if story is None:
            pending.snapshot = self.host.snapshot_doc()
            return pending
        blocks = list(story.blocks)
        n_blocks = len(blocks)
        found: list[int] = []
        unresolved: list[Any] = []
        for top, cand_idx in top_candidates:
            if cand_idx is not None and 0 <= cand_idx < n_blocks and blocks[cand_idx] is top:
                found.append(cand_idx)
            else:
                unresolved.append(top)
        if unresolved:
            index = {id(b): i for i, b in enumerate(blocks)}
            for top in unresolved:
                idx = index.get(id(top))
                if idx is not None:
                    found.append(idx)
        if not found:
            pending.snapshot = self.host.snapshot_doc()
            return pending
        min_found = min(found)
        max_found = max(found)
        if label == "键入":
            # Typing / Enter never mutates blocks before min_found or after max_found.
            lo = min_found
            hi = max_found
        elif label == "删除":
            if collapsed:
                # Only include adjacent blocks when a backspace/delete merge is possible.
                need_left = caret.pos.offset == 0
                need_right = cur_para is None or caret.pos.offset >= plen(cur_para)
                lo = max(0, min_found - 1) if need_left else min_found
                hi = min(n_blocks - 1, max_found + 1) if need_right else max_found
            else:
                lo = min_found
                hi = max_found
        else:
            lo = max(0, min_found - 1)
            hi = min(n_blocks - 1, max_found + 1)
        pending.story = ref
        pending.old_blocks = blocks
        pending.saved = {i: copy.deepcopy(blocks[i]) for i in range(lo, hi + 1)}
        return pending

    # -- commit ----------------------------------------------------------------

    def _commit(self, pending: _Pending) -> None:
        label = safe_tr(pending.label)
        caret_after = self._caret()
        if pending.snapshot is not None:
            before = pending.snapshot
            after = self.host.snapshot_doc()
            if after == before:
                return
            self.host.history.record(
                label,
                lambda: self._restore_snapshot(before, pending.caret),
                lambda: self._restore_snapshot(after, caret_after),
            )
            return
        container = (
            resolve_container(self._doc, pending.story, pending.cell_path)
            if pending.story
            else None
        )
        if container is None:
            return
        edit = self._diff(pending, list(container.blocks), caret_after)
        for name, before in pending.parts.items():
            after = getattr(self._doc, name)
            if after != before:
                edit.parts_before[name] = before
                edit.parts_after[name] = copy.deepcopy(after)
        if edit.before == edit.after and not edit.parts_after:
            return
        mergeable = (
            pending.label in _MERGEABLE
            and len(edit.before) == len(edit.after)
            and not edit.parts_after
        )
        self.host.history.record(
            label,
            lambda: self._apply(edit, undo=True),
            lambda: self._apply(edit, undo=False),
            merge_id=TYPING_MERGE_ID if mergeable else -1,
            merge=_merge_typing if mergeable else None,
            data=edit,
        )

    def _diff(self, pending: _Pending, new: list[Any], caret_after: Caret) -> SliceEdit:
        old = pending.old_blocks
        saved = pending.saved
        lo, hi = min(saved), max(saved)
        if pending.in_place and lo == hi and len(old) == len(new) and old[lo] is new[lo]:
            start = lo
            tail = len(old) - 1 - hi
        else:
            start = 0
            limit = min(len(old), len(new))
            while start < limit and start < lo and old[start] is new[start]:
                start += 1
            tail = 0
            while (
                tail < limit - start
                and len(old) - 1 - tail > hi
                and old[len(old) - 1 - tail] is new[len(new) - 1 - tail]
            ):
                tail += 1
        before = [
            saved[i] if i in saved else copy.deepcopy(old[i]) for i in range(start, len(old) - tail)
        ]
        after = copy.deepcopy(new[start : len(new) - tail])
        text = ""
        if pending.caret.pos.para_id == caret_after.pos.para_id:
            inf = info(self._doc, caret_after.pos.para_id)
            p = inf.get("p") if inf else None
            if p is not None:
                full = ptext(p)
                a, b = pending.caret.pos.offset, caret_after.pos.offset
                text = full[a:b] if 0 <= a <= b <= len(full) else ""
        return SliceEdit(
            story=pending.story,  # type: ignore[arg-type]
            start=start,
            before=before,
            after=after,
            caret_before=pending.caret,
            caret_after=caret_after,
            label=pending.label,
            text=text,
            cell_path=pending.cell_path,
        )

    # -- replay ----------------------------------------------------------------

    def _apply(self, edit: SliceEdit, *, undo: bool) -> None:
        doc = self._doc
        story = resolve_story(doc, edit.story)
        container = resolve_container(doc, edit.story, edit.cell_path)
        if story is None or container is None:
            return
        current, target = (edit.after, edit.before) if undo else (edit.before, edit.after)
        parts_to_apply = edit.parts_before if undo else edit.parts_after
        single_para_pid: int | None = None
        if (
            not parts_to_apply
            and len(current) == 1
            and len(target) == 1
            and isinstance(target[0], Paragraph)
            and 0 <= edit.start < len(container.blocks)
            and isinstance(container.blocks[edit.start], Paragraph)
            and container.blocks[edit.start].id == target[0].id
        ):
            old_p = container.blocks[edit.start]
            new_p = copy.deepcopy(target[0])
            container.blocks[edit.start] = new_p
            idx_entry = doc._idx.get(old_p.id) if not doc._idx_dirty else None
            old_o = old_p._o
            if (
                idx_entry is not None
                and idx_entry.get("p") is old_p
                and 0 <= old_o < len(story.paras)
                and story.paras[old_o] is old_p
            ):
                new_p._o = old_o
                story.paras[old_o] = new_p
                idx_entry["p"] = new_p
                single_para_pid = new_p.id
        else:
            container.blocks[edit.start : edit.start + len(current)] = copy.deepcopy(target)
            for name, value in parts_to_apply.items():
                setattr(doc, name, copy.deepcopy(value))
        self._finish(
            edit.caret_before if undo else edit.caret_after,
            dirty_para_ids={single_para_pid} if single_para_pid is not None else None,
            structural=single_para_pid is None,
        )

    def _restore_snapshot(self, state: dict[str, Any], caret: Caret) -> None:
        for attr, value in state.items():
            setattr(self._doc, attr, copy.deepcopy(value))
        self._finish(caret)

    def _finish(
        self,
        caret: Caret,
        *,
        dirty_para_ids: set[int] | None = None,
        structural: bool = True,
    ) -> None:
        if structural:
            reindex(self._doc)
        self._replay_host().apply_text_caret(
            caret, dirty_para_ids=dirty_para_ids, structural=structural
        )


def _merge_typing(first: AppliedCommand, second: AppliedCommand) -> bool:
    """Fold ``second`` into ``first`` while typing continues in the same word run."""
    a, b = first.data, second.data
    if not isinstance(a, SliceEdit) or not isinstance(b, SliceEdit):
        return False
    if (a.story, a.cell_path, a.start, len(a.after)) != (
        b.story,
        b.cell_path,
        b.start,
        len(b.before),
    ):
        return False
    if len(b.before) != len(b.after) or a.caret_after != b.caret_before:
        return False
    # A new word after a space starts a new step.
    if a.text[-1:].isspace() and b.text[:1] and not b.text[:1].isspace():
        return False
    a.after = b.after
    a.caret_after = b.caret_after
    a.text += b.text
    return True
