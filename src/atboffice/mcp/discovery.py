# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""How ``atboffice --mcp`` finds the desktop application that is already running.

While the in-app server listens it keeps ``mcp-runtime.json`` in the per-user
state directory: the endpoint, this run's bearer token and the process that owns
them. The file is readable by its owner alone, replaced atomically, and removed
when the server stops. A crash can leave one behind, so a reader never trusts it
as it stands: the process must be alive *and* answer an authenticated ``/health``
request on the loopback address.

No ``PySide6`` here, directly or through an import: the bridge uses this module
in a process that must start without Qt.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from atboffice.utils.app_state import app_state_dir, process_alive, write_private_file

logger = logging.getLogger(__name__)

#: Names another file to use instead of the one in the state directory.
RUNTIME_FILE_ENV = "ATBOFFICE_MCP_RUNTIME_FILE"
RUNTIME_FILE_NAME = "mcp-runtime.json"

#: The only host a discovery entry may name.
LOOPBACK_HOST = "127.0.0.1"
HEALTH_PATH = "/health"
#: What ``/health`` calls this application, so another service that happens to
#: hold the port is not mistaken for it.
HEALTH_NAME = "atboffice"
HEALTH_TIMEOUT_S = 2.0
#: How long a connection may take before the server counts as busy rather than gone.
CONNECT_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class RuntimeInfo:
    """One running in-app server, as its discovery file describes it."""

    pid: int
    host: str
    port: int
    url: str
    token: str
    version: str = ""
    started_at: str = ""
    restrict_to_open_documents: bool = False

    def __repr__(self) -> str:
        # The token opens the person's documents; keep it out of logs.
        return f"<RuntimeInfo pid={self.pid} url={self.url}>"


def runtime_file_path() -> Path:
    """Where the discovery file is, honouring ``ATBOFFICE_MCP_RUNTIME_FILE``."""
    override = os.environ.get(RUNTIME_FILE_ENV, "").strip()
    return Path(override).expanduser() if override else app_state_dir() / RUNTIME_FILE_NAME


def write_runtime_file(
    *, host: str, port: int, token: str, restrict_to_open_documents: bool = False
) -> RuntimeInfo:
    """Publish this process's in-app server.

    Raises:
        OSError: The file could not be written.
    """
    from atboffice import __version__

    info = RuntimeInfo(
        pid=os.getpid(),
        host=host,
        port=port,
        url=f"http://{host}:{port}/mcp",
        token=token,
        version=__version__,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
        restrict_to_open_documents=restrict_to_open_documents,
    )
    write_private_file(runtime_file_path(), json.dumps(asdict(info), indent=2).encode("utf-8"))
    return info


def read_runtime_file() -> RuntimeInfo | None:
    """The discovery entry on disk, or None when there is none worth trying."""
    path = runtime_file_path()
    try:
        getuid = getattr(os, "getuid", None)
        if getuid is not None and path.stat().st_uid != getuid():
            logger.warning("Ignoring %s: it belongs to another user", path)
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("Could not read %s", path, exc_info=True)
        return None
    return _parse(payload)


def _parse(payload: Any) -> RuntimeInfo | None:
    """A validated entry; the bearer token must only ever go to this machine."""
    if not isinstance(payload, dict):
        return None
    try:
        pid, port = int(payload["pid"]), int(payload["port"])
        host, token = str(payload["host"]), str(payload["token"])
    except (KeyError, TypeError, ValueError):
        logger.warning("The MCP discovery file is incomplete")
        return None
    if host != LOOPBACK_HOST or not 0 < port < 65536 or pid <= 0 or not token:
        logger.warning("The MCP discovery file does not describe a local server")
        return None
    return RuntimeInfo(
        pid=pid,
        host=host,
        port=port,
        url=f"http://{host}:{port}/mcp",
        token=token,
        version=str(payload.get("version", "")),
        started_at=str(payload.get("started_at", "")),
        restrict_to_open_documents=bool(payload.get("restrict_to_open_documents", False)),
    )


def remove_runtime_file(*, pid: int | None = None) -> bool:
    """Delete the discovery file if ``pid`` (this process by default) wrote it.

    Returns whether a file was removed.
    """
    owner = os.getpid() if pid is None else pid
    info = read_runtime_file()
    if info is None or info.pid != owner:
        return False
    try:
        runtime_file_path().unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove %s", runtime_file_path(), exc_info=True)
        return False
    return True


def probe_health(info: RuntimeInfo, *, timeout: float = HEALTH_TIMEOUT_S) -> bool | None:
    """Ask the server whether it is there.

    Returns:
        True when it answered as this run of ATBOffice, False when something
        else (or nothing) holds the port, None when it did not answer in time.
    """
    # A plain connection: no proxy from the environment ever sees the token. Connecting
    # gets a longer wait than the answer, because Windows takes about two seconds to
    # refuse a connection to a loopback port nobody listens on. A listening server
    # accepts at once, however busy it is, so the wait costs nothing when it is there.
    connection = http.client.HTTPConnection(info.host, info.port, timeout=CONNECT_TIMEOUT_S)
    try:
        try:
            connection.connect()
        except TimeoutError:
            return None
        except OSError:
            return False
        if connection.sock is not None:
            connection.sock.settimeout(timeout)
        try:
            connection.request(
                "GET", HEALTH_PATH, headers={"Authorization": f"Bearer {info.token}"}
            )
            response = connection.getresponse()
            if response.status != 200:
                return False
            answer = json.loads(response.read(4096))
        except TimeoutError:
            return None
        except (OSError, ValueError, http.client.HTTPException):
            return False
    finally:
        connection.close()
    return (
        isinstance(answer, dict)
        and answer.get("name") == HEALTH_NAME
        and answer.get("pid") == info.pid
    )


def find_live_server() -> RuntimeInfo | None:
    """The desktop application's in-app server, if one is really running.

    A leftover from a run that crashed is deleted on the way. An application too
    busy to answer is still there: it is used, and answers when it can. Taking it
    for gone would leave two programs editing the same files.
    """
    info = read_runtime_file()
    if info is None:
        return None
    healthy = probe_health(info) if process_alive(info.pid) else False
    if healthy is None:
        logger.info("ATBOffice (process %s) is busy; connecting to it anyway", info.pid)
    if healthy is not False:
        return info
    if read_runtime_file() == info:
        logger.info("Removing the stale MCP discovery file of process %s", info.pid)
        remove_runtime_file(pid=info.pid)
    return None
