# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint 2010 P0 commands of Lectern: sections, effects, show setup, view tools (#805-#808).

- Home > Slides > Section, Design > Themes > Effects.
- View > Show > Grid Settings, View > Window > New Window and Move Split.
- Slide Show > Custom Slide Show, Record Slide Show, Show Media Controls, Resolution, Show On.
- File > Save & Send, and the spelling and language fields of the status bar.

Changes to the deck run through ``lectern.*`` commands; what belongs to this machine
(grid, screen) is a saved option or a show setting that is not written to the file.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QLabel,
    QMenu,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.action_registry import ActionSpec
from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.modules.presentation.models.deck_lists import section_index_of
from atboffice.modules.presentation.models.theme_effects import THEME_EFFECTS, current_effects_key
from atboffice.modules.presentation.options import (
    LECTERN_OPTIONS_KEY,
    lectern_options,
    saved_lectern_options,
)
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.lectern_window_ops import new_window

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

logger = logging.getLogger(__name__)

RESOLUTIONS = ("640x480", "800x600", "1024x768", "1280x720", "1280x1024", "1920x1080", "3840x2160")

#: File > Save & Send. "-" is a separator.
SAVE_AND_SEND_ITEMS = ("save_as", "export_pdf")


def register(
    window: LecternWindow, aid: str, label: str, handler: Callable[[], Any], **spec: Any
) -> QAction | None:
    """Register action ``aid`` (unless it exists), bind ``handler`` and return the action."""
    reg = window.action_registry
    if reg.get_spec(aid) is None:
        reg.register_action(ActionSpec(id=aid, label=label, **spec), parent=window)
    reg.set_handler(aid, handler)
    return reg.get_action(aid)


def register_menu(
    window: LecternWindow, aid: str, label: str, build: Callable[[Any], QMenu], **spec: Any
) -> QAction | None:
    """An action that opens the menu ``build`` makes, at the mouse when run on its own."""

    def popup() -> None:
        from PySide6.QtGui import QCursor

        build(window).exec(QCursor.pos())

    return register(window, aid, label, popup, is_drop=True, **spec)


def add_item(
    menu: QMenu,
    label: str,
    run: Callable[[], Any],
    *,
    checked: bool | None = None,
    enabled: bool = True,
) -> QAction:
    """Add an entry; ``label`` is Chinese source text."""
    act = menu.addAction(safe_tr(label))
    if checked is not None:
        act.setCheckable(True)
        act.setChecked(checked)
    act.setEnabled(enabled)
    act.triggered.connect(lambda _c=False: run())
    return act


def workspace(window: LecternWindow) -> Any:
    return window.presentation_view.workspace


def current_slide(window: LecternWindow) -> int:
    return int(workspace(window).current_slide_index or 0)


# -- Home > Slides > Section -----------------------------------------------------------


def add_section(window: LecternWindow) -> Any:
    name, ok = QInputDialog.getText(
        window, safe_tr("新增节"), safe_tr("节名称(&S):"), text=safe_tr("无标题节")
    )
    if not ok or not name.strip():
        return None
    return window.run_command(
        "lectern.section.add", {"slide": current_slide(window), "name": name.strip()}
    )


def rename_section(window: LecternWindow) -> Any:
    index = section_index_of(window.presentation, current_slide(window))
    if index is None:
        return None
    old = window.presentation.sections[index].name
    name, ok = QInputDialog.getText(window, safe_tr("重命名节"), safe_tr("节名称(&S):"), text=old)
    if not ok or not name.strip() or name.strip() == old:
        return None
    return window.run_command("lectern.section.rename", {"section": index, "name": name.strip()})


def remove_section(window: LecternWindow, everything: bool = False) -> Any:
    index = section_index_of(window.presentation, current_slide(window))
    if index is None:
        return None
    return window.run_command("lectern.section.remove", {} if everything else {"section": index})


def go_to_section(window: LecternWindow, index: int) -> None:
    ids = [s.id for s in window.presentation.slides]
    first = next(iter(window.presentation.sections[index].slides), None)
    if first in ids:
        workspace(window).set_current_slide_index(ids.index(first))


def build_section_menu(window: LecternWindow) -> QMenu:
    """Section: add, rename and remove, then the sections to jump to."""
    menu = QMenu(window)
    pres = window.presentation
    here = section_index_of(pres, current_slide(window))
    has = here is not None
    add_item(menu, "新增节(&A)", lambda: add_section(window), enabled=bool(pres.slides))
    add_item(menu, "重命名节(&R)", lambda: rename_section(window), enabled=has)
    add_item(menu, "删除节(&E)", lambda: remove_section(window), enabled=has)
    add_item(menu, "删除所有节(&M)", lambda: remove_section(window, True), enabled=has)
    if pres.sections:
        menu.addSeparator()
    for i, section in enumerate(pres.sections):
        act = menu.addAction(f"{section.name} ({len(section.slides)})".replace("&", "&&"))
        act.setCheckable(True)
        act.setChecked(i == here)
        act.setEnabled(bool(section.slides))
        act.triggered.connect(lambda _c=False, n=i: go_to_section(window, n))
    return menu


# -- Design > Themes > Effects ---------------------------------------------------------


def build_effects_menu(window: LecternWindow) -> QMenu:
    """The theme's effect sets; the one the current design uses is checked."""
    menu = QMenu(window)
    pres = window.presentation
    index = current_slide(window)
    slide = pres.slides[index] if pres.slides else None
    used = current_effects_key(pres.get_design_for_slide(slide))
    for key, (name, _styles) in THEME_EFFECTS.items():
        add_item(
            menu,
            name,
            lambda k=key: window.run_command(
                "lectern.design.set_effects", {"effects": k, "slide": index}
            ),
            checked=key == used,
            enabled=slide is not None,
        )
    return menu


# -- View > Show > Grid Settings -------------------------------------------------------


def _show_grid_check(window: LecternWindow) -> None:
    window.action_registry.set_checked("showGrid", bool(workspace(window).show_grid))


def apply_grid_options(window: LecternWindow) -> None:
    workspace(window).set_grid_options(lectern_options())
    _show_grid_check(window)


def open_grid_settings(window: LecternWindow) -> bool:
    from atboffice.core.settings import AppSettings
    from atboffice.modules.presentation.dialogs.grid_settings_dialog import GridSettingsDialog

    options = lectern_options()
    options["show_grid"] = bool(workspace(window).show_grid)
    dialog = GridSettingsDialog(options, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    saved = {**saved_lectern_options(), **dialog.values()}
    AppSettings.get_instance().set_value(LECTERN_OPTIONS_KEY, saved)
    apply_grid_options(window)
    return True


# -- View > Window > Move Split --------------------------------------------------------


class SplitMover(QObject):
    """Moves the pane dividers with the arrow keys until Enter, Esc or a click."""

    STEP = 12

    def __init__(self, window: LecternWindow) -> None:
        super().__init__(window)
        self.window = window
        ws = workspace(window)
        self.columns: QSplitter = ws.main_splitter
        self.rows: QSplitter = ws.center_splitter
        self.before = (self.columns.sizes(), self.rows.sizes())
        self.active = True
        app = QGuiApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        window.setCursor(Qt.CursorShape.SizeAllCursor)
        window.show_status_message(safe_tr("用方向键移动窗格分隔线，按 Enter 键完成"), 0)

    @staticmethod
    def _shift(splitter: QSplitter, delta: int) -> None:
        sizes = splitter.sizes()
        if len(sizes) > 1:
            delta = max(-sizes[0], min(delta, sizes[1]))
            splitter.setSizes([sizes[0] + delta, sizes[1] - delta, *sizes[2:]])

    def finish(self, keep: bool = True) -> None:
        if not self.active:
            return
        self.active = False
        app = QGuiApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        if not keep:
            self.columns.setSizes(self.before[0])
            self.rows.setSizes(self.before[1])
        self.window.unsetCursor()
        self.window.show_status_message("", 1)
        self.deleteLater()

    def eventFilter(self, _obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if not is_alive(self.window):
            return False
        if event.type() == QEvent.Type.MouseButtonPress:
            self.finish()
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if event.type() != QEvent.Type.KeyPress:
            return False
        key = event.key()  # type: ignore[attr-defined]
        moves = {
            Qt.Key.Key_Left: (self.columns, -self.STEP),
            Qt.Key.Key_Right: (self.columns, self.STEP),
            Qt.Key.Key_Up: (self.rows, -self.STEP),
            Qt.Key.Key_Down: (self.rows, self.STEP),
        }
        if key in moves:
            self._shift(*moves[key])
        elif key == Qt.Key.Key_Escape:
            self.finish(keep=False)
        else:
            self.finish()
        return True


def move_split(window: LecternWindow) -> SplitMover:
    """View > Window > Move Split."""
    if window.presentation_view.view_mode != "normal":
        window.set_view_mode("normal")
    return SplitMover(window)


# -- Slide Show ------------------------------------------------------------------------


def _run_custom_show(window: LecternWindow, name: str) -> None:
    """Run one custom show now without changing what Set Up Show says."""
    show = window.presentation.show
    before = show.custom_show
    show.custom_show = name
    try:
        # The order is read when the show opens.
        window.start_slideshow()
    finally:
        show.custom_show = before


def open_custom_shows(window: LecternWindow) -> None:
    from atboffice.modules.presentation.dialogs.custom_show_dialog import CustomShowsDialog

    dialog = CustomShowsDialog(window.presentation, window.run_command, window)
    dialog.exec()
    if dialog.show_name:
        _run_custom_show(window, dialog.show_name)


def build_custom_show_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    for show in window.presentation.custom_shows:
        act = menu.addAction(show.name.replace("&", "&&"))
        act.setEnabled(bool(show.slides))
        act.triggered.connect(lambda _c=False, n=show.name: _run_custom_show(window, n))
    if window.presentation.custom_shows:
        menu.addSeparator()
    add_item(menu, "自定义放映(&W)...", lambda: open_custom_shows(window))
    return menu


class RecordShowDialog(QDialog):
    """What to record: slide and animation timings, and narration when there is a microphone."""

    def __init__(self, parent: QWidget | None, microphone: bool) -> None:
        super().__init__(parent)
        self.intro = QLabel(self)
        self.timings = QCheckBox(self)
        self.timings.setChecked(True)
        self.narration = QCheckBox(self)
        self.narration.setChecked(microphone)
        self.narration.setEnabled(microphone)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        for box in (self.timings, self.narration):
            box.toggled.connect(lambda _on: self._sync())
        root = QVBoxLayout(self)
        for widget in (self.intro, self.timings, self.narration, self.buttons):
            root.addWidget(widget)
        self.retranslate_ui()

    def _sync(self) -> None:
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(self.timings.isChecked() or self.narration.isChecked())

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("录制幻灯片演示"))
        self.intro.setText(safe_tr("开始录制之前选择想要录制的内容。"))
        self.timings.setText(safe_tr("幻灯片和动画计时(&T)"))
        self.narration.setText(safe_tr("旁白(&N)"))
        self.narration.setToolTip(
            "" if self.narration.isEnabled() else safe_tr("没有找到麦克风，无法录制旁白")
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(safe_tr("开始录制(&R)"))


def record_show(window: LecternWindow, from_current: bool = False) -> Any:
    """Run the show and keep each slide's time and narration."""
    from atboffice.modules.presentation.slideshow import narration

    dialog = RecordShowDialog(window, narration.microphone_available())
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    pres = window.presentation
    keep_timings, with_sound = dialog.timings.isChecked(), dialog.narration.isChecked()
    ask = {} if keep_timings else {"ask_keep": lambda _ms: False}
    timer = workspace(window).start_rehearsal(fullscreen=True, from_current=from_current, **ask)
    if timer is None:
        return None
    timer.timings_saved.connect(lambda _t: window.set_modified(True))
    if with_sound:
        show = timer.show_view
        recorder = narration.NarrationRecorder(window)
        recorder.start(show.current_slide_index)
        show.slideChanged.connect(recorder.start)

        def keep(sounds: dict[int, bytes]) -> None:
            if window.presentation is not pres or not is_alive(window):
                return
            for index, data in sounds.items():
                if index < len(pres.slides):
                    narration.add_narration(pres, index, data)
            if sounds:
                window.refresh_after_external_change()
                window.set_modified(True)
            if recorder.error:
                window.show_status_message(safe_tr("无法录制旁白：{0}").format(recorder.error))
            recorder.deleteLater()

        show.showEnded.connect(lambda: recorder.finish(keep))
    return timer


def clear_recording(window: LecternWindow, what: str, everything: bool) -> None:
    """Record > Clear: the timings or the narration of this slide or of all of them."""
    from atboffice.modules.presentation.slideshow.narration import clear_narration

    pres = window.presentation
    indexes = list(range(len(pres.slides))) if everything else [current_slide(window)]
    if what == "narration":
        clear_narration(pres, indexes)
    else:
        for i in indexes:
            if pres.slides[i].transition is not None:
                pres.slides[i].transition.after = None
    window.refresh_after_external_change()
    window.set_modified(True)


def build_record_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    add_item(menu, "从头开始录制(&S)...", lambda: record_show(window))
    add_item(menu, "从当前幻灯片开始录制(&R)...", lambda: record_show(window, True))
    clear = menu.addMenu(safe_tr("清除(&C)"))
    for label, what, everything in (
        ("清除当前幻灯片中的计时", "timings", False),
        ("清除所有幻灯片中的计时", "timings", True),
        ("清除当前幻灯片中的旁白", "narration", False),
        ("清除所有幻灯片中的旁白", "narration", True),
    ):
        add_item(clear, label, lambda w=what, a=everything: clear_recording(window, w, a))
    return menu


def set_show_option(window: LecternWindow, **values: Any) -> Any:
    result = window.run_command("lectern.show.set_options", values, refresh=False)
    sync_show_actions(window)
    return result


def sync_show_actions(window: LecternWindow) -> None:
    """Show the deck's state on the Show Media Controls check box."""
    window.action_registry.set_checked(
        "slideshow_media_controls", bool(window.presentation.show.show_media_controls)
    )


def build_resolution_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    used = window.presentation.show.resolution
    options = [("使用当前分辨率", ""), *((r.replace("x", " x "), r) for r in RESOLUTIONS)]
    for label, value in options:
        add_item(
            menu,
            label,
            lambda v=value: set_show_option(window, resolution=v),
            checked=value == used,
        )
    return menu


def build_monitor_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    used = window.presentation.show.monitor
    names = [s.name() for s in QGuiApplication.screens()]
    add_item(
        menu,
        "自动",
        lambda: set_show_option(window, monitor=""),
        checked=not used or used not in names,
    )
    for i, name in enumerate(names, start=1):
        act = menu.addAction(safe_tr("监视器 {0}").format(i) + f" ({name})")
        act.setCheckable(True)
        act.setChecked(name == used)
        act.triggered.connect(lambda _c=False, n=name: set_show_option(window, monitor=n))
    return menu


# -- File > Save & Send ----------------------------------------------------------------


def save_and_send_menu(window: LecternWindow) -> QMenu:
    """Export as PDF or save as another file type."""
    menu = QMenu(window)
    for aid in SAVE_AND_SEND_ITEMS:
        act = window.action_registry.get_action(aid)
        if act is not None:
            menu.addAction(act)
    return menu


# -- status bar: spelling and language -------------------------------------------------


class ProofingStatus(QObject):
    """Keeps the status bar's spelling and language fields up to date.

    The deck is checked a moment after the last edit, not on every keystroke.
    """

    DELAY_MS = 1200

    def __init__(self, window: LecternWindow) -> None:
        super().__init__(window)
        self.window = window
        bar = window.status_bar
        self.spelling = bar.add_field(
            "spelling",
            min_width=60,
            on_click=lambda: window.action_registry.trigger_action("spelling"),
            tooltip="拼写检查 (F7)",
        )
        self.language = bar.add_field(
            "lang",
            min_width=60,
            on_click=lambda: window.action_registry.trigger_action("tools_language"),
            tooltip="单击选择语言",
        )
        bar.removeWidget(bar.lbl_message)
        bar.addWidget(bar.lbl_message, 1)
        bar.lbl_message.show()
        self._errors: bool | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.DELAY_MS)
        self._timer.timeout.connect(self.check)
        view = window.presentation_view
        view.presentation_loaded.connect(lambda _p: self.schedule())
        view.workspace.content_edited.connect(lambda _k: self.schedule())
        view.workspace.slide_changed.connect(lambda _i: self.refresh())
        view.workspace.scene.selectionChanged.connect(self.refresh)
        self.refresh()
        self.schedule()

    def schedule(self) -> None:
        self._timer.start()

    def check(self) -> None:
        """Look for the first misspelled word of the deck."""
        from atboffice.modules.presentation.tools.spelling import PresentationSpellChecker
        from atboffice.modules.writer.spell import SpellEngine

        options = lectern_options()
        try:
            checker = PresentationSpellChecker(
                self.window.presentation,
                SpellEngine.get_instance(),
                0,
                ignore_uppercase=bool(options["ignore_uppercase"]),
                ignore_numbers=bool(options["ignore_numbers"]),
            )
            self._errors = checker.next_issue() is not None
        except Exception:
            logger.exception("Could not check the spelling for the status bar")
            self._errors = None
        self.refresh()

    def language_code(self) -> str:
        """The proofing language of the selected text, else of the slide, else the app's."""
        try:
            shapes = [
                it.model
                for it in workspace(self.window).scene.selectedItems()
                if getattr(it, "model", None) is not None
            ]
        except RuntimeError:
            logger.debug("The scene is going away", exc_info=True)
            shapes = []
        slides = self.window.presentation.slides
        index = current_slide(self.window)
        shapes += slides[index].shapes if index < len(slides) else []
        for shape in shapes:
            for para in shape.text.paragraphs if shape.text else []:
                for run in para.runs:
                    if run.lang and run.text.strip():
                        return str(run.lang)
        return str(get_i18n_manager().current_locale)

    def refresh(self) -> None:
        from atboffice.ui.shell.lectern_commands import LANGUAGES

        if not is_alive(self.window):
            return
        word = safe_tr("拼写检查")
        state = {None: "", False: safe_tr("无错误"), True: safe_tr("有错误")}[self._errors]
        self.spelling.setText(f"{word} {state}".strip())
        self.spelling.setAccessibleName(self.spelling.text())
        code = self.language_code()
        names = {c.casefold(): safe_tr(name) for name, c in LANGUAGES}
        self.language.setText(names.get(code.casefold(), code))
        self.language.setAccessibleName(f"{safe_tr('语言')} {self.language.text()}")


# -- registration ----------------------------------------------------------------------


def install_deck_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    register_menu(window, "sectionMenu", "节", build_section_menu, tip="将幻灯片组织到节中")
    register_menu(window, "themeEffects", "效果", build_effects_menu, tip="更改当前主题的效果")
    register(
        window,
        "gridSettings",
        "网格设置...",
        lambda: open_grid_settings(window),
        tip="设置网格间距、对齐方式和参考线",
    )
    register(
        window,
        "newWindow",
        "新建窗口",
        lambda: new_window(window),
        tip="打开一个包含当前演示文稿的新窗口",
        icon=get_office_icon("newWindow"),
    )
    register(
        window,
        "moveSplit",
        "移动拆分",
        lambda: move_split(window),
        tip="用方向键移动窗口中各窗格之间的分隔线",
    )
    register_menu(
        window,
        "customShows",
        "自定义幻灯片放映",
        build_custom_show_menu,
        tip="创建或播放自定义幻灯片放映",
    )
    register(
        window,
        "recordFromBeginning",
        "从头开始录制...",
        lambda: record_show(window),
        tip="录制幻灯片计时和旁白",
    )
    register(
        window,
        "slideshow_media_controls",
        "显示媒体控件",
        lambda: set_show_option(
            window, show_media_controls=not window.presentation.show.show_media_controls
        ),
        tip="放映时在音频和视频剪辑上显示播放控件",
        checkable=True,
    )
    register_menu(
        window, "showResolution", "分辨率:", build_resolution_menu, tip="选择幻灯片放映的分辨率"
    )
    register_menu(
        window, "showOnMonitor", "显示位置:", build_monitor_menu, tip="选择放映幻灯片的监视器"
    )
    act = register(
        window,
        "saveAndSend",
        "保存并发送",
        lambda: None,
        tip="将文档另存为 PDF 或其他文件类型",
        icon=get_office_icon("export_pdf"),
    )
    if act is not None and act.menu() is None:
        act.setMenu(save_and_send_menu(window))
    sync_show_actions(window)
    window.presentation_view.presentation_loaded.connect(lambda _p: sync_show_actions(window))
    apply_grid_options(window)
    window.proofing_status = ProofingStatus(window)
