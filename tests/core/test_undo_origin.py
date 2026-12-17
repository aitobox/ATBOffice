# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #681: the session owns the undo history and every step says who made it.

A person and an agent edit the same document through the same history, so a
person's Ctrl+Z reverts an agent's edit and an agent's ``undo`` reverts the
person's. The ``origin`` tag is for telling them apart in the UI and over MCP,
not for keeping them apart in the stack.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from atboffice.control.commands import (
    CommandBus,
    CommandRegistry,
    CommandSpec,
)
from atboffice.control.session import (
    ORIGIN_AGENT,
    ORIGIN_SCRIPT,
    ORIGIN_UI,
    DocumentSession,
    SessionManager,
)
from atboffice.core.undo import DEFAULT_ORIGIN, AppliedCommand, UndoService


@dataclass
class TextParams:
    """One line of text to append."""

    text: str = ""


@pytest.fixture
def sessions() -> SessionManager:
    return SessionManager()


@pytest.fixture
def registry() -> CommandRegistry:
    registry = CommandRegistry()

    def _append(session: DocumentSession, params: TextParams) -> dict[str, Any]:
        lines: list[str] = session.model
        lines.append(params.text)
        session.history.record(
            "追加文本",
            lambda: lines.pop(),
            lambda: lines.append(params.text),
        )
        return {"lines": len(lines)}

    registry.register(
        CommandSpec(
            name="writer.text.append",
            label="追加文本",
            run=_append,
            params_model=TextParams,
            kind="writer",
            scope="text",
        )
    )
    return registry


@pytest.fixture
def bus(registry: CommandRegistry, sessions: SessionManager) -> CommandBus:
    return CommandBus(registry, sessions)


# -- the service ---------------------------------------------------------------


def test_a_step_is_attributed_to_the_person_by_default() -> None:
    """Nothing says otherwise, so the person at the keyboard made it."""
    history = UndoService()
    history.record("加粗", lambda: None, lambda: None)
    assert history.origins() == [DEFAULT_ORIGIN]
    assert DEFAULT_ORIGIN == ORIGIN_UI


def test_the_origin_block_tags_every_step_inside_it() -> None:
    history = UndoService()
    with history.origin(ORIGIN_AGENT):
        history.record("加粗", lambda: None, lambda: None)
    history.record("倾斜", lambda: None, lambda: None)
    assert history.origins() == [ORIGIN_AGENT, ORIGIN_UI]


def test_the_origin_block_restores_the_previous_author() -> None:
    history = UndoService()
    with history.origin(ORIGIN_SCRIPT):
        assert history.current_origin == ORIGIN_SCRIPT
        with history.origin(ORIGIN_AGENT):
            assert history.current_origin == ORIGIN_AGENT
        assert history.current_origin == ORIGIN_SCRIPT
    assert history.current_origin == ORIGIN_UI


def test_an_explicit_command_origin_wins_over_the_block() -> None:
    """A pushed command already knows who made it."""
    history = UndoService()
    with history.origin(ORIGIN_UI):
        history.push(AppliedCommand("加粗", lambda: None, lambda: None, origin=ORIGIN_AGENT))
    assert history.origins() == [ORIGIN_AGENT]


def test_a_macro_is_one_step_with_one_author() -> None:
    """Several recorded changes collapse into a single, attributed step."""
    history = UndoService()
    with history.macro("设置单元格", origin=ORIGIN_AGENT):
        history.record("a", lambda: None, lambda: None)
        history.record("b", lambda: None, lambda: None)
    assert len(history) == 1
    assert history.origins() == [ORIGIN_AGENT]
    assert history.labels("undo") == ["设置单元格"]


def test_a_macro_defaults_to_the_surrounding_author() -> None:
    history = UndoService()
    with history.origin(ORIGIN_SCRIPT), history.macro("设置单元格"):
        history.record("a", lambda: None, lambda: None)
    assert history.origins() == [ORIGIN_SCRIPT]


def test_nested_macros_stay_one_step() -> None:
    history = UndoService()
    with history.macro("外层", origin=ORIGIN_AGENT):
        with history.macro("内层"):
            history.record("a", lambda: None, lambda: None)
        history.record("b", lambda: None, lambda: None)
    assert len(history) == 1
    assert history.origins() == [ORIGIN_AGENT]


def test_origins_follow_undo_and_redo_order() -> None:
    history = UndoService()
    with history.origin(ORIGIN_UI):
        history.record("第一步", lambda: None, lambda: None)
    with history.origin(ORIGIN_AGENT):
        history.record("第二步", lambda: None, lambda: None)
    history.undo()

    assert history.origins("undo") == [ORIGIN_UI]
    assert history.origins("redo") == [ORIGIN_AGENT]
    assert history.origins() == [ORIGIN_UI, ORIGIN_AGENT]


def test_steps_report_label_and_author_together() -> None:
    history = UndoService()
    with history.origin(ORIGIN_AGENT):
        history.record("追加文本", lambda: None, lambda: None)
    assert history.steps() == [{"index": 0, "label": "追加文本", "origin": ORIGIN_AGENT}]


def test_a_new_step_discards_the_redo_branch_and_its_authors() -> None:
    """QUndoStack drops redoable steps on a push; the tags must follow."""
    history = UndoService()
    with history.origin(ORIGIN_UI):
        history.record("第一步", lambda: None, lambda: None)
    with history.origin(ORIGIN_AGENT):
        history.record("第二步", lambda: None, lambda: None)
    history.undo()
    with history.origin(ORIGIN_SCRIPT):
        history.record("新分支", lambda: None, lambda: None)

    assert history.labels("undo") == ["新分支", "第一步"]
    assert history.origins() == [ORIGIN_UI, ORIGIN_SCRIPT]


def test_the_oldest_author_is_dropped_with_the_oldest_step() -> None:
    """The history is bounded, so the tags stay aligned when it overflows."""
    history = UndoService(limit=3)
    for index, author in enumerate([ORIGIN_UI, ORIGIN_AGENT, ORIGIN_SCRIPT, ORIGIN_UI]):
        with history.origin(author):
            history.record(f"第{index}步", lambda: None, lambda: None)

    assert len(history) == 3
    assert history.origins() == [ORIGIN_AGENT, ORIGIN_SCRIPT, ORIGIN_UI]


def test_clearing_forgets_the_authors_too() -> None:
    history = UndoService()
    with history.origin(ORIGIN_AGENT):
        history.record("追加文本", lambda: None, lambda: None)
    history.clear()
    assert history.origins() == []


def test_an_unknown_index_reports_the_default_author() -> None:
    """Steps recorded before this change exist; they are the person's."""
    history = UndoService()
    assert history.origin_at(0) == DEFAULT_ORIGIN
    assert history.origin_at(-1) == DEFAULT_ORIGIN


def test_a_paused_block_records_nothing_and_tags_nothing() -> None:
    history = UndoService()
    with history.paused(), history.origin(ORIGIN_AGENT):
        assert history.record("追加文本", lambda: None, lambda: None) is False
    assert history.origins() == []


# -- through the session and the bus --------------------------------------------


def test_the_session_owns_one_history_for_everyone(sessions: SessionManager) -> None:
    """An attached window and an agent share the same stack, not two of them."""
    session = sessions.create(kind="writer", model=[])
    assert session.history is session.history


def test_an_agent_command_is_tagged_agent(bus: CommandBus, sessions: SessionManager) -> None:
    session = sessions.create(kind="writer", model=[])
    result = bus.execute(
        session.session_id, "writer.text.append", {"text": "hi"}, origin=ORIGIN_AGENT
    )

    assert result.ok is True
    assert session.history.origins() == [ORIGIN_AGENT]
    assert session.history.labels("undo") == ["追加文本"]


def test_a_ui_command_is_tagged_ui(bus: CommandBus, sessions: SessionManager) -> None:
    session = sessions.create(kind="writer", model=[])
    bus.execute(session.session_id, "writer.text.append", {"text": "hi"}, origin=ORIGIN_UI)
    assert session.history.origins() == [ORIGIN_UI]


def test_a_person_can_undo_an_agent_edit(bus: CommandBus, sessions: SessionManager) -> None:
    """Ctrl+Z is the same stack the agent pushed onto."""
    session = sessions.create(kind="writer", model=[])
    bus.execute(
        session.session_id, "writer.text.append", {"text": "由助手写入"}, origin=ORIGIN_AGENT
    )
    assert session.model == ["由助手写入"]

    assert session.history.undo() is True

    assert session.model == []
    assert session.history.can_redo() is True


def test_an_agent_can_undo_a_person_edit(bus: CommandBus, sessions: SessionManager) -> None:
    session = sessions.create(kind="writer", model=[])
    bus.execute(session.session_id, "writer.text.append", {"text": "手动输入"}, origin=ORIGIN_UI)

    result = bus.undo(session.session_id)

    assert result.ok is True
    assert result.data == {"steps": 1}
    assert session.model == []


def test_each_command_is_exactly_one_undo_step(bus: CommandBus, sessions: SessionManager) -> None:
    session = sessions.create(kind="writer", model=[])
    for text in ("一", "二", "三"):
        bus.execute(session.session_id, "writer.text.append", {"text": text}, origin=ORIGIN_AGENT)

    assert len(session.history) == 3
    assert session.history.origins() == [ORIGIN_AGENT] * 3


def test_an_undo_through_the_bus_is_attributed(bus: CommandBus, sessions: SessionManager) -> None:
    """The ChangeEvent says who asked for the undo, so a window can say so too."""
    session = sessions.create(kind="writer", model=[])
    seen: list[tuple[str, str]] = []
    session.add_observer(lambda event: seen.append((event.scope, event.origin)))

    bus.execute(session.session_id, "writer.text.append", {"text": "hi"}, origin=ORIGIN_UI)
    bus.undo(session.session_id, origin=ORIGIN_AGENT)

    assert seen == [("text", ORIGIN_UI), ("history", ORIGIN_AGENT)]


def test_a_read_only_command_records_nothing(sessions: SessionManager) -> None:
    """A read tool must not put a step in the person's history."""
    registry = CommandRegistry()
    registry.register(
        CommandSpec(
            name="writer.read.lines",
            label="读取文本",
            run=lambda session, params: {"lines": list(session.model)},
            undoable=False,
            read_only=True,
            kind="writer",
        )
    )
    session = sessions.create(kind="writer", model=["a"])

    CommandBus(registry, sessions).execute(
        session.session_id, "writer.read.lines", origin=ORIGIN_AGENT
    )

    assert session.has_history is False
