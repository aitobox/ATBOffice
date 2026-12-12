# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#612: Lectern commands never crash, and do nothing with nothing selected."""

from __future__ import annotations

import pytest

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.tools import table_ops
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    ws = window.presentation_view.workspace
    ws.scene.clearSelection()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _add(window: LecternWindow, shape: Shape):
    item = window.add_shape(shape)
    window.set_modified(False)
    return item


@pytest.mark.parametrize(
    "command",
    [
        lambda w: w._on_shape_fill_color_selected("#FF0000"),
        lambda w: w._on_shape_line_color_selected("#FF0000"),
        lambda w: w._on_bring_to_front(),
        lambda w: w._on_send_to_back(),
        lambda w: w._on_bring_forward(),
        lambda w: w._on_send_backward(),
        lambda w: w._align_shapes("L"),
        lambda w: w._distribute_shapes("h"),
        lambda w: w.rotate_selected_left(),
    ],
)
def test_commands_with_nothing_selected_leave_deck_unmodified(win, command):
    undo_before = win.history.service.stack.count()
    command(win)
    win.history.flush()
    assert win.is_modified is False
    assert win.history.service.stack.count() == undo_before


def test_line_color_on_shape_without_line(win):
    shape = Shape(id="noline", type="shape", geom="rect", x=10, y=10, w=50, h=50)
    shape.line = None  # type: ignore[assignment]
    _add(win, shape)
    win._on_shape_line_color_selected("#123456")
    assert shape.line is not None and shape.line.color == "#123456"
    assert win.is_modified is True


def test_line_color_on_table_colors_cell_borders(win):
    tbl = table_ops.new_table(2, 2, 200.0, 80.0)
    shape = Shape(id="tbl", type="table", x=10, y=10, w=200, h=80)
    shape.tbl = tbl
    _add(win, shape)
    win._on_shape_line_color_selected("#00FF00")
    bd = table_ops.cell(tbl, 0, 0)["bd"]
    assert bd["t"]["c"] == "#00FF00"
    assert win.is_modified is True


def test_wordart_commands_tolerate_spec_without_style(win):
    shape = Shape(id="wa", type="picture", name="WordArt: hi", x=10, y=10, w=100, h=40)
    shape.media = "ppt/media/wa.png"
    shape.wordart = {"text": "hi", "size": 24}
    _add(win, shape)
    win.lectern_commands.wordart_shape(next(iter(_wordart_shapes())))
    assert shape.wordart["style"]["warp"]


def _wordart_shapes():
    from atboffice.ui.shell.lectern_commands import WORDART_SHAPES

    return WORDART_SHAPES
