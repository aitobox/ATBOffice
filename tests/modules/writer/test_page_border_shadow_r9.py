# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shadow and frame of borders: kept in the file, and painted round the page (#1047)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Cell, Document, Paragraph, Row, Table, TextItem
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

SHADOWED = (
    Path(__file__).parents[2] / "docs/word/craft/libreoffice__0997b61cc6b8__page-border-shadow.docx"
)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SIDES = ("top", "left", "bottom", "right")


def _saved_body(doc: Document, path: Path) -> Any:
    write_docx(doc, path)
    with zipfile.ZipFile(path) as package:
        return ET.fromstring(package.read("word/document.xml"))


def _page_image(doc: Document) -> tuple[QImage, WriterCanvasView]:
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_borders(painter, rect, page)
    painter.end()
    return image, canvas


def test_shadow_of_the_page_border_survives_a_save(qapp: Any, tmp_path: Path) -> None:
    doc = read_docx(SHADOWED)
    assert all(doc.sect.pg_borders[side].shadow for side in SIDES)
    body = _saved_body(doc, tmp_path / "out.docx")
    borders = body.find(f".//{W}pgBorders")
    assert dict(borders.attrib) == {f"{W}offsetFrom": "page"}
    for side in SIDES:
        attrs = {k.removeprefix(W): v for k, v in borders.find(f"{W}{side}").attrib.items()}
        assert attrs == {
            "val": "single",
            "sz": "48",
            "space": "24",
            "color": "FFFF00",
            "shadow": "1",
        }
    with zipfile.ZipFile(SHADOWED) as old, zipfile.ZipFile(tmp_path / "out.docx") as new:
        assert set(old.namelist()) <= set(new.namelist())


def test_frame_display_and_order_survive_and_plain_borders_gain_nothing(
    qapp: Any, tmp_path: Path
) -> None:
    doc = Document()
    doc.sect.pg_borders = {
        "top": BorderProperties("single", 1.0, "FF0000", 4.0, frame=True),
        "left": BorderProperties("single", 1.0, "FF0000", 4.0),
    }
    doc.sect.pg_borders_display = "firstPage"
    doc.sect.pg_borders_z_order = "back"
    first, second = tmp_path / "a.docx", tmp_path / "b.docx"
    write_docx(doc, first)
    borders = _saved_body(read_docx(first), second).find(f".//{W}pgBorders")
    assert (borders.get(f"{W}display"), borders.get(f"{W}zOrder")) == ("firstPage", "back")
    assert borders.find(f"{W}top").get(f"{W}frame") == "1"
    assert borders.find(f"{W}top").get(f"{W}shadow") is None
    assert set(borders.find(f"{W}left").attrib) == {
        f"{W}{k}" for k in ("val", "sz", "space", "color")
    }


def test_shadow_survives_on_paragraph_run_and_cell_borders(qapp: Any, tmp_path: Path) -> None:
    doc = Document()
    border = BorderProperties("single", 1.0, "auto", shadow=True)
    para = Paragraph(runs=[TextItem("text")])
    para.p_pr.borders = {"bottom": border}
    para.runs[0].r_pr.bdr = border
    cells = [Cell(blocks=[Paragraph()]), Cell(blocks=[Paragraph()])]
    cells[0].tc_pr.borders = {"top": border}
    cells[1].tc_pr.borders = {"top": BorderProperties("single", 1.0, "auto")}
    doc.main.blocks[:] = [para, Table(rows=[Row(cells=cells)]), Paragraph()]
    write_docx(doc, tmp_path / "a.docx")
    body = _saved_body(read_docx(tmp_path / "a.docx"), tmp_path / "b.docx")
    assert body.find(f".//{W}pBdr/{W}bottom").get(f"{W}shadow") == "1"
    assert body.find(f".//{W}bdr").get(f"{W}shadow") == "1"
    tops = body.findall(f".//{W}tcBorders/{W}top")
    assert [t.get(f"{W}shadow") for t in tops] == ["1", None]


def test_shadow_is_painted_outside_the_right_and_bottom_borders(qapp: Any) -> None:
    image, canvas = _page_image(read_docx(SHADOWED))
    px = canvas.pt_to_px
    middle_x, middle_y = image.width() // 2, image.height() // 2
    # The 6 pt border is centred 24 pt from the edge; its shadow fills the next 6 pt.
    right, bottom = image.width() - px(24.0), image.height() - px(24.0)

    def colour(x: float, y: float) -> str:
        return image.pixelColor(int(x), int(y)).name()

    assert colour(right, middle_y) == colour(middle_x, bottom) == "#ffff00"
    assert colour(right + px(6), middle_y) == colour(middle_x, bottom + px(6)) == "#000000"
    assert colour(right + px(6), bottom + px(6)) == "#000000"
    assert colour(right + px(10.5), middle_y) == "#ffffff"
    # Nothing on the other two sides, nor beside the upper right corner.
    assert colour(px(18), middle_y) == colour(middle_x, px(18)) == "#ffffff"
    assert colour(right + px(6), px(24)) == "#ffffff"


@pytest.mark.parametrize("side", ["right", "bottom"])
def test_only_a_side_with_a_shadow_casts_one(qapp: Any, side: str) -> None:
    doc = read_docx(SHADOWED)
    for name, border in doc.sect.pg_borders.items():
        border.shadow = name == side
    image, canvas = _page_image(doc)
    out = canvas.pt_to_px(18.0)
    at_right = image.pixelColor(int(image.width() - out), image.height() // 2).name()
    at_bottom = image.pixelColor(image.width() // 2, int(image.height() - out)).name()
    assert (at_right == "#000000", at_bottom == "#000000") == (side == "right", side == "bottom")


def test_page_border_tab_keeps_the_shadow(qtbot: Any) -> None:
    from atboffice.modules.writer.dialogs.borders_shading import BordersShadingDialog

    dialog = BordersShadingDialog(page_borders=read_docx(SHADOWED).sect.pg_borders)
    qtbot.addWidget(dialog)
    assert all(border.shadow for border in dialog.page_borders().values())
    plain = BordersShadingDialog()
    qtbot.addWidget(plain)
    plain.combo_page_setting.setCurrentIndex(1)
    assert not any(border.shadow for border in plain.page_borders().values())
