# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``mc:Ignorable`` for the story parts the writer rebuilds (#867).

A consumer that does not know a namespace must reject the part unless the root lists
its prefix in ``mc:Ignorable`` (ECMA-376 Part 3). Word 2010 does so for the ``w15`` and
``w16*`` markup of later versions, which Quire carries through a save.
"""

from __future__ import annotations

from typing import Any

from atboffice.vfs import etree as ET

NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
IGNORABLE = f"{{{NS_MC}}}Ignorable"

# Extension namespaces of Word 2010 and later that any earlier version may skip.
_EXTENSION_URIS = frozenset(
    {
        "http://schemas.microsoft.com/office/word/2010/wordml",
        "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing",
        "http://schemas.microsoft.com/office/word/2012/wordml",
    }
)
# ``w16``, ``w16se``, ``w16cid``, ``w16cex``, ``w16sdtdh``, ``w16du``...
_EXTENSION_PREFIXES = tuple(
    f"http://schemas.microsoft.com/office/word/{year}/wordml" for year in range(2015, 2031)
)


def is_extension_namespace(uri: str) -> bool:
    """True for a Word extension namespace that is safe to list as ignorable."""
    return uri in _EXTENSION_URIS or uri.startswith(_EXTENSION_PREFIXES)


def read_ignorable(root: Any) -> dict[str, str]:
    """``{prefix: namespace}`` the root lists in ``mc:Ignorable``; undeclared ones are left out."""
    nsmap = root.nsmap
    return {p: nsmap[p] for p in (root.get(IGNORABLE) or "").split() if p in nsmap}


def story_element(tag: str, ignorable: dict[str, str] | None) -> Any:
    """A new part root that declares the ignorable prefixes the source part had."""
    return ET.Element(tag, nsmap=dict(ignorable or {}))


def apply_ignorable(root: Any, ignorable: dict[str, str] | None) -> None:
    """Set ``mc:Ignorable`` on a finished part root.

    Lists the prefixes of the source part, in their order, and then every prefix bound
    to a Word extension namespace that the content brought along (a pasted control, a
    comment moved from another part). Each listed prefix is declared on the root: an
    undeclared one is itself an error for Word.
    """
    ET.hoist_namespaces(root)
    nsmap = root.nsmap
    prefixes = [p for p, uri in (ignorable or {}).items() if nsmap.get(p) == uri]
    prefixes += [
        p
        for p, uri in nsmap.items()
        if p is not None and p not in prefixes and is_extension_namespace(uri)
    ]
    if prefixes:
        root.set(IGNORABLE, " ".join(prefixes))
