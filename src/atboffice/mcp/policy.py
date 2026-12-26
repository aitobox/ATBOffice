# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What an agent may do to files, decided in one place.

Two rules. Nothing replaces an existing file unless the call says ``overwrite``.
And in the desktop application the person can restrict agents to the documents
they have open: no other file is then opened, created or written. That
restriction belongs to the person at the screen, so a headless process, which
the client itself started, never applies it.

Each check returns None, or a :class:`Refusal` the tool turns into its error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atboffice.control.session import DocumentSession, SessionManager, session_path_key

#: The person allows agents to touch only the documents that are open.
ERROR_PERMISSION_DENIED = "permission_denied"
#: Writing there would replace a file, and the call did not say so.
ERROR_FILE_EXISTS = "file_exists"

#: Parameters through which an editing command reads or writes a file.
FILE_PARAMS = ("path", "image_path", "original")

_RESTRICTED = (
    "ATBOffice is set to let agents work only on the documents that are open; "
    "ask the person to open the document, or to turn that setting off"
)


@dataclass(frozen=True)
class Refusal:
    """Why a tool may not go ahead."""

    code: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


def check_open(path: Path, sessions: SessionManager, *, restricted: bool) -> Refusal | None:
    """Whether ``path`` may be opened."""
    if not restricted:
        return None
    session = sessions.find_by_path(path)
    if session is not None and session.has_window:
        return None
    return Refusal(ERROR_PERMISSION_DENIED, _RESTRICTED, {"path": str(path)})


def check_session(session: DocumentSession, *, restricted: bool) -> Refusal | None:
    """Whether an agent may work on ``session``.

    One it opened in the background before the person set the restriction is not
    a document the person has open.
    """
    if not restricted or session.has_window:
        return None
    return Refusal(ERROR_PERMISSION_DENIED, _RESTRICTED, {"session_id": session.session_id})


def check_command(params: dict[str, Any], *, restricted: bool) -> Refusal | None:
    """Whether an editing command may run with ``params``.

    A few commands take a file: a picture to insert, a chart template to read or
    write, an older version to compare with. Under the restriction those are
    other files like any other. Text such as a hyperlink's target is not a file
    access.
    """
    if not restricted:
        return None
    for name in FILE_PARAMS:
        if params.get(name):
            return Refusal(ERROR_PERMISSION_DENIED, _RESTRICTED, {name: str(params[name])})
    return None


def check_restricted(*, restricted: bool) -> Refusal | None:
    """Whether a tool that always writes or opens something new may run."""
    return Refusal(ERROR_PERMISSION_DENIED, _RESTRICTED) if restricted else None


def check_write(
    target: Path,
    sessions: SessionManager,
    *,
    own: DocumentSession | None,
    overwrite: bool,
    restricted: bool,
) -> Refusal | None:
    """Whether ``target`` may be written.

    ``own`` is the session being saved: its own file is always its to replace.
    An export passes None, because it must not replace the document either.
    """
    key = session_path_key(target)
    if own is not None and own.path_key == key:
        if own.never_saved and target.exists() and not overwrite:
            # Somebody put a file there since the document was created.
            return _exists(target)
        return None
    if restricted:
        return Refusal(ERROR_PERMISSION_DENIED, _RESTRICTED, {"path": str(target)})
    holder = sessions.find_by_path(target)
    if holder is not None:
        return Refusal(
            ERROR_FILE_EXISTS,
            "That file is an open document; choose another path, or close it first",
            {"path": str(target), "session_id": holder.session_id},
        )
    if target.exists() and not overwrite:
        return _exists(target)
    return None


def _exists(target: Path) -> Refusal:
    return Refusal(
        ERROR_FILE_EXISTS,
        "That file already exists; choose another path, or pass overwrite=true",
        {"path": str(target)},
    )


__all__ = [
    "ERROR_FILE_EXISTS",
    "ERROR_PERMISSION_DENIED",
    "FILE_PARAMS",
    "Refusal",
    "check_command",
    "check_open",
    "check_restricted",
    "check_session",
    "check_write",
]
