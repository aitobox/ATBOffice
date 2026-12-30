# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VML horizontal lines are as wide as the text around them (#1300)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.portions import LayoutLine, layout_paragraph
from atboffice.modules.writer.layout.table_autofit import _paragraph_widths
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


def test_it_does_not_widen_a_column_that_follows_its_text(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    assert max(_paragraph_widths(doc, doc.main.blocks[0], None)) < 1.0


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
