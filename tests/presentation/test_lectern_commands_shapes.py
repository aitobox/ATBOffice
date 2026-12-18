# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.shape.*``, ``lectern.text.*`` and ``lectern.table.*`` through the bus (#709)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.tools import table_ops
from tests.presentation.lectern_command_helpers import Lectern


def _blank_deck() -> Lectern:
    pres = Presentation.create_new(empty=True)
    pres.add_slide("blank")
    return Lectern(pres)


def _shape(deck: Lectern, shape_id: str):  # type: ignore[no-untyped-def]
    return next(s for s in deck.pres.slides[0].shapes if s.id == shape_id)


def test_insert_move_resize_rotate_and_delete_a_shape(qapp) -> None:
    deck = _blank_deck()
    data = deck.ok(
        "lectern.shape.insert", slide=0, geom="ellipse", x=10, y=20, w=100, h=50, text="Hi"
    )
    sid = data["shape_id"]
    assert sid == "sh_1"
    shape = _shape(deck, sid)
    assert shape.geom == "ellipse" and shape.text.plain_text == "Hi"
    assert deck.session.selection.shape_ids == [sid]

    deck.ok("lectern.shape.move", slide=0, shape_id=sid, dx=5, dy=-5)
    assert (_shape(deck, sid).x, _shape(deck, sid).y) == (15, 15)
    deck.ok("lectern.shape.move", slide=0, shape_id=sid, x=40, y=60)
    assert (_shape(deck, sid).x, _shape(deck, sid).y) == (40, 60)
    deck.ok("lectern.shape.resize", slide=0, shape_id=sid, w=300)
    assert (_shape(deck, sid).w, _shape(deck, sid).h) == (300, 50)
    deck.ok("lectern.shape.rotate", slide=0, shape_id=sid, angle=350, by=20)
    assert _shape(deck, sid).rot == 10

    deck.ok("lectern.shape.delete", slide=0, shape_ids=[sid])
    assert deck.pres.slides[0].shapes == []
    assert deck.steps == 6
    deck.undo()
    assert _shape(deck, sid).rot == 10

    assert deck.error("lectern.shape.insert", slide=0, type="table") == ERROR_INVALID_PARAMS
    assert deck.error("lectern.shape.move", slide=0, shape_id="nope", dx=1) == ERROR_INVALID_PARAMS


def test_text_boxes_and_lines_get_their_own_ids_and_no_fill(qapp) -> None:
    deck = _blank_deck()
    tb = deck.ok("lectern.shape.insert", slide=0, type="text", text="Body")["shape_id"]
    ln = deck.ok("lectern.shape.insert", slide=0, type="line", w=100, h=0)["shape_id"]
    assert (tb, ln) == ("tb_1", "ln_1")
    assert _shape(deck, tb).fill.type == "none"
    assert _shape(deck, ln).text is None


def test_z_order_group_ungroup_fill_line_and_geometry(qapp) -> None:
    deck = _blank_deck()
    ids = [deck.ok("lectern.shape.insert", slide=0, x=10 * i)["shape_id"] for i in range(3)]
    deck.ok("lectern.shape.set_z_order", slide=0, shape_ids=[ids[0]], where="front")
    assert [s.id for s in deck.pres.slides[0].shapes] == [ids[1], ids[2], ids[0]]
    deck.ok("lectern.shape.set_z_order", slide=0, shape_ids=[ids[0]], where="backward")
    assert [s.id for s in deck.pres.slides[0].shapes] == [ids[1], ids[0], ids[2]]
    assert deck.error("lectern.shape.set_z_order", slide=0, shape_ids=ids, where="up") == (
        ERROR_INVALID_PARAMS
    )

    group = deck.ok("lectern.shape.group", slide=0, shape_ids=[ids[1], ids[2]])
    assert group["shape_id"] == "grp_1" and group["kids"] == [ids[1], ids[2]]
    assert [s.id for s in deck.pres.slides[0].shapes] == [ids[0], "grp_1"]
    assert deck.error("lectern.shape.group", slide=0, shape_ids=[ids[0]]) == ERROR_INVALID_PARAMS

    # Group members are addressed by id too.
    deck.ok("lectern.shape.set_fill", slide=0, shape_ids=[ids[1]], fill={"color": "#FF0000"})
    member = deck.pres.slides[0].shapes[1].kids[0]
    assert member.fill.color == "#FF0000"

    data = deck.ok("lectern.shape.ungroup", slide=0, shape_ids=["grp_1"])
    assert data["shapes"] == [ids[1], ids[2]]
    assert [s.id for s in deck.pres.slides[0].shapes] == [ids[0], ids[1], ids[2]]

    deck.ok("lectern.shape.set_line", slide=0, shape_ids=ids, line={"width": 3, "dash": "dash"})
    assert all(s.line.width == 3 for s in deck.pres.slides[0].shapes)
    deck.ok("lectern.shape.set_geometry", slide=0, shape_id=ids[0], geom="roundRect")
    assert _shape(deck, ids[0]).geom == "roundRect"
    assert deck.error("lectern.shape.set_line", slide=0, shape_ids=ids, line={"thickness": 2}) == (
        ERROR_INVALID_PARAMS
    )


def test_text_set_and_format(qapp) -> None:
    deck = _blank_deck()
    sid = deck.ok("lectern.shape.insert", slide=0, type="text", text="old")["shape_id"]
    deck.ok("lectern.text.format_run", slide=0, shape_id=sid, format={"font": "Arial"})
    deck.ok("lectern.text.set", slide=0, shape_id=sid, text="Quarterly results\nSecond line")
    body = _shape(deck, sid).text
    assert [p.runs[0].text for p in body.paragraphs] == ["Quarterly results", "Second line"]
    assert all(p.runs[0].font == "Arial" for p in body.paragraphs)

    data = deck.ok(
        "lectern.text.format_run",
        slide=0,
        shape_id=sid,
        format={"bold": True, "size": 28},
        match="results",
    )
    assert data["runs"] == 1
    runs = body.paragraphs[0].runs
    assert [(r.text, r.bold) for r in runs] == [("Quarterly ", False), ("results", True)]
    assert runs[1].size == 28
    assert deck.error(
        "lectern.text.format_run", slide=0, shape_id=sid, format={"bold": True}, match="zzz"
    ) == (ERROR_INVALID_PARAMS)
    assert deck.error("lectern.text.format_run", slide=0, shape_id=sid, format={"weight": 700}) == (
        ERROR_INVALID_PARAMS
    )

    deck.ok(
        "lectern.text.format_paragraph",
        slide=0,
        shape_id=sid,
        paragraphs=[1],
        align="ctr",
        level=1,
        space_before=6,
        line_spacing=1.5,
    )
    para = body.paragraphs[1]
    assert para.props["algn"] == "ctr" and para.level == 1
    assert para.props["spcBef"] == {"pts": 6.0} and para.props["lnSpc"] == {"pct": 150.0}
    assert deck.error(
        "lectern.text.format_paragraph", slide=0, shape_id=sid, paragraphs=[5], align="l"
    ) == (ERROR_INVALID_PARAMS)

    deck.ok("lectern.text.set_bullets", slide=0, shape_id=sid, type="num", start=3)
    assert body.paragraphs[0].props["bu"] == {
        "t": "num",
        "ch": "1.",
        "scheme": "arabicPeriod",
        "start": 3,
    }
    deck.ok("lectern.text.set_bullets", slide=0, shape_id=sid, type="none")
    assert body.paragraphs[1].props["bu"] == {"t": "none"}


def test_tables_insert_fill_grow_shrink_and_style(qapp) -> None:
    deck = _blank_deck()
    data = deck.ok("lectern.table.insert", slide=0, data=[["A", "B"], ["1", "2"], ["3", "4"]])
    sid = data["shape_id"]
    assert (data["rows"], data["cols"]) == (3, 2)
    tbl = _shape(deck, sid).tbl
    assert table_ops.cell_plain_text(tbl, 2, 1) == "4"

    deck.ok("lectern.table.set_cell", slide=0, shape_id=sid, values=[["x", "y"]], row=1)
    assert table_ops.cell_plain_text(tbl, 1, 0) == "x"
    assert deck.error(
        "lectern.table.set_cell", slide=0, shape_id=sid, values=[["a", "b", "c"]]
    ) == (ERROR_INVALID_PARAMS)

    assert deck.ok("lectern.table.add_row", slide=0, shape_id=sid, index=3, count=2)["rows"] == 5
    assert deck.ok("lectern.table.add_col", slide=0, shape_id=sid, index=0)["cols"] == 3
    assert table_ops.cell_plain_text(tbl, 0, 1) == "A"
    assert deck.ok("lectern.table.delete_row", slide=0, shape_id=sid, index=3, count=2)["rows"] == 3
    assert deck.ok("lectern.table.delete_col", slide=0, shape_id=sid, index=0)["cols"] == 2
    assert deck.error("lectern.table.delete_col", slide=0, shape_id=sid, index=0, count=2) == (
        ERROR_INVALID_PARAMS
    )

    style = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
    data = deck.ok(
        "lectern.table.set_style",
        slide=0,
        shape_id=sid,
        style_id=style,
        options={"bandRow": False, "firstCol": True},
    )
    assert data["style_id"] == style
    assert data["options"]["firstRow"] is True and data["options"]["bandRow"] is False
    assert deck.error("lectern.table.set_style", slide=0, shape_id=sid, style_id="red") == (
        ERROR_INVALID_PARAMS
    )

    for _ in range(deck.steps):
        deck.undo()
    assert deck.pres.slides[0].shapes == []
