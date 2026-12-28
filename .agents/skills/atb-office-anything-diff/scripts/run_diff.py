#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Thin CLI entry wrapper for the ``atb-office-anything-diff`` skill.

Forwards directly to ``scripts/office_diff/office_craft_diff.py`` so shared
infrastructure remains in ``scripts/office_diff/`` without duplicating code or
breaking repository test imports.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.office_diff.office_craft_diff import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
