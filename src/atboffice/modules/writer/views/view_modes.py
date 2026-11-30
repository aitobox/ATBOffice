# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View modes for Quire word-processing."""

from __future__ import annotations

from enum import StrEnum


class ViewMode(StrEnum):
    """View display modes supported by Quire."""

    PRINT = "print"
    NORMAL = "normal"
    WEB = "web"
    READING = "reading"
    OUTLINE = "outline"
    FULL_SCREEN = "full_screen"
