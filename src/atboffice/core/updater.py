# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Asynchronous update checker and installer orchestration for ATBOffice."""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass

import requests
import shiboken6
from PySide6.QtCore import QCoreApplication, QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.core.update_service import (
    DEFAULT_APP_NAME,
    DEFAULT_GITHUB_REPO,
    InstallResult,
    UpdateCancelledError,
    UpdateChecksumError,
    UpdateEnvironmentError,
    UpdateInfo,
    UpdatePermissionError,
    UpdateService,
    compare_versions,
    default_update_config,
    launch_deferred_installer,
)
from atboffice.ui.dialogs.update_dialog import UpdateDialog

logger = logging.getLogger(__name__)

DEFAULT_LATEST_JSON_URL = (
    f"https://github.com/{DEFAULT_GITHUB_REPO}/releases/latest/download/latest.json"
)
#: Backward-compatible alias pointing to the unified latest.json manifest URL.
DEFAULT_RELEASES_API = DEFAULT_LATEST_JSON_URL

#: Seconds the release request may take; quitting waits at most a little longer.
REQUEST_TIMEOUT_S = 10.0

#: Settings key of the release the person chose to skip; it is not offered again.
SKIPPED_VERSION_KEY = "update/skipped_version"


@dataclass
class VersionInfo:
    """Release information presented in UpdateDialog and passed to in-app installer."""

    version: str
    tag_name: str
    name: str
    body: str
    html_url: str
    published_at: str
    download_url: str = ""
    checksum: str = ""
    platform_key: str = ""
    package_format: str = ""

    @property
    def supports_in_app_install(self) -> bool:
        """Return True when manifest metadata includes package URL, checksum, and format."""
        return bool(self.download_url and self.checksum and self.package_format)

    def to_update_info(self) -> UpdateInfo | None:
        """Convert to UpdateInfo for UpdateService.download_and_install(), if supported."""
        if not self.supports_in_app_install:
            return None
        return UpdateInfo(
            version=self.version,
            notes=self.body,
            pub_date=self.published_at,
            checksum=self.checksum,
            download_url=self.download_url,
            platform_key=self.platform_key,
            package_format=self.package_format,
            html_url=self.html_url,
        )

    @classmethod
    def from_update_info(
        cls,
        info: UpdateInfo,
        app_name: str = DEFAULT_APP_NAME,
    ) -> VersionInfo:
        """Build VersionInfo from a validated UpdateInfo manifest entry."""
        clean_ver = info.version.strip().lstrip("vV")
        tag_name = f"v{clean_ver}" if clean_ver else ""
        return cls(
            version=clean_ver,
            tag_name=tag_name,
            name=f"{app_name} {tag_name}".strip(),
            body=info.notes,
            html_url=info.html_url or f"https://github.com/{DEFAULT_GITHUB_REPO}/releases",
            published_at=info.pub_date,
            download_url=info.download_url,
            checksum=info.checksum,
            platform_key=info.platform_key,
            package_format=info.package_format,
        )


def format_update_error(exc: Exception) -> str:
    """Convert any update exception into a concise, single-line localized message."""
    if isinstance(exc, UpdateCancelledError):
        return safe_tr("已取消更新")
    if isinstance(exc, UpdatePermissionError):
        return safe_tr("更新失败：安装目录只读或无写入权限")
    if isinstance(exc, UpdateEnvironmentError):
        return safe_tr("当前运行环境不支持应用内更新，请前往浏览器下载")
    if isinstance(exc, UpdateChecksumError):
        return safe_tr("更新失败：安装包校验和不匹配")

    exc_str = str(exc).lower()

    if isinstance(exc, (requests.Timeout, TimeoutError)) or (
        "timeout" in exc_str or "timed out" in exc_str
    ):
        return safe_tr("检查更新失败：网络请求超时")

    network_keywords = (
        "connection",
        "nodename",
        "servname",
        "dns",
        "network",
        "socket",
        "unreachable",
    )
    if isinstance(exc, requests.ConnectionError) or any(k in exc_str for k in network_keywords):
        return safe_tr("网络连接失败，请检查网络设置")

    resp = getattr(exc, "response", None)
    status_code = getattr(resp, "status_code", None)
    if status_code:
        return safe_tr("检查更新失败：HTTP {code}").format(code=status_code)
    if isinstance(exc, requests.HTTPError) or "httperror" in type(exc).__name__.lower():
        match = re.search(r"\b([45]\d{2})\b", exc_str)
        if match:
            return safe_tr("检查更新失败：HTTP {code}").format(code=match.group(1))

    match = re.search(r"\b(?:http\s+|status\s+|error\s+)([45]\d{2})\b", exc_str)
    if match:
        return safe_tr("检查更新失败：HTTP {code}").format(code=match.group(1))

    return safe_tr("更新失败，请稍后重试")


class UpdateCheckWorker(QThread):
    """Background worker thread to query GitHub Releases latest.json manifest."""

    check_completed = Signal(bool, object)  # (has_update, VersionInfo | None)
    check_failed = Signal(str)  # (error_message)

    def __init__(
        self,
        current_version: str,
        api_url: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.current_version = current_version
        self.api_url = api_url or DEFAULT_LATEST_JSON_URL
        #: Whether someone asked for this check, so its outcome is always shown.
        self.manual = False
        #: Window the result dialog belongs to (the last one that asked).
        self.owner: QWidget | None = None

    def run(self) -> None:
        """Fetch latest.json release manifest without blocking the UI thread."""
        config = default_update_config(
            current_version=self.current_version,
            manifest_url_override=self.api_url,
        )
        service = UpdateService(config)
        try:
            update_info = service.check_for_updates()
            if self.isInterruptionRequested():
                return
            if update_info is None:
                self.check_completed.emit(False, None)
                return

            info = VersionInfo.from_update_info(update_info, app_name=config.app_name)
            self.check_completed.emit(True, info)
        except requests.HTTPError as exc:
            if self.isInterruptionRequested():
                return
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code == 404:
                # GitHub answers 404 when no release or no latest.json is published yet.
                self.check_completed.emit(False, None)
                return
            logger.warning("Update check HTTP error: %s", exc)
            self.check_failed.emit(format_update_error(exc))
        except Exception as exc:
            if self.isInterruptionRequested():
                return
            logger.warning("Update check failed: %s", exc)
            self.check_failed.emit(format_update_error(exc))


class UpdateInstallWorker(QObject):
    """Background worker executed inside a QThread to download, verify, and install."""

    status_changed = Signal(str)
    stage_changed = Signal(str)
    progress_indeterminate = Signal()
    progress_changed = Signal(int)
    install_completed = Signal(object)  # InstallResult
    cancelled = Signal()
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        service: UpdateService,
        info: UpdateInfo,
    ) -> None:
        super().__init__()
        self._service = service
        self._info = info
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        """Signal the running download/verify loop to abort cleanly."""
        self._cancel_event.set()

    def run(self) -> None:
        """Download, verify SHA256, and apply the platform update."""
        try:
            self.stage_changed.emit("preflight")
            self.progress_indeterminate.emit()
            self.status_changed.emit(safe_tr("正在检查安装环境..."))

            def _on_progress(downloaded: int, total: int) -> None:
                pct = int(downloaded * 100 / total) if total > 0 else 0
                pct = max(0, min(100, pct))
                self.progress_changed.emit(pct)
                self.status_changed.emit(safe_tr("正在下载更新... {pct}%").format(pct=pct))

            def _on_status(stage: str) -> None:
                self.stage_changed.emit(stage)
                if stage == "downloading":
                    self.progress_changed.emit(0)
                    self.status_changed.emit(safe_tr("正在下载更新... {pct}%").format(pct=0))
                elif stage == "verifying":
                    self.progress_indeterminate.emit()
                    self.status_changed.emit(safe_tr("正在校验文件完整性..."))
                elif stage == "installing":
                    self.progress_indeterminate.emit()
                    self.status_changed.emit(safe_tr("正在安装更新..."))

            result = self._service.download_and_install(
                self._info,
                on_progress=_on_progress,
                on_status=_on_status,
                cancel_check=self._cancel_event.is_set,
            )
            self.install_completed.emit(result)
        except UpdateCancelledError:
            self.cancelled.emit()
        except Exception as exc:
            logger.exception("In-app auto-update failed")
            self.failed.emit(format_update_error(exc))
        finally:
            self.finished.emit()


def _schedule_hard_exit(delay_ms: int = 1500) -> None:
    """Fallback hard exit in case background threads or native hooks delay Qt quit."""
    QTimer.singleShot(delay_ms, lambda: os._exit(0))


def finalize_update_restart(
    result: InstallResult,
    app_name: str = DEFAULT_APP_NAME,
    parent: QWidget | None = None,
) -> bool:
    """Prompt the user, close windows safely, launch deferred Windows helper, and quit.

    Returns:
        True if the application proceeded to quit; False if the user cancelled closing
        an unsaved document.
    """
    if result.auto_relaunching:
        message = safe_tr(
            "{app} v{ver} 已下载并校验完成。点击确定后将关闭程序、完成更新并自动重启。"
        ).format(app=app_name, ver=result.version)
    else:
        message = safe_tr("{app} 已更新至 v{ver}。点击确定后将退出程序，请重新启动应用。").format(
            app=app_name, ver=result.version
        )

    QMessageBox.information(
        parent,
        safe_tr("更新完成"),
        message,
    )

    from atboffice.core.window_manager import WindowManager

    wm = WindowManager.get_instance()
    if not wm.quit_application():
        return False

    if result.deferred_command:
        launch_deferred_installer(result)

    app = QApplication.instance()
    if app is not None:
        app.quit()
        _schedule_hard_exit()
    else:
        os._exit(0)
    return True


# Running checks. The workers have no Qt parent, so closing the window that
# started a check can't destroy a thread that is still running; they are
# released when they finish, and waited for when the application quits.
_active_workers: set[UpdateCheckWorker] = set()
_quit_hook_installed = False


def _release_worker(worker: UpdateCheckWorker) -> None:
    _active_workers.discard(worker)
    worker.deleteLater()


def stop_update_checks(timeout_s: float = REQUEST_TIMEOUT_S + 1.0) -> None:
    """Ask running checks to stop and wait for their threads to end."""
    for worker in list(_active_workers):
        worker.requestInterruption()
        worker.wait(int(timeout_s * 1000))
        _active_workers.discard(worker)


def _install_quit_hook() -> None:
    global _quit_hook_installed
    app = QCoreApplication.instance()
    if app is None or _quit_hook_installed:
        return
    app.aboutToQuit.connect(stop_update_checks)
    _quit_hook_installed = True


def skipped_version() -> str:
    """The release version the person chose to skip, or ""."""
    from atboffice.core.settings import get_app_settings

    return str(get_app_settings().get_value(SKIPPED_VERSION_KEY, "") or "").strip()


def skip_version(ver: str) -> None:
    """Stop offering release ``ver``; a later release is offered again."""
    from atboffice.core.settings import get_app_settings

    get_app_settings().set_value(SKIPPED_VERSION_KEY, ver.strip().lstrip("vV"))


def _is_skipped(info: VersionInfo) -> bool:
    skipped = skipped_version()
    return bool(skipped) and compare_versions(skipped, info.version) <= 0


def _alive(widget: QWidget | None) -> QWidget | None:
    """``widget`` if it still exists (the window may have closed meanwhile)."""
    return widget if widget is not None and shiboken6.isValid(widget) else None


def check_for_updates(
    parent: QWidget | None = None,
    manual: bool = True,
    api_url: str | None = None,
) -> None:
    """Trigger update check.

    If manual is True, shows feedback dialogs on up-to-date and failure.
    If manual is False (background check), silently ignores failures.
    No-ops completely on Mac App Store (.pkg) builds.
    """
    from atboffice.core.distribution import is_mas_build

    if is_mas_build():
        return

    from atboffice import __version__

    running = next((w for w in _active_workers if w.isRunning()), None)
    if running is not None:
        # One check at a time: a repeated click joins the check in flight.
        if manual:
            running.manual = True
            running.owner = parent
        return

    worker = UpdateCheckWorker(current_version=__version__, api_url=api_url)
    worker.manual = manual
    worker.owner = parent
    _active_workers.add(worker)
    _install_quit_hook()

    def on_success(has_update: bool, info: VersionInfo | None) -> None:
        owner = _alive(worker.owner)
        if has_update and info is not None and not _is_skipped(info):
            dlg = UpdateDialog(info=info, current_version=__version__, parent=owner)
            dlg.exec()
        elif worker.manual and has_update and info is not None:
            QMessageBox.information(
                owner,
                safe_tr("检查更新"),
                safe_tr("您已跳过 ATBOffice v{ver}。有更高的版本发布时会再提醒您。").format(
                    ver=info.version
                ),
            )
        elif worker.manual:
            QMessageBox.information(
                owner,
                safe_tr("检查更新"),
                safe_tr("您使用的是最新版本 ATBOffice (v{ver})，暂无可用更新。").format(
                    ver=__version__
                ),
            )

    def on_error(err_msg: str) -> None:
        if worker.manual:
            QMessageBox.warning(_alive(worker.owner), safe_tr("检查更新失败"), err_msg)

    worker.check_completed.connect(on_success)
    worker.check_failed.connect(on_error)
    worker.finished.connect(lambda: _release_worker(worker))
    worker.start()


__all__ = [
    "DEFAULT_LATEST_JSON_URL",
    "DEFAULT_RELEASES_API",
    "REQUEST_TIMEOUT_S",
    "SKIPPED_VERSION_KEY",
    "UpdateCheckWorker",
    "UpdateDialog",
    "UpdateInstallWorker",
    "VersionInfo",
    "check_for_updates",
    "compare_versions",
    "finalize_update_restart",
    "format_update_error",
    "skip_version",
    "skipped_version",
    "stop_update_checks",
]
