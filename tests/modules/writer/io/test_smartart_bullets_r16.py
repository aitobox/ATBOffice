# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bullets and numbers in the text of SmartArt (#1226)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_graphics import dml_text_story
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import Document, plain_text
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.vfs import etree as ET

FIXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__65c10c3ce0a3__tdf151518_SmartArtTextLocation.docx"
)
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
THEME = {"accent1": "#4F81BD"}


def _paragraphs(*items: tuple[str, str]) -> list[Any]:
    """Paragraphs of a text body from the attributes and content of ``a:pPr`` and a text."""
    body = "".join(
        f"<a:p><a:pPr {attrs}</a:pPr>"
        + (f'<a:r><a:rPr sz="2000"/><a:t>{text}</a:t></a:r>' if text else "")
        + "</a:p>"
        for attrs, text in items
    )
    story = dml_text_story(ET.fromstring(f'<t xmlns:a="{A}">{body}</t>'), THEME)
    assert story is not None
    return story.blocks


def _texts(*items: tuple[str, str]) -> list[str]:
    return [plain_text(p) for p in _paragraphs(*items)]


def _diagrams() -> list[ShapeItem]:
    runs = [r for b in read_docx(FIXTURE).main.blocks for r in getattr(b, "runs", [])]
    return [r for r in runs if isinstance(r, ShapeItem) and r.children]


def _lines(shape: ShapeItem) -> list[str]:
    return [plain_text(p) for c in shape.children if c.item.story for p in c.item.story.blocks]


def test_the_target_list_has_its_bullets_and_the_others_none() -> None:
    target, *others = _diagrams()
    bulleted = [t for t in _lines(target) if t.startswith("•")]
    assert bulleted == ["•\tCat", "•\tDog", "•\tPig", "•\tCow", "•\tTiger", "•\tMonkey"]
    assert len(others) == 3
    for shape in others:
        assert not any("•" in t for t in _lines(shape))
        assert all(
            p.p_pr.ind.left == 0.0 and not p.p_pr.tabs
            for c in shape.children
            if c.item.story
            for p in c.item.story.blocks
        )


def test_the_text_follows_a_bullet_wider_than_its_indent(qapp) -> None:
    para = next(
        p
        for c in _diagrams()[0].children
        if c.item.story
        for p in c.item.story.blocks
        if plain_text(p).endswith("Cat")
    )
    bullet, tab, _text = layout_paragraph(para, container_width=100.0).lines[0].portions
    # The indent is 4.5 points, and a stop is at most a point and its tolerance away.
    assert 4.5 <= bullet.width + tab.width <= max(4.5, bullet.width + 1.1)


def test_the_text_hangs_at_the_margin(qapp) -> None:
    (para,) = _paragraphs(
        ('algn="l" marL="342900" indent="-342900"><a:buChar char="•"/>', "word " * 12),
    )
    first, second, *_rest = layout_paragraph(para, container_width=150.0).lines
    bullet, tab = first.portions[:2]
    assert first.indent_left == pytest.approx(0.0)
    assert bullet.width + tab.width == pytest.approx(27.0)
    assert second.indent_left == pytest.approx(27.0)


def test_the_look_of_the_bullet() -> None:
    blocks = _paragraphs(
        ('><a:buClr><a:srgbClr val="FF0000"/></a:buClr><a:buSzPct val="50000"/>', "x"),
        (
            '><a:buClr><a:srgbClr val="FF0000"/></a:buClr><a:buSzPct val="50000"/>'
            '<a:buFont typeface="Arial"/><a:buChar char="••"/>',
            "x",
        ),
        ('><a:buSzPts val="900"/><a:buFont typeface="Wingdings"/><a:buChar char="§"/>', "x"),
        ('><a:buSzPct val="bad"/><a:buChar char="-"/>', "x"),
    )
    assert plain_text(blocks[0]) == "x"
    bullet, _tab, text = blocks[1].runs
    assert (bullet.text, bullet.r_pr.color, bullet.r_pr.sz, bullet.r_pr.font) == (
        "•",
        "FF0000",
        10.0,
        "Arial",
    )
    assert (text.r_pr.color, text.r_pr.sz) == ("auto", 20.0)
    assert (blocks[2].runs[0].text, blocks[2].runs[0].r_pr.sz) == ("▪", 9.0)
    assert blocks[3].runs[0].r_pr.sz == 20.0


def test_numbers_count_per_level() -> None:
    one = '><a:buAutoNum type="arabicPeriod"/>'
    sub = 'lvl="1"><a:buAutoNum type="alphaLcParenR"/>'
    assert _texts(
        (one, "a"), (sub, "b"), (sub, "c"), (one, "d"), (one, ""), (sub, "e"), (one, "f")
    ) == ["1.\ta", "a)\tb", "b)\tc", "2.\td", "", "a)\te", "3.\tf"]
    assert _texts(
        ('><a:buAutoNum type="romanUcPeriod" startAt="4"/>', "a"),
        ('><a:buAutoNum type="romanUcPeriod" startAt="4"/>', "b"),
        ("><a:buNone/>", "c"),
        ('><a:buAutoNum type="romanUcPeriod" startAt="4"/>', "d"),
    ) == ["IV.\ta", "V.\tb", "c", "IV.\td"]


def test_the_diagram_is_saved_as_it_was(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    doc: Document = read_docx(FIXTURE)
    write_docx(doc, str(out))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) <= set(b.namelist())
        for name in a.namelist():
            if name.startswith("word/diagrams/"):
                assert a.read(name) == b.read(name)
