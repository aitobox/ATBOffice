# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Header/footer layout and paint fidelity (#476)."""

from __future__ import annotations

import io
import zipfile

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import layout_hf_story, paginate_document
from atboffice.modules.writer.models.document import (
    BreakItem,
    Cell,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Row,
    Story,
    Table,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.properties import DocGridProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView


class _TextRecorder(QPainter):
    def __init__(self, target: QImage) -> None:
        super().__init__(target)
        self.drawn: list[tuple[float, str]] = []

    def drawText(self, *args) -> None:  # type: ignore[override]
        if len(args) >= 2 and isinstance(args[0], QPointF) and isinstance(args[1], str):
            self.drawn.append((args[0].y(), args[1]))
        super().drawText(*args)


def _paint_page(canvas: WriterCanvasView, page_index: int = 0) -> _TextRecorder:
    page = canvas.pagination.pages[page_index]
    img = QImage(900, 1200, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = _TextRecorder(img)
    rect = QRectF(0.0, 0.0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    return painter


def _doc_with_header(blocks: list) -> Document:
    doc = Document()
    doc.sect.refs["hdr"]["default"] = "hdr"
    doc.hf["hdr"] = Story(kind="header", blocks=blocks)
    doc.main.blocks = [Paragraph(runs=[TextItem(text="Body")])]
    reindex(doc)
    return doc


def test_page_anchored_header_shape_ignores_header_distance() -> None:
    """A page-relative anchor in a header sits at its page offset, whatever w:header says."""
    doc = Document()
    doc.sect.hdr = 0.0
    doc.sect.mt = 45.1
    shp = ShapeItem(
        width=35.0,
        height=9.0,
        float_pr=FloatProperties(
            wrap=WrapMode.IN_FRONT,
            pos_h=PositionH(rel="page", offset=358.6),
            pos_v=PositionV(rel="page", offset=39.8),
        ),
        story=Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text="新版前言")])]),
    )
    story = Story(
        kind="header", blocks=[Paragraph(runs=[TextItem(text="x")]), Paragraph(runs=[shp])]
    )
    hf = layout_hf_story(doc, story, doc.sect, 400.0, "header", 0.0)
    assert len(hf.float_boxes) == 1
    assert abs(hf.float_boxes[0].y - 39.8) < 0.01
    assert abs(hf.float_boxes[0].x - 358.6) < 0.01


def test_multi_paragraph_header_lines_stack(qapp: QApplication) -> None:
    doc = _doc_with_header(
        [
            Paragraph(runs=[TextItem(text="Alpha")]),
            Paragraph(runs=[TextItem(text="Bravo")]),
        ]
    )
    canvas = WriterCanvasView(doc=doc)
    hf = canvas.pagination.pages[0].header
    assert hf is not None and len(hf.fragments) == 2
    assert hf.fragments[1].top > hf.fragments[0].top

    ys = {t: y for y, t in _paint_page(canvas).drawn}
    assert ys["Bravo"] - ys["Alpha"] > 5.0


def test_header_table_is_laid_out_and_painted(qapp: QApplication) -> None:
    table = Table(
        grid=[100.0, 100.0],
        rows=[
            Row(
                cells=[
                    Cell(blocks=[Paragraph(runs=[TextItem(text="Left")])]),
                    Cell(blocks=[Paragraph(runs=[TextItem(text="Right")])]),
                ]
            )
        ],
    )
    doc = _doc_with_header([table, Paragraph(runs=[TextItem(text="Below")])])
    canvas = WriterCanvasView(doc=doc)
    hf = canvas.pagination.pages[0].header
    assert hf is not None
    assert hf.fragments[0].table_layout is not None
    assert hf.fragments[1].top >= hf.fragments[0].table_layout.height
    assert hf.height > hf.fragments[0].table_layout.height

    texts = [t for _y, t in _paint_page(canvas).drawn]
    assert "Left" in texts and "Right" in texts and "Below" in texts


def test_header_table_cells_evaluate_page_fields() -> None:
    cell_para = Paragraph(
        runs=[
            FieldBeginItem(field_type="PAGE", instr=" PAGE "),
            FieldSeparateItem(),
            TextItem(text="1"),
            FieldEndItem(),
        ]
    )
    table = Table(grid=[100.0], rows=[Row(cells=[Cell(blocks=[cell_para])])])
    doc = _doc_with_header([table])
    doc.main.blocks = [
        Paragraph(runs=[TextItem(text="p1"), BreakItem(break_type="page")]),
        Paragraph(runs=[TextItem(text="p2")]),
    ]
    reindex(doc)
    res = paginate_document(doc)
    tl = res.pages[1].header.fragments[0].table_layout
    line = tl.rows[0].cells[0].block_layouts[0].lines[0]
    assert "".join(po.text for po in line.portions if po.text) == "2"


def test_header_lines_do_not_snap_to_body_doc_grid() -> None:
    doc = Document()
    doc.sect.doc_grid = DocGridProperties(type="lines", line_pitch=40.0)
    story = Story(kind="header", blocks=[Paragraph(runs=[TextItem(text="Header")])])
    hf = layout_hf_story(doc, story, doc.sect, 400.0, "header", 36.0)
    assert hf.fragments[0].lines[0].height < 40.0
    # The body still snaps to the grid.
    assert doc.sect.doc_grid.line_pitch == 40.0


def _docx_with_settings(settings_body: str) -> bytes:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text="x")])]
    reindex(doc)
    src = write_docx(doc)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src)) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/settings.xml":
                data = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:settings xmlns:w="http://schemas.openxmlformats.org/'
                    f'wordprocessingml/2006/main">{settings_body}</w:settings>'
                ).encode()
            zout.writestr(item, data)
    return out.getvalue()


def test_even_and_odd_headers_val_zero_is_false() -> None:
    doc = read_docx(_docx_with_settings('<w:evenAndOddHeaders w:val="0"/>'))
    assert doc.settings["evenAndOddHeaders"] is False


def test_even_and_odd_headers_on_off_values() -> None:
    assert read_docx(_docx_with_settings("<w:evenAndOddHeaders/>")).settings["evenAndOddHeaders"]
    assert read_docx(_docx_with_settings('<w:evenAndOddHeaders w:val="true"/>')).settings[
        "evenAndOddHeaders"
    ]
    assert not read_docx(_docx_with_settings('<w:evenAndOddHeaders w:val="off"/>')).settings[
        "evenAndOddHeaders"
    ]


def test_even_and_odd_headers_zero_uses_default_header_on_even_pages() -> None:
    doc = read_docx(_docx_with_settings('<w:evenAndOddHeaders w:val="0"/>'))
    doc.sect.refs["hdr"]["default"] = "def"
    doc.sect.refs["hdr"]["even"] = "even"
    doc.hf["def"] = Story(kind="header", blocks=[Paragraph(runs=[TextItem(text="Default")])])
    doc.hf["even"] = Story(kind="header", blocks=[Paragraph(runs=[TextItem(text="Even")])])
    doc.main.blocks = [
        Paragraph(runs=[TextItem(text="p1"), BreakItem(break_type="page")]),
        Paragraph(runs=[TextItem(text="p2")]),
    ]
    reindex(doc)
    res = paginate_document(doc)
    assert res.pages[1].header.story is doc.hf["def"]
