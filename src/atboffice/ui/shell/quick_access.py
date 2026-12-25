# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""File > Customize Toolbar: the commands of the Ribbon's Quick Access Toolbar (#970).

Written for any editor window with a Ribbon; Ledger and Quire offer it.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import safe_tr


def customize_quick_access(window: Any) -> bool:
    """Ask for the toolbar's commands and show them in every window of this editor."""
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.dialogs.customize_toolbar_dialog import CustomizeToolbarDialog

    bar = window.ribbon_bar
    if bar is None:
        window.show_status_message(safe_tr("快速访问工具栏只在功能区界面中显示"))
        return False
    dialog = CustomizeToolbarDialog(
        bar.quick_access_choices(), bar.quick_access(), bar.default_quick_access(), window
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    chosen = dialog.selected()
    bar.set_quick_access(chosen)
    for other in WindowManager.get_instance().active_windows:
        other_bar = getattr(other, "ribbon_bar", None)
        if other_bar not in (None, bar) and other_bar.spec.app_id == bar.spec.app_id:
            other_bar.set_quick_access(chosen)
    return True


def register_customize_toolbar(window: Any) -> None:
    """Register the command on ``window``."""
    from atboffice.core.action_registry import ActionSpec
    from atboffice.ui.icons import get_office_icon

    registry = window.action_registry
    if registry.get_spec("customizeToolbar") is None:
        registry.register_action(
            ActionSpec(
                id="customizeToolbar",
                label="自定义工具栏...",
                icon=get_office_icon("options"),
                tip="选择快速访问工具栏上的命令",
            ),
            parent=window,
        )
    registry.set_handler("customizeToolbar", lambda: customize_quick_access(window))


__all__ = ["customize_quick_access", "register_customize_toolbar"]
