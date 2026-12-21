"""#734: compound (thick-thin) underlines and softer outer text shadows."""

from __future__ import annotations

import io
import math
import zipfile

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.text_underline import underline_kind


def _deck(r_pr: str) -> bytes:
    shape = (
        '<p:sp><p:nvSpPr><p:cNvPr id="50" name="Words"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
        '</p:nvSpPr><p:spPr><a:xfrm><a:off x="457200" y="457200"/>'
        '<a:ext cx="4572000" cy="914400"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f"<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r>{r_pr}<a:t>text width</a:t></a:r>"
        "</a:p></p:txBody></p:sp>"
    )
    src = zipfile.ZipFile(io.BytesIO(write_pptx(Presentation.create_new())))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.decode().replace("</p:spTree>", shape + "</p:spTree>", 1).encode()
            dst.writestr(item, data)
    return out.getvalue()


THICK_THIN = '<a:rPr lang="en-US" u="heavy"><a:uLn cmpd="thickThin"/></a:rPr>'


def _run(pres: Presentation) -> TextRun:
    shape = next(s for s in pres.slides[0].shapes if s.name == "Words")
    return shape.text.paragraphs[0].runs[0]


def test_underline_style_and_compound_are_read_and_kept() -> None:
    run = _run(read_pptx(io.BytesIO(_deck(THICK_THIN))))
    assert run.underline and run.u_style == "heavy" and run.u_cmpd == "thickThin"
    back = TextRun.from_dict(run.to_dict())
    assert (back.u_style, back.u_cmpd) == ("heavy", "thickThin")

    plain = _run(read_pptx(io.BytesIO(_deck('<a:rPr lang="en-US" u="sng"/>'))))
    assert plain.underline and plain.u_style == "" and plain.u_cmpd == ""


def test_underline_style_and_compound_are_written() -> None:
    from atboffice.modules.presentation.io.writer_text import run_props_to_xml

    run = TextRun(text="x", underline=True, u_style="heavy", u_cmpd="thickThin", font="Arial")
    xml = run_props_to_xml(run)
    assert 'u="heavy"' in xml
    assert xml.index('<a:uLn cmpd="thickThin"/>') < xml.index("<a:latin")
    assert 'u="sng"' in run_props_to_xml(TextRun(text="x", underline=True))
    assert "uLn" not in run_props_to_xml(TextRun(text="x", underline=True))


def test_compound_type_decides_the_stroke_pattern() -> None:
    assert underline_kind(TextRun(text="x", underline=True, u_style="heavy")) == "heavy"
    assert underline_kind(
        TextRun(text="x", underline=True, u_style="heavy", u_cmpd="thickThin")
    ) == ("thickThin")
    assert underline_kind(TextRun(text="x", underline=True)) == ""
    assert underline_kind(TextRun(text="x", u_cmpd="thickThin")) == ""  # not underlined


def _dark_bands(img: QImage, x: int, y0: int, y1: int) -> list[tuple[int, int]]:
    bands: list[tuple[int, int]] = []
    for y in range(y0, y1):
        if QColor(img.pixel(x, y)).lightness() < 128:
            if bands and bands[-1][1] == y - 1:
                bands[-1] = (bands[-1][0], y)
            else:
                bands.append((y, y))
    return bands


def test_thick_thin_underline_draws_a_thick_and_a_thin_stroke(qapp) -> None:
    from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

    run = TextRun(text="text width", size=60.0, underline=True, u_style="heavy", u_cmpd="thickThin")
    body = TextBody(paragraphs=[Paragraph(runs=[run])], wrap=False, insets=(0, 0, 0, 0))
    img = QImage(500, 160, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    ShapeTextEditorItem.render_static_text(p, body, QRectF(0, 0, 500, 160))
    p.end()
    # Below the glyphs (x through the gap between "t" strokes is not needed: the
    # underline spans the whole run), look for two separate dark bands.
    x = 40
    bands = [b for b in _dark_bands(img, x, 0, 160) if b[0] > 60]
    assert len(bands) == 2, bands
    thick, thin = (b[1] - b[0] + 1 for b in bands)
    assert thick > thin


def test_shadow_blur_spreads_over_its_radius_with_gaussian_weights() -> None:
    from types import SimpleNamespace

    from atboffice.modules.presentation.views.text_editor import _shadow_taps

    fx = SimpleNamespace(dist=3.0, angle=315.0, blur=4.0, alpha=0.43)
    taps = _shadow_taps(fx)
    cx = 3.0 * math.cos(math.radians(315.0))
    cy = 3.0 * math.sin(math.radians(315.0))
    reach = max(math.hypot(dx - cx, dy - cy) for dx, dy, _ in taps)
    assert reach == pytest.approx(4.0)  # the whole blur radius, not half of it
    assert sum(o for _, _, o in taps) == pytest.approx(1.0)
    centre = max(o for _, _, o in taps)
    edge = min(o for _, _, o in taps)
    assert centre > edge * 3  # weights fall off away from the centre
    sharp = _shadow_taps(SimpleNamespace(dist=3.0, angle=0.0, blur=0.0, alpha=0.43))
    assert sharp == [(3.0, 0.0, 1.0)]
