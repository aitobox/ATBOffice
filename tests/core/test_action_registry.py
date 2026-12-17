# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for ActionRegistry command bus and ActionSpec."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu, QToolBar, QWidget

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.core.i18n import get_i18n_manager


def test_action_spec_defaults():
    spec = ActionSpec(id="file_save", label="&Save")
    assert spec.id == "file_save"
    assert spec.label == "&Save"
    assert spec.icon is None
    assert spec.tip == ""
    assert spec.shortcut is None
    assert spec.checkable is False
    assert spec.checked is False
    assert spec.enabled is True
    assert spec.is_split is False
    assert spec.is_drop is False
    assert spec.handler is None


def test_action_registry_register_and_get(qtbot):
    mgr = get_i18n_manager()
    prev = mgr.current_locale
    try:
        mgr.set_locale("en")
        reg = ActionRegistry()
        spec = ActionSpec(
            id="spelling",
            label="&Spelling...",
            tip="Check document spelling",
            shortcut="F7",
            checkable=True,
            checked=True,
            enabled=True,
        )
        act = reg.register_action(spec)
        assert isinstance(act, QAction)
        assert act.text() == "&Spelling..."
        assert act.toolTip() == "Check document spelling"
        assert act.statusTip() == "Check document spelling"
        assert act.isCheckable() is True
        assert act.isChecked() is True
        assert act.isEnabled() is True
        assert act.shortcut() == QKeySequence("F7")

        # Retrieval
        assert reg.get_action("spelling") is act
        assert reg.has_action("spelling") is True
        assert reg.get_action("non_existent") is None
        assert reg.has_action("non_existent") is False
    finally:
        mgr.set_locale(prev)


def test_action_registry_translates_on_registration(qtbot):
    mgr = get_i18n_manager()
    prev = mgr.current_locale
    try:
        mgr.set_locale("zh-CN")
        reg = ActionRegistry()
        spec = ActionSpec(id="border_bottom", label="Bottom Border", tip="Apply bottom border")
        act = reg.register_action(spec)
        assert act.text() == "下框线"
        assert spec.label == "Bottom Border"
    finally:
        mgr.set_locale(prev)


def test_action_registry_idempotent_registration(qtbot):
    mgr = get_i18n_manager()
    prev = mgr.current_locale
    try:
        mgr.set_locale("en")
        reg = ActionRegistry()
        spec1 = ActionSpec(id="zoom", label="Zoom &In", tip="Zoom In")
        act1 = reg.register_action(spec1)

        # Re-register with updated label and tip
        spec2 = ActionSpec(id="zoom", label="Zoom &Out", tip="Zoom Out")
        act2 = reg.register_action(spec2)

        assert act1 is act2
        assert act1.text() == "Zoom &Out"
        assert act1.toolTip() == "Zoom Out"
    finally:
        mgr.set_locale(prev)


def test_action_registry_state_sync_between_menu_and_toolbar(qtbot):
    win = QMainWindow()
    qtbot.addWidget(win)

    reg = ActionRegistry(parent=win)
    spec = ActionSpec(id="bold", label="&Bold", checkable=True, enabled=True)
    act = reg.register_action(spec)

    menu = QMenu("Format", win)
    menu.addAction(act)

    toolbar = QToolBar("Formatting", win)
    toolbar.addAction(act)

    # Initially enabled and unchecked
    assert act.isEnabled() is True
    assert act.isChecked() is False

    # Toggle through registry
    reg.set_enabled("bold", False)
    assert act.isEnabled() is False

    reg.set_checked("bold", True)
    assert act.isChecked() is True

    reg.set_enabled("bold", True)
    assert act.isEnabled() is True


def test_action_registry_custom_handler(qtbot):
    reg = ActionRegistry()
    invoked = []

    def on_click():
        invoked.append(True)

    spec = ActionSpec(id="custom_cmd", label="Run Custom", handler=on_click)
    act = reg.register_action(spec)

    act.trigger()
    assert len(invoked) == 1

    # Using trigger_action helper
    success = reg.trigger_action("custom_cmd")
    assert success is True
    assert len(invoked) == 2

    # Triggering unknown action
    assert reg.trigger_action("unknown") is False


def test_action_registry_fallback_to_statusbar(qtbot):
    win = QMainWindow()
    qtbot.addWidget(win)
    status_bar = win.statusBar()

    reg = ActionRegistry(parent=win)
    spec = ActionSpec(id="unwired", label="Unwired Action")
    act = reg.register_action(spec)

    act.trigger()
    msg = status_bar.currentMessage()
    assert "联调" in msg or "development" in msg.lower()


def test_action_registry_fallback_without_statusbar(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)

    reg = ActionRegistry(parent=widget)
    spec = ActionSpec(id="no_sb_action", label="No Status Bar Action")
    act = reg.register_action(spec)

    # Should safely handle missing statusBar without exception
    act.trigger()


def test_action_registry_batch_register(qtbot):
    reg = ActionRegistry()
    specs = [
        ActionSpec(id="act1", label="Action 1"),
        ActionSpec(id="act2", label="Action 2"),
    ]
    actions = reg.register_specs(specs)
    assert len(actions) == 2
    assert reg.has_action("act1") is True
    assert reg.has_action("act2") is True


def test_action_registry_set_handler(qtbot):
    reg = ActionRegistry()
    spec = ActionSpec(id="dynamic", label="Dynamic Action")
    act = reg.register_action(spec)

    called = []
    reg.set_handler("dynamic", lambda: called.append(42))
    act.trigger()
    assert called == [42]


def test_action_registry_retranslate_ui(qtbot):
    reg = ActionRegistry()
    spec = ActionSpec(id="save", label="&Save", tip="Save file")
    act = reg.register_action(spec)

    translations = {
        "&Save": "保存(&S)",
        "Save file": "保存当前文件",
    }

    def custom_tr(text: str) -> str:
        return translations.get(text, text)

    reg.retranslate_ui(tr_func=custom_tr)
    assert act.text() == "保存(&S)"
    assert act.toolTip() == "保存当前文件"


# -- Issue #680: ActionSpec bound to a Control command -------------------------


@pytest.fixture
def command_world(monkeypatch):
    """A fresh command bus, session manager and one registered command."""
    from dataclasses import dataclass

    from atboffice.control.commands import (
        CommandSpec,
        ProtectedError,
        get_command_registry,
        reset_command_bus,
    )
    from atboffice.control.session import reset_session_manager

    @dataclass
    class TextParams:
        text: str = ""

    calls: list[tuple[str, str]] = []

    def _append(session, params: TextParams):
        if params.text == "boom":
            raise ProtectedError("工作表受保护")
        calls.append((session.session_id, params.text))
        session.model.append(params.text)
        return {"written": params.text}

    bus = reset_command_bus()
    sessions = reset_session_manager()
    get_command_registry().register(
        CommandSpec(
            name="test.text.append",
            label="追加文本",
            run=_append,
            params_model=TextParams,
            kind="writer",
            scope="text",
        )
    )
    session = sessions.create(kind="writer", model=[])
    try:
        yield SimpleNamespace(bus=bus, sessions=sessions, session=session, calls=calls)
    finally:
        reset_command_bus()
        reset_session_manager()


def test_action_spec_carries_no_command_by_default():
    """A legacy spec keeps behaving exactly as it did."""
    spec = ActionSpec(id="file_save", label="&Save")
    assert spec.command is None
    assert spec.params is None


def test_command_bound_action_runs_through_the_bus(qtbot, command_world):
    """Triggering the QAction executes the Control command with origin "ui"."""
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    action = reg.register_action(
        ActionSpec(
            id="text.append",
            label="追加文本",
            command="test.text.append",
            params=lambda: {"text": "hello"},
        )
    )

    action.trigger()

    assert command_world.calls == [(command_world.session.session_id, "hello")]
    assert command_world.session.model == ["hello"]
    assert command_world.session.revision == 1
    assert len(command_world.session.history) == 1
    assert command_world.session.history.origins() == ["ui"]


def test_command_bound_action_defaults_to_empty_params(qtbot, command_world):
    """A command with all-default parameters needs no params callable."""
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    action = reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.append")
    )

    action.trigger()

    assert command_world.calls == [(command_world.session.session_id, "")]


def test_command_bound_action_counts_as_handled(qtbot, command_world):
    """hide_unhandled_actions keeps a migrated command visible."""
    reg = ActionRegistry()
    reg.register_action(ActionSpec(id="text.append", label="追加文本", command="test.text.append"))
    reg.register_action(ActionSpec(id="text.nothing", label="未联调"))

    assert reg.has_command("text.append") is True
    assert reg.has_command("text.nothing") is False
    hidden = reg.hide_unhandled_actions()
    assert "text.nothing" in hidden
    assert "text.append" not in hidden
    assert reg.get_action("text.append").isVisible() is True


def test_a_handler_still_wins_over_a_command(qtbot, command_world):
    """Migration is per-action: an explicit handler keeps its old behaviour."""
    seen: list[str] = []
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    action = reg.register_action(
        ActionSpec(
            id="text.append",
            label="追加文本",
            command="test.text.append",
            handler=lambda: seen.append("legacy"),
        )
    )

    action.trigger()

    assert seen == ["legacy"]
    assert command_world.calls == []


def test_an_alias_dispatches_the_canonical_command(qtbot, command_world):
    """An action registered under an alias runs the canonical spec's command."""
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    alias_action = reg.register_action(ActionSpec(id="text.append.old", label="追加文本"))
    reg.register_action(ActionSpec(id="text.append", label="追加文本", command="test.text.append"))
    reg.register_alias("text.append.old", "text.append")

    alias_action.trigger()

    assert command_world.calls == [(command_world.session.session_id, "")]


def test_a_failing_command_warns_instead_of_doing_nothing(qtbot, command_world, monkeypatch):
    """A typed CommandError reaches the person, and is logged."""
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "atboffice.core.action_registry.QMessageBox.warning",
        lambda parent, title, text, *a, **k: warnings.append((title, text)),
    )
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    action = reg.register_action(
        ActionSpec(
            id="text.append",
            label="追加文本",
            command="test.text.append",
            params=lambda: {"text": "boom"},
        )
    )

    action.trigger()

    assert len(warnings) == 1
    assert "工作表受保护" in warnings[0][1]
    assert command_world.session.revision == 0


def test_an_unknown_command_warns(qtbot, command_world, monkeypatch):
    """A typo in the command name is reported, not swallowed."""
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "atboffice.core.action_registry.QMessageBox.warning",
        lambda parent, title, text, *a, **k: warnings.append((title, text)),
    )
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.missing")
    ).trigger()

    assert len(warnings) == 1


def test_a_command_action_without_a_session_warns(qtbot, command_world, monkeypatch):
    """With no document open the action says so rather than failing silently."""
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "atboffice.core.action_registry.QMessageBox.warning",
        lambda parent, title, text, *a, **k: warnings.append((title, text)),
    )
    reg = ActionRegistry()
    reg.set_session_provider(lambda: None)
    reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.append")
    ).trigger()

    assert len(warnings) == 1
    assert command_world.calls == []


def test_a_failing_params_callable_is_reported(qtbot, command_world, monkeypatch):
    """Reading the selection can fail; that must not escape into Qt."""
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "atboffice.core.action_registry.QMessageBox.warning",
        lambda parent, title, text, *a, **k: warnings.append((title, text)),
    )

    def _explode() -> dict[str, object]:
        raise RuntimeError("no selection")

    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.append", params=_explode)
    ).trigger()

    assert len(warnings) == 1
    assert command_world.calls == []


def test_the_session_falls_back_to_the_parent_window(qtbot, command_world):
    """A window only needs a session_id attribute for its actions to work."""
    window = QMainWindow()
    qtbot.addWidget(window)
    window.session_id = command_world.session.session_id
    reg = ActionRegistry(window)

    reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.append")
    ).trigger()

    assert command_world.calls == [(command_world.session.session_id, "")]


def test_triggering_emits_action_triggered_for_a_command(qtbot, command_world):
    """Observers of action_triggered see command-bound actions too."""
    reg = ActionRegistry()
    reg.set_session_provider(lambda: command_world.session.session_id)
    seen: list[str] = []
    reg.action_triggered.connect(seen.append)

    reg.register_action(
        ActionSpec(id="text.append", label="追加文本", command="test.text.append")
    ).trigger()

    assert seen == ["text.append"]
