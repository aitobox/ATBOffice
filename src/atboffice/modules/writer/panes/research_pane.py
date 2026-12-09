# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire Research and Offline WordNet Thesaurus task pane delegating to SuiteResearchPane."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QWidget

from atboffice.core.i18n import safe_tr
from atboffice.modules.common.research_pane import (
    ResearchHostAdapter,
    ResearchSearchHit,
    SuiteResearchPane,
)
from atboffice.modules.common.thesaurus import ThesaurusEngine
from atboffice.modules.writer.models.document import (
    Paragraph,
    all_paragraphs,
    plen,
    ptext,
    reindex,
)
from atboffice.modules.writer.views.caret_controller import (
    DocPos,
    Selection,
    delete_range_in_paragraph,
    insert_text_in_paragraph,
)

_WORD_RE = re.compile(r"\w+")


class ResearchTaskPane(SuiteResearchPane):
    """Quire wrapper around shared ``SuiteResearchPane`` wired to Writer CanvasView."""

    def __init__(
        self,
        canvas_getter: Callable[[], Any] | None = None,
        engine: ThesaurusEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self._canvas_getter = canvas_getter
        adapter = ResearchHostAdapter(
            get_selection_text=self._selection_text,
            insert_text=self.insert_word,
            search_items=self._search_document_items,
            scope_label="搜索本文档",
            scope_heading="本文档",
            no_matches_label="在此文档中未找到该文字。",
        )
        super().__init__(adapter=adapter, engine=engine, parent=parent)

    def _canvas(self) -> Any | None:
        return self._canvas_getter() if self._canvas_getter is not None else None

    def _selection_text(self) -> str:
        canvas = self._canvas()
        if canvas is None:
            return ""
        ctl = canvas.controller
        sel = ctl.get_selected_text().strip()
        if sel:
            return sel.splitlines()[0].strip()
        p = ctl._paragraph_by_id(ctl.pos.para_id)
        if p is None:
            return ""
        txt = ptext(p)
        off = ctl.pos.offset
        for m in _WORD_RE.finditer(txt):
            if m.start() <= off <= m.end():
                return m.group(0)
        return ""

    def insert_word(self, word: str) -> bool:
        """Replace active selection or word under caret with ``word`` (undoable)."""
        self.insert_requested.emit(word)
        canvas = self._canvas()
        if canvas is None or not getattr(canvas, "doc", None):
            return False

        ctl = canvas.controller
        p = ctl._paragraph_by_id(ctl.pos.para_id)
        if p is None:
            return False

        if ctl.selection.is_collapsed:
            txt = ptext(p)
            off = ctl.pos.offset
            for m in _WORD_RE.finditer(txt):
                if m.start() <= off <= m.end():
                    ctl.selection = Selection(DocPos(p.id, m.start()), DocPos(p.id, m.end()))
                    ctl.pos = ctl.selection.focus
                    break

        start, end = ctl.selection.ordered_range(canvas.doc)

        def _mutate() -> bool:
            p_start = ctl._paragraph_by_id(start.para_id)
            p_end = ctl._paragraph_by_id(end.para_id)
            if p_start is None or p_end is None:
                return False
            if start.para_id == end.para_id:
                delete_range_in_paragraph(p_start, start.offset, end.offset)
            else:
                delete_range_in_paragraph(p_start, start.offset, plen(p_start))
                delete_range_in_paragraph(p_end, 0, end.offset)
                paras = all_paragraphs(canvas.doc)
                remove_ids = {
                    paras[k].id for k in range(min(p_start._o + 1, p_end._o), p_end._o + 1)
                }
                p_start.runs.extend(p_end.runs)
                canvas.doc.main.blocks = [
                    b
                    for b in canvas.doc.main.blocks
                    if not (isinstance(b, Paragraph) and b.id in remove_ids)
                ]
                reindex(canvas.doc)
            insert_text_in_paragraph(p_start, start.offset, word)
            new_pos = DocPos(p_start.id, start.offset + len(word))
            ctl.pos = new_pos
            ctl.selection = Selection(new_pos, new_pos)
            return True

        res = canvas.run_undoable(_mutate, safe_tr("插入同义词"))
        if res is False:
            return False
        win = self.window()
        if hasattr(win, "set_modified"):
            win.set_modified(True)
        canvas.viewport().update()
        return True

    def _search_document_items(self, text: str, limit: int) -> list[ResearchSearchHit]:
        canvas = self._canvas()
        doc = getattr(canvas, "doc", None)
        if canvas is None or doc is None:
            return []

        reindex(doc)
        needle = text.lower()
        hits: list[ResearchSearchHit] = []
        for p in all_paragraphs(doc):
            txt = ptext(p)
            low = txt.lower()
            idx = low.find(needle)
            while idx >= 0 and len(hits) < limit:
                start_off = idx
                end_off = idx + len(needle)
                pre = ("…" if start_off > 30 else "") + txt[max(0, start_off - 30) : start_off]
                post = txt[end_off : end_off + 40] + ("…" if len(txt) > end_off + 40 else "")
                snippet = f"{pre}[{txt[start_off:end_off]}]{post}".replace("\t", " ")
                hits.append(
                    ResearchSearchHit(
                        label=snippet,
                        navigate=lambda pid=p.id, a=start_off, b=end_off: self._goto_match(
                            pid, a, b
                        ),
                    )
                )
                idx = low.find(needle, end_off)
            if len(hits) >= limit:
                break
        return hits

    def _goto_match(self, para_id: int, start_off: int, end_off: int) -> None:
        canvas = self._canvas()
        if canvas is None:
            return
        ctl = canvas.controller
        ctl.set_pos(DocPos(para_id, start_off), extend_selection=False)
        ctl.set_pos(DocPos(para_id, end_off), extend_selection=True)
        canvas.scroll_to_caret()
        canvas.viewport().update()
