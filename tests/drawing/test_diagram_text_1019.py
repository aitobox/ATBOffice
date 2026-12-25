# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SmartArt text turned back against its turned shape reads level (#1019)."""

from pathlib import Path
from typing import Any

import pytest

from atboffice.drawing.diagram_text import diagram_text_frame
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.shape_text import layout_shape_text
from atboffice.modules.writer.models.drawing import ShapeItem

DOC = (
    Path(__file__).parents[1]
    / "docs/word/craft/libreoffice__29c21b956cb4__tdf149840_SmartArtBackground.docx"
)


def test_level_text_keeps_the_direction_of_its_shape() -> None:
    assert diagram_text_frame((0, 0, 100, 50), (10, 5, 70, 40), 0.0) == (None, (10, 5, 20, 5))
    assert diagram_text_frame((0, 0, 100, 50), (0, 0, 100, 50), 180.0)[0] is None


@pytest.mark.parametrize(("angle", "direction"), [(90, "vert"), (270, "vert270"), (-90, "vert270")])
def test_a_quarter_turn_measures_the_insets_in_the_turned_box(angle: float, direction: str) -> None:
    # A 100 x 60 shape on its side stands on (20, -20, 60, 100).
    got = diagram_text_frame((0, 0, 100, 60), (20, 0, 60, 60), angle)
    assert got == (direction, (0, 20, 0, 20))


def test_trapezoid_labels_are_level_and_inside_their_shapes(qapp: Any) -> None:
    doc = read_docx(DOC)
    groups = [
        run
        for p in doc.main.blocks
        for run in getattr(p, "runs", [])
        if isinstance(run, ShapeItem) and run.children
    ]
    shapes = [ch.item for g in groups for ch in g.children]
    assert len(shapes) == 2
    for shape in shapes:
        # The text's quarter turn cancels the quarter turn of the shape.
        assert shape.rotation % 360 == 270 and shape.text_dir == "vert"
        blocks = layout_shape_text(shape, doc)
        assert len(blocks) == 3
        left, top, right, bottom = shape.insets
        last = blocks[-1]
        assert last.y + last.layout.height <= shape.width - bottom + 0.5
        assert all(b.x + b.layout.width <= shape.height - right + 0.5 for b in blocks)
