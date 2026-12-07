# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sheet and workbook protection passwords as Excel stores them (ECMA-376 Part 1, 18.2.29).

Modern files carry ``algorithmName``/``hashValue``/``saltValue``/``spinCount``
(``workbookAlgorithmName``... on ``<workbookProtection>``); older ones a 16-bit
``password``/``workbookPassword`` hash. Both are verified; new passwords use SHA-512.
"""

from __future__ import annotations

import base64
import hashlib
import os
from collections.abc import Mapping

DEFAULT_SPIN_COUNT = 100_000
_ALGORITHMS = {
    "SHA-512": "sha512",
    "SHA-384": "sha384",
    "SHA-256": "sha256",
    "SHA-1": "sha1",
    "MD5": "md5",
}
_KEYS = ("AlgorithmName", "HashValue", "SaltValue", "SpinCount")


def _key(prefix: str, name: str) -> str:
    return f"{prefix}{name}" if prefix else name[0].lower() + name[1:]


def _digest(password: str, salt: bytes, spin: int, algorithm: str) -> bytes:
    hash_name = _ALGORITHMS.get(algorithm.upper())
    if hash_name is None:
        raise ValueError(f"unsupported protection hash algorithm: {algorithm}")
    value = hashlib.new(hash_name, salt + password.encode("utf-16-le")).digest()
    for i in range(spin):
        value = hashlib.new(hash_name, value + i.to_bytes(4, "little")).digest()
    return value


def hash_password(
    password: str,
    *,
    prefix: str = "",
    salt: bytes | None = None,
    spin_count: int = DEFAULT_SPIN_COUNT,
    algorithm: str = "SHA-512",
) -> dict[str, str]:
    """OOXML attributes protecting with ``password`` (``prefix="workbook"`` for workbooks)."""
    salt = os.urandom(16) if salt is None else salt
    value = _digest(password, salt, spin_count, algorithm)
    return {
        _key(prefix, "AlgorithmName"): algorithm,
        _key(prefix, "HashValue"): base64.b64encode(value).decode("ascii"),
        _key(prefix, "SaltValue"): base64.b64encode(salt).decode("ascii"),
        _key(prefix, "SpinCount"): str(spin_count),
    }


def legacy_hash(password: str) -> str:
    """Excel's 16-bit legacy protection hash (``password="CC1A"``)."""
    value = 0
    for ch in reversed(password):
        value = ((value >> 14) & 0x01) | ((value << 1) & 0x7FFF)
        value ^= ord(ch)
    value = ((value >> 14) & 0x01) | ((value << 1) & 0x7FFF)
    value ^= len(password)
    value ^= 0xCE4B
    return format(value, "X")


def _legacy_key(prefix: str) -> str:
    return "workbookPassword" if prefix == "workbook" else "password"


def has_password(attrs: Mapping[str, object] | None, prefix: str = "") -> bool:
    """True when ``attrs`` hold a protection password (modern or legacy)."""
    if not attrs:
        return False
    return bool(attrs.get(_key(prefix, "HashValue")) or attrs.get(_legacy_key(prefix)))


def verify_password(attrs: Mapping[str, object] | None, password: str, prefix: str = "") -> bool:
    """Check ``password`` against the stored hash; no stored password accepts anything."""
    if not has_password(attrs, prefix):
        return True
    assert attrs is not None
    hash_value = attrs.get(_key(prefix, "HashValue"))
    if hash_value:
        try:
            salt = base64.b64decode(str(attrs.get(_key(prefix, "SaltValue")) or ""))
            spin = int(str(attrs.get(_key(prefix, "SpinCount")) or "0"))
            algorithm = str(attrs.get(_key(prefix, "AlgorithmName")) or "SHA-512")
            expected = base64.b64decode(str(hash_value))
            return _digest(password, salt, spin, algorithm) == expected
        except (ValueError, TypeError):
            return False
    legacy = str(attrs.get(_legacy_key(prefix)) or "")
    return legacy.upper().lstrip("0") == legacy_hash(password).lstrip("0")


def strip_password(attrs: dict[str, str], prefix: str = "") -> None:
    """Remove every password attribute (modern and legacy) from ``attrs`` in place."""
    for name in _KEYS:
        attrs.pop(_key(prefix, name), None)
    attrs.pop(_legacy_key(prefix), None)
