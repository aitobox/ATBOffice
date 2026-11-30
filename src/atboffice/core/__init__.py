# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Core application architecture, configuration, and event processing."""

from atboffice.core.app import ATBApplication, create_application
from atboffice.core.recent_files import (
    DEFAULT_STORAGE_PATH,
    RecentFilesManager,
    RecentItem,
)
from atboffice.core.recovery_service import RecoveryService
from atboffice.core.settings import AppSettings, get_app_settings
from atboffice.core.window_manager import WindowManager

__all__ = [
    "ATBApplication",
    "create_application",
    "DEFAULT_STORAGE_PATH",
    "RecentFilesManager",
    "RecentItem",
    "RecoveryService",
    "AppSettings",
    "get_app_settings",
    "WindowManager",
]
