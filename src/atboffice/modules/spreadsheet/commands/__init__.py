# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's Control layer: its document session and the commands that edit it.

Nothing in this package imports ``PySide6.QtWidgets``, ``atboffice.ui`` or a
Ledger view, so the same command runs from a window, a script or an agent.
"""

from __future__ import annotations
