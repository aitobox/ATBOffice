# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Mark Index Entry, Create Source, Manage Sources and Checking for Errors (#986)."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.dialogs.form_dialogs import FormDialog
from atboffice.modules.writer.models.bibliography import entry_parts
from atboffice.modules.writer.models.sources import SOURCE_KINDS, Source, new_tag


class MarkEntryDialog(FormDialog):
    """References > Mark Entry."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireMarkEntryDialog")
        self.edit_text = QLineEdit(text, self)
        self.edit_sub = QLineEdit(self)
        self.edit_see = QLineEdit(self)
        self.check_bold = QCheckBox(self)
        self.check_italic = QCheckBox(self)
        self.check_all = QCheckBox(self)
        self.lbl_text = self.add_row(self.edit_text)
        self.lbl_sub = self.add_row(self.edit_sub)
        self.lbl_see = self.add_row(self.edit_see)
        self.lbl_format = QLabel(self)
        formats = QHBoxLayout()
        formats.addWidget(self.check_bold)
        formats.addWidget(self.check_italic)
        formats.addStretch(1)
        self.form.addRow(self.lbl_format, formats)
        self.form.addRow("", self.check_all)
        self.require(self.edit_text)
        self.edit_see.textChanged.connect(self._sync)
        self.retranslate_ui()

    def _sync(self) -> None:
        for box in (self.check_bold, self.check_italic):  # there is no page to format
            box.setEnabled(not self.edit_see.text().strip())

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.reference.mark_index_entry``."""
        paged = not self.edit_see.text().strip()
        return {
            "text": self.edit_text.text().strip(),
            "subentry": self.edit_sub.text().strip(),
            "see": self.edit_see.text().strip(),
            "bold": paged and self.check_bold.isChecked(),
            "italic": paged and self.check_italic.isChecked(),
            "mark_all": self.check_all.isChecked(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("标记索引项"))
        self.lbl_text.setText(safe_tr("主索引项(&E):"))
        self.lbl_sub.setText(safe_tr("次索引项(&S):"))
        self.lbl_see.setText(safe_tr("交叉引用到(&C):"))
        self.edit_see.setPlaceholderText(safe_tr("代替页码显示，例如“请参阅 图表”"))
        self.lbl_format.setText(safe_tr("页码格式:"))
        self.check_bold.setText(safe_tr("加粗(&B)"))
        self.check_italic.setText(safe_tr("倾斜(&I)"))
        self.check_all.setText(safe_tr("标记文档中所有相同的文字(&A)"))


def kind_names() -> dict[str, str]:
    return {
        "Book": safe_tr("书籍"),
        "JournalArticle": safe_tr("期刊文章"),
        "Report": safe_tr("研究报告"),
        "ConferenceProceedings": safe_tr("会议论文集"),
        "InternetSite": safe_tr("网站"),
        "Misc": safe_tr("其他"),
    }


class SourceDialog(FormDialog):
    """Create Source / Edit Source."""

    def __init__(self, source: Source | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireSourceDialog")
        self._source = source
        self.combo_kind = QComboBox(self)
        for kind in SOURCE_KINDS:
            self.combo_kind.addItem("", kind)
        if source is not None and source.kind not in SOURCE_KINDS:  # a kind only Word knows
            self.combo_kind.addItem(source.kind, source.kind)
        self.edit_author = QLineEdit(self)
        self.edit_title = QLineEdit(self)
        self.edit_year = QLineEdit(self)
        self.edit_city = QLineEdit(self)
        self.edit_container = QLineEdit(self)
        self.lbl_kind = self.add_row(self.combo_kind)
        self.lbl_author = self.add_row(self.edit_author)
        self.lbl_title = self.add_row(self.edit_title)
        self.lbl_year = self.add_row(self.edit_year)
        self.lbl_city = self.add_row(self.edit_city)
        self.lbl_container = self.add_row(self.edit_container)
        if source is not None:
            self.combo_kind.setCurrentIndex(self.combo_kind.findData(source.kind))
            self.edit_author.setText(source.author)
            self.edit_title.setText(source.title)
            self.edit_year.setText(source.year)
            self.edit_city.setText(source.city)
            self.edit_container.setText(source.container)
        self.require(self.edit_title)
        self.combo_kind.currentIndexChanged.connect(self._name_container)
        self.retranslate_ui()

    def _name_container(self) -> None:
        name = SOURCE_KINDS.get(self.combo_kind.currentData(), "Publisher")
        self.lbl_container.setText(
            {
                "JournalName": safe_tr("期刊名称(&P):"),
                "ConferenceName": safe_tr("会议名称(&P):"),
                "URL": safe_tr("网址(&P):"),
            }.get(name, safe_tr("出版商(&P):"))
        )

    def params(self) -> dict[str, Any]:
        """One item of the ``sources`` of ``quire.reference.set_sources``."""
        return {
            "tag": self._source.tag if self._source is not None else "",
            "kind": self.combo_kind.currentData(),
            "author": self.edit_author.text().strip(),
            "title": self.edit_title.text().strip(),
            "year": self.edit_year.text().strip(),
            "city": self.edit_city.text().strip(),
            "container": self.edit_container.text().strip(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("创建源") if self._source is None else safe_tr("编辑源"))
        self.lbl_kind.setText(safe_tr("源类型(&S):"))
        self.lbl_author.setText(safe_tr("作者(&A):"))
        self.edit_author.setPlaceholderText(safe_tr("姓, 名; 姓, 名"))
        self.lbl_title.setText(safe_tr("标题(&T):"))
        self.lbl_year.setText(safe_tr("年份(&Y):"))
        self.lbl_city.setText(safe_tr("城市(&C):"))
        names = kind_names()
        for i in range(self.combo_kind.count()):
            kind = self.combo_kind.itemData(i)
            self.combo_kind.setItemText(i, names.get(kind, kind))
        self._name_container()


class ManageSourcesDialog(QDialog):
    """References > Manage Sources: the list of what the document can cite."""

    def __init__(
        self, sources: list[Source], cited: Collection[str] = (), parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("QuireManageSourcesDialog")
        self._cited = {tag.lower() for tag in cited}
        self._sources = [_as_params(source) for source in sources]
        layout = QVBoxLayout(self)
        self.lbl_list = QLabel(self)
        layout.addWidget(self.lbl_list)
        row = QHBoxLayout()
        self.list = QListWidget(self)
        self.lbl_list.setBuddy(self.list)
        row.addWidget(self.list, 1)
        buttons = QVBoxLayout()
        self.btn_new, self.btn_edit, self.btn_delete = (QPushButton(self) for _ in range(3))
        for button, slot in (
            (self.btn_new, self._new),
            (self.btn_edit, self._edit),
            (self.btn_delete, self._delete),
        ):
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        row.addLayout(buttons)
        layout.addLayout(row, 1)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)
        self.list.currentRowChanged.connect(self._sync)
        self.list.itemDoubleClicked.connect(lambda _item: self._edit())
        self.resize(560, 320)
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.reference.set_sources``."""
        return {"sources": [dict(source) for source in self._sources]}

    def _show_list(self, row: int = 0) -> None:
        self.list.clear()
        for source in self._sources:
            text = "".join(part for part, _italic in entry_parts(_as_source(source)))
            item = QListWidgetItem(text)
            if source["tag"].lower() in self._cited:
                item.setText("✓ " + text)
                item.setToolTip(safe_tr("文档中引用了此源"))
            self.list.addItem(item)
        self.list.setCurrentRow(min(row, len(self._sources) - 1))
        self._sync()

    def _sync(self) -> None:
        row = self.list.currentRow()
        self.btn_edit.setEnabled(row >= 0)
        # Its citations would have nothing to show.
        self.btn_delete.setEnabled(
            row >= 0 and self._sources[row]["tag"].lower() not in self._cited
        )

    def _new(self) -> None:
        dialog = SourceDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        source = dialog.params()
        source["tag"] = new_tag(_as_source(source), [s["tag"] for s in self._sources])
        self._sources.append(source)
        self._show_list(len(self._sources) - 1)

    def _edit(self) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        dialog = SourceDialog(_as_source(self._sources[row]), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._sources[row] = dialog.params()
            self._show_list(row)

    def _delete(self) -> None:
        row = self.list.currentRow()
        if row >= 0 and self.btn_delete.isEnabled():
            del self._sources[row]
            self._show_list(row)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("管理源"))
        self.lbl_list.setText(safe_tr("当前文档中的源(&L) (✓ 表示已引用):"))
        self.btn_new.setText(safe_tr("新建(&N)..."))
        self.btn_edit.setText(safe_tr("编辑(&E)..."))
        self.btn_delete.setText(safe_tr("删除(&D)"))
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setText(safe_tr("确定"))
        self.button_box.button(QDialogButtonBox.StandardButton.Cancel).setText(safe_tr("取消"))
        self._show_list(max(0, self.list.currentRow()))


def _as_params(source: Source) -> dict[str, Any]:
    return {k: v for k, v in vars(source).items() if k != "xml"}


def _as_source(params: dict[str, Any]) -> Source:
    return Source(**params)


class CheckErrorsDialog(FormDialog):
    """Mailings > Check for Errors: only report, or merge as well."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireCheckErrorsDialog")
        self.radio_simulate = QRadioButton(self)
        self.radio_merge = QRadioButton(self)
        self.radio_simulate.setChecked(True)
        self._group = QButtonGroup(self)
        for radio in (self.radio_simulate, self.radio_merge):
            self._group.addButton(radio)
            self.form.addRow(radio)
        self.retranslate_ui()

    def merges(self) -> bool:
        return self.radio_merge.isChecked()

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("检查并报告错误"))
        self.radio_simulate.setText(safe_tr("只检查，并报告找到的错误(&S)"))
        self.radio_merge.setText(safe_tr("检查，没有错误时合并到新文档(&C)"))
