# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Control-layer commands: schema generation, execution, typed errors, and threading."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Literal

import pytest
from PySide6.QtCore import QCoreApplication, QObject, QThread

from atboffice.control.commands import (
    ERROR_FAILED,
    ERROR_INVALID_PARAMS,
    ERROR_NO_SESSION,
    ERROR_PROTECTED,
    ERROR_STALE_REVISION,
    ERROR_UNKNOWN_COMMAND,
    CommandBus,
    CommandError,
    CommandRegistry,
    CommandResult,
    CommandSpec,
    ProtectedError,
    get_command_bus,
    get_command_registry,
    reset_command_bus,
)
from atboffice.control.schema import (
    InvalidParamsError,
    UnsupportedAnnotationError,
    coerce_params,
    schema_for,
    schema_for_annotation,
)
from atboffice.control.session import (
    ORIGIN_AGENT,
    ORIGIN_UI,
    ChangeEvent,
    DocumentSession,
    SessionManager,
)
from atboffice.core.undo import UndoService

# -- parameter models used across the tests ----------------------------------


@dataclass
class SetValues:
    """Parameters of a spreadsheet write."""

    sheet: str
    values: list[str]
    start: str = "A1"
    overwrite: bool = True


@dataclass
class NoRequired:
    """Parameters that are all optional."""

    note: str = ""


class Alignment(Enum):
    """A parameter that is one of a fixed set."""

    LEFT = "left"
    RIGHT = "right"


@dataclass
class Nested:
    """Parameters holding another dataclass."""

    target: SetValues
    comment: str | None = None


@dataclass
class Assorted:
    """One field per supported annotation shape."""

    count: int
    ratio: float
    flag: bool
    where: Path
    mode: Literal["fast", "exact"]
    align: Alignment
    tags: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)
    anything: Any = None


# -- fixtures -----------------------------------------------------------------


@pytest.fixture
def sessions() -> SessionManager:
    """An isolated session registry."""
    return SessionManager()


@pytest.fixture
def registry() -> CommandRegistry:
    """An empty command registry."""
    return CommandRegistry()


@pytest.fixture
def bus(registry: CommandRegistry, sessions: SessionManager) -> CommandBus:
    """A bus wired to the isolated registry and sessions."""
    return CommandBus(registry, sessions)


@pytest.fixture
def session(sessions: SessionManager) -> DocumentSession:
    """A headless spreadsheet session with an undo history."""
    return sessions.create(kind="spreadsheet", model={}, history=UndoService())


def echo_spec(**overrides: Any) -> CommandSpec:
    """A command that records what it was called with."""
    defaults: dict[str, Any] = {
        "name": "ledger.cell.set_values",
        "label": "设置单元格",
        "params_model": SetValues,
        "run": lambda session, params: (
            None if params is None else {"sheet": params.sheet, "values": params.values}
        ),
        "kind": "spreadsheet",
    }
    defaults.update(overrides)
    return CommandSpec(**defaults)


# -- JSON Schema generation ----------------------------------------------------


def test_schema_describes_required_and_optional_fields() -> None:
    """Fields without a default are required; the rest are not."""
    schema = schema_for(SetValues)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == ["sheet", "values"]
    assert schema["properties"]["sheet"] == {"type": "string"}
    assert schema["properties"]["values"] == {"type": "array", "items": {"type": "string"}}
    assert schema["properties"]["overwrite"] == {"type": "boolean"}


def test_schema_for_a_command_without_parameters_accepts_nothing() -> None:
    """``describe_command`` still returns an object schema for a bare command."""
    assert schema_for(None) == {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }


def test_schema_omits_required_when_every_field_has_a_default() -> None:
    """An all-optional command has no ``required`` key at all."""
    assert "required" not in schema_for(NoRequired)


def test_schema_covers_every_supported_annotation() -> None:
    """Scalars, paths, literals, enums, lists, dicts and Any all describe cleanly."""
    properties = schema_for(Assorted)["properties"]
    assert properties["count"] == {"type": "integer"}
    assert properties["ratio"] == {"type": "number"}
    assert properties["flag"] == {"type": "boolean"}
    assert properties["where"] == {"type": "string", "format": "path"}
    assert properties["mode"] == {"type": "string", "enum": ["fast", "exact"]}
    assert properties["align"] == {"enum": ["left", "right"]}
    assert properties["tags"] == {"type": "array", "items": {"type": "string"}}
    assert properties["extras"] == {"type": "object"}
    assert properties["anything"] == {}


def test_optional_field_is_described_by_its_inner_type() -> None:
    """``str | None`` is a string an agent may leave out, not a union."""
    schema = schema_for(Nested)
    assert schema["properties"]["comment"] == {"type": "string"}
    assert schema["required"] == ["target"]


def test_nested_dataclass_is_described_inline() -> None:
    """An agent reads one schema, not a bag of references."""
    inner = schema_for(Nested)["properties"]["target"]
    assert inner["type"] == "object"
    assert sorted(inner["required"]) == ["sheet", "values"]


def test_an_unsupported_annotation_fails_when_the_schema_is_built() -> None:
    """The gap surfaces on the developer's machine, not in an agent's error."""

    @dataclass
    class Weird:
        when: complex

    with pytest.raises(UnsupportedAnnotationError):
        schema_for(Weird)
    with pytest.raises(UnsupportedAnnotationError):
        schema_for_annotation(complex)
    with pytest.raises(UnsupportedAnnotationError):
        schema_for(int)


# -- parameter validation ------------------------------------------------------


def test_valid_params_are_built_into_the_dataclass() -> None:
    """A plain JSON object becomes the command's typed parameters."""
    params = coerce_params(SetValues, {"sheet": "Sheet1", "values": ["1", "2"]})
    assert params == SetValues(sheet="Sheet1", values=["1", "2"])
    assert params.start == "A1"


def test_a_missing_required_parameter_is_reported() -> None:
    """The message names the parameter, so an agent can fix it."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(SetValues, {"sheet": "Sheet1"})
    assert excinfo.value.errors == ["values: required parameter is missing"]


def test_an_unknown_parameter_is_reported() -> None:
    """A typo fails loudly rather than being ignored."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(SetValues, {"sheet": "S", "values": [], "shete": "S"})
    assert "shete: unknown parameter" in excinfo.value.errors


def test_every_problem_is_reported_at_once() -> None:
    """An agent fixes one round trip, not three."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(SetValues, {"values": 3, "nope": 1})
    assert len(excinfo.value.errors) == 3


def test_a_wrong_type_names_what_was_expected() -> None:
    """``values`` must be an array."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(SetValues, {"sheet": "S", "values": "A1"})
    assert excinfo.value.errors == ["values: expected an array, got str"]


def test_a_whole_number_sent_as_json_float_is_accepted() -> None:
    """JSON has one number type, so 3.0 is a valid integer."""
    params = coerce_params(Assorted, _assorted(count=3.0))
    assert params.count == 3
    assert isinstance(params.count, int)


def test_a_fractional_number_is_not_an_integer() -> None:
    """3.5 is not a row count."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(Assorted, _assorted(count=3.5))
    assert excinfo.value.errors == ["count: expected an integer, got float"]


def test_a_boolean_is_not_a_number() -> None:
    """Python's bool-is-an-int must not let ``True`` through as a count."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(Assorted, _assorted(count=True))
    assert excinfo.value.errors == ["count: expected an integer, got a boolean"]


def test_a_path_arrives_as_a_string_and_becomes_a_path() -> None:
    """JSON has no path type."""
    params = coerce_params(Assorted, _assorted(where="/tmp/out.xlsx"))
    assert params.where == Path("/tmp/out.xlsx")


def test_a_literal_outside_the_set_is_rejected() -> None:
    """``mode`` is one of two words."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(Assorted, _assorted(mode="sloppy"))
    assert "expected one of ['fast', 'exact']" in excinfo.value.errors[0]


def test_an_enum_arrives_as_its_value() -> None:
    """An agent sends ``"left"``; the command receives ``Alignment.LEFT``."""
    params = coerce_params(Assorted, _assorted(align="left"))
    assert params.align is Alignment.LEFT
    with pytest.raises(InvalidParamsError):
        coerce_params(Assorted, _assorted(align="sideways"))


def test_list_items_are_validated_with_their_position() -> None:
    """The message says which element is wrong."""
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(SetValues, {"sheet": "S", "values": ["a", 2, "c"]})
    assert excinfo.value.errors == ["values[1]: expected a string, got int"]


def test_a_nested_object_is_validated_too() -> None:
    """A nested dataclass reports its own field names."""
    built = coerce_params(Nested, {"target": {"sheet": "S", "values": ["1"]}})
    assert built.target == SetValues(sheet="S", values=["1"])
    with pytest.raises(InvalidParamsError) as excinfo:
        coerce_params(Nested, {"target": {"sheet": "S"}})
    assert excinfo.value.errors == ["target.values: required parameter is missing"]


def test_an_optional_field_accepts_null() -> None:
    """``comment: str | None`` may be sent as null."""
    built = coerce_params(Nested, {"target": {"sheet": "S", "values": []}, "comment": None})
    assert built.comment is None


def test_a_command_without_parameters_refuses_any() -> None:
    """Sending parameters to a bare command is a mistake worth reporting."""
    assert coerce_params(None, {}) is None
    assert coerce_params(None, None) is None
    with pytest.raises(InvalidParamsError):
        coerce_params(None, {"sheet": "S"})


def _assorted(**overrides: Any) -> dict[str, Any]:
    """Valid ``Assorted`` parameters with ``overrides`` applied."""
    base: dict[str, Any] = {
        "count": 1,
        "ratio": 1.5,
        "flag": True,
        "where": "/tmp/x",
        "mode": "fast",
        "align": "left",
    }
    base.update(overrides)
    return base


# -- the registry ----------------------------------------------------------------


def test_register_and_look_up_a_command(registry: CommandRegistry) -> None:
    """A registered command is findable by name."""
    spec = registry.register(echo_spec())
    assert registry.get(spec.name) is spec
    assert registry.require(spec.name) is spec
    assert spec.name in registry
    assert len(registry) == 1


def test_requiring_an_unregistered_command_is_a_typed_error(
    registry: CommandRegistry,
) -> None:
    """``unknown_command``, not a KeyError."""
    with pytest.raises(CommandError) as excinfo:
        registry.require("ledger.cell.nope")
    assert excinfo.value.code == ERROR_UNKNOWN_COMMAND
    assert registry.get("ledger.cell.nope") is None


def test_registering_a_different_command_under_one_name_is_refused(
    registry: CommandRegistry,
) -> None:
    """Two commands under one name would make ``execute_command`` ambiguous."""
    registry.register(echo_spec())
    with pytest.raises(ValueError, match="already registered"):
        registry.register(echo_spec(label="别的"))


def test_registering_the_same_command_twice_is_allowed(
    registry: CommandRegistry,
) -> None:
    """A command module imported twice registers the same spec again."""
    spec = echo_spec()
    registry.register(spec)
    registry.register(spec)
    assert len(registry) == 1


def test_two_separately_built_commands_still_clash(registry: CommandRegistry) -> None:
    """Look-alike specs are different commands: their bodies are different objects."""
    registry.register(echo_spec())
    with pytest.raises(ValueError, match="already registered"):
        registry.register(echo_spec())


def test_unregister_removes_a_command(registry: CommandRegistry) -> None:
    """Removing a command reports whether there was one."""
    registry.register(echo_spec())
    assert registry.unregister("ledger.cell.set_values") is True
    assert registry.unregister("ledger.cell.set_values") is False


def test_names_are_sorted_and_filtered_by_kind_and_editor(
    registry: CommandRegistry,
) -> None:
    """``list_commands(kind)`` is how an agent avoids irrelevant tools."""
    registry.register_all(
        [
            echo_spec(name="ledger.cell.set_values"),
            echo_spec(name="ledger.cell.clear"),
            echo_spec(name="quire.format.bold", kind="writer"),
            echo_spec(name="app.save", kind=None),
        ]
    )
    assert registry.names("spreadsheet") == [
        "app.save",
        "ledger.cell.clear",
        "ledger.cell.set_values",
    ]
    assert registry.names("writer") == ["app.save", "quire.format.bold"]
    assert registry.names(namespace="ledger") == [
        "ledger.cell.clear",
        "ledger.cell.set_values",
    ]
    assert len(registry.specs("writer")) == 2


def test_describe_returns_the_schema_and_metadata(registry: CommandRegistry) -> None:
    """``describe_command`` is a command's whole contract."""
    registry.register(echo_spec(summary="把值写入一个区域"))
    described = registry.describe("ledger.cell.set_values")
    assert described["name"] == "ledger.cell.set_values"
    assert described["kind"] == "spreadsheet"
    assert described["read_only"] is False
    assert described["undoable"] is True
    assert described["params_schema"]["required"] == ["sheet", "values"]
    assert described["label"]
    assert described["summary"]


def test_command_spec_derives_its_namespace_and_change_scope() -> None:
    """``ledger.cell.set_values`` belongs to ledger and reports scope ``cell``."""
    spec = echo_spec()
    assert spec.namespace == "ledger"
    assert spec.change_scope == "cell"
    assert echo_spec(name="save", scope="").change_scope == "save"
    assert echo_spec(scope="cells").change_scope == "cells"


def test_a_read_only_command_records_no_undo() -> None:
    """Reading is never an undo step, whatever ``undoable`` says."""
    assert echo_spec(read_only=True, undoable=True).records_undo is False
    assert echo_spec(undoable=False).records_undo is False
    assert echo_spec().records_undo is True


# -- execution ---------------------------------------------------------------


def test_a_command_runs_and_bumps_the_revision(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """The happy path: the command's data comes back with the new revision."""
    registry.register(echo_spec())
    result = bus.execute(
        session.session_id, "ledger.cell.set_values", {"sheet": "Sheet1", "values": ["1"]}
    )
    assert result.ok is True
    assert result.revision == 1
    assert result.data == {"sheet": "Sheet1", "values": ["1"]}
    assert session.revision == 1
    assert session.dirty is True


def test_the_command_receives_the_session_and_typed_params(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A command body never parses JSON itself."""
    seen: list[tuple[DocumentSession, SetValues]] = []
    registry.register(echo_spec(run=lambda s, p: seen.append((s, p))))
    bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert seen[0][0] is session
    assert isinstance(seen[0][1], SetValues)


def test_the_change_event_carries_the_origin_and_command(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """An attached view can show that an agent made the edit."""
    registry.register(echo_spec())
    seen: list[ChangeEvent] = []
    session.add_observer(seen.append)
    bus.execute(
        session.session_id,
        "ledger.cell.set_values",
        {"sheet": "S", "values": []},
        origin=ORIGIN_AGENT,
    )
    assert len(seen) == 1
    assert seen[0].origin == ORIGIN_AGENT
    assert seen[0].scope == "cell"
    assert seen[0].detail["command"] == "ledger.cell.set_values"


def test_a_read_only_command_leaves_the_revision_alone(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Reading a range must not look like an edit to a watching agent."""
    registry.register(echo_spec(name="ledger.read.range", read_only=True, run=lambda s, p: ["A1"]))
    seen: list[ChangeEvent] = []
    session.add_observer(seen.append)
    result = bus.execute(session.session_id, "ledger.read.range", {"sheet": "S", "values": []})
    assert result.ok is True
    assert result.data == ["A1"]
    assert result.revision == 0
    assert session.revision == 0
    assert session.dirty is False
    assert seen == []


def test_a_command_may_return_warnings_with_its_data(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A partially applied edit reports what it could not do without failing."""
    registry.register(
        echo_spec(run=lambda s, p: CommandResult(data={"written": 1}, warnings=["区域被锁定"]))
    )
    result = bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert result.ok is True
    assert result.data == {"written": 1}
    assert result.warnings == ["区域被锁定"]


def test_each_command_becomes_one_undo_step(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Three model edits inside one command undo together."""

    def three_edits(s: DocumentSession, p: SetValues) -> None:
        history = s.history
        assert history is not None
        for _ in range(3):
            history.record("内部", lambda: None, lambda: None)

    registry.register(echo_spec(run=three_edits))
    bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    history = session.history
    assert history is not None
    assert len(history) == 1
    assert history.labels("undo") == [history.stack.text(0)]


def test_a_read_only_command_pushes_no_undo_step(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Reading leaves the history untouched."""
    registry.register(echo_spec(name="ledger.read.range", read_only=True, run=lambda s, p: 1))
    bus.execute(session.session_id, "ledger.read.range", {"sheet": "S", "values": []})
    history = session.history
    assert history is not None
    assert len(history) == 0


def test_a_command_runs_without_any_history(
    bus: CommandBus, sessions: SessionManager, registry: CommandRegistry
) -> None:
    """An editor that has no shared history still accepts commands."""
    registry.register(echo_spec())
    plain = sessions.create(kind="spreadsheet")
    result = bus.execute(plain.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert result.ok is True


def test_before_command_hooks_run_before_the_command_body(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A half-typed cell is in the model before the command reads it."""
    order: list[str] = []
    session.add_before_command_hook(lambda s: order.append("flush"))
    registry.register(echo_spec(run=lambda s, p: order.append("run")))
    bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert order == ["flush", "run"]


# -- typed errors -------------------------------------------------------------


def test_an_unknown_session_is_reported(bus: CommandBus, registry: CommandRegistry) -> None:
    """An agent holding a closed session's id learns so."""
    registry.register(echo_spec())
    result = bus.execute("nope", "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_NO_SESSION


def test_a_closed_session_is_reported(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Closing a document invalidates its id."""
    registry.register(echo_spec())
    session.close()
    result = bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert result.error is not None
    assert result.error.code == ERROR_NO_SESSION


def test_an_unknown_command_is_reported(bus: CommandBus, session: DocumentSession) -> None:
    """``unknown_command`` with the name that was asked for."""
    result = bus.execute(session.session_id, "ledger.cell.nope")
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_UNKNOWN_COMMAND
    assert result.error.detail["name"] == "ledger.cell.nope"
    assert result.error.current_revision == 0


def test_invalid_params_are_reported_with_every_problem(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """The agent gets the list, not just the first failure."""
    registry.register(echo_spec())
    result = bus.execute(session.session_id, "ledger.cell.set_values", {"values": 3})
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_INVALID_PARAMS
    assert len(result.error.detail["errors"]) == 2


def test_a_stale_revision_is_rejected_with_the_current_one(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """An agent that read at revision 1 and edits at 2 is told, not obeyed."""
    registry.register(echo_spec())
    params = {"sheet": "S", "values": []}
    bus.execute(session.session_id, "ledger.cell.set_values", params)
    result = bus.execute(session.session_id, "ledger.cell.set_values", params, expected_revision=0)
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_STALE_REVISION
    assert result.error.current_revision == 1
    assert result.error.detail["expected_revision"] == 0
    assert session.revision == 1


def test_a_matching_expected_revision_is_accepted(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """The check only rejects a mismatch."""
    registry.register(echo_spec())
    result = bus.execute(
        session.session_id,
        "ledger.cell.set_values",
        {"sheet": "S", "values": []},
        expected_revision=0,
    )
    assert result.ok is True


def test_a_protected_document_refuses_the_edit(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A locked sheet is ``protected``, not ``failed``."""

    def refuse(s: DocumentSession, p: SetValues) -> None:
        raise ProtectedError("工作表受保护", detail={"sheet": p.sheet})

    registry.register(echo_spec(run=refuse))
    result = bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_PROTECTED
    assert result.error.detail["sheet"] == "S"
    assert session.revision == 0


def test_an_unexpected_exception_becomes_failed_and_is_logged(
    bus: CommandBus,
    registry: CommandRegistry,
    session: DocumentSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A bug in a command is logged with its traceback and reported as ``failed``."""

    def boom(s: DocumentSession, p: SetValues) -> None:
        raise ZeroDivisionError("division by zero")

    registry.register(echo_spec(run=boom))
    with caplog.at_level(logging.ERROR):
        result = bus.execute(
            session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []}
        )
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_FAILED
    assert result.error.detail["exception"] == "ZeroDivisionError"
    assert "Command ledger.cell.set_values failed" in caplog.text
    assert "ZeroDivisionError" in caplog.text
    assert session.revision == 0


def test_a_failed_command_does_not_bump_the_revision_or_dirty_the_document(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A rejected edit leaves the document exactly as it was."""
    registry.register(echo_spec(run=lambda s, p: 1 / 0))
    bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert session.revision == 0
    assert session.dirty is False


def test_a_command_for_another_document_kind_is_refused(
    bus: CommandBus, registry: CommandRegistry, sessions: SessionManager
) -> None:
    """A Quire command sent to a workbook is a mistake, caught before it runs."""
    registry.register(echo_spec(name="quire.format.bold", kind="writer", params_model=None))
    workbook = sessions.create(kind="spreadsheet")
    result = bus.execute(workbook.session_id, "quire.format.bold")
    assert result.ok is False
    assert result.error is not None
    assert result.error.detail["expected_kind"] == "writer"
    assert result.error.detail["session_kind"] == "spreadsheet"


def test_a_command_without_a_kind_runs_on_any_document(
    bus: CommandBus, registry: CommandRegistry, sessions: SessionManager
) -> None:
    """``app.save`` is not spreadsheet-specific."""
    registry.register(echo_spec(name="app.save", kind=None, params_model=None))
    for kind in ("writer", "spreadsheet", "presentation"):
        doc = sessions.create(kind=kind)
        assert bus.execute(doc.session_id, "app.save").ok is True


def test_an_unknown_origin_is_refused(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Origins are a closed set, so the UI can trust what it displays."""
    registry.register(echo_spec())
    result = bus.execute(
        session.session_id,
        "ledger.cell.set_values",
        {"sheet": "S", "values": []},
        origin="hacker",
    )
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == ERROR_INVALID_PARAMS


def test_errors_and_results_serialize_for_an_mcp_response(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """MCP sends plain JSON objects, not Python exceptions."""
    registry.register(echo_spec())
    ok = bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": ["1"]})
    assert ok.as_dict() == {"ok": True, "revision": 1, "data": {"sheet": "S", "values": ["1"]}}

    bad = bus.execute(session.session_id, "ledger.cell.nope")
    payload = bad.as_dict()
    assert payload["ok"] is False
    assert payload["error"]["code"] == ERROR_UNKNOWN_COMMAND
    assert payload["error"]["detail"] == {"name": "ledger.cell.nope"}

    warned = CommandResult(revision=2, data=None, warnings=["提示"])
    assert warned.as_dict()["warnings"] == ["提示"]


# -- undo and redo through the bus ---------------------------------------------


def test_undo_and_redo_move_the_session_history(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """An agent can take back its own edit."""
    applied: list[str] = ["before"]

    def edit(s: DocumentSession, p: SetValues) -> None:
        history = s.history
        assert history is not None
        applied.append("after")
        history.record("写入", lambda: applied.remove("after"), lambda: applied.append("after"))

    registry.register(echo_spec(run=edit))
    bus.execute(session.session_id, "ledger.cell.set_values", {"sheet": "S", "values": []})
    assert applied == ["before", "after"]

    undone = bus.undo(session.session_id)
    assert undone.ok is True
    assert undone.data == {"steps": 1}
    assert applied == ["before"]

    redone = bus.redo(session.session_id)
    assert redone.ok is True
    assert applied == ["before", "after"]


def test_undo_reports_how_many_steps_it_could_take(
    bus: CommandBus, session: DocumentSession
) -> None:
    """Asking for five steps with two available undoes two."""
    history = session.history
    assert history is not None
    for _ in range(2):
        history.record("编辑", lambda: None, lambda: None)
    result = bus.undo(session.session_id, steps=5)
    assert result.data == {"steps": 2}


def test_undo_emits_a_change_event(bus: CommandBus, session: DocumentSession) -> None:
    """An attached window repaints after an agent's undo."""
    history = session.history
    assert history is not None
    history.record("编辑", lambda: None, lambda: None)
    seen: list[ChangeEvent] = []
    session.add_observer(seen.append)
    bus.undo(session.session_id)
    assert seen[-1].scope == "history"
    assert seen[-1].detail == {"action": "undo", "steps": 1}


def test_undo_on_a_session_that_has_never_edited_reports_no_steps(
    bus: CommandBus, sessions: SessionManager
) -> None:
    """The session owns its history, so undo answers "nothing to undo", not an error."""
    plain = sessions.create(kind="spreadsheet")
    assert plain.has_history is False
    result = bus.undo(plain.session_id)
    assert result.ok is True
    assert result.data == {"steps": 0}


def test_undo_on_an_unknown_session_is_reported(bus: CommandBus) -> None:
    """Same typed error as ``execute``."""
    result = bus.undo("nope")
    assert result.error is not None
    assert result.error.code == ERROR_NO_SESSION


def test_undo_flushes_pending_editor_state(bus: CommandBus, session: DocumentSession) -> None:
    """A half-typed cell is committed before the history moves under it."""
    order: list[str] = []
    session.add_before_command_hook(lambda s: order.append("flush"))
    history = session.history
    assert history is not None
    history.record("编辑", lambda: order.append("undo"), lambda: None)
    bus.undo(session.session_id)
    assert order == ["flush", "undo"]


# -- single writer and GUI-thread marshalling ------------------------------------


def test_concurrent_commands_do_not_interleave(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """The per-session lock means one writer at a time."""
    inside = 0
    overlaps = 0
    guard = threading.Lock()

    def slow(s: DocumentSession, p: Any) -> None:
        nonlocal inside, overlaps
        with guard:
            inside += 1
            if inside > 1:
                overlaps += 1
        threading.Event().wait(0.01)
        with guard:
            inside -= 1

    registry.register(echo_spec(params_model=None, run=slow))
    threads = [
        threading.Thread(target=lambda: bus.execute(session.session_id, "ledger.cell.set_values"))
        for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert overlaps == 0
    assert session.revision == 6


def test_a_headless_session_runs_on_the_calling_thread(
    bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """With no window there is nothing to marshal onto, so no hop happens."""
    ran_on: list[QThread] = []
    registry.register(
        echo_spec(params_model=None, run=lambda s, p: ran_on.append(QThread.currentThread()))
    )
    worker_thread: list[QThread] = []

    def work() -> None:
        worker_thread.append(QThread.currentThread())
        bus.execute(session.session_id, "ledger.cell.set_values", origin=ORIGIN_AGENT)

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert ran_on[0] is worker_thread[0]


def test_an_attached_window_makes_a_command_run_on_the_gui_thread(
    qapp: Any, bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """An agent thread must never touch the document model directly."""
    session.attach_window(object())
    ran_on: list[QThread] = []
    registry.register(
        echo_spec(params_model=None, run=lambda s, p: ran_on.append(QThread.currentThread()))
    )

    app = QCoreApplication.instance()
    assert app is not None
    gui_thread = app.thread()
    done = threading.Event()
    results: list[CommandResult] = []

    def work() -> None:
        results.append(
            bus.execute(session.session_id, "ledger.cell.set_values", origin=ORIGIN_AGENT)
        )
        done.set()

    thread = threading.Thread(target=work)
    thread.start()
    # The worker blocks until the GUI thread drains its queued call.
    while not done.wait(0.01):
        app.processEvents()
    thread.join()

    assert results[0].ok is True
    assert ran_on == [gui_thread]
    assert session.revision == 1


def test_an_exception_on_the_gui_thread_comes_back_to_the_caller(
    qapp: Any, bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """A marshalled command that raises still reports ``failed``, not a hang."""
    session.attach_window(object())
    registry.register(echo_spec(params_model=None, run=lambda s, p: 1 / 0))

    app = QCoreApplication.instance()
    assert app is not None
    done = threading.Event()
    results: list[CommandResult] = []

    def work() -> None:
        results.append(bus.execute(session.session_id, "ledger.cell.set_values"))
        done.set()

    thread = threading.Thread(target=work)
    thread.start()
    while not done.wait(0.01):
        app.processEvents()
    thread.join()

    assert results[0].ok is False
    assert results[0].error is not None
    assert results[0].error.code == ERROR_FAILED


def test_a_command_from_the_gui_thread_is_not_marshalled(
    qapp: Any, bus: CommandBus, registry: CommandRegistry, session: DocumentSession
) -> None:
    """Marshalling from the GUI thread to itself would deadlock, so it must not happen."""
    session.attach_window(object())
    ran_on: list[QThread] = []
    registry.register(
        echo_spec(params_model=None, run=lambda s, p: ran_on.append(QThread.currentThread()))
    )
    result = bus.execute(session.session_id, "ledger.cell.set_values", origin=ORIGIN_UI)
    assert result.ok is True
    assert ran_on == [QThread.currentThread()]


# -- the process-wide bus -------------------------------------------------------


def test_get_command_bus_and_registry_are_singletons() -> None:
    """The UI bridge and MCP share one registry, or they would see different commands."""
    try:
        assert get_command_bus() is get_command_bus()
        assert get_command_registry() is get_command_registry()
        assert get_command_bus().registry is get_command_registry()
    finally:
        reset_command_bus()


def test_reset_command_bus_starts_from_an_empty_registry() -> None:
    """Tests register their own commands without leaking into the next test."""
    get_command_registry().register(echo_spec(name="test.echo.leak"))
    bus = reset_command_bus()
    try:
        assert len(bus.registry) == 0
        assert get_command_bus() is bus
    finally:
        reset_command_bus()


def test_the_bus_falls_back_to_the_process_session_registry() -> None:
    """A bus built without an explicit SessionManager uses the shared one."""
    from atboffice.control.session import get_session_manager, reset_session_manager

    try:
        assert CommandBus(CommandRegistry()).sessions is get_session_manager()
    finally:
        reset_session_manager()


# -- layer boundary ---------------------------------------------------------


def test_the_command_bus_uses_qtcore_only() -> None:
    """``QtCore`` for marshalling is allowed; widgets are not."""
    from tests.architecture.layer_rules import LayerRule, check_rule

    rule = LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=("PySide6.QtWidgets", "PySide6.QtGui", "atboffice.ui"),
        # The offscreen bootstrap creates the QGuiApplication itself.
        exempt_modules=("atboffice.control.runtime",),
    )
    violations = check_rule(rule)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_marshalling_from_the_gui_thread_runs_directly(qapp: Any) -> None:
    """A blocking queued call to one's own thread deadlocks, so it must not be made."""
    bus = CommandBus(CommandRegistry(), SessionManager())
    assert bus._marshal(lambda: "ran") == "ran"
    # Nothing had to be queued, so no runner was even created.
    assert bus._runner is None


def test_the_marshalling_helper_lives_on_the_gui_thread(
    qapp: Any, sessions: SessionManager, registry: CommandRegistry
) -> None:
    """The runner is moved to the application's thread, which owns the model."""
    from atboffice.control.commands import _GuiThreadRunner

    bus = CommandBus(registry, sessions)
    session = sessions.create(kind="spreadsheet")
    session.attach_window(object())
    registry.register(echo_spec(params_model=None, run=lambda s, p: None))

    app = QCoreApplication.instance()
    assert app is not None
    done = threading.Event()
    thread = threading.Thread(
        target=lambda: (
            bus.execute(session.session_id, "ledger.cell.set_values"),
            done.set(),
        )
    )
    thread.start()
    while not done.wait(0.01):
        app.processEvents()
    thread.join()

    assert isinstance(bus._runner, _GuiThreadRunner)
    assert isinstance(bus._runner, QObject)
    assert bus._runner.thread() is app.thread()
