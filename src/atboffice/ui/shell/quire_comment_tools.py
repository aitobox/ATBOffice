# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's Review > Comments: delete the comment at the caret, previous and next."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QMenu

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.document import ilen
from atboffice.modules.writer.models.position import DocPos
from atboffice.ui.components.object_menus import action_menu
from atboffice.ui.shell.quire_layout_tools import register

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: A place in the text: paragraph number and offset.
_Place = tuple[int, int]


def comment_ranges(doc: Any) -> list[tuple[str, _Place, _Place]]:
    """Each comment's id and the ends of its text, in reading order; replies are left out."""
    starts: dict[str, _Place] = {}
    ends: dict[str, _Place] = {}
    for number, para in enumerate(doc.all_paras()):
        offset = 0
        for item in para.runs:
            kind, cid = getattr(item, "t", ""), str(getattr(item, "comment_id", ""))
            if kind == "cs":
                starts[cid] = (number, offset)
            elif kind in ("ce", "cref"):
                starts.setdefault(cid, (number, offset))
                ends.setdefault(cid, (number, offset))
            offset += ilen(item)
    found = [
        (cid, start, ends.get(cid, start))
        for cid, start in starts.items()
        if cid in doc.comments and not getattr(doc.comments[cid], "parent", None)
    ]
    return sorted(found, key=lambda c: c[1:])


def _caret(window: QuireWindow) -> _Place:
    canvas = window.writer_view.canvas_view
    pos = canvas.controller.pos
    order = [p.id for p in canvas.doc.all_paras()]
    return (order.index(pos.para_id) if pos.para_id in order else 0, pos.offset)


def current_comment(window: QuireWindow) -> str | None:
    """The comment the caret is in; the innermost where they overlap."""
    here = _caret(window)
    around = [c for c in comment_ranges(window.writer_view.canvas_view.doc) if c[1] <= here <= c[2]]
    return around[-1][0] if around else None


def delete_comment(window: QuireWindow) -> Any:
    """Delete the comment at the caret, with its replies."""
    comment = current_comment(window)
    if comment is None:
        window.statusBar().showMessage(safe_tr("请先将光标移到批注中"), 5000)
        return None
    return window.run_command("quire.review.delete_comment", {"comment_id": comment})


def go_to_comment(window: QuireWindow, step: int) -> bool:
    """Put the caret at the next (``step`` 1) or previous (-1) comment, round the end."""
    canvas = window.writer_view.canvas_view
    places = [start for _cid, start, _end in comment_ranges(canvas.doc)]
    if not places:
        window.statusBar().showMessage(safe_tr("文档中没有批注"), 5000)
        return False
    here = _caret(window)
    if step > 0:
        target = next((p for p in places if p > here), places[0])
    else:
        target = next((p for p in reversed(places) if p < here), places[-1])
    paragraph = list(canvas.doc.all_paras())[target[0]]
    canvas.controller.set_pos(DocPos(paragraph.id, target[1]), extend_selection=False)
    canvas.scroll_to_caret()
    canvas.viewport().update()
    return True


def delete_menu(window: QuireWindow) -> QMenu:
    """The arrow of Delete: this comment, or every one."""
    ids = ("commentDelete", "rev_delete_all_comments")
    return action_menu(window, window.action_registry, ids)


def install_comment_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``, as Lectern names them."""
    for aid, label, tip, icon, run in (
        ("commentDelete", "删除批注", "删除所选批注", "delete", lambda: delete_comment(window)),
        (
            "commentPrevious",
            "上一条",
            "定位到上一条批注",
            "prevChange",
            lambda: go_to_comment(window, -1),
        ),
        (
            "commentNext",
            "下一条",
            "定位到下一条批注",
            "nextChange",
            lambda: go_to_comment(window, 1),
        ),
    ):
        register(window, aid, label, run, icon, tip=tip)
