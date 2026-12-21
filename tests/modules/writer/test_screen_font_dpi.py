# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Screen QFont sizes are normalized so 1pt renders at pt_to_px(1) on any screen DPI (#471)."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QImage, QPainter

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView


def _canvas(qtbot, runs: list[TextItem] | None = None) -> WriterCanvasView:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=runs or [TextItem("Hello")])]
    reindex(doc)
    cv = WriterCanvasView(doc=doc)
    qtbot.addWidget(cv)
    cv.resize(800, 600)
    return cv


def _rendered_px(point_size: float, dpi: float) -> float:
    """Pixel size Qt renders a QFont point size at on a screen of ``dpi``."""
    return point_size * dpi / 72.0


@pytest.mark.parametrize("dpi", [72.0, 96.0, 144.0])
def test_screen_font_pixel_size_matches_pt_to_px(qtbot, monkeypatch, dpi: float) -> None:
    cv = _canvas(qtbot)
    monkeypatch.setattr(cv, "_screen_logical_dpi", lambda: dpi)
    cv._font_metrics_cache = {}
    font, _fm = cv._get_font_and_metrics("Times New Roman", 12.0)
    assert _rendered_px(font.pointSizeF(), dpi) == pytest.approx(16.0, abs=0.01)
    assert cv.pt_to_px(12.0) == pytest.approx(16.0)


@pytest.mark.parametrize("dpi", [72.0, 96.0, 144.0])
def test_screen_font_scales_with_zoom(qtbot, monkeypatch, dpi: float) -> None:
    cv = _canvas(qtbot)
    monkeypatch.setattr(cv, "_screen_logical_dpi", lambda: dpi)
    cv._zoom = 1.5
    cv._font_metrics_cache = {}
    font, _fm = cv._get_font_and_metrics("Arial", 10.0, bold=True)
    assert _rendered_px(font.pointSizeF(), dpi) == pytest.approx(cv.pt_to_px(10.0), abs=0.01)
    assert font.bold()


@pytest.mark.parametrize("dpi", [72.0, 96.0, 144.0])
def test_ime_preedit_font_matches_painted_run(qtbot, monkeypatch, dpi: float) -> None:
    rp = RunProperties(sz=14.0, font="Arial")
    cv = _canvas(qtbot, [TextItem("abc", r_pr=rp)])
    monkeypatch.setattr(cv, "_screen_logical_dpi", lambda: dpi)
    cv._font_metrics_cache = {}
    para = cv.doc.main.paras[0]
    cv.controller.set_caret(para.id, 2)
    ime_font = cv._active_ime_font("x")
    paint_font, _ = cv._get_font_and_metrics("Arial", 14.0)
    assert ime_font.pointSizeF() == pytest.approx(paint_font.pointSizeF())
    assert _rendered_px(ime_font.pointSizeF(), dpi) == pytest.approx(cv.pt_to_px(14.0), abs=0.01)


def test_ime_font_uses_resolved_style_size_not_hardcoded_default(qtbot) -> None:
    cv = _canvas(qtbot, [TextItem("abc")])
    para = cv.doc.main.paras[0]
    cv.controller.set_caret(para.id, 1)
    from atboffice.modules.writer.models.styles import resolve_r_props_readonly

    expected = resolve_r_props_readonly(cv.doc, para, para.runs[0]).sz
    font = cv._active_ime_font("x")
    assert font.pointSizeF() == pytest.approx(cv._font_point_size(expected))


def test_print_mode_font_size_untouched_by_screen_dpi(qtbot, monkeypatch) -> None:
    cv = _canvas(qtbot)
    monkeypatch.setattr(cv, "_screen_logical_dpi", lambda: 72.0)
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.setDotsPerMeterX(int(300 / 0.0254))
    img.setDotsPerMeterY(int(300 / 0.0254))
    painter = QPainter(img)
    try:
        dpi = float(img.logicalDpiY())
        cv.pt_to_px_ratio = dpi / 72.0
        cv._zoom = 72.0 / dpi
        cv._print_device = img
        cv._print_font_metrics_cache = {}
        assert cv._font_dpi_scale() == 1.0
        font, _ = cv._get_font_and_metrics("Times New Roman", 12.0)
        assert font.pointSizeF() == pytest.approx(round(12.0 * 72.0 / dpi, 3))
    finally:
        painter.end()


def test_underline_offset_scales_with_pt_to_px(qtbot) -> None:
    """Underline sits 0.12em below the baseline in canvas pixels at any zoom."""
    from types import SimpleNamespace

    from PySide6.QtGui import QColor

    cv = _canvas(qtbot)
    cv._zoom = 2.0
    lines: list[float] = []

    class _Spy:
        def setPen(self, _pen) -> None:
            pass

        def drawLine(self, p1, _p2) -> None:
            lines.append(p1.y())

    po = SimpleNamespace(underline="single", type=None, font_size=10.0)
    font, fm = cv._get_font_and_metrics("Arial", 10.0)
    cv._draw_underline_decoration(_Spy(), po, font, QColor(0, 0, 0), 0.0, 50.0, 100.0, fm=fm)
    assert lines == [pytest.approx(100.0 + cv.pt_to_px(1.2))]


# --- #759: 华文行楷 grid lines and East Asian autospacing ------------------------------


def _grid_doc(text: str, font: str, size: float, **p_kwargs) -> Document:
    from atboffice.modules.writer.models.properties import DocGridProperties, ParagraphProperties

    doc = Document()
    doc.sect.doc_grid = DocGridProperties(type="lines", line_pitch=15.6)
    run = TextItem(text, RunProperties(font=font, font_ea=font, sz=size))
    doc.main.blocks = [Paragraph(runs=[run], p_pr=ParagraphProperties(**p_kwargs))]
    reindex(doc)
    return doc


def _first_line(doc: Document):
    from atboffice.modules.writer.layout.pagination import paginate_document

    page = paginate_document(doc).pages[0]
    for region in page.regions:
        for col in region.columns:
            for frag in col.fragments:
                if getattr(frag, "lines", None):
                    return frag.lines[0]
    raise AssertionError("no laid-out line")


def test_stxingkai_five_size_takes_two_grid_pitches(qapp) -> None:
    """Word gives a 10.5pt 华文行楷 line two 15.6pt grid pitches (销售.docx, #759)."""
    line = _first_line(_grid_doc("什么是销售", "华文行楷", 10.5))
    assert line.height == pytest.approx(31.2)
    simsun = _first_line(_grid_doc("什么是销售", "宋体", 10.5))
    assert simsun.height == pytest.approx(15.6)


def _portions(text: str, **p_kwargs):
    from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions

    doc = _grid_doc(text, "宋体", 12.0, **p_kwargs)
    return decompose_paragraph_to_portions(doc.main.blocks[0], doc)


def test_autospace_between_ideographs_and_digits_or_latin(qapp) -> None:
    """autoSpaceDN/DE (on by default) put a quarter em around digits and Latin (楼盘简介, #759)."""
    pts = {pt.text: pt for pt in _portions("的25万FASHION所")}
    assert pts["的"].autospace == pytest.approx(3.0)
    assert pts["25"].autospace == pytest.approx(3.0)
    assert pts["万"].autospace == pytest.approx(3.0)
    assert pts["FASHION"].autospace == pytest.approx(3.0)
    assert pts["所"].autospace == 0.0
    plain = {pt.text: pt for pt in _portions("的25万", auto_space_dn=False)}
    assert all(pt.autospace == 0.0 for pt in plain.values())
    latin_off = {pt.text: pt for pt in _portions("的FASHION所", auto_space_de=False)}
    assert all(pt.autospace == 0.0 for pt in latin_off.values())
