# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Translate (#961).

ATBOffice has no translation engine of its own. As Word 2010 does for a whole document, the
dialog hands the text to a web page, after saying so. Nothing leaves the computer until the
person presses the button. The translation can be pasted back and put into the document.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QUrl, QUrlQuery
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

SERVICE_URL = "https://translate.google.com/"
#: Longer text does not fit into an address; it goes over the clipboard.
MAX_URL_TEXT = 1500
#: Language codes of the service, with the name of each language in that language.
LANGUAGES = (
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁體中文"),
    ("en", "English"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("es", "Español"),
    ("ru", "Русский"),
)


def service_url(text: str, source: str, target: str) -> QUrl:
    """The address that shows ``text`` translated; without the text when it is too long."""
    query = QUrlQuery()
    query.addQueryItem("sl", source)
    query.addQueryItem("tl", target)
    query.addQueryItem("op", "translate")
    if len(text) <= MAX_URL_TEXT:
        query.addQueryItem("text", bytes(QUrl.toPercentEncoding(text)).decode("ascii"))
    url = QUrl(SERVICE_URL)
    url.setQuery(query)
    return url


class TranslateDialog(QDialog):
    """The text of the selection or the document, and its translation.

    ``read_text`` gives the text for the scope ``"selection"`` or ``"document"``.
    """

    def __init__(
        self,
        read_text: Callable[[str], str],
        *,
        has_selection: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("QuireTranslateDialog")
        self._read_text = read_text
        self.resize(520, 460)

        self.combo_scope = QComboBox(self)
        self.combo_scope.addItem("", "selection")
        self.combo_scope.addItem("", "document")
        self.combo_from = QComboBox(self)
        self.combo_from.addItem("", "auto")
        self.combo_to = QComboBox(self)
        for code, name in LANGUAGES:
            self.combo_from.addItem(name, code)
            self.combo_to.addItem(name, code)
        self.lbl_scope = QLabel(self)
        self.lbl_from = QLabel(self)
        self.lbl_to = QLabel(self)
        self.lbl_source = QLabel(self)
        self.lbl_note = QLabel(self)
        self.lbl_note.setWordWrap(True)
        self.lbl_result = QLabel(self)
        self.source_edit = QPlainTextEdit(self)
        self.result_edit = QPlainTextEdit(self)
        self.btn_open = QPushButton(self)
        self.btn_insert = QPushButton(self)
        self.btn_close = QPushButton(self)

        top = QHBoxLayout()
        for label, combo in (
            (self.lbl_scope, self.combo_scope),
            (self.lbl_from, self.combo_from),
            (self.lbl_to, self.combo_to),
        ):
            label.setBuddy(combo)
            top.addWidget(label)
            top.addWidget(combo, 1)
        self.lbl_source.setBuddy(self.source_edit)
        self.lbl_result.setBuddy(self.result_edit)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.btn_insert)
        buttons.addWidget(self.btn_close)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.lbl_source)
        layout.addWidget(self.source_edit, 1)
        layout.addWidget(self.lbl_note)
        layout.addWidget(self.btn_open)
        layout.addWidget(self.lbl_result)
        layout.addWidget(self.result_edit, 1)
        layout.addLayout(buttons)

        self.combo_scope.currentIndexChanged.connect(self._load)
        self.source_edit.textChanged.connect(self._sync)
        self.result_edit.textChanged.connect(self._sync)
        self.btn_open.clicked.connect(self.open_service)
        self.btn_insert.clicked.connect(self.accept)
        self.btn_close.clicked.connect(self.reject)
        self.retranslate_ui()
        self.combo_scope.setCurrentIndex(0 if has_selection else 1)
        self._load()
        text = self.source_edit.toPlainText()
        chinese = any("一" <= ch <= "鿿" for ch in text)
        self.combo_to.setCurrentIndex(self.combo_to.findData("en" if chinese else "zh-CN"))

    def _load(self) -> None:
        self.source_edit.setPlainText(self._read_text(str(self.combo_scope.currentData())))

    def _sync(self) -> None:
        self.btn_open.setEnabled(bool(self.source_edit.toPlainText().strip()))
        self.btn_insert.setEnabled(bool(self.result_edit.toPlainText().strip()))

    def open_service(self) -> bool:
        """Show the text on the web page; long text is put on the clipboard to paste there."""
        text = self.source_edit.toPlainText()
        if len(text) > MAX_URL_TEXT:
            QGuiApplication.clipboard().setText(text)
        url = service_url(
            text, str(self.combo_from.currentData()), str(self.combo_to.currentData())
        )
        return bool(QDesktopServices.openUrl(url))

    def translation(self) -> str:
        return self.result_edit.toPlainText().strip("\n")

    def replaces_selection(self) -> bool:
        """Whether the translation takes the place of the selection; else it goes to the caret."""
        return bool(self.combo_scope.currentData() == "selection")

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("翻译"))
        self.lbl_scope.setText(safe_tr("翻译范围(&R):"))
        self.combo_scope.setItemText(0, safe_tr("所选文字"))
        self.combo_scope.setItemText(1, safe_tr("整篇文档"))
        self.lbl_from.setText(safe_tr("从(&F):"))
        self.combo_from.setItemText(0, safe_tr("自动检测"))
        self.lbl_to.setText(safe_tr("到(&O):"))
        self.lbl_source.setText(safe_tr("要翻译的文字(&X):"))
        self.lbl_note.setText(
            safe_tr(
                "单击下面的按钮会将上面的文字通过 Internet 发送给 Google 翻译网站，"
                "并在浏览器中显示译文。较长的文字会复制到剪贴板，请在网页中粘贴。"
            )
        )
        self.btn_open.setText(safe_tr("在浏览器中翻译(&B)"))
        self.lbl_result.setText(safe_tr("将译文粘贴到此处(&P):"))
        self.btn_insert.setText(safe_tr("插入译文(&I)"))
        self.btn_close.setText(safe_tr("关闭(&C)"))


def params_for(dialog: TranslateDialog, caret: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parameters of ``quire.insert.text`` that put the translation into the document."""
    params: dict[str, Any] = {"text": dialog.translation()}
    if caret is not None and not dialog.replaces_selection():
        params["range"] = caret
    return params
