# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML WordArt takes the shape of its preset (#1051)."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.common.wordart_textpath import fitted_text_path, textpath_font
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.io.vml_textpath import WORDART_PRESETS
from atboffice.modules.writer.models.document import plain_text
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.shape_painter import paint_shape

WORDART = Path(__file__).parents[3] / "docs/word/craft/libreoffice__262efb4e3486__WordArt.docx"
BOX = QRectF(10.0, 20.0, 286.0, 134.0)


def _shape(path: Path = WORDART) -> ShapeItem:
    doc = read_docx(path)
    return next(r for p in doc.main.blocks for r in p.runs if isinstance(r, ShapeItem))


def _variant(tmp_path: Path, *changes: tuple[str, str]) -> Path:
    path = tmp_path / "variant.docx"
    with zipfile.ZipFile(WORDART) as source, zipfile.ZipFile(path, "w") as out:
        for name in source.namelist():
            data = source.read(name)
            if name == "word/document.xml":
                text = data.decode()
                for old, new in changes:
                    assert old in text
                    text = text.replace(old, new)
                data = text.encode()
            out.writestr(name, data)
    return path


def _painted(shape: ShapeItem) -> QImage:
    image = QImage(int(shape.width) + 40, int(shape.height) + 40, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(20, 20, shape.width, shape.height), 1.0)
    painter.end()
    return image


def _top_ink(image: QImage, columns: range) -> int:
    return min(
        y
        for x in columns
        for y in range(image.height())
        if image.pixelColor(x, y).lightness() < 128
    )


def test_arch_of_the_file_rises_to_the_middle_and_spans_the_box(qapp: Any) -> None:
    shape = _shape()
    assert shape.raw_data["vml_wordart"]["preset"] == "textArchUp"
    assert shape.raw_data["vml_wordart"]["adj"] == 180 * 60000.0
    assert (shape.width, shape.height) == pytest.approx((286.45, 134.8))
    image = _painted(shape)
    left, middle, right = range(20, 60), range(140, 186), range(266, 306)
    assert _top_ink(image, middle) < _top_ink(image, left) - 15
    assert _top_ink(image, middle) < _top_ink(image, right) - 15
    assert _top_ink(image, middle) <= 24
    dark = [
        x
        for x in range(image.width())
        if any(image.pixelColor(x, y).lightness() < 128 for y in range(image.height()))
    ]
    assert dark[0] <= 32 and dark[-1] >= 294


def test_text_can_still_be_found(qapp: Any) -> None:
    story = _shape().story
    assert story is not None
    assert "".join(plain_text(p) for p in story.blocks) == "WORD-ART"


def test_picture_of_the_word_art_is_saved_verbatim(qapp: Any, tmp_path: Path) -> None:
    def pict(path: Path) -> list[str]:
        with zipfile.ZipFile(path) as package:
            text = package.read("word/document.xml").decode()
        found = re.search(r"<v:shapetype.*</v:shape>", text, re.S)
        assert found is not None
        return re.findall(r'[\w:]+="[^"]*"', found[0])

    write_docx(read_docx(WORDART), tmp_path / "out.docx")
    old, new = pict(WORDART), pict(tmp_path / "out.docx")
    assert sorted(old) == sorted(a for a in new if not a.startswith("xmlns"))


@pytest.mark.parametrize("code", sorted(WORDART_PRESETS))
def test_every_preset_code_is_read_and_stays_in_its_box(
    qapp: Any, tmp_path: Path, code: int
) -> None:
    path = _variant(tmp_path, ("_x0000_t144", f"_x0000_t{code}"), ('spt="144"', f'spt="{code}"'))
    preset = _shape(path).raw_data["vml_wordart"]["preset"]
    assert preset == WORDART_PRESETS[code]
    for text in ("WORD-ART", "I", "艺术字 WordArt"):
        letters = fitted_text_path(text, textpath_font("Arial Black"), BOX, preset)
        bounds = letters.boundingRect()
        assert not letters.isEmpty()
        assert BOX.adjusted(-1.5, -1.5, 1.5, 1.5).contains(bounds), bounds
        if text != "I":
            assert bounds.width() > BOX.width() * 0.75


@pytest.mark.parametrize(
    ("preset", "taller"),
    [("textInflate", "middle"), ("textDeflate", "side"), ("textTriangle", "middle")],
)
def test_presets_bend_the_edges_of_the_text(qapp: Any, preset: str, taller: str) -> None:
    letters = fitted_text_path("HHHHH", textpath_font("Arial"), BOX, preset, trim=True)

    def height(x: float) -> float:
        strip = QRectF(x - 25.0, BOX.top() - 50.0, 50.0, BOX.height() + 100.0)
        boxes = [p.boundingRect() for p in letters.toSubpathPolygons()]
        return max(b.height() for b in boxes if b.intersects(strip))

    side, middle = height(BOX.left() + 20.0), height(BOX.center().x())
    assert (middle > side) == (taller == "middle")


def test_trimmed_text_touches_all_edges(qapp: Any) -> None:
    font = textpath_font("Arial")
    bounds = fitted_text_path("Hx", font, BOX, trim=True).boundingRect()
    assert bounds.height() == pytest.approx(BOX.height(), abs=0.5)
    assert bounds.width() == pytest.approx(BOX.width(), abs=0.5)
    loose = fitted_text_path("Hx", font, BOX).boundingRect()
    assert loose.height() < BOX.height() * 0.8


@pytest.mark.parametrize("text", ["", "  ", "\n"])
def test_blank_text_draws_nothing(qapp: Any, text: str) -> None:
    for preset in ("textPlain", "textArchUp", "textWave1"):
        assert fitted_text_path(text, textpath_font("Arial"), BOX, preset).isEmpty()


def test_outline_and_missing_fill_are_painted(qapp: Any, tmp_path: Path) -> None:
    path = _variant(
        tmp_path,
        ('fillcolor="black"', 'filled="f" strokecolor="red" strokeweight="1.5pt"'),
    )
    image = _painted(_shape(path))
    colours = {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }
    assert "#ff0000" in colours and "#000000" not in colours


def test_flipped_word_art_is_mirrored(qapp: Any, tmp_path: Path) -> None:
    plain = _painted(_shape())
    path = _variant(tmp_path, ("height:134.8pt", "height:134.8pt;flip:y"))
    flipped = _painted(_shape(path))
    middle = range(140, 186)
    assert _top_ink(plain, middle) < 30 < _top_ink(flipped, middle)


def test_shadow_is_that_of_the_letters(qapp: Any, tmp_path: Path) -> None:
    shadow = '<v:shadow on="t" color="#00ff00" offset="4pt,4pt"/>'
    image = _painted(_shape(_variant(tmp_path, ('<v:shadow color="#868686"/>', shadow))))
    green = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if (c := image.pixelColor(x, y)).green() > 200 and c.red() < 50
    ]
    assert green
    assert (image.width() // 2, image.height() - 30) not in green  # below the arch


def test_malformed_adjustment_falls_back_to_the_preset(qapp: Any, tmp_path: Path) -> None:
    path = _variant(tmp_path, ('adj="11796480"', 'adj="bad"'))
    assert _shape(path).raw_data["vml_wordart"]["adj"] is None
    assert _top_ink(_painted(_shape(path)), range(140, 186)) <= 24
