# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Accents over a letter stand at one height (#1228)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.math_layout import RenderPath, layout_math_item
from atboffice.modules.writer.models.omml import MathAccent, OfficeMathItem, parse_omml

FIXTURE = Path(__file__).parents[3] / "docs/word/craft/libreoffice__495057ad474f__math-accents.docx"


def _accent(ch: str) -> OfficeMathItem:
    return parse_omml(
        f'<m:oMath><m:acc><m:accPr><m:chr m:val="{ch}"/></m:accPr>'
        "<m:e><m:r><m:t>a</m:t></m:r></m:e></m:acc></m:oMath>"
    )


def _band(item: OfficeMathItem) -> tuple[float, float]:
    """Top and bottom of the mark above the baseline, in points."""
    box = layout_math_item(item, 12.0)
    (mark,) = [op for op in box.render_ops if isinstance(op, RenderPath)]
    rect = mark.path.boundingRect()
    return box.baseline - rect.top(), box.baseline - rect.bottom()


def test_every_accent_of_the_file_is_drawn_at_one_height(qapp) -> None:
    items = [r for b in read_docx(FIXTURE).main.blocks for r in b.runs]
    nodes = [n for r in items if isinstance(r, OfficeMathItem) for n in r.nodes]
    accents = [n for n in nodes if isinstance(n, MathAccent)]
    assert len(accents) == 12
    bands = [_band(OfficeMathItem(nodes=[n])) for n in accents]
    bottoms = [bottom for _top, bottom in bands]
    assert max(top for top, _bottom in bands) - min(bottoms) < 12.0 * 0.4


@pytest.mark.parametrize("ch", ["\u0301", "\u0300", "\u030a"])
def test_the_new_marks_stand_where_the_hat_does(qapp, ch: str) -> None:
    hat_top, hat_bottom = _band(_accent("\u0302"))
    top, bottom = _band(_accent(ch))
    assert bottom == pytest.approx(hat_bottom, abs=0.1)
    assert top == pytest.approx(hat_top, abs=0.5)


def test_acute_and_grave_lean_apart(qapp) -> None:
    ends = []
    for ch in ("\u0301", "\u0300"):
        box = layout_math_item(_accent(ch), 12.0)
        (mark,) = [op for op in box.render_ops if isinstance(op, RenderPath)]
        low = max((mark.path.elementAt(i) for i in range(2)), key=lambda e: e.y)
        ends.append(low.x < mark.path.boundingRect().center().x())
    assert ends == [True, False]


@pytest.mark.parametrize(
    ("spacing", "combining"),
    [("\u00b4", "\u0301"), ("`", "\u0300"), ("\u02da", "\u030a"), ("\u02d9", "\u0307")],
)
def test_a_character_of_its_own_is_the_same_accent(qapp, spacing: str, combining: str) -> None:
    assert _band(_accent(spacing)) == pytest.approx(_band(_accent(combining)))


def test_the_accents_are_saved_as_they_were(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    write_docx(read_docx(FIXTURE), str(out))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) <= set(b.namelist())
        assert b.read("word/document.xml").decode().count("<m:acc>") == 12
