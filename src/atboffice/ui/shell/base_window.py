# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Base window class providing document lifecycle, dirty tracking, theme, and prompts."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
    QShowEvent,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QWidget,
)

from atboffice.core.fault_guard import is_alive, safe_single_shot
from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.core.undo import UndoService
from atboffice.model.crypto import ENCRYPTABLE_SUFFIXES
from atboffice.ui.components.toolbar import OfficeToolBar
from atboffice.ui.styles.luna_2003 import (
    apply_luna_theme,
    read_saved_theme_and_style,
    resolve_theme_and_style,
)

logger = logging.getLogger(__name__)


def is_developer_checkout() -> bool:
    """Whether this copy runs from a source checkout that has the corpus fetch script.

    Only developers have the test corpora and ``scripts/fetch_corpora.py``; users of an
    installed build never see messages about them.
    """
    root = Path(__file__).resolve().parents[4]
    return (root / "scripts" / "fetch_corpora.py").is_file()


class UnsupportedSaveFormatError(ValueError):
    """Raised by ``do_save`` when the editor cannot serialize the requested format."""

    def __init__(self, suffix: str) -> None:
        self.suffix = suffix
        super().__init__(
            safe_tr("不支持保存为“{suffix}”格式，请选择“另存为”中列出的格式。").format(
                suffix=suffix or safe_tr("无扩展名")
            )
        )


class FileOpenCancelled(Exception):
    """Raised when user cleanly cancels file opening (e.g. password dialog)."""


class FileOpenWarningHandled(Exception):
    """Raised when an informative message or rejection was already displayed to the user."""


class BaseOfficeWindow(QMainWindow):
    """Universal office window base class with document lifecycle and dirty tracking."""

    window_closed = Signal(QMainWindow)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.current_file_path: Path | None = None
        # Why the last open_file() call failed: "unsaved", "corpus", "missing",
        # "already_open", "cancelled", "rejected" or "unreadable"; None after a success.
        self.last_open_failure: str | None = None
        self.active_template: Any | None = None
        self._is_modified: bool = False
        self._in_close_event: bool = False
        self._is_closed: bool = False
        self._owned_timers: list[QTimer] = []
        # Documents dropped on any window open; pictures dropped on an editor insert.
        self.setAcceptDrops(True)
        self.current_theme: str = "apple"
        self.current_style: str = "classic"
        try:
            from atboffice.core.settings import get_app_settings

            self.current_theme, self.current_style = read_saved_theme_and_style(get_app_settings())
        except Exception:
            self.current_theme = "apple"
            self.current_style = "classic"
        self._session: Any | None = None
        self._bound_undo_service: UndoService | None = None
        self._session_hook_remover: Any | None = None
        self._session_observer_remover: Any | None = None
        self._agent_indicator: Any | None = None
        self._ribbon_bar: Any | None = None
        self._ribbon_toolbar_host: Any | None = None
        self._classic_toolbar_visibility: dict[str, bool] = {}
        self.task_pane_dock: Any | None = None
        self.clipboard_pane: Any | None = None
        self._doc_props: Any | None = None
        self._restored_draft: Path | None = None
        self.context_pane_controller: Any | None = None
        self.command_search_box: Any | None = None
        self._document_metadata: Any | None = None
        # Password of the encrypted package currently open (in memory only).
        self._package_password: str | None = None
        self._pending_package_password: str | None = None
        # True while RecoveryService writes a draft: suppresses interactive prompts.
        self._is_autosaving: bool = False
        from atboffice.core.recovery_service import RecoveryService

        self.recovery_service: RecoveryService = RecoveryService(self)
        if not hasattr(self, "app_name"):
            self.app_name: str = "ATBOffice"
        if not hasattr(self, "app_type"):
            self.app_type: str = "generic"

        self.update_window_title()
        self.apply_theme(self.current_theme, self.current_style)
        try:
            get_i18n_manager().locale_changed.connect(self._on_locale_changed)
        except Exception:
            logger.debug("Could not follow language changes in this window", exc_info=True)
        self._start_recovery_service()

    # Native draft format for crash-recovery snapshots; ``None`` disables autosave.
    recovery_suffix: str | None = None

    def _start_recovery_service(self) -> None:
        """Start periodic crash-recovery autosave for editors that declare a draft format."""
        if self.recovery_suffix is None:
            return
        minutes = 10
        try:
            from atboffice.core.settings import get_app_settings

            minutes = int(get_app_settings().get_value("save/auto_save_interval", 10))
        except Exception as exc:
            logger.debug("Falling back to default autosave interval: %s", exc)
        minutes = min(max(minutes, 1), 60)
        self.recovery_service.start(minutes * 60 * 1000)

    _compat_confirmed: bool = False

    def confirm_compatibility_losses(self, losses: Any, target_name: str = "") -> bool:
        """Compatibility Checker for ``losses``; True when saving may proceed.

        Only ``notify`` losses are shown. Autosave never prompts, and a save already
        confirmed by :meth:`run_compatibility_check` is not asked again.
        """
        from atboffice.core.compat import coerce, notify_only

        if self._is_autosaving or self._compat_confirmed:
            return True
        shown = notify_only(coerce(losses))
        if not shown:
            return True
        from atboffice.ui.dialogs.compatibility_dialog import CompatibilityDialog

        dlg = CompatibilityDialog(shown, target_name or self.default_doc_name, parent=self)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def compat_model_losses(self) -> list[Any]:
        """Losses recorded while loading the document (subclass hook)."""
        return []

    def save_losses(self, target: Path) -> list[Any]:
        """Losses specific to saving into ``target``'s format (subclass hook)."""
        return []

    def run_compatibility_check(self, target: Path) -> bool:
        """Collect model + format losses for ``target`` and ask once before saving."""
        from atboffice.core.compat import coerce, macro_loss

        try:
            losses = (
                coerce(self.compat_model_losses())
                + macro_loss(self.current_file_path, target)
                + coerce(self.save_losses(target))
            )
        except Exception:
            logger.debug("Compatibility check failed for %s", target, exc_info=True)
            return True
        return self.confirm_compatibility_losses(losses, target.name)

    def recovery_snapshot(self) -> Callable[[Path], None] | None:
        """Copy the document for an autosave draft and return a writer for the copy.

        Runs on the UI thread. The returned callable runs on the recovery worker thread,
        so it may only touch the copy. Editors without snapshot support return None and
        the draft is serialized on the UI thread instead.
        """
        return None

    def recovery_encryptor(self, target_suffix: str) -> Callable[[bytes], bytes] | None:
        """Return a thread-safe function that encrypts draft bytes like the source file."""
        password = self._package_password
        if password is None or target_suffix.lower() not in ENCRYPTABLE_SUFFIXES:
            return None
        from atboffice.vfs.crypto import encrypt_package

        def encrypt(data: bytes) -> bytes:
            return encrypt_package(data, passcode=password)

        return encrypt

    def encrypt_saved_package(self, path: Path, target_suffix: str) -> None:
        """Re-encrypt a freshly written package with the password it was opened with."""
        if self._package_password is None:
            return
        if target_suffix.lower() not in ENCRYPTABLE_SUFFIXES:
            return
        from atboffice.vfs.crypto import encrypt_package

        path.write_bytes(encrypt_package(path.read_bytes(), passcode=self._package_password))

    def _on_locale_changed(self, _locale: str) -> None:
        """Handle dynamic language change and trigger retranslate_ui."""
        self.retranslate_ui()

    @property
    def is_modified(self) -> bool:
        """Return whether the current document has unsaved modifications."""
        return self._is_modified

    def set_modified(self, modified: bool) -> None:
        """Update document dirty status and window modified dot."""
        self._is_modified = modified
        if not modified:
            svc = self.undo_service()
            if svc is not None:
                svc.set_clean()
        self.setWindowModified(modified)
        self.update_window_title()

    def update_window_title(self) -> None:
        """Set window title according to active document and dirty placeholder."""
        if self.current_file_path is not None:
            title = f"{self.current_file_path.name} — {self.app_name} [*]"
        elif getattr(self, "active_template", None) is not None:
            tag = safe_tr("基于模板")
            tname = safe_tr(self.active_template.name)
            title = f"{self.default_doc_name} [{tag}: {tname}] — {self.app_name} [*]"
        else:
            title = f"{self.app_name} [*]"
        self.setWindowTitle(title)

    @property
    def ribbon_bar(self) -> Any | None:
        """Return the lazily created Paper 2016 RibbonBar, or None on classic themes."""
        return self._ribbon_bar

    def is_ribbon_mode(self) -> bool:
        """Return whether the window is currently using the Ribbon UI style."""
        return self.current_style == "ribbon"

    def build_ribbon_spec(self) -> Any | None:
        """Subclass hook returning the editor's declarative ``RibbonSpec``."""
        return None

    def connect_toolbar_toggle_actions(self) -> None:
        """Keep ``toolbar_modes`` in sync with Qt toolbar context menu and close events.

        ``QMainWindow.createPopupMenu()`` uses each toolbar's ``toggleViewAction()``,
        which toggles ``QToolBar.setVisible()`` directly without updating
        ``toolbar_modes``. Syncing ``triggered`` (and floating-toolbar ``user_closed``)
        into ``set_toolbar_mode()`` prevents subsequent ``update_context_toolbars()``
        refreshes from reverting the user's choice.
        """
        toolbars = getattr(self, "toolbars", None)
        set_mode = getattr(self, "set_toolbar_mode", None)
        if not isinstance(toolbars, dict) or not callable(set_mode):
            return
        for name, tb in toolbars.items():
            action = tb.toggleViewAction()
            action.triggered.connect(
                lambda checked=False, tb_name=name: self._on_user_toolbar_toggled(
                    tb_name, bool(checked)
                )
            )
            user_closed = getattr(tb, "user_closed", None)
            if user_closed is not None:
                user_closed.connect(
                    lambda tb_name=name: self._on_user_toolbar_toggled(tb_name, False)
                )

    def _on_user_toolbar_toggled(self, name: str, visible: bool) -> None:
        """Persist a user-initiated toolbar toggle into ``toolbar_modes``."""
        if getattr(self, "_is_closed", False):
            return
        set_mode = getattr(self, "set_toolbar_mode", None)
        if callable(set_mode):
            set_mode(name, visible)

    def _ensure_ribbon_file_actions(self) -> None:
        """Ensure Ribbon File menu actions (recent_files, file_exit) exist on ActionRegistry."""
        reg = getattr(self, "action_registry", None)
        if reg is None:
            return
        from atboffice.core.action_registry import ActionSpec
        from atboffice.ui.icons import get_office_icon

        if not reg.has_action("recent_files"):
            reg.register_action(
                ActionSpec(
                    id="recent_files",
                    label="最近使用的文件",
                    icon=get_office_icon("open"),
                    tip="打开最近使用的文档",
                    handler=lambda: None,
                ),
                parent=self,
            )
        if not reg.has_action("file_exit"):
            reg.register_action(
                ActionSpec(
                    id="file_exit",
                    label="退出(&x)",
                    icon=get_office_icon("exit"),
                    tip="退出应用程序。",
                    handler=self.close,
                ),
                parent=self,
            )

    def _sync_theme_chrome(self, theme_key: str, style_key: str | None = None) -> None:
        """Switch between classic/Paper toolbars and the lazily constructed Ribbon."""
        import sys

        from PySide6.QtCore import Qt

        color, ui_style = resolve_theme_and_style(
            theme_key,
            style_key if style_key is not None else self.current_style,
        )
        self._sync_task_pane_shortcut(ui_style == "ribbon")
        menu_bar = getattr(self, "menu_bar", None)
        if ui_style != "ribbon":
            if self._ribbon_bar is not None:
                self._ribbon_bar.set_search_widget(None)
            if self._ribbon_toolbar_host is not None:
                self._ribbon_toolbar_host.hide()
            if menu_bar is not None:
                if sys.platform != "darwin":
                    menu_bar.setVisible(True)
                box = getattr(self, "command_search_box", None)
                if box is not None:
                    box.setParent(menu_bar)
                    menu_bar.setCornerWidget(box, Qt.Corner.TopRightCorner)
                    box.show()
            if self._classic_toolbar_visibility:
                toolbars = getattr(self, "toolbars", {})
                for name, saved in self._classic_toolbar_visibility.items():
                    tb = toolbars.get(name)
                    if tb is not None:
                        tb.setVisible(saved)
                self._classic_toolbar_visibility.clear()
            return

        toolbars = getattr(self, "toolbars", None)
        reg = getattr(self, "action_registry", None)
        if toolbars is None or reg is None:
            return

        self._ensure_ribbon_file_actions()

        if not self._classic_toolbar_visibility:
            self._classic_toolbar_visibility = {
                name: tb.isVisible() for name, tb in toolbars.items()
            }
        for tb in toolbars.values():
            tb.hide()

        if self._ribbon_bar is None:
            spec = self.build_ribbon_spec()
            if spec is None:
                return
            from PySide6.QtWidgets import QToolBar

            from atboffice.ui.components.ribbon_bar import RibbonBar

            self._ribbon_bar = RibbonBar(spec, reg, parent=self, theme=color)
            host = QToolBar("Ribbon", self)
            host.setObjectName("RibbonHostBar")
            host.setProperty("ribbonHost", True)
            host.setMovable(False)
            host.setFloatable(False)
            host.setAllowedAreas(Qt.ToolBarArea.TopToolBarArea)
            host.setContentsMargins(0, 0, 0, 0)
            if host.layout() is not None:
                host.layout().setContentsMargins(0, 0, 0, 0)
                host.layout().setSpacing(0)
            host.addWidget(self._ribbon_bar)
            first_tb = next(iter(toolbars.values()), None)
            if first_tb is not None:
                self.insertToolBar(first_tb, host)
            else:
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, host)
            self._ribbon_toolbar_host = host
        else:
            self._ribbon_bar.apply_theme(color)

        if self._ribbon_toolbar_host is not None:
            self._ribbon_toolbar_host.show()
        if menu_bar is not None:
            # The Ribbon hosts command search on every platform. A native macOS menu bar
            # shows no corner widget, so leaving the box there would hide it.
            box = getattr(self, "command_search_box", None)
            if box is not None:
                menu_bar.setCornerWidget(None, Qt.Corner.TopRightCorner)
                self._ribbon_bar.set_search_widget(box)
            if sys.platform != "darwin":
                menu_bar.setVisible(False)
        if self._ribbon_bar is not None:
            self._ribbon_bar.refresh_context()
            self._ribbon_bar.fit_groups()

    def _sync_task_pane_shortcut(self, ribbon_mode: bool) -> None:
        """Ctrl+F1 collapses the Ribbon (Office 2007+) or toggles the task pane (2003).

        Both bindings at once make Qt treat the key as ambiguous and run neither.
        """
        reg = getattr(self, "action_registry", None)
        action = reg.get_action("taskPane") if reg is not None else None
        if action is None:
            return
        if ribbon_mode:
            if not action.shortcut().isEmpty():
                self._task_pane_shortcut = action.shortcut()
                action.setShortcut(QKeySequence())
        elif action.shortcut().isEmpty() and getattr(self, "_task_pane_shortcut", None):
            action.setShortcut(self._task_pane_shortcut)

    def apply_theme(self, theme_name: str, style_name: str | None = None) -> None:
        """Apply color theme and UI style to window."""
        color, ui_style = resolve_theme_and_style(theme_name, style_name)
        self.current_theme = color
        self.current_style = ui_style
        apply_luna_theme(self, color, ui_style)
        if self._ribbon_bar is not None:
            self._ribbon_bar.apply_theme(color)
            if ui_style != "ribbon" and self._ribbon_toolbar_host is not None:
                self._ribbon_toolbar_host.hide()

    def set_theme(self, theme: str, style: str | None = None) -> None:
        """Switch active Office color theme and/or UI style and synchronize chrome."""
        color, ui_style = resolve_theme_and_style(theme, style)
        self.current_theme = color
        self.current_style = ui_style
        self.apply_theme(color, ui_style)
        self._sync_theme_chrome(color, ui_style)

        if hasattr(self, "menu_bar") and hasattr(self.menu_bar, "action_map"):
            for act_name, t_val in [
                ("theme_apple", "apple"),
                ("theme_luna_blue", "blue"),
                ("theme_luna_silver", "silver"),
                ("theme_luna_olive", "olive"),
                ("theme_classic", "classic"),
                ("theme_paper", "paper"),
            ]:
                if act_name in self.menu_bar.action_map:
                    self.menu_bar.action_map[act_name].setChecked(self.current_theme == t_val)
            for act_name, s_val in [
                ("theme_style_classic", "classic"),
                ("theme_style_paper", "paper"),
                ("theme_style_ribbon", "ribbon"),
            ]:
                if act_name in self.menu_bar.action_map:
                    self.menu_bar.action_map[act_name].setChecked(self.current_style == s_val)

    def set_color_theme(self, color: str) -> None:
        """Switch every window to ``color``, keeping the UI style, and save the choice."""
        from atboffice.ui.styles.luna_2003 import apply_theme_globally

        apply_theme_globally(color, self.current_style)

    def set_ui_style(self, style: str) -> None:
        """Switch every window to ``style``, keeping the color palette, and save the choice."""
        from atboffice.ui.styles.luna_2003 import apply_theme_globally

        apply_theme_globally(self.current_theme, style)

    def show_options_dialog(self) -> int:
        """Open the multi-tab Options preference dialog."""
        from atboffice.ui.dialogs.options_dialog import OptionsDialog

        dlg = OptionsDialog(self)
        return dlg.exec()

    def show_theme_dialog(self) -> int:
        """Open the Theme selector dialog."""
        from atboffice.ui.dialogs.theme_dialog import ThemeDialog

        dlg = ThemeDialog(self)
        return dlg.exec()

    def new_file(self) -> bool:
        """Create a new blank document, prompting to save changes if modified."""
        if not self.maybe_save_prompt():
            return False
        self.current_file_path = None
        self.active_template = None
        self._package_password = None
        self.set_modified(False)
        self.update_window_title()
        return True

    def load_template(self, template_id: str) -> bool:
        """Load a template by ID into the window as a new unsaved document.

        Args:
            template_id: Template identifier (e.g. 'letter', 'loan', 'status').

        Returns:
            True if template was found and loaded successfully, False otherwise.
        """
        from atboffice.core.templates import TemplateRegistry

        reg = TemplateRegistry.get_instance()
        own_app = str(getattr(self, "app_type", "") or self.app_name).lower()
        tpl = reg.get(template_id, app=own_app)
        if tpl is None:
            tpl = reg.get(template_id)

        if tpl is None:
            logger.warning("Template %r not found for %s", template_id, self.app_name)
            return False
        if own_app in ("quire", "ledger", "lectern") and tpl.app.lower() != own_app:
            # Another editor's template opens in a new window of that editor.
            from atboffice.core.window_manager import WindowManager

            WindowManager.get_instance().open_template(template_id, app=tpl.app)
            return True
        if not self.maybe_save_prompt():
            return False

        # Reset path to None to guarantee this is an unsaved new document
        self.current_file_path = None
        self.active_template = tpl

        # Invoke custom builder if present
        if callable(tpl.builder):
            try:
                res = tpl.builder(self)
                self._apply_template_result(res)
            except Exception as exc:
                logger.exception("Error executing builder for template %s: %s", template_id, exc)
                self.active_template = None
                return False

        # Mark as modified so user is prompted to save/name the new document
        self.set_modified(True)
        self.update_window_title()
        self._focus_opened_document()
        return True

    def _apply_template_result(self, result: Any) -> None:
        """Subclass hook to handle custom builder return values."""
        pass

    def do_open(self, path: Path) -> bool:
        """Subclass hook to parse and load document from disk.

        Subclasses should raise an exception or return False if the file is
        corrupted or incompatible.
        """
        return True

    @staticmethod
    def _is_offscreen_unpatched_dialog(method: Any) -> bool:
        """Return True when running offscreen and ``method`` is the unpatched Qt modal dialog."""
        import types

        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        return (
            app is not None
            and app.platformName() == "offscreen"
            and isinstance(method, types.BuiltinFunctionType)
        )

    def _can_prompt_password_interactively(self) -> bool:
        """Return False if prompting for a password would block an unpatched offscreen loop."""
        if "prompt_for_package_password" in self.__dict__:
            return True
        if (
            type(self).prompt_for_package_password
            is not BaseOfficeWindow.prompt_for_package_password
        ):
            return True
        from PySide6.QtWidgets import QInputDialog

        return not self._is_offscreen_unpatched_dialog(QInputDialog.getText)

    def _show_warning_dialog(self, title: str, text: str) -> None:
        """Show a warning dialog unless running offscreen with an unpatched modal QMessageBox."""
        if self._is_offscreen_unpatched_dialog(QMessageBox.warning):
            logger.warning("%s: %s", title, text)
            return
        QMessageBox.warning(self, title, text)

    def prompt_for_package_password(self, file_name: str) -> str | None:
        """Prompt user for document open password.

        Returns:
            Password string if user confirmed, or None if user clicked Cancel or offscreen.
        """
        from PySide6.QtWidgets import QInputDialog, QLineEdit

        if self._is_offscreen_unpatched_dialog(QInputDialog.getText):
            logger.warning("Cannot prompt for password for %s in offscreen mode", file_name)
            return None

        pwd, ok = QInputDialog.getText(
            self,
            safe_tr("输入密码"),
            safe_tr("“{name}”受密码保护，请输入密码：").format(name=file_name),
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return None
        return pwd

    def try_decrypt_if_encrypted(self, path: Path) -> tuple[bytes | None, bool]:
        """Check if file is an encrypted package; decrypt with user password if so.

        The decryption policy — Excel's built-in default password first, then an
        interactive prompt — lives in :func:`atboffice.model.crypto.open_source`,
        so headless and MCP callers unwrap a package the same way. This method
        supplies the password dialog and maps the Model layer's typed errors
        onto the open flow's exceptions.

        Returns:
            (bytes_data, is_encrypted)
            If not encrypted: returns (None, False).
            If encrypted and successfully decrypted: returns (decrypted_bytes, True).

        Raises:
            FileOpenCancelled: If user clicked Cancel on password dialog.
            FileOpenWarningHandled: If password was invalid, unpromptable offscreen, or
                the encrypted container is corrupted/unsupported.
        """
        from atboffice.model.crypto import (
            DecryptedSource,
            EncryptedPackageError,
            PasswordCancelled,
            PasswordRequiredError,
            open_source,
        )
        from atboffice.vfs.crypto import InvalidPasswordError

        # The Model layer decides which password to try and in what order; this
        # window only supplies the dialog and turns typed errors into the
        # suite's open-flow exceptions.
        provider: Callable[[str], str | None] | None = None
        if self._can_prompt_password_interactively():
            provider = self.prompt_for_package_password

        try:
            decrypted: DecryptedSource = open_source(path, provider)
        except EncryptedPackageError as err:
            if err.stage == "default_password":
                self._show_unreadable_file_error(path)
                raise FileOpenWarningHandled(str(err)) from err
            # A password the person typed opened a container we cannot read:
            # the raw parser diagnostic goes to open_file's logger, as before.
            cause = err.__cause__
            if isinstance(cause, Exception):
                raise cause
            raise
        except InvalidPasswordError as err:
            self._show_warning_dialog(
                safe_tr("打开失败"),
                safe_tr("密码不正确，无法打开文档。"),
            )
            raise FileOpenWarningHandled("Incorrect password") from err
        except PasswordRequiredError as err:
            logger.warning("Cannot prompt for password on %s in offscreen mode", path)
            self._show_warning_dialog(
                safe_tr("打开失败"),
                safe_tr("此文档受密码保护，需要输入密码才能打开。"),
            )
            raise FileOpenWarningHandled("Password required in offscreen mode") from err
        except PasswordCancelled as err:
            raise FileOpenCancelled("User cancelled password prompt") from err

        if not decrypted.is_encrypted:
            return (None, False)
        # Committed by open_file only once the document has loaded successfully.
        self._pending_package_password = decrypted.password
        return (decrypted.data, True)

    def check_legacy_or_disguised_file(
        self, path: Path, app_name: str, allow_excel97: bool = False
    ) -> None:
        """Inspect file format and handle legacy 97-2003 or disguised binary documents.

        Raises:
            FileOpenWarningHandled: If the file is an unsupported legacy or disguised
                binary document and an informative warning dialog has been presented.
        """
        from atboffice.vfs.crypto import inspect_file_format

        if self._check_content_format(path, app_name):
            return
        inspection = inspect_file_format(path, expected_app=app_name, allow_excel97=allow_excel97)
        if inspection.should_reject:
            title = inspection.guidance_title or safe_tr("文件格式提示")
            msg = inspection.guidance_message or safe_tr("不支持的旧版二进制文件格式。")
            self._show_warning_dialog(title, msg)
            raise FileOpenWarningHandled(f"Legacy or disguised binary file rejected: {path.name}")

    def _check_content_format(self, path: Path, app_name: str) -> bool:
        """Whether this editor reads the content of a file that has another extension.

        Raises:
            FileOpenWarningHandled: The content is a format this editor does not open, and
                a dialog said which one it is (#1005).
        """
        from atboffice.model.content_type import (
            ODF_EXTENSIONS,
            content_extension,
            mismatched_extension,
        )
        from atboffice.model.formats import get_format_registry

        real = mismatched_extension(path)
        found = real or content_extension(path)
        message = ""
        if found in ODF_EXTENSIONS:
            message = safe_tr(
                "“{name}”是 OpenDocument 文件 ({ext})，ATBOffice 暂不支持该格式。"
                "请在 LibreOffice 中将其另存为 .docx、.xlsx 或 .pptx 格式后再打开。"
            ).format(name=path.name, ext=found)
        elif real is not None:
            kinds = {"quire": "writer", "ledger": "spreadsheet", "lectern": "presentation"}
            registry = get_format_registry()
            if registry.find_adapter(path, kind=kinds.get(app_name), readable=True) is not None:
                return True
            # Another editor is named only if it can read the file.
            owner = next(
                (
                    app
                    for app, kind in kinds.items()
                    if registry.find_adapter(path, kind=kind, readable=True) is not None
                ),
                None,
            )
            if owner is not None:
                message = safe_tr("“{name}”的内容是 {ext} 格式，请改用 {app} 打开。").format(
                    name=path.name, ext=real, app=owner.capitalize()
                )
        if message:
            self._show_warning_dialog(safe_tr("文件格式提示"), message)
            raise FileOpenWarningHandled(f"{path.name} holds {found}, which is not opened here")
        return False

    def _saves_under_another_name(self) -> bool:
        """Whether Save asks for a name: the file was opened by its content, and writing it
        back would leave a wrong extension or replace a format that is only imported."""
        from atboffice.model.content_type import mismatched_extension

        path = self.current_file_path
        return (
            path is not None and not self._is_autosaving and mismatched_extension(path) is not None
        )

    def _tell_content_mismatch(self, path: Path) -> None:
        """Say in the status bar that the file was opened by its content, not its name."""
        from atboffice.model.content_type import mismatched_extension

        real = mismatched_extension(path)
        bar = getattr(self, "status_bar", None)
        if real is not None and bar is not None and not getattr(self, "is_read_only_import", False):
            text = safe_tr("“{name}”的扩展名与内容不符，已按 {ext} 格式打开。")
            bar.showMessage(text.format(name=path.name, ext=real), 10000)

    def open_file_dialog(self) -> bool:
        """Present standard file dialog to select and open a document."""
        from atboffice.core.settings import get_app_settings

        initial_dir = get_app_settings().get_default_open_path()
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            safe_tr("打开文档"),
            initial_dir,
            self.get_file_filter(),
        )
        if file_path:
            opened = self.open_file(file_path)
            if opened:
                self.schedule_focus_document()
            return opened
        return False

    def _show_unreadable_file_error(self, path: Path) -> None:
        """Tell the user, in the UI language, that the named file is unreadable."""
        if self._is_offscreen_unpatched_dialog(QMessageBox.critical):
            logger.warning("Unreadable file %s in offscreen mode", path)
            return
        QMessageBox.critical(
            self,
            safe_tr("打开失败"),
            safe_tr("无法打开文件“{name}”：文件已损坏或无法读取。").format(name=path.name),
        )

    def _window_already_showing(self, file_path: str | Path) -> BaseOfficeWindow | None:
        """Return another open window that already edits ``file_path``, if any."""
        try:
            from atboffice.core.window_manager import WindowManager

            other = WindowManager.get_instance().find_window_for_path(file_path)
        except Exception:
            logger.warning("Could not check whether %s is already open", file_path, exc_info=True)
            return None
        return other if other is not None and other is not self else None

    def open_file(self, file_path: str | Path) -> bool:
        """Open a file from the specified path, prompting to save if dirty.

        On failure ``last_open_failure`` says why, so callers can tell a cancelled
        prompt from a file that cannot be opened.
        """
        self.last_open_failure = None
        other = self._window_already_showing(file_path)
        if other is not None:
            self.last_open_failure = "already_open"
            other.raise_()
            other.activateWindow()
            return False

        if not self.maybe_save_prompt():
            self.last_open_failure = "unsaved"
            return False

        raw_path = Path(file_path)
        if raw_path.is_symlink() and not raw_path.exists():
            target_str = ""
            try:
                target_str = str(os.readlink(file_path))
            except OSError:
                pass  # An unreadable link target is reported below like a missing file.
            is_corpus_link = "atboffice_corpora" in f"{target_str} {file_path}"
            if is_corpus_link and is_developer_checkout():
                QMessageBox.warning(
                    self,
                    safe_tr("测试语料未下载"),
                    safe_tr(
                        "该文件为测试语料库软链接，目标语料尚未下载。\n"
                        "请先在终端运行以下命令下载语料包：\n"
                        "python scripts/fetch_corpora.py\n\n"
                        "链接路径：{path}\n"
                        "目标路径：{target}"
                    ).format(path=file_path, target=target_str or safe_tr("未知")),
                )
                self.last_open_failure = "corpus"
                return False

        path = raw_path.resolve()
        if not path.exists():
            QMessageBox.critical(
                self,
                safe_tr("打开失败"),
                safe_tr("找不到指定的文件：{path}").format(path=path),
            )
            self.last_open_failure = "missing"
            return False

        self._pending_package_password = None
        try:
            if not self.do_open(path):
                logger.error("do_open returned False for %s", path)
                self._show_unreadable_file_error(path)
                self.last_open_failure = "unreadable"
                return False
        except FileOpenCancelled:
            # User cleanly cancelled the operation (e.g. password dialog)
            self.last_open_failure = "cancelled"
            return False
        except FileOpenWarningHandled:
            # Informative message or rejection guidance was already presented
            self.last_open_failure = "rejected"
            return False
        except Exception:
            # Keep the raw parser diagnostic in the logs, out of the dialog.
            logger.exception("Failed to open %s", path)
            self._show_unreadable_file_error(path)
            self.last_open_failure = "unreadable"
            return False

        self.current_file_path = path
        self.active_template = None
        self._doc_props = self._load_doc_props(path, self._pending_package_password)
        self._document_metadata = None
        self._package_password = self._pending_package_password
        self._pending_package_password = None
        self.set_modified(False)
        self.update_window_title()

        try:
            from atboffice.core.window_manager import WindowManager

            wm = WindowManager.get_instance()
            app_type = getattr(self, "app_type", wm.detect_app_type(path))
            wm.recent_files.add_file(path, app_type)
            self._cache_thumbnail(path, wm.recent_files)
        except Exception:
            logger.warning("Could not add %s to the recent files", path, exc_info=True)

        self._tell_content_mismatch(path)
        self._focus_opened_document()
        return True

    def restore_recovery_draft(self, draft_path: str | Path) -> bool:
        """Open a crash-recovery draft as an unsaved, modified document.

        The draft file is not bound as the document path (Save asks where to save),
        is not added to recent files, and is deleted once the document is saved or
        closed (kept or discarded).
        """
        path = Path(draft_path).resolve()
        self._pending_package_password = None
        try:
            if not self.do_open(path):
                self._show_unreadable_file_error(path)
                return False
        except (FileOpenCancelled, FileOpenWarningHandled):
            return False
        except Exception:
            logger.exception("Failed to restore recovery draft %s", path)
            self._show_unreadable_file_error(path)
            return False
        self.current_file_path = None
        self.active_template = None
        self._doc_props = self._load_doc_props(path, self._pending_package_password)
        self._package_password = self._pending_package_password
        self._pending_package_password = None
        self._restored_draft = path
        self.set_modified(True)
        self.update_window_title()
        self._focus_opened_document()
        return True

    def _discard_restored_draft(self) -> None:
        """Delete the recovery draft this document was restored from (it is now obsolete)."""
        draft = getattr(self, "_restored_draft", None)
        if draft is None:
            return
        self._restored_draft = None
        try:
            Path(draft).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not delete recovery draft %s", draft, exc_info=True)

    def bring_all_to_front(self) -> None:
        """Window > Bring All to Front: raise every suite window, this one last."""
        from atboffice.core.window_manager import WindowManager

        wm = WindowManager.get_instance()
        windows = [w for w in list(wm.active_windows) if w is not self]
        if wm.start_center is not None and wm.start_center.isVisible():
            windows.insert(0, wm.start_center)
        for win in [*windows, self]:
            if win.isMinimized():
                win.showNormal()
            win.raise_()
        self.activateWindow()

    def toggle_fullscreen(self) -> None:
        """Toggle fullscreen mode."""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def toggle_maximized(self) -> None:
        """Toggle maximized window mode."""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    # -- Focus ---------------------------------------------------------------

    def document_widget(self) -> QWidget | None:
        """The widget that shows the document and takes the keyboard (subclass hook)."""
        return None

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not getattr(self, "_initial_focus_done", False):
            self._initial_focus_done = True
            self._ensure_agent_indicator()
            # After the window is laid out, so the toolbars can't grab focus first.
            QTimer.singleShot(0, self.focus_document)

    def focus_document(self) -> None:
        """Give the keyboard to the document instead of a toolbar box or tab bar."""
        target = self.document_widget()
        if target is None or not target.isVisible():
            return
        current = self.focusWidget()
        if current is None or not (current is target or target.isAncestorOf(current)):
            target.setFocus()

    def _focus_opened_document(self) -> None:
        """After an open: make a window on screen the active one, its document focused (#1342).

        A caret is only drawn in the focused widget of the active window. The file dialog, a
        toolbar box or a drop from another program can leave either of them elsewhere. A
        window not shown yet is given the focus by ``showEvent``.
        """
        if not self.isVisible():
            return
        if not self.isActiveWindow():
            self.activateWindow()
        self.focus_document()
        self.schedule_focus_document()

    def schedule_focus_document(self) -> None:
        """Re-assert window activation and document focus after native dialog teardown (#1342)."""
        if self._is_closed or not self.isVisible():
            return
        safe_single_shot(0, self, self._ensure_opened_focus)
        if sys.platform == "darwin":
            # macOS native NSOpenPanel can finish restoring key-window state one turn later.
            safe_single_shot(50, self, self._ensure_opened_focus)

    def _ensure_opened_focus(self) -> None:
        """Ensure this opened window is active and its document has focus, without stealing."""
        if self._is_closed or not self.isVisible():
            return
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
            return
        active = app.activeWindow()
        if active is not None and active is not self:
            return
        if not self.isActiveWindow():
            self.raise_()
            self.activateWindow()
            handle = self.windowHandle()
            if handle is not None:
                handle.requestActivate()
        self.focus_document()

    # -- Document session ------------------------------------------------------

    #: Which document kind this window's app_type edits, for the Control layer.
    DOCUMENT_KIND_BY_APP_TYPE: dict[str, str] = {
        "quire": "writer",
        "ledger": "spreadsheet",
        "lectern": "presentation",
    }

    def document_model(self) -> Any | None:
        """The document object this window edits (subclass hook)."""
        return None

    def adopt_document_model(self, model: Any) -> bool:
        """Show ``model`` in this window instead of its own (subclass hook).

        Returns whether the window took it. This is what lets a window attach to
        a session an agent opened headlessly, rather than loading the file a
        second time into a second model.
        """
        return False

    @property
    def document_kind(self) -> str:
        """``"writer"``, ``"spreadsheet"``, ``"presentation"``, or ``""``."""
        return self.DOCUMENT_KIND_BY_APP_TYPE.get(str(getattr(self, "app_type", "")), "")

    @property
    def session(self) -> Any | None:
        """This window's document session, created on first use."""
        return self.ensure_session()

    @property
    def session_id(self) -> str | None:
        """The id command-bound actions run against, or ``None`` for a non-editor."""
        session = self.ensure_session()
        return None if session is None else session.session_id

    def ensure_session(self) -> Any | None:
        """The session for this window's document, kept in step with the window.

        An editor window and an agent edit one document through one session: the
        session carries the path, the model and the undo history the window
        already owns, so an agent's edit lands in the window's own history and
        the person's Ctrl+Z reverts it.

        Returns ``None`` for a window that edits no document (the Start Center,
        or an editor whose view has not been built yet).
        """
        if getattr(self, "_is_closed", False):
            return None
        kind = self.document_kind
        if not kind:
            return None

        try:
            from atboffice.control.session import get_session_manager
        except Exception:
            logger.exception("Could not reach the document session registry")
            return None

        session = self._session
        if session is None or session.closed:
            session = get_session_manager().create(
                kind=kind,
                model=self.document_model(),
                path=self.current_file_path,
                history=self.undo_service(),
            )
            self._session = session
            try:
                session.attach_window(self)
            except Exception:
                logger.exception("Could not attach %s to its document session", self.app_name)
            # An agent command must not overwrite text the person is still typing
            # into a cell or a shape, so flush it into the model first.
            self._session_hook_remover = session.add_before_command_hook(
                lambda _session: self.flush_pending_edits()
            )
            self._session_observer_remover = session.add_observer(self._on_session_change)
            self._ensure_agent_indicator()
        else:
            session.set_path(self.current_file_path)
            session.model = self.document_model()
            history = self.undo_service()
            if history is not None and (not session.has_history or session.history is not history):
                session.history = history
        # An agent saving this document must keep it as protected as the window would.
        session.package_password = self._package_password
        return session

    def refresh_after_external_change(self) -> None:
        """Repaint after something other than this window edited the model (subclass hook)."""

    def _on_session_change(self, event: Any) -> None:
        """An edit was committed to this document; show it."""
        origin = getattr(event, "origin", "ui")
        if getattr(event, "scope", "") == "saved":
            self._follow_session_save()
            return
        if origin == "ui":
            return
        try:
            self.refresh_after_external_change()
        except Exception:
            logger.exception("Could not refresh %s after an agent edit", self.app_name)
        self._show_agent_activity()

    def _follow_session_save(self) -> None:
        """An agent or script saved this document; the window says so too."""
        session = self._session
        if session is None:
            return
        path = session.path
        if path is not None and path != self.current_file_path:
            self.current_file_path = path
        self.set_modified(False)
        self.update_window_title()

    # -- the AI agent indicator -------------------------------------------------

    def _ensure_agent_indicator(self) -> None:
        """Put the MCP field into the status bar, left of the permanent fields there.

        The field follows the server and every tool call by itself.
        """
        if self._agent_indicator is not None:
            return
        bar = self.statusBar()
        if bar is None or not hasattr(bar, "addPermanentWidget"):
            return
        try:
            from atboffice.ui.components.mcp_status_widget import McpStatusWidget

            indicator = McpStatusWidget(self)
        except Exception:
            logger.exception("Could not show the MCP state in %s", self.app_name)
            return
        self._agent_indicator = indicator
        if hasattr(bar, "add_leading_permanent"):
            bar.add_leading_permanent(indicator)
        else:
            bar.addPermanentWidget(indicator)
            bar.setSizeGripEnabled(False)
        indicator.fit_into(bar)

    def show_mcp_console(self) -> Any:
        """Tools > AI Assistant (MCP) Console."""
        from atboffice.ui.components.mcp_controller import show_mcp_console

        return show_mcp_console()

    def _show_agent_activity(self) -> None:
        """Say that an agent has just edited this document."""
        indicator = self._agent_indicator
        if indicator is not None and is_alive(indicator):
            indicator.show_editing()

    def _close_session(self) -> None:
        """Let go of the document session when the window goes away."""
        session = self._session
        self._session = None
        for attribute in (
            "_session_hook_remover",
            "_session_observer_remover",
        ):
            remover = getattr(self, attribute, None)
            setattr(self, attribute, None)
            if remover is not None:
                try:
                    remover()
                except Exception:
                    logger.debug("Could not detach %s", attribute, exc_info=True)
        if session is None:
            return
        try:
            from atboffice.control.session import get_session_manager

            get_session_manager().close(session.session_id)
        except Exception:
            logger.exception("Could not close the document session")

    # -- Undo / Redo ---------------------------------------------------------

    def undo_service(self) -> UndoService | None:
        """The active document's undo history (subclass hook)."""
        return None

    def flush_pending_edits(self) -> None:
        """Record edits that are still waiting to become an undo step (subclass hook)."""

    def bind_undo_service(self) -> None:
        """Connect the document's undo history to the window's modified flag.

        Call after the editing view (and so its history) exists. Moving away
        from the saved position marks the document modified; saving or loading
        marks the current position as clean.
        """
        svc = self.undo_service()
        if svc is None or svc is self._bound_undo_service:
            return
        old = self._bound_undo_service
        if old is not None and is_alive(old):
            old.stack.cleanChanged.disconnect(self._on_undo_clean_changed)
        self._bound_undo_service = svc
        svc.stack.cleanChanged.connect(self._on_undo_clean_changed)

    def _on_undo_clean_changed(self, clean: bool) -> None:
        if not clean:
            self.set_modified(True)

    def _focused_text_input(self, kind: str) -> Any | None:
        """The focused line / text edit when it has its own step to undo or redo."""
        from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit

        fw = self.focusWidget()
        if isinstance(fw, QLineEdit) and not fw.isReadOnly():
            available = fw.isUndoAvailable() if kind == "undo" else fw.isRedoAvailable()
            return fw if available else None
        if isinstance(fw, (QTextEdit, QPlainTextEdit)) and not fw.isReadOnly():
            doc = fw.document()
            available = doc.isUndoAvailable() if kind == "undo" else doc.isRedoAvailable()
            return fw if available else None
        return None

    def undo(self) -> None:
        """Undo the last step: in the focused text box, else in the document."""
        self._undo_redo("undo")

    def redo(self) -> None:
        """Redo the last undone step: in the focused text box, else in the document."""
        self._undo_redo("redo")

    def _undo_redo(self, kind: str) -> None:
        text_input = self._focused_text_input(kind)
        if text_input is not None:
            getattr(text_input, kind)()
            return
        self.flush_pending_edits()
        svc = self.undo_service()
        if svc is not None:
            if svc.undo_steps(kind, 1):
                self.after_undo_redo()
            return
        # Editors without a shared history: let the focused widget or the
        # central widget handle it.
        fw = self.focusWidget()
        if fw is not None and hasattr(fw, kind):
            getattr(fw, kind)()
        elif hasattr(self.centralWidget(), kind):
            getattr(self.centralWidget(), kind)()

    def after_undo_redo(self) -> None:
        """Refresh after the document history moved (subclass hook)."""
        self.set_modified(True)

    def cut(self) -> None:
        """Cut selection to clipboard, dispatching to focused widget or active document."""
        fw = self.focusWidget()
        if fw and hasattr(fw, "cut"):
            fw.cut()
        elif hasattr(self, "centralWidget") and hasattr(self.centralWidget(), "cut"):
            self.centralWidget().cut()

    def copy(self) -> None:
        """Copy selection to clipboard, dispatching to focused widget or active document."""
        fw = self.focusWidget()
        if fw and hasattr(fw, "copy"):
            fw.copy()
        elif hasattr(self, "centralWidget") and hasattr(self.centralWidget(), "copy"):
            self.centralWidget().copy()

    def paste(self) -> None:
        """Paste selection from clipboard, dispatching to focused widget or active document."""
        fw = self.focusWidget()
        if fw and hasattr(fw, "paste"):
            fw.paste()
        elif hasattr(self, "centralWidget") and hasattr(self.centralWidget(), "paste"):
            self.centralWidget().paste()

    def zoom_in(self) -> None:
        """Increase magnification of the active document view."""
        cw = self.centralWidget()
        if cw and hasattr(cw, "zoom_in"):
            cw.zoom_in()

    def zoom_out(self) -> None:
        """Decrease magnification of the active document view."""
        cw = self.centralWidget()
        if cw and hasattr(cw, "zoom_out"):
            cw.zoom_out()

    def zoom_reset(self) -> None:
        """Reset magnification of active document view to 100%."""
        cw = self.centralWidget()
        if cw and hasattr(cw, "zoom_reset"):
            cw.zoom_reset()

    def show_help(self) -> None:
        """Display searchable Help documentation dialog for the current application."""
        from atboffice.ui.dialogs.help_dialog import HelpDialog

        dlg = getattr(self, "_help_dialog", None)
        if dlg is None or not is_alive(dlg):
            dlg = HelpDialog(self, app_name=self.app_name)
            self._help_dialog = dlg
        else:
            dlg.retranslate_ui()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def show_about(self) -> None:
        """Display application about dialog with license and update links."""
        from atboffice.ui.dialogs.about_dialog import AboutDialog

        dlg = AboutDialog(self)
        dlg.exec()

    def open_wordart_gallery(self) -> None:
        """Open WordArt Gallery dialog and insert selected WordArt into document/canvas."""
        from atboffice.modules.common.wordart_gallery import prompt_insert_wordart

        prompt_insert_wordart(self)

    def open_clipart_dialog(self) -> None:
        """Open Clipart Gallery dialog and insert selected clipart into document/canvas."""
        from atboffice.modules.common.clipart_dialog import prompt_insert_clipart

        prompt_insert_clipart(self)

    def toggle_assistant(self) -> None:
        """Toggle global Scout desktop companion assistant visibility."""
        from atboffice.modules.common.assistant_scout import toggle_assistant

        toggle_assistant(getattr(self, "action_registry", None), host_window=self)

    def check_for_updates(self) -> None:
        """Check for ATBOffice updates."""
        from atboffice.core.updater import check_for_updates

        check_for_updates(parent=self, manual=True)

    @property
    def default_doc_name(self) -> str:
        """Default document name when no file is currently associated."""
        return safe_tr("未命名文档")

    def maybe_save_prompt(self) -> bool:
        """Prompt to save unsaved modifications before navigating or closing."""
        if not self.is_modified:
            return True

        doc_name = (
            self.current_file_path.name
            if self.current_file_path is not None
            else self.default_doc_name
        )
        res = QMessageBox.warning(
            self,
            self.app_name,
            safe_tr("是否保存对“{name}”的更改？\n如果您不保存，所做的修改将会永久丢失。").format(
                name=doc_name
            ),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

        if res == QMessageBox.StandardButton.Save:
            return self.save_file()
        if res == QMessageBox.StandardButton.Discard:
            return True
        return False

    def do_save(self, path: Path) -> bool:
        """Subclass hook to perform actual file serialization."""
        path.touch(exist_ok=True)
        return True

    def save_file(
        self,
        file_path: str | Path | None = None,
        confirm_overwrite: bool = True,
    ) -> bool:
        """Save the active document to its existing path or prompt Save As.

        Guarantees atomic saving: Writes to a temporary staging file in the target's
        directory first, and atomically replaces the target file upon success. If an
        error occurs or the user declines overwrite, any existing file on disk remains
        100% intact, and in-memory document state and dirty flags are preserved.
        """
        if isinstance(file_path, bool):
            file_path = None

        if file_path is None and (
            self.current_file_path is None or self._saves_under_another_name()
        ):
            return self.save_file_as()

        target = Path(file_path).resolve() if file_path is not None else self.current_file_path
        if target is None:
            return False

        # 1. Overwrite confirmation if saving to an existing file different from current path
        if (
            confirm_overwrite
            and target.exists()
            and (self.current_file_path is None or target != self.current_file_path)
        ):
            res = QMessageBox.warning(
                self,
                self.app_name,
                safe_tr("文件“{name}”已存在。\n是否替换现有文件？").format(name=target.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if res != QMessageBox.StandardButton.Yes:
                return False

        # 1b. Compatibility Checker: what the chosen format cannot keep (asked once)
        if not self._is_autosaving and not self.run_compatibility_check(target):
            return False
        self._compat_confirmed = True

        # 2. Atomic save staging in target directory
        staged_temp_path: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            import uuid

            staging_name = f".~{target.stem}.tmp.{uuid.uuid4().hex[:8]}{target.suffix}"
            staged_temp_path = target.parent / staging_name

            # Execute serialization to the staging file
            save_ok = self.do_save(staged_temp_path)
            if not save_ok:
                logger.error("do_save returned False for %s", target)
                if staged_temp_path.exists():
                    try:
                        staged_temp_path.unlink()
                    except Exception:
                        logger.warning(
                            "Could not remove the staged save file %s",
                            staged_temp_path,
                            exc_info=True,
                        )
                QMessageBox.critical(
                    self,
                    safe_tr("保存失败"),
                    safe_tr("无法保存文件“{target}”：序列化失败。").format(target=target),
                )
                return False

            self._write_doc_props(staged_temp_path)
            self.encrypt_saved_package(staged_temp_path, target.suffix)

            # Atomically replace target
            os.replace(staged_temp_path, target)
            staged_temp_path = None

            self.current_file_path = target
            if self._session is not None:
                self._session.never_saved = False
            self.set_modified(False)
            self.update_window_title()
            self.recovery_service.clear_draft()
            self._discard_restored_draft()

            try:
                from atboffice.core.window_manager import WindowManager

                wm = WindowManager.get_instance()
                app_type = getattr(self, "app_type", wm.detect_app_type(target))
                wm.recent_files.add_file(target, app_type)
                self._cache_thumbnail(target, wm.recent_files)
            except Exception:
                logger.warning("Could not add %s to the recent files", target, exc_info=True)

            return True

        except PermissionError as exc:
            logger.warning("No permission to save %s: %s", target, exc)
            if staged_temp_path and staged_temp_path.exists():
                try:
                    staged_temp_path.unlink()
                except Exception:
                    logger.warning(
                        "Could not remove the staged save file %s", staged_temp_path, exc_info=True
                    )
            QMessageBox.critical(
                self,
                safe_tr("保存失败"),
                safe_tr("无法保存文件“{target}”：权限不足，无法写入目标目录或文件。\n{exc}").format(
                    target=target, exc=exc
                ),
            )
            return False
        except Exception as exc:
            logger.exception("Failed to save %s", target)
            if staged_temp_path and staged_temp_path.exists():
                try:
                    staged_temp_path.unlink()
                except Exception:
                    logger.warning(
                        "Could not remove the staged save file %s", staged_temp_path, exc_info=True
                    )
            QMessageBox.critical(
                self,
                safe_tr("保存失败"),
                safe_tr("无法保存文件“{target}”：\n{exc}").format(target=target, exc=exc),
            )
            return False
        finally:
            self._compat_confirmed = False

    def get_save_file_filter(self) -> str:
        """File types offered by Save As (by default, the ones the editor opens)."""
        return self.get_file_filter()

    def get_file_filter(self) -> str:
        """Return file filter pattern for save/open dialogs."""
        return safe_tr("所有支持的格式 (*.*);;所有文件 (*.*)")

    def _default_save_target_path(self) -> str:
        """Suggest a folder and file name, in this editor's default save format."""
        if self.current_file_path is not None:
            from atboffice.model.content_type import mismatched_extension
            from atboffice.vfs.doc_props import OOXML_SUFFIXES

            # A file with the wrong extension is offered under the one of its content.
            real = mismatched_extension(self.current_file_path)
            if real in OOXML_SUFFIXES:
                return str(self.current_file_path.with_suffix(real))
            return str(self.current_file_path)
        from atboffice.core.settings import get_app_settings

        settings = get_app_settings()
        base_dir = settings.get_default_open_path()
        def_ext = settings.get_default_save_format(str(getattr(self, "app_type", "")))
        doc_name = getattr(self, "default_doc_name", "") or ""
        flt = self.get_file_filter().lower()
        if def_ext and f".{def_ext}" in flt and doc_name:
            name = doc_name if Path(doc_name).suffix else f"{doc_name}.{def_ext}"
            return str(Path(base_dir) / name) if base_dir else name
        return base_dir

    def save_file_as(self) -> bool:
        """Prompt user with standard file dialog to save document to a new path."""
        default_path = self._default_save_target_path()
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            safe_tr("另存为"),
            default_path,
            self.get_save_file_filter(),
        )
        if file_path:
            return self.save_file(file_path)
        return False

    def print_document(self, printer: QPrinter | None = None) -> bool:
        """Prompt system print dialog and print current document to printer."""
        if printer is None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            dialog = QPrintDialog(printer, self)
            dialog.setWindowTitle(safe_tr("打印 — {name}").format(name=self.app_name))
            dialog.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, True)
            dialog.setOption(QPrintDialog.PrintDialogOption.PrintCurrentPage, True)
            dialog.setOption(QPrintDialog.PrintDialogOption.PrintSelection, True)
            if dialog.exec() != QPrintDialog.DialogCode.Accepted:
                return False

        try:
            self.render_to_printer(printer)
            return True
        except Exception as exc:
            QMessageBox.critical(
                self,
                safe_tr("打印失败"),
                safe_tr("打印过程中出现异常：\n{exc}").format(exc=exc),
            )
            return False

    def print_preview(self, printer: QPrinter | None = None) -> bool:
        """File > Print Preview: open the in-window Office 2003 preview (non-modal)."""
        if printer is None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)

        try:
            self.open_print_preview_panel(printer)
            return True
        except Exception as exc:
            QMessageBox.critical(
                self,
                safe_tr("打印预览失败"),
                safe_tr("无法打开打印预览视口：\n{exc}").format(exc=exc),
            )
            return False

    def open_print_preview_panel(self, printer: QPrinter | None = None) -> Any:
        """Show the preview over the document area; returns the ``PrintPreviewPanel``."""
        from atboffice.ui.printing.preview_panel import PrintPreviewPanel

        existing = getattr(self, "_print_preview_panel", None)
        if existing is not None:
            try:
                existing.close_preview()
            except RuntimeError:
                pass  # The preview widget was already deleted by Qt.
        if printer is None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        host = self.centralWidget()
        panel = PrintPreviewPanel(printer, self.render_to_printer, parent=self, host=host)
        panel.print_requested.connect(lambda: self.print_document())
        panel.page_setup_requested.connect(lambda: self._preview_page_setup(panel))
        panel.closed.connect(self._on_print_preview_closed)
        self.print_preview_extras(panel)
        self._print_preview_panel = panel
        panel.show()
        panel.raise_()
        panel.setFocus()
        panel.refresh()
        return panel

    def _preview_page_setup(self, panel: Any) -> None:
        if self.open_page_setup():
            panel.refresh()

    def _on_print_preview_closed(self) -> None:
        self._print_preview_panel = None

    def print_preview_extras(self, panel: Any) -> None:
        """Subclass hook: add module controls (Print What, Color, Margins) to the preview."""

    def open_page_setup(self) -> bool:
        """Subclass hook for File > Page Setup; returns True when settings changed."""
        return False

    def export_pdf(self, output_path: str | Path | None = None) -> bool:
        """Export current document as lossless vector PDF file."""
        if output_path is None:
            default_stem = (
                self.current_file_path.stem
                if self.current_file_path is not None
                else self.default_doc_name
            )
            default_path = f"{default_stem}.pdf"
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                safe_tr("导出 PDF"),
                default_path,
                safe_tr("PDF 文档 (*.pdf);;所有文件 (*.*)"),
            )
            if not file_path:
                return False
            target = Path(file_path).resolve()
        else:
            target = Path(output_path).resolve()

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not os.access(target.parent, os.W_OK) or (
                target.exists() and not os.access(target, os.W_OK)
            ):
                raise PermissionError(safe_tr("权限不足，无法写入目标目录或文件。"))
            before = target.stat().st_mtime_ns if target.exists() else None
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(target))
            self.render_to_printer(printer)
            # QPrinter fails silently (e.g. a full disk): check that a PDF was written.
            if not target.exists() or target.stat().st_size == 0:
                raise OSError(safe_tr("未生成 PDF 文件。"))
            if before is not None and target.stat().st_mtime_ns == before:
                raise OSError(safe_tr("未生成 PDF 文件。"))
            self.show_status_message(safe_tr("已导出 PDF：{0}", str(target)))
            return True
        except Exception as exc:
            logger.exception("PDF export to %s failed", target)
            QMessageBox.critical(
                self,
                safe_tr("导出 PDF 失败"),
                safe_tr("无法导出 PDF 到“{target}”：\n{exc}").format(target=target, exc=exc),
            )
            return False

    def render_to_printer(self, printer: QPrinter) -> None:
        """Subclass hook to render document pages onto target printer/PDF painter.

        Subclasses (QuireWindow, LedgerWindow, LecternWindow) override this to rasterize
        their respective document model onto the target QPrinter device.
        """
        cw = self.centralWidget()
        if cw and hasattr(cw, "render_to_printer"):
            cw.render_to_printer(printer)

    def register_owned_timer(self, timer: QTimer) -> None:
        """Track a timer so ``cleanup_resources`` stops it even if not parented to self."""
        if timer not in self._owned_timers:
            self._owned_timers.append(timer)

    def stop_owned_timers(self) -> None:
        """Stop all timers explicitly registered with this window."""
        for timer in list(getattr(self, "_owned_timers", [])):
            try:
                if is_alive(timer) and timer.isActive():
                    timer.stop()
            except Exception:
                logger.debug("Failed to stop timer during window cleanup", exc_info=True)
        if hasattr(self, "_owned_timers"):
            self._owned_timers.clear()

    def cleanup_resources(self) -> None:
        """Explicitly disconnect model/window signals and stop pending QTimer instances.

        Called during window closing and prior to widget destruction to prevent
        dangling references, deferred event loops from dispatching into dead widgets,
        or background threads from lingering.
        """
        # 0. Let go of the document session, so an agent sees the file as closed
        self._close_session()

        # 1. Stop recovery service autosave timer & background threads cleanly
        if hasattr(self, "recovery_service") and self.recovery_service is not None:
            try:
                self.recovery_service.cleanup()
            except Exception as exc:
                logger.debug("Error cleaning up recovery service: %s", exc)

        # 2. Stop explicitly owned timers and all descendant QTimer instances
        self.stop_owned_timers()
        from PySide6.QtCore import QTimer

        for timer in self.findChildren(QTimer):
            try:
                if is_alive(timer) and timer.isActive():
                    timer.stop()
            except Exception:
                logger.debug("Failed to stop timer during window cleanup", exc_info=True)

        # 3. Cancel any in-progress view gestures or edits
        cw = self.centralWidget()
        if cw is not None:
            grid = getattr(cw, "grid", None)
            if grid is not None and hasattr(grid, "cancel_drag"):
                try:
                    grid.cancel_drag(why="api")
                except Exception:
                    logger.debug("Could not cancel a grid drag while closing", exc_info=True)
            ec = getattr(cw, "editor_controller", None)
            if ec is not None and hasattr(ec, "cancel_editing"):
                try:
                    ec.cancel_editing()
                except Exception:
                    logger.debug("Could not cancel in-cell editing while closing", exc_info=True)
            cleanup_hook = getattr(cw, "cleanup", None) or getattr(cw, "cleanup_resources", None)
            if callable(cleanup_hook):
                try:
                    cleanup_hook()
                except Exception:
                    logger.debug("A window cleanup hook failed while closing", exc_info=True)

        # 4. Clean up KeyTips / Ribbon and disconnect locale change listener
        if getattr(self, "_ribbon_bar", None) is not None:
            try:
                self._ribbon_bar.cleanup()
            except Exception:
                logger.debug("Error cleaning up RibbonBar", exc_info=True)
        try:
            get_i18n_manager().locale_changed.disconnect(self._on_locale_changed)
        except Exception:
            pass  # Never connected, or the i18n manager is already gone at shutdown.

    # ------------------------------------------------------------------ drops
    def _drop_takes_images(self) -> bool:
        """Editors insert dropped pictures; the Start Center only opens documents."""
        return getattr(self, "app_type", "") in ("quire", "ledger", "lectern")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept a drag that carries a document, or a picture for an editor."""
        from atboffice.ui.shell.file_drops import can_accept

        if can_accept(event.mimeData(), images=self._drop_takes_images()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """Keep accepting the drag while it moves over the window."""
        self.dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        """Open dropped documents, insert dropped pictures, and name what was refused."""
        from atboffice.ui.shell.file_drops import classify_drop

        found = classify_drop(event.mimeData(), images=self._drop_takes_images())
        if not (found.documents or found.images or found.unsupported):
            event.ignore()
            return
        event.acceptProposedAction()
        self.handle_dropped_files(found.documents, found.images, found.unsupported)

    def handle_dropped_files(
        self, documents: list[Path], images: list[Path], unsupported: list[Path]
    ) -> None:
        """Open each document in its editor and insert each picture into this document."""
        from atboffice.core.window_manager import WindowManager
        from atboffice.ui.shell.file_drops import report_unsupported

        manager = WindowManager.get_instance()
        for path in documents:
            manager.open_file_auto(path.resolve())
        for path in images:
            self.insert_dropped_image(path)
        report_unsupported(self, unsupported)

    def insert_dropped_image(self, path: Path) -> bool:
        """Insert the picture file at ``path``; tell the person if it cannot be used."""
        insert = getattr(self, "insert_image_bytes", None)
        ok = False
        if callable(insert):
            try:
                ok = bool(insert(path.read_bytes(), path.suffix.lower().lstrip("."), path.stem))
            except OSError:
                logger.warning("Could not read dropped picture %s", path, exc_info=True)
        if not ok:
            QMessageBox.warning(
                self,
                safe_tr("插入图片"),
                safe_tr("无法插入图片“{name}”。").format(name=path.name),
            )
        return ok

    def closeEvent(self, event: QCloseEvent) -> None:
        """Intercept window close to prompt for unsaved changes and emit signal."""
        if getattr(self, "_is_closed", False):
            event.accept()
            return
        if getattr(self, "_in_close_event", False):
            event.accept()
            return

        self._in_close_event = True
        try:
            if self.maybe_save_prompt():
                self._is_closed = True
                from atboffice.core.diagnostics import record_action

                record_action("window_close_accepted", "base_window", {"app_name": self.app_name})

                # The user saved or discarded changes: the crash-recovery draft is obsolete.
                try:
                    self.recovery_service.clear_draft()
                except Exception as exc:
                    logger.debug("Could not clear recovery draft: %s", exc)
                self._discard_restored_draft()
                self.cleanup_resources()

                event.accept()
                # Never spin the event loop or flush DeferredDelete here: Qt is still inside
                # QWidget::close() for this window. WindowManager keeps the window alive
                # until control returns to the outer event loop.
                self.window_closed.emit(self)
            else:
                event.ignore()
        finally:
            self._in_close_event = False

    def init_task_pane_dock(self, doc_type_name: str = "文档") -> Any:
        """Initialize and attach universal TaskPaneDock to right dock area."""
        from PySide6.QtCore import Qt

        from atboffice.ui.components.task_pane import TaskPaneDock
        from atboffice.ui.panes.clipboard_pane import ClipboardHistory, ClipboardTaskPane

        if self.task_pane_dock is None:
            self.task_pane_dock = TaskPaneDock(self)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.task_pane_dock)
            self.task_pane_dock.action_requested.connect(self._on_task_pane_action)
            self.task_pane_dock.visibilityChanged.connect(self._on_task_pane_visibility_changed)

            # Register 24-item Office Clipboard Task Pane
            self.clipboard_pane = ClipboardTaskPane(
                parent=self.task_pane_dock, history=ClipboardHistory.instance()
            )
            self.clipboard_pane.item_clicked.connect(self._on_clipboard_item_clicked)
            self.clipboard_pane.paste_all_requested.connect(self._on_clipboard_paste_all)
            self.task_pane_dock.register_pane("clipboard", safe_tr("剪贴板"), self.clipboard_pane)

            self.task_pane_dock.hide()
        return self.task_pane_dock

    def init_command_search_box(self) -> Any:
        """Initialize and attach universal CommandSearchBox to top right of menu bar."""
        if getattr(self, "command_search_box", None) is None:
            from PySide6.QtCore import Qt

            from atboffice.ui.components.command_search_box import CommandSearchBox

            reg = getattr(self, "action_registry", None)
            if (
                reg is None
                and hasattr(self, "menu_bar")
                and hasattr(self.menu_bar, "action_registry")
            ):
                reg = self.menu_bar.action_registry

            self.command_search_box = CommandSearchBox(action_registry=reg, parent=self)
            if hasattr(self, "menu_bar") and self.menu_bar is not None:
                self.menu_bar.setCornerWidget(self.command_search_box, Qt.Corner.TopRightCorner)
            elif self.menuBar() is not None:
                self.menuBar().setCornerWidget(self.command_search_box, Qt.Corner.TopRightCorner)

        return self.command_search_box

    def _paste_into_document(self) -> None:
        """Paste the system clipboard into the document (not into the task pane's focus)."""
        target = self.centralWidget()
        if target is not None and hasattr(target, "paste"):
            target.paste()
        else:
            self.paste()

    def _paste_clip_image(self, item: Any) -> bool:
        """Insert an image clip through the editor's picture adapter."""
        mime = getattr(item, "mime_data", None)
        if not (
            getattr(item, "item_type", "") == "image"
            and mime is not None
            and mime.hasImage()
            and hasattr(self, "insert_image_bytes")
        ):
            return False
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage

        image = QImage(mime.imageData())
        if image.isNull():
            return False
        buf = QByteArray()
        dev = QBuffer(buf)
        dev.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(dev, "PNG")
        dev.close()
        return bool(self.insert_image_bytes(bytes(buf.data()), "png", safe_tr("剪贴板图片")))

    def _on_clipboard_item_clicked(self, item: Any) -> None:
        """Paste a clip: images go through the editor's picture adapter, the rest via Paste."""
        if not self._paste_clip_image(item):
            self._paste_into_document()

    def _on_clipboard_paste_all(self, items: list[Any]) -> None:
        """Paste All: text clips as one paste separated by line breaks, images in order.

        Line breaks become paragraph breaks in Quire and Lectern and successive rows
        in Ledger.
        """
        from atboffice.ui.panes.clipboard_pane import ClipItem

        history = getattr(self.clipboard_pane, "history", None)
        texts: list[str] = []

        def flush_text() -> None:
            if not texts or history is None:
                return
            history.put_on_clipboard(ClipItem(text="\n".join(texts)))
            texts.clear()
            self._paste_into_document()

        for item in items:
            if getattr(item, "item_type", "") == "image":
                flush_text()
                self._paste_clip_image(item)
            elif getattr(item, "text", ""):
                texts.append(item.text.rstrip("\r\n"))
        flush_text()

    def open_clipboard_pane(self) -> None:
        """Open or activate the Office Clipboard task pane."""
        if self.task_pane_dock is not None:
            self.task_pane_dock.show()
            self.task_pane_dock.show_pane("clipboard")

    def toggle_task_pane(self, pane_id: str | None = None) -> None:
        """Toggle or switch active task pane."""
        if self.task_pane_dock is not None:
            self.task_pane_dock.toggle_task_pane(pane_id)

    def show_task_pane(self, pane_id: str) -> None:
        """Display specified task pane."""
        if self.task_pane_dock is not None:
            self.task_pane_dock.show_pane(pane_id)

    def init_context_pane_follow(
        self, sets: list[Any], pane_aliases: dict[str, str] | None = None
    ) -> Any:
        """Initialize contextual task pane auto-follow (``RB.follow``) on TaskPaneDock."""
        reg = getattr(self, "action_registry", None)
        if self.task_pane_dock is None or reg is None:
            return None
        from atboffice.ui.panes.context_tools_pane import TaskPaneFollowController

        self.context_pane_controller = TaskPaneFollowController(
            window=self,
            task_pane_dock=self.task_pane_dock,
            action_registry=reg,
            sets=sets,
            pane_aliases=pane_aliases,
        )
        return self.context_pane_controller

    def notify_selection_context(self, context_kind: str | None) -> None:
        """Synchronize contextual task pane (and Ribbon if built) with selection."""
        ctrl = getattr(self, "context_pane_controller", None)
        if ctrl is not None:
            ctrl.sync_context(context_kind)
        ribbon = getattr(self, "_ribbon_bar", None)
        if ribbon is not None and hasattr(ribbon, "refresh_context"):
            ribbon.refresh_context()

    def _on_task_pane_visibility_changed(self, visible: bool) -> None:
        """Sync check state in view menu when task pane is opened or closed."""
        if hasattr(self, "menu_bar") and hasattr(self.menu_bar, "action_map"):
            if "taskPane" in self.menu_bar.action_map:
                self.menu_bar.action_map["taskPane"].setChecked(visible)

    def _on_task_pane_action(self, action: str) -> None:
        """Handle common action link clicks originating from task panes."""
        if action == "open_file":
            self.open_file_dialog()
        elif action == "new_blank":
            self.new_file()
        elif action == "new_web":
            self.new_web_page()
        elif action == "templates":
            self.show_templates_dialog()
        elif action == "help":
            self.show_help()
        elif action.startswith("search:"):
            query = action.split(":", 1)[1].strip()
            box = getattr(self, "command_search_box", None)
            if box is None and hasattr(self, "init_command_search_box"):
                box = self.init_command_search_box()
            if box is not None and hasattr(box, "search_query"):
                box.search_query(query)
            else:
                self.show_help()

    THUMBNAIL_WIDTH = 240

    def render_thumbnail(self, width: int = THUMBNAIL_WIDTH) -> Any:
        """QImage preview of page 1 / the grid / slide 1 (subclass hook; None = none)."""
        return None

    def _cache_thumbnail(self, path: Path, recent: Any) -> None:
        try:
            image = self.render_thumbnail()
        except Exception:
            logger.debug("Thumbnail rendering failed for %s", path, exc_info=True)
            return
        if image is not None:
            recent.save_thumbnail(path, image)

    def undo_history(self, kind: str) -> list[str]:
        """Labels of the undo (or redo) history, most recent first."""
        self.flush_pending_edits()
        svc = self.undo_service()
        return svc.labels(kind) if svc is not None else []

    def undo_steps(self, kind: str, steps: int) -> None:
        """Undo (or redo) ``steps`` actions at once (Undo/Redo drop-down)."""
        self.flush_pending_edits()
        svc = self.undo_service()
        if svc is not None:
            if svc.undo_steps(kind, steps):
                self.after_undo_redo()
            return
        for _ in range(max(0, steps)):
            self._undo_redo(kind)

    def attach_undo_history(self) -> None:
        """Make the toolbar Undo/Redo drop-downs list the real history."""
        from atboffice.ui.components.undo_history import attach_undo_history

        attach_undo_history(self)

    def new_web_page(self) -> None:
        """New Document pane > Blank Web page (editors without a web view: a new document)."""
        self.new_file()

    def show_templates_dialog(self) -> int:
        """Open the Templates dialog to choose and instantiate a template."""
        from atboffice.ui.dialogs.templates_dialog import TemplatesDialog

        app_name = getattr(self, "app_name", "").lower()
        dlg = TemplatesDialog(app=app_name if app_name else None, parent=self)
        res = dlg.exec()
        if res == TemplatesDialog.DialogCode.Accepted:
            selected_id = dlg.get_selected_template_id()
            if selected_id:
                # load_template opens another editor's template in a window of that editor.
                self.load_template(selected_id)
        return res

    def show_status_message(self, message: str, timeout: int | None = None) -> None:
        """Show a transient message in the status bar (editors may override)."""
        if timeout is None:
            from atboffice.core.settings import get_app_settings

            timeout = get_app_settings().get_status_bar_timeout()
        bar = self.statusBar()
        if bar is not None and hasattr(bar, "showMessage"):
            bar.showMessage(message, timeout)

    def show_security_options(self) -> bool:
        """Tools > Security Options: set, change or remove the password to open the file."""
        from atboffice.ui.dialogs.in_app_save_as_dialog import SecurityOptionsDialog

        current = self._package_password or ""
        dlg = SecurityOptionsDialog({"password": current}, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        new_password = str(dlg.get_security_options().get("password") or "")
        if new_password == current:
            return False
        suffix = self.current_file_path.suffix.lower() if self.current_file_path else ""
        if new_password and suffix and suffix not in ENCRYPTABLE_SUFFIXES:
            QMessageBox.warning(
                self,
                safe_tr("安全选项"),
                safe_tr("此文件格式不支持密码加密。请另存为 Office Open XML 格式后再设置密码。"),
            )
            return False
        self._package_password = new_password or None
        self.set_modified(True)
        self.show_status_message(
            safe_tr("保存时将使用密码加密此文档。")
            if new_password
            else safe_tr("保存时将删除此文档的密码。")
        )
        return True

    def show_document_properties_dialog(self) -> int:
        """Open 5-tab Document Properties dialog."""
        from atboffice.ui.dialogs.document_properties_dialog import (
            DocumentPropertiesDialog,
        )

        meta = self.get_document_metadata()
        dlg = DocumentPropertiesDialog(meta, self)
        res = dlg.exec()
        if res == DocumentPropertiesDialog.DialogCode.Accepted:
            self.set_document_metadata(dlg.metadata)
        return res

    # -- Document properties (docProps/core.xml, app.xml, custom.xml) ----------

    @staticmethod
    def _load_doc_props(path: Path, password: str | None) -> Any:
        """Read the properties of an opened OOXML package (None for other formats)."""
        from atboffice.model.content_type import mismatched_extension
        from atboffice.vfs.doc_props import OOXML_SUFFIXES, read_doc_props

        if (mismatched_extension(path) or path.suffix.lower()) not in OOXML_SUFFIXES:
            return None
        try:
            data = path.read_bytes()
            from atboffice.vfs.crypto import decrypt_package, is_encrypted_package

            if is_encrypted_package(data):
                if not password:
                    return None
                data = decrypt_package(data, password)
            return read_doc_props(data)
        except Exception:
            logger.exception("Could not read document properties of %s", path)
            return None

    def _write_doc_props(self, staged: Path) -> None:
        """Write the File > Properties values into a freshly saved OOXML package."""
        props = getattr(self, "_doc_props", None)
        if props is None:
            return
        from atboffice.vfs.doc_props import OOXML_SUFFIXES, apply_doc_props

        if staged.suffix.lower() not in OOXML_SUFFIXES:
            return
        staged.write_bytes(apply_doc_props(staged.read_bytes(), props))

    def document_statistics(self) -> dict[str, int]:
        """Counts for the Statistics tab (subclass hook): pages, words, sheets, slides..."""
        return {}

    def get_document_metadata(self) -> Any:
        """Return document metadata for properties dialog."""
        import datetime

        from atboffice.ui.dialogs.document_properties_dialog import DocumentMetadata
        from atboffice.vfs.doc_props import DocProps

        props = getattr(self, "_doc_props", None) or DocProps()
        now = datetime.datetime.now()
        path = self.current_file_path
        modified = props.modified
        if modified is None and path is not None and path.exists():
            modified = datetime.datetime.fromtimestamp(path.stat().st_mtime)
        meta = DocumentMetadata(
            file_path=path,
            file_type=f"{self.app_name} 文档",
            title=props.title,
            subject=props.subject,
            author=props.author,
            manager=props.manager,
            company=props.company,
            category=props.category,
            keywords=props.keywords,
            comments=props.comments,
            hyperlink_base=props.hyperlink_base,
            template=props.template or "Normal",
            created=props.created or now,
            modified=modified or now,
            accessed=now,
            last_saved_by=props.last_saved_by,
            revision=props.revision or 1,
            total_editing_time=props.total_editing_time,
            custom_properties={k: dict(v) for k, v in props.custom.items()},
        )
        for key, value in self.document_statistics().items():
            if hasattr(meta, key):
                setattr(meta, key, int(value))
        return meta

    def set_document_metadata(self, metadata: Any) -> None:
        """Store edited properties; they are written into the package on the next save."""
        from atboffice.vfs.doc_props import DocProps

        props = getattr(self, "_doc_props", None) or DocProps()
        for attr in (
            "title",
            "subject",
            "author",
            "manager",
            "company",
            "category",
            "keywords",
            "comments",
            "hyperlink_base",
        ):
            setattr(props, attr, str(getattr(metadata, attr, "") or ""))
        props.custom = {k: dict(v) for k, v in metadata.custom_properties.items()}
        self._doc_props = props
        self._document_metadata = metadata
        self.set_modified(True)

    def retranslate_ui(self) -> None:
        """Update localized UI strings when application language changes."""
        self.update_window_title()
        if self._agent_indicator is not None and is_alive(self._agent_indicator):
            self._agent_indicator.retranslate_ui()
        if self.task_pane_dock is not None:
            self.task_pane_dock.retranslate_ui()
        if getattr(self, "context_pane_controller", None) is not None:
            self.context_pane_controller.retranslate_ui()
        if getattr(self, "command_search_box", None) is not None:
            self.command_search_box.retranslate_ui()
        if getattr(self, "clipboard_pane", None) is not None:
            self.clipboard_pane.retranslate_ui()
        if getattr(self, "selection_pane", None) is not None and is_alive(self.selection_pane):
            self.selection_pane.retranslate_ui()
        if getattr(self, "_ribbon_bar", None) is not None:
            self._ribbon_bar.retranslate_ui()
        for toolbar in self.findChildren(OfficeToolBar):
            toolbar.retranslate_ui()
        reg = getattr(self, "action_registry", None)
        if reg is not None:
            for aid, src_lbl, src_tip in (
                ("recent_files", "最近使用的文件", "打开最近使用的文档"),
                ("file_exit", "退出(&x)", "退出应用程序。"),
            ):
                act = reg.get_action(aid)
                if act is not None:
                    act.setText(safe_tr(src_lbl))
                    act.setToolTip(safe_tr(src_tip))
                    act.setStatusTip(safe_tr(src_tip))
