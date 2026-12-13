# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern differences against PowerPoint 2010 (issue #639).

CJK placeholder prompts, empty placeholders under charts, theme fonts that aren't
installed, and ``a:outerShdw`` shadows on run text.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QImage, QPainter

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.writer_text import run_props_to_xml
from atboffice.modules.presentation.models.shape import Shadow
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem, build_prompt_body
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.utils.font_registry import font_design, text_font_families

ROOT = Path(__file__).resolve().parent.parent
PPTX_DIR = ROOT / "tests" / "docs" / "powerpoint" / "pptx"


def _fixture(name: str) -> Path:
    path = PPTX_DIR / name
    if not path.exists():
        pytest.skip(f"fixture missing: {name}")
    return path


def _placeholder_item(scene: SlideScene, ph_type: str) -> ShapeGraphicsItem:
    for item in scene.items():
        if isinstance(item, ShapeGraphicsItem):
            ph = item.model.placeholder
            if ph and ph.type == ph_type:
                return item
    raise AssertionError(f"no {ph_type} item in scene")


# -- CJK prompts and placeholders under a chart ----------------------------------------


def test_chinese_layout_prompts_are_kept(qapp) -> None:
    pres = read_pptx(_fixture("libreoffice__tdf112089.pptx"))
    slide = pres.slides[0]
    title = next(s for s in slide.shapes if s.placeholder and s.placeholder.type == "ctrTitle")
    body = build_prompt_body(title.text, "ctrTitle")
    assert body is not None
    assert "单击此处添加标题" in body.plain_text
    assert "?" not in body.plain_text


def test_run_faces_fall_back_to_a_face_with_chinese(qapp) -> None:
    cjk = set(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    if not cjk:
        pytest.skip("no installed face covers Simplified Chinese")
    families = text_font_families("Calibri")
    assert families[0] == "Calibri"
    assert any(f in cjk for f in families)


def test_empty_placeholders_under_a_chart_show_no_prompt(qapp) -> None:
    pres = read_pptx(_fixture("libreoffice__tdf112089.pptx"))
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    assert scene.show_placeholder_prompts
    for ph_type in ("ctrTitle", "subTitle"):
        item = _placeholder_item(scene, ph_type)
        assert item._is_empty_placeholder()
        assert not item._shows_placeholder_prompts()


def test_uncovered_empty_placeholder_still_shows_its_prompt(qapp) -> None:
    pres = read_pptx(_fixture("libreoffice__tdf103876.pptx"))
    scene = SlideScene(slide=pres.slides[0], presentation=pres)
    item = _placeholder_item(scene, "ctrTitle")
    assert item._is_empty_placeholder()
    assert item._shows_placeholder_prompts()


# -- Theme and Office faces that aren't installed ---------------------------------------


def test_font_design_reads_the_family_name() -> None:
    assert font_design("Courier New") == "mono"
    assert font_design("Consolas") == "mono"
    assert font_design("DejaVu Sans Mono") == "mono"
    assert font_design("Calibri") == "sans"
    assert font_design("Poppins Medium") == "sans"
    assert font_design("Estrangelo Edessa") == "sans"
    assert font_design("Liberation Sans") == "sans"
    assert font_design("Times New Roman") == "serif"
    assert font_design("Liberation Serif") == "serif"
    assert font_design("Cambria") == "serif"


def test_courier_new_falls_back_to_a_monospace_face(qapp) -> None:
    families = text_font_families("Courier New")
    assert families[0] == "Courier New"
    if "Courier New" in QFontDatabase.families():
        return
    if len(families) < 2:
        pytest.skip("no monospace face installed")
    font = QFont()
    font.setFamilies(families)
    assert QFontInfo(font).fixedPitch()


def test_missing_sans_theme_face_does_not_fall_back_to_serif(qapp) -> None:
    families = text_font_families("Poppins Medium")
    assert families[0] == "Poppins Medium"
    installed = set(QFontDatabase.families())
    if "Poppins Medium" in installed:
        return
    stand_in = families[1]
    assert font_design(stand_in) == "sans"
    assert stand_in not in ("Times New Roman", "Tinos", "Liberation Serif", "DejaVu Serif")


def test_calibri_stands_in_with_carlito(qapp) -> None:
    installed = set(QFontDatabase.families())
    if "Calibri" in installed or "Carlito" not in installed:
        pytest.skip("needs Carlito without Calibri")
    assert text_font_families("Calibri")[1] == "Carlito"


# -- a:outerShdw on run text ------------------------------------------------------------


def test_run_outer_shadow_is_read_with_its_geometry(qapp) -> None:
    pres = read_pptx(_fixture("openxml-sdk__Text_withShadow_200chars.pptx"))
    runs = [
        r for sh in pres.slides[0].shapes if sh.text for p in sh.text.paragraphs for r in p.runs
    ]
    title = next(r for r in runs if r.text.startswith("Text: 200"))
    assert title.shadow
    fx = title.shadow_fx
    assert isinstance(fx, Shadow)
    assert fx.dist == pytest.approx(3.0)
    assert fx.blur == pytest.approx(4.0)
    assert fx.angle == pytest.approx(315.0)
    assert fx.alpha == pytest.approx(0.43)

    flat = next(r for r in runs if r.text.startswith("Title and bullet"))
    assert flat.shadow_fx.sy == pytest.approx(-0.19)
    assert flat.shadow_fx.algn == "b"


def test_run_outer_shadow_round_trips(qapp) -> None:
    fx = Shadow(blur=4.0, dist=3.0, alpha=0.43, color="#000000", angle=315.0)
    run = TextRun(text="Hi", shadow=True, shadow_fx=fx)
    xml = run_props_to_xml(run)
    assert 'dist="38100"' in xml and 'dir="18900000"' in xml and 'blurRad="50800"' in xml
    again = TextRun.from_dict(run.to_dict())
    assert again.shadow and again.shadow_fx == fx


def _ink_box(img: QImage, keep) -> tuple[int, int, int, int] | None:
    xs, ys = [], []
    for y in range(img.height()):
        for x in range(img.width()):
            if keep(img.pixelColor(x, y)):
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def test_run_shadow_paints_offset_along_its_direction(qapp) -> None:
    fx = Shadow(blur=0.0, dist=8.0, alpha=1.0, color="#FF0000", angle=315.0)
    run = TextRun(text="HHHH", size=28.0, color="#000000", shadow=True, shadow_fx=fx)
    body = TextBody(paragraphs=[Paragraph(level=0, runs=[run])])
    body.wrap = True
    body.anchor = "ctr"

    img = QImage(300, 120, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    ShapeTextEditorItem.render_static_text(painter, body, QRectF(20, 10, 260, 100))
    painter.end()

    text = _ink_box(img, lambda c: c.lightness() < 60 and c.red() < 90)
    shadow = _ink_box(img, lambda c: c.red() > 200 and c.green() < 80)
    assert text is not None and shadow is not None
    # 315 degrees: up and to the right of the text, by about the shadow's distance.
    assert shadow[2] > text[2] + 3
    assert shadow[1] < text[1] - 3
