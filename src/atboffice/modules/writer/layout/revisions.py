# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Track Changes display: inline markup for insertions, deletions and formatting changes.

The Reviewing toolbar's Display for Review mode is kept in ``doc.settings``:

* ``final_markup`` – insertions underlined, deletions struck through, both in the
  author's colour; formatting changes shown in the author's colour.
* ``final`` – the document as if every change were accepted (deletions hidden).
* ``original_markup`` – the original text with the changes marked: deletions shown
  plain, insertions struck through in the author's colour.
* ``original`` – as if every change were rejected (insertions hidden).

``showInsDel`` (Show > Insertions and Deletions) turns the inline markup off without
changing which text is visible.
"""

from __future__ import annotations

import dataclasses
import logging
import zlib
from typing import Any

# Word 2003 "By author" colours, as #RRGGBB so the painter can use them (#758: without
# the "#" QColor rejected them and every revision was drawn black).
AUTHOR_COLORS = [
    "#C00000",
    "#008080",
    "#0000FF",
    "#7030A0",
    "#C55A11",
    "#00B0F0",
    "#FF00FF",
    "#806000",
]

HIDE = "hide"

logger = logging.getLogger(__name__)

#: Word's Track Moves colour: moved text is green, struck or underlined twice.
MOVE_COLOR = "#008000"

#: Word's pink behind the cells of a table row removed by a tracked deletion (#1174).
DELETED_ROW_TINT = "#FBE4E6"


def mode(doc: Any) -> str:
    settings = getattr(doc, "settings", None) or {}
    value = settings.get("revisionView", "final_markup")
    return (
        value
        if value in ("final_markup", "final", "original_markup", "original")
        else "final_markup"
    )


def author_color(stamp: Any, doc: Any = None) -> str:
    """The "By author" colour of ``stamp``'s author.

    With ``doc``, authors take the colours in name order, as Word 2010 assigns them
    (the first reviewer red, the next teal, ...) (#758); without it the colour comes
    from a hash of the name.
    """
    author = str(getattr(stamp, "author", "") or "Author")
    if doc is not None:
        authors = _revision_authors(doc, author)
        if author in authors:
            return AUTHOR_COLORS[authors.index(author) % len(AUTHOR_COLORS)]
    return AUTHOR_COLORS[zlib.crc32(author.encode("utf-8")) % len(AUTHOR_COLORS)]


def _revision_authors(doc: Any, needed: str) -> list[str]:
    """Revision authors of ``doc`` in name order, rescanned when ``needed`` is missing."""
    cached = getattr(doc, "_revision_authors", None)
    if isinstance(cached, list) and needed in cached:
        return cached
    names: set[str] = {needed}

    def stamp_author(st: Any) -> None:
        if st is not None:
            names.add(str(getattr(st, "author", "") or "Author"))

    def walk(blocks: Any) -> None:
        for block in blocks or []:
            stamp_author(getattr(block, "mark_ins", None))
            stamp_author(getattr(block, "mark_del", None))
            for item in getattr(block, "runs", []) or []:
                r_pr = getattr(item, "r_pr", None)
                for attr in ("ins", "del_rev", "chg"):
                    stamp_author(getattr(r_pr, attr, None))
            for row in getattr(block, "rows", []) or []:
                stamp_author(row.tr_pr.ins)
                stamp_author(row.tr_pr.del_rev)
                for cell in getattr(row, "cells", []) or []:
                    walk(getattr(cell, "blocks", []))

    walk(getattr(getattr(doc, "main", None), "blocks", []))
    for story in (getattr(doc, "hf", None) or {}).values():
        walk(getattr(story, "blocks", []))
    ordered = sorted(names, key=str.casefold)
    try:
        doc._revision_authors = ordered
    except AttributeError:
        logger.debug("Cannot cache revision authors on %r", type(doc).__name__)
    return ordered


def apply(doc: Any, item: Any, r_pr: Any) -> Any:
    """Resolved run properties to draw ``item`` with, or ``HIDE`` when it is not shown."""
    src = getattr(item, "r_pr", None)
    ins = getattr(src, "ins", None) or getattr(r_pr, "ins", None)
    dele = getattr(src, "del_rev", None) or getattr(r_pr, "del_rev", None)
    chg = getattr(src, "chg", None) or getattr(r_pr, "chg", None)
    if not (ins or dele or chg):
        return r_pr
    view = mode(doc)
    if dele and view == "final":
        return HIDE
    if ins and view == "original":
        return HIDE
    settings = getattr(doc, "settings", None) or {}
    if not settings.get("showInsDel", True) or view in ("final", "original"):
        return r_pr
    if dele:
        if view == "original_markup":
            return r_pr  # the original text, unmarked
        if getattr(dele, "move", False):
            return dataclasses.replace(r_pr, dstrike=True, strike=False, color=MOVE_COLOR)
        return dataclasses.replace(r_pr, strike=True, color=author_color(dele, doc))
    if ins:
        if view == "original_markup":
            return dataclasses.replace(r_pr, strike=True, color=author_color(ins, doc))
        if getattr(ins, "move", False):
            return dataclasses.replace(r_pr, u="double", u_color=None, color=MOVE_COLOR)
        return dataclasses.replace(r_pr, u="single", u_color=None, color=author_color(ins, doc))
    if chg and settings.get("showFormatting", True) and view != "final_markup":
        # In Final Showing Markup the change is listed in a balloon and the text keeps
        # its own colour, as in Word 2010 (#758).
        return dataclasses.replace(r_pr, color=author_color(chg, doc))
    return r_pr


def _all_text_runs(p: Any, attr: str) -> bool:
    texts = [r for r in getattr(p, "runs", []) if getattr(r, "text", "")]
    return bool(texts) and all(getattr(getattr(r, "r_pr", None), attr, None) for r in texts)


def paragraph_deleted(p: Any) -> bool:
    """True for a paragraph removed by a tracked deletion: its mark and all its text."""
    return getattr(p, "mark_del", None) is not None and _all_text_runs(p, "del_rev")


def paragraph_inserted(p: Any) -> bool:
    """True for a paragraph added by a tracked insertion: its mark and all its text."""
    return getattr(p, "mark_ins", None) is not None and _all_text_runs(p, "ins")


def counts_in_numbering(doc: Any, p: Any) -> bool:
    """Whether ``p`` takes a list number in the current Display for Review view.

    Word numbers the final document in the Final views (a deleted item keeps its old
    number but the items after it close up) and the original one in the Original
    views (#758).
    """
    view = mode(doc)
    if view in ("final_markup", "final"):
        return not paragraph_deleted(p)
    return not paragraph_inserted(p)


def label_markup(doc: Any, p: Any) -> tuple[str | None, bool, bool]:
    """``(colour, underline, strike)`` for a list number on a revised paragraph."""
    settings = getattr(doc, "settings", None) or {}
    view = mode(doc)
    if view in ("final", "original") or not settings.get("showInsDel", True):
        return None, False, False
    if getattr(p, "mark_del", None) is not None and paragraph_deleted(p):
        return _stamp_color(p.mark_del, doc), False, view == "final_markup"
    if getattr(p, "mark_ins", None) is not None:
        return _stamp_color(p.mark_ins, doc), view == "final_markup", view == "original_markup"
    return None, False, False


def row_tint(doc: Any, row: Any) -> str | None:
    """Fill for the unshaded cells of ``row`` when its tracked deletion is shown."""
    settings = getattr(doc, "settings", None) or {}
    if mode(doc) != "final_markup" or not settings.get("showInsDel", True):
        return None  # as for text, which is not struck through in these views
    return DELETED_ROW_TINT if row.tr_pr.del_rev is not None else None


def _stamp_color(stamp: Any, doc: Any = None) -> str:
    return MOVE_COLOR if getattr(stamp, "move", False) else author_color(stamp, doc)


def format_change_parts(old: dict[str, Any], r_pr: Any) -> list[str]:
    """Chinese source phrases for what a tracked formatting change did, as Word lists them.

    ``old`` is the run's formatting before the change (``RevisionStamp.old``).
    """
    parts: list[str] = []
    if bool(getattr(r_pr, "b", False)) != bool(old.get("b", False)):
        parts.append("加粗" if r_pr.b else "非加粗")
    if bool(getattr(r_pr, "i", False)) != bool(old.get("i", False)):
        parts.append("倾斜" if r_pr.i else "非倾斜")
    new_u = getattr(r_pr, "u", "none") or "none"
    if new_u != (old.get("u") or "none"):
        parts.append("下划线" if new_u != "none" else "无下划线")
    if bool(getattr(r_pr, "strike", False)) != bool(old.get("strike", False)):
        parts.append("删除线")
    if "color" in old and old.get("color") != getattr(r_pr, "color", None):
        parts.append("字体颜色")
    if "sz" in old and old.get("sz") != getattr(r_pr, "sz", None):
        parts.append("字号")
    if "font" in old and old.get("font") != getattr(r_pr, "font", None):
        parts.append("字体")
    return parts


def shows_format_balloons(doc: Any) -> bool:
    """Formatting changes are listed in balloons in Final Showing Markup, as in Word 2010."""
    settings = getattr(doc, "settings", None) or {}
    return mode(doc) == "final_markup" and bool(settings.get("showFormatting", True))


def has_format_changes(doc: Any) -> bool:
    """True when the main story has a tracked formatting change on a run."""
    main = getattr(doc, "main", None)
    for block in getattr(main, "blocks", []) or []:
        for item in getattr(block, "runs", []) or []:
            if getattr(getattr(item, "r_pr", None), "chg", None) is not None:
                return True
    return False
