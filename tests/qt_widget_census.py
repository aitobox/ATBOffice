# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Check that a piece of code created no Qt widget.

A pytest-xdist worker keeps the widgets of every earlier test it ran until Python's
garbage collector or Qt's deferred deletion frees them. That can happen in the middle
of a later test, so the number of live widgets may drop while it runs. Comparing
counts then fails for reasons the test does not control. Comparing which widgets are
alive does not: only a widget that was not there before counts as new.
"""

from __future__ import annotations

import gc

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


def live_widgets() -> set[int]:
    """The addresses of every live widget, after freeing what is already garbage."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return set()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return {shiboken6.getCppPointer(widget)[0] for widget in app.allWidgets()}


def widgets_created_since(before: set[int]) -> list[str]:
    """Class names of widgets alive now that were not in ``before``."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return []
    live_widgets()  # free garbage first, so only live widgets are compared
    return sorted(
        type(widget).__name__
        for widget in app.allWidgets()
        if shiboken6.getCppPointer(widget)[0] not in before
    )
