# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Packages a host may leave out when it embeds the editor views (#1345).

ATBOffice itself always ships every package. A host application that embeds only the
views drops the shell, the dialogs and the panes from its build; the views then grey out
the commands that need them, and a handler reached another way does nothing.
"""

from __future__ import annotations

import importlib.util
import logging
import sys

logger = logging.getLogger(__name__)


def package_available(name: str) -> bool:
    """Whether package ``name`` is part of this build. It is looked up, not imported."""
    if name in sys.modules:
        return sys.modules[name] is not None
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def log_unavailable(error: ImportError) -> None:
    """Record that a command did nothing because its module is not part of this build."""
    logger.warning("Command unavailable: %s", error)


__all__ = ["log_unavailable", "package_available"]
