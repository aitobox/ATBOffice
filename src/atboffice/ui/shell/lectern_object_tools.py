# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Text > Object and Insert > Symbols > Equation (#862)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import safe_tr
from atboffice.ui.shell.lectern_deck_tools import current_slide, register
from atboffice.ui.shell.lectern_format_tools import reselect

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow


def _insert(window: LecternWindow, command: str, **params: Any) -> Any:
    if not window.presentation.slides:
        window.show_status_message(safe_tr("请先添加幻灯片"))
        return None
    result = window.run_command(command, {"slide": current_slide(window), **params})
    if result is not None and result.ok:
        reselect(window, [str(result.data["shape_id"])])
    return result


def insert_object(window: LecternWindow) -> Any:
    """Ask for an Office document and put it on the slide, embedded or linked."""
    from atboffice.modules.presentation.dialogs.insert_object_dialog import InsertObjectDialog

    dialog = InsertObjectDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return _insert(window, "lectern.object.insert", path=dialog.path(), link=dialog.link())


def insert_equation(window: LecternWindow) -> Any:
    """Ask for an equation and put it on the slide."""
    from atboffice.modules.writer.dialogs.equation_dialog import EquationDialog

    dialog = EquationDialog(parent=window)
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.edit.text().strip():
        return None
    return _insert(window, "lectern.equation.insert", text=dialog.edit.text())


def install_object_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    register(
        window,
        "insertObject",
        "对象...",
        lambda: insert_object(window),
        tip="在幻灯片中嵌入或链接 Office 文档",
    )
    register(
        window,
        "insertEquation",
        "公式(&Q)...",
        lambda: insert_equation(window),
        tip="在幻灯片中插入数学公式",
    )


__all__ = ["insert_equation", "insert_object", "install_object_tools"]
