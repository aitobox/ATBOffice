"""Drawing edits made in Quire are written into the original XML on save (issue #572).

Crop, VML geometry, wrapping, fill and outline are patched into the imported markup,
so effects the model does not hold (glow, gradients, 3D) survive the save.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from lxml import etree

from atboffice.modules.writer.io import read_docx, write_docx
from atboffice.modules.writer.models.drawing import Crop, PictureItem, WrapMode
from atboffice.modules.writer.views import canvas_object_commands as cmds
from atboffice.modules.writer.views.float_edit import apply_crop

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "v": "urn:schemas-microsoft-com:vml",
    "w10": "urn:schemas-microsoft-com:office:word",
}
_DOC_NS = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items()) + f' xmlns:r="{_REL}"'

_GLOW = '<a:effectLst><a:glow rad="63500"><a:srgbClr val="FFC000"/></a:glow></a:effectLst>'

ANCHOR_PIC = f"""<w:drawing><wp:anchor distT="0" distB="0" distL="114300" distR="114300"
 simplePos="0" relativeHeight="5" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
<wp:simplePos x="0" y="0"/>
<wp:positionH relativeFrom="column"><wp:posOffset>12700</wp:posOffset></wp:positionH>
<wp:positionV relativeFrom="paragraph"><wp:posOffset>12700</wp:posOffset></wp:positionV>
<wp:extent cx="1270000" cy="1270000"/><wp:effectExtent l="0" t="0" r="0" b="0"/>
<wp:wrapSquare wrapText="bothSides"/>
<wp:docPr id="1" name="Picture 1"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="p"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="rIdImg1"/><a:srcRect l="10000" r="10000"/>
<a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="1270000"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{_GLOW}</pic:spPr>
</pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing>"""

INLINE_SHAPE = f"""<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">
<wp:extent cx="1270000" cy="635000"/><wp:effectExtent l="0" t="0" r="0" b="0"/>
<wp:docPr id="2" name="Shape 2"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
<wps:wsp><wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="635000"/>
</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
<a:gradFill><a:gsLst><a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs>
<a:gs pos="100000"><a:srgbClr val="0000FF"/></a:gs></a:gsLst><a:lin ang="0"/></a:gradFill>
<a:ln w="12700"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln>{_GLOW}
<a:scene3d><a:camera prst="orthographicFront"/><a:lightRig rig="threePt" dir="t"/></a:scene3d>
</wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing>"""

VML_PIC = """<w:pict><v:shape id="vp" style="position:absolute;margin-left:1cm;margin-top:2cm;
width:2in;height:1in;z-index:3;mso-position-horizontal-relative:text"
 fillcolor="#FFFF00"><v:imagedata r:id="rIdImg1" o:title="Logo"
 xmlns:o="urn:schemas-microsoft-com:office:office"/>
<w10:wrap type="square"/></v:shape></w:pict>"""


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


def _item(doc: Any) -> Any:
    return doc.main.blocks[0].runs[0]


def _saved_body(doc: Any) -> Any:
    data = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _one(root: Any, path: str) -> Any:
    found = root.findall(path, NS)
    assert len(found) == 1, f"{path}: {len(found)} matches"
    return found[0]


def test_unedited_picture_xml_is_written_unchanged() -> None:
    doc = read_docx(_docx(ANCHOR_PIC))
    before = etree.tostring(etree.fromstring(_item(doc).raw_xml), method="c14n", exclusive=True)
    body = _saved_body(doc)
    after = etree.tostring(_one(body, ".//w:drawing"), method="c14n", exclusive=True)
    assert after == before


def test_crop_made_in_quire_writes_new_src_rect() -> None:
    doc = read_docx(_docx(ANCHOR_PIC))
    pic = _item(doc)
    assert pic.crop == Crop(left=0.1, right=0.1)
    apply_crop(pic, "e", -20.0, 0.0)  # drag the right handle 20 pt inwards
    assert pic.crop.right > 0.1

    body = _saved_body(doc)
    src = _one(body, ".//a:srcRect")
    assert int(src.get("l")) == 10000
    assert int(src.get("r")) == pytest.approx(pic.crop.right * 100000, abs=1)
    ext = _one(body, ".//wp:extent")
    assert int(ext.get("cx")) == pytest.approx(pic.width * 12700, abs=1)
    _one(body, ".//a:glow")  # unmodelled effect survives

    again = _item(read_docx(write_docx(doc)))
    assert again.crop.right == pytest.approx(pic.crop.right, abs=1e-4)
    assert again.width == pytest.approx(pic.width, abs=0.01)


def test_clearing_crop_removes_src_rect_values() -> None:
    doc = read_docx(_docx(ANCHOR_PIC))
    pic = _item(doc)
    pic.crop = Crop()
    src = _saved_body(doc).find(".//a:srcRect", NS)
    assert src is None or not src.attrib


def test_vml_move_resize_rotate_is_written_back() -> None:
    doc = read_docx(_docx(VML_PIC))
    pic = _item(doc)
    assert isinstance(pic, PictureItem)
    pic.width, pic.height, pic.rotation = 200.0, 100.0, 30.0
    pic.float_pr.pos_h.offset = 50.0
    pic.float_pr.pos_v.offset = 60.0

    shape = _one(_saved_body(doc), ".//v:shape")
    style = shape.get("style")
    assert "width:200pt" in style and "height:100pt" in style
    assert "margin-left:50pt" in style and "margin-top:60pt" in style
    assert "rotation:30" in style
    assert shape.get("fillcolor") == "#FFFF00"  # untouched attributes stay

    again = _item(read_docx(write_docx(doc)))
    assert (again.width, again.height) == (pytest.approx(200.0), pytest.approx(100.0))
    assert again.rotation == pytest.approx(30.0)
    assert again.float_pr.pos_h.offset == pytest.approx(50.0)


def test_unedited_vml_picture_is_written_unchanged() -> None:
    doc = read_docx(_docx(VML_PIC))
    before = etree.tostring(etree.fromstring(_item(doc).raw_xml), method="c14n", exclusive=True)
    after = etree.tostring(_one(_saved_body(doc), ".//w:pict"), method="c14n", exclusive=True)
    assert after == before


def test_vml_wrap_change_and_inline_are_written_back() -> None:
    doc = read_docx(_docx(VML_PIC))
    pic = _item(doc)
    cmds._apply_wrap_to_item(pic, WrapMode.TOP_BOTTOM)
    assert _item(read_docx(write_docx(doc))).float_pr.wrap == WrapMode.TOP_BOTTOM

    cmds._apply_wrap_to_item(pic, WrapMode.BEHIND)
    again = _item(read_docx(write_docx(doc)))
    assert again.float_pr.wrap == WrapMode.BEHIND

    cmds._apply_wrap_to_item(pic, WrapMode.INLINE)
    shape = _one(_saved_body(doc), ".//v:shape")
    assert "position:absolute" not in shape.get("style")
    assert _item(read_docx(write_docx(doc))).float_pr is None


def test_wrap_command_keeps_effects_and_converts_inline_to_floating() -> None:
    doc = read_docx(_docx(INLINE_SHAPE))
    shape = _item(doc)
    assert shape.float_pr is None
    cmds._apply_wrap_to_item(shape, WrapMode.TIGHT)
    assert shape.raw_xml

    body = _saved_body(doc)
    anchor = _one(body, ".//wp:anchor")
    _one(anchor, "wp:wrapTight/wp:wrapPolygon")
    _one(body, ".//a:glow")
    _one(body, ".//a:gradFill")
    _one(body, ".//a:scene3d")
    assert _item(read_docx(write_docx(doc))).float_pr.wrap == WrapMode.TIGHT

    cmds._apply_wrap_to_item(shape, WrapMode.INLINE)
    body = _saved_body(doc)
    _one(body, ".//wp:inline")
    assert body.find(".//wp:anchor", NS) is None
    _one(body, ".//a:glow")


def test_wrap_change_on_anchor_replaces_only_the_wrap_element() -> None:
    doc = read_docx(_docx(ANCHOR_PIC))
    pic = _item(doc)
    cmds._apply_wrap_to_item(pic, WrapMode.IN_FRONT)
    anchor = _one(_saved_body(doc), ".//wp:anchor")
    _one(anchor, "wp:wrapNone")
    assert anchor.find("wp:wrapSquare", NS) is None
    _one(anchor, ".//a:glow")
    names = [etree.QName(c).localname for c in anchor]
    assert names.index("effectExtent") < names.index("wrapNone") < names.index("docPr")


class _Canvas:
    """The bits of QuireCanvas the object commands use."""

    def __init__(self, item: Any) -> None:
        self.item = item

    def selected_float(self) -> Any:
        return self.item

    def run_undoable(self, mutate: Any, label: str | None = None) -> Any:
        return mutate()


def test_fill_and_line_commands_patch_xml_and_keep_effects() -> None:
    doc = read_docx(_docx(INLINE_SHAPE))
    shape = _item(doc)
    canvas = _Canvas(shape)
    assert cmds.set_fill_color(canvas, "#00FF00")
    assert cmds.set_line_color(canvas, "#FF0000")
    assert cmds.draw_line_weight(canvas, 3.0)
    assert cmds.draw_dash_style(canvas, "dash")

    sp_pr = _one(_saved_body(doc), ".//wps:spPr")
    assert sp_pr.find("a:gradFill", NS) is None
    assert _one(sp_pr, "a:solidFill/a:srgbClr").get("val") == "00FF00"
    ln = _one(sp_pr, "a:ln")
    assert _one(ln, "a:solidFill/a:srgbClr").get("val") == "FF0000"
    assert ln.get("w") == str(3 * 12700)
    assert _one(ln, "a:prstDash").get("val") == "dash"
    _one(sp_pr, "a:effectLst/a:glow")
    _one(sp_pr, "a:scene3d")
    names = [etree.QName(c).localname for c in sp_pr]
    assert names.index("prstGeom") < names.index("solidFill") < names.index("ln")


def _unchanged_settings(item: Any) -> dict[str, Any]:
    from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog

    dlg = FormatObjectDialog(item)
    try:
        return dlg.get_settings()
    finally:
        dlg.deleteLater()


def test_format_object_ok_without_changes_keeps_gradient_and_glow(qtbot: Any) -> None:
    doc = read_docx(_docx(INLINE_SHAPE))
    shape = _item(doc)
    raw_before = shape.raw_xml
    assert cmds.apply_format_object_settings(shape, _unchanged_settings(shape))
    assert shape.raw_xml == raw_before

    body = _saved_body(doc)
    _one(body, ".//a:gradFill")
    _one(body, ".//a:glow")
    assert body.find(".//wps:spPr/a:solidFill", NS) is None


def test_format_object_fill_change_patches_only_the_fill(qtbot: Any) -> None:
    doc = read_docx(_docx(INLINE_SHAPE))
    shape = _item(doc)
    settings = _unchanged_settings(shape)
    settings["fill_enabled"] = True
    settings["fill_color"] = "#123456"
    assert cmds.apply_format_object_settings(shape, settings)

    sp_pr = _one(_saved_body(doc), ".//wps:spPr")
    assert _one(sp_pr, "a:solidFill/a:srgbClr").get("val") == "123456"
    assert _one(sp_pr, "a:ln").get("w") == "12700"
    _one(sp_pr, "a:effectLst/a:glow")


def test_vml_fallback_of_drawingml_is_left_untouched() -> None:
    mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    fallback = VML_PIC.replace("margin-left:1cm", "margin-left:3cm")
    run = (
        f'<mc:AlternateContent xmlns:mc="{mc}"><mc:Choice Requires="wps">{ANCHOR_PIC}'
        f"</mc:Choice><mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent>"
    )
    doc = read_docx(_docx(run))
    pic = _item(doc)
    pic.float_pr.pos_h.offset = 40.0  # an edit: the choice is patched, the fallback not
    body = _saved_body(doc)
    assert "margin-left:3cm" in _one(body, ".//v:shape").get("style")
    off = _one(body, ".//wp:positionH/wp:posOffset").text
    assert int(off) == 40 * 12700
