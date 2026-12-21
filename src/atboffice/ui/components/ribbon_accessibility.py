"""Accessibility for the ribbon: tabs read as tabs, and every button has a stable name.

A checkable QToolButton reads as a check box to screen readers and UI Automation.
Ribbon tabs report the page-tab role instead (UIA ``TabItem``), with their label as
name and the checked tab as selected. Command buttons get an object name built from
their command id, which UI Automation exposes as the AutomationId.
"""

from __future__ import annotations

import logging
import re

from PySide6.QtCore import QObject
from PySide6.QtGui import QAccessible, QAccessibleInterface
from PySide6.QtWidgets import QAccessibleWidget, QToolButton, QWidget

logger = logging.getLogger(__name__)


class RibbonTabButton(QToolButton):
    """A ribbon tab: checkable like a button, announced as a tab.

    Every tab keeps the object name the style sheet keys on, so its unique
    AutomationId (``RibbonTab_<tab id>``) is reported through the accessible
    Identifier text instead.
    """

    automation_id: str = ""


class _RibbonTabAccessible(QAccessibleWidget):
    def __init__(self, button: RibbonTabButton) -> None:
        super().__init__(button, QAccessible.Role.PageTab)
        self._button = button

    def text(self, t: QAccessible.Text) -> str:
        if t == QAccessible.Text.Name:
            return self._button.accessibleName() or self._button.text()
        if t == QAccessible.Text.Identifier and self._button.automation_id:
            return self._button.automation_id
        return super().text(t)

    def state(self) -> QAccessible.State:
        st = super().state()
        st.selectable = True
        st.selected = self._button.isChecked()
        st.checkable = False
        st.checked = False
        return st


def _factory(class_name: str, obj: QObject) -> QAccessibleInterface | None:
    if isinstance(obj, RibbonTabButton):
        return _RibbonTabAccessible(obj)
    return None


_installed = False


def install_ribbon_accessibility() -> None:
    """Register the factory that gives ribbon tabs their tab role (once per process)."""
    global _installed
    if _installed:
        return
    try:
        QAccessible.installFactory(_factory)
    except Exception:
        logger.exception("Could not register the ribbon accessibility factory")
        return
    _installed = True


def automation_id(prefix: str, key: str) -> str:
    """An object name safe for UI Automation: ``prefix`` and ``key`` in letters, digits, _."""
    slug = re.sub(r"[^0-9A-Za-z]+", "_", key).strip("_")
    return f"{prefix}_{slug}" if slug else prefix


def name_button(btn: QWidget, prefix: str, key: str | None, label: str) -> None:
    """Give a ribbon button a stable object name and a spoken name."""
    if key:
        btn.setObjectName(automation_id(prefix, key))
    if label:
        btn.setAccessibleName(label)


__all__ = [
    "RibbonTabButton",
    "automation_id",
    "install_ribbon_accessibility",
    "name_button",
]
