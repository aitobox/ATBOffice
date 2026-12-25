# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's Control layer: its document session and the commands that edit it.

Nothing in this package imports ``PySide6.QtWidgets``, ``atboffice.ui`` or a
Ledger view, so the same command runs from a window, a script or an agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atboffice.control.commands import CommandSpec


def ledger_commands() -> list[CommandSpec]:
    """Every ``ledger.*`` command, for the process-wide command registry."""
    from atboffice.modules.spreadsheet.commands import (
        cell_content,
        cells,
        changes,
        chart_templates,
        charts,
        data,
        drawings,
        edit_ranges,
        formatting,
        links,
        object_arrange,
        object_style,
        objects,
        protection,
        read,
        sheet_tools,
        structure,
        table_design,
        theme,
        views,
    )

    specs: list[CommandSpec] = []
    for group in (
        cells,
        cell_content,
        formatting,
        structure,
        data,
        objects,
        drawings,
        object_style,
        object_arrange,
        charts,
        chart_templates,
        protection,
        edit_ranges,
        changes,
        links,
        theme,
        read,
        views,
        sheet_tools,
        table_design,
    ):
        specs.extend(group.commands())
    return specs
