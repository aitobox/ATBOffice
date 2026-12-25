# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Protect Document, Cover Page, Quick Parts, Signature Line, Translate and the Mailings
commands Highlight Merge Fields, Rules, Match Fields and Find Recipient (#961)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QInputDialog, QMenu

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import doc_range
from atboffice.modules.writer.commands.building_blocks import PROPERTY_FIELDS, building_blocks
from atboffice.modules.writer.models import protection
from atboffice.modules.writer.models.cover_page import has_cover_page
from atboffice.modules.writer.models.merge_rules import questions
from atboffice.ui.shell.quire_layout_tools import add_item, popup, register

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: Cover Page gallery: design of ``quire.insert.cover_page``, its name.
_COVERS = (("classic", "经典"), ("sideline", "边线型"), ("banded", "条纹型"))


def _doc(window: QuireWindow) -> Any:
    return window.writer_view.canvas_view.doc


# -- File > Protect Document -------------------------------------------------------------


def fill_protect_menu(window: QuireWindow, menu: QMenu) -> None:
    """The entries as the document is now; the menu is filled each time it opens."""
    menu.clear()
    final = protection.is_marked_final(_doc(window))
    read_only = protection.is_read_only(_doc(window))
    add_item(
        menu,
        "标记为最终状态",
        lambda: window.run_command("quire.protect.mark_final", {"final": not final}),
        checked=final,
    )
    add_item(menu, "用密码进行加密...", window.show_security_options)
    add_item(
        menu,
        "限制编辑（只读）",
        lambda: window.run_command("quire.protect.restrict_editing", {"read_only": not read_only}),
        checked=read_only,
    )


def protect_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        fill_protect_menu(window, menu)
        return menu

    return build


# -- Insert ------------------------------------------------------------------------------


def _property_values(window: QuireWindow) -> dict[str, str]:
    meta = window.get_document_metadata()
    return {name: str(getattr(meta, name, "") or "") for name in (*PROPERTY_FIELDS, "company")}


def insert_cover(window: QuireWindow, design: str = "classic") -> Any:
    values = _property_values(window)
    return window.run_command(
        "quire.insert.cover_page",
        {
            "design": design,
            "title": values["title"],
            "subtitle": values["subject"],
            "author": values["author"],
            "company": values["company"],
        },
    )


def cover_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        for design, label in _COVERS:
            add_item(menu, label, lambda d=design: insert_cover(window, d))
        menu.addSeparator()
        add_item(
            menu,
            "删除当前封面",
            lambda: window.run_command("quire.insert.remove_cover_page"),
            enabled=has_cover_page(_doc(window)),
        )
        return menu

    return build


def insert_property(window: QuireWindow, name: str) -> Any:
    value = _property_values(window)[name]
    if value:  # so that updating the field finds the same value
        key = {"author": "creator", "comments": "description"}.get(name, name)
        _doc(window).props[key] = value
    return window.run_command("quire.insert.document_property", {"property": name, "value": value})


def save_quick_part(window: QuireWindow) -> Any:
    text = window.writer_view.canvas_view.controller.get_selected_text().strip()
    name, ok = QInputDialog.getText(
        window, safe_tr("新建构建基块"), safe_tr("名称(&N):"), text=text.splitlines()[0][:32]
    )
    if not ok or not name.strip():
        return None
    if name.strip() in building_blocks() and not _may_replace(window, name.strip()):
        return None
    return window.run_command("quire.building_block.save", {"name": name.strip()})


def _may_replace(window: QuireWindow, name: str) -> bool:
    from PySide6.QtWidgets import QMessageBox

    answer = QMessageBox.question(
        window,
        safe_tr("新建构建基块"),
        safe_tr("已有名为“{0}”的构建基块。是否替换它？", name),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return bool(answer == QMessageBox.StandardButton.Yes)


def quick_parts_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        properties = menu.addMenu(safe_tr("文档属性"))
        for name, (_code, label) in PROPERTY_FIELDS.items():
            add_item(properties, label, lambda n=name: insert_property(window, n))
        saved = sorted(building_blocks())
        texts = menu.addMenu(safe_tr("自动图文集"))
        remove = menu.addMenu(safe_tr("删除构建基块"))
        for submenu, command in (
            (texts, "quire.insert.building_block"),
            (remove, "quire.building_block.delete"),
        ):
            submenu.setEnabled(bool(saved))
            for name in saved:
                # The person's own names: shown as they are, "&" included.
                act = submenu.addAction(name.replace("&", "&&"))
                act.triggered.connect(
                    lambda _c=False, c=command, n=name: window.run_command(c, {"name": n})
                )
        menu.addSeparator()
        selection = window.writer_view.canvas_view.controller.get_selected_text()
        add_item(
            menu,
            "将所选内容保存到文档部件库...",
            lambda: save_quick_part(window),
            enabled=bool(selection.strip()),
        )
        return menu

    return build


def insert_signature_line(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.form_dialogs import SignatureLineDialog

    dialog = SignatureLineDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return window.run_command("quire.insert.signature_line", dialog.params())


# -- Review > Translate ------------------------------------------------------------------


def translate(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.translate_dialog import TranslateDialog, params_for

    canvas = window.writer_view.canvas_view

    def read_text(scope: str) -> str:
        result = window.run_command("quire.review.translation_text", {"scope": scope})
        return str(result.data["text"]) if result is not None and result.ok else ""

    dialog = TranslateDialog(
        read_text, has_selection=not canvas.controller.selection.is_collapsed, parent=window
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    _start, end = canvas.controller.selection.ordered_range(canvas.doc)
    return window.run_command("quire.insert.text", params_for(dialog, doc_range(canvas.doc, end)))


# -- Mailings ----------------------------------------------------------------------------


def _columns(window: QuireWindow) -> list[str]:
    source = window.writer_view.mailmerge_engine.data_source
    return list(source.fields) if source is not None else []


def _needs_source(window: QuireWindow) -> bool:
    if window.writer_view.mailmerge_engine.data_source is not None:
        return False
    window.show_status_message(safe_tr("请先打开邮件合并数据源"))
    return True


def toggle_highlight(window: QuireWindow) -> Any:
    on = window.writer_view.mailmerge_engine.highlight
    _doc(window).mailmerge_engine = window.writer_view.mailmerge_engine
    return window.run_command("quire.mailings.highlight_fields", {"on": not on})


def insert_rule(window: QuireWindow, kind: str) -> Any:
    from atboffice.modules.writer.dialogs.form_dialogs import AskRuleDialog, IfRuleDialog

    _doc(window).mailmerge_engine = window.writer_view.mailmerge_engine
    params: dict[str, Any] = {"kind": kind}
    if kind != "next":
        dialog = IfRuleDialog(_columns(window), window) if kind == "if" else AskRuleDialog(window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        params = dialog.params()
    return window.run_command("quire.mailings.insert_rule", params)


def rules_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        add_item(menu, "询问(&A)...", lambda: insert_rule(window, "ask"))
        add_item(menu, "如果...那么...否则(&I)...", lambda: insert_rule(window, "if"))
        add_item(menu, "下一记录(&N)", lambda: insert_rule(window, "next"))
        return menu

    return build


def match_fields(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.form_dialogs import MatchFieldsDialog

    if _needs_source(window):
        return None
    _doc(window).mailmerge_engine = window.writer_view.mailmerge_engine
    dialog = MatchFieldsDialog(window.writer_view.mailmerge_engine.data_source, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return window.run_command("quire.mailings.match_fields", dialog.params())


def find_recipient(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.form_dialogs import FindRecipientDialog

    if _needs_source(window):
        return None
    _doc(window).mailmerge_engine = window.writer_view.mailmerge_engine
    dialog = FindRecipientDialog(_columns(window), window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    result = window.run_command("quire.mailings.find_recipient", dialog.params())
    if result is not None and result.ok:
        window._refresh_mm_record_combo()
        if result.data["found"]:
            window.show_status_message(safe_tr("找到收件人: 第 {0} 条记录", result.data["record"]))
        else:
            window.show_status_message(safe_tr("没有找到符合条件的收件人"))
    return result


def ask_merge_questions(window: QuireWindow) -> bool:
    """Ask what the ASK fields want to know before merging; False when the person cancels."""
    engine = window.writer_view.mailmerge_engine
    if engine.active_record_count() == 0:
        return True  # nothing to merge, which the merge itself reports
    answers: dict[str, str] = {}
    for question in questions(_doc(window)):
        text, ok = QInputDialog.getText(
            window,
            safe_tr("邮件合并"),
            question.prompt,
            text=engine.answers.get(question.bookmark, question.default),
        )
        if not ok:
            return False
        answers[question.bookmark] = text
    engine.answers = answers
    return True


# -- registration ------------------------------------------------------------------------


def install_document_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, build, icon, tip in (
        (
            "protectDocument",
            "保护文档",
            protect_menu,
            "protect",
            "控制可以对此文档所做的更改",
        ),
        ("coverPage", "封面", cover_menu, "new", "插入带格式的封面"),
        ("quickParts", "文档部件", quick_parts_menu, "field", "插入可重复使用的文字和文档属性"),
        ("mmRules", "规则", rules_menu, "mmField", "指定为邮件合并添加决策功能的规则"),
    ):
        register(
            window,
            aid,
            label,
            lambda b=build: popup(window, b(window)),
            icon,
            tip=tip,
            is_drop=True,
        )
    for aid, label, handler, icon, tip in (
        ("signatureLine", "签名行...", insert_signature_line, "pen", "插入供手写签名的签名行"),
        ("translate", "翻译...", translate, "language", "将所选文字或整篇文档翻译成其他语言"),
        ("mmMatchFields", "匹配域...", match_fields, "mmRecipients", "指明收件人列表中各列的含义"),
        (
            "mmFindRecipient",
            "查找收件人...",
            find_recipient,
            "find",
            "在收件人列表中查找记录",
        ),
    ):
        register(window, aid, label, lambda h=handler: h(window), icon, tip=tip)
    register(
        window,
        "mmHighlight",
        "突出显示合并域",
        lambda: toggle_highlight(window),
        "highlight",
        tip="突出显示已插入文档的域",
        checkable=True,
    )
    action = window.action_registry.get_action("protectDocument")
    if action is not None and action.menu() is None:
        menu = QMenu(window)  # File shows it as a submenu
        menu.aboutToShow.connect(lambda: fill_protect_menu(window, menu))
        fill_protect_menu(window, menu)
        action.setMenu(menu)


__all__ = [
    "ask_merge_questions",
    "cover_menu",
    "install_document_tools",
    "protect_menu",
    "quick_parts_menu",
    "rules_menu",
]
