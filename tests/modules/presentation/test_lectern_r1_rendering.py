# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint R1 parity: backgrounds, spacing, stand-in faces, 3-D cameras, vertical text."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.drawing.scene3d import camera_turn, extrusion_vector, scene3d_transform
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_renderer import render_slide_high_fidelity
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.presentation.views.vertical_layout import layout_columns, lies_sideways
from atboffice.utils import font_registry

SLIDE = "ppt/slides/slide1.xml"
LAYOUT = "ppt/slideLayouts/slideLayout1.xml"


def _deck(edits: dict) -> bytes:
    """A new deck with named parts rewritten by ``edits`` (part name -> text to text)."""
    src = zipfile.ZipFile(io.BytesIO(write_pptx(Presentation.create_new())))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename in edits:
                data = edits[item.filename](data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
    return out.getvalue()


def _shapes(fragment: str):
    """Replace the slide's own shapes with ``fragment``."""
    return lambda xml: re.sub(
        r"(</p:grpSpPr>|<p:grpSpPr\s*/>).*?</p:spTree>",
        lambda m: m[1] + fragment + "</p:spTree>",
        xml,
        count=1,
        flags=re.S,
    )


def _text_box(body: str, body_pr: str = "<a:bodyPr/>", lst: str = "<a:lstStyle/>") -> str:
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="9" name="Box"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="5080000" cy="635000"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f"<p:txBody>{body_pr}{lst}{body}</p:txBody></p:sp>"
    )


def _paint(body: TextBody, w: int = 400, h: int = 120) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    painter = QPainter(img)
    ShapeTextEditorItem.render_static_text(painter, body, QRectF(0, 0, w, h))
    painter.end()
    return img


def _ink(img: QImage) -> tuple[int, int, int, int]:
    """Bounding box (left, top, right, bottom) of the dark pixels."""
    pts = [
        (x, y)
        for y in range(img.height())
        for x in range(img.width())
        if QColor(img.pixel(x, y)).lightness() < 140
    ]
    assert pts, "nothing was drawn"
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


# -- #802: a layout's own background and colour map -------------------------------------


def test_brownbag_layout_background_and_title_colour(qapp) -> None:
    """A title layout that swaps its colour map: dark background, light title."""

    def layout(xml: str) -> str:
        xml = re.sub(r"<p:bg>.*?</p:bg>", "", xml, flags=re.S)
        xml = re.sub(
            r"(<p:cSld[^>]*>)",
            r'\1<p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg2"/></a:solidFill>'
            r"<a:effectLst/></p:bgPr></p:bg>",
            xml,
            count=1,
        )
        override = (
            '<p:clrMapOvr><a:overrideClrMapping bg1="dk1" tx1="lt1" bg2="dk2" tx2="lt2" '
            'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
            'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
            "</p:clrMapOvr>"
        )
        return re.sub(r"<p:clrMapOvr>.*?</p:clrMapOvr>", override, xml, flags=re.S)

    def theme(xml: str) -> str:
        for slot, value in (("dk2", "775F55"), ("lt2", "EBDDC3")):
            xml = re.sub(
                rf"<a:{slot}>.*?</a:{slot}>",
                f'<a:{slot}><a:srgbClr val="{value}"/></a:{slot}>',
                xml,
                flags=re.S,
            )
        return xml

    run = (
        '<a:p><a:r><a:rPr lang="en-US" sz="4000" b="1"><a:solidFill><a:schemeClr val="tx2"/>'
        "</a:solidFill></a:rPr><a:t>BROWNBAG</a:t></a:r></a:p>"
    )
    deck = _deck({SLIDE: _shapes(_text_box(run)), LAYOUT: layout, "ppt/theme/theme1.xml": theme})
    pres = read_pptx(deck)
    img = render_slide_high_fidelity(pres.slides[0], pres, 480, 270)
    assert QColor(img.pixel(470, 260)).name().upper() == "#775F55"
    light = sum(
        QColor(img.pixel(x, y)).lightness() > 180 for x in range(30, 300) for y in range(30, 80)
    )
    assert light > 50  # the title can be read on it


# -- #803: character spacing and distributed lines --------------------------------------


def test_character_spacing_is_read_inherited_and_written() -> None:
    level = '<a:lvl1pPr algn="dist"><a:defRPr sz="2000" spc="800"/></a:lvl1pPr>'
    lst = f"<a:lstStyle>{level}</a:lstStyle>"
    body = (
        '<a:p><a:r><a:rPr lang="en-US"/><a:t>inherits</a:t></a:r>'
        '<a:r><a:rPr lang="en-US" spc="-50"/><a:t>own</a:t></a:r></a:p>'
    )
    pres = read_pptx(_deck({SLIDE: _shapes(_text_box(body, lst=lst))}))
    shape = pres.slides[0].shapes[0]
    para = shape.text.paragraphs[0]
    assert [r.spc for r in para.runs] == [8.0, -0.5]
    assert para.props["algn"] == "dist"
    assert TextRun.from_dict(para.runs[0].to_dict()).spc == 8.0

    shape.x += 5
    with zipfile.ZipFile(io.BytesIO(write_pptx(pres))) as zf:
        xml = zf.read(SLIDE).decode("utf-8")
    assert 'spc="800"' in xml and 'spc="-50"' in xml and 'algn="dist"' in xml


def test_malformed_character_spacing_is_ignored() -> None:
    body = '<a:p><a:r><a:rPr lang="en-US" spc="wide"/><a:t>x</a:t></a:r></a:p>'
    pres = read_pptx(_deck({SLIDE: _shapes(_text_box(body))}))
    assert pres.slides[0].shapes[0].text.paragraphs[0].runs[0].spc is None


def _body(text: str, algn: str = "l", **run) -> TextBody:
    runs = [TextRun(text=text, size=18, font="Arial", color="#000000", **run)]
    return TextBody(paragraphs=[Paragraph(props={"algn": algn}, runs=runs)])


def test_character_spacing_widens_the_line(qapp) -> None:
    plain, spaced = _ink(_paint(_body("HHHHH"))), _ink(_paint(_body("HHHHH", spc=10.0)))
    assert spaced[2] - plain[2] == pytest.approx(40, abs=3)


def test_distributed_line_fills_the_box(qapp) -> None:
    left, _, right, _ = _ink(_paint(_body("H/H/H/H", "dist")))
    assert left <= 6 and right >= 392
    # One character has nothing to spread; it stays at the start.
    assert _ink(_paint(_body("H", "dist")))[2] < 40


def test_distributed_text_keeps_its_line_breaks(qapp) -> None:
    text = "one two three four five six seven eight nine ten"
    plain, spread = _ink(_paint(_body(text), 200, 200)), _ink(_paint(_body(text, "dist"), 200, 200))
    assert abs(spread[3] - plain[3]) <= 6
    assert spread[2] >= 190


def test_editor_keeps_spacing_and_distribution(qapp) -> None:
    from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem

    shape = Shape(id="s", type="text", w=300, h=60, text=_body("abc", "dist", spc=3.0))
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    para = editor.to_text_body().paragraphs[0]
    assert para.props["algn"] == "dist"
    assert para.runs[0].spc == 3.0
    editor.set_alignment("just")
    assert editor.to_text_body().paragraphs[0].props["algn"] == "just"


# -- #804: a display face replaced by a text face ---------------------------------------


def test_stand_in_for_a_compact_display_face_is_drawn_smaller(qapp, monkeypatch) -> None:
    face = "Compact Display Face"
    text = "HH"
    body = TextBody(paragraphs=[Paragraph(runs=[TextRun(text=text, size=60, font=face)])])
    full = _ink(_paint(body))
    monkeypatch.setitem(font_registry._STAND_IN_SCALE, face, 0.72)
    small = _ink(_paint(body))
    assert (small[3] - small[1]) == pytest.approx(0.72 * (full[3] - full[1]), abs=3)
    # Smaller letters, centred in the cells of the face they stand in for.
    assert small[0] > full[0]
    assert font_registry.stand_in_scale("胡晓波骚包体") < 1.0


def test_installed_face_is_never_scaled(qapp, monkeypatch) -> None:
    installed = font_registry.scan_system_fonts()[0]
    monkeypatch.setitem(font_registry._STAND_IN_SCALE, installed, 0.5)
    assert font_registry.stand_in_scale(installed) == 1.0


# -- #810: 3-D camera and background gradient -------------------------------------------


def test_contrasting_camera_matches_powerpoint() -> None:
    """Corners of the arrow in the issue, as measured in PowerPoint 2010's window."""
    k = 1063 / 8640763  # window pixels per EMU
    w, h = 3158943 * k, 1019478 * k
    x, y = 182 + 1318545 * k, 9 + 1776940 * k
    xf = scene3d_transform(w, h, {"camera": "perspectiveContrastingRightFacing", "fov": 120.0})
    head = w - h / 2
    for (px, py), (ex, ey) in {
        (0, h / 4): (326, 293),
        (0, h * 3 / 4): (340, 382),
        (head, 0): (614, 221),
        (head, h): (617, 321),
        (w, h / 2): (643, 265),
    }.items():
        got = xf.map(QPointF(px, py))
        assert (x + got.x(), y + got.y()) == (pytest.approx(ex, abs=3), pytest.approx(ey, abs=3))


def test_camera_rotation_in_the_file_equals_its_preset() -> None:
    preset = {"camera": "perspectiveContrastingRightFacing"}
    spelled = dict(preset, lat=10.4, lon=316.1, rev=3.6)
    for a, b in zip(camera_turn(preset), camera_turn(spelled)):
        assert (a - b) % 360 == pytest.approx(0.0, abs=1e-6)
    # The side wall shows on the left and along the top, as in PowerPoint.
    ex, ey = extrusion_vector(dict(preset, extrusion_h=6.0))
    assert ex < 0 and ey < 0


def test_edited_shape_keeps_its_3d_markup() -> None:
    markup = (
        '<a:scene3d><a:camera prst="perspectiveContrastingRightFacing" fov="7200000"/>'
        '<a:lightRig rig="threePt" dir="t"/></a:scene3d>'
        '<a:sp3d extrusionH="76200" prstMaterial="metal"><a:bevelT w="12700" h="12700"/></a:sp3d>'
    )
    box = _text_box("<a:p/>").replace("</p:spPr>", markup + "</p:spPr>")
    pres = read_pptx(_deck({SLIDE: _shapes(box)}))
    pres.slides[0].shapes[0].x += 5
    with zipfile.ZipFile(io.BytesIO(write_pptx(pres))) as zf:
        xml = zf.read(SLIDE).decode("utf-8")
    assert 'prst="perspectiveContrastingRightFacing"' in xml and 'fov="7200000"' in xml
    assert 'prstMaterial="metal"' in xml and "bevelT" in xml


def test_background_gradient_runs_down_the_slide(qapp) -> None:
    stops = (("0", "ADC1E5"), ("50000", "FFFFFF"), ("100000", "538135"))
    gs = "".join(f'<a:gs pos="{p}"><a:srgbClr val="{c}"/></a:gs>' for p, c in stops)
    bg = (
        f"<p:bg><p:bgPr><a:gradFill><a:gsLst>{gs}</a:gsLst>"
        '<a:lin ang="5400000" scaled="0"/></a:gradFill><a:effectLst/></p:bgPr></p:bg>'
    )

    def slide(xml: str) -> str:
        return re.sub(r"(<p:cSld[^>]*>)", r"\1" + bg, _shapes("")(xml), count=1)

    pres = read_pptx(_deck({SLIDE: slide}))
    img = render_slide_high_fidelity(pres.slides[0], pres, 320, 180)
    top, middle, bottom = (QColor(img.pixel(160, y)) for y in (2, 90, 177))
    assert top.blue() > top.red() and middle.lightness() > 245 and bottom.green() > bottom.blue()
    assert QColor(img.pixel(5, 90)) == QColor(img.pixel(315, 90))


# -- #811: East Asian vertical text -----------------------------------------------------


def _vertical(text: str, vert: str = "eaVert", **props) -> TextBody:
    runs = [TextRun(text=text, size=20, font="Arial", color="#000000")]
    return TextBody(vert=vert, paragraphs=[Paragraph(props=props, runs=runs)])


def _columns(body: TextBody, height: float = 200.0, scale: float = 1.0) -> list[str]:
    cols = layout_columns(body, height, lambda _c: QColor("black"), scale)
    return ["".join(c.text for c in col.cells) for col in cols]


@pytest.mark.parametrize(
    "vert", ["eaVert", "vert", "vert270", "wordArtVert", "wordArtVertRtl", "mongolianVert"]
)
def test_vertical_modes_survive_a_save(vert: str) -> None:
    body = '<a:p><a:r><a:rPr lang="zh-CN"/><a:t>中秋</a:t></a:r></a:p>'
    box = _text_box(body, body_pr=f'<a:bodyPr vert="{vert}"/>')
    pres = read_pptx(_deck({SLIDE: _shapes(box)}))
    pres.slides[0].shapes[0].x += 5
    again = read_pptx(write_pptx(pres))
    assert again.slides[0].shapes[0].text.vert == vert


def _vertical_layout_deck(slide_body_pr: str) -> Presentation:
    body = '<a:p><a:r><a:rPr lang="zh-CN"/><a:t>中秋</a:t></a:r></a:p>'
    ph = (
        '<p:sp><p:nvSpPr><p:cNvPr id="9" name="Vertical Text 8"/><p:cNvSpPr/>'
        '<p:nvPr><p:ph type="body" orient="vert" idx="77"/></p:nvPr></p:nvSpPr>'
        "<p:spPr>{xfrm}</p:spPr><p:txBody>{pr}<a:lstStyle/>" + body + "</p:txBody></p:sp>"
    )
    xfrm = '<a:xfrm><a:off x="914400" y="914400"/><a:ext cx="5080000" cy="2540000"/></a:xfrm>'
    on_layout = ph.format(xfrm=xfrm, pr='<a:bodyPr vert="eaVert"/>')
    return read_pptx(
        _deck(
            {
                SLIDE: _shapes(ph.format(xfrm="", pr=slide_body_pr)),
                LAYOUT: lambda xml: xml.replace("</p:spTree>", on_layout + "</p:spTree>", 1),
            }
        )
    )


def test_slide_takes_vertical_text_from_its_layout() -> None:
    pres = _vertical_layout_deck("<a:bodyPr/>")
    assert pres.slides[0].shapes[0].text.vert == "eaVert"


def test_slide_can_turn_a_vertical_layout_horizontal() -> None:
    pres = _vertical_layout_deck('<a:bodyPr vert="horz"/>')
    shape = pres.slides[0].shapes[0]
    assert shape.text.vert == "horz"
    shape.x += 5
    assert read_pptx(write_pptx(pres)).slides[0].shapes[0].text.vert == "horz"


def test_plain_horizontal_text_has_no_vertical_mode() -> None:
    body = '<a:p><a:r><a:rPr lang="en-US"/><a:t>x</a:t></a:r></a:p>'
    pres = read_pptx(_deck({SLIDE: _shapes(_text_box(body, body_pr='<a:bodyPr vert="horz"/>'))}))
    assert pres.slides[0].shapes[0].text.vert is None


def test_latin_lies_on_its_side_only_in_ea_vert(qapp) -> None:
    assert lies_sideways("A") and lies_sideways("7")
    assert not lies_sideways("中") and not lies_sideways("，") and not lies_sideways("“")
    sideways = layout_columns(_vertical("中AB"), 200.0, lambda _c: QColor("black"), 1.0)
    assert [c.sideways for c in sideways[0].cells] == [False, True, True]
    stacked = layout_columns(
        _vertical("中AB", "wordArtVert"), 200.0, lambda _c: QColor("black"), 1.0
    )
    assert not any(c.sideways for c in stacked[0].cells)


def test_columns_break_and_keep_latin_words_whole(qapp) -> None:
    assert _columns(_vertical("一二三四五六七"), 100.0) == ["一二三四五", "六七"]
    cols = _columns(_vertical("一二三 word"), 100.0)
    assert cols == ["一二三 ", "word"]
    # A word longer than the column still has to break, and nothing is lost.
    long_word = "W" * 30
    cols = _columns(_vertical(long_word), 100.0)
    assert len(cols) > 1 and "".join(cols) == long_word


def test_bullet_and_hanging_indent_in_vertical_text(qapp) -> None:
    body = _vertical("一二三四五六", bu={"t": "char", "ch": "•"}, marL=20.0, indent=-20.0)
    cols = layout_columns(body, 100.0, lambda _c: QColor("black"), 1.0)
    assert cols[0].cells[0].text == "•" and cols[0].start == 0.0
    assert cols[0].cells[0].step >= 20.0 - 1e-6
    assert cols[1].start == 20.0


def test_line_spacing_sets_the_distance_between_columns(qapp) -> None:
    single = layout_columns(_vertical("一"), 100.0, lambda _c: QColor("black"), 1.0)
    double = layout_columns(
        _vertical("一", lnSpc={"pct": 200.0}), 100.0, lambda _c: QColor("black"), 1.0
    )
    assert double[0].pitch == pytest.approx(2 * single[0].pitch)


def test_ea_vert_starts_at_the_right_and_word_art_at_the_left(qapp) -> None:
    assert _ink(_paint(_vertical("一一一")))[0] > 350
    assert _ink(_paint(_vertical("一一一", "wordArtVertRtl")))[0] > 350
    assert _ink(_paint(_vertical("一一一", "wordArtVert")))[2] < 50
    assert _ink(_paint(_vertical("一一一", "mongolianVert")))[2] < 50


def test_format_shape_keeps_east_asian_vertical_text(qapp) -> None:
    from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog

    shape = Shape(id="s", type="text", w=100, h=200, text=_vertical("中秋"))
    dialog = FormatShapeDialog([shape])
    try:
        dialog.apply_changes()
        assert shape.text.vert == "eaVert"
        dialog.text_tab.vert_text_chk.setChecked(True)
        dialog.apply_changes()
        assert shape.text.vert == "vert"
        dialog.text_tab.vert_text_chk.setChecked(False)
        dialog.apply_changes()
        assert shape.text.vert is None
    finally:
        dialog.deleteLater()
