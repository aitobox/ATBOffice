# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger rendering parity with Excel 2010 (Epic #633: #637, #638)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.models.conditional_format import evaluate_cf_for_cell
from atboffice.modules.spreadsheet.views.object_layer import (
    AnchorType,
    FloatingObject,
    object_sheet_rect,
)
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control

XLSX_DIR = Path(__file__).parent / "docs" / "excel" / "xlsx"


# --- #637: conditional format fills and form controls ------------------------------


def test_contains_text_rule_matches_each_cell_by_its_own_text() -> None:
    sheet = read_xlsx(XLSX_DIR / "libreoffice__conditional_fmt_origin.xlsx").sheets[0]
    for r, c in ((4, 1), (1, 6)):  # B5 and G2 hold "BAC"
        res = evaluate_cf_for_cell(sheet, r, c)
        assert res is not None and res.bg_color == "#00B050"
    for r, c in ((3, 1), (0, 6)):  # B4 and G1 hold "ABC"
        assert evaluate_cf_for_cell(sheet, r, c) is None


def test_form_control_button_is_read_from_the_vml_drawing() -> None:
    sheet = read_xlsx(XLSX_DIR / "libreoffice__macro-button-form-control.xlsm").sheets[0]
    assert sheet.drawings == []  # the DrawingML copy is hidden
    (button,) = sheet.form_controls
    assert button.kind == "formButton"
    assert button.text == 'Button 1 "y" z'
    assert (button.from_point.col, button.from_point.row) == (1, 3)
    assert (button.to_point.col, button.to_point.row) == (3, 7)


def test_activex_check_boxes_are_read_with_their_placement() -> None:
    sheet = read_xlsx(XLSX_DIR / "poi__45540_form_Header.xlsx").sheets[0]
    boxes = sheet.form_controls
    assert len(boxes) == 40 and all(b.kind == "formCheckbox" for b in boxes)
    first = boxes[0]
    assert (first.from_point.col, first.from_point.row) == (5, 7)
    placed = [b for b in boxes if b.anchor_type == AnchorType.ABSOLUTE]
    assert placed and all(object_sheet_rect(b, sheet.geometry)[2] == 22 for b in placed)


def _paint(obj: FloatingObject, rect: QRect) -> QImage:
    img = QImage(rect.right() + 10, rect.bottom() + 10, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    paint_form_control(painter, obj, rect)
    painter.end()
    return img


def test_button_paints_a_raised_face(qapp) -> None:
    rect = QRect(0, 0, 120, 40)
    img = _paint(FloatingObject(kind="formButton", text=""), rect)
    assert QColor(img.pixel(60, 8)).name() == "#f0f0f0"
    assert QColor(img.pixel(119, 20)).lightness() < 120  # dark right edge


def test_check_box_paints_its_box_and_check_mark(qapp) -> None:
    rect = QRect(0, 0, 100, 20)
    empty = _paint(FloatingObject(kind="formCheckbox", text="Mr."), rect)
    checked = _paint(FloatingObject(kind="formCheckbox", text="Mr.", checked=1), rect)
    assert QColor(empty.pixel(2, 10)).lightness() < 140  # box edge
    inside = [QColor(checked.pixel(x, y)).lightness() for x in range(5, 13) for y in range(6, 14)]
    blank = [QColor(empty.pixel(x, y)).lightness() for x in range(5, 13) for y in range(6, 14)]
    assert min(inside) < 80 and min(blank) > 200


def test_worksheet_view_paints_form_controls(qapp) -> None:
    from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

    sheet = read_xlsx(XLSX_DIR / "libreoffice__macro-button-form-control.xlsm").sheets[0]
    layer = SpreadsheetObjectLayer()
    layer.set_model(sheet)
    layer.resize(800, 400)
    img = QImage(800, 400, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    layer.render(img)
    rect = layer.get_object_rect(sheet.form_controls[0])
    assert QColor(img.pixel(rect.left() + 6, rect.top() + 6)).name() == "#f0f0f0"
