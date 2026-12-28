# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep what a paragraph says about its bullet or number through an edit (#1042, #1166).

The model has no bullet font (``<a:buFont>``), no colour that follows the text whatever the
styles say (``<a:buClrTx>``), and it holds a symbol such as Wingdings "n" as the character it
shows. The reader notes these in the bullet's ``src``, with the bullet they were read as; the
writer uses them while the paragraph still has that bullet.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.presentation.io.xml_utils import NS_A, escape_xml

_A = f"{{{NS_A}}}"


def _kind(bullet_type: str) -> str:
    return "auto" if bullet_type == "num" else bullet_type


def bullet_source(p_pr: Any, bullet_type: str, char: str) -> dict[str, Any] | None:
    """What ``<a:pPr>`` says about the bullet it was read as; None when it is all in the model."""
    font = p_pr.find(f"{_A}buFont")
    text_color = p_pr.find(f"{_A}buClrTx") is not None
    if (font is None and not text_color) or bullet_type == "none":
        return None
    source: dict[str, Any] = {"t": _kind(bullet_type), "ch": char}
    if font is not None:
        source["font"] = dict(font.attrib)
    if text_color:
        source["clrTx"] = True
    bu_char = p_pr.find(f"{_A}buChar")
    if bu_char is not None:
        source["raw"] = bu_char.get("char", char)
    return source


def _is_same(source: Any, bullet_type: str, char: str) -> bool:
    if not isinstance(source, dict) or source.get("t") != _kind(bullet_type):
        return False
    return source["t"] != "char" or source.get("ch") == char


def keeps_text_color(source: Any, bullet_type: str, char: str) -> bool:
    """True while the paragraph has the bullet that was loaded with ``<a:buClrTx>``."""
    return _is_same(source, bullet_type, char) and bool(source.get("clrTx"))


def kept_bullet(source: Any, bullet_type: str, char: str) -> tuple[str, str] | None:
    """``(<a:buFont>, character)`` as loaded, or None once the paragraph has another bullet."""
    if not _is_same(source, bullet_type, char) or "font" not in source:
        return None
    attrs = "".join(f' {k}="{escape_xml(str(v))}"' for k, v in source["font"].items())
    return f"<a:buFont{attrs}/>", str(source.get("raw", char))
