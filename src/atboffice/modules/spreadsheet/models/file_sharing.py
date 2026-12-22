# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The workbook's write-reservation password (``<fileSharing>``, ECMA-376 §18.2.12).

A workbook saved with "Password to modify" carries ``<fileSharing userName=...
algorithmName hashValue saltValue spinCount/>`` (or the legacy 16-bit
``reservationPassword``). Excel opens it read-only unless the password is given;
a save with the password keeps the element as it was (#782).
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.spreadsheet.protection_hash import legacy_hash, verify_password

#: ``workbook.extra`` key holding the ``<fileSharing>`` attributes as read.
EXTRA_KEY = "file_sharing"


def file_sharing(workbook: Any) -> dict[str, str]:
    """The workbook's ``<fileSharing>`` attributes, or an empty dict."""
    extra = getattr(workbook, "extra", None)
    raw = extra.get(EXTRA_KEY) if isinstance(extra, dict) else None
    return dict(raw) if isinstance(raw, dict) else {}


def has_write_password(workbook: Any) -> bool:
    """True when the workbook asks for a password before it may be changed."""
    attrs = file_sharing(workbook)
    return bool(attrs.get("hashValue") or attrs.get("reservationPassword"))


def reserved_by(workbook: Any) -> str:
    """Who reserved the workbook (``userName``), or an empty string."""
    return file_sharing(workbook).get("userName", "")


def read_only_recommended(workbook: Any) -> bool:
    """``readOnlyRecommended``: open read-only unless the person chooses otherwise."""
    return file_sharing(workbook).get("readOnlyRecommended", "") in ("1", "true")


def verify_write_password(workbook: Any, password: str) -> bool:
    """Whether ``password`` is the workbook's password to modify.

    A workbook without one accepts anything.
    """
    attrs = file_sharing(workbook)
    if attrs.get("hashValue"):
        return verify_password(attrs, password)
    legacy = attrs.get("reservationPassword", "")
    if legacy:
        return legacy.upper().lstrip("0") == legacy_hash(password).lstrip("0")
    return True
