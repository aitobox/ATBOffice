# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Runtime distribution channel detection (Mac App Store vs. direct builds)."""

from __future__ import annotations

import logging
import os
import plistlib
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

MAS_CHANNEL_KEY = "ATBOfficeDistributionChannel"
MAS_CHANNEL_VALUE = "mas"


def _find_enclosing_app_bundle(executable: Path | None = None) -> Path | None:
    """Return the enclosing ``.app`` bundle root for ``executable``, if present."""
    try:
        resolved = (executable if executable is not None else Path(sys.executable)).resolve()
    except OSError:
        resolved = executable if executable is not None else Path(sys.executable)

    for candidate in (resolved, *resolved.parents):
        if candidate.suffix.lower() == ".app" and (candidate / "Contents" / "Info.plist").is_file():
            return candidate
    return None


def is_mas_build() -> bool:
    """Return True when running as a Mac App Store build on macOS."""
    if sys.platform != "darwin":
        return False

    if os.environ.get("APP_SANDBOX_CONTAINER_ID", "").strip():
        return True

    app_bundle = _find_enclosing_app_bundle()
    if app_bundle is None:
        return False

    if (app_bundle / "Contents" / "_MASReceipt" / "receipt").is_file():
        return True

    info_plist = app_bundle / "Contents" / "Info.plist"
    try:
        data = plistlib.loads(info_plist.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        logger.debug("Failed to read bundle Info.plist at %s", info_plist, exc_info=True)
        return False

    return isinstance(data, dict) and data.get(MAS_CHANNEL_KEY) == MAS_CHANNEL_VALUE
