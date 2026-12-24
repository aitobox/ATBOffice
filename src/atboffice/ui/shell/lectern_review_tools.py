# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review tab of Lectern: comments, Chinese conversion, and comparing two decks (#812)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.tools import compare as cmp
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.lectern_deck_tools import (
    add_item,
    current_slide,
    register,
    register_menu,
    workspace,
)
from atboffice.ui.shell.lectern_format_tools import reselect

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

logger = logging.getLogger(__name__)


# -- comments --------------------------------------------------------------------------


def toggle_markup(window: LecternWindow) -> None:
    """Show Markup: the comment markers on the slides."""
    scene = workspace(window).scene
    scene.set_markup_visible(not scene.show_markup)
    window.action_registry.set_checked("showMarkup", scene.show_markup)


def current_comment(window: LecternWindow) -> Any | None:
    """The comment whose marker is selected, else the slide's only or first one."""
    slides = window.presentation.slides
    index = current_slide(window)
    comments = slides[index].comments if index < len(slides) else []
    for marker in workspace(window).scene.get_comment_markers():
        if marker.isSelected() and marker.comment in comments:
            return marker.comment
    if not comments:
        window.show_status_message(safe_tr("此幻灯片上没有批注"))
        return None
    return comments[0]


def edit_comment(window: LecternWindow) -> Any:
    comment = current_comment(window)
    if comment is None:
        return None
    text, ok = QInputDialog.getMultiLineText(
        window, safe_tr("编辑批注"), safe_tr("批注内容(&C):"), comment.text
    )
    if not ok or not text.strip() or text == comment.text:
        return None
    return window.run_command(
        "lectern.comment.edit",
        {"slide": current_slide(window), "comment_id": comment.id, "text": text.strip()},
    )


def delete_comment(window: LecternWindow) -> Any:
    comment = current_comment(window)
    if comment is None:
        return None
    return window.run_command(
        "lectern.comment.delete", {"slide": current_slide(window), "comment_id": comment.id}
    )


def delete_all_comments(window: LecternWindow, slide: int | None = None) -> Any:
    """Delete the comments of ``slide``, or of the whole presentation."""
    result = window.run_command("lectern.comment.delete_all", {"slide": slide})
    if result is not None and result.ok and not result.data["deleted"]:
        where = "此演示文稿中没有批注" if slide is None else "此幻灯片上没有批注"
        window.show_status_message(safe_tr(where))
    return result


def build_comment_delete_menu(window: LecternWindow) -> QMenu:
    """The arrow of Delete: this comment, the slide's or every one."""
    menu = QMenu(window)
    add_item(menu, "删除批注", lambda: delete_comment(window))
    add_item(
        menu,
        "删除此幻灯片中的所有批注",
        lambda: delete_all_comments(window, current_slide(window)),
    )
    add_item(menu, "删除此演示文稿中的所有批注", lambda: delete_all_comments(window))
    return menu


def go_to_comment(window: LecternWindow, direction: int) -> None:
    if window.presentation_view.navigate_comment(direction) is None:
        window.show_status_message(safe_tr("此演示文稿中没有批注"))


# -- Simplified and Traditional Chinese ------------------------------------------------


def convert_chinese(window: LecternWindow, to: str, everything: bool = False) -> Any:
    """Convert the selected shapes, or the whole deck when nothing is selected."""
    ids = [] if everything else [s.id for s in window.lectern_commands.selected_shapes()]
    params: dict[str, Any] = {"to": to}
    if ids:
        params.update(slide=current_slide(window), shape_ids=ids)
    result = window.run_command("lectern.text.convert_chinese", params)
    reselect(window, ids)
    if result is not None and result.ok:
        window.show_status_message(safe_tr("已转换 {0} 处文字").format(result.data["changed"]))
    return result


def build_convert_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    for label, to, everything in (
        ("将所选内容转换为繁体中文", "traditional", False),
        ("将所选内容转换为简体中文", "simplified", False),
        ("将整个演示文稿转换为繁体中文", "traditional", True),
        ("将整个演示文稿转换为简体中文", "simplified", True),
    ):
        add_item(menu, label, lambda t=to, e=everything: convert_chinese(window, t, e))
    return menu


# -- Compare ---------------------------------------------------------------------------

_KINDS = {
    cmp.SLIDE_ADDED: "添加了幻灯片: {0}",
    cmp.SLIDE_REMOVED: "删除了幻灯片: {0}",
    cmp.SHAPE_ADDED: "添加了对象: {0}",
    cmp.SHAPE_REMOVED: "删除了对象: {0}",
    cmp.SHAPE_CHANGED: "更改了对象: {0}",
    cmp.NOTES_CHANGED: "更改了备注",
}


class RevisionsPane(QDialog):
    """The changes another copy of the deck holds: accept or reject them one by one."""

    def __init__(self, window: LecternWindow, theirs: Any, changes: list[cmp.Change]) -> None:
        super().__init__(window, Qt.WindowType.Tool)
        self.window_ = window
        self.media: dict[str, bytes] = dict(theirs.props.get("_media_map", {}))
        self.changes = changes
        self.list = QListWidget(self)
        self.detail = QLabel(self)
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.btn_accept, self.btn_reject = QPushButton(self), QPushButton(self)
        self.btn_all, self.btn_reject_all = QPushButton(self), QPushButton(self)
        self.btn_accept.clicked.connect(lambda: self.accept_current())
        self.btn_reject.clicked.connect(lambda: self.reject_current())
        self.btn_all.clicked.connect(lambda: self.accept_all())
        self.btn_reject_all.clicked.connect(lambda: self.reject_all())
        buttons = QHBoxLayout()
        self.buttons = (self.btn_accept, self.btn_reject, self.btn_all, self.btn_reject_all)
        for button in self.buttons:
            buttons.addWidget(button)
        root = QVBoxLayout(self)
        root.addWidget(self.list, 1)
        root.addWidget(self.detail)
        root.addLayout(buttons)
        self.list.currentRowChanged.connect(lambda _r: self._show_current())
        self.resize(360, 420)
        self.retranslate_ui()
        self.refresh()

    def _slide_number(self, change: cmp.Change) -> int:
        ids = [s.id for s in self.window_.presentation.slides]
        return ids.index(change.slide_id) + 1 if change.slide_id in ids else 0

    def label(self, change: cmp.Change) -> str:
        what = safe_tr(_KINDS[change.kind]).format(change.name or safe_tr("无标题"))
        number = self._slide_number(change)
        return f"{safe_tr('幻灯片 {0}').format(number)} - {what}" if number else what

    def refresh(self, row: int = 0) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for change in self.changes:
            QListWidgetItem(self.label(change), self.list)
        self.list.blockSignals(False)
        if self.changes:
            self.list.setCurrentRow(max(0, min(row, len(self.changes) - 1)))
        self._show_current()
        sync_compare_actions(self.window_)

    def current(self) -> cmp.Change | None:
        row = self.list.currentRow()
        return self.changes[row] if 0 <= row < len(self.changes) else None

    def _show_current(self) -> None:
        change = self.current()
        for button in self.buttons:
            button.setEnabled(change is not None)
        if change is None:
            self.detail.setText(safe_tr("没有更多修订"))
            return
        number = self._slide_number(change)
        if number:
            workspace(self.window_).set_current_slide_index(number - 1)
        if change.shape_id:
            workspace(self.window_).scene.clearSelection()
            reselect(self.window_, [change.shape_id])
        parts = []
        if change.before != change.after:
            parts = [
                safe_tr("原文: {0}").format(change.before[:200] or "-"),
                safe_tr("修订: {0}").format(change.after[:200] or "-"),
            ]
        self.detail.setText("\n".join(parts))

    def step(self, delta: int) -> None:
        if self.changes:
            self.list.setCurrentRow((self.list.currentRow() + delta) % len(self.changes))

    def _apply(self, changes: list[cmp.Change]) -> bool:
        """Make the changes as one undo step."""
        window = self.window_
        window.flush_pending_edits()
        done = [cmp.apply_change(window.presentation, c, self.media) for c in changes]
        if any(done):
            window.history.note_edit("mixed", safe_tr("接受修订"), origin=window)
            window.refresh_after_external_change()
            window.set_modified(True)
        if not all(done):
            window.show_status_message(safe_tr("要更改的对象已不存在"))
        return any(done)

    def accept_current(self) -> None:
        change, row = self.current(), self.list.currentRow()
        if change is not None:
            self.changes.remove(change)
            self._apply([change])
            self.refresh(row)

    def reject_current(self) -> None:
        change, row = self.current(), self.list.currentRow()
        if change is not None:
            self.changes.remove(change)
            self.refresh(row)

    def accept_all(self) -> None:
        # Slides go last, so the positions of added ones still fit.
        order = sorted(self.changes, key=lambda c: c.kind in (cmp.SLIDE_ADDED, cmp.SLIDE_REMOVED))
        self.changes = []
        self._apply(order)
        self.refresh()

    def reject_all(self) -> None:
        self.changes = []
        self.refresh()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self.window_._revisions_pane = None
        super().closeEvent(event)
        if is_alive(self.window_):
            sync_compare_actions(self.window_)
        self.deleteLater()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("修订"))
        self.btn_accept.setText(safe_tr("接受(&A)"))
        self.btn_reject.setText(safe_tr("拒绝(&R)"))
        self.btn_all.setText(safe_tr("全部接受(&L)"))
        self.btn_reject_all.setText(safe_tr("全部拒绝(&J)"))


def revisions(window: LecternWindow) -> RevisionsPane | None:
    pane = getattr(window, "_revisions_pane", None)
    return pane if pane is not None and is_alive(pane) else None


_COMPARE_ACTIONS = ("revAccept", "revReject", "revPrevious", "revNext", "revPane", "revEnd")


def sync_compare_actions(window: LecternWindow) -> None:
    """Accept, Reject, Previous and Next work only while a comparison is open."""
    pane = revisions(window)
    for aid in _COMPARE_ACTIONS:
        act = window.action_registry.get_action(aid)
        if act is not None:
            act.setEnabled(pane is not None and (bool(pane.changes) or aid in _COMPARE_ACTIONS[4:]))


def compare_with(window: LecternWindow, path: str | None = None) -> RevisionsPane | None:
    """Review > Compare: list what another copy of this deck changed."""
    from atboffice.modules.presentation.io.adapters import read_presentation

    if path is None:
        path, _ = QFileDialog.getOpenFileName(
            window, safe_tr("选择要与当前演示文稿合并的文件"), "", window.get_file_filter()
        )
    if not path:
        return None
    try:
        theirs = read_presentation(Path(path)).model
    except Exception as exc:
        logger.exception("Could not read %s to compare", path)
        QMessageBox.warning(
            window,
            safe_tr("比较"),
            safe_tr("无法打开“{0}”: {1}").format(Path(path).name, str(exc)),
        )
        return None
    window.flush_pending_edits()
    changes = cmp.compare(window.presentation, theirs)
    old = revisions(window)
    if old is not None:
        old.close()
    if not changes:
        window.show_status_message(safe_tr("两个演示文稿之间没有差异"))
        sync_compare_actions(window)
        return None
    pane = RevisionsPane(window, theirs, changes)
    window._revisions_pane = pane
    window.presentation_view.presentation_loaded.connect(
        lambda pres, p=pane: _close_for_other_deck(window, p)
    )
    pane.show()
    sync_compare_actions(window)
    return pane


def _close_for_other_deck(window: LecternWindow, pane: RevisionsPane) -> None:
    """Undo reloads the deck and keeps the pane; opening another file closes it."""
    if is_alive(pane) and not window.history.recorder.restoring:
        pane.close()


def with_revisions(window: LecternWindow, act: str) -> None:
    pane = revisions(window)
    if pane is None:
        window.show_status_message(safe_tr("请先使用“比较”"))
        return
    {
        "accept": pane.accept_current,
        "reject": pane.reject_current,
        "previous": lambda: pane.step(-1),
        "next": lambda: pane.step(1),
        "pane": lambda: pane.setVisible(not pane.isVisible()),
        "end": pane.close,
    }[act]()


def build_accept_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    pane = revisions(window)
    on = pane is not None and bool(pane.changes)
    add_item(menu, "接受修订(&A)", lambda: with_revisions(window, "accept"), enabled=on)
    add_item(
        menu,
        "接受对当前演示文稿所做的所有更改(&P)",
        lambda: pane.accept_all() if pane is not None else None,
        enabled=on,
    )
    return menu


def build_reject_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    pane = revisions(window)
    on = pane is not None and bool(pane.changes)
    add_item(menu, "拒绝修订(&R)", lambda: with_revisions(window, "reject"), enabled=on)
    add_item(
        menu,
        "拒绝对当前演示文稿所做的所有更改(&P)",
        lambda: pane.reject_all() if pane is not None else None,
        enabled=on,
    )
    return menu


# -- registration ----------------------------------------------------------------------


def install_review_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, tip, icon, run in (
        ("commentEdit", "编辑批注", "编辑所选批注", "editText", lambda: edit_comment(window)),
        ("commentDelete", "删除批注", "删除所选批注", "delete", lambda: delete_comment(window)),
        (
            "commentPrevious",
            "上一条",
            "定位到上一条批注",
            "prevChange",
            lambda: go_to_comment(window, -1),
        ),
        (
            "commentNext",
            "下一条",
            "定位到下一条批注",
            "nextChange",
            lambda: go_to_comment(window, 1),
        ),
        (
            "toTraditional",
            "简转繁",
            "将所选文字转换为繁体中文",
            "language",
            lambda: convert_chinese(window, "traditional"),
        ),
        (
            "toSimplified",
            "繁转简",
            "将所选文字转换为简体中文",
            "language",
            lambda: convert_chinese(window, "simplified"),
        ),
        (
            "compareDeck",
            "比较",
            "将另一演示文稿与当前演示文稿进行比较和合并",
            "compare",
            lambda: compare_with(window),
        ),
        ("revAccept", "接受", "接受当前修订", "accept", lambda: with_revisions(window, "accept")),
        ("revReject", "拒绝", "拒绝当前修订", "reject", lambda: with_revisions(window, "reject")),
        (
            "revPrevious",
            "上一处修订",
            "定位到上一处修订",
            "prevChange",
            lambda: with_revisions(window, "previous"),
        ),
        (
            "revNext",
            "下一处修订",
            "定位到下一处修订",
            "nextChange",
            lambda: with_revisions(window, "next"),
        ),
        (
            "revPane",
            "审阅窗格",
            "显示或隐藏审阅窗格",
            "reviewingPane",
            lambda: with_revisions(window, "pane"),
        ),
        (
            "revEnd",
            "结束审阅",
            "结束审阅，保留已接受的修订",
            "close",
            lambda: with_revisions(window, "end"),
        ),
    ):
        register(window, aid, label, run, tip=tip, icon=get_office_icon(icon))
    register(
        window,
        "showMarkup",
        "显示标记",
        lambda: toggle_markup(window),
        tip="显示或隐藏批注标记",
        checkable=True,
        icon=get_office_icon("showMarks"),
    )
    window.action_registry.set_checked("showMarkup", True)
    register_menu(
        window, "convertChinese", "简繁转换", build_convert_menu, tip="在简体中文和繁体中文之间转换"
    )
    sync_compare_actions(window)
