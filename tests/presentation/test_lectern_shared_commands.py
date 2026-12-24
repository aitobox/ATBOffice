# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The commands that give Lectern what Quire's tables, objects and links already had."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes
from tests.presentation.lectern_command_helpers import Lectern


def _png() -> bytes:
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor("#3366CC"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data().data())


def _reopened(deck: Lectern):
    return read_pptx(write_pptx(deck.pres))


def _shape(pres, shape_id: str, slide: int = 0):
    return next(s for s in pres.slides[slide].shapes if s.id == shape_id)


def _table(deck: Lectern, **params) -> str:
    return str(deck.ok("lectern.table.insert", slide=0, **params)["shape_id"])


# -- tables ----------------------------------------------------------------------------


def test_a_new_table_follows_the_autofit_choice(qapp):
    deck = Lectern()
    fixed = _shape(deck.pres, _table(deck, rows=2, cols=3, fit="fixed", col_width=72.0))
    assert fixed.tbl["cols"] == pytest.approx([72.0] * 3)
    assert fixed.w == pytest.approx(216.0)
    window = _shape(deck.pres, _table(deck, rows=2, cols=3, fit="window"))
    assert window.w > 400
    words = [["a", "a much longer piece of text"]]
    contents = _shape(deck.pres, _table(deck, rows=1, cols=2, fit="contents", data=words))
    assert contents.tbl["cols"][0] < contents.tbl["cols"][1]
    assert contents.w < window.w


def test_a_table_never_gets_wider_than_the_slide(qapp):
    deck = Lectern()
    shape = _shape(deck.pres, _table(deck, rows=1, cols=20, fit="fixed", col_width=200.0))
    assert shape.x >= 0 and shape.x + shape.w <= deck.pres.w + 0.01


def test_autofit_changes_the_columns_and_is_one_step(qapp):
    deck = Lectern()
    sid = _table(deck, rows=1, cols=2, data=[["a", "a much longer piece of text"]])
    before, steps = list(_shape(deck.pres, sid).tbl["cols"]), deck.steps
    deck.ok("lectern.table.autofit", slide=0, shape_id=sid, mode="contents")
    assert _shape(deck.pres, sid).tbl["cols"] != pytest.approx(before)
    assert deck.steps == steps + 1
    deck.undo()
    assert _shape(deck.pres, sid).tbl["cols"] == pytest.approx(before)


def test_cells_align_both_ways_and_keep_it_in_the_file(qapp):
    deck = Lectern()
    sid = _table(deck, rows=2, cols=2, data=[["a", "b"], ["c", "d"]])
    deck.ok(
        "lectern.table.align_cells",
        slide=0,
        shape_id=sid,
        horizontal="center",
        vertical="middle",
        rows=[0, 0],
        cols=[1, 1],
    )
    table = next(s for s in _reopened(deck).slides[0].shapes if s.tbl)
    cells = [table_ops.ensure_tx(table_ops.cell(table.tbl, r, c)) for r, c in ((0, 1), (0, 0))]
    assert [c.paragraphs[0].props.get("algn", "l") for c in cells] == ["ctr", "l"]
    assert cells[0].anchor in ("ctr", "middle", "center")
    assert cells[1].anchor not in ("ctr", "middle", "center")


@pytest.mark.parametrize(("rows", "cols"), [(1, 2), (2, 1), (2, 3)])
def test_split_cells_keep_the_table_width_and_the_text(qapp, rows, cols):
    deck = Lectern()
    sid = _table(deck, rows=2, cols=2, data=[["a", "b"], ["c", "d"]])
    size = (_shape(deck.pres, sid).w, _shape(deck.pres, sid).h)
    deck.ok(
        "lectern.table.split",
        slide=0,
        shape_id=sid,
        rows=[0, 0],
        cols=[0, 0],
        into_rows=rows,
        into_cols=cols,
    )
    shape = _shape(deck.pres, sid)
    assert shape.w == pytest.approx(size[0])
    # Rows cut in half may be too low for their text; they then grow to fit it.
    assert shape.h >= size[1] - 0.01 and (rows > 1 or shape.h == pytest.approx(size[1]))
    saved = next(s for s in _reopened(deck).slides[0].shapes if s.tbl)
    assert len(saved.tbl["cols"]) == 2 + cols - 1
    assert len(saved.tbl["rows"]) == 2 + rows - 1
    texts = [
        table_ops.cell_plain_text(saved.tbl, r, c)
        for r in range(len(saved.tbl["rows"]))
        for c in range(len(saved.tbl["cols"]))
    ]
    assert sorted(t for t in texts if t) == ["a", "b", "c", "d"]


# -- objects ---------------------------------------------------------------------------


def _box(deck: Lectern) -> str:
    data = deck.ok("lectern.shape.insert", slide=0, geom="rect", x=100, y=100, w=80, h=40)
    return str(data["shape_id"])


def test_turning_and_flipping_survives_the_file(qapp):
    deck = Lectern()
    sid = _box(deck)
    deck.ok("lectern.shape.turn", slide=0, shape_ids=[sid], by=90)
    deck.ok("lectern.shape.turn", slide=0, shape_ids=[sid], flip="horizontal")
    shape = _shape(deck.pres, sid)
    saved = next(s for s in _reopened(deck).slides[0].shapes if (s.w, s.h) == (80, 40))
    assert saved.rot == pytest.approx(shape.rot) and saved.rot
    assert saved.flip_h and not saved.flip_v


def test_picture_corrections_and_no_effect(qapp):
    deck = Lectern()
    slide = deck.pres.slides[0]
    slide.add_shape(picture_shape_from_bytes(deck.pres, slide, _png(), ext="png"))
    sid = slide.shapes[-1].id
    deck.ok("lectern.picture.correct", slide=0, shape_ids=[sid], brightness=0.2, contrast=-0.4)
    shape = _shape(deck.pres, sid)
    assert (shape.brightness, shape.contrast) == pytest.approx((0.2, -0.4))
    saved = _reopened(deck).slides[0].shapes[-1]
    assert (saved.brightness, saved.contrast) == pytest.approx((0.2, -0.4), abs=0.01)

    original = _media(deck, sid)
    deck.ok("lectern.picture.apply_effect", slide=0, shape_ids=[sid], effect="blur")
    assert _media(deck, sid) != original
    with zipfile.ZipFile(io.BytesIO(write_pptx(deck.pres))) as package:
        pictures = [package.read(n) for n in package.namelist() if n.startswith("ppt/media/")]
    assert original not in pictures  # the file holds what is shown, not what it was made from
    deck.ok("lectern.picture.apply_effect", slide=0, shape_ids=[sid], effect="none")
    assert _media(deck, sid) == original


def _media(deck: Lectern, sid: str) -> bytes:
    return bytes(deck.pres.props["_media_map"][_shape(deck.pres, sid).media])


# -- links, text and comments ----------------------------------------------------------


def test_a_shape_links_to_a_page_or_a_slide_and_can_be_unlinked(qapp):
    deck = Lectern(slides=3)
    sid = _box(deck)
    link = {"slide": 0, "shape_ids": [sid]}
    deck.ok("lectern.shape.set_link", **link, url="https://example.com/a", tooltip="Go")
    saved = next(s for s in _reopened(deck).slides[0].shapes if (s.w, s.h) == (80, 40))
    assert "https://example.com/a" in str(saved.link) and "Go" in str(saved.link)

    deck.ok("lectern.shape.set_link", **link, slide_id=deck.pres.slides[2].id)
    again = _reopened(deck)
    saved = next(s for s in again.slides[0].shapes if (s.w, s.h) == (80, 40))
    assert again.slides[2].id in str(saved.link)

    deck.ok("lectern.shape.set_link", **link)
    assert not _shape(deck.pres, sid).link
    assert deck.error("lectern.shape.set_link", **link, slide_id="nope")


def test_runs_take_the_settings_the_font_dialog_has(qapp):
    deck = Lectern()
    sid = _box(deck)
    deck.ok("lectern.text.set", slide=0, shape_id=sid, text="Hello")
    look = {"baseline": 30000, "cap": "small", "spc": 2.0, "underline": True, "u_style": "dbl"}
    deck.ok("lectern.text.format_run", slide=0, shape_id=sid, format=look)
    saved = next(s for s in _reopened(deck).slides[0].shapes if (s.w, s.h) == (80, 40))
    run = saved.text.paragraphs[0].runs[0]
    assert {name: getattr(run, name) for name in look} == look


def test_all_comments_of_a_slide_or_of_the_deck_can_go(qapp):
    deck = Lectern(slides=2)
    for slide in (0, 0, 1):
        deck.ok("lectern.comment.add", slide=slide, text="note")
    assert deck.ok("lectern.comment.delete_all", slide=0) == {"deleted": 2}
    assert [len(s.comments) for s in deck.pres.slides] == [0, 1]
    assert deck.ok("lectern.comment.delete_all") == {"deleted": 1}
    deck.undo()
    assert [len(s.comments) for s in deck.pres.slides] == [0, 1]
    steps = deck.steps
    deck.ok("lectern.comment.delete_all", slide=0)
    assert deck.steps == steps  # nothing to delete, nothing to undo
