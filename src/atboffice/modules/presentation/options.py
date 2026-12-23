# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern Tools > Options values, saved in the application settings."""

from __future__ import annotations

from typing import Any

#: Settings key holding the Lectern options dictionary.
LECTERN_OPTIONS_KEY = "lectern/options"

#: Every option the Options dialog offers, with the value used until the person saves one.
LECTERN_OPTION_DEFAULTS: dict[str, Any] = {
    "startup_pane": False,
    "layout_pane_on_new": True,
    "pane_follows": True,
    "status_bar": True,
    "vertical_ruler": True,
    "popup_menu_click": True,
    "popup_menu_button": True,
    "end_black_slide": True,
    "user_name": "",
    "initials": "",
    "show_recent": True,
    "recent_count": 4,
    "smart_quotes": True,
    "autocorrect": True,
    "cap_sentence": True,
    "max_undos": 20,
    "ignore_uppercase": True,
    "ignore_numbers": False,
    # View > Grid Settings (spacing in points)
    "snap_to_grid": False,
    "snap_to_objects": True,
    "grid_spacing": 36.0,
    "show_grid": False,
    "show_guides": False,
    "show_table_gridlines": False,
}


def saved_lectern_options() -> dict[str, Any]:
    """The options the person saved (only the keys they saved)."""
    from atboffice.core.settings import AppSettings

    saved = AppSettings.get_instance().get_value(LECTERN_OPTIONS_KEY, None)
    return dict(saved) if isinstance(saved, dict) else {}


def lectern_options() -> dict[str, Any]:
    """Saved Lectern options over the defaults."""
    return {**LECTERN_OPTION_DEFAULTS, **saved_lectern_options()}


def lectern_option(key: str) -> Any:
    """One Lectern option, its default when it was never saved."""
    return lectern_options().get(key, LECTERN_OPTION_DEFAULTS.get(key))
