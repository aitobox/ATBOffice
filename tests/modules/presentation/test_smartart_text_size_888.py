# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SmartArt text is sized by the diagram's layout definition (#888)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.smartart.engine import SmartArtEngine
from atboffice.modules.presentation.smartart.text_fitting import fits

DOCS = Path(__file__).parents[2] / "docs/powerpoint"
SMARTART = DOCS / "pptx/libreoffice__smartart-text.pptx"


def test_smartart_header_is_sized_by_the_layout_definition(qapp) -> None:
    diagram = next(s for s in read_pptx(SMARTART).slides[0].shapes if s.sa)
    assert diagram.sa["fontLimits"] == {"layout": "lProcess2", "maxFont": 65.0, "minFont": 5.0}
    (node,) = diagram.kids
    size = node.text.paragraphs[0].runs[0].size
    # 38 pt in PowerPoint 2010's picture: the header is 0.3 of the height, margins 0.3 em.
    assert 36.0 <= size <= 40.0
    left, top, right, bottom = node.text.insets
    assert bottom > node.h * 0.7 and top < node.h * 0.1


@pytest.mark.parametrize("count", [1, 3, 8])
def test_smartart_long_text_never_overflows(count) -> None:
    items = [
        {"text": "A rather long heading 标题", "kids": [{"text": "Some detail"}, {"text": "More"}]}
    ] * count
    box = {"x": 0, "y": 0, "w": 640, "h": 320}
    shapes = SmartArtEngine().layout("lProcess2", items, box, {"maxFont": 65.0, "minFont": 5.0})
    for shape in shapes["shapes"]:
        assert 5.0 <= shape["fontSize"] <= 65.0
        assert fits(shape, shape["fontSize"])
