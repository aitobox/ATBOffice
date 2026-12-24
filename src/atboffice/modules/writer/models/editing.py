# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraph-level text edits shared by the caret controller and Quire's commands.

These functions change the document model only; the caller moves the caret,
records undo and relays out.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    all_paragraphs,
    ilen,
    info,
    plen,
    ptext,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties


def insert_text_in_paragraph(
    p: Paragraph,
    offset: int,
    text: str,
    r_pr: RunProperties | None = None,
) -> None:
    """Insert text at the specified character offset within paragraph runs."""
    if not text:
        return

    if not p.runs:
        chosen_pr = copy.deepcopy(r_pr if r_pr is not None else p.r_pr)
        p.runs.append(TextItem(text, chosen_pr))
        return

    cur_offset = 0
    inserted = False
    for i, it in enumerate(p.runs):
        item_len = ilen(it)
        if cur_offset <= offset <= cur_offset + item_len:
            if it.t == "text":
                local_off = offset - cur_offset
                txt = getattr(it, "text", "")
                if r_pr is not None and it.r_pr != r_pr:
                    new_item = TextItem(text, copy.deepcopy(r_pr))
                    if local_off == 0:
                        p.runs.insert(i, new_item)
                    elif local_off == len(txt):
                        p.runs.insert(i + 1, new_item)
                    else:
                        left = TextItem(txt[:local_off], copy.deepcopy(it.r_pr))
                        right = TextItem(txt[local_off:], copy.deepcopy(it.r_pr))
                        p.runs[i : i + 1] = [left, new_item, right]
                else:
                    it.text = txt[:local_off] + text + txt[local_off:]
                inserted = True
                break
            if offset == cur_offset:
                # Insert before non-text run
                chosen_pr = copy.deepcopy(r_pr if r_pr is not None else it.r_pr)
                p.runs.insert(i, TextItem(text, chosen_pr))
                inserted = True
                break
        cur_offset += item_len

    if not inserted:
        # Append to the end
        if p.runs and p.runs[-1].t == "text" and (r_pr is None or p.runs[-1].r_pr == r_pr):
            p.runs[-1].text += text
        else:
            chosen_pr = copy.deepcopy(
                r_pr if r_pr is not None else (p.runs[-1].r_pr if p.runs else p.r_pr)
            )
            p.runs.append(TextItem(text, chosen_pr))


def delete_range_in_paragraph(p: Paragraph, start_off: int, end_off: int) -> None:
    """Delete characters from start_off to end_off in a paragraph."""
    if start_off >= end_off:
        return

    cur_offset = 0
    new_runs = []
    for it in p.runs:
        item_len = ilen(it)
        item_start = cur_offset
        item_end = cur_offset + item_len

        # Check overlap with [start_off, end_off]
        if item_end <= start_off or item_start >= end_off:
            new_runs.append(it)
        else:
            if it.t == "text":
                txt = getattr(it, "text", "")
                # Retain portions outside [start_off, end_off]
                left_cut = max(0, start_off - item_start)
                right_cut = max(0, min(item_len, end_off - item_start))
                remaining = txt[:left_cut] + txt[right_cut:]
                if remaining:
                    it.text = remaining
                    new_runs.append(it)
            else:
                # Non-text run falling within delete range is deleted
                pass
        cur_offset += item_len

    p.runs = new_runs


def track_delete_in_paragraph(
    p: Paragraph, start_off: int, end_off: int, stamp: RevisionStamp
) -> int:
    """Delete ``[start_off, end_off)`` with Track Changes on; return characters removed.

    Text the same author inserted is removed for real (as in Word); everything else
    stays in the paragraph marked ``del_rev`` so it shows struck through and can be
    accepted or rejected.
    """
    if start_off >= end_off:
        return 0
    out: list[Any] = []
    removed = 0
    pos = 0
    for it in p.runs:
        n = ilen(it)
        s, e = pos, pos + n
        pos = e
        if n == 0 or e <= start_off or s >= end_off:
            out.append(it)
            continue
        a, b = max(s, start_off) - s, min(e, end_off) - s
        pieces: list[tuple[Any, bool]] = []
        if it.t == "text":
            text = it.text
            if a > 0:
                pieces.append((TextItem(text[:a], copy.deepcopy(it.r_pr)), False))
            pieces.append((TextItem(text[a:b], copy.deepcopy(it.r_pr)), True))
            if b < len(text):
                pieces.append((TextItem(text[b:], copy.deepcopy(it.r_pr)), False))
        else:
            pieces.append((it, True))
        for piece, inside in pieces:
            if not inside:
                out.append(piece)
                continue
            rp = piece.r_pr
            if rp is not None and rp.ins is not None and rp.ins.author == stamp.author:
                removed += ilen(piece)  # undoing one's own insertion
                continue
            if rp is None:
                rp = piece.r_pr = RunProperties()
            if rp.del_rev is None:
                rp.del_rev = copy.deepcopy(stamp)
            out.append(piece)
    p.runs = out
    return removed


def split_paragraph(p: Paragraph, offset: int) -> Paragraph:
    """Split a paragraph at character offset, returning the new second paragraph."""
    p2 = Paragraph(p_pr=copy.deepcopy(p.p_pr), r_pr=copy.deepcopy(p.r_pr))
    cur_offset = 0
    p1_runs = []
    p2_runs = []

    for it in p.runs:
        item_len = ilen(it)
        item_start = cur_offset
        item_end = cur_offset + item_len

        if item_end <= offset:
            p1_runs.append(it)
        elif item_start >= offset:
            p2_runs.append(it)
        else:
            # Boundary falls inside item
            if it.t == "text":
                txt = getattr(it, "text", "")
                split_at = offset - item_start
                it1 = copy.deepcopy(it)
                it1.text = txt[:split_at]
                it2 = copy.deepcopy(it)
                it2.text = txt[split_at:]
                if it1.text:
                    p1_runs.append(it1)
                if it2.text:
                    p2_runs.append(it2)
            else:
                p2_runs.append(it)
        cur_offset += item_len

    p.runs = p1_runs
    p2.runs = p2_runs
    return p2


def _story_paras(doc: Document, pid: int) -> list[Paragraph]:
    inf = info(doc, pid)
    story = inf.get("story") if inf else None
    return story.paras if story is not None else all_paragraphs(doc)


def delete_span(doc: Document, start: DocPos, end: DocPos) -> bool:
    """Delete the text from ``start`` to ``end`` (in reading order), joining paragraphs.

    Paragraphs in one container are merged and the blocks between them removed
    (tables included). Across containers (a table boundary or two cells) the
    paragraphs in between are emptied in cells and removed from the main
    story. Returns False when either end names no paragraph.
    """
    p_start = info(doc, start.para_id)
    p_end = info(doc, end.para_id)
    if not p_start or not p_end or "p" not in p_start or "p" not in p_end:
        return False
    ps: Paragraph = p_start["p"]
    pe: Paragraph = p_end["p"]
    if start.para_id == end.para_id:
        delete_range_in_paragraph(ps, start.offset, end.offset)
        return True
    delete_range_in_paragraph(ps, start.offset, plen(ps))
    delete_range_in_paragraph(pe, 0, end.offset)

    inf_s = info(doc, ps.id)
    inf_e = info(doc, pe.id)
    paras = _story_paras(doc, ps.id)
    idx_s = ps._o
    idx_e = pe._o

    if inf_s is not None and inf_e is not None and inf_s.get("cont") is inf_e.get("cont"):
        ps.runs.extend(pe.runs)
        cont = inf_s["cont"]
        blocks = cont.blocks
        i_s = next((i for i, b in enumerate(blocks) if b is ps), None)
        i_e = next((i for i, b in enumerate(blocks) if b is pe), None)
        if i_s is not None and i_e is not None and i_s < i_e:
            # Tables between the two paragraphs are inside the selection (#573).
            cont.blocks = blocks[: i_s + 1] + blocks[i_e + 1 :]
        else:
            remove_ids = {paras[k].id for k in range(min(idx_s + 1, idx_e), idx_e + 1)}
            cont.blocks = [
                b for b in cont.blocks if not (isinstance(b, Paragraph) and b.id in remove_ids)
            ]
    else:
        # Cross-container (e.g. table boundary or cross-cell): clear intermediate cells
        # without removing cell paragraphs; remove spanned main-story paragraphs.
        main_remove_ids: set[int] = set()
        for k in range(idx_s + 1, idx_e):
            mid_p = paras[k]
            mid_inf = info(doc, mid_p.id)
            if mid_inf and mid_inf.get("cont") is doc.main:
                main_remove_ids.add(mid_p.id)
            else:
                mid_p.runs = []
        if main_remove_ids:
            kept: list[Any] = []
            for b in doc.main.blocks:
                if isinstance(b, Paragraph) and b.id in main_remove_ids:
                    if not (kept and isinstance(kept[-1], Table)):
                        continue
                    # Word keeps a paragraph between two tables, and after the last one.
                    b.runs = []
                elif isinstance(b, Paragraph) and kept and kept[-1].id in main_remove_ids:
                    kept.pop()  # this paragraph follows the table instead
                kept.append(b)
            doc.main.blocks = kept
    return True


def revision_stamp(author: str | None = None) -> RevisionStamp:
    """Author and minute of a new revision (equal stamps merge into one revision)."""
    import datetime as _dt

    now = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:00Z")
    return RevisionStamp(author=author or "User", date=now)


def is_tracking(doc: Document) -> bool:
    """True when Track Changes records edits as revisions."""
    return bool(doc.settings.get("track", False))


def track_delete_span(doc: Document, start: DocPos, end: DocPos, stamp: RevisionStamp) -> bool:
    """Mark ``start``..``end`` deleted as a tracked revision (see ``track_delete_in_paragraph``)."""
    ps_inf = info(doc, start.para_id)
    pe_inf = info(doc, end.para_id)
    if not ps_inf or not pe_inf or "p" not in ps_inf or "p" not in pe_inf:
        return False
    p_start: Paragraph = ps_inf["p"]
    p_end: Paragraph = pe_inf["p"]
    paras = _story_paras(doc, p_start.id)
    span = paras[p_start._o : p_end._o + 1] if p_start._o <= p_end._o else [p_start]
    for para in span:
        s = start.offset if para is p_start else 0
        e = end.offset if para is p_end else plen(para)
        track_delete_in_paragraph(para, s, e, stamp)
        if para is not p_end:
            para.mark_del = copy.deepcopy(stamp)
    return True


def replace_in_paragraph(p: Paragraph, start: int, end: int, text: str) -> bool:
    """Replace ``start``..``end`` of ``p`` with ``text`` in the formatting there."""
    delete_range_in_paragraph(p, start, end)
    insert_text_in_paragraph(p, start, text)
    return True


def replace_word_everywhere(doc: Document, word: str, replacement: str) -> bool:
    """Replace every whole-word ``word`` in the main text; True if any was replaced.

    Replaces right to left in each paragraph so earlier offsets stay valid, and
    never rescans a replacement (it may contain the word itself).
    """
    pattern = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
    changed = False
    for p in all_paragraphs(doc):
        for m in reversed(list(pattern.finditer(ptext(p)))):
            replace_in_paragraph(p, m.start(), m.end(), replacement)
            changed = True
    return changed
