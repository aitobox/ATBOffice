# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Hold the cycle collector while a large document is loaded or saved."""

from __future__ import annotations

import gc
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def paused_gc() -> Iterator[None]:
    """Hold the cycle collector while a file is loaded or saved.

    Each new batch of objects starts it, and it then walks every object made so far: half
    the time of opening a sheet with 660,000 cells (#882), a third of opening a text document
    with 12 MB of XML (#960). Nothing it could free is made here.
    """
    was_on = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_on:
            gc.enable()
