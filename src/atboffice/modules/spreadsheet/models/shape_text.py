# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Mixed formatting inside the text of a shape (#878).

A shape's ``text``, ``font_size``, ``text_bold``... describe its text as a whole. When the
runs of a file differ, ``FloatingObject.text_runs`` also keeps each run::

    {"base": {"size": 16, "bold": True, ...},       # the whole-text values at that time
     "lines": [{"align": "left", "runs": [{"text": "Title", "size": 36.0, ...}, ...]}]}

``base`` lets commands go on setting the whole-text fields: a field that no longer has its
base value was changed for the whole text, so it applies to every run.

A run (and ``base``) with WordArt styling also has ``"effects"``, as in
``FloatingObject.text_effects``; each part of it (fill, outline...) follows the same rule.

A run may also have the keys of ``RUN_EXTRAS``, which no field holds for the whole text; a
text with any of them keeps its runs even when they are all alike.

An equation is a run with ``"math"``, its Office Math XML; its ``"text"`` is the equation
in the linear format (``e^x=1+x/1!``).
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

#: Run keys that are left out unless they are set: the underline (``ST_TextUnderlineType``)
#: and its own colour, without which it has that of the text, and the points added between
#: letters (negative when condensed).
RUN_EXTRAS = ("underline", "underline_color", "spacing")


def make_text_runs(obj: Any, lines: list[dict[str, Any]]) -> dict[str, Any] | None:
    """``text_runs`` for ``obj`` from parsed ``lines``; None when one format covers them all."""
    styles = {
        (*(run[key] for key in RUN_FIELDS), *(run.get(key) for key in RUN_EXTRAS))
        for line in lines
        for run in line["runs"]
    }
    aligns = {line["align"] for line in lines if line["runs"]}
    effects = [run.get("effects") or {} for line in lines for run in line["runs"]]
    own = ("math", *RUN_EXTRAS)
    plain = not any(run.get(key) for line in lines for run in line["runs"] for key in own)
    if plain and len(styles) <= 1 and len(aligns) <= 1 and all(e == effects[0] for e in effects):
        return None
    base = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
    if obj.text_effects:
        base["effects"] = dict(obj.text_effects)
    return {"base": {**base, "align": obj.text_align}, "lines": lines}


def _run_effects(run: dict[str, Any], base: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """The WordArt styling of ``run`` after changes to the whole text, which has ``now``."""
    out = dict(run.get("effects") or {})
    old = base.get("effects") or {}
    for part in {*old, *now}:
        if old.get(part) != now.get(part):
            out[part] = now.get(part)
    return {part: value for part, value in out.items() if value}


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
    now = obj.text_effects or {}
    out = []
    for line in lines:
        runs = []
        for run in line["runs"]:
            new = {**run, **changed}
            effects = _run_effects(run, base, now)
            if "color" in changed:
                effects.pop("fill", None)  # a colour for all the text covers gradients too
            new.pop("effects", None)
            if run.get("math") and changed.keys() & {"size", "color"}:
                new["restyled"] = True  # its XML still has the old look
            runs.append({**new, "effects": effects} if effects else new)
        out.append({"align": align or line["align"], "runs": runs})
    return out


def retext(obj: Any, new_text: str) -> None:
    """Replace ``obj``'s text; what stays of the old text keeps its own format.

    Typed characters take the format of the character before them, as in Excel.
    """
    lines = text_lines(obj)
    equations: list[dict[str, Any]] = []
    old = obj.text
    obj.text = new_text
    if lines is None:
        obj.text_runs = None
        return
    whole = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
    whole["effects"] = obj.text_effects
    # One (format, alignment) per character of the old text, line breaks included.
    formats: list[tuple[dict[str, Any], str]] = []
    for i, line in enumerate(lines):
        for run in line["runs"]:
            style = {key: run.get(key) for key in (*RUN_FIELDS, *RUN_EXTRAS, "effects")}
            if run.get("math"):
                style["equation"] = len(equations)  # equations side by side stay apart
                equations.append(run)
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
    look, align = formats[head - 1] if head else formats[0]
    typed = ({key: value for key, value in look.items() if key != "equation"}, align)
    middle = [typed] * (len(new_text) - head - tail)
    # Text typed on both sides of an equation at once leaves the equation as it was.
    at = head
    for number, run in enumerate(equations):
        place = next(i for i, f in enumerate(formats) if f[0].get("equation") == number)
        size = len(run["text"])
        if size < 3 or place + size <= head or place >= len(formats) - tail:
            continue  # untouched, or too short to tell from typed letters
        found = new_text.find(run["text"], at, len(new_text) - tail)
        if found >= 0:
            at = found + size
            middle[found - head : at - head] = formats[place : place + size]
    formats = formats[:head] + middle + formats[len(formats) - tail :]
    out: list[dict[str, Any]] = []
    pos = 0
    for text in new_text.split("\n"):
        runs: list[dict[str, Any]] = []
        for ch, (style, _align) in zip(text, formats[pos : pos + len(text)], strict=True):
            if runs and all(
                runs[-1].get(key) == style.get(key) for key in {*style, *runs[-1]} - {"text"}
            ):
                runs[-1]["text"] += ch
            else:
                runs.append({"text": ch, **{k: v for k, v in style.items() if v is not None}})
        for run in runs:
            source = equations[run.pop("equation")] if "equation" in run else {}
            if source.get("text") == run["text"]:  # else edited as text, which it is now
                run.update({key: source[key] for key in ("math", "restyled") if source.get(key)})
        out.append({"align": formats[min(pos, len(formats) - 1)][1], "runs": runs})
        pos += len(text) + 1
    obj.text_runs = make_text_runs(obj, out)
