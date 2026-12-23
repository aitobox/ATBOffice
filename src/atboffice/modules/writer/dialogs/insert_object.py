# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Object: choose an Office file to embed in the document or link to (#871)."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.dialogs.insert_object_dialog import InsertObjectDialog


class DocumentObjectDialog(InsertObjectDialog):
    """Lectern's Insert Object dialog, worded for a document."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireInsertObjectDialog")

    def _explain(self, *_args: object) -> None:
        self.lbl_result.setText(
            safe_tr("文档只保存指向该文件的链接，文件的更改会反映到文档中。")
            if self.link()
            else safe_tr("将文件的副本保存在文档中，可用创建它的程序打开。")
        )


__all__ = ["DocumentObjectDialog"]
