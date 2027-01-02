# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Per-point fills (``c:dPt``) and data labels (``c:dLbls``) of a chart series (#868).

A label format is a plain dict: ``show`` (bool), ``kind`` ("value", "percent",
"category", "series", or several joined by "+"), ``pos`` (``c:dLblPos``), ``sz`` in
points, ``b``, ``color``, ``face``, ``box`` (see ``label_box``), and ``fmt`` and ``fmtOwn``
as an axis has them. ``sep`` is what stands between the parts of a label of several kinds
(``c:separator``), a comma and a space where there is none.
``leader`` (bool) says whether a line joins a moved label to its slice. A series format
may hold ``pts``: the formats of single points, keyed by the point index as text. Those
may also hold ``text``, written in place of the values, and ``dx`` and ``dy``: how far the
label was moved, as a share of the chart's size, or
with ``edge`` (bool) how far its corner is from the chart's. ``nowrap`` (bool) keeps a
moved label on one line however wide it is.
"""

from __future__ import annotations

import html
import logging
from collections.abc import Callable, Mapping
from typing import Any

from atboffice.modules.presentation.chart.label_box import label_box_xml, read_label_box
from atboffice.modules.presentation.chart.value_format import read_label_format, value_format_xml

logger = logging.getLogger(__name__)

# Label content flags, in the order Office writes the parts of one label.
_SHOW = (
    ("series", "showSerName"),
    ("category", "showCatName"),
    ("value", "showVal"),
    ("percent", "showPercent"),
)
_TRUE = ("1", "true")

ColorOf = Callable[[Any], str]


def _flag(parent: Any, tag: str, ns: dict[str, str]) -> bool | None:
    el = parent.find(f"c:{tag}", ns)
    return None if el is None else el.get("val", "1") in _TRUE


def _index(el: Any, ns: dict[str, str]) -> int | None:
    idx = el.find("c:idx", ns)
    try:
        value = int(idx.get("val", "")) if idx is not None else -1
    except ValueError:
        logger.debug("Ignoring a chart point with a malformed index", exc_info=True)
        return None
    return value if value >= 0 else None


def parse_point_colors(ser: Any, ns: dict[str, str], color_of: ColorOf) -> dict[int, str]:
    """``{point index: colour}`` for the points of ``c:ser`` that set their own fill.

    The colour is "#RRGGBB", or "#AARRGGBB" where a solid fill is see-through.
    """
    out: dict[int, str] = {}
    for d_pt in ser.findall("c:dPt", ns):
        idx = _index(d_pt, ns)
        sp_pr = d_pt.find("c:spPr", ns)
        color = color_of(sp_pr)
        if idx is not None and color:
            out[idx] = _with_alpha(color, sp_pr, ns)
    return out


def _with_alpha(color: str, sp_pr: Any, ns: dict[str, str]) -> str:
    """``color`` ("#RRGGBB") with the opacity its solid fill states."""
    el = sp_pr.find("a:solidFill/*/a:alpha", ns)
    if el is None or len(color) != 7:
        return color
    try:
        alpha = round(int(el.get("val", "100000")) / 100000 * 255)
    except ValueError:
        logger.debug("Ignoring a malformed chart colour alpha", exc_info=True)
        return color
    return color if alpha >= 255 else f"#{max(0, alpha):02X}{color[1:]}"


def _text_format(el: Any, ns: dict[str, str], color_of: ColorOf) -> dict[str, Any]:
    r_pr = el.find("c:txPr//a:defRPr", ns)
    if r_pr is None:  # text of its own is formatted where it stands
        r_pr = el.find("c:tx/c:rich//a:defRPr", ns)
    if r_pr is None:
        r_pr = el.find("c:tx/c:rich//a:rPr", ns)
    if r_pr is None:
        return {}
    out: dict[str, Any] = {}
    try:
        if r_pr.get("sz"):
            out["sz"] = int(r_pr.get("sz")) / 100.0
    except ValueError:
        logger.debug("Ignoring a malformed chart label size", exc_info=True)
    if r_pr.get("b") is not None:
        out["b"] = r_pr.get("b") in _TRUE
    color = color_of(r_pr)
    if color:
        out["color"] = color
    latin = r_pr.find("a:latin", ns)
    face = latin.get("typeface", "") if latin is not None else ""
    if face and not face.startswith("+"):
        out["face"] = face
    return out


def _label_format(el: Any, ns: dict[str, str], color_of: ColorOf) -> dict[str, Any]:
    out = _text_format(el, ns, color_of)
    if _flag(el, "delete", ns):
        out["show"] = False
        return out
    kinds = [kind for kind, tag in _SHOW if _flag(el, tag, ns)]
    out["show"] = bool(kinds)
    if kinds:
        out["kind"] = "+".join(kinds)
    pos = el.find("c:dLblPos", ns)
    if pos is not None and pos.get("val"):
        out["pos"] = pos.get("val")
    if _wrap(el, ns) == "none":
        out["nowrap"] = True
    separator = el.find("c:separator", ns)
    if separator is not None:
        out["sep"] = separator.text or ""
    return out


def _wrap(el: Any, ns: dict[str, str]) -> str | None:
    """How the text of a label wraps, where the file says so."""
    for path in ("c:tx/c:rich/a:bodyPr", "c:txPr/a:bodyPr"):
        body = el.find(path, ns)
        if body is not None and body.get("wrap"):
            return str(body.get("wrap"))
    return None


def _own_text(d_lbl: Any, ns: dict[str, str]) -> dict[str, Any]:
    """The text a person gave the label of one point, and where they moved it."""
    out: dict[str, Any] = {}
    rich = d_lbl.find("c:tx/c:rich", ns)
    if rich is not None:
        lines = [
            "".join(t.text or "" for t in p.findall(".//a:t", ns)) for p in rich.findall("a:p", ns)
        ]
        if text := "\n".join(lines).strip():
            out["text"] = text
    place = d_lbl.find("c:layout/c:manualLayout", ns)
    for key, tag in (("dx", "x"), ("dy", "y")):
        el = place.find(f"c:{tag}", ns) if place is not None else None
        try:
            share = float(el.get("val", "0")) if el is not None else 0.0
        except ValueError:
            logger.debug("Ignoring a malformed chart label position", exc_info=True)
            continue
        if share and -1.0 <= share <= 1.0:
            out[key] = share
    mode = place.find("c:xMode", ns) if place is not None else None
    if mode is not None and mode.get("val") == "edge":
        out["edge"] = True
    return out


def parse_labels(
    d_lbls: Any,
    ns: dict[str, str],
    color_of: ColorOf,
    default_color: str = "",
    points: Any = None,
    theme: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """The label format of a ``c:dLbls`` element; None when it shows no label at all.

    ``points`` is the ``c:val`` or ``c:yVal`` of the series; ``theme`` has the colours the
    boxes of the labels name.
    """
    if d_lbls is None:
        return None
    out = _label_format(d_lbls, ns, color_of)
    box = read_label_box(d_lbls, theme or {})
    if box:
        out["box"] = box
    pts: dict[str, dict[str, Any]] = {}
    for d_lbl in d_lbls.findall("c:dLbl", ns):
        idx = _index(d_lbl, ns)
        if idx is not None:
            fmt = _label_format(d_lbl, ns, color_of)
            if out.get("nowrap") and _wrap(d_lbl, ns) not in (None, "none"):
                fmt["nowrap"] = False
            pts[str(idx)] = fmt | _own_text(d_lbl, ns) if fmt["show"] else fmt
            if fmt["show"] and d_lbl.find("c:numFmt", ns) is not None:
                pts[str(idx)] |= read_label_format(d_lbl, points, ns)
            own_box = read_label_box(d_lbl, theme or {}) if fmt["show"] else None
            if own_box or (box and own_box is not None):
                pts[str(idx)]["box"] = own_box
    if not out["show"] and not any(p["show"] for p in pts.values()):
        return None
    out |= read_label_format(d_lbls, points, ns)
    if default_color:
        out.setdefault("color", default_color)
    if (leader := _flag(d_lbls, "showLeaderLines", ns)) is not None:
        out["leader"] = leader
    if pts:
        out["pts"] = pts
    return out


def lift_common_labels(chart: Any) -> None:
    """Move labels every series shows to ``chart.labels`` / ``chart.lbl_kind``.

    That is the switch the chart dialogs work with, so turning labels off there also
    hides labels that came from a file. A chart where only some series are labelled
    keeps them on those series.
    """
    formats = [s.lbl for s in chart.series]
    if not formats or not all(f and f.get("show") for f in formats):
        return
    kinds = {f.get("kind") for f in formats}
    if len(kinds) != 1:
        return
    chart.labels = True
    chart.lbl_kind = str(kinds.pop())
    for f in formats:
        del f["show"], f["kind"]


def label_for(chart: Any, series: Any, ci: int) -> dict[str, Any] | None:
    """The format of the label on point ``ci``, or None when it has no label."""
    if ci in series.gaps:
        return None
    base = dict(series.lbl or {})
    pts = base.pop("pts", None) or {}
    if not chart.labels and not base.get("show") and not pts:
        return None
    # A series switched on for itself; otherwise the chart's own switch decides.
    out = {"show": bool(chart.labels), "kind": chart.lbl_kind} | base
    point = pts.get(str(ci))
    if point is not None and ("show" in base or chart.labels):
        out |= point
    return out if out["show"] else None


def _color_xml(color: Any, percent: int = 100) -> str:
    """The solid fill of ``color`` ("#RRGGBB"), see-through below 100 percent."""
    text = str(color or "").lstrip("#")
    if len(text) != 6:
        return ""
    value = f'<a:srgbClr val="{html.escape(text.upper())}"'
    if percent < 100:
        value += f'><a:alpha val="{percent * 1000}"/></a:srgbClr>'
    else:
        value += "/>"
    return f"<a:solidFill>{value}</a:solidFill>"


def point_colors_xml(colors: dict[int, str]) -> str:
    """``c:dPt`` elements for the points with their own fill."""
    return "".join(
        f'<c:dPt><c:idx val="{i}"/><c:bubble3D val="0"/><c:spPr>{fill}</c:spPr></c:dPt>'
        for i, c in sorted(colors.items())
        if (fill := _point_fill_xml(c))
    )


def _point_fill_xml(color: str) -> str:
    text = str(color or "").lstrip("#")
    if len(text) != 8:
        return _color_xml(color)
    try:
        # Whole percents, which 255 steps tell apart, so that 50% is written as 50%.
        percent = round(int(text[:2], 16) / 2.55)
    except ValueError:
        logger.debug("Ignoring a malformed chart point colour", exc_info=True)
        return ""
    return _color_xml(text[2:], percent)


def _format_xml(fmt: dict[str, Any], is_pie: bool) -> str:
    if not fmt.get("show"):
        return '<c:delete val="1"/>'
    kinds = str(fmt.get("kind") or ("percent" if is_pie else "value")).split("+")
    attrs = ""
    if fmt.get("sz"):
        attrs += f' sz="{round(float(fmt["sz"]) * 100)}"'
    if "b" in fmt:
        attrs += f' b="{int(bool(fmt["b"]))}"'
    body = _color_xml(fmt.get("color"))
    if fmt.get("face"):
        body += f'<a:latin typeface="{html.escape(str(fmt["face"]))}"/>'
    body_pr = '<a:bodyPr wrap="none"/>' if fmt.get("nowrap") else "<a:bodyPr/>"
    text = ""
    if fmt.get("dx") or fmt.get("dy") or fmt.get("edge"):
        modes = '<c:xMode val="edge"/><c:yMode val="edge"/>' if fmt.get("edge") else ""
        text = (
            f'<c:layout><c:manualLayout>{modes}<c:x val="{float(fmt.get("dx") or 0)}"/>'
            f'<c:y val="{float(fmt.get("dy") or 0)}"/></c:manualLayout></c:layout>'
        )
    if fmt.get("text"):
        paragraphs = "".join(
            f"<a:p><a:pPr><a:defRPr{attrs}>{body}</a:defRPr></a:pPr>"
            f'<a:r><a:rPr lang="en-US"{attrs}>{body}</a:rPr>'
            f"<a:t>{html.escape(line)}</a:t></a:r></a:p>"
            for line in str(fmt["text"]).split("\n")
        )
        text += f"<c:tx><c:rich>{body_pr}<a:lstStyle/>{paragraphs}</c:rich></c:tx>"
    if fmt.get("fmt"):
        text += value_format_xml(fmt)
    text += label_box_xml(fmt.get("box"))
    if not fmt.get("text") and (attrs or body or fmt.get("nowrap")):
        text += (
            f"<c:txPr>{body_pr}<a:lstStyle/><a:p><a:pPr><a:defRPr{attrs}>{body}</a:defRPr>"
            '</a:pPr><a:endParaRPr lang="en-US"/></a:p></c:txPr>'
        )
    pos = f'<c:dLblPos val="{html.escape(str(fmt["pos"]))}"/>' if fmt.get("pos") else ""
    shows = "".join(
        f'<c:{tag} val="{int(kind in kinds)}"/>'
        for kind, tag in (
            ("value", "showVal"),
            ("category", "showCatName"),
            ("series", "showSerName"),
            ("percent", "showPercent"),
        )
    )
    return (
        f'{text}{pos}<c:showLegendKey val="0"/>{shows}<c:showBubbleSize val="0"/>'
        f"{_separator_xml(fmt.get('sep'))}"
    )


def _separator_xml(separator: Any) -> str:
    if separator is None:
        return ""
    # A bare carriage return would be read back as a line feed.
    text = html.escape(str(separator), quote=False).replace("\r", "&#13;")
    return f"<c:separator>{text}</c:separator>"


def labels_xml(chart: Any, series: Any) -> str:
    """``c:dLbls`` of one series, or "" when it shows no labels."""
    base = dict(series.lbl or {})
    pts = base.pop("pts", None) or {}
    if not chart.labels and not base.get("show") and not (pts and "show" in base):
        return ""
    is_pie = chart.kind in ("pie", "doughnut")
    whole = {"show": bool(chart.labels), "kind": chart.lbl_kind} | base
    singles = "".join(
        f'<c:dLbl><c:idx val="{int(i)}"/>{_format_xml(whole | p, is_pie)}</c:dLbl>'
        for i, p in sorted(pts.items(), key=lambda item: int(item[0]))
    )
    leader = whole.get("leader")
    lines = "" if leader is None else f'<c:showLeaderLines val="{int(bool(leader))}"/>'
    if not whole.get("show"):
        lines = ""  # nothing may follow <c:delete>
    return f"<c:dLbls>{singles}{_format_xml(whole, is_pie)}{lines}</c:dLbls>"
