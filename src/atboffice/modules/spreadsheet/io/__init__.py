# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Spreadsheet I/O formats package for ATBOffice Ledger."""

from __future__ import annotations

from importlib import import_module
from typing import Any

#: Public names and the module each lives in. They load on first use, so
#: importing one submodule (the format adapters, at startup) does not pull in
#: every reader and writer.
_EXPORTS: dict[str, str] = {
    "is_xls_supported": "atboffice.modules.spreadsheet.io.xls_reader",
    "read_xls": "atboffice.modules.spreadsheet.io.xls_reader",
    "read_xlsx": "atboffice.modules.spreadsheet.io.xlsx_reader",
    "write_xlsx": "atboffice.modules.spreadsheet.io.xlsx_writer",
}

__all__ = ["is_xls_supported", "read_xls", "read_xlsx", "write_xlsx"]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
