# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Software update dialog for ATBOffice supporting in-app cross-platform auto-upgrade."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThread, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QFont, QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from atboffice import __app_name__, __version__
from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import current_ui_colors

if TYPE_CHECKING:
    from atboffice.core.update_service import InstallResult, UpdateService
    from atboffice.core.updater import UpdateInstallWorker, VersionInfo


class ElidedLabel(QLabel):
    """Single-line fixed-height label that elides overflow to prevent layout jitter."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)
        self._apply_elide()

    def fullText(self) -> str:
        """Return the un-elided full text."""
        return self._full_text

    def setText(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text if text else "")
        self._apply_elide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        metrics = QFontMetrics(self.font())
        width = max(self.width(), 40)
        elided = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, width)
        super().setText(elided)


class UpdateDialog(QDialog):
    """Dialog displaying release notes and driving in-app download/verify/install."""

    def __init__(
        self,
        info: VersionInfo | None = None,
        current_version: str | None = None,
        parent: QWidget | None = None,
        update_service: UpdateService | None = None,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self.current_version = current_version or __version__
        self._update_service = update_service
        self._install_thread: QThread | None = None
        self._install_worker: UpdateInstallWorker | None = None
        self._is_installing = False
        self._current_stage = ""

        self.setMinimumSize(500, 380)
        self.resize(540, 420)

        self._build_ui()
        self.retranslate_ui()

    @property
    def _can_install_in_app(self) -> bool:
        return self.info is not None and getattr(self.info, "supports_in_app_install", False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # Title / Version header
        self.label_header = QLabel(self)
        header_font = QFont()
        header_font.setPointSize(15)
        header_font.setBold(True)
        self.label_header.setFont(header_font)
        layout.addWidget(self.label_header)

        # Version status message
        self.label_version = QLabel(self)
        self.label_version.setWordWrap(True)
        c = current_ui_colors(self)
        self.label_version.setStyleSheet(f"font-size: 13px; color: {c.text};")
        layout.addWidget(self.label_version)

        # Release prompt message
        self.label_prompt = QLabel(self)
        self.label_prompt.setWordWrap(True)
        self.label_prompt.setStyleSheet(f"font-size: 12px; color: {c.muted};")
        layout.addWidget(self.label_prompt)

        # Changelog section header
        self.label_notes_title = QLabel(self)
        notes_hdr_font = QFont()
        notes_hdr_font.setBold(True)
        self.label_notes_title.setFont(notes_hdr_font)
        layout.addWidget(self.label_notes_title)

        # Changelog / Release notes text edit
        self.text_notes = QPlainTextEdit(self)
        self.text_notes.setReadOnly(True)
        raw_notes = self.info.body if self.info is not None else ""
        self.text_notes.setPlainText(raw_notes or safe_tr("暂无详细更新日志。"))
        layout.addWidget(self.text_notes, stretch=1)

        # In-app update progress bar and compact elided status label
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.lbl_status = ElidedLabel("", self)
        self.lbl_status.setStyleSheet(f"font-size: 12px; color: {c.muted};")
        self.lbl_status.setVisible(False)
        layout.addWidget(self.lbl_status)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self.btn_skip = QPushButton(self)
        self.btn_skip.clicked.connect(self._on_skip_clicked)
        self.btn_skip.setEnabled(self.info is not None)
        btn_layout.addWidget(self.btn_skip)

        self.btn_manual_download = QPushButton(self)
        self.btn_manual_download.clicked.connect(self._open_release_page)
        self.btn_manual_download.setVisible(self._can_install_in_app)
        btn_layout.addWidget(self.btn_manual_download)

        btn_layout.addStretch(1)

        self.btn_later = QPushButton(self)
        self.btn_later.clicked.connect(self._on_later_clicked)
        btn_layout.addWidget(self.btn_later)

        self.btn_download = QPushButton(self)
        self.btn_download.setDefault(True)
        self.btn_download.setStyleSheet(
            f"background-color: {c.accent}; color: {c.on_accent}; font-weight: bold; "
            "padding: 6px 16px; border-radius: 4px;"
        )
        self.btn_download.clicked.connect(self._on_download_clicked)
        btn_layout.addWidget(self.btn_download)

        layout.addLayout(btn_layout)

    def _get_update_service(self) -> UpdateService:
        if self._update_service is not None:
            return self._update_service
        from atboffice.core.update_service import UpdateService, default_update_config

        return UpdateService(default_update_config(current_version=self.current_version))

    def _open_release_page(self) -> None:
        url = (
            self.info.html_url
            if self.info and self.info.html_url
            else "https://github.com/aitobox/ATBOffice/releases"
        )
        QDesktopServices.openUrl(QUrl(url))

    def _on_skip_clicked(self) -> None:
        """Stop offering this release; a later one is offered again."""
        if self._is_installing:
            return
        if self.info is not None:
            from atboffice.core.updater import skip_version

            skip_version(self.info.version)
        self.reject()

    def _on_later_clicked(self) -> None:
        if self._is_installing:
            if self._current_stage == "installing":
                return
            if self._install_worker is not None:
                self._install_worker.request_cancel()
                self.btn_later.setEnabled(False)
                self.lbl_status.setText(safe_tr("正在取消更新..."))
            return
        self.reject()

    def _on_download_clicked(self) -> None:
        if not self._can_install_in_app or self.info is None:
            self._open_release_page()
            self.accept()
            return

        if self._is_installing:
            return

        update_info = self.info.to_update_info()
        if update_info is None:
            self._open_release_page()
            self.accept()
            return

        from atboffice.core.updater import UpdateInstallWorker

        self._is_installing = True
        self._current_stage = "preflight"
        self.btn_download.setEnabled(False)
        self.btn_skip.setEnabled(False)
        self.btn_manual_download.setEnabled(False)
        self.btn_later.setText(safe_tr("取消(&C)"))
        self.btn_later.setEnabled(True)

        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.lbl_status.setVisible(True)
        c = current_ui_colors(self)
        self.lbl_status.setStyleSheet(f"font-size: 12px; color: {c.muted};")
        self.lbl_status.setText(safe_tr("正在准备更新..."))

        service = self._get_update_service()
        thread = QThread(self)
        worker = UpdateInstallWorker(service=service, info=update_info)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.status_changed.connect(self.lbl_status.setText)
        worker.stage_changed.connect(self._on_stage_changed)
        worker.progress_indeterminate.connect(self._set_progress_indeterminate)
        worker.progress_changed.connect(self._set_progress_value)
        worker.install_completed.connect(self._on_install_completed)
        worker.cancelled.connect(self._on_install_cancelled)
        worker.failed.connect(self._on_install_failed)

        # Directly from the worker's thread: closeEvent waits for the thread to end, and a
        # queued call would wait for closeEvent.
        worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
        # Nothing here deletes itself: _release_install_thread is the only owner.
        thread.finished.connect(self._on_thread_finished)

        self._install_thread = thread
        self._install_worker = worker
        thread.start()

    def _on_stage_changed(self, stage: str) -> None:
        self._current_stage = stage
        if stage == "installing":
            # Avoid interrupting atomic bundle/AppImage replacement mid-write.
            self.btn_later.setEnabled(False)

    def _set_progress_indeterminate(self) -> None:
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)

    def _set_progress_value(self, pct: int) -> None:
        self.progress_bar.setVisible(True)
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(pct)

    def _restore_idle_buttons(self) -> None:
        self.btn_download.setEnabled(True)
        self.btn_skip.setEnabled(self.info is not None)
        self.btn_manual_download.setEnabled(True)
        self.btn_later.setText(safe_tr("稍后提醒(&L)"))
        self.btn_later.setEnabled(True)

    def _on_install_completed(self, result: InstallResult) -> None:
        from atboffice.core.updater import finalize_update_restart

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.lbl_status.setText(safe_tr("更新完成"))

        app_name = (
            self._update_service.config.app_name
            if self._update_service is not None
            else __app_name__
        )
        did_quit = finalize_update_restart(result, app_name=app_name, parent=self)
        if did_quit:
            self.accept()
        else:
            self._is_installing = False
            self._current_stage = ""
            self.progress_bar.setVisible(False)
            self._restore_idle_buttons()

    def _on_install_cancelled(self) -> None:
        self.progress_bar.setVisible(False)
        self.lbl_status.setVisible(True)
        self.lbl_status.setText(safe_tr("已取消更新"))
        self._restore_idle_buttons()

    def _on_install_failed(self, err_msg: str) -> None:
        self.progress_bar.setVisible(False)
        self.lbl_status.setVisible(True)
        c = current_ui_colors(self)
        self.lbl_status.setStyleSheet(f"font-size: 12px; color: {c.accent};")
        self.lbl_status.setText(err_msg)
        self._restore_idle_buttons()

    def _on_thread_finished(self) -> None:
        if self.sender() not in (None, self._install_thread):
            return  # closing the dialog has already released that thread
        self._release_install_thread()

    def _release_install_thread(self, timeout_ms: int = 5000) -> bool:
        """Wait for the install thread to end, then let go of it and its worker.

        A thread still runs for a moment after its ``finished`` signal. Deleting the worker
        or the thread in that moment crashed or hung the application, so both are released
        here, on the UI thread, once the thread is gone. False if it did not end in time.
        """
        thread = self._install_thread
        if thread is not None:
            if not thread.wait(timeout_ms):
                return False
            thread.deleteLater()
        self._install_thread = None
        self._install_worker = None
        self._is_installing = False
        self._current_stage = ""
        return True

    def reject(self) -> None:
        """Esc cancels a running update, like the Cancel button, and keeps the dialog."""
        if self._is_installing:
            self._on_later_clicked()
            return
        super().reject()

    def done(self, result: int) -> None:
        """However the dialog ends, the thread it owns ends first."""
        self._release_install_thread()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._is_installing:
            if self._current_stage == "installing":
                event.ignore()
                return
            if self._install_worker is not None:
                self._install_worker.request_cancel()
        if not self._release_install_thread():
            # A stalled download: the dialog has to outlive its thread. It stops at the
            # next chunk or time-out and the dialog can be closed then.
            self.btn_later.setEnabled(False)
            self.lbl_status.setText(safe_tr("正在取消更新..."))
            event.ignore()
            return
        super().closeEvent(event)

    def retranslate_ui(self) -> None:
        """Update localized UI text across all widgets."""
        self.setWindowTitle(safe_tr("软件更新 — ATBOffice"))
        self.label_header.setText(safe_tr("发现新版本 ATBOffice"))

        new_ver = self.info.version if self.info else "1.0.1"
        msg = safe_tr(
            "有更高版本的 ATBOffice 可用。当前版本为 v{cur_ver}，最新版本为 v{new_ver}。"
        ).format(cur_ver=self.current_version, new_ver=new_ver)
        self.label_version.setText(msg)
        if self._can_install_in_app:
            self.label_prompt.setText(
                safe_tr("现在下载并安装更新吗？您的文档和最近打开的文件将保持原样。")
            )
            self.btn_download.setText(safe_tr("立即更新(&U)"))
        else:
            self.label_prompt.setText(
                safe_tr("现在下载更新吗？您的文档和最近打开的文件将保持原样。")
            )
            self.btn_download.setText(safe_tr("前往下载(&D)"))
        self.label_notes_title.setText(safe_tr("更新说明与日志："))
        self.btn_skip.setText(safe_tr("跳过此版本(&S)"))
        self.btn_manual_download.setText(safe_tr("浏览器下载(&B)"))
        if self._is_installing:
            self.btn_later.setText(safe_tr("取消(&C)"))
        else:
            self.btn_later.setText(safe_tr("稍后提醒(&L)"))
