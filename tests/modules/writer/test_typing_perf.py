# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests and benchmarks for Phase 2 typing & editing performance in Quire."""

from __future__ import annotations

import copy
import time
import types
from typing import Any

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from atboffice.modules.writer.layout.pagination import PaginationResult, paginate_document
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
    all_paragraphs,
    plen,
    ptext,
    reindex,
)
from atboffice.modules.writer.view import WriterView
from atboffice.modules.writer.views import caret_controller as cc_mod
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import (
    CaretController,
    DocPos,
    Selection,
)
from atboffice.modules.writer.views.view_modes import ViewMode


def _make_multipage_doc(num_paras: int = 120, *, include_table: bool = True) -> Document:
    """Build a multi-page Document with body paragraphs and optional tables."""
    doc = Document()
    doc.main.blocks.clear()
    for i in range(num_paras):
        p = Paragraph()
        p.runs.append(
            TextItem(
                f"Paragraph {i:03d}: The quick brown fox jumps over the lazy dog "
                "across several lines to ensure reliable multi-page layout."
            )
        )
        doc.main.blocks.append(p)
        if include_table and i == num_paras // 2:
            rows = []
            for r in range(4):
                cells = []
                for c in range(3):
                    cp = Paragraph(runs=[TextItem(f"Cell R{r}C{c} sample text")])
                    cells.append(Cell(blocks=[cp]))
                rows.append(Row(cells=cells))
            doc.main.blocks.append(Table(rows=rows, grid=[120.0, 120.0, 120.0]))
    reindex(doc)
    return doc


def _brute_force_pos_to_canvas(
    pag: PaginationResult,
    pos: DocPos,
) -> tuple[int, QPointF, float]:
    """Reference O(N pages) scan matching original pos_to_canvas semantics."""
    from atboffice.modules.writer.layout.portions import measure_text_width
    from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs

    target_pid = pos.para_id
    target_off = pos.offset
    last_fallback: tuple[int, QPointF, float] | None = None
    for p_idx, page in enumerate(pag.pages):
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    if frag.paragraph is None:
                        if frag.table_layout is not None:
                            tl = frag.table_layout
                            frag_x = page.body_left + col.left
                            frag_y = page.body_top + col.top + frag.top
                            for block, playout, p_top, cell_inner_x in iter_table_paragraphs(
                                tl, frag_x + tl.x, frag_y
                            ):
                                if block.id == target_pid:
                                    for line in playout.lines:
                                        line_y = p_top + line.top
                                        line_h = max(line.height, 14.0)
                                        if not line.portions:
                                            return (
                                                p_idx,
                                                QPointF(cell_inner_x + line.indent_left, line_y),
                                                line_h,
                                            )
                                        l_start = line.portions[0].char_offset
                                        l_end = (
                                            line.portions[-1].char_offset + line.portions[-1].length
                                        )
                                        is_exact = l_start <= target_off <= l_end
                                        if is_exact or line is playout.lines[-1]:
                                            x = cell_inner_x + line.indent_left
                                            for po in line.portions:
                                                if target_off >= po.char_offset + po.length:
                                                    x += po.width
                                                else:
                                                    sub = max(0, target_off - po.char_offset)
                                                    x += measure_text_width(
                                                        po.text[:sub],
                                                        po.font_size,
                                                        po.font_family,
                                                        bold=getattr(po, "bold", False),
                                                        italic=getattr(po, "italic", False),
                                                    )
                                                    break
                                            if is_exact:
                                                return p_idx, QPointF(x, line_y), line_h
                                            last_fallback = (p_idx, QPointF(x, line_y), line_h)
                        continue
                    if frag.paragraph.id != target_pid:
                        continue
                    cur_line_top = page.body_top + col.top + frag.top
                    for line in frag.lines:
                        line_y = cur_line_top + line.top
                        line_h = max(line.height, 14.0)
                        if not line.portions:
                            return (
                                p_idx,
                                QPointF(page.body_left + col.left + line.indent_left, line_y),
                                line_h,
                            )
                        l_start = line.portions[0].char_offset
                        l_end = line.portions[-1].char_offset + line.portions[-1].length
                        is_exact = l_start <= target_off <= l_end
                        if is_exact or line is frag.lines[-1]:
                            x = page.body_left + col.left + line.indent_left
                            for po in line.portions:
                                po_start = po.char_offset
                                po_end = po_start + po.length
                                if target_off >= po_end:
                                    x += po.width
                                else:
                                    sub = max(0, target_off - po_start)
                                    x += measure_text_width(
                                        po.text[:sub], po.font_size, po.font_family
                                    )
                                    break
                            if is_exact:
                                return p_idx, QPointF(x, line_y), line_h
                            last_fallback = (p_idx, QPointF(x, line_y), line_h)
    if last_fallback is not None:
        return last_fallback
    p0 = pag.pages[0]
    return 0, QPointF(p0.body_left, p0.body_top), 15.6


class TestIncrementalRepaginateContract:
    """Verify CaretController skips reindex and forwards prev_result/dirty_para_ids."""

    def test_in_paragraph_edits_use_incremental_path(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p1 = Paragraph(runs=[TextItem("Hello world")])
        p2 = Paragraph(runs=[TextItem("Second paragraph")])
        doc.main.blocks.extend([p1, p2])
        reindex(doc)
        pag = paginate_document(doc)
        ctl = CaretController(doc, pag)

        reindex_calls: list[int] = []
        orig_reindex = cc_mod.reindex

        def spy_reindex(d: Document) -> Any:
            reindex_calls.append(1)
            return orig_reindex(d)

        pag_calls: list[dict[str, Any]] = []
        orig_paginate = paginate_document

        def incremental_paginate(
            d: Document,
            max_passes: int = 4,
            *,
            prev_result: PaginationResult | None = None,
            dirty_para_ids: set[int] | None = None,
        ) -> PaginationResult:
            pag_calls.append(
                {
                    "prev_result": prev_result,
                    "dirty_para_ids": set(dirty_para_ids) if dirty_para_ids else None,
                }
            )
            return orig_paginate(d, max_passes=max_passes)

        monkeypatch.setattr(cc_mod, "reindex", spy_reindex)
        monkeypatch.setattr(cc_mod, "paginate_document", incremental_paginate)

        # 1. insert_text within paragraph -> no reindex, passes prev_result & dirty_para_ids
        ctl.set_pos(DocPos(p1.id, 5))
        prev = ctl.pagination
        ctl.insert_text("!")
        assert reindex_calls == []
        assert pag_calls[-1]["prev_result"] is prev
        assert pag_calls[-1]["dirty_para_ids"] == {p1.id}
        assert ptext(p1) == "Hello! world"

        # 2. delete_backspace within paragraph (offset > 0) -> incremental
        prev = ctl.pagination
        ctl.delete_backspace()
        assert reindex_calls == []
        assert pag_calls[-1]["prev_result"] is prev
        assert pag_calls[-1]["dirty_para_ids"] == {p1.id}
        assert ptext(p1) == "Hello world"

        # 3. delete_forward within paragraph (offset < plen) -> incremental
        prev = ctl.pagination
        ctl.delete_forward()
        assert reindex_calls == []
        assert pag_calls[-1]["prev_result"] is prev
        assert pag_calls[-1]["dirty_para_ids"] == {p1.id}
        assert ptext(p1) == "Helloworld"

        # 4. single-paragraph delete_selection -> incremental
        ctl.selection = Selection(DocPos(p1.id, 0), DocPos(p1.id, 5))
        ctl.pos = DocPos(p1.id, 5)
        prev = ctl.pagination
        assert ctl.delete_selection() is True
        assert reindex_calls == []
        assert pag_calls[-1]["prev_result"] is prev
        assert pag_calls[-1]["dirty_para_ids"] == {p1.id}
        assert ptext(p1) == "world"

        # 5. insert_paragraph_break (structural) -> calls reindex, no prev_result
        ctl.set_pos(DocPos(p1.id, 2))
        ctl.insert_paragraph_break()
        assert len(reindex_calls) == 1
        assert pag_calls[-1]["prev_result"] is None
        assert pag_calls[-1]["dirty_para_ids"] is None

        # 6. delete_backspace at offset 0 (merge, structural) -> calls reindex
        ctl.delete_backspace()
        assert len(reindex_calls) == 2
        assert pag_calls[-1]["prev_result"] is None

        # 7. delete_forward at end of paragraph (merge, structural) -> calls reindex
        ctl.set_pos(DocPos(p1.id, plen(p1)))
        ctl.delete_forward()
        assert len(reindex_calls) == 3
        assert pag_calls[-1]["prev_result"] is None
        assert len(all_paragraphs(doc)) == 1
        assert ptext(p1) == "worldSecond paragraph"

    def test_non_structural_reindexes_if_doc_index_dirty(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p = Paragraph(runs=[TextItem("abc")])
        doc.main.blocks.append(p)
        reindex(doc)
        ctl = CaretController(doc, paginate_document(doc))

        reindex_calls: list[int] = []
        orig_reindex = cc_mod.reindex

        def spy_reindex(d: Document) -> Any:
            reindex_calls.append(1)
            return orig_reindex(d)

        monkeypatch.setattr(cc_mod, "reindex", spy_reindex)

        doc._idx_dirty = True
        ctl.repaginate_and_refresh(dirty_para_ids={p.id}, structural=False)
        assert len(reindex_calls) == 1
        assert not doc._idx_dirty

    def test_legacy_one_arg_paginate_document_fallback(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p = Paragraph(runs=[TextItem("hello")])
        doc.main.blocks.append(p)
        reindex(doc)
        ctl = CaretController(doc, paginate_document(doc))

        calls: list[Document] = []
        orig_paginate = paginate_document

        def legacy_paginate(d: Document) -> PaginationResult:
            calls.append(d)
            return orig_paginate(d)

        monkeypatch.setattr(cc_mod, "paginate_document", legacy_paginate)
        ctl.set_pos(DocPos(p.id, 5))
        ctl.insert_text(" world")
        assert len(calls) == 1
        assert ptext(p) == "hello world"


class TestIndexedPosToCanvasAndCanvasToPos:
    """Verify O(1) pos_to_canvas parity, incremental index updates, and PaginationResult hook."""

    def test_pos_to_canvas_matches_reference_across_multipage_and_tables(
        self, qapp: QApplication
    ) -> None:
        doc = _make_multipage_doc(num_paras=100, include_table=True)
        # Add a very long paragraph likely to split across a page boundary.
        long_p = Paragraph(runs=[TextItem("Long sentence for page break test. " * 60)])
        doc.main.blocks.insert(20, long_p)
        reindex(doc)

        pag = paginate_document(doc)
        assert len(pag.pages) >= 4
        ctl = CaretController(doc, pag)

        paras = all_paragraphs(doc)
        sample_indices = [
            0,
            1,
            20,  # long split paragraph
            len(paras) // 2,  # near/inside table
            len(paras) // 2 + 2,
            len(paras) // 2 + 5,
            len(paras) - 2,
            len(paras) - 1,
        ]
        # Also test every table cell paragraph explicitly
        table_paras = [
            b
            for blk in doc.main.blocks
            if isinstance(blk, Table)
            for row in blk.rows
            for cell in row.cells
            for b in cell.blocks
            if isinstance(b, Paragraph)
        ]
        assert table_paras

        targets = [paras[i] for i in sample_indices if i < len(paras)] + table_paras
        for p in targets:
            length = plen(p)
            for off in (0, length // 3, (2 * length) // 3, length):
                pos = DocPos(p.id, off)
                got = ctl.pos_to_canvas(pos)
                exp = _brute_force_pos_to_canvas(pag, pos)
                assert got[0] == exp[0], f"page mismatch for para {p.id} off {off}"
                assert abs(got[1].x() - exp[1].x()) < 1e-4
                assert abs(got[1].y() - exp[1].y()) < 1e-4
                assert abs(got[2] - exp[2]) < 1e-4

        # Verify canvas_to_pos round-trip on first, middle, and last page body paragraphs
        for p in (paras[0], paras[-1]):
            off = min(10, plen(p))
            page_idx, pt, _ = ctl.pos_to_canvas(DocPos(p.id, off))
            detected = ctl.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + 4.0))
            assert detected.para_id == p.id
            assert abs(detected.offset - off) <= 1

    def test_uses_pagination_result_find_para_pages_when_available(
        self, qapp: QApplication
    ) -> None:
        doc = _make_multipage_doc(num_paras=60, include_table=False)
        pag = paginate_document(doc)
        assert len(pag.pages) >= 2
        paras = all_paragraphs(doc)
        last_p = paras[-1]

        # Build a PaginationResult subclass exposing layout-engine's contract
        class IndexedPaginationResult(PaginationResult):
            def __init__(self, base: PaginationResult) -> None:
                super().__init__(
                    pages=base.pages,
                    total_pages=base.total_pages,
                    section_pages=base.section_pages,
                    duration_ms=base.duration_ms,
                )
                self.queries: list[int] = []
                self._map: dict[int, list[int]] = {}
                for i, pg in enumerate(base.pages):
                    for reg in pg.regions:
                        for col in reg.columns:
                            for frag in col.fragments:
                                if frag.paragraph is not None:
                                    self._map.setdefault(frag.paragraph.id, []).append(i)

            @property
            def para_page_map(self) -> dict[int, list[int]]:
                return self._map

            def find_para_pages(self, para_id: int) -> list[int]:
                self.queries.append(para_id)
                return self._map.get(para_id, [])

        indexed_pag = IndexedPaginationResult(pag)
        ctl = CaretController(doc, indexed_pag)

        page_idx, pt, h = ctl.pos_to_canvas(DocPos(last_p.id, 5))
        assert last_p.id in indexed_pag.queries
        # Fallback local index should NOT have been built at all!
        assert ctl._idx_para_pages == {}
        exp_page, exp_pt, exp_h = _brute_force_pos_to_canvas(pag, DocPos(last_p.id, 5))
        assert page_idx == exp_page
        assert abs(pt.x() - exp_pt.x()) < 1e-4
        assert abs(pt.y() - exp_pt.y()) < 1e-4
        assert abs(h - exp_h) < 1e-4

    def test_local_fallback_index_updates_incrementally_on_spliced_page(
        self, qapp: QApplication
    ) -> None:
        doc = _make_multipage_doc(num_paras=80, include_table=False)
        pag1 = paginate_document(doc)
        assert len(pag1.pages) >= 3
        pag1_stub: Any = types.SimpleNamespace(
            pages=pag1.pages,
            total_pages=pag1.total_pages,
            section_pages=pag1.section_pages,
        )
        ctl = CaretController(doc, pag1_stub)
        paras = all_paragraphs(doc)

        # Warm local index
        last_p = paras[-1]
        p_idx1, _, _ = ctl.pos_to_canvas(DocPos(last_p.id, 0))
        assert p_idx1 == len(pag1.pages) - 1

        # Simulate splicing ONLY the last page into an unindexed pagination result
        spliced_pages = list(pag1.pages)
        new_last_page = copy.copy(pag1.pages[-1])
        spliced_pages[-1] = new_last_page
        pag2_stub: Any = types.SimpleNamespace(
            pages=spliced_pages,
            total_pages=len(spliced_pages),
            section_pages=list(pag1.section_pages),
        )
        ctl.pagination = pag2_stub

        # Spy on _collect_page_para_ids to confirm ONLY 1 changed page is re-scanned
        scanned: list[Any] = []
        orig_collect = CaretController._collect_page_para_ids

        def spy_collect(page: Any) -> set[int]:
            scanned.append(page)
            return orig_collect(page)

        ctl._collect_page_para_ids = spy_collect  # type: ignore[method-assign]
        p_idx2, _, _ = ctl.pos_to_canvas(DocPos(last_p.id, 0))
        assert p_idx2 == p_idx1
        assert scanned == [new_last_page]


class TestUndoRedoAndTextHistoryPerf:
    """Verify O(1) TextEditRecorder capture/undo/redo and adjacent-table isolation."""

    def test_typing_adjacent_to_table_does_not_copy_table(self, qapp: QApplication) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p_before = Paragraph(runs=[TextItem("Before table")])
        tbl = Table(
            rows=[
                Row(
                    cells=[Cell(blocks=[Paragraph(runs=[TextItem(f"r{r}c{c}")])]) for c in range(5)]
                )
                for r in range(10)
            ],
            grid=[80.0] * 5,
        )
        p_after = Paragraph(runs=[TextItem("After table")])
        doc.main.blocks.extend([p_before, tbl, p_after])
        reindex(doc)

        canvas = WriterCanvasView(doc=doc)
        ctl = canvas.controller

        # Type in paragraph right before the table
        ctl.set_pos(DocPos(p_before.id, plen(p_before)))
        ctl.insert_text(" xyz")
        step = canvas.history.stack.command(0).data
        assert len(step.before) == 1
        assert len(step.after) == 1
        assert isinstance(step.before[0], Paragraph)
        assert isinstance(step.after[0], Paragraph)

        # Undo and redo must work accurately and skip full reindex
        assert canvas.undo()
        assert ptext(doc.main.blocks[0]) == "Before table"
        assert doc._idx[p_before.id]["p"] is doc.main.blocks[0]
        assert canvas.redo()
        assert ptext(doc.main.blocks[0]) == "Before table xyz"
        assert doc._idx[p_before.id]["p"] is doc.main.blocks[0]

    def test_typing_inside_table_cell_copies_only_cell_paragraph(self, qapp: QApplication) -> None:
        doc = Document()
        doc.main.blocks.clear()
        tbl = Table(
            rows=[
                Row(
                    cells=[Cell(blocks=[Paragraph(runs=[TextItem(f"r{r}c{c}")])]) for c in range(5)]
                )
                for r in range(10)
            ],
            grid=[80.0] * 5,
        )
        doc.main.blocks.append(tbl)
        reindex(doc)

        canvas = WriterCanvasView(doc=doc)
        ctl = canvas.controller
        cell_p = tbl.rows[4].cells[2].blocks[0]
        assert isinstance(cell_p, Paragraph)

        ctl.set_pos(DocPos(cell_p.id, plen(cell_p)))
        for ch in " hello":
            ctl.insert_text(ch)
        assert ptext(tbl.rows[4].cells[2].blocks[0]) == "r4c2 hello"

        # Undo step must capture ONLY the cell's Paragraph via cell_path, not the whole Table
        step = canvas.history.stack.command(canvas.history.stack.count() - 1).data
        assert step.cell_path == ((0, 4, 2),)
        assert len(step.before) == 1
        assert isinstance(step.before[0], Paragraph)
        assert isinstance(step.after[0], Paragraph)

        # Undo all typing steps and redo cleanly
        while canvas.can_undo():
            assert canvas.undo()
        assert ptext(tbl.rows[4].cells[2].blocks[0]) == "r4c2"
        assert doc._idx[cell_p.id]["p"] is tbl.rows[4].cells[2].blocks[0]

        while canvas.can_redo():
            assert canvas.redo()
        assert ptext(tbl.rows[4].cells[2].blocks[0]) == "r4c2 hello"
        assert doc._idx[cell_p.id]["p"] is tbl.rows[4].cells[2].blocks[0]

    def test_backspace_and_forward_delete_merges_remain_undoable(self, qapp: QApplication) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p1 = Paragraph(runs=[TextItem("Alpha")])
        p2 = Paragraph(runs=[TextItem("Beta")])
        p3 = Paragraph(runs=[TextItem("Gamma")])
        doc.main.blocks.extend([p1, p2, p3])
        reindex(doc)

        canvas = WriterCanvasView(doc=doc)
        ctl = canvas.controller

        # Backspace merge p2 into p1
        ctl.set_pos(DocPos(p2.id, 0))
        ctl.delete_backspace()
        assert [ptext(p) for p in all_paragraphs(doc)] == ["AlphaBeta", "Gamma"]

        # Undo restores both paragraphs cleanly
        assert canvas.undo()
        assert [ptext(p) for p in all_paragraphs(doc)] == ["Alpha", "Beta", "Gamma"]

        # Forward-delete merge p3 into p2
        p2_restored = all_paragraphs(doc)[1]
        ctl.set_pos(DocPos(p2_restored.id, plen(p2_restored)))
        ctl.delete_forward()
        assert [ptext(p) for p in all_paragraphs(doc)] == ["Alpha", "BetaGamma"]

        assert canvas.undo()
        assert [ptext(p) for p in all_paragraphs(doc)] == ["Alpha", "Beta", "Gamma"]


class TestWriterViewThrottling:
    """Verify WriterView avoids redundant ruler & signal work during typing and blink."""

    def test_set_pos_emits_caret_changed_once(self, qapp: QApplication) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p = Paragraph(runs=[TextItem("Hello world")])
        doc.main.blocks.append(p)
        reindex(doc)
        ctl = CaretController(doc, paginate_document(doc))

        hits: list[int] = []
        ctl.caret_changed.connect(lambda: hits.append(1))
        ctl.set_pos(DocPos(p.id, 3))
        assert len(hits) == 1

    def test_typing_and_blink_skip_redundant_ruler_rebuilds(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc = Document()
        doc.main.blocks.clear()
        p1 = Paragraph(runs=[TextItem("First paragraph")])
        p2 = Paragraph(runs=[TextItem("Second paragraph")])
        doc.main.blocks.extend([p1, p2])
        reindex(doc)

        view = WriterView(doc=doc)
        h_calls: list[int] = []
        v_calls: list[int] = []
        orig_h = view.h_ruler.update_geometry_from_canvas
        orig_v = view.v_ruler.update_geometry_from_canvas

        def spy_h() -> None:
            h_calls.append(1)
            orig_h()

        def spy_v() -> None:
            v_calls.append(1)
            orig_v()

        monkeypatch.setattr(view.h_ruler, "update_geometry_from_canvas", spy_h)
        monkeypatch.setattr(view.v_ruler, "update_geometry_from_canvas", spy_v)

        ctl = view.canvas_view.controller

        # Continuous typing in the same paragraph on the same page: 0 ruler rebuilds
        for ch in "abcdef":
            ctl.insert_text(ch)
        assert h_calls == []
        assert v_calls == []

        # Blinking timer tick: 0 ruler rebuilds
        ctl._toggle_blink()
        ctl._toggle_blink()
        assert h_calls == []
        assert v_calls == []

        # Moving caret to a different paragraph: rebuilds each visible ruler ONCE
        ctl.set_pos(DocPos(p2.id, 0))
        assert len(h_calls) == 1
        assert len(v_calls) == 1

        # Hiding rulers skips rebuilds until shown again
        view.set_view_mode(ViewMode.READING)
        h_calls.clear()
        v_calls.clear()
        ctl.set_pos(DocPos(p1.id, 0))
        assert h_calls == []
        assert v_calls == []

        view.set_view_mode(ViewMode.PRINT)
        assert len(h_calls) == 1
        assert len(v_calls) == 1


class TestStandaloneTypingPerformance:
    """Standalone micro-benchmarks verifying O(1) controller, history, and view hot paths."""

    def test_o1_pos_to_canvas_and_simulated_incremental_typing_latency(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc = _make_multipage_doc(num_paras=300, include_table=True)
        view = WriterView(doc=doc)
        ctl = view.canvas_view.controller
        pag = view.canvas_view.pagination
        assert len(pag.pages) >= 10

        paras = all_paragraphs(doc)
        late_p = paras[-2]
        ctl.set_pos(DocPos(late_p.id, plen(late_p)))

        # Warm index once, then benchmark pos_to_canvas on last page
        ctl.pos_to_canvas(ctl.pos)
        t0 = time.process_time()
        for _ in range(50):
            page_idx, pt, _ = ctl.pos_to_canvas(ctl.pos)
        p2c_ms = (time.process_time() - t0) * 1000.0 / 50.0
        assert page_idx >= len(pag.pages) - 2
        assert p2c_ms < 10.0, f"pos_to_canvas too slow: {p2c_ms:.3f}ms CPU"

        # Benchmark canvas_to_pos on last page
        t0 = time.process_time()
        for _ in range(50):
            ctl.canvas_to_pos(page_idx, QPointF(pt.x(), pt.y() + 4.0))
        c2p_ms = (time.process_time() - t0) * 1000.0 / 50.0
        assert c2p_ms < 15.0, f"canvas_to_pos too slow: {c2p_ms:.3f}ms CPU"

        # Simulate layout-engine O(1) incremental pagination returning a spliced PaginationResult
        def fast_incremental_paginate(
            d: Document,
            max_passes: int = 4,
            *,
            prev_result: PaginationResult | None = None,
            dirty_para_ids: set[int] | None = None,
        ) -> PaginationResult:
            assert prev_result is not None and dirty_para_ids == {late_p.id}
            new_pages = list(prev_result.pages)
            new_pages[page_idx] = copy.copy(prev_result.pages[page_idx])
            return PaginationResult(
                pages=new_pages,
                total_pages=len(new_pages),
                section_pages=list(prev_result.section_pages),
            )

        monkeypatch.setattr(cc_mod, "paginate_document", fast_incremental_paginate)
        # Also stub O(N) _update_scroll_ranges (owned by canvas-scroll) so we measure typing-perf
        monkeypatch.setattr(view.canvas_view, "_update_scroll_ranges", lambda: None)

        t0 = time.process_time()
        for ch in "hello world typing!":
            ctl.insert_text(ch)
        per_key_ms = (time.process_time() - t0) * 1000.0 / 19.0
        assert per_key_ms < 20.0, f"typing-perf overhead too high: {per_key_ms:.3f}ms/key CPU"
