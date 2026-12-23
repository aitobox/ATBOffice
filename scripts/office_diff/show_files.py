# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Slide show files (.ppsx, .ppsm, .pps) for the PowerPoint 2010 capture.

PowerPoint opens such a file as a running show, not in an editing window, and the capture
then pictured an empty main window. A copy with the matching presentation extension opens
for editing. Standard library only: the capture script runs outside ATBOffice's environment.
"""

from __future__ import annotations

import shutil
from pathlib import Path

EDITABLE_SUFFIX = {".ppsx": ".pptx", ".ppsm": ".pptm", ".pps": ".ppt"}


def editable_copy(path: Path, tmp_dir: Path) -> Path:
    """``path``, or for a slide show a copy in ``tmp_dir`` that opens for editing."""
    suffix = EDITABLE_SUFFIX.get(path.suffix.lower())
    if suffix is None:
        return path
    copy = tmp_dir / (path.stem + suffix)
    shutil.copyfile(path, copy)
    return copy
