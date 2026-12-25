# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Underlines, leaders, character borders, Page Setup labels and the Record box (#1022)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QLabel

from atboffice.core.i18n import get_i18n_manager
from atboffice.modules.writer.dialogs.page_setup import PageSetupDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

COMPLEX = Path(__file__).parents[3] / "docs/word/craft/openxml-sdk__c2b7024786e1__complex2010.docx"


def _image(width: int = 200, height: int = 60) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    return image


def _dark_columns(image: QImage, rows: range, limit: int = 200) -> list[int]:
    return [
        x
        for x in range(image.width())
        if any(image.pixelColor(x, y).lightness() < limit for y in rows)
    ]


@pytest.mark.parametrize("zoom", [0.75, 1.0, 1.25, 2.0])
def test_underline_of_the_title_has_no_gaps_at_the_spaces(qtbot: Any, zoom: float) -> None:
    canvas = WriterCanvasView(read_docx(COMPLEX))
    qtbot.addWidget(canvas)
    canvas.set_zoom(zoom)
    page = canvas.pagination.pages[0]
    column = page.regions[0].columns[0]
    title = next(f for f in column.fragments if f.lines and f.lines[0].width > 0)
    line = title.lines[0]
    height = page.body_top + column.top + title.top + line.top + line.height
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(height + 4))
    image = _image(int(rect.width()), int(rect.height()))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    length = canvas.pt_to_px(line.width)
    whole = [
        xs
        for y in range(image.height())
        if len(xs := _dark_columns(image, range(y, y + 1), 250)) >= length * 0.95
    ]
    assert whole, "no row holds the underline"
    assert any(xs[-1] - xs[0] + 1 == len(xs) for xs in whole)


def test_columns_heading_of_the_document_stays_on_page_one(qapp: Any) -> None:
    doc = read_docx(COMPLEX)
    canvas = WriterCanvasView(doc)
    heading = next(
        p
        for p in doc.main.paras
        if "".join(getattr(r, "text", "") for r in p.runs).startswith("Format Columns")
    )
    assert canvas.pagination.find_para_pages(heading.id) == [0]


def test_leader_dots_of_two_lines_stand_under_each_other(qtbot: Any) -> None:
    canvas = WriterCanvasView()
    qtbot.addWidget(canvas)
    fm = QFontMetricsF(QFont("Arial", 10))
    columns = []
    for start in (20.0, 63.3):  # texts of different length before the same tab stop
        image = _image()
        painter = QPainter(image)
        canvas._paint_tab_leader(painter, "dot", start, 180.0, 30.0, fm, QColor("black"))
        painter.end()
        found = _dark_columns(image, range(26, 34))
        assert found and found[0] >= start - 1 and found[-1] <= 180
        columns.append(found)
    assert columns[1] == [x for x in columns[0] if x >= columns[1][0]]


def test_leader_without_room_for_a_dot_is_not_painted(qtbot: Any) -> None:
    canvas = WriterCanvasView()
    qtbot.addWidget(canvas)
    image = _image()
    painter = QPainter(image)
    fm = QFontMetricsF(QFont("Arial", 10))
    canvas._paint_tab_leader(painter, "dot", 100.0, 101.0, 30.0, fm, QColor("black"))
    painter.end()
    assert not _dark_columns(image, range(60))


@pytest.mark.parametrize(("points", "grey"), [(0.5, True), (1.5, False)])
def test_thin_character_border_is_grey_and_a_thick_one_black(
    qtbot: Any, points: float, grey: bool
) -> None:
    canvas = WriterCanvasView()
    qtbot.addWidget(canvas)
    image = _image()
    painter = QPainter(image)
    portion = SimpleNamespace(border=("single", points, "auto"))
    canvas._paint_run_border(painter, portion, QRectF(20, 10, 100, 30))
    painter.end()
    darkest = min(image.pixelColor(x, 25).lightness() for x in range(15, 26))
    assert (60 < darkest < 140) if grey else darkest < 20


@pytest.fixture
def _locale() -> Iterator[Any]:
    manager = get_i18n_manager()
    before = manager.current_locale
    yield manager
    manager.set_locale(before)


@pytest.mark.parametrize("locale", ["zh-CN", "en-US", "de", "ja"])
def test_page_setup_labels_do_not_show_their_ampersands(
    qtbot: Any, _locale: Any, locale: str
) -> None:
    _locale.set_locale(locale)
    dialog = PageSetupDialog()
    qtbot.addWidget(dialog)
    marked = [lb for lb in dialog.findChildren(QLabel) if re.search(r"&[^&\s]", lb.text())]
    assert marked
    assert [lb.text() for lb in marked if lb.buddy() is None] == []


def test_record_box_of_the_ribbon_belongs_to_its_command(qtbot: Any) -> None:
    from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec
    from atboffice.ui.shell.quire_window import QuireWindow

    window = QuireWindow()
    qtbot.addWidget(window)
    spec = build_quire_ribbon_spec(window)
    mailings = next(tab for tab in spec.tabs if tab.tab_id == "mailings")
    rows = [
        item.row for group in mailings.groups for item in group.items if getattr(item, "row", None)
    ]
    boxes = [sub for row in rows for sub in row if getattr(sub, "widget_factory", None)]
    assert [box.cmd for box in boxes] == ["mmRecord"]


@pytest.mark.parametrize("jc", ["left", "both"])
def test_gap_between_ideographs_and_latin_text_is_painted(qtbot: Any, jc: str) -> None:
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
    from atboffice.modules.writer.models.properties import ParagraphProperties

    doc = Document()
    text = "由美国加州最大的建筑设计公司FASHION所设计，采用25万平米简约现代的美式风格" * 3
    doc.main.blocks = [Paragraph(runs=[TextItem(text)], p_pr=ParagraphProperties(jc=jc))]
    reindex(doc)
    canvas = WriterCanvasView(doc)
    qtbot.addWidget(canvas)
    line = canvas.pagination.pages[0].regions[0].columns[0].fragments[0].lines[0]
    slots = canvas._line_geometry(line).slots
    steps = {}
    for slot, after in zip(slots, slots[1:], strict=False):
        steps.setdefault(slot.portion.text, after.x - slot.x)
    gap = canvas.pt_to_px(next(s.portion.autospace for s in slots if s.portion.autospace))
    assert gap > 2
    # 司 stands before FASHION, 公 before another ideograph.
    assert steps["司"] - steps["公"] == pytest.approx(gap, abs=0.6)


def _spaced_canvas(qtbot: Any, runs: list[Any], **p_kwargs: Any) -> tuple[Any, list[Any]]:
    from atboffice.modules.writer.models.document import Document, Paragraph, reindex
    from atboffice.modules.writer.models.properties import ParagraphProperties

    doc = Document()
    doc.main.blocks = [Paragraph(runs=runs, p_pr=ParagraphProperties(**p_kwargs))]
    reindex(doc)
    canvas = WriterCanvasView(doc)
    qtbot.addWidget(canvas)
    return canvas, canvas.pagination.pages[0].regions[0].columns[0].fragments[0].lines


def _glyphs_end(canvas: WriterCanvasView, line: Any) -> float:
    """Right edge of the last glyph of ``line`` from its start, in pixels."""
    slot = next(s for s in reversed(canvas._line_geometry(line).slots) if s.portion.text.strip())
    _font, fm, _color = canvas._get_portion_font_and_metrics(slot.portion)
    return slot.x + fm.horizontalAdvance(slot.portion.text)


@pytest.mark.parametrize("jc", ["both", "right"])
def test_a_line_broken_at_such_a_gap_reaches_the_margin(qtbot: Any, jc: str) -> None:
    from atboffice.modules.writer.models.document import TextItem

    canvas, lines = _spaced_canvas(
        qtbot, [TextItem("中文Word文字测试2024年版本abc内容" * 12)], jc=jc
    )
    assert any(ln.portions[-1].autospace for ln in lines[:-1]), "no line breaks at a gap"
    column = canvas.pagination.pages[0].body_width
    for line in lines[:-1]:
        end = canvas.pt_to_px(line.indent_left) + _glyphs_end(canvas, line)
        full = canvas.pt_to_px(column if jc == "both" else line.indent_left + line.width)
        assert end == pytest.approx(full, abs=0.6)


@pytest.mark.parametrize(("align", "place"), [("right", 1.0), ("center", 0.5)])
def test_mixed_text_after_a_tab_stays_at_its_stop(qtbot: Any, align: str, place: float) -> None:
    from atboffice.modules.writer.models.document import TabItem, TextItem
    from atboffice.modules.writer.models.properties import TabStop

    canvas, lines = _spaced_canvas(
        qtbot,
        [TextItem("标题"), TabItem(), TextItem("共10页，第3页abc")],
        tabs=[TabStop(pos=300.0, align=align, leader="none")],
    )
    slots = canvas._line_geometry(lines[0]).slots
    after = next(i for i, s in enumerate(slots) if s.portion.type.name == "TAB") + 1
    start, end = slots[after].x, _glyphs_end(canvas, lines[0])
    assert start + (end - start) * place == pytest.approx(canvas.pt_to_px(300.0), abs=0.6)
