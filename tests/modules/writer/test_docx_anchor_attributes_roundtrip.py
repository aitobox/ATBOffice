"""wp:anchor attributes survive read and write from the model (issue #574).

layoutInCell, allowOverlap, locked, simplePos, wp14:sizeRelH/V and effectExtent used
to be hard-coded by the writer, so a drawing written from the model (its stored XML
dropped by an edit) lost them.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from lxml import etree

from atboffice.modules.writer.io import read_docx, write_docx
from atboffice.modules.writer.models.drawing import FloatProperties, PictureItem

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "wp14": "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
}
_DOC_NS = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items()) + f' xmlns:r="{_REL}"'

ANCHOR = """<w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="1"
 relativeHeight="7" behindDoc="0" locked="1" layoutInCell="0" allowOverlap="0">
<wp:simplePos x="254000" y="508000"/>
<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>
<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>
<wp:extent cx="1270000" cy="1270000"/><wp:effectExtent l="12700" t="25400" r="38100" b="50800"/>
<wp:wrapSquare wrapText="bothSides"/>
<wp:docPr id="1" name="Picture 1"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="p"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="rIdImg1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
</pic:pic></a:graphicData></a:graphic>
<wp14:sizeRelH relativeFrom="margin"><wp14:pctWidth>40000</wp14:pctWidth></wp14:sizeRelH>
<wp14:sizeRelV relativeFrom="page"><wp14:pctHeight>25000</wp14:pctHeight></wp14:sizeRelV>
</wp:anchor></w:drawing>"""


def _docx(run_xml: str) -> bytes:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {_DOC_NS}><w:body><w:p><w:r>{run_xml}</w:r></w:p></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rIdImg1" Type="{_REL}/image" Target="media/image1.png"/>'
            "</Relationships>",
        )
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/media/image1.png", b"fake")
    return buf.getvalue()


def _picture(data: bytes) -> PictureItem:
    pic = read_docx(data).main.blocks[0].runs[0]
    assert isinstance(pic, PictureItem)
    return pic


def _assert_non_defaults(fp: FloatProperties) -> None:
    assert fp.layout_in_cell is False
    assert fp.allow_overlap is False
    assert fp.locked is True
    assert fp.use_simple_pos is True
    assert fp.simple_pos == (pytest.approx(20.0), pytest.approx(40.0))
    assert fp.size_rel_h == ("margin", pytest.approx(0.4))
    assert fp.size_rel_v == ("page", pytest.approx(0.25))
    eff = fp.effect_extent
    assert (eff.left, eff.top, eff.right, eff.bottom) == (1.0, 2.0, 3.0, 4.0)


def test_reader_models_anchor_attributes() -> None:
    _assert_non_defaults(_picture(_docx(ANCHOR)).float_pr)


def test_writer_emits_stored_anchor_attributes_when_writing_from_the_model() -> None:
    doc = read_docx(_docx(ANCHOR))
    pic: Any = doc.main.blocks[0].runs[0]
    pic.raw_xml = None  # an edit the XML patcher cannot apply: written from the model
    pic.raw_data["bytes"] = b"\x89PNG\r\n\x1a\nfake"
    data = write_docx(doc)

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    anchor = root.find(".//wp:anchor", NS)
    assert anchor is not None
    assert anchor.get("locked") == "1"
    assert anchor.get("layoutInCell") == "0"
    assert anchor.get("allowOverlap") == "0"
    assert anchor.get("simplePos") == "1"
    simple = anchor.find("wp:simplePos", NS)
    assert (simple.get("x"), simple.get("y")) == ("254000", "508000")
    eff = anchor.find("wp:effectExtent", NS)
    assert [eff.get(k) for k in "ltrb"] == ["12700", "25400", "38100", "50800"]
    names = [etree.QName(c).localname for c in anchor]
    assert names.index("graphic") < names.index("sizeRelH") < names.index("sizeRelV")
    assert anchor.find("wp14:sizeRelH/wp14:pctWidth", NS).text == "40000"

    _assert_non_defaults(_picture(data).float_pr)


def test_new_floating_objects_keep_word_defaults() -> None:
    fp = FloatProperties()
    assert (fp.layout_in_cell, fp.allow_overlap, fp.locked, fp.use_simple_pos) == (
        True,
        True,
        False,
        False,
    )
