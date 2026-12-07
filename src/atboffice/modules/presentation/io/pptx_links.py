# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shape hyperlinks, action settings and alt text in PresentationML (``p:cNvPr``).

The model keeps a shape's link as ``Shape.link``:

* ``{"url", "kind", "tooltip"}`` from Insert > Hyperlink (a click link), and/or
* ``{"actions": {"click": {...}, "hover": {...}}}`` from Action Settings, where each
  event is ``{"none": bool, "action": "next"|"prev"|"first"|"last"|"lastViewed"|"end"|
  "slide"|"url", "slide": <slide id>, "url": str, "highlight": bool}``.

Writing needs relationships, so the caller passes the slide's media resolver, which
understands ``hlink:<url>`` (external hyperlink) and ``sldjump:<slide id>`` (slide).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from typing import Any

from atboffice.modules.presentation.io.xml_utils import escape_xml

SHOW_JUMPS = {
    "next": "nextslide",
    "prev": "previousslide",
    "first": "firstslide",
    "last": "lastslide",
    "lastViewed": "lastslideviewed",
    "end": "endshow",
}
_JUMP_TO_ACTION = {v: k for k, v in SHOW_JUMPS.items()}


def _event_xml(tag: str, ev: dict[str, Any], resolver: Callable[[str], str] | None) -> str:
    if not ev or ev.get("none"):
        return ""
    action = ev.get("action")
    attrs: list[str] = []
    rid = ""
    if action in SHOW_JUMPS:
        attrs.append(f'action="ppaction://hlinkshowjump?jump={SHOW_JUMPS[action]}"')
    elif action == "slide" and ev.get("slide"):
        rid = resolver(f"sldjump:{ev['slide']}") if resolver else ""
        if not rid:
            return ""
        attrs.append('action="ppaction://hlinksldjump"')
    elif ev.get("url"):
        rid = resolver(f"hlink:{ev['url']}") if resolver else ""
        if not rid:
            return ""
    else:
        return ""
    if ev.get("tooltip"):
        attrs.append(f'tooltip="{escape_xml(str(ev["tooltip"]))}"')
    if ev.get("highlight"):
        attrs.append('highlightClick="1"')
    return f'<a:{tag} r:id="{rid}" {" ".join(attrs)}/>'.replace(" />", "/>")


def link_events(link: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Normalise ``Shape.link`` into ``{"click": ev, "hover": ev}``."""
    if not link:
        return {}
    actions = dict(link.get("actions") or {})
    events: dict[str, dict[str, Any]] = {}
    click = actions.get("click")
    if click and not click.get("none"):
        events["click"] = dict(click)
    elif link.get("url") and link.get("kind", "external") != "internal":
        events["click"] = {"action": "url", "url": link["url"], "tooltip": link.get("tooltip")}
    hover = actions.get("hover")
    if hover and not hover.get("none"):
        events["hover"] = dict(hover)
    return events


def hlinks_xml(link: dict[str, Any] | None, resolver: Callable[[str], str] | None) -> str:
    """``<a:hlinkClick/>`` and ``<a:hlinkHover/>`` children for a ``p:cNvPr``."""
    events = link_events(link)
    return _event_xml("hlinkClick", events.get("click", {}), resolver) + _event_xml(
        "hlinkHover", events.get("hover", {}), resolver
    )


_CNVPR_RE = re.compile(r"<p:cNvPr\b([^>]*?)(/?)>")


def decorate_cnvpr(xml: str, shape: Any, resolver: Callable[[str], str] | None) -> str:
    """Add ``descr`` (alt text) and hyperlink children to the first ``p:cNvPr`` in ``xml``."""
    alt = str(getattr(shape, "alt", "") or "")
    links = hlinks_xml(getattr(shape, "link", None), resolver)
    if not alt and not links:
        return xml
    m = _CNVPR_RE.search(xml)
    if m is None:
        return xml
    attrs, self_closing = m.group(1), m.group(2)
    if alt and " descr=" not in attrs:
        attrs += f' descr="{escape_xml(alt)}"'
    if self_closing:
        repl = f"<p:cNvPr{attrs}>{links}</p:cNvPr>" if links else f"<p:cNvPr{attrs}/>"
        return xml[: m.start()] + repl + xml[m.end() :]
    # Open tag: existing children (e.g. media hlinkClick) win; add ours only if absent.
    head = f"<p:cNvPr{attrs}>"
    rest = xml[m.end() :]
    if links and "<a:hlinkClick" in rest.split("</p:cNvPr>", 1)[0]:
        links = re.sub(r"<a:hlinkClick\b[^>]*/>", "", links)
    return xml[: m.start()] + head + links + rest


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _rid(elem: Any) -> str:
    for k, v in elem.attrib.items():
        if _local(k) == "id" and "relationships" in k:
            return str(v)
    return ""


def parse_cnvpr_links(
    c_nv_pr: Any, rel_map: dict[str, Any], slide_path: str
) -> tuple[str, dict[str, Any] | None]:
    """Read ``(alt text, Shape.link)`` from a ``p:cNvPr`` element.

    Slide jumps are stored with the target part name under ``"slide_part"``; the reader
    swaps it for the slide id once every slide is loaded.
    """
    alt = c_nv_pr.get("descr", "") or ""
    actions: dict[str, Any] = {}
    plain_url: str | None = None
    tooltip: str | None = None
    for child in c_nv_pr:
        tag = _local(child.tag)
        if tag not in ("hlinkClick", "hlinkHover"):
            continue
        event = "click" if tag == "hlinkClick" else "hover"
        act = child.get("action", "") or ""
        if act.startswith("ppaction://media"):
            continue
        ev: dict[str, Any] = {"none": False, "highlight": child.get("highlightClick") == "1"}
        if child.get("tooltip"):
            ev["tooltip"] = child.get("tooltip")
        rel = rel_map.get(_rid(child))
        if act.startswith("ppaction://hlinkshowjump"):
            jump = act.split("jump=", 1)[-1]
            if jump not in _JUMP_TO_ACTION:
                continue
            ev["action"] = _JUMP_TO_ACTION[jump]
        elif act.startswith("ppaction://hlinksldjump") and rel is not None:
            ev["action"] = "slide"
            ev["slide_part"] = posixpath.normpath(
                posixpath.join(posixpath.dirname(slide_path), rel.target)
            )
        elif not act and rel is not None:
            ev["action"] = "url"
            ev["url"] = rel.target
            if event == "click":
                plain_url, tooltip = rel.target, ev.get("tooltip")
        else:
            continue
        actions[event] = ev
    if not actions:
        return alt, None
    link: dict[str, Any] = {"actions": actions}
    if plain_url is not None and set(actions) == {"click"}:
        link = {"url": plain_url, "kind": "external", "tooltip": tooltip}
    return alt, link


def resolve_slide_jumps(slides: list[Any], part_to_id: dict[str, str]) -> None:
    """Replace ``slide_part`` placeholders left by :func:`parse_cnvpr_links` with slide ids."""

    def walk(shapes: list[Any]) -> None:
        for sh in shapes:
            link = getattr(sh, "link", None)
            for ev in ((link or {}).get("actions") or {}).values():
                part = ev.pop("slide_part", None)
                if part is not None:
                    ev["slide"] = part_to_id.get(part, "")
            walk(getattr(sh, "kids", None) or [])

    for slide in slides:
        walk(slide.shapes)
