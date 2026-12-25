# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's Control layer: its document session and the commands that edit it.

Nothing in this package imports ``PySide6.QtWidgets``, ``atboffice.ui`` or a
Quire view, so the same command runs from a window, a script or an agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atboffice.control.commands import CommandSpec


def quire_commands() -> list[CommandSpec]:
    """Every ``quire.*`` command, for the process-wide command registry."""
    from atboffice.modules.writer.commands import (
        asian_text,
        building_blocks,
        citations,
        format,
        index,
        insert,
        links,
        mailings,
        object_arrange,
        object_format,
        objects,
        page_design,
        picture_tools,
        protect,
        read,
        references,
        review,
        sections,
        table_layout,
        tables,
        text,
        text_boxes,
    )

    specs: list[CommandSpec] = []
    for group in (
        read,
        text,
        asian_text,
        format,
        insert,
        building_blocks,
        links,
        mailings,
        protect,
        object_arrange,
        object_format,
        objects,
        page_design,
        picture_tools,
        text_boxes,
        tables,
        table_layout,
        references,
        citations,
        index,
        review,
        sections,
    ):
        specs.extend(group.commands())
    return specs
