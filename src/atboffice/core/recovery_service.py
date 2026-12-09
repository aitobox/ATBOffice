# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Document auto-recovery and draft persistence service.

Manages periodic background snapshots and crash-recovery drafts for active documents.
Ensures timers and background tasks terminate cleanly upon window or application close.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer

if TYPE_CHECKING:
    from atboffice.ui.shell.base_window import BaseOfficeWindow

logger = logging.getLogger(__name__)


class RecoveryService(QObject):
    """Manages document autosave timers and recovery draft files for a window.

    Designed with robust lifecycle management so timers and worker threads
    stop cleanly and immediately during window close sequences.
    """

    DEFAULT_AUTOSAVE_INTERVAL_MS: int = 120000  # 2 minutes default

    def __init__(
        self,
        window: BaseOfficeWindow | None = None,
        recovery_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        """Initialize the recovery service for a target window.

        Args:
            window: Target office window being protected.
            recovery_dir: Directory where recovery drafts are written.
            parent: Optional QObject parent.
        """
        super().__init__(parent or window)
        self._window: BaseOfficeWindow | None = window
        self._recovery_dir: Path = recovery_dir or (
            Path(tempfile.gettempdir()) / "atboffice_recovery"
        )
        self._timer: QTimer = QTimer(self)
        self._timer.timeout.connect(self._on_autosave_timer_tick)
        self._interval_ms: int = self.DEFAULT_AUTOSAVE_INTERVAL_MS
        self._is_running: bool = False
        self._worker_thread: threading.Thread | None = None
        self._stop_event: threading.Event = threading.Event()
        self._lock: threading.Lock = threading.Lock()
        self._current_draft_file: Path | None = None
        # Names this window's drafts, so two windows editing documents with the
        # same name (two "Document1"s, or one file opened twice) never share one.
        self._token: str = uuid.uuid4().hex[:8]

        try:
            self._recovery_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            logger.warning("Could not create recovery directory %s: %s", self._recovery_dir, exc)

    @property
    def window(self) -> BaseOfficeWindow | None:
        """Return attached window instance."""
        return self._window

    @property
    def recovery_dir(self) -> Path:
        """Return directory where drafts are stored."""
        return self._recovery_dir

    def is_running(self) -> bool:
        """Check whether the autosave timer is currently active."""
        return self._is_running and self._timer.isActive()

    def start(self, interval_ms: int | None = None) -> None:
        """Start or restart the periodic autosave timer with the latest interval."""
        with self._lock:
            interval = (
                interval_ms if interval_ms is not None else self._interval_ms
            ) or self.DEFAULT_AUTOSAVE_INTERVAL_MS
            self._interval_ms = max(1000, int(interval))
            self._stop_event.clear()
            self._is_running = True
            self._timer.start(self._interval_ms)
            logger.debug("RecoveryService started with interval %d ms", self._interval_ms)

    def set_interval(self, interval_ms: int) -> None:
        """Update the autosave interval in milliseconds and restart the timer if active."""
        with self._lock:
            self._interval_ms = max(1000, int(interval_ms))
            if self._timer.isActive() or self._is_running:
                self._timer.start(self._interval_ms)
            logger.debug("RecoveryService interval updated to %d ms", self._interval_ms)

    def stop(self, timeout_ms: int = 1000) -> None:
        """Stop autosave timers and wait for background threads to terminate cleanly.

        Args:
            timeout_ms: Maximum milliseconds to wait for lingering background worker thread.
        """
        with self._lock:
            self._is_running = False
            self._stop_event.set()

            # 1. Stop pending QTimer instance cleanly
            try:
                if self._timer.isActive():
                    self._timer.stop()
            except (RuntimeError, Exception):
                pass

            # 2. Join background worker thread if active
            if self._worker_thread is not None and self._worker_thread.is_alive():
                logger.debug("Waiting for recovery worker thread to terminate...")
                self._worker_thread.join(timeout=timeout_ms / 1000.0)
                self._worker_thread = None

    def cleanup(self) -> None:
        """Full cleanup hook invoked during window close or destruction."""
        self.stop()
        self._window = None

    def trigger_autosave(self) -> bool:
        """Trigger an immediate autosave checkpoint if document is modified."""
        if self._window is None:
            return False

        try:
            is_modified = getattr(self._window, "is_modified", False)
            if callable(is_modified):
                is_modified = is_modified()
            if not is_modified:
                return False

            return self.save_draft()
        except Exception as exc:
            logger.warning("Autosave trigger encountered error: %s", exc)
            return False

    def save_draft(self, custom_content: bytes | None = None) -> bool:
        """Write a recovery draft file to disk.

        Args:
            custom_content: Optional raw bytes to write instead of reading from window.

        Returns:
            True if draft was written successfully.
        """
        if self._stop_event.is_set():
            return False

        target_path: Path | None = None
        try:
            doc_name: Any = "untitled"
            if self._window is not None:
                doc_name = getattr(self._window, "default_doc_name", "untitled")
            if callable(doc_name):
                doc_name = doc_name()
            doc_name = str(doc_name or "untitled")
            file_path = getattr(self._window, "current_file_path", None) if self._window else None
            base_name = file_path.stem if file_path else doc_name
            native_suffix = getattr(self._window, "recovery_suffix", None) if self._window else None
            # Drafts always use the editor's native format so they round-trip losslessly.
            ext = native_suffix or (file_path.suffix if file_path else ".bak")

            draft_filename = f"{base_name}_recovery_{os.getpid()}_{self._token}{ext}"
            target_path = self._recovery_dir / draft_filename
            self._recovery_dir.mkdir(parents=True, exist_ok=True)

            if custom_content is not None:
                target_path.write_bytes(custom_content)
            elif self._window is not None:
                do_save = getattr(self._window, "do_save", None)
                if not callable(do_save):
                    return False
                previous = getattr(self._window, "_is_autosaving", False)
                self._window._is_autosaving = True
                try:
                    saved = do_save(target_path)
                finally:
                    self._window._is_autosaving = previous
                if not saved:
                    target_path.unlink(missing_ok=True)
                    return False
                encrypt = getattr(self._window, "encrypt_saved_package", None)
                if callable(encrypt):
                    encrypt(target_path, ext)

            previous_draft = self._current_draft_file
            self._current_draft_file = target_path
            if previous_draft is not None and previous_draft != target_path:
                # The document was renamed (Save As): drop the draft under the old name.
                previous_draft.unlink(missing_ok=True)
            logger.debug("Saved recovery draft to %s", target_path)
            return True
        except Exception as exc:
            logger.warning("Failed to save recovery draft: %s", exc)
            if target_path is not None and target_path != self._current_draft_file:
                try:
                    target_path.unlink(missing_ok=True)
                except OSError:
                    pass
            return False

    def clear_draft(self) -> None:
        """Remove existing draft file upon successful user save or clean exit."""
        if self._current_draft_file is not None and self._current_draft_file.exists():
            try:
                self._current_draft_file.unlink(missing_ok=True)
                self._current_draft_file = None
            except Exception as exc:
                logger.warning("Could not remove draft %s: %s", self._current_draft_file, exc)

    def _on_autosave_timer_tick(self) -> None:
        """Timer callback triggering periodic autosave."""
        if not self._is_running or self._stop_event.is_set():
            return
        self.trigger_autosave()


DRAFT_NAME = re.compile(
    r"^(?P<name>.+)_recovery_(?P<pid>\d+)(?:_(?P<token>[0-9a-f]{8}))?(?P<ext>\.[A-Za-z0-9]+)$"
)


@dataclass
class RecoveryDraft:
    """An autosave draft left behind by an ATBOffice session that did not close cleanly."""

    path: Path
    name: str
    ext: str
    pid: int
    modified: float


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def default_recovery_dir() -> Path:
    return Path(tempfile.gettempdir()) / "atboffice_recovery"


def list_orphan_drafts(recovery_dir: Path | None = None) -> list[RecoveryDraft]:
    """Drafts whose owning process is gone (crash / forced quit), newest first."""
    folder = recovery_dir or default_recovery_dir()
    drafts: list[RecoveryDraft] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return drafts
    for entry in entries:
        m = DRAFT_NAME.match(entry.name)
        if m is None or not entry.is_file():
            continue
        pid = int(m.group("pid"))
        if _pid_alive(pid):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        drafts.append(RecoveryDraft(entry, m.group("name"), m.group("ext"), pid, mtime))
    drafts.sort(key=lambda d: d.modified, reverse=True)
    return drafts
