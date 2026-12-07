# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edits to imported DOCX drawings and WordArt survive save/reopen (issue #502)."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest

from atboffice.modules.common.wordart_gallery import WA_STYLES, render_wordart_png, wordart_spec
from atboffice.modules.writer.io import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.views import canvas_object_commands as cmds

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
    b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

_DOC = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<w:body><w:p><w:r><w:drawing>
<wp:anchor distT="0" distB="0" distL="114300" distR="114300" simplePos="0"
 relativeHeight="5" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
<wp:simplePos x="0" y="0"/>
<wp:positionH relativeFrom="column"><wp:posOffset>381000</wp:posOffset></wp:positionH>
<wp:positionV relativeFrom="page"><wp14:pctPosVOffset>20000</wp14:pctPosVOffset></wp:positionV>
<wp:extent cx="2540000" cy="1270000"/><wp:effectExtent l="0" t="0" r="0" b="0"/>
<wp:wrapSquare wrapText="bothSides"/>
<wp:docPr id="2" name="Banner"/>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
<pic:pic><pic:nvPicPr><pic:cNvPr id="2" name="Banner"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="rIdImg1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2540000" cy="1270000"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:effectLst><a:glow rad="1"/></a:effectLst>
</pic:spPr></pic:pic></a:graphicData></a:graphic></wp:anchor>
</w:drawing></w:r></w:p></w:body></w:document>"""


def _package() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            f'package/2006/relationships"><Relationship Id="rId1" Type="{_REL}/officeDocument"'
            ' Target="word/document.xml"/></Relationships>',
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            f'package/2006/relationships"><Relationship Id="rIdImg1" Type="{_REL}/image"'
            ' Target="media/image1.png"/></Relationships>',
        )
        zf.writestr("word/document.xml", _DOC)
        zf.writestr("word/media/image1.png", _PNG)
    return buf.getvalue()


def _picture(doc: Any) -> PictureItem:
    return next(
        it for p in doc.main.blocks for it in getattr(p, "runs", []) if isinstance(it, PictureItem)
    )


def test_imported_drawing_has_raw_xml_and_unchanged_save_keeps_it() -> None:
    pic = _picture(read_docx(_package()))
    assert pic.raw_xml
    out = write_docx(read_docx(_package()))
    assert "a:glow" in zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()


def test_geometry_edits_to_imported_drawing_survive_save() -> None:
    doc = read_docx(_package())
    pic = _picture(doc)
    assert pic.float_pr is not None
    pic.width, pic.height = 150.0, 75.0
    pic.rotation = 30.0
    pic.float_pr.z_index = 9
    pic.float_pr.behind = True
    pic.float_pr.pos_h.offset = 55.0
    pic.float_pr.pos_v.percent = 35.0

    out = write_docx(doc)
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    assert "a:glow" in xml  # unmodelled effect is kept

    again = _picture(read_docx(out))
    assert again.width == pytest.approx(150.0)
    assert again.height == pytest.approx(75.0)
    assert again.rotation == pytest.approx(30.0)
    assert again.float_pr.z_index == 9
    assert again.float_pr.behind is True
    assert again.float_pr.pos_h.offset == pytest.approx(55.0)
    assert again.float_pr.pos_v.percent == pytest.approx(35.0)


def test_percentage_position_round_trips_for_regenerated_drawing() -> None:
    doc = read_docx(_package())
    pic = _picture(doc)
    pic.raw_xml = None  # force the writer to build the drawing from the model
    pic.raw_data["bytes"] = _PNG
    out = write_docx(doc)
    again = _picture(read_docx(out))
    assert again.float_pr.pos_v.percent == pytest.approx(20.0)


class _FakeCanvas:
    def __init__(self, item: PictureItem) -> None:
        self.item = item
        self._pixmap_cache = {item.image_part: object()}

    def selected_float(self) -> PictureItem:
        return self.item

    def run_undoable(self, mutate: Any, label: str = "") -> Any:
        return mutate()


def test_wordart_shape_edit_writes_picture_bytes_and_invalidates_cache(qapp) -> None:
    spec = wordart_spec({"style": WA_STYLES[0], "text": "Hi"})
    pic = PictureItem(
        name="WordArt",
        image_part="media/wa.png",
        raw_data={"bytes": render_wordart_png(spec), "wordart_spec": spec},
    )
    before = pic.raw_data["bytes"]
    canvas = _FakeCanvas(pic)
    assert cmds.wa_set_shape(canvas, "wave") is True
    assert "image_bytes" not in pic.raw_data
    assert pic.raw_data["bytes"] != before
    assert "media/wa.png" not in canvas._pixmap_cache


def test_insert_wordart_targets_the_new_picture_only(qtbot) -> None:
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(QColor("#336699"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    assert win.insert_image_bytes(bytes(data.data()), "png", "first.png")
    first = _picture(canvas.doc)
    spec = wordart_spec({"style": WA_STYLES[1], "text": "Art"})
    assert win.insert_wordart(render_wordart_png(spec), spec)
    pics = [it for p in canvas.doc.main.paras for it in p.runs if isinstance(it, PictureItem)]
    wordarts = [p for p in pics if p.raw_data.get("is_wordart")]
    assert len(wordarts) == 1 and wordarts[0] is not first
    win.set_modified(False)
