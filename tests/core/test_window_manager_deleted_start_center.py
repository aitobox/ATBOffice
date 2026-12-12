# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Start Center that Qt already deleted never breaks window registration."""

from __future__ import annotations

import shiboken6

from atboffice.core.window_manager import WindowManager
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.start_center import StartCenterWindow


def test_register_window_after_start_center_was_deleted(qapp):
    wm = WindowManager.get_instance()
    keep = wm._start_center
    sc = StartCenterWindow()
    wm._start_center = sc
    shiboken6.delete(sc)
    win = LecternWindow()
    try:
        wm.register_window(win)
        assert wm.start_center is None
    finally:
        wm.unregister_window(win)
        win.set_modified(False)
        win.close()
        created = wm._start_center
        if created is not None and created is not keep and shiboken6.isValid(created):
            created.close()
        wm._start_center = keep if keep is not None and shiboken6.isValid(keep) else None
