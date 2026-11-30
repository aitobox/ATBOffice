# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Quire canvas scrolling ergonomics, O(log N) geometry/paint, and lazy nav dock."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import ParagraphProperties
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.document_map_pane import DocumentMapPane
from atboffice.modules.writer.views.nav_pane_dock import QuireNavDock
from atboffice.modules.writer.views.thumbnails_pane import ThumbnailsPane
from atboffice.modules.writer.views.view_modes import ViewMode

BIG_DOCX = Path(
    "/Users/brainzhang/work/aitobox/ATBOffice/tests/docs/big_files/word/手把手教你读财报2021.docx"
)


def _make_wheel_event(
    pixel_delta: QPoint = QPoint(0, 0),
    angle_delta: QPoint = QPoint(0, 0),
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    pos: QPointF = QPointF(200.0, 200.0),
) -> QWheelEvent:
    return QWheelEvent(
        pos,
        pos,
        pixel_delta,
        angle_delta,
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _make_multipage_doc(num_paragraphs: int = 320, with_table_at: int | None = 120) -> Document:
    doc = Document()
    doc.main.blocks.clear()
    for i in range(num_paragraphs):
        if i % 40 == 0:
            doc.main.blocks.append(
                Paragraph(
                    runs=[TextItem(f"Chapter {i // 40 + 1} Heading")],
                    p_pr=ParagraphProperties(style="Heading1"),
                )
            )
        else:
            doc.main.blocks.append(
                Paragraph(
                    runs=[
                        TextItem(
                            f"Paragraph {i}: The quick brown fox jumps over the lazy dog "
                            "repeatedly across multiple lines to fill pages cleanly."
                        )
                    ]
                )
            )
        if with_table_at is not None and i == with_table_at:
            tbl = create_simple_table(3, 3, width=360.0)
            doc.main.blocks.append(tbl)
    reindex(doc)
    return doc


class TestWheelAndScrollbarErgonomics:
    def test_single_step_is_sensible_and_scales_with_zoom(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(80, with_table_at=None))
        canvas.resize(800, 600)

        step_100 = canvas.verticalScrollBar().singleStep()
        hstep_100 = canvas.horizontalScrollBar().singleStep()
        assert step_100 >= 24
        assert hstep_100 == step_100

        canvas.set_zoom(2.0)
        step_200 = canvas.verticalScrollBar().singleStep()
        assert step_200 > step_100
        assert canvas.horizontalScrollBar().singleStep() == step_200

        canvas.set_zoom(0.5)
        step_50 = canvas.verticalScrollBar().singleStep()
        assert 24 <= step_50 < step_100

    def test_discrete_mouse_wheel_vertical_scroll(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(160, with_table_at=None))
        canvas.resize(900, 600)
        vbar = canvas.verticalScrollBar()
        assert vbar.maximum() > 1000
        assert vbar.value() == 0

        step = vbar.singleStep()
        ev_down = _make_wheel_event(angle_delta=QPoint(0, -120))
        canvas.wheelEvent(ev_down)
        assert ev_down.isAccepted()
        assert vbar.value() == step * 3

        ev_up = _make_wheel_event(angle_delta=QPoint(0, 120))
        canvas.wheelEvent(ev_up)
        assert ev_up.isAccepted()
        assert vbar.value() == 0

        # Scrolling further up clamps cleanly at 0
        canvas.wheelEvent(_make_wheel_event(angle_delta=QPoint(0, 120)))
        assert vbar.value() == 0

    def test_trackpad_pixel_delta_smooth_scroll(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(160, with_table_at=None))
        canvas.resize(900, 600)
        vbar = canvas.verticalScrollBar()
        assert vbar.maximum() > 500

        ev = _make_wheel_event(pixel_delta=QPoint(0, -37), angle_delta=QPoint(0, -120))
        canvas.wheelEvent(ev)
        assert ev.isAccepted()
        assert vbar.value() == 37

        ev_back = _make_wheel_event(pixel_delta=QPoint(0, 12))
        canvas.wheelEvent(ev_back)
        assert vbar.value() == 25

    def test_ctrl_wheel_zooms_in_and_out(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(40, with_table_at=None))
        canvas.resize(800, 600)
        initial_zoom = canvas.zoom

        ev_in = _make_wheel_event(
            angle_delta=QPoint(0, 120),
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        canvas.wheelEvent(ev_in)
        assert ev_in.isAccepted()
        assert canvas.zoom > initial_zoom

        ev_out = _make_wheel_event(
            angle_delta=QPoint(0, -120),
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        canvas.wheelEvent(ev_out)
        assert ev_out.isAccepted()
        assert canvas.zoom == pytest.approx(initial_zoom, abs=1e-4)

    def test_shift_wheel_scrolls_horizontally(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(60, with_table_at=None))
        canvas.resize(400, 600)
        canvas.set_zoom(2.0)
        hbar = canvas.horizontalScrollBar()
        assert hbar.maximum() > 200
        assert hbar.value() == 0

        # Discrete wheel + Shift
        ev = _make_wheel_event(
            angle_delta=QPoint(0, -120),
            modifiers=Qt.KeyboardModifier.ShiftModifier,
        )
        canvas.wheelEvent(ev)
        assert ev.isAccepted()
        assert hbar.value() == hbar.singleStep() * 3

        # Trackpad pixelDelta + Shift
        before = hbar.value()
        ev_px = _make_wheel_event(
            pixel_delta=QPoint(0, 20),
            modifiers=Qt.KeyboardModifier.ShiftModifier,
        )
        canvas.wheelEvent(ev_px)
        assert ev_px.isAccepted()
        assert hbar.value() == max(0, before - 20)


class TestPageGeometryCacheAndHitTest:
    def test_cached_geometry_and_visible_pages_across_modes(self, qapp: QApplication) -> None:
        canvas = WriterCanvasView(_make_multipage_doc(320, with_table_at=120))
        canvas.resize(1000, 700)
        n_pages = len(canvas.pagination.pages)
        assert n_pages >= 6

        for mode in (ViewMode.PRINT, ViewMode.NORMAL, ViewMode.READING, ViewMode.WEB):
            canvas.set_view_mode(mode)
            slots = canvas.page_slots()
            assert len(slots) == len(canvas.pagination.pages)
            # First page rect matches slot[0]
            assert canvas.page_rect_canvas(0) == slots[0][0]
            # Visible pages near top only include a small subset
            vis = canvas.visible_page_indices(0.0, 700.0)
            assert 0 in vis
            if mode == ViewMode.WEB:
                assert vis == [0]
            else:
                assert len(vis) <= 4

        canvas.set_view_mode(ViewMode.PRINT)
        mid = n_pages // 2
        mid_rect = canvas.page_rect_canvas(mid)
        canvas.verticalScrollBar().setValue(int(mid_rect.top()))
        p_idx, pt_doc = canvas.viewport_to_doc_coords(QPoint(int(mid_rect.left() + 50), 50))
        assert p_idx == mid
        assert pt_doc.x() > 0 and pt_doc.y() > 0

        # Formatting marks paint cleanly on scrolled multipage view
        canvas.show_formatting_marks = True
        pm = canvas.viewport().grab()
        assert not pm.isNull()

    def test_hit_test_table_divider_on_later_page(self, qapp: QApplication) -> None:
        doc = _make_multipage_doc(240, with_table_at=120)
        canvas = WriterCanvasView(doc)
        canvas.resize(1000, 700)

        # Locate the page & table layout
        found = None
        for p_idx, page in enumerate(canvas.pagination.pages):
            for reg in page.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        if frag.table_layout is not None:
                            found = (p_idx, page, col, frag, frag.table_layout)
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        assert found is not None
        p_idx, page, col, frag, tl = found
        assert p_idx > 0

        page_rect = canvas.page_rect_canvas(p_idx)
        canvas.verticalScrollBar().setValue(int(page_rect.top()))
        scroll_x = canvas.horizontalScrollBar().value()
        scroll_y = canvas.verticalScrollBar().value()

        frag_x = page.body_left + col.left
        frag_y = page.body_top + col.top + frag.top

        # Column divider 0
        div_x_vp = int(round(page_rect.left() - scroll_x + canvas.pt_to_px(frag_x + tl.grid[0])))
        mid_y_vp = int(
            round(page_rect.top() - scroll_y + canvas.pt_to_px(frag_y + tl.height / 2.0))
        )
        hit_col = canvas._hit_test_table_divider(QPoint(div_x_vp, mid_y_vp))
        assert hit_col is not None
        assert hit_col["kind"] == "col"
        assert hit_col["index"] == 0

        # Row divider 0
        rl0 = tl.rows[0]
        mid_x_vp = int(
            round(page_rect.left() - scroll_x + canvas.pt_to_px(frag_x + tl.width / 2.0))
        )
        div_y_vp = int(
            round(page_rect.top() - scroll_y + canvas.pt_to_px(frag_y + rl0.y + rl0.height))
        )
        hit_row = canvas._hit_test_table_divider(QPoint(mid_x_vp, div_y_vp))
        assert hit_row is not None
        assert hit_row["kind"] == "row"
        assert hit_row["index"] == rl0.row_idx

        # Empty area far from table returns None
        assert canvas._hit_test_table_divider(QPoint(5, 5)) is None


class TestLazyNavDock:
    def test_hidden_dock_defers_heading_and_thumbnail_work(self, qapp: QApplication) -> None:
        doc = _make_multipage_doc(120, with_table_at=None)
        canvas = WriterCanvasView(doc)
        dock = QuireNavDock(canvas_view=canvas, controller=canvas.controller)
        dock.hide()

        with (
            patch.object(
                dock.doc_map_pane, "refresh_headings", wraps=dock.doc_map_pane.refresh_headings
            ) as mock_headings,
            patch.object(
                dock.thumbnails_pane,
                "refresh_thumbnails",
                wraps=dock.thumbnails_pane.refresh_thumbnails,
            ) as mock_thumbs,
        ):
            dock.set_document(doc)
            assert mock_headings.call_count == 0
            assert mock_thumbs.call_count == 0
            assert dock.doc_map_pane._dirty is True
            assert dock.thumbnails_pane._dirty is True

            # Showing Document Map refreshes ONLY headings, not thumbnails
            dock.show_document_map()
            qapp.processEvents()
            assert mock_headings.call_count == 1
            assert mock_thumbs.call_count == 0
            assert dock.doc_map_pane._dirty is False
            assert dock.thumbnails_pane._dirty is True
            assert dock.doc_map_pane.tree.topLevelItemCount() >= 1

            # Switching to Thumbnails refreshes thumbnails on demand
            dock.show_thumbnails()
            qapp.processEvents()
            assert mock_thumbs.call_count == 1
            assert dock.thumbnails_pane._dirty is False
            assert dock.thumbnails_pane.list_widget.count() == len(canvas.pagination.pages)

        dock.close()

    def test_standalone_panes_remain_eager(self, qapp: QApplication) -> None:
        doc = _make_multipage_doc(40, with_table_at=None)
        canvas = WriterCanvasView(doc)

        dm = DocumentMapPane(doc=doc, controller=canvas.controller)
        assert dm.tree.topLevelItemCount() >= 1
        assert dm._dirty is False

        th = ThumbnailsPane(doc=doc, canvas_view=canvas)
        assert th.list_widget.count() == len(canvas.pagination.pages)
        assert th._dirty is False


@pytest.mark.skipif(not BIG_DOCX.exists(), reason="Large benchmark docx fixture not available")
def test_big_docx_scroll_paint_hover_perf(qapp: QApplication) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx

    doc = read_docx(BIG_DOCX)
    canvas = WriterCanvasView(doc)
    canvas.resize(1200, 800)
    canvas.show()
    qapp.processEvents()

    assert len(canvas.pagination.pages) > 100
    assert canvas.verticalScrollBar().singleStep() >= 24

    # Scroll to middle of the 338-page document
    mid_y = canvas.total_canvas_size().height() // 2
    canvas.verticalScrollBar().setValue(mid_y)

    # Warm one frame, then measure steady-state CPU paint time
    canvas.viewport().grab()
    paint_times_ms: list[float] = []
    for _ in range(3):
        t0 = time.process_time()
        pm = canvas.viewport().grab()
        paint_times_ms.append((time.process_time() - t0) * 1000.0)
        assert not pm.isNull()
    assert min(paint_times_ms) < 60.0, f"paint too slow: {paint_times_ms}"

    # Measure _hit_test_table_divider
    t0 = time.process_time()
    for _ in range(10):
        canvas._hit_test_table_divider(QPoint(400, 300))
    hit_ms = (time.process_time() - t0) / 10.0 * 1000.0
    assert hit_ms < 10.0, f"_hit_test_table_divider too slow: {hit_ms:.3f}ms"

    # Measure viewport_to_doc_coords
    t0 = time.process_time()
    for _ in range(10):
        canvas.viewport_to_doc_coords(QPoint(400, 300))
    coord_ms = (time.process_time() - t0) / 10.0 * 1000.0
    assert coord_ms < 5.0, f"viewport_to_doc_coords too slow: {coord_ms:.3f}ms"

    # Measure single mouse wheel notch scroll distance
    before_y = canvas.verticalScrollBar().value()
    canvas.wheelEvent(_make_wheel_event(angle_delta=QPoint(0, -120)))
    assert canvas.verticalScrollBar().value() - before_y >= 100

    # Measure hidden QuireNavDock.set_document overhead
    dock = QuireNavDock(canvas_view=canvas, controller=canvas.controller)
    dock.hide()
    t0 = time.process_time()
    dock.set_document(doc)
    nav_ms = (time.process_time() - t0) * 1000.0
    assert nav_ms < 20.0, f"hidden nav_dock.set_document too slow: {nav_ms:.3f}ms"
    dock.close()
    canvas.close()
