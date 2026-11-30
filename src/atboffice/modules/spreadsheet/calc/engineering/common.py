# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared utilities for engineering worksheet calculation functions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from atboffice.modules.spreadsheet.calc.coercion import to_num
from atboffice.modules.spreadsheet.calc.errors import (
    VALUE,
    ExcelError,
    is_error,
)

ENGINEERING_FUNCTIONS: dict[str, Callable[..., Any]] = {}


def register_eng(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register an engineering function by name."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        ENGINEERING_FUNCTIONS[name.upper()] = fn
        return fn

    return decorator


def opt(val: Any, default: Any) -> Any:
    if val is None or val == "":
        return default
    return val


def to_float(val: Any) -> float | ExcelError:
    if is_error(val):
        return val
    num = to_num(val)
    if is_error(num):
        return num
    try:
        return float(num)
    except Exception:
        return VALUE
