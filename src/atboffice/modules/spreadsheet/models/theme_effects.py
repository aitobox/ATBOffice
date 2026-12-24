# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Theme effects: the shadows a workbook's theme gives to styled shapes (#905).

A theme has three effect styles, subtle to intense; a shape's style picks one of them.
Choosing another set rewrites ``a:effectStyleLst`` in the theme part on save.
"""

from __future__ import annotations

from typing import Any

from atboffice.vfs.xml_tree import LET, find_local, namespace_of, parse_fragment, parse_lxml
from atboffice.vfs.xml_tree import serialize_lxml as _serialize

#: ``workbook.extra`` key of the chosen set; absent: the theme's own.
KEY = "theme_effects"

#: Set -> its name and three shadows as (blur, distance, opacity %) in EMU; None: no shadow.
EFFECT_SETS: dict[str, tuple[str, tuple[tuple[int, int, int] | None, ...]]] = {
    "none": ("无阴影", (None, None, None)),
    "office": ("Office", ((40000, 20000, 38), (40000, 23000, 35), (40000, 23000, 35))),
    "soft": ("柔和", ((63500, 12700, 20), (95250, 25400, 25), (127000, 38100, 30))),
    "strong": ("强烈", ((50800, 38100, 45), (76200, 50800, 55), (101600, 76200, 65))),
}


def _style(shadow: tuple[int, int, int] | None) -> str:
    if shadow is None:
        return "<effectStyle><effectLst/></effectStyle>"
    blur, distance, opacity = shadow
    return (
        f'<effectStyle><effectLst><outerShdw blurRad="{blur}" dist="{distance}" dir="5400000" '
        f'rotWithShape="0"><srgbClr val="000000"><alpha val="{opacity * 1000}"/></srgbClr>'
        "</outerShdw></effectLst></effectStyle>"
    )


def patch_theme(theme_xml: bytes, chosen: str) -> bytes:
    """The theme part with the effect set ``chosen``; colours, fonts and lines stay."""
    root = parse_lxml(theme_xml)
    ns = namespace_of(root)
    scheme = find_local(find_local(root, "themeElements"), "fmtScheme")
    if scheme is None or chosen not in EFFECT_SETS:
        return theme_xml
    old = find_local(scheme, "effectStyleLst")
    new: Any = LET.Element(f"{{{ns}}}effectStyleLst")
    for style in parse_fragment("".join(map(_style, EFFECT_SETS[chosen][1])), ns):
        new.append(style)
    if old is not None:
        scheme.replace(old, new)
    else:
        lines = find_local(scheme, "lnStyleLst")
        if lines is None:
            return theme_xml
        lines.addnext(new)
    return _serialize(root)
