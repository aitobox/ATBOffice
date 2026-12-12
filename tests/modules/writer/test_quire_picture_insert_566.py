# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Inserted and pasted pictures: fit, resolution, unique media parts and formats (#566)."""

from __future__ import annotations

import struct

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.ui.shell.quire_commands import insert_picture_bytes, make_picture_item


def _png(w: int, h: int, color: str = "red", dpi: float | None = None) -> bytes:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    if dpi is not None:
        dpm = round(dpi / 0.0254)
        img.setDotsPerMeterX(dpm)
        img.setDotsPerMeterY(dpm)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _canvas(doc: Document):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    reindex(doc)
    view = WriterCanvasView()
    view.resize(900, 700)
    view.set_document(doc)
    return view


def _pictures(doc: Document) -> list[PictureItem]:
    reindex(doc)
    return [it for p in doc._idx.values() for it in p["p"].runs if isinstance(it, PictureItem)]


def test_picture_in_a_column_fits_the_column_width(qapp) -> None:
    doc = Document()
    doc.sect.cols.num = 2
    para = Paragraph(runs=[TextItem("Column text")])
    doc.main.blocks = [para]
    view = _canvas(doc)
    col_w = view.pagination.pages[0].regions[0].columns[0].width
    view.controller.set_pos(DocPos(para.id, 0))

    pic = make_picture_item(view, _png(1200, 600, dpi=96), "wide.png", "png")
    assert pic is not None
    assert pic.width == pytest.approx(col_w, abs=0.5)
    assert pic.height == pytest.approx(col_w / 2, abs=0.5)


def test_picture_in_a_table_cell_fits_the_cell(qapp) -> None:
    doc = Document()
    tbl = create_simple_table(1, 3, width=300.0)
    doc.main.blocks = [tbl, Paragraph(runs=[TextItem()])]
    view = _canvas(doc)
    cell_para = tbl.rows[0].cells[1].blocks[0]
    view.controller.set_pos(DocPos(cell_para.id, 0))

    pic = make_picture_item(view, _png(800, 400, dpi=96), "cell.png", "png")
    assert pic is not None
    # The cell is 100 pt wide less its left and right margins.
    assert pic.width < 100.0
    assert pic.width > 80.0
    assert pic.height == pytest.approx(pic.width / 2, abs=0.5)


def test_tall_picture_fits_the_page_body_height(qapp) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))
    body_h = view.pagination.pages[0].body_height

    pic = make_picture_item(view, _png(200, 4000, dpi=96), "tall.png", "png")
    assert pic is not None
    assert pic.height == pytest.approx(body_h, abs=0.5)
    assert pic.width == pytest.approx(body_h / 20, abs=0.5)


def test_picture_size_uses_the_image_resolution(qapp) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))

    pic = make_picture_item(view, _png(300, 150, dpi=300), "print.png", "png")
    assert pic is not None
    # 300 px at 300 dpi is one inch.
    assert pic.width == pytest.approx(72.0, abs=0.5)
    assert pic.height == pytest.approx(36.0, abs=0.5)


def test_two_pasted_pictures_get_their_own_media_parts_and_pixels(qapp, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx

    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))

    red, blue = _png(40, 20, "red"), _png(20, 40, "blue")
    assert insert_picture_bytes(view, red, "clipboard.png", "png")
    assert insert_picture_bytes(view, blue, "clipboard.png", "png")
    first, second = _pictures(doc)
    assert first.image_part != second.image_part

    pm1 = view._resolve_pixmap(first)
    pm2 = view._resolve_pixmap(second)
    assert (pm1.width(), pm1.height()) == (40, 20)
    assert (pm2.width(), pm2.height()) == (20, 40)

    # Deleting a picture and pasting another must not show the old pixels.
    para.runs = [r for r in para.runs if r is not second]
    view.refresh_layout()
    green = _png(30, 30, "green")
    assert insert_picture_bytes(view, green, "clipboard.png", "png")
    third = _pictures(doc)[-1]
    pm3 = view._resolve_pixmap(third)
    assert (pm3.width(), pm3.height()) == (30, 30)

    path = tmp_path / "two.docx"
    write_docx(doc, path)
    back = _pictures(read_docx(path))
    sizes = []
    for pic in back:
        img = QImage()
        data = pic.raw_data.get("bytes") if isinstance(pic.raw_data, dict) else None
        if not data:
            from atboffice.vfs.opc import SourcePackage

            pkg = SourcePackage.open(path)
            part = pic.image_part.lstrip("/")
            data = pkg.read_part(part if part.startswith("word/") else f"word/{part}")
        assert img.loadFromData(data)
        sizes.append((img.width(), img.height()))
    assert sizes == [(40, 20), (30, 30)]


def _emf(width_mm: float, height_mm: float) -> bytes:
    """A minimal EMF: header record (frame in 0.01 mm) and EOF record."""
    header = bytearray(108)
    struct.pack_into("<II", header, 0, 1, 108)  # EMR_HEADER, size
    struct.pack_into("<iiii", header, 8, 0, 0, 99, 99)  # bounds (device px)
    frame = (0, 0, round(width_mm * 100), round(height_mm * 100))
    struct.pack_into("<iiii", header, 24, *frame)
    struct.pack_into("<I", header, 40, 0x464D4520)  # " EMF"
    struct.pack_into("<I", header, 44, 0x10000)  # version
    eof = struct.pack("<IIIII", 14, 20, 0, 16, 20)
    struct.pack_into("<I", header, 48, len(header) + len(eof))  # bytes
    struct.pack_into("<I", header, 52, 2)  # records
    struct.pack_into("<ii", header, 72, 1024, 768)  # device px
    struct.pack_into("<ii", header, 80, 320, 240)  # device mm
    return bytes(header) + eof


def test_emf_picture_is_inserted_at_its_frame_size(qapp) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))

    pic = make_picture_item(view, _emf(25.4, 12.7), "logo.emf", "emf")
    assert pic is not None
    assert pic.width == pytest.approx(72.0, abs=0.5)
    assert pic.height == pytest.approx(36.0, abs=0.5)
    assert pic.raw_data["ext"] == "emf"
    assert pic.image_part.endswith(".emf")


def test_emf_picture_saves_with_its_content_type(qapp, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx
    from atboffice.vfs.opc import SourcePackage

    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))
    assert insert_picture_bytes(view, _emf(25.4, 12.7), "logo.emf", "emf")

    path = tmp_path / "emf.docx"
    write_docx(doc, path)
    pkg = SourcePackage.open(path)
    (pic,) = _pictures(read_docx(path))
    part = pic.image_part.lstrip("/")
    part = part if part.startswith("word/") else f"word/{part}"
    assert part.endswith(".emf")
    assert pkg.get_content_type(part) == "image/x-emf"
    assert pic.width == pytest.approx(72.0, abs=0.5)


def test_svg_picture_is_inserted_as_png(qapp) -> None:
    doc = Document()
    para = Paragraph(runs=[TextItem()])
    doc.main.blocks = [para]
    view = _canvas(doc)
    view.controller.set_pos(DocPos(para.id, 0))
    svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="48">'
        b'<rect width="96" height="48" fill="blue"/></svg>'
    )
    pic = make_picture_item(view, svg, "shape.svg", "svg")
    assert pic is not None
    assert pic.width == pytest.approx(72.0, abs=0.5)
    assert pic.height == pytest.approx(36.0, abs=0.5)
    assert pic.raw_data["ext"] == "png"
    assert QImage.fromData(pic.raw_data["bytes"]).width() >= 96


def test_insert_picture_reports_an_image_that_cannot_be_read(qapp, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from atboffice.ui.shell.quire_window import QuireWindow

    bad = tmp_path / "broken.png"
    bad.write_bytes(b"not a picture")
    filters: list[str] = []

    def fake_open(_parent, _title, _dir, flt):
        filters.append(flt)
        return str(bad), ""

    warnings: list[str] = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(fake_open))
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda _p, _t, text, *a, **k: warnings.append(text))
    )
    win = QuireWindow()
    try:
        cmds = win.toolbar_commands
        assert cmds.insert_picture() is False
        assert warnings and "broken.png" in warnings[0]
        for ext in ("*.emf", "*.wmf", "*.svg", "*.tif"):
            assert ext in filters[0]
        assert not win.writer_view.canvas_view.can_undo()
    finally:
        win.set_modified(False)
        win.close()
