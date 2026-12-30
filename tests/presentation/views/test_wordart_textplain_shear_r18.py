# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1283: the guide of the Square WordArt preset slants its text."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

from atboffice.modules.common.wordart_textpath import fitted_text_path, textpath_font
from tests.presentation.pptx_r9_helpers import load

BOX = QRectF(0, 0, 200, 100)


def _path(adj: float | None, preset: str = "textPlain", text: str = "H") -> QPainterPath:
    return fitted_text_path(text, textpath_font("Arial"), BOX, preset, adj=adj, trim=True)


def _row(path: QPainterPath, y: float) -> tuple[float, float]:
    """The left and right end of the letters at the height ``y``."""
    strip = QPainterPath()
    strip.addRect(QRectF(-50, y, 300, 0.5))
    ink = path.intersected(strip).boundingRect()
    return ink.left(), ink.right()


@pytest.mark.parametrize(
    ("adj", "top", "bottom"),
    [(0.7, (0, 120), (80, 200)), (0.3, (80, 200), (0, 120)), (0.6, (0, 160), (40, 200))],
)
def test_the_edges_are_those_of_the_preset(qapp, adj, top, bottom) -> None:
    path = _path(adj)
    assert _row(path, 0.0) == pytest.approx(top, abs=1.0)
    assert _row(path, 99.5) == pytest.approx(bottom, abs=1.0)


def test_the_guide_goes_no_further_than_office_lets_it(qapp) -> None:
    assert _path(0.95) == _path(0.7)
    assert _path(0.1) == _path(0.3)


def test_text_without_a_slant_and_other_presets_stay_as_they_were(qapp) -> None:
    assert _path(None) == _path(0.5)
    assert _row(_path(None), 0.0) == pytest.approx((0, 200), abs=0.5)
    assert _path(None, "textSlantUp") != _path(None)


def test_the_two_blocks_of_the_deck_lean_apart(qapp) -> None:
    bodies = [s.text for s in load("WordArtDefaultColor").slides[0].shapes if s.text]
    guides = [b.warp_adj for b in bodies if b.warp == "textPlain"]
    assert guides == [{"adj": 70000.0}, {"adj": 30000.0}]
