# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Arrange > Align on Page Layout, Picture Tools and Drawing Tools in Quire (#894)."""

from __future__ import annotations

import pytest

from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.ui.shell.quire_object_tools import align_menu
from atboffice.ui.shell.quire_window import QuireWindow

RECTS = ((100.0, 200.0, 80.0, 40.0), (230.0, 260.0, 60.0, 30.0), (400.0, 400.0, 100.0, 50.0))


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _canvas(win):
    return win.writer_view.canvas_view


def _shapes(win, count: int = 3) -> None:
    canvas = _canvas(win)
    for rect in RECTS[:count]:
        canvas.insert_shape("rect", 0, rect)
    canvas._select_many([(0, item) for _p, item in anchored_objects(canvas.doc)])


def _boxes(win) -> list[tuple[float, float, float, float]]:
    canvas = _canvas(win)
    boxes = [canvas._object_box(item)[1] for _p, item in anchored_objects(canvas.doc)]
    return sorted((round(b.x, 1), round(b.y, 1), b.w, b.h) for b in boxes)


def _entry(win, text: str):
    return next(a for a in align_menu(win)().actions() if a.text() == text)


def _tab(win, tab_id: str):
    spec = win.ribbon_bar.spec
    tabs = [*spec.tabs, *(t for c in spec.contextual for t in c.tabs)]
    return next(t for t in tabs if t.tab_id == tab_id)


@pytest.mark.parametrize("tab_id", ["layout", "pictureFormat", "drawingFormat"])
def test_align_is_a_menu_in_the_arrange_group(quire, tab_id):
    quire.set_theme("blue", style="ribbon")
    group = next(g for g in _tab(quire, tab_id).groups if g.label == "排列")
    item = next(i for i in group.items if getattr(i, "cmd", i) == "alignObjects")
    assert item.drop and item.label == "对齐"
    assert quire.action_registry.has_command("alignObjects")
    labels = [a.text() for a in item.menu_builder().actions() if not a.isSeparator()]
    assert labels == [
        "左对齐",
        "水平居中",
        "右对齐",
        "顶端对齐",
        "垂直居中",
        "底端对齐",
        "横向分布",
        "纵向分布",
    ]


def test_align_entries_need_enough_objects(quire):
    assert not _entry(quire, "左对齐").isEnabled()
    _shapes(quire, 1)
    assert _entry(quire, "左对齐").isEnabled() and not _entry(quire, "横向分布").isEnabled()
    canvas = _canvas(quire)
    canvas.insert_shape("rect", 0, RECTS[1])
    canvas.insert_shape("rect", 0, RECTS[2])
    canvas._select_many([(0, item) for _p, item in anchored_objects(canvas.doc)])
    assert _entry(quire, "横向分布").isEnabled()


@pytest.mark.parametrize(
    ("label", "edge"),
    [
        ("左对齐", lambda b: b[0]),
        ("水平居中", lambda b: b[0] + b[2] / 2),
        ("右对齐", lambda b: b[0] + b[2]),
        ("顶端对齐", lambda b: b[1]),
        ("垂直居中", lambda b: b[1] + b[3] / 2),
        ("底端对齐", lambda b: b[1] + b[3]),
    ],
)
def test_align_is_one_undo_step(quire, label, edge):
    _shapes(quire)
    before = _boxes(quire)
    _entry(quire, label).trigger()
    after = _boxes(quire)
    assert max(map(edge, after)) - min(map(edge, after)) < 0.3
    assert len(_canvas(quire).selected_floats()) == 3
    quire.undo()
    assert _boxes(quire) == before
    quire.redo()
    assert _boxes(quire) == after


@pytest.mark.parametrize(("label", "at"), [("横向分布", 0), ("纵向分布", 1)])
def test_distribute_makes_equal_gaps(quire, label, at):
    _shapes(quire)
    before = _boxes(quire)
    _entry(quire, label).trigger()
    boxes = sorted(_boxes(quire), key=lambda b: b[at])
    gaps = [b[at] - a[at] - a[at + 2] for a, b in zip(boxes, boxes[1:], strict=False)]
    assert gaps[0] == pytest.approx(gaps[1], abs=0.3)
    quire.undo()
    assert _boxes(quire) == before


def test_one_object_goes_to_the_margin_and_is_saved(quire):
    _shapes(quire, 1)
    _entry(quire, "右对齐").trigger()
    doc = read_docx(write_docx(_canvas(quire).doc))
    ((_p, item),) = anchored_objects(doc)
    assert (item.float_pr.pos_h.rel, item.float_pr.pos_h.align) == ("margin", "right")


def test_align_command_refuses_what_it_cannot_do(quire):
    _shapes(quire, 2)
    run = quire.run_command
    assert not run("quire.object.distribute", {"objects": [0, 1], "axis": "horizontal"}).ok
    assert not run("quire.object.align", {"objects": [], "alignment": "left"}).ok
    for _p, item in anchored_objects(_canvas(quire).doc):
        item.float_pr = None
    _canvas(quire).refresh_layout()
    assert not run("quire.object.align", {"objects": [0], "alignment": "left"}).ok


def test_aligning_with_nothing_selected_says_so(quire):
    quire.align_selected_objects("left")
    assert "选择" in quire.statusBar().currentMessage()
