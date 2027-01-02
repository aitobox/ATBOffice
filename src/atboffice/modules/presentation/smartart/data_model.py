# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Reads the outline of a diagram from its data part (``dgm:dataModel``)."""

from __future__ import annotations

from typing import Any

from atboffice.vfs.xml_tree import local_name

#: The layouts that draw every level of their outline.
TREE_LAYOUTS = frozenset(
    {
        *("orgChart", "hierarchy", "hHierarchy", "bulletList", "ruleList", "cycleMatrix"),
        *("equation1", "radial3", "radial5", "pList2", "process3", "hProcess9"),
        *("bList2", "hList3", "PictureStrips", "BracketList+Icon"),
    }
)
#: How a box of an organization chart arranges those below it, where it says so itself.
BRANCHES = frozenset({"l", "r", "hang", "std"})
#: Nodes below this level stand at the top: the layouts go through a diagram recursively.
_DEEPEST = 100


def point_text(point: Any) -> str:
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


def _point_format(point: Any) -> dict[str, Any]:
    """The size, bold and italics a ``dgm:pt`` gives its text itself (its first run)."""
    props = next((el for el in point.iter() if local_name(el) == "rPr"), None)
    found: dict[str, Any] = {}
    if props is None:
        return found
    size = props.get("sz", "")
    if size.isdigit() and int(size) > 0:
        found["sz"] = int(size) / 100.0
    found.update({key: True for key in ("b", "i") if props.get(key) in ("1", "true")})
    return found


def linear_direction(layout_def: Any) -> str:
    """The ``linDir`` of a layout definition's outermost node, or ""."""
    outer = next((el for el in layout_def if local_name(el) == "layoutNode"), ())
    for alg in outer:
        if local_name(alg) == "alg" and alg.get("type") == "lin":
            for param in alg:
                if param.get("type") == "linDir":
                    return str(param.get("val", ""))
    return ""


def _branch_hints(data_model: Any) -> dict[str, str]:
    """``hierBranch`` by node, from the points that say how each node is presented."""
    hints: dict[str, str] = {}
    for point in data_model.iter():
        if local_name(point) != "pt" or point.get("type") != "pres":
            continue
        for props in point:
            if local_name(props) != "prSet":
                continue
            for el in props.iter():
                if local_name(el) == "hierBranch" and el.get("val") in BRANCHES:
                    hints[props.get("presAssocID", "")] = el.get("val")
    return hints


def outline_tree(data_model: Any) -> list[dict[str, Any]]:
    """The nodes of a data model as nested ``sa["items"]``, in the order the file gives them.

    Assistants carry ``"asst": True``, a box with an arrangement of its own ``"branch"`` and
    text with a size or style of its own ``"fmt"``. A node no connection leads to stands at the top.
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
                nodes[key] = {"id": key, "text": point_text(elem), "kids": []}
                if look := _point_format(elem):
                    nodes[key]["fmt"] = look
                if kind == "asst":
                    nodes[key]["asst"] = True
        elif tag == "cxn" and elem.get("type", "parOf") == "parOf":
            try:
                order = int(elem.get("srcOrd", "0"))
            except ValueError:
                order = 0
            links.append((order, elem.get("srcId", ""), elem.get("destId", "")))

    for key, arrangement in _branch_hints(data_model).items():
        if key in nodes:
            nodes[key]["branch"] = arrangement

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


__all__ = ["BRANCHES", "TREE_LAYOUTS", "linear_direction", "outline_texts", "outline_tree"]
