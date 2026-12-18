# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Charts, diagrams, transitions, animations, notes and comments through the bus (#709)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.presentation.chart.model import ChartData
from tests.presentation.lectern_command_helpers import Lectern


def test_charts_insert_and_update_their_data(qapp) -> None:
    deck = Lectern()
    data = deck.ok(
        "lectern.chart.insert",
        slide=0,
        kind="bar",
        title="Sales",
        categories=["Q1", "Q2"],
        series=[{"name": "East", "values": [1, 2]}, {"name": "West", "values": [3, 4]}],
    )
    shape = next(s for s in deck.pres.slides[0].shapes if s.id == data["shape_id"])
    chart = ChartData.from_dict(shape.chart)
    assert (chart.kind, chart.title, chart.cats) == ("bar", "Sales", ["Q1", "Q2"])
    assert [s.vals for s in chart.series] == [[1.0, 2.0], [3.0, 4.0]]

    deck.ok(
        "lectern.chart.update_data",
        slide=0,
        shape_id=shape.id,
        categories=["Q1", "Q2", "Q3"],
        series=[{"name": "All", "values": [5, 6, 7]}],
        kind="line",
    )
    chart = ChartData.from_dict(shape.chart)
    assert chart.kind == "line" and chart.cats == ["Q1", "Q2", "Q3"]
    assert [s.name for s in chart.series] == ["All"]
    assert deck.error(
        "lectern.chart.update_data", slide=0, shape_id=shape.id, categories=["only one"]
    ) == (ERROR_INVALID_PARAMS)
    assert deck.error(
        "lectern.chart.insert", slide=0, categories=["a"], series=[{"values": [1, 2]}]
    ) == (ERROR_INVALID_PARAMS)
    assert deck.error("lectern.chart.insert", slide=0, kind="sparkline") == ERROR_INVALID_PARAMS


def test_smartart_insert_and_update_nodes(qapp) -> None:
    deck = Lectern()
    data = deck.ok(
        "lectern.smartart.insert",
        slide=0,
        layout="process",
        nodes=["Plan", {"text": "Build", "kids": ["Code", "Test"]}, "Ship"],
    )
    shape = next(s for s in deck.pres.slides[0].shapes if s.id == data["shape_id"])
    assert shape.sa["layout"] == "process"
    assert [it["text"] for it in shape.sa["items"]] == ["Plan", "Build", "Ship"]
    assert shape.kids, "the diagram is laid out into shapes"

    deck.ok("lectern.smartart.update_nodes", slide=0, shape_id=shape.id, nodes=["One", "Two"])
    assert [it["text"] for it in shape.sa["items"]] == ["One", "Two"]
    assert deck.error("lectern.smartart.insert", slide=0, layout="nope") == ERROR_INVALID_PARAMS


def test_transitions_and_animations(qapp) -> None:
    deck = Lectern(slides=3)
    deck.ok("lectern.transition.set", type="push", speed="slow", dir="l", after=2.5, all=True)
    assert all(s.transition.type == "push" for s in deck.pres.slides)
    assert deck.pres.slides[2].transition.after == 2.5
    assert deck.error("lectern.transition.set", speed="warp") == ERROR_INVALID_PARAMS

    sid = deck.ok("lectern.shape.insert", slide=0)["shape_id"]
    a1 = deck.ok("lectern.animation.add", slide=0, shape_id=sid, eff="fly", dir="b")["animation_id"]
    a2 = deck.ok("lectern.animation.add", slide=0, shape_id=sid, cls="emph", eff="spin", index=0)[
        "animation_id"
    ]
    assert [a.id for a in deck.pres.slides[0].animations] == [a2, a1]
    deck.ok(
        "lectern.animation.update",
        slide=0,
        animation_id=a1,
        values={"start": "after", "dur": 1000},
        index=0,
    )
    anim = deck.pres.slides[0].animations[0]
    assert (anim.id, anim.start, anim.dur) == (a1, "after", 1000)
    assert deck.error(
        "lectern.animation.update", slide=0, animation_id=a1, values={"speed": 2}
    ) == (ERROR_INVALID_PARAMS)
    assert deck.error("lectern.animation.add", slide=0, shape_id="ghost") == ERROR_INVALID_PARAMS

    deck.ok("lectern.animation.remove", slide=0, animation_ids=[a2])
    assert [a.id for a in deck.pres.slides[0].animations] == [a1]
    # Deleting the shape takes its animations with it.
    deck.ok("lectern.shape.delete", slide=0, shape_ids=[sid])
    assert deck.pres.slides[0].animations == []


def test_notes_and_comments(qapp) -> None:
    deck = Lectern()
    for text in ("D", "Do", "Don't forget"):
        deck.ok("lectern.notes.set", slide=0, text=text)
    assert deck.pres.slides[0].notes == "Don't forget"
    assert deck.steps == 3  # each command is its own undo step
    deck.undo()
    assert deck.pres.slides[0].notes == "Do"
    deck.redo()

    c = deck.ok("lectern.comment.add", slide=0, text="Check the numbers", author="Ana")
    comment = deck.pres.slides[0].comments[0]
    assert comment.id == c["comment_id"] and comment.text == "Check the numbers"
    assert deck.pres.find_author(comment.author_id).name == "Ana"
    r = deck.ok("lectern.comment.reply", slide=0, comment_id=comment.id, text="Done", author="Bo")
    assert r["replies"] == 1 and comment.replies[0].text == "Done"
    assert deck.error("lectern.comment.add", slide=0, text="  ") == ERROR_INVALID_PARAMS

    deck.ok("lectern.comment.delete", slide=0, comment_id=comment.id)
    assert deck.pres.slides[0].comments == []
    deck.undo()
    assert deck.pres.slides[0].comments[0].replies[0].text == "Done"


def test_deleting_a_group_drops_its_members_animations(qapp) -> None:
    deck = Lectern()
    a = deck.ok("lectern.shape.insert", slide=0, x=0)["shape_id"]
    b = deck.ok("lectern.shape.insert", slide=0, x=50)["shape_id"]
    deck.ok("lectern.animation.add", slide=0, shape_id=a)
    group = deck.ok("lectern.shape.group", slide=0, shape_ids=[a, b])["shape_id"]
    assert deck.ok("lectern.shape.delete", slide=0, shape_ids=[group])["deleted"] == [group]
    assert deck.pres.slides[0].animations == []
