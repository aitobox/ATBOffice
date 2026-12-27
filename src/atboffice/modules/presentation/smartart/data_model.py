# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Reads the outline of a diagram from its data part (``dgm:dataModel``)."""

from __future__ import annotations

from typing import Any

from atboffice.vfs.xml_tree import local_name

#: The layouts that draw every level of their outline.
TREE_LAYOUTS = frozenset({"orgChart", "hierarchy", "hHierarchy"})
#: Nodes below this level stand at the top: the layouts go through a diagram recursively.
_DEEPEST = 100


def _point_text(point: Any) -> str:
    """The text of a ``dgm:pt``, with a line for each of its paragraphs."""
    lines: list[str] = []
    for body in point:
        if local_name(body) != "t":
            continue
        for para in body:
            if local_name(para) != "p":
                continue
            line = ""
            for run in para:
                if local_name(run) == "br":
                    line += "\n"
                line += "".join(t.text or "" for t in run if local_name(t) == "t")
            lines.append(line.strip())
    return "\n".join(lines).strip()


def outline_tree(data_model: Any) -> list[dict[str, Any]]:
    """The nodes of a data model as nested ``sa["items"]``, in the order the file gives them.

    Assistants carry ``"asst": True``. A node no connection leads to stands at the top.
    """
    nodes: dict[str, dict[str, Any]] = {}
    roots: list[str] = []
    links: list[tuple[int, str, str]] = []
    for elem in data_model.iter():
        tag = local_name(elem)
        if tag == "pt":
            kind, key = elem.get("type", "node"), elem.get("modelId", "")
            if kind == "doc":
                roots.append(key)
            elif kind in ("node", "asst") and key not in nodes:
                nodes[key] = {"id": key, "text": _point_text(elem), "kids": []}
                if kind == "asst":
                    nodes[key]["asst"] = True
        elif tag == "cxn" and elem.get("type", "parOf") == "parOf":
            try:
                order = int(elem.get("srcOrd", "0"))
            except ValueError:
                order = 0
            links.append((order, elem.get("srcId", ""), elem.get("destId", "")))

    children: dict[str, list[str]] = {}
    has_parent: set[str] = set()
    for _order, source, target in sorted(links, key=lambda link: link[0]):
        if target in nodes and target not in has_parent and (source in nodes or source in roots):
            has_parent.add(target)
            children.setdefault(source, []).append(target)

    top: list[dict[str, Any]] = []
    placed: set[str] = set()

    def place(start: str) -> None:
        """Hang ``start`` and all that is connected below it into the tree."""
        placed.add(start)
        top.append(nodes[start])
        level = [start]
        for _depth in range(_DEEPEST):
            below: list[str] = []
            for key in level:
                for kid in children.get(key, []):
                    if kid not in placed:
                        placed.add(kid)
                        nodes[key]["kids"].append(nodes[kid])
                        below.append(kid)
            level = below

    for root in roots:
        for key in children.get(root, []):
            if key not in placed:
                place(key)
    # What is left is not connected, part of a circle, or too far down.
    for key in [k for k in nodes if k not in has_parent] + list(nodes):
        if key not in placed:
            place(key)
    return top


def outline_texts(items: list[dict[str, Any]]) -> list[str]:
    """The texts of nested ``items`` that have one, from top to bottom."""
    texts: list[str] = []
    stack = list(reversed(items))
    while stack:
        item = stack.pop()
        if item["text"]:
            texts.append(item["text"])
        stack.extend(reversed(item["kids"]))
    return texts


__all__ = ["TREE_LAYOUTS", "outline_texts", "outline_tree"]
