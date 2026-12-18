# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.slide.*`` through the command bus, headless (#709)."""

from __future__ import annotations

from atboffice.control.commands import ERROR_INVALID_PARAMS, get_command_registry
from tests.presentation.lectern_command_helpers import Lectern


def test_every_lectern_group_is_registered_process_wide() -> None:
    names = {spec.name for spec in get_command_registry().specs("presentation")}
    for name in (
        "lectern.slide.add",
        "lectern.shape.group",
        "lectern.text.format_run",
        "lectern.table.set_cell",
        "lectern.chart.insert",
        "lectern.smartart.update_nodes",
        "lectern.transition.set",
        "lectern.animation.add",
        "lectern.notes.set",
        "lectern.comment.reply",
    ):
        assert name in names


def test_add_delete_duplicate_and_move_slides_are_one_undo_step_each(qapp) -> None:
    deck = Lectern()
    first_id = deck.pres.slides[0].id
    data = deck.ok("lectern.slide.add", layout="text")
    assert data["slide"] == 1 and len(deck.pres.slides) == 2
    assert deck.session.selection.slide_index == 1
    added_id = data["slide_id"]

    deck.ok("lectern.slide.duplicate", slides=[0])
    assert [s.id for s in deck.pres.slides][0] == first_id
    assert len(deck.pres.slides) == 3 and deck.pres.slides[1].id != first_id

    deck.ok("lectern.slide.move", slide=2, to=0)
    assert deck.pres.slides[0].id == added_id

    deck.ok("lectern.slide.delete", slides=[0])
    assert added_id not in [s.id for s in deck.pres.slides]
    assert deck.steps == 4

    deck.undo()
    assert deck.pres.slides[0].id == added_id
    for _ in range(3):
        deck.undo()
    assert [s.id for s in deck.pres.slides] == [first_id]
    deck.redo()
    assert len(deck.pres.slides) == 2


def test_add_slide_at_a_position_and_bad_positions_are_refused(qapp) -> None:
    deck = Lectern(slides=2)
    assert deck.ok("lectern.slide.add", layout="title", index=0)["slide"] == 0
    assert deck.pres.slides[0].layout == "title"
    assert deck.error("lectern.slide.add", index=9) == ERROR_INVALID_PARAMS
    assert deck.error("lectern.slide.add", layout="nope") == ERROR_INVALID_PARAMS
    assert deck.error("lectern.slide.delete", slides=[]) == ERROR_INVALID_PARAMS
    assert deck.error("lectern.slide.move", slide=0, to=5) == ERROR_INVALID_PARAMS
    assert deck.steps == 1


def test_layout_background_hide_and_design(qapp) -> None:
    deck = Lectern(slides=3)
    deck.ok("lectern.slide.set_layout", slides=[1], layout="twoText")
    assert deck.pres.slides[1].layout == "twoText"

    deck.ok("lectern.slide.set_background", slides=[0], fill={"type": "solid", "color": "#112233"})
    assert deck.pres.slides[0].bg is not None and deck.pres.slides[0].bg.color == "#112233"
    deck.ok("lectern.slide.set_background", all=True, fill=None)
    assert all(s.bg is None for s in deck.pres.slides)
    assert (
        deck.error("lectern.slide.set_background", fill={"colour": "red"}) == ERROR_INVALID_PARAMS
    )

    deck.ok("lectern.slide.set_hide", slides=[2])
    assert deck.pres.slides[2].hidden is True
    deck.ok("lectern.slide.set_hide", slides=[2], hidden=False)
    assert deck.pres.slides[2].hidden is False

    before = set(deck.pres.designs)
    data = deck.ok("lectern.slide.apply_design", design="default", slides=[0])
    assert data["design_id"] not in before
    assert deck.pres.slides[0].design_id == data["design_id"]
    assert deck.error("lectern.slide.apply_design", design="no-such") == ERROR_INVALID_PARAMS


def test_a_command_on_a_non_lectern_session_fails_cleanly(qapp) -> None:
    deck = Lectern()
    writer = deck.manager.create(kind="writer")
    result = deck.bus.execute(writer.session_id, "lectern.slide.add", {}, origin="agent")
    assert not result.ok


def test_bus_commands_drive_an_open_window(qtbot, qapp) -> None:
    from atboffice.control.commands import CommandBus, CommandRegistry
    from atboffice.control.session import get_session_manager
    from atboffice.modules.presentation.commands import lectern_commands
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    session = win.ensure_session()
    registry = CommandRegistry()
    registry.register_all(lectern_commands())
    bus = CommandBus(registry, get_session_manager())
    ws = win.presentation_view.workspace
    before = len(win.presentation.slides)

    result = bus.execute(
        session.session_id, "lectern.slide.add", {"layout": "blank"}, origin="agent"
    )
    assert result.ok, result.error
    assert ws.thumbnail_list.count() == before + 1
    assert ws.current_slide_index == before
    result = bus.execute(
        session.session_id,
        "lectern.shape.insert",
        {"slide": before, "geom": "ellipse", "text": "From an agent"},
        origin="agent",
    )
    assert result.ok, result.error
    shape_id = result.data["shape_id"]
    assert any(s.id == shape_id for s in win.presentation.slides[before].shapes)
    assert ws.scene.get_shape_item(shape_id) is not None
    assert win.history.service.stack.count() == 2

    win.history.service.undo()
    win.history.service.undo()
    qapp.processEvents()
    assert len(win.presentation.slides) == before
    assert ws.thumbnail_list.count() == before
