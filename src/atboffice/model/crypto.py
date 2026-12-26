# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared decryption pre-stage for password-protected Office packages.

Unwrapping an encrypted package used to live inside
``BaseOfficeWindow.try_decrypt_if_encrypted``, where it was tangled up with
``QInputDialog`` and ``QMessageBox``: a headless or MCP caller could not reuse
it. The policy now lives here, in the Model layer, and the *question* — how to
obtain a password — is a ``password_provider`` callback the caller supplies:

* a GUI window passes one that opens the password dialog;
* a headless or MCP caller passes the password in ``ReadOptions`` instead, and
  gets :class:`PasswordRequiredError` when it did not.

Nothing here imports ``PySide6``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: Extensions Excel itself unlocks with its built-in default password. Word and
#: PowerPoint packages are never auto-unlocked with it.
EXCEL_DEFAULT_PASSWORD_EXTENSIONS: frozenset[str] = frozenset(
    {".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".xlt"}
)

#: The packages that can be saved encrypted; any other format is written plain.
ENCRYPTABLE_SUFFIXES: frozenset[str] = frozenset(
    {
        ".docx",
        ".docm",
        ".dotx",
        ".dotm",
        ".xlsx",
        ".xlsm",
        ".xltx",
        ".xltm",
        ".pptx",
        ".pptm",
        ".ppsx",
        ".ppsm",
        ".potx",
        ".potm",
    }
)

#: Asked for the password of a file; returns None when the person cancels.
PasswordProvider = Callable[[str], str | None]


class EncryptedPackageError(Exception):
    """The encrypted container is damaged or uses a scheme we cannot read.

    ``stage`` says which password was being tried when the container turned out
    to be unreadable: ``"default_password"`` for Excel's built-in one (which the
    person never asked for, so the file itself is the problem) or ``"supplied"``
    for a password the caller or the person provided.
    """

    def __init__(self, message: str, *, stage: str = "supplied") -> None:
        super().__init__(message)
        self.stage = stage


class PasswordRequiredError(Exception):
    """The package needs a password and the caller supplied no way to get one."""


class PasswordCancelled(Exception):
    """The password provider declined to supply a password."""


@dataclass
class DecryptedSource:
    """What to read a document from, once encryption has been dealt with.

    Attributes:
        path: The file the document came from.
        data: Decrypted package bytes, or None when the file was not encrypted
            and should be read from ``path`` directly.
        is_encrypted: Whether the file was an encrypted package.
        password: The password that opened it, so a later save can re-encrypt
            with the same one.
    """

    path: Path
    data: bytes | None = None
    is_encrypted: bool = False
    password: str | None = None

    @property
    def source(self) -> Path | bytes:
        """The argument to hand a reader: decrypted bytes, else the path."""
        return self.path if self.data is None else self.data


def open_source(
    path: Path,
    password_provider: PasswordProvider | None = None,
    *,
    password: str | None = None,
) -> DecryptedSource:
    """Decrypt ``path`` if it is an encrypted package, and say what to read.

    Tries, in order: an explicitly supplied ``password``; Excel's built-in
    default password for spreadsheet extensions; then ``password_provider``.

    Args:
        path: File about to be opened.
        password_provider: Asked for a password, with the file's name, when the
            file is encrypted and nothing else opened it. None means the caller
            cannot be asked.
        password: Password the caller already knows (headless, MCP, or a
            re-open of a file whose password was accepted earlier).

    Returns:
        A :class:`DecryptedSource`. For an unencrypted file ``data`` is None and
        the reader should use ``path``.

    Raises:
        EncryptedPackageError: The container is damaged or unsupported.
        PasswordRequiredError: A password is needed and no provider was given.
        PasswordCancelled: The provider declined to supply one.
        InvalidPasswordError: A supplied password does not open the package.
    """
    from atboffice.vfs.crypto import (
        EXCEL_DEFAULT_PASSWORD,
        InvalidPasswordError,
        decrypt_package,
        is_encrypted_package,
    )

    if not is_encrypted_package(path):
        return DecryptedSource(path=path)

    def _decrypt(passcode: str, stage: str) -> bytes:
        try:
            return decrypt_package(path, passcode=passcode)
        except InvalidPasswordError:
            raise
        except ValueError as err:
            logger.warning("Cannot decrypt encrypted package %s: %s", path, err)
            raise EncryptedPackageError(
                f"Corrupted or unsupported encrypted package: {path.name}", stage=stage
            ) from err

    if password is not None:
        return DecryptedSource(
            path=path,
            data=_decrypt(password, "supplied"),
            is_encrypted=True,
            password=password,
        )

    # Write-protected workbooks encrypted with Excel's default password open
    # without prompting, exactly as Excel opens them.
    if path.suffix.lower() in EXCEL_DEFAULT_PASSWORD_EXTENSIONS:
        try:
            data = _decrypt(EXCEL_DEFAULT_PASSWORD, "default_password")
        except InvalidPasswordError:
            logger.debug(
                "Excel default password did not decrypt %s; falling back to the provider", path
            )
        else:
            return DecryptedSource(
                path=path, data=data, is_encrypted=True, password=EXCEL_DEFAULT_PASSWORD
            )

    if password_provider is None:
        raise PasswordRequiredError(f"Password required to open {path.name}")

    supplied = password_provider(path.name)
    if supplied is None:
        raise PasswordCancelled(f"No password supplied for {path.name}")

    return DecryptedSource(
        path=path, data=_decrypt(supplied, "supplied"), is_encrypted=True, password=supplied
    )
