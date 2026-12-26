# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the font of a paragraph's bullet or number (``<a:buFont>``) through an edit (#1042).

The model has no bullet font, and it holds a symbol such as Wingdings "n" as the character it
shows. The reader notes both in the bullet's ``src``, with the bullet they were read as; the
writer uses them while the paragraph still has that bullet.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.presentation.io.xml_utils import NS_A, escape_xml

_A = f"{{{NS_A}}}"


def _kind(bullet_type: str) -> str:
    return "auto" if bullet_type == "num" else bullet_type


def bullet_source(p_pr: Any, bullet_type: str, char: str) -> dict[str, Any] | None:
    """What ``<a:pPr>`` says about the bullet it was read as; None without a font of its own."""
    font = p_pr.find(f"{_A}buFont")
    if font is None or bullet_type == "none":
        return None
    source: dict[str, Any] = {"t": _kind(bullet_type), "ch": char, "font": dict(font.attrib)}
    bu_char = p_pr.find(f"{_A}buChar")
    if bu_char is not None:
        source["raw"] = bu_char.get("char", char)
    return source


def kept_bullet(source: Any, bullet_type: str, char: str) -> tuple[str, str] | None:
    """``(<a:buFont>, character)`` as loaded, or None once the paragraph has another bullet."""
    if not isinstance(source, dict) or source.get("t") != _kind(bullet_type):
        return None
    if source["t"] == "char" and source.get("ch") != char:
        return None
    attrs = "".join(f' {k}="{escape_xml(str(v))}"' for k, v in source["font"].items())
    return f"<a:buFont{attrs}/>", str(source.get("raw", char))
