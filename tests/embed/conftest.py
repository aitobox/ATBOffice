# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared fixtures of the embed tests: a build without the packages a host leaves out."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable

import pytest

from tests.architecture.layer_rules import EMBED_EXCLUDED


class ImportBlocker:
    """A ``sys.meta_path`` finder that refuses modules, as a trimmed build does."""

    def __init__(self, prefixes: Iterable[str]) -> None:
        self.prefixes = tuple(prefixes)

    def blocks(self, name: str) -> bool:
        return any(name == p or name.startswith(p + ".") for p in self.prefixes)

    def find_spec(self, name: str, path: object = None, target: object = None) -> None:
        if self.blocks(name):
            raise ModuleNotFoundError(f"No module named {name!r} (trimmed)", name=name)


@pytest.fixture
def trim(monkeypatch: pytest.MonkeyPatch) -> Callable[..., ImportBlocker]:
    """Make the given packages (default: everything a host excludes) fail to import."""

    def install(prefixes: Iterable[str] = EMBED_EXCLUDED) -> ImportBlocker:
        blocker = ImportBlocker(prefixes)
        for name in [name for name in sys.modules if blocker.blocks(name)]:
            monkeypatch.delitem(sys.modules, name)
        monkeypatch.setattr(sys, "meta_path", [blocker, *sys.meta_path])
        return blocker

    return install
