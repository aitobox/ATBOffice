"""#731: opaque WMF text backgrounds, text warps, 3D pictures, theme gradients, RTL SmartArt."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.vfs import etree as ET

# -- helpers ---------------------------------------------------------------------------


def _patched(edits: dict[str, object], extra: dict[str, bytes] | None = None) -> bytes:
    """A new deck with named parts rewritten (text -> text) and extra parts added."""
    src = zipfile.ZipFile(io.BytesIO(write_pptx(Presentation.create_new())))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            edit = edits.get(item.filename)
            if callable(edit):
                data = edit(data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
        for name, data in (extra or {}).items():
            dst.writestr(name, data)
    return out.getvalue()


def _add_to_tree(fragment: str):
    return lambda xml: xml.replace("</p:spTree>", fragment + "</p:spTree>", 1)


def _png_bytes(color: str = "#C0C0C0") -> bytes:
    img = QImage(8, 4, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _ink_rows(img: QImage) -> list[int]:
    rows = []
    for y in range(img.height()):
        if any(QColor(img.pixel(x, y)).lightness() < 128 for x in range(img.width())):
            rows.append(y)
    return rows


# -- WMF: ExtTextOut with ETO_OPAQUE fills its rectangle --------------------------------


def _wmf(records: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, 0, 0, 100, 100, 1440, 0)
    checksum = 0
    for word in struct.unpack("<10H", header):
        checksum ^= word
    body = bytearray()
    for fn, params in [*records, (0x0000, b"")]:
        body += struct.pack("<IH", 3 + len(params) // 2, fn) + params
    total = 9 + len(body) // 2
    return (
        header
        + struct.pack("<H", checksum)
        + struct.pack("<HHHIHIH", 1, 9, 0x0300, total, 0, 32, 0)
        + bytes(body)
    )


def test_wmf_opaque_exttextout_paints_the_background_rectangle(qapp) -> None:
    from atboffice.vfs.metafile import render_metafile_to_image

    maroon = 0x00000080  # COLORREF 0x00BBGGRR
    data = _wmf(
        [
            (0x020B, struct.pack("<hh", 0, 0)),  # SetWindowOrg
            (0x020C, struct.pack("<hh", 100, 100)),  # SetWindowExt
            (0x0201, struct.pack("<I", maroon)),  # SetBkColor
            # ExtTextOut: y, x, count 0, ETO_OPAQUE, rectangle (l, t, r, b)
            (0x0A32, struct.pack("<hhhH4h", 0, 0, 0, 0x0002, 10, 10, 90, 90)),
        ]
    )
    img = render_metafile_to_image(data, kind="wmf", max_px=100)
    assert img is not None and not img.isNull()
    centre = QColor(img.pixel(img.width() // 2, img.height() // 2))
    assert (centre.red(), centre.green(), centre.blue()) == (128, 0, 0)


# -- a:prstTxWarp ----------------------------------------------------------------------

_WARP_SHAPE = (
    '<p:sp><p:nvSpPr><p:cNvPr id="60" name="Arch"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
    '</p:nvSpPr><p:spPr><a:xfrm><a:off x="914400" y="914400"/>'
    '<a:ext cx="3657600" cy="1828800"/></a:xfrm>'
    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
    '<p:txBody><a:bodyPr wrap="none"><a:prstTxWarp prst="textArchUp"><a:avLst>'
    '<a:gd name="adj" fmla="val 10800000"/></a:avLst></a:prstTxWarp></a:bodyPr>'
    '<a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="2400"><a:solidFill>'
    '<a:srgbClr val="000000"/></a:solidFill></a:rPr><a:t>FontEffectArcUp</a:t>'
    "</a:r></a:p></p:txBody></p:sp>"
)


def _arch(pres: Presentation):
    return next(s for s in pres.slides[0].shapes if s.name == "Arch")


def test_text_warp_is_read_and_survives_a_save(qapp) -> None:
    deck = _patched({"ppt/slides/slide1.xml": _add_to_tree(_WARP_SHAPE)})
    shape = _arch(read_pptx(io.BytesIO(deck)))
    assert shape.text.warp == "textArchUp"
    assert shape.text.warp_adj == {"adj": 10800000.0}

    saved = write_pptx(read_pptx(io.BytesIO(deck)))
    slide_xml = zipfile.ZipFile(io.BytesIO(saved)).read("ppt/slides/slide1.xml").decode()
    assert '<a:prstTxWarp prst="textArchUp">' in slide_xml
    assert '<a:gd name="adj" fmla="val 10800000"/>' in slide_xml
    again = _arch(read_pptx(io.BytesIO(saved)))
    assert again.text.warp == "textArchUp"


def test_text_warp_keeps_through_the_model_dict() -> None:
    from atboffice.modules.presentation.models.text import TextBody

    body = TextBody.from_text("Arc")
    body.warp = "textCircle"
    body.warp_adj = {"adj": 0.0}
    back = TextBody.from_dict(body.to_dict())
    assert back.warp == "textCircle" and back.warp_adj == {"adj": 0.0}
    assert "warp" not in TextBody.from_text("plain").to_dict()


def test_arched_text_is_bent_not_drawn_on_one_line(qapp) -> None:
    from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

    deck = _patched({"ppt/slides/slide1.xml": _add_to_tree(_WARP_SHAPE)})
    body = _arch(read_pptx(io.BytesIO(deck))).text

    def draw(text_body) -> QImage:
        img = QImage(288, 144, QImage.Format.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        p = QPainter(img)
        ShapeTextEditorItem.render_static_text(p, text_body, QRectF(0, 0, 288, 144))
        p.end()
        return img

    arched = _ink_rows(draw(body))
    body.warp = None
    flat = _ink_rows(draw(body))
    assert arched and flat
    # Along an arch the letters climb and fall, so the ink spans far more rows.
    assert (arched[-1] - arched[0]) > 2 * (flat[-1] - flat[0])


def test_presets_without_a_geometry_draw_as_plain_text() -> None:
    from atboffice.modules.presentation.models.text import TextBody
    from atboffice.modules.presentation.views.text_warp import has_drawable_warp

    body = TextBody.from_text("x")
    for prst, drawn in (
        ("textArchUp", True),
        ("textPlain", True),  # fills the shape (#1075)
        ("textButton", True),
        ("textDeflate", True),
        ("textNoShape", False),
        ("textRingInside", False),
    ):
        body.warp = prst
        assert has_drawable_warp(body) is drawn


# -- background gradient stops use the master's theme ----------------------------------


def test_master_background_gradient_resolves_against_its_theme(qapp) -> None:
    grad_bg = (
        "<p:bg><p:bgPr><a:gradFill><a:gsLst>"
        '<a:gs pos="0"><a:schemeClr val="accent6"/></a:gs>'
        '<a:gs pos="100000"><a:schemeClr val="accent1"/></a:gs>'
        '</a:gsLst><a:lin ang="5400000" scaled="1"/></a:gradFill>'
        "<a:effectLst/></p:bgPr></p:bg>"
    )

    def master(xml: str) -> str:
        if "<p:bg>" in xml:
            start = xml.index("<p:bg>")
            end = xml.index("</p:bg>") + len("</p:bg>")
            return xml[:start] + grad_bg + xml[end:]
        return xml.replace("<p:cSld>", "<p:cSld>" + grad_bg, 1)

    def theme(xml: str) -> str:
        for slot, val in (("accent6", "123456"), ("accent1", "ABCDEF")):
            start = xml.index(f"<a:{slot}>")
            end = xml.index(f"</a:{slot}>") + len(f"</a:{slot}>")
            xml = xml[:start] + f'<a:{slot}><a:srgbClr val="{val}"/></a:{slot}>' + xml[end:]
        return xml

    deck = _patched({"ppt/slideMasters/slideMaster1.xml": master, "ppt/theme/theme1.xml": theme})
    pres = read_pptx(io.BytesIO(deck))
    design = pres.get_design_for_slide(pres.slides[0])
    bg = pres.slides[0].bg or design.bg
    assert [s["c"].upper() for s in bg.stops] == ["#123456", "#ABCDEF"]


# -- scene3d: perspective cameras and pictures -----------------------------------------


def test_perspective_preset_camera_recedes_the_far_edge() -> None:
    from atboffice.drawing.scene3d import scene3d_transform

    xf = scene3d_transform(200.0, 100.0, {"camera": "perspectiveContrastingRightFacing"})
    tl, tr = xf.map(QPointF(0, 0)), xf.map(QPointF(200, 0))
    bl, br = xf.map(QPointF(0, 100)), xf.map(QPointF(200, 100))
    left_h, right_h = bl.y() - tl.y(), br.y() - tr.y()
    # Right-facing: the right edge is further away, so it is drawn shorter.
    assert 0 < right_h < left_h
    assert scene3d_transform(200.0, 100.0, {"camera": "orthographicFront"}).isIdentity()


def test_picture_keeps_its_3d_camera_and_extrusion(qapp) -> None:
    pic = (
        '<p:pic><p:nvPicPr><p:cNvPr id="70" name="Arrow Pic"/><p:cNvPicPr/><p:nvPr/>'
        '</p:nvPicPr><p:blipFill><a:blip r:embed="rIdPic731"/><a:stretch><a:fillRect/>'
        '</a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="914400" y="914400"/>'
        '<a:ext cx="2743200" cy="914400"/></a:xfrm><a:prstGeom prst="rightArrow">'
        '<a:avLst/></a:prstGeom><a:scene3d><a:camera prst="perspectiveContrastingRightFacing"'
        ' fov="7200000"/><a:lightRig rig="threePt" dir="t"/></a:scene3d>'
        '<a:sp3d extrusionH="76200"><a:extrusionClr><a:srgbClr val="00B050"/>'
        "</a:extrusionClr></a:sp3d></p:spPr></p:pic>"
    )
    rel = (
        '<Relationship Id="rIdPic731" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="../media/pic731.png"/>'
    )
    deck = _patched(
        {
            "ppt/slides/slide1.xml": _add_to_tree(pic),
            "ppt/slides/_rels/slide1.xml.rels": lambda xml: xml.replace(
                "</Relationships>", rel + "</Relationships>", 1
            ),
        },
        extra={"ppt/media/pic731.png": _png_bytes("#FFFFFF")},
    )
    pres = read_pptx(io.BytesIO(deck))
    shape = next(s for s in pres.slides[0].shapes if s.name == "Arrow Pic")
    s3d = shape.scene3d
    assert s3d["camera"] == "perspectiveContrastingRightFacing"
    assert s3d["fov"] == pytest.approx(120.0)
    assert s3d["extrusion_h"] == pytest.approx(6.0)
    assert s3d["extrusion_color"].upper() == "#00B050"

    from atboffice.modules.presentation.views.slide_renderer import (
        render_slide_high_fidelity,
    )

    img = render_slide_high_fidelity(slide=pres.slides[0], presentation=pres, width=960, height=540)
    greens = sum(
        1
        for y in range(60, 220)
        for x in range(60, 400)
        if (c := QColor(img.pixel(x, y))).green() > 120 and c.red() < 80 and c.blue() < 120
    )
    assert greens > 20  # the green extrusion side wall shows


# -- SmartArt: right to left ------------------------------------------------------------


def test_diagram_direction_is_read_from_the_root_point() -> None:
    from atboffice.modules.presentation.io.pptx_shape_parser import _diagram_is_rtl

    ns = 'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
    pres_pt = (
        f"<dgm:dataModel {ns}><dgm:ptLst>"
        '<dgm:pt modelId="1" type="pres"><dgm:prSet presName="diagram"><dgm:presLayoutVars>'
        '<dgm:dir val="rev"/></dgm:presLayoutVars></dgm:prSet></dgm:pt>'
        "</dgm:ptLst></dgm:dataModel>"
    )
    assert _diagram_is_rtl(ET.fromstring(pres_pt))
    assert not _diagram_is_rtl(ET.fromstring(pres_pt.replace('val="rev"', 'val="norm"')))
    other = pres_pt.replace('presName="diagram"', 'presName="node"')
    assert not _diagram_is_rtl(ET.fromstring(other))


def test_rtl_block_list_runs_right_to_left() -> None:
    from atboffice.modules.presentation.models.shape import Shape
    from atboffice.modules.presentation.smartart.engine import relayout

    def boxes(rtl: bool) -> dict[str, tuple[float, float]]:
        sa: dict[str, object] = {"layout": "blockList", "items": [{"text": "a"}, {"text": "b"}]}
        if rtl:
            sa["rtl"] = True
        group = Shape(id="d", type="group", x=0, y=0, w=400, h=100, sa=sa)
        relayout(group)
        return {k.text.plain_text: (k.x, k.w) for k in group.kids if k.text and k.text.plain_text}

    ltr, rtl = boxes(False), boxes(True)
    assert ltr["a"][0] < ltr["b"][0]
    assert rtl["a"][0] > rtl["b"][0]
    # Each block sits at the mirror image of its left-to-right spot.
    for key in ("a", "b"):
        x, w = ltr[key]
        assert rtl[key][0] == pytest.approx(400 - x - w)


def test_office_default_layout_maps_to_block_list() -> None:
    from atboffice.modules.presentation.io.pptx_shape_parser import _normalize_smartart_layout
    from atboffice.modules.presentation.smartart.layouts import get_layout

    assert _normalize_smartart_layout("default", get_layout) == "blockList"


def test_smartart_parts_carry_our_urn_and_direction() -> None:
    from atboffice.modules.presentation.smartart.io import data_xml, layout_xml

    data = data_xml({"layout": "blockList", "items": [{"text": "a"}], "rtl": True})
    assert "urn:atboffice/diagram/layout/blockList" in data
    assert '<dgm:dir val="rev"/>' in data
    assert "vibeoffice" not in data
    ET.fromstring(data.encode("utf-8"))

    layout = layout_xml("blockList")
    assert 'r:blip=""' not in layout
    ET.fromstring(layout.encode("utf-8"))
    assert '<dgm:dir val="rev"/>' not in data_xml({"layout": "blockList", "items": []})
