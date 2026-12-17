# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Data-driven ActionRegistry and ActionSpec command bus."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import QMenu, QMessageBox, QWidget

from atboffice.core.i18n import safe_tr

logger = logging.getLogger(__name__)

#: Dynamic property marking actions hidden by ``hide_unhandled_actions``.
_HIDDEN_UNHANDLED = "atbHiddenUnhandled"


@dataclass
class ActionSpec:
    """Declarative specification for an application command/action."""

    id: str
    label: str
    icon: QIcon | str | None = None
    tip: str = ""
    shortcut: str | QKeySequence | QKeySequence.StandardKey | None = None
    checkable: bool = False
    checked: bool = False
    enabled: bool = True
    is_split: bool = False
    is_drop: bool = False
    handler: Callable[[], Any] | None = None
    disabled_reason: str = ""
    #: Control-layer command this action runs, e.g. ``"ledger.cell.set_values"``.
    #: A spec with a command needs no ``handler``: triggering it goes through
    #: the CommandBus with ``origin="ui"``, so the UI and an agent share one
    #: implementation and one undo step.
    command: str | None = None
    #: Builds the command's parameters when the action is triggered, reading
    #: the live caret or selection. Called with no arguments.
    params: Callable[[], dict[str, Any]] | None = None


class ActionRegistry(QObject):
    """Centralized command bus and action registry.

    Provides a single source of truth for QAction instances across
    MacMenuBar, OfficeToolBar, context menus, and shortcuts.
    """

    action_triggered = Signal(str)
    action_state_changed = Signal(str, bool, bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._actions: dict[str, QAction] = {}
        self._specs: dict[str, ActionSpec] = {}
        self._handlers: dict[str, Callable[[], Any]] = {}
        self._aliases: dict[str, str] = {}
        self._whitelist_actions: dict[str, dict[str, str]] = {}
        self._session_provider: Callable[[], str | None] | None = None

    def register_whitelist_action(
        self,
        action_id: str,
        kind: str = "abstract",
        reason: str = "",
    ) -> None:
        """Register white-listed action (e.g. abstract interface, setMenu, or defaultAction)."""
        self._whitelist_actions[action_id] = {"kind": kind, "reason": reason}

    def is_whitelisted_action(self, action_id: str) -> bool:
        """Check whether action is whitelisted as abstract/setMenu/defaultAction."""
        return action_id in self._whitelist_actions

    def get_whitelist_info(self, action_id: str) -> dict[str, str] | None:
        """Retrieve whitelist metadata for the action."""
        return self._whitelist_actions.get(action_id)

    def resolve_id(self, action_id: str) -> str:
        """Return the canonical action ID for ``action_id`` (aliases resolve to their target)."""
        return self._aliases.get(action_id, action_id)

    def register_alias(self, alias: str, canonical: str) -> None:
        """Make ``alias`` an alternative ID for the canonical action ``canonical``.

        Every lookup, state update and ``set_handler`` call made with the alias then
        operates on the canonical QAction and ActionSpec, so handlers bound by alias are
        never silently dropped. A handler stored under the alias before it was registered
        is migrated to the canonical action when the canonical one has none yet.
        """
        canonical = self.resolve_id(canonical)
        if not alias or alias == canonical:
            return
        self._aliases[alias] = canonical

        pending = self._handlers.pop(alias, None)
        if pending is not None and canonical not in self._handlers:
            self._handlers[canonical] = pending
            spec = self._specs.get(canonical)
            if spec is not None:
                spec.handler = pending

    def register_action(
        self,
        spec: ActionSpec,
        parent: QWidget | None = None,
    ) -> QAction:
        """Register an action spec and return a shared QAction instance."""
        canonical = self.resolve_id(spec.id)
        if spec.handler is None:
            if canonical in self._handlers:
                spec.handler = self._handlers[canonical]
            elif canonical in self._specs and self._specs[canonical].handler is not None:
                spec.handler = self._specs[canonical].handler

        if canonical in self._actions:
            action = self._actions[canonical]
            self._specs[canonical] = spec
            self._apply_spec_to_action(action, spec)
            return action

        action_parent = parent or (self.parent() if isinstance(self.parent(), QWidget) else None)
        action = QAction(action_parent or self)
        self._apply_spec_to_action(action, spec)

        action.triggered.connect(lambda checked=False, aid=spec.id: self._on_action_triggered(aid))
        action.toggled.connect(
            lambda chk, aid=spec.id: self.action_state_changed.emit(aid, action.isEnabled(), chk)
        )

        self._actions[spec.id] = action
        self._specs[spec.id] = spec
        return action

    def _apply_spec_to_action(self, action: QAction, spec: ActionSpec) -> None:
        """Apply properties from ActionSpec onto a QAction, translating visible text."""
        action.setText(safe_tr(spec.label))

        if spec.icon is not None:
            if isinstance(spec.icon, QIcon):
                action.setIcon(spec.icon)
            elif isinstance(spec.icon, str):
                action.setIcon(QIcon.fromTheme(spec.icon))

        if spec.tip:
            translated_tip = safe_tr(spec.tip)
            action.setToolTip(translated_tip)
            action.setStatusTip(translated_tip)

        if spec.shortcut is not None:
            if isinstance(spec.shortcut, QKeySequence):
                action.setShortcut(spec.shortcut)
            else:
                action.setShortcut(QKeySequence(spec.shortcut))

        action.setCheckable(spec.checkable)
        action.setChecked(spec.checked)
        action.setEnabled(spec.enabled)

    def register_specs(
        self,
        specs: list[ActionSpec],
        parent: QWidget | None = None,
    ) -> list[QAction]:
        """Batch register multiple action specifications."""
        return [self.register_action(spec, parent) for spec in specs]

    def get_action(self, action_id: str) -> QAction | None:
        """Retrieve the QAction associated with the given ID, if registered."""
        return self._actions.get(self.resolve_id(action_id))

    def get_spec(self, action_id: str) -> ActionSpec | None:
        """Retrieve the ActionSpec associated with the given ID, if registered."""
        return self._specs.get(self.resolve_id(action_id))

    def has_action(self, action_id: str) -> bool:
        """Check whether an action with the given ID is registered."""
        return self.resolve_id(action_id) in self._actions

    def is_enabled(self, action_id: str) -> bool:
        """Return whether the specified action is registered and enabled."""
        action = self.get_action(action_id)
        return action.isEnabled() if action is not None else False

    def is_checked(self, action_id: str) -> bool:
        """Return whether the specified action is registered and checked."""
        action = self.get_action(action_id)
        return action.isChecked() if action is not None else False

    def set_enabled(self, action_id: str, enabled: bool) -> None:
        """Update the enabled state of an action across all UI bindings."""
        action_id = self.resolve_id(action_id)
        action = self._actions.get(action_id)
        if action is not None:
            action.setEnabled(enabled)
            spec = self._specs.get(action_id)
            if spec is not None:
                spec.enabled = enabled
            self.action_state_changed.emit(action_id, enabled, action.isChecked())

    def set_checked(self, action_id: str, checked: bool) -> None:
        """Update the checked state of an action across all UI bindings."""
        action_id = self.resolve_id(action_id)
        action = self._actions.get(action_id)
        if action is not None:
            action.setChecked(checked)
            spec = self._specs.get(action_id)
            if spec is not None:
                spec.checked = checked
            self.action_state_changed.emit(action_id, action.isEnabled(), checked)

    def set_handler(self, action_id: str, handler: Callable[[], Any]) -> None:
        """Dynamically attach or replace the callback handler for an action.

        The handler replaces (never stacks onto) any previous one, and aliases bind the
        canonical action.
        """
        action_id = self.resolve_id(action_id)
        self._handlers[action_id] = handler
        spec = self._specs.get(action_id)
        if spec is not None:
            spec.handler = handler
        action = self._actions.get(action_id)
        if action is not None and action.property(_HIDDEN_UNHANDLED):
            action.setProperty(_HIDDEN_UNHANDLED, False)
            action.setVisible(True)
            self._sync_menu_visibility()

    def has_command(self, action_id: str) -> bool:
        """Whether triggering ``action_id`` does something.

        True for a registered handler, a bound Control command, a drop/split container,
        a whitelisted abstract action, or a QAction owning a popup QMenu. Does not count
        passive QToolBar/QMenu host slot bindings as command handlers.
        """
        canonical = self.resolve_id(action_id)
        if canonical in self._handlers:
            return True
        for aid in {action_id, canonical}:
            spec = self._specs.get(aid)
            if spec is not None and (
                spec.handler is not None
                or spec.command is not None
                or spec.is_drop
                or spec.is_split
            ):
                return True
        if canonical in self._whitelist_actions or action_id in self._whitelist_actions:
            return True
        action = self._actions.get(action_id) or self._actions.get(canonical)
        if action is None:
            return False
        return action.menu() is not None

    def hide_unhandled_actions(self) -> list[str]:
        """Hide every command this window does not implement; returns their IDs.

        Menus and toolbars show only what works, instead of items that answer
        "not available yet". ``set_handler`` shows an action again.
        """
        hidden: list[str] = []
        for action_id, action in self._actions.items():
            if self.has_command(action_id) or not action.isVisible():
                continue
            action.setVisible(False)
            action.setProperty(_HIDDEN_UNHANDLED, True)
            hidden.append(action_id)
        self._sync_menu_visibility()
        return hidden

    def _sync_menu_visibility(self) -> None:
        """Hide submenus left with nothing to show; show them again when they refill."""
        win = self.parent()
        if not isinstance(win, QWidget):
            return

        def has_items(menu: QMenu) -> bool:
            for act in menu.actions():
                if act.isSeparator():
                    continue
                sub = act.menu()
                if isinstance(sub, QMenu):
                    shown = act.isVisible() or bool(act.property(_HIDDEN_UNHANDLED))
                    # A submenu with no actions yet is filled when it opens.
                    if shown and (not sub.actions() or has_items(sub)):
                        return True
                elif act.isVisible():
                    return True
            return False

        for menu in win.findChildren(QMenu):
            owner = menu.menuAction()
            if owner.property(_HIDDEN_UNHANDLED):
                if has_items(menu):
                    owner.setProperty(_HIDDEN_UNHANDLED, False)
                    owner.setVisible(True)
            elif owner.isVisible() and menu.actions() and not has_items(menu):
                owner.setVisible(False)
                owner.setProperty(_HIDDEN_UNHANDLED, True)

    def trigger_action(self, action_id: str) -> bool:
        """Programmatically trigger an action if registered and enabled."""
        action_id = self.resolve_id(action_id)
        action = self._actions.get(action_id)
        if action is not None:
            if not action.isEnabled():
                return False
            action.trigger()
            return True
        if action_id in self._handlers:
            self._handlers[action_id]()
            return True
        return False

    def _on_action_triggered(self, action_id: str) -> None:
        """Internal dispatch for triggered actions, with safe fallback toast."""
        spec = self._specs.get(action_id)
        if spec is None:
            return

        handler = spec.handler
        if handler is None:
            # A QAction created under an ID that later became an alias still has its own
            # spec; run the canonical command instead of the "not wired" toast.
            canonical = self._specs.get(self.resolve_id(action_id))
            if canonical is not None and canonical is not spec:
                handler = canonical.handler
        command_spec = spec if spec.command is not None else None
        if command_spec is None:
            canonical = self._specs.get(self.resolve_id(action_id))
            if canonical is not None and canonical.command is not None:
                command_spec = canonical

        if handler is not None:
            try:
                handler()
            except Exception as exc:
                logger.exception("Error executing handler for action %s", action_id)
                self._report_failure(spec, exc)
        elif command_spec is not None:
            self._dispatch_command(action_id, command_spec)
        else:
            self._show_fallback_toast(action_id)

        self.action_triggered.emit(action_id)

    def set_session_provider(self, provider: Callable[[], str | None] | None) -> None:
        """Say which document session command-bound actions act on.

        A window sets this once; without it the registry falls back to its
        parent's ``session_id`` attribute.
        """
        self._session_provider = provider

    def current_session_id(self) -> str | None:
        """The session command-bound actions run against, or ``None``."""
        if self._session_provider is not None:
            return self._session_provider()
        return getattr(self.parent(), "session_id", None)

    def _dispatch_command(self, action_id: str, spec: ActionSpec) -> None:
        """Run a command-bound action through the Control layer."""
        from atboffice.control.commands import get_command_bus

        name = spec.command
        if name is None:  # pragma: no cover - guarded by the caller
            return
        session_id = self.current_session_id()
        if not session_id:
            logger.error(
                "Action %s is bound to command %s but no document session is active",
                action_id,
                name,
            )
            self._report_command_failure(spec, safe_tr("没有打开的文档"))
            return

        try:
            params = spec.params() if spec.params is not None else {}
        except Exception as exc:
            logger.exception("Could not build parameters for action %s", action_id)
            self._report_failure(spec, exc)
            return

        result = get_command_bus().execute(session_id, name, params, origin="ui")
        if not result.ok and result.error is not None:
            logger.error(
                "Command %s for action %s failed: %s",
                name,
                action_id,
                result.error.message,
            )
            self._report_command_failure(spec, result.error.message)

    def _report_command_failure(self, spec: ActionSpec, message: str) -> None:
        """Tell the person a command-bound action did not run."""
        win = self.parent()
        parent = win if isinstance(win, QWidget) else None
        label = safe_tr(spec.label).replace("&", "")
        QMessageBox.warning(
            parent,
            safe_tr("命令失败"),
            safe_tr("无法完成“{0}”：\n{1}", label, message),
        )

    def _report_failure(self, spec: ActionSpec, exc: Exception) -> None:
        """Tell the person that a command failed, instead of doing nothing."""
        win = self.parent()
        parent = win if isinstance(win, QWidget) else None
        label = safe_tr(spec.label).replace("&", "")
        QMessageBox.warning(
            parent,
            safe_tr("命令失败"),
            safe_tr("无法完成“{0}”：\n{1}", label, exc),
        )

    def _show_fallback_toast(self, action_id: str) -> None:
        """Display non-blocking toast on status bar with explicit reason/capability explanation."""
        win = self.parent()
        spec = self._specs.get(action_id)
        if spec and spec.disabled_reason:
            message = safe_tr(spec.disabled_reason)
        elif action_id in self._whitelist_actions:
            info = self._whitelist_actions[action_id]
            message = safe_tr(info.get("reason", "抽象命令接口或动态容器菜单"))
        elif spec:
            message = safe_tr("{0} 正在联调中", safe_tr(spec.label).replace("&", ""))
        else:
            message = safe_tr("功能正在联调中")

        status_bar = getattr(win, "statusBar", None)
        if callable(status_bar):
            sb = status_bar()
            if sb is not None:
                sb.showMessage(message, 2000)
                return

        logger.info("Action %s triggered without handler: %s", action_id, message)

    def retranslate_ui(self, tr_func: Callable[[str], str] | None = None) -> None:
        """Retranslate all registered action labels and tooltips."""
        translate = tr_func or safe_tr
        for action_id, spec in self._specs.items():
            action = self._actions.get(action_id)
            if action is not None:
                action.setText(translate(spec.label))
                if spec.tip:
                    translated_tip = translate(spec.tip)
                    action.setToolTip(translated_tip)
                    action.setStatusTip(translated_tip)
