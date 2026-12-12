# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Format Painter clicks shared by Quire, Ledger and Lectern.

A double-click on the Format Painter button reaches the editor as two quick triggers
of its action. The first one arms the painter for one use; a second one within the
double-click interval makes it sticky (it stays on until Esc or another click), as in
Office.
"""

from __future__ import annotations

import time

from PySide6.QtWidgets import QApplication


class PainterClicks:
    """Tells a second trigger within the double-click interval from a separate click."""

    def __init__(self) -> None:
        self._last: float | None = None

    def is_second_click(self) -> bool:
        """Register a trigger; True when it completes a double-click."""
        now = time.monotonic()
        interval = QApplication.doubleClickInterval() / 1000.0
        second = self._last is not None and now - self._last <= interval
        self._last = None if second else now
        return second


def painter_step(clicks: PainterClicks, active: bool, sticky: bool) -> str:
    """What a Format Painter trigger does: "start", "sticky" or "stop"."""
    second = clicks.is_second_click()
    if not active:
        return "start"
    if second and not sticky:
        return "sticky"
    return "stop"
