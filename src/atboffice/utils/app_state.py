# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Where ATBOffice keeps per-user runtime files, and how it writes private ones.

Free of Qt on purpose: the MCP bridge reads these files in a process that never
loads ``PySide6``.
"""

from __future__ import annotations

import logging
import os
import sys
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)


def app_state_dir() -> Path:
    """The per-user directory for logs and runtime files (``~/.atboffice``)."""
    return Path.home() / ".atboffice"


def ensure_private_dir(directory: Path) -> None:
    """Create ``directory`` readable by its owner alone.

    A directory that already exists is only tightened when it is the
    application's own; one a person pointed an override at (``/tmp``, say) keeps
    its permissions.
    """
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory == app_state_dir() or app_state_dir() in directory.parents:
        try:
            directory.chmod(0o700)
        except OSError:
            logger.debug("Could not restrict %s to its owner", directory, exc_info=True)


def write_private_file(path: Path, payload: bytes) -> None:
    """Replace ``path`` atomically with a file only its owner can read.

    The bytes never exist under a wider mode: the scratch file is created
    ``0600`` and moved into place.
    """
    ensure_private_dir(path.parent)
    scratch = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    descriptor = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
        os.replace(scratch, path)
    except BaseException:
        scratch.unlink(missing_ok=True)
        raise


def process_alive(pid: int) -> bool:
    """Whether a process with ``pid`` is running."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        return _windows_process_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _windows_process_alive(pid: int) -> bool:
    """``process_alive`` for Windows, where ``os.kill(pid, 0)`` sends Ctrl+C."""
    import ctypes

    query_limited_information = 0x1000
    still_active = 259
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        access_denied = 5
        return bool(kernel32.GetLastError() == access_denied)
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
