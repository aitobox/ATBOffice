# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ribbon controls that Quire, Ledger and Lectern show the same way."""

from __future__ import annotations

from typing import Any

from atboffice.ui.components.object_menus import action_menu
from atboffice.ui.components.ribbon_bar import RibbonItemSpec


def paste_item(window: Any) -> RibbonItemSpec:
    """Home > Clipboard > Paste, with Paste Special under its arrow."""
    return RibbonItemSpec(
        cmd="paste",
        size="large",
        split=True,
        menu_builder=lambda: action_menu(window, window.action_registry, ("paste", "pasteSpecial")),
    )
