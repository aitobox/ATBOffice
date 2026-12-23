# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's controller: the document session, undo recording and commands (#705).

Nothing in this package imports ``PySide6.QtWidgets``, ``atboffice.ui`` or a
Lectern view, so a deck can be edited headless through the command bus.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atboffice.control.commands import CommandSpec


def lectern_commands() -> list[CommandSpec]:
    """Every ``lectern.*`` command, for the process-wide command registry."""
    from atboffice.modules.presentation.commands import (
        deck_lists,
        effects,
        format,
        layouts,
        notes_comments,
        objects,
        read,
        shapes,
        show,
        slides,
        tables,
        text,
        visuals,
    )

    specs: list[CommandSpec] = []
    for group in (
        slides,
        shapes,
        text,
        tables,
        visuals,
        effects,
        notes_comments,
        read,
        show,
        deck_lists,
        format,
        layouts,
        objects,
    ):
        specs.extend(group.commands())
    return specs
