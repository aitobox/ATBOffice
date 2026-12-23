# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Mixed formatting inside the text of a shape (#878).

A shape's ``text``, ``font_size``, ``text_bold``... describe its text as a whole. When the
runs of a file differ, ``FloatingObject.text_runs`` also keeps each run::

    {"base": {"size": 16, "bold": True, ...},       # the whole-text values at that time
     "lines": [{"align": "left", "runs": [{"text": "Title", "size": 36.0, ...}, ...]}]}

``base`` lets commands go on setting the whole-text fields: a field that no longer has its
base value was changed for the whole text, so it applies to every run.
"""

from __future__ import annotations

from typing import Any

#: Run key -> the FloatingObject field that holds it for the whole text.
RUN_FIELDS = {
    "size": "font_size",
    "family": "font_family",
    "bold": "text_bold",
    "italic": "text_italic",
    "color": "text_color",
}


def make_text_runs(obj: Any, lines: list[dict[str, Any]]) -> dict[str, Any] | None:
    """``text_runs`` for ``obj`` from parsed ``lines``; None when one format covers them all."""
    styles = {tuple(run[key] for key in RUN_FIELDS) for line in lines for run in line["runs"]}
    aligns = {line["align"] for line in lines if line["runs"]}
    if len(styles) <= 1 and len(aligns) <= 1:
        return None
    base = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
    return {"base": {**base, "align": obj.text_align}, "lines": lines}


def text_lines(obj: Any) -> list[dict[str, Any]] | None:
    """The lines of ``obj``'s text with each run's effective format.

    None when the text has one format, or no longer is the text the runs were made for.
    """
    data = getattr(obj, "text_runs", None)
    if not data:
        return None
    lines = data["lines"]
    if "\n".join("".join(r["text"] for r in line["runs"]) for line in lines) != obj.text:
        return None
    base = data["base"]
    changed = {
        key: getattr(obj, name)
        for key, name in RUN_FIELDS.items()
        if getattr(obj, name) != base.get(key)
    }
    align = obj.text_align if obj.text_align != base.get("align") else None
    return [
        {"align": align or line["align"], "runs": [{**run, **changed} for run in line["runs"]]}
        for line in lines
    ]


def retext(obj: Any, new_text: str) -> None:
    """Replace ``obj``'s text; what stays of the old text keeps its own format.

    Typed characters take the format of the character before them, as in Excel.
    """
    lines = text_lines(obj)
    old = obj.text
    obj.text = new_text
    if lines is None:
        obj.text_runs = None
        return
    whole = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
    # One (format, alignment) per character of the old text, line breaks included.
    formats: list[tuple[dict[str, Any], str]] = []
    for i, line in enumerate(lines):
        for run in line["runs"]:
            style = {key: run[key] for key in RUN_FIELDS}
            formats += [(style, line["align"])] * len(run["text"])
        if i < len(lines) - 1:
            formats.append((formats[-1][0] if formats else whole, line["align"]))
    if not formats or not new_text:
        obj.text_runs = None
        return
    limit = min(len(old), len(new_text))
    head = 0
    while head < limit and old[head] == new_text[head]:
        head += 1
    tail = 0
    while tail < limit - head and old[-1 - tail] == new_text[-1 - tail]:
        tail += 1
    typed = formats[head - 1] if head else formats[0]
    formats = (
        formats[:head] + [typed] * (len(new_text) - head - tail) + formats[len(formats) - tail :]
    )
    out: list[dict[str, Any]] = []
    pos = 0
    for text in new_text.split("\n"):
        runs: list[dict[str, Any]] = []
        for ch, (style, _align) in zip(text, formats[pos : pos + len(text)], strict=True):
            if runs and all(runs[-1][key] == style[key] for key in RUN_FIELDS):
                runs[-1]["text"] += ch
            else:
                runs.append({"text": ch, **style})
        out.append({"align": formats[min(pos, len(formats) - 1)][1], "runs": runs})
        pos += len(text) + 1
    obj.text_runs = make_text_runs(obj, out)
