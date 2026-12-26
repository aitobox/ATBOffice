# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text watermarks stored as VML text paths fill their shape in one line (#1050)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.shape_painter import paint_shape

WATERMARK = (
    Path(__file__).parents[3] / "docs/word/craft/openxml-sdk__018388823771__"
    "chinese_watermark_with_font_size_color_specified.docx"
)
HEADER = "word/header2.xml"


def _shape(path: Path = WATERMARK) -> ShapeItem:
    doc = read_docx(path)
    return next(
        run
        for story in doc.hf.values()
        for para in story.blocks
        for run in para.runs
        if isinstance(run, ShapeItem)
    )


def _variant(tmp_path: Path, old: str, new: str) -> Path:
    path = tmp_path / "variant.docx"
    with zipfile.ZipFile(WATERMARK) as source, zipfile.ZipFile(path, "w") as out:
        for name in source.namelist():
            data = source.read(name)
            if name == HEADER:
                assert old in data.decode()
                data = data.decode().replace(old, new).encode()
            out.writestr(name, data)
    return path


def _painted(shape: ShapeItem) -> QImage:
    """The shape unrotated on white, one pixel for a point, with 50 around it."""
    shape.rotation = 0.0
    image = QImage(int(shape.width) + 100, int(shape.height) + 100, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_shape(painter, shape, QRectF(50, 50, shape.width, shape.height), 1.0)
    painter.end()
    return image


def _ink(image: QImage, columns: range) -> list[tuple[int, int]]:
    return [
        (x, y)
        for x in columns
        for y in range(image.height())
        if image.pixelColor(x, y) != QColor("white")
    ]


def test_both_characters_fill_the_shape_in_one_line(qapp: Any) -> None:
    shape = _shape()
    assert (shape.width, shape.height, shape.insets) == (288.0, 144.0, (0.0, 0.0, 0.0, 0.0))
    image = _painted(shape)
    for columns in (range(50, 194), range(194, 338)):
        ink = _ink(image, columns)
        xs, ys = [x for x, _y in ink], [y for _x, y in ink]
        # Each of the two takes up half the width and most of the height.
        assert max(xs) - min(xs) > 110
        assert max(ys) - min(ys) > 110
        assert 50 <= min(ys) and max(ys) <= 194
    assert not _ink(image, range(0, 50)) and not _ink(image, range(338, 388))


def test_opacity_of_the_fill_is_that_of_the_text(qapp: Any, tmp_path: Path) -> None:
    def darkest(shape: ShapeItem) -> QColor:
        image = _painted(shape)
        return min(
            (image.pixelColor(x, y) for x, y in _ink(image, range(50, 338))),
            key=lambda c: c.green(),
        )

    half = darkest(_shape())
    assert half.red() == 255 and half.green() == pytest.approx(128, abs=2)
    full = _variant(tmp_path, '<v:fill opacity=".5"/>', "")
    assert darkest(_shape(full)).green() == 0


def test_page_shows_the_whole_watermark_across_its_centre(qapp: Any) -> None:
    canvas = WriterCanvasView(read_docx(WATERMARK))
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    red = [
        (x, y)
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
        if (c := image.pixelColor(x, y)).red() > 240 and c.green() < 230
    ]
    # Rising from the lower left to the upper right on both sides of the centre.
    px = canvas.pt_to_px(1.0)
    centre_x = (page.body_left + page.body_width / 2.0) * px
    centre_y = image.height() / 2.0
    lower = [p for p in red if p[0] < centre_x and p[1] > centre_y]
    upper = [p for p in red if p[0] > centre_x and p[1] < centre_y]
    assert len(lower) > 1000 and len(upper) > 1000
    xs, ys = [x for x, _y in red], [y for _x, y in red]
    assert (min(xs) + max(xs)) / 2.0 == pytest.approx(centre_x, abs=20 * px)
    assert (min(ys) + max(ys)) / 2.0 == pytest.approx(centre_y, abs=20 * px)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Later watermarks of a file name the shape type without repeating it.
        ('<v:textpath on="t" fitshape="t"/>', ""),
        ('o:spt="136" adj', "adj"),
    ],
)
def test_shape_type_need_not_say_that_the_text_is_fitted(
    qapp: Any, tmp_path: Path, old: str, new: str
) -> None:
    assert _shape(_variant(tmp_path, old, new)).raw_data["vml_wordart"]["preset"] == "textPlain"


def test_text_that_is_not_fitted_stays_a_line_of_text(qapp: Any, tmp_path: Path) -> None:
    path = _variant(tmp_path, 'string="保密"', 'fitshape="f" string="保密"')
    shape = _shape(path)
    assert "vml_wordart" not in shape.raw_data
    assert shape.text_wrap == "none"


def test_watermark_is_saved_as_it_was(qapp: Any, tmp_path: Path) -> None:
    write_docx(read_docx(WATERMARK), tmp_path / "out.docx")
    with zipfile.ZipFile(WATERMARK) as old, zipfile.ZipFile(tmp_path / "out.docx") as new:
        assert set(old.namelist()) <= set(new.namelist())
        saved = [
            text
            for name in new.namelist()
            if name.startswith("word/header")
            and "PowerPlusWaterMarkObject" in (text := new.read(name).decode())
        ]
    assert len(saved) == 1
    for kept in ('string="保密"', 'fitshape="t"', 'opacity=".5"', "rotation:315", "SimSun-ExtB"):
        assert kept in saved[0]
