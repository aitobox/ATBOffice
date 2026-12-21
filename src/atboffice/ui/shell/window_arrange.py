# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Window commands shared by the editors (Excel/Word 2010).

Arrange All, View Side by Side with Synchronous Scrolling, Reset Window Position and
Switch Windows. Ledger (#742) and Quire (#754) differ only in which scroll bars two
windows side by side keep in step.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMenu, QWidget

logger = logging.getLogger(__name__)


def office_windows(window: QWidget) -> list[QWidget]:
    """Open document windows, ``window`` first."""
    from atboffice.core.window_manager import WindowManager

    others = [
        w
        for w in WindowManager.get_instance().active_windows
        if w is not window and w.isVisible() and w is not WindowManager.get_instance().start_center
    ]
    return [window, *sorted(others, key=lambda w: w.windowTitle())]


def work_area(window: QWidget) -> QRect:
    screen = window.screen() or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)


def tile(windows: list[QWidget], area: QRect, vertical: bool) -> None:
    """Lay ``windows`` out in equal strips (stacked when ``vertical``)."""
    n = len(windows)
    if not n:
        return
    for i, w in enumerate(windows):
        if w.isMaximized() or w.isFullScreen():
            w.showNormal()
        if vertical:
            h = area.height() // n
            w.setGeometry(area.left(), area.top() + i * h, area.width(), h)
        else:
            wd = area.width() // n
            w.setGeometry(area.left() + i * wd, area.top(), wd, area.height())


def arrange_all(window: QWidget) -> None:
    """View > Window > Arrange All: tile the open windows side by side."""
    tile(office_windows(window), work_area(window), vertical=False)


class SideBySide:
    """View Side by Side with Synchronous Scrolling, as in Excel and Word.

    ``scroll_bars(win)`` gives the scroll bars kept in step (vertical first);
    ``compatible(win)`` says which other window can be the partner.
    """

    def __init__(
        self,
        window: Any,
        scroll_bars: Callable[[Any], list[Any]],
        compatible: Callable[[Any], bool],
    ) -> None:
        self.window = window
        self.partner: Any = None
        self.sync = True
        self._links: list[tuple[Any, Any]] = []
        self._scroll_bars = scroll_bars
        self._compatible = compatible

    def toggle(self) -> None:
        if self.partner is not None:
            self.stop()
            return
        others = [w for w in office_windows(self.window)[1:] if self._compatible(w)]
        if not others:
            self._set_checked(False)
            return
        self.partner = others[0]
        self.reset_position()
        self._set_checked(True)
        if self.sync:
            self._link()

    def stop(self) -> None:
        self._unlink()
        self.partner = None
        self._set_checked(False)

    def reset_position(self) -> None:
        if self.partner is not None:
            tile([self.window, self.partner], work_area(self.window), vertical=True)

    def toggle_sync(self) -> None:
        self.sync = not self.sync
        if self.partner is not None:
            self._unlink()
            if self.sync:
                self._link()
        act = self.window.action_registry.get_action("synchronousScrolling")
        if act is not None:
            act.setChecked(self.sync)

    def _bars(self, win: Any) -> list[Any]:
        return list(self._scroll_bars(win))

    def _link(self) -> None:
        for a, b in zip(self._bars(self.window), self._bars(self.partner), strict=True):
            a.valueChanged.connect(b.setValue)
            b.valueChanged.connect(a.setValue)
            self._links.append((a, b))

    def _unlink(self) -> None:
        for a, b in self._links:
            for src, dst in ((a, b), (b, a)):
                try:
                    src.valueChanged.disconnect(dst.setValue)
                except (RuntimeError, TypeError):
                    # Already gone with its window
                    logger.debug("Side by side link already disconnected", exc_info=True)
        self._links.clear()

    def _set_checked(self, on: bool) -> None:
        act = self.window.action_registry.get_action("viewSideBySide")
        if act is not None:
            act.setChecked(on)
        for aid in ("synchronousScrolling", "resetWindowPosition"):
            dep = self.window.action_registry.get_action(aid)
            if dep is not None:
                dep.setEnabled(on)


def switch_windows_menu(window: QWidget) -> Callable[[], QMenu]:
    """View > Window > Switch Windows: the open windows, the current one checked."""

    def _build() -> QMenu:
        menu = QMenu(window)
        for i, w in enumerate(office_windows(window), start=1):
            act = menu.addAction(f"&{i} {w.windowTitle().replace('[*]', '').strip()}")
            act.setCheckable(True)
            act.setChecked(w is window)
            act.triggered.connect(lambda _c=False, t=w: (t.raise_(), t.activateWindow()))
        return menu

    return _build
