# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML horizontal lines are as wide as the text around them (#1300)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import LayoutLine, layout_paragraph
from atboffice.modules.writer.layout.table_autofit import _paragraph_widths
from atboffice.modules.writer.views.canvas_object_commands import (
    _apply_wrap_to_item,
    format_object,
)
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.float_edit import FloatDrag, apply_drag
from tests.modules.writer._word_r18 import docx, page_image, saved_part, shapes

HR = 'o:hrstd="t" o:hr="t"'


def _doc(
    tmp_path: Path,
    attrs: str = HR,
    style: str = "width:0;height:1.5pt",
    text: str = "",
    ppr: str = "",
) -> Any:
    words = f"<w:r><w:t>{text}</w:t></w:r>" if text else ""
    body = (
        f'<w:p>{ppr}{words}<w:r><w:pict><v:rect id="rule" style="{style}" {attrs} '
        f'fillcolor="#a0a0a0" stroked="f"/></w:pict></w:r>{words}</w:p>'
    )
    return read_docx(docx(tmp_path / "rule.docx", body))


def _lines(doc: Any, width: float = 400.0) -> list[LayoutLine]:
    return layout_paragraph(doc.main.blocks[0], width, doc=doc).lines


def _rule(line: LayoutLine) -> tuple[float, float]:
    """Left side and width of the only thing in ``line``."""
    (shown,) = [po for po in line.portions if po.width > 0.0]
    return line.indent_left, shown.width


def test_it_fills_the_column_whatever_that_is(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    for width in (400.0, 250.0, 400.0):
        (line,) = _lines(doc, width)
        assert _rule(line) == pytest.approx((0.0, width))


def test_indents_count(qapp: Any, tmp_path: Path) -> None:
    ppr = '<w:pPr><w:ind w:left="720" w:right="400" w:firstLine="200"/></w:pPr>'
    (line,) = _lines(_doc(tmp_path, ppr=ppr))
    assert _rule(line) == pytest.approx((46.0, 400.0 - 36.0 - 20.0 - 10.0))


@pytest.mark.parametrize(("align", "left"), [("left", 0.0), ("center", 100.0), ("right", 200.0)])
def test_a_share_of_the_width_and_its_place(
    qapp: Any, tmp_path: Path, align: str, left: float
) -> None:
    ppr = '<w:pPr><w:jc w:val="center"/></w:pPr>'
    attrs = f'{HR} o:hrpct="500" o:hralign="{align}"'
    (line,) = _lines(_doc(tmp_path, attrs, ppr=ppr))
    assert _rule(line) == pytest.approx((left, 200.0))


@pytest.mark.parametrize("share", ["0", "-5", "x", "5000"])
def test_a_senseless_share_is_all_of_it(qapp: Any, tmp_path: Path, share: str) -> None:
    (line,) = _lines(_doc(tmp_path, f'{HR} o:hrpct="{share}"'))
    assert _rule(line)[1] == pytest.approx(400.0)


def test_it_has_a_line_to_itself(qapp: Any, tmp_path: Path) -> None:
    before, rule, after = _lines(_doc(tmp_path, text="text"))
    assert _rule(rule)[1] == pytest.approx(400.0)
    assert before.width < 100.0 and after.width < 100.0


def test_a_missing_width_is_like_none(qapp: Any, tmp_path: Path) -> None:
    (line,) = _lines(_doc(tmp_path, style="height:1.5pt"))
    assert _rule(line)[1] == pytest.approx(400.0)


def test_a_stated_width_stays(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, style="width:120pt;height:1.5pt")
    assert "vml_hr" not in shapes(doc)[0].raw_data
    assert _rule(_lines(doc)[0])[1] == pytest.approx(120.0)


def test_a_line_someone_resized_keeps_its_width(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    shapes(doc)[0].width = 90.0
    assert _rule(_lines(doc)[0])[1] == pytest.approx(90.0)
    assert b"width:90pt" in saved_part(doc, "word/document.xml")


def test_other_rectangles_are_as_before(qapp: Any, tmp_path: Path) -> None:
    (line,) = _lines(_doc(tmp_path, ""))
    assert _rule(line)[1] == pytest.approx(72.0)


def test_a_column_that_follows_its_text_is_no_wider_for_it(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    assert _paragraph_widths(doc, doc.main.blocks[0], None) == pytest.approx((72.0, 72.0))


@pytest.mark.parametrize(("place", "left"), [(0, 100.0), (300, 0.0)])
def test_it_keeps_off_an_object_beside_it(
    qapp: Any, tmp_path: Path, place: float, left: float
) -> None:
    body = (
        '<w:p><w:r><w:pict><v:rect id="box" style="position:absolute;'
        f'margin-left:{place}pt;margin-top:0;width:132pt;height:60pt;z-index:1"><w10:wrap '
        'xmlns:w10="urn:schemas-microsoft-com:office:word" type="square"/></v:rect></w:pict></w:r>'
        f'<w:r><w:pict><v:rect id="rule" style="width:0;height:2pt" {HR}/></w:pict></w:r></w:p>'
    )
    doc = read_docx(docx(tmp_path / "beside.docx", body))
    canvas = WriterCanvasView(doc)
    box, rule = (canvas._object_box(item)[1] for item in shapes(doc))
    right = canvas.pagination.pages[0].body_left + canvas.pagination.pages[0].body_width
    assert rule.y < box.y + box.h
    assert rule.x >= box.x + box.w - 0.1 if left else rule.x + rule.w <= box.x + 0.1
    assert rule.x + rule.w <= right + 0.1
    assert rule.w > 200.0


@pytest.mark.parametrize(
    ("handle", "dx", "dy", "width", "height"),
    [("e", -100, 0, -100, 0), ("w", 100, 0, -100, 0), ("s", 0, 5, None, 5), ("se", -50, 5, -50, 5)],
)
def test_dragging_a_handle_starts_from_what_is_seen(
    qapp: Any, tmp_path: Path, handle: str, dx: float, dy: float, width: float | None, height: float
) -> None:
    doc = _doc(tmp_path, style="width:0;height:3pt")
    (item,) = shapes(doc)
    box = WriterCanvasView(doc)._object_box(item)[1]
    sides = (box.x, box.y, box.w, box.h)
    drag = FloatDrag(
        item=item,
        page_index=0,
        start=QPointF(0, 0),
        handle=handle,
        box=sides,
    )
    assert apply_drag(drag, QPointF(dx, dy))
    # Only the height was dragged: it goes on filling the text.
    assert item.width == pytest.approx(0.0 if width is None else box.w + width, abs=0.02)
    assert item.height == pytest.approx(3.0 + height)


def test_wrapping_it_keeps_its_width(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    (item,) = shapes(doc)
    canvas = WriterCanvasView(doc)
    seen = canvas._object_box(item)[1].w
    _apply_wrap_to_item(item, "square", canvas)
    assert item.width == pytest.approx(seen)


@pytest.mark.parametrize("change", [None, 200.0])
def test_format_object_shows_and_keeps_its_width(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: float | None
) -> None:
    doc = _doc(tmp_path)
    (item,) = shapes(doc)
    canvas = WriterCanvasView(doc)
    seen = canvas._object_box(item)[1].w
    canvas.select_float(0, item)

    def accept(dialog: FormatObjectDialog) -> QDialog.DialogCode:
        assert dialog.spin_width.value() == pytest.approx(seen, abs=0.06)
        if change is not None:
            dialog.spin_width.setValue(change)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(FormatObjectDialog, "exec", accept)
    assert format_object(canvas)
    assert item.width == pytest.approx(change or 0.0)


def test_one_placed_beside_the_text_has_a_width(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, style="position:absolute;margin-left:0;margin-top:10pt;height:3pt")
    assert shapes(doc)[0].width == pytest.approx(72.0)


def test_it_is_painted_across_the_page_and_saved_as_it_was(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    image, px = page_image(doc)
    grey = [
        x
        for x in range(image.width())
        if any(
            image.pixelColor(x, y).name() == "#a0a0a0"
            for y in range(int((doc.sect.mt - 5) * px), int((doc.sect.mt + 40) * px))
        )
    ]
    assert min(grey) == pytest.approx(doc.sect.ml * px, abs=2)
    assert max(grey) == pytest.approx((doc.sect.pg_w - doc.sect.mr) * px, abs=2)
    assert b'style="width:0;height:1.5pt"' in saved_part(doc, "word/document.xml")
