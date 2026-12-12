# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Document auto-recovery and draft persistence service.

Manages periodic crash-recovery drafts for open documents. Each autosave tick takes a
snapshot of the document on the UI thread (a deep copy of the model, see
``BaseOfficeWindow.recovery_snapshot``) and serializes and encrypts that copy on a worker
thread, so a large document never freezes the window while its draft is written. The
draft is written to a temporary file and renamed into place, so it is never left half
written. Timers and the worker stop cleanly when the window or application closes.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import uuid
from collections.abc import Callable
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
        # Bumped by clear_draft(): a draft started before then is obsolete and dropped.
        self._generation: int = 0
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

    def stop(self, timeout_ms: int = 10000) -> None:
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
                pass  # The timer is already deleted by Qt at shutdown.

            worker = self._worker_thread

        # 2. Wait for an in-flight draft outside the lock: the worker takes the lock to
        # publish its result. The draft is renamed into place only once complete, so a
        # worker still running after the timeout can never leave a corrupt draft.
        if worker is not None and worker.is_alive():
            logger.debug("Waiting for recovery worker thread to terminate...")
            worker.join(timeout=timeout_ms / 1000.0)
            if worker.is_alive():
                logger.warning("Recovery draft still being written after %d ms", timeout_ms)

    def cleanup(self) -> None:
        """Full cleanup hook invoked during window close or destruction."""
        self.stop()
        self._window = None

    def trigger_autosave(self, wait: bool = False) -> bool:
        """Write a draft now if the document is modified.

        Args:
            wait: Block until the draft is on disk (tests, shutdown). Autosave ticks
                pass False so serialization stays off the UI thread.

        Returns:
            True if a draft was written (or, without ``wait``, started).
        """
        if self._window is None:
            return False

        try:
            is_modified = getattr(self._window, "is_modified", False)
            if callable(is_modified):
                is_modified = is_modified()
            if not is_modified:
                return False

            return self.save_draft(wait=wait)
        except Exception as exc:
            logger.warning("Autosave trigger encountered error: %s", exc)
            return False

    def is_writing(self) -> bool:
        """Return True while a draft is being serialized on the worker thread."""
        worker = self._worker_thread
        return worker is not None and worker.is_alive()

    def wait_for_draft(self, timeout_ms: int | None = None) -> bool:
        """Wait for an in-flight draft; True once no draft is being written."""
        worker = self._worker_thread
        if worker is not None and worker.is_alive():
            worker.join(None if timeout_ms is None else timeout_ms / 1000.0)
        return not self.is_writing()

    def _draft_target(self) -> tuple[Path, str]:
        """Return the draft path for the window's document and its extension."""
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
        return self._recovery_dir / draft_filename, ext

    def save_draft(self, custom_content: bytes | None = None, wait: bool = False) -> bool:
        """Write a recovery draft file to disk.

        The document is snapshotted here, on the calling (UI) thread; serialization and
        encryption of the snapshot run on a worker thread.

        Args:
            custom_content: Optional raw bytes to write instead of reading from window.
            wait: Block until the worker has finished and return its result.

        Returns:
            True if the draft was written, or (without ``wait``) handed to the worker.
        """
        if self._stop_event.is_set():
            return False
        if self.is_writing():
            if not wait:
                # The previous draft is still being written; the next tick catches up.
                logger.debug("Recovery draft still in progress; skipping this tick")
                return False
            self.wait_for_draft()

        try:
            target_path, ext = self._draft_target()
            self._recovery_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            logger.warning("Failed to prepare recovery draft: %s", exc)
            return False

        generation = self._generation
        result: dict[str, bool] = {}
        if custom_content is not None:
            # Already serialized: writing the bytes is cheap, so do it here.
            content = custom_content

            def write_bytes(path: Path) -> None:
                path.write_bytes(content)

            self._write_draft(write_bytes, target_path, generation, result)
            return result.get("ok", False)

        writer = self._snapshot_writer(ext)
        if writer is None:
            return False

        worker = threading.Thread(
            target=self._write_draft,
            args=(writer, target_path, generation, result),
            name="atboffice-recovery-draft",
            daemon=True,
        )
        self._worker_thread = worker
        worker.start()
        if wait:
            worker.join()
            return result.get("ok", False)
        return True

    def _snapshot_writer(self, ext: str) -> Callable[[Path], None] | None:
        """Snapshot the window's document; return a thread-safe writer for the copy."""
        window = self._window
        if window is None:
            return None
        previous = getattr(window, "_is_autosaving", False)
        window._is_autosaving = True
        try:
            snapshot = getattr(window, "recovery_snapshot", None)
            write_copy = snapshot() if callable(snapshot) else None
        except Exception:
            logger.warning("Could not snapshot the document for its draft", exc_info=True)
            write_copy = None
        finally:
            window._is_autosaving = previous

        encrypt_bytes = getattr(window, "recovery_encryptor", None)
        encrypt = encrypt_bytes(ext) if callable(encrypt_bytes) else None

        if write_copy is None:
            # No snapshot support: serialize on this thread, as before.
            return self._synchronous_writer(window, ext, encrypt)

        def writer(path: Path) -> None:
            write_copy(path)
            if encrypt is not None:
                path.write_bytes(encrypt(path.read_bytes()))

        return writer

    @staticmethod
    def _synchronous_writer(
        window: Any, ext: str, encrypt: Callable[[bytes], bytes] | None
    ) -> Callable[[Path], None] | None:
        """Serialize ``window`` on the UI thread into memory; the worker only writes bytes."""
        do_save = getattr(window, "do_save", None)
        if not callable(do_save):
            return None
        scratch_dir = Path(tempfile.mkdtemp(prefix="atboffice-draft-"))
        scratch = scratch_dir / f"draft{ext}"
        previous = getattr(window, "_is_autosaving", False)
        window._is_autosaving = True
        try:
            saved = do_save(scratch)
            data = scratch.read_bytes() if saved else None
        except Exception as exc:
            logger.warning("Failed to save recovery draft: %s", exc)
            data = None
        finally:
            window._is_autosaving = previous
            scratch.unlink(missing_ok=True)
            try:
                scratch_dir.rmdir()
            except OSError:
                pass  # The scratch folder is not empty or already gone.
        if data is None:
            return None
        payload = data

        def writer(path: Path) -> None:
            path.write_bytes(encrypt(payload) if encrypt is not None else payload)

        return writer

    def _write_draft(
        self,
        writer: Callable[[Path], None],
        target_path: Path,
        generation: int,
        result: dict[str, bool],
    ) -> None:
        """Worker: write the draft beside its target, then rename it into place."""
        partial = target_path.with_name(f".{target_path.name}.partial")
        try:
            writer(partial)
            with self._lock:
                if generation != self._generation:
                    # The document was saved or closed meanwhile: this draft is obsolete.
                    partial.unlink(missing_ok=True)
                    result["ok"] = False
                    return
                os.replace(partial, target_path)
                previous_draft = self._current_draft_file
                self._current_draft_file = target_path
            if previous_draft is not None and previous_draft != target_path:
                # The document was renamed (Save As): drop the draft under the old name.
                previous_draft.unlink(missing_ok=True)
            logger.debug("Saved recovery draft to %s", target_path)
            result["ok"] = True
        except Exception as exc:
            logger.warning("Failed to save recovery draft: %s", exc)
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass  # Best-effort removal of the partial draft.
            result["ok"] = False

    def clear_draft(self) -> None:
        """Remove existing draft file upon successful user save or clean exit.

        A draft still being written is dropped when it finishes instead of replacing
        the document the person just saved.
        """
        with self._lock:
            self._generation += 1
            draft = self._current_draft_file
            self._current_draft_file = None
        if draft is not None:
            try:
                draft.unlink(missing_ok=True)
            except Exception as exc:
                logger.warning("Could not remove draft %s: %s", draft, exc)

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


#: A draft still being written (see ``RecoveryService._write_draft``).
PARTIAL_NAME = re.compile(r"^\.(?P<draft>.+)\.partial$")


def _remove_stale_partial(entry: Path, draft_name: str) -> None:
    """Delete a half-written draft left by a process that ended while writing it."""
    m = DRAFT_NAME.match(draft_name)
    if m is None or _pid_alive(int(m.group("pid"))):
        return
    try:
        entry.unlink()
    except OSError:
        logger.debug("Could not remove the stale partial draft %s", entry, exc_info=True)


def list_orphan_drafts(recovery_dir: Path | None = None) -> list[RecoveryDraft]:
    """Drafts whose owning process is gone (crash / forced quit), newest first."""
    folder = recovery_dir or default_recovery_dir()
    drafts: list[RecoveryDraft] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return drafts
    for entry in entries:
        partial = PARTIAL_NAME.match(entry.name)
        if partial is not None:
            _remove_stale_partial(entry, partial.group("draft"))
            continue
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
