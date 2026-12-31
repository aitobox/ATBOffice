# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text boxes with Mongolian vertical text: lines from top to bottom, first one left (#1266)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.shape_text import layout_shape_text, text_clip
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.utils import font_registry
from tests.modules.writer._word_r18 import (
    docx,
    page_image,
    paragraph,
    saved_part,
    shape_xml,
    shapes,
)

LINES = "".join(map(paragraph, ("Mongolian", "Second", "Third line")))


def _doc(tmp_path: Path, vert: str, body: str = LINES, fit: str = "") -> Any:
    body_pr = (
        f'<wps:bodyPr vert="{vert}" wrap="square" lIns="360000" tIns="720000" rIns="0" bIns="0" '
        f'anchor="t">{fit}</wps:bodyPr>'
    )
    fill = '<a:solidFill><a:srgbClr val="EEECE1"/></a:solidFill>'
    xml = shape_xml(body, size=(221.4, 208.2), props=fill, body_pr=body_pr)
    return read_docx(docx(tmp_path / f"{vert}.docx", xml))


def _lines(shape: ShapeItem, doc: Any) -> list[tuple[float, float, float]]:
    """Left and right edge of each line in the shape, and how far down it starts."""
    found = []
    for tb in layout_shape_text(shape, doc):
        right = shape.width - tb.y
        found.append((right - tb.layout.height, right, tb.x))
    return found


def test_lines_run_down_and_follow_each_other_to_the_right(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "mongolianVert")
    (shape,) = shapes(doc)
    lines = _lines(shape, doc)
    assert len(lines) == 3
    # The insets are those of the page: 28.3pt from the left, 56.7pt from the top.
    assert lines[0][0] == pytest.approx(360000 / 12700, abs=0.1)
    assert all(start == pytest.approx(720000 / 12700, abs=0.1) for _l, _r, start in lines)
    assert lines[0][1] <= lines[1][0] + 0.01 and lines[1][1] <= lines[2][0] + 0.01


def test_the_text_is_painted_in_the_left_half_and_below_the_top_inset(
    qapp: Any, tmp_path: Path
) -> None:
    doc = _doc(tmp_path, "mongolianVert")
    image, scale = page_image(doc)
    page = doc.sections[0] if hasattr(doc, "sections") else doc.sect
    left, top = page.ml * scale, page.mt * scale
    dark = [
        ((x - left) / scale, (y - top) / scale)
        for x in range(int(left), int(left + 221 * scale))
        for y in range(int(top), int(top + 208 * scale))
        if image.pixelColor(x, y).lightness() < 100
    ]
    assert dark
    assert min(x for x, _y in dark) > 28.0
    assert max(x for x, _y in dark) < 110.0
    assert 56.0 < min(y for _x, y in dark) < 62.0


def test_text_that_does_not_fit_is_cut_on_the_right(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "mongolianVert", LINES * 8)
    (shape,) = shapes(doc)
    _x, top, _w, height = text_clip(shape, layout_shape_text(shape, doc))
    # The turned frame counts from the right edge: nothing is cut there but at the left inset.
    assert top == pytest.approx(0.0)
    assert height == pytest.approx(shape.width - 360000 / 12700, abs=0.1)


def test_a_box_that_fits_its_text_grows_to_the_right(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, "mongolianVert", LINES * 8, "<a:spAutoFit/>")
    (shape,) = shapes(doc)
    lines = _lines(shape, doc)
    assert shape.width > 221.4
    assert lines[0][0] == pytest.approx(360000 / 12700, abs=0.1)
    assert lines[-1][1] <= shape.width + 0.1


@pytest.mark.parametrize("vert", ["vert", "eaVert", "vert270"])
def test_other_vertical_text_keeps_its_place(qapp: Any, tmp_path: Path, vert: str) -> None:
    doc = _doc(tmp_path, vert)
    (shape,) = shapes(doc)
    first, second, third = layout_shape_text(shape, doc)
    assert first.x == pytest.approx(360000 / 12700, abs=0.1)
    assert first.y == pytest.approx(720000 / 12700, abs=0.1)
    assert first.y < second.y < third.y


def test_the_direction_survives_saving(qapp: Any, tmp_path: Path) -> None:
    saved = saved_part(_doc(tmp_path, "mongolianVert"), "word/document.xml")
    assert b'vert="mongolianVert"' in saved
    assert b"Third line" in saved


@pytest.mark.parametrize("face", ["Mongolian Baiti", "Noto Sans Mongolian"])
def test_an_installed_mongolian_face_stands_in(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, face: str
) -> None:
    real = font_registry.QFontDatabase
    # Only ``face`` is installed: Windows comes with Mongolian Baiti, which would win.
    others = set(font_registry._MONGOLIAN_FALLBACKS) - {face}

    class _WithMongolian:
        WritingSystem = real.WritingSystem
        isPrivateFamily = staticmethod(real.isPrivateFamily)

        @staticmethod
        def families(*args: Any) -> list[str]:
            installed = [f for f in real.families(*args) if f not in others]
            return [*installed, *([] if args else [face])]

    monkeypatch.setattr(font_registry, "QFontDatabase", _WithMongolian)
    monkeypatch.setattr(font_registry, "_glyph_fallbacks", None)
    assert face in font_registry.glyph_fallback_families()
