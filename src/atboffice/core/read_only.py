# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The guard of commands that a read-only view does not run (#1348)."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, TypeVar

_F = TypeVar("_F", bound=Callable[..., Any])


def edits(refused: Any = None) -> Callable[[_F], _F]:
    """Mark a method that changes the document.

    While its view's ``is_read_only()`` holds it does nothing, without a word, and returns
    ``refused``.
    """

    def deco(fn: _F) -> _F:
        @functools.wraps(fn)
        def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            return refused if self.is_read_only() else fn(self, *args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return deco


__all__ = ["edits"]
