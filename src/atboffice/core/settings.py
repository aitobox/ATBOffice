# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Global application settings and preference persistence for ATBOffice."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings

from atboffice.core.distribution import is_mas_build

logger = logging.getLogger(__name__)

MAS_ORGANIZATION_DOMAIN = "aitobox.com"
MAS_APPLICATION_NAME = "atboffice"

DEFAULT_SETTINGS: dict[str, Any] = {
    # General
    "general/default_open_path": str(Path.home()),
    "general/recent_files_limit": 20,
    "general/start_behavior": "start_center",  # "start_center" or "new_doc"
    # View
    "view/ui_scale": "100%",  # "100%", "125%", "150%", "200%"
    "view/status_bar_timeout": 3000,  # milliseconds
    "view/pane_follows_selection": True,
    # Fonts
    "fonts/scan_system_fonts": True,
    # Edit
    "edit/default_font_family": "Tahoma",
    "edit/default_font_size": 12,  # point size
    "edit/show_gridlines": True,
    # Save
    "save/auto_save_interval": 10,  # minutes
    "save/default_save_format": "docx",  # "docx", "xlsx", "pptx"
    # Language
    "locale/language": "zh-CN",
    # Theme
    "theme/active_theme": "apple",  # "apple", "blue", "silver", "olive", "classic", "paper"
    "theme/ui_style": "ribbon",  # "classic", "paper", "ribbon"
    # Proofing & AutoCorrect
    "spelling/check_as_you_type": True,
    "spelling/check_grammar_as_you_type": True,
    "spelling/ignore_uppercase": True,
    "spelling/ignore_numbers": True,
    "autocorrect/smart_quotes": True,
    "autocorrect/replace_text_as_you_type": True,
    "autocorrect/dashes": True,
    "autocorrect/fractions": True,
    "autocorrect/auto_lists": True,
}


def create_qsettings(
    organization: str = "ATBOffice",
    application: str = "ATBOffice",
    settings_cls: type[QSettings] | None = None,
) -> QSettings:
    """Create QSettings targeting the bundle preference domain under MAS App Sandbox."""
    cls = settings_cls if settings_cls is not None else QSettings
    if is_mas_build():
        return cls(MAS_ORGANIZATION_DOMAIN, MAS_APPLICATION_NAME)
    return cls(organization, application)


class AppSettings:
    """Singleton wrapper around QSettings providing schema validation and typed access."""

    _instance: AppSettings | None = None

    def __init__(self, organization: str = "ATBOffice", application: str = "ATBOffice") -> None:
        if organization == "ATBOffice" and application == "ATBOffice":
            self._qsettings = create_qsettings(organization, application)
        else:
            self._qsettings = QSettings(organization, application)

    @classmethod
    def get_instance(cls) -> AppSettings:
        """Return the global AppSettings singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for clean unit testing)."""
        cls._instance = None

    def get_value(self, key: str, default: Any = None) -> Any:
        """Retrieve setting value with automatic type casting based on DEFAULT_SETTINGS schema."""
        expected_default = DEFAULT_SETTINGS.get(key, default)
        val = self._qsettings.value(key, expected_default)
        if val is None:
            return expected_default

        if expected_default is not None:
            # Type coercion
            if isinstance(expected_default, bool):
                if isinstance(val, bool):
                    return val
                return str(val).lower() in ("true", "1", "yes")
            if isinstance(expected_default, int):
                try:
                    return int(val)  # type: ignore[call-overload]
                except (ValueError, TypeError):
                    return expected_default
            if isinstance(expected_default, float):
                try:
                    return float(val)  # type: ignore[arg-type]
                except (ValueError, TypeError):
                    return expected_default
            if isinstance(expected_default, str):
                return str(val)

        return val

    def set_value(self, key: str, value: Any) -> None:
        """Store setting key-value pair and flush to persistent storage."""
        self._qsettings.setValue(key, value)
        self._qsettings.sync()

    def get_all(self) -> dict[str, Any]:
        """Return a copy of all current settings values."""
        result: dict[str, Any] = {}
        for key in DEFAULT_SETTINGS:
            result[key] = self.get_value(key)
        return result

    def reset_defaults(self) -> None:
        """Clear all stored settings and re-apply defaults."""
        for key, default_val in DEFAULT_SETTINGS.items():
            self._qsettings.setValue(key, default_val)
        self._qsettings.sync()

    def sync(self) -> None:
        """Explicitly flush in-memory changes to disk."""
        self._qsettings.sync()

    def has_key(self, key: str) -> bool:
        """Return whether ``key`` has an explicitly saved value in persistent storage."""
        return bool(self._qsettings.contains(key))

    def apply_startup_settings(self) -> None:
        """Apply stored language, theme, and recent files configurations on startup."""
        try:
            from atboffice.core.i18n import load_locale

            lang = self.get_value("locale/language", "zh-CN")
            load_locale(lang)
        except Exception as exc:
            logger.warning("Error applying startup locale: %s", exc)

        try:
            from atboffice.ui.styles.luna_2003 import (
                apply_theme_globally,
                read_saved_theme_and_style,
            )

            color, ui_style = read_saved_theme_and_style(self)
            apply_theme_globally(color, style=ui_style)
        except Exception as exc:
            logger.warning("Error applying startup theme: %s", exc)

        try:
            from atboffice.core.window_manager import WindowManager

            recents_limit = self.get_value("general/recent_files_limit", 20)
            WindowManager.get_instance().recent_files.set_max_items(recents_limit)
        except Exception as exc:
            logger.warning("Error applying startup recent files limit: %s", exc)


def get_app_settings() -> AppSettings:
    """Convenience accessor for the global AppSettings singleton."""
    return AppSettings.get_instance()
