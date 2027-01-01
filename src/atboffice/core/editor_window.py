# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The window an editor view belongs to, which is not always its top-level window (#1349)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QWidget


def editor_window(widget: Any) -> Any:
    """The window whose commands, status bar and undo history ``widget`` may use.

    Views look those up by name on their window. Embedded in another application, the
    top-level window is the host's: a method of the same name there means something else, and
    asking a ``QMainWindow`` for its status bar creates one. The root of an embedded editor
    sets ``is_editor_root`` and stands in for the window.
    """
    node = widget
    while isinstance(node, QWidget):
        if getattr(node, "is_editor_root", False) is True:
            return node
        node = node.parentWidget()
    return widget.window()


__all__ = ["editor_window"]
