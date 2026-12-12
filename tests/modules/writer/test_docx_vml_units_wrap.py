"""Legacy VML pictures: lengths in every unit, w10:wrap and mso-position-* (issue #571)."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.writer.io import read_docx
from atboffice.modules.writer.models.drawing import PictureItem, WrapMode, WrapSide

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _docx_with_vml(shape_style: str, wrap_xml: str = "") -> bytes:
    doc_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:v="urn:schemas-microsoft-com:vml"
            xmlns:w10="urn:schemas-microsoft-com:office:word"
            xmlns:r="{_REL}">
  <w:body><w:p><w:r><w:pict>
    <v:shape id="p1" style="{shape_style}">
      <v:imagedata r:id="rIdImg1"/>
      {wrap_xml}
    </v:shape>
  </w:pict></w:r></w:p></w:body>
</w:document>"""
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


def _picture(shape_style: str, wrap_xml: str = "") -> PictureItem:
    doc = read_docx(_docx_with_vml(shape_style, wrap_xml))
    pic = doc.main.blocks[0].runs[0]
    assert isinstance(pic, PictureItem)
    return pic


@pytest.mark.parametrize(
    ("length", "points"),
    [
        ("2.54cm", 72.0),
        ("25.4mm", 72.0),
        ("914400emu", 72.0),
        ("6pc", 72.0),
        ("1in", 72.0),
        ("96px", 72.0),
        ("96", 72.0),
        ("72pt", 72.0),
    ],
)
def test_vml_lengths_convert_to_points(length: str, points: float) -> None:
    pic = _picture(
        f"position:absolute;width:{length};height:{length};margin-left:{length};margin-top:{length}"
    )
    assert pic.width == pytest.approx(points)
    assert pic.height == pytest.approx(points)
    assert pic.float_pr is not None
    assert pic.float_pr.pos_h.offset == pytest.approx(points)
    assert pic.float_pr.pos_v.offset == pytest.approx(points)


def test_malformed_vml_length_never_reaches_layout_as_string() -> None:
    pic = _picture("position:absolute;width:auto;height:1in;margin-left:oops")
    assert isinstance(pic.width, float)
    assert pic.height == pytest.approx(72.0)
    assert pic.float_pr is not None
    assert isinstance(pic.float_pr.pos_h.offset, float)


@pytest.mark.parametrize(
    ("wrap_xml", "z_index", "mode"),
    [
        ('<w10:wrap type="square"/>', 1, WrapMode.SQUARE),
        ('<w10:wrap type="tight"/>', 1, WrapMode.TIGHT),
        ('<w10:wrap type="through"/>', 1, WrapMode.THROUGH),
        ('<w10:wrap type="topAndBottom"/>', 1, WrapMode.TOP_BOTTOM),
        ('<w10:wrap type="none"/>', 1, WrapMode.IN_FRONT),
        ("", 1, WrapMode.IN_FRONT),
        ("", -1, WrapMode.BEHIND),
    ],
)
def test_vml_wrap_type_maps_to_wrap_mode(wrap_xml: str, z_index: int, mode: WrapMode) -> None:
    pic = _picture(f"position:absolute;width:1in;height:1in;z-index:{z_index}", wrap_xml)
    assert pic.float_pr is not None
    assert pic.float_pr.wrap == mode


def test_vml_wrap_side_and_distances() -> None:
    pic = _picture(
        "position:absolute;width:1in;height:1in;mso-wrap-distance-left:0.5in;"
        "mso-wrap-distance-top:2mm",
        '<w10:wrap type="square" side="left"/>',
    )
    assert pic.float_pr is not None
    assert pic.float_pr.side == WrapSide.LEFT
    assert pic.float_pr.dist.left == pytest.approx(36.0)
    assert pic.float_pr.dist.top == pytest.approx(72.0 / 25.4 * 2)


def test_vml_mso_position_maps_to_anchor() -> None:
    pic = _picture(
        "position:absolute;width:1in;height:1in;"
        "mso-position-horizontal:center;mso-position-horizontal-relative:page;"
        "mso-position-vertical:bottom;mso-position-vertical-relative:margin"
    )
    assert pic.float_pr is not None
    assert pic.float_pr.pos_h.rel == "page"
    assert pic.float_pr.pos_h.align == "center"
    assert pic.float_pr.pos_v.rel == "margin"
    assert pic.float_pr.pos_v.align == "bottom"


def test_vml_absolute_position_keeps_offsets_relative_to_text() -> None:
    pic = _picture(
        "position:absolute;width:1in;height:1in;margin-left:1cm;margin-top:2cm;"
        "mso-position-horizontal:absolute;mso-position-vertical-relative:line"
    )
    assert pic.float_pr is not None
    assert pic.float_pr.pos_h.align is None
    assert pic.float_pr.pos_h.rel == "column"
    assert pic.float_pr.pos_v.rel == "line"
    assert pic.float_pr.pos_h.offset == pytest.approx(72.0 / 2.54)
