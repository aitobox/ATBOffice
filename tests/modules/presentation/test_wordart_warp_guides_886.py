# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Arched, circular and button WordArt follows the angle in its guides (#886)."""

from __future__ import annotations

import io
import math
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont

from atboffice.modules.common.wordart_arcs import arc_angles, follow_path_text
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity

DOCS = Path(__file__).parents[2] / "docs/powerpoint"
WARP = DOCS / "craft/libreoffice__9995a58494f5__tdf116350-texteffects.pptx"


def _slide_xml(deck: bytes | Path) -> str:
    source = io.BytesIO(deck) if isinstance(deck, bytes) else deck
    with zipfile.ZipFile(source) as zf:
        return zf.read("ppt/slides/slide1.xml").decode()


@pytest.mark.parametrize(
    ("warp", "adj", "start", "sweep"),
    [
        ("textArchUp", None, 180.0, 180.0),
        ("textArchUp", 12795000, 213.25, 113.5),
        ("textArchUp", 2982130, 49.70, 80.59),
        ("textArchDown", None, 180.0, -180.0),
        ("textArchDown", 9805619, 16.57, -213.15),
        ("textCircle", None, 180.32, 359.36),
        ("textCircle", 1807310, 30.12, 299.76),
        ("textButton", 11982772, 199.71, 140.57),
    ],
)
def test_warp_guide_sets_where_the_arc_starts(warp, adj, start, sweep) -> None:
    assert arc_angles(warp, adj) == pytest.approx((start, sweep), abs=0.02)


@pytest.mark.parametrize("adj", [math.nan, math.inf, -5.0, 1e12, 5400000.0, 16200000.0])
@pytest.mark.parametrize("warp", ["textArchUp", "textArchDown", "textCircle", "textButton"])
def test_warp_guide_out_of_range_still_draws(qapp, warp, adj) -> None:
    path = follow_path_text(
        ["Arc"], QFont("Carlito"), 18, warp, QRectF(0, 0, 200, 100), {"adj": adj}
    )
    box = path.boundingRect()
    assert not path.isEmpty() and math.isfinite(box.width())


def test_wordart_keeps_its_size_and_shrinks_only_on_a_short_arc(qapp) -> None:
    rect, font = QRectF(0, 0, 400, 200), QFont("Carlito")

    def height(size: float, guides: dict[str, float]) -> float:
        path = follow_path_text(["I"], font, size, "textArchUp", rect, guides)
        return path.boundingRect().height()

    top = {"adj": 16000000.0}
    assert height(36, {}) > 1.5 * height(18, {})
    long_text = follow_path_text(["Far too long for it"], font, 36, "textArchUp", rect, top)
    assert long_text.boundingRect().width() < 80


def test_wordart_button_uses_its_three_lines(qapp) -> None:
    rect = QRectF(0, 0, 300, 200)
    lines = ["top", "middle", "bottom"]
    path = follow_path_text(lines, QFont("Carlito"), 18, "textButton", rect, align="ctr")
    rows = [path.intersects(QRectF(100, y, 100, 10)) for y in (-11, 88, 188)]
    assert rows == [True, True, True]


def test_every_warp_of_the_deck_is_drawn_as_powerpoint_turns_it(qapp) -> None:
    pres = read_pptx(WARP)
    warped = [s for s in pres.slides[0].shapes if s.text and s.text.warp]
    assert len(warped) == 20
    pres_img = render_slide_high_fidelity(pres.slides[0], pres, 960, int(960 * pres.h / pres.w))

    def inked(shape, fx: float, fy: float) -> bool:
        x, y = shape.x + shape.w * fx, shape.y + shape.h * fy
        return any(
            pres_img.pixelColor(int(x + dx), int(y + dy)).lightness() < 200
            for dx in range(-8, 9)
            for dy in range(-8, 9)
        )

    by_adj = {(s.text.warp, s.text.warp_adj.get("adj")): s for s in warped}
    # Starting low on the right, the text runs along the bottom; from the left, over the top.
    below, above = by_adj["textArchUp", 2982130.0], by_adj["textArchUp", 12795000.0]
    assert inked(below, 0.5, 1.0) and not inked(below, 0.5, 0.0)
    assert inked(above, 0.5, 0.0) and not inked(above, 0.5, 1.0)
    button = by_adj["textButton", 1607359.0]
    assert inked(button, 0.5, 1.0) and not inked(button, 0.5, 0.5)


def test_warp_guides_survive_a_round_trip(qapp) -> None:
    before, after = _slide_xml(WARP), _slide_xml(write_pptx(read_pptx(WARP)))
    for mark in ("<a:prstTxWarp ", 'name="adj"', 'prst="textButton"', "val 12795000"):
        assert after.count(mark) == before.count(mark) > 0
