# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Embedded OLE objects are shown by the preview picture of their VML shape (#1192)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from atboffice.modules.presentation.views.picture_painter import decode_picture_bytes
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.view import SpreadsheetView

CRAFT = Path(__file__).parents[3] / "docs/excel/craft"
STRICT = CRAFT / "openxml-sdk__409b017a93e1__OLE-O12-XL-OLE.xlsx"
MACRO = CRAFT / "poi__17ca90431c83__ExcelWithAttachments.xlsm"
VML = "xl/drawings/vmlDrawing1.vml"


def _spans(controls: list[FloatingObject]) -> list[tuple[int, int, int, int]]:
    return [(c.from_point.row, c.from_point.col, c.to_point.row, c.to_point.col) for c in controls]


def _with_vml(path: Path, old: str, new: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == VML:
                assert old.encode() in data
                data = data.replace(old.encode(), new.encode())
            dst.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("path", "spans", "framed"),
    [
        (STRICT, [(0, 0, 12, 3), (16, 1, 26, 5), (31, 1, 32, 1)], [True, True, True]),
        (
            MACRO,
            [(17, 7, 28, 11), (23, 4, 26, 5), (29, 0, 32, 6), (34, 4, 44, 7)],
            [False, False, False, True],
        ),
    ],
    ids=["strict", "macro-enabled"],
)
def test_previews_are_read_with_their_place_and_frame(
    path: Path, spans: list[tuple[int, int, int, int]], framed: list[bool]
) -> None:
    sheet = read_xlsx(path).sheets[0]
    previews = sheet.form_controls
    assert [p.kind for p in previews] == ["image"] * len(spans)
    assert _spans(previews) == spans
    assert [p.line_visible for p in previews] == framed
    assert [p.fill_type == "solid" for p in previews] == framed
    assert all(decode_picture_bytes(p.image_data or b"") is not None for p in previews)
    # They are not drawings: a save must not write a second copy of them.
    assert not [d for d in sheet.drawings if d.kind == "image"]


def _grab(qtbot, path: Path) -> tuple[SpreadsheetView, QImage]:
    view = SpreadsheetView(read_xlsx(path))
    qtbot.addWidget(view)
    view.resize(1200, 800)
    view.show()
    qtbot.waitExposed(view)
    return view, view.grid.object_layer.grab().toImage()


def test_previews_are_painted(qtbot) -> None:
    view, image = _grab(qtbot, STRICT)
    layer = view.grid.object_layer
    bitmap, slide = (layer.get_object_rect(c) for c in view.model.form_controls[:2])
    ratio = image.devicePixelRatio()

    def at(x: int, y: int) -> str:
        return QColor(image.pixel(round(x * ratio), round(y * ratio))).name()

    assert at(bitmap.right() - 20, bitmap.top() + 20) == "#c0c0c0"
    assert at(slide.left() + 10, slide.top() + 10) == "#ffffff"
    ink = {
        at(x, slide.center().y() - 15 + y)
        for x in range(slide.left() + 60, slide.right() - 60)
        for y in range(12)
    }
    assert min(QColor(c).lightness() for c in ink) < 100  # "Embedded Slide"


@pytest.mark.parametrize("path", [STRICT, MACRO], ids=["strict", "macro-enabled"])
def test_an_edited_workbook_keeps_every_part_of_the_objects(path: Path) -> None:
    book = read_xlsx(path)
    book.sheets[0].set_cell_value(50, 9, "edited")
    data = write_xlsx(book)
    kept = ("xl/embeddings/", "xl/media/", "xl/vbaProject.bin", VML)
    with zipfile.ZipFile(path) as before, zipfile.ZipFile(io.BytesIO(data)) as after:
        names = [n for n in before.namelist() if n.startswith(kept)]
        assert any("embeddings" in n for n in names)
        assert [n for n in names if before.read(n) != after.read(n)] == []
        assert sorted(n for n in after.namelist() if n.startswith(kept)) == sorted(names)
        sheet = "xl/worksheets/sheet1.xml"
        assert after.read(sheet).count(b"<oleObject ") == before.read(sheet).count(b"<oleObject ")
    again = read_xlsx(data).sheets[0]
    assert _spans(again.form_controls) == _spans(book.sheets[0].form_controls)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('o:relid="rId2"', 'o:relid="rId99"'),
        ("margin-left:48pt;margin-top:240pt", "visibility:hidden;margin-left:48pt"),
        ('id="_x0000_s1026"', 'id="_x0000_s9999"'),
    ],
    ids=["no picture", "hidden", "not an OLE object"],
)
def test_shapes_without_a_preview_are_left_out(old: str, new: str) -> None:
    sheet = read_xlsx(_with_vml(STRICT, old, new)).sheets[0]
    assert _spans(sheet.form_controls) == [(0, 0, 12, 3), (31, 1, 32, 1)]


def test_a_shape_without_an_anchor_is_placed_by_its_style() -> None:
    data = _with_vml(STRICT, "1, 0, 16, 0, 5, 11, 26, 0", "")
    preview = read_xlsx(data).sheets[0].form_controls[1]
    assert preview.abs_rect == (64, 320, 267, 200)
