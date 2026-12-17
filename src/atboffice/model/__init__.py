# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Model layer: document structures and the formats they are read from.

The Model layer owns document data and file parsing/serialization. It must not
import ``PySide6.QtWidgets``, ``atboffice.ui`` or the Control layer; the
architecture gate in ``tests/architecture/test_layer_boundaries.py`` enforces
that.

Two pieces live here:

* :mod:`atboffice.model.formats` — the :class:`~atboffice.model.formats.FormatAdapter`
  protocol and the :class:`~atboffice.model.formats.FormatRegistry` that routes a
  path to the editor that opens it, including third-party adapters discovered
  through the ``atboffice.formats`` entry-point group.
* :mod:`atboffice.model.crypto` — the shared decryption pre-stage, so an
  encrypted package is unwrapped the same way with or without a GUI.
"""

from __future__ import annotations

from atboffice.model.crypto import (
    DecryptedSource,
    EncryptedPackageError,
    PasswordCancelled,
    PasswordRequiredError,
    open_source,
)
from atboffice.model.formats import (
    FORMAT_ENTRY_POINT_GROUP,
    FormatAdapter,
    FormatCapabilities,
    FormatRegistry,
    ReadOptions,
    ReadResult,
    WriteOptions,
    get_format_registry,
)

__all__ = [
    "FORMAT_ENTRY_POINT_GROUP",
    "DecryptedSource",
    "EncryptedPackageError",
    "FormatAdapter",
    "FormatCapabilities",
    "FormatRegistry",
    "PasswordCancelled",
    "PasswordRequiredError",
    "ReadOptions",
    "ReadResult",
    "WriteOptions",
    "get_format_registry",
    "open_source",
]
