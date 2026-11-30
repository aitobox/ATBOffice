# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Thin Nuitka standalone entry point outside the ``atboffice`` package tree.

Compiling ``src/atboffice/__main__.py`` directly causes Nuitka to add
``src/atboffice`` to ``sys.path[0]``, making ``src/atboffice/platform/``
shadow Python's standard-library ``platform`` module (breaking ``uuid`` and
other stdlib imports at runtime).
"""

from __future__ import annotations

from atboffice.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
