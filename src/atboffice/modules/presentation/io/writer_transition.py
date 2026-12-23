# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide transitions (``<p:transition>``) for the PPTX writer."""

from __future__ import annotations

import logging
from collections.abc import Callable
from xml.sax.saxutils import quoteattr

from atboffice.modules.presentation.io.xml_utils import NS_P, NS_R
from atboffice.modules.presentation.models.slide import (
    TRANSITION_SPEEDS,
    Transition,
    speed_for,
)
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"

#: What the media resolver is asked for to embed the transition's sound.
SOUND_KEY = "transition_sound:"

_EFFECT_FIELDS = ("type", "dir", "thruBlk", "spokes", "orient")


def _effect_xml(trans: Transition) -> str:
    t_type = trans.type
    child = ""
    if t_type in ("fade", "circle", "diamond", "dissolve", "newsflash", "plus", "wedge"):
        child = f"<p:{t_type}/>"
    elif t_type in ("wipe", "push", "cover", "pull"):
        d = trans.dir or "l"
        child = f'<p:{t_type} dir="{d}"/>'
    elif t_type in ("blinds", "checker", "randomBar", "comb"):
        d = trans.dir or "horz"
        child = f'<p:{t_type} dir="{d}"/>'
    elif t_type == "split":
        o = trans.orient or "horz"
        d = trans.dir or "out"
        child = f'<p:split orient="{o}" dir="{d}"/>'
    elif t_type == "wheel":
        spokes = trans.spokes or 4
        child = f'<p:wheel spokes="{spokes}"/>'
    elif t_type == "zoom":
        d = trans.dir or "in"
        child = f'<p:zoom dir="{d}"/>'
    elif t_type == "cut":
        thru = ' thruBlk="1"' if trans.thruBlk else ""
        child = f"<p:cut{thru}/>"
    elif t_type == "strips":
        d = trans.dir or "ld"
        child = f'<p:strips dir="{d}"/>'
    elif t_type == "random":
        child = "<p:random/>"
    elif t_type != "none":
        child = f"<p:{t_type}/>"

    return child


def _local(el: ET.ElementType) -> str:
    return ET.QName(el).localname


def _loaded_xml(trans: Transition, resolver: Callable[[str], str] | None) -> str | None:
    """The markup the transition was loaded from, with the settings changed since then.

    None when there is none, or when another effect was chosen.
    """
    if trans.source is None:
        return None
    old, new = trans.source.values, trans.values()
    if any(old[key] != new[key] for key in _EFFECT_FIELDS):
        return None
    root = ET.fromstring(trans.source.xml)
    if any(not el.get(f"{{{NS_R}}}embed") for el in root.iter(f"{{{NS_P}}}snd")):
        return None  # saved by an earlier Lectern, which left out the sound's file
    elements = [el for el in root.iter(f"{{{NS_P}}}transition")]
    timing = ("speed", "dur", "click", "after")
    if any(old[key] != new[key] for key in timing):
        if trans.dur is not None and root.tag == f"{{{NS_P}}}transition":
            return None  # an exact duration needs the mc:AlternateContent block
        for el in elements:
            _set_timing(el, trans)
    if any(old[key] != new[key] for key in ("sound", "sound_key")):
        for el in elements:
            for action in [child for child in el if _local(child) == "sndAc"]:
                el.remove(action)
            sound = _sound_xml(trans, resolver)
            if sound:
                wrapper = f'<x xmlns:p="{NS_P}" xmlns:r="{NS_R}">{sound}</x>'
                el.insert(1, ET.fromstring(wrapper)[0])
    else:
        embeds = [el for el in root.iter() if el.get(f"{{{NS_R}}}embed")]
        rid = resolver(SOUND_KEY) if embeds and resolver else ""
        if embeds and not rid:
            return None
        for el in embeds:
            el.set(f"{{{NS_R}}}embed", rid)
    return ET.tostring(root, encoding="unicode")


def _set_timing(el: ET.ElementType, trans: Transition) -> None:
    el.set("spd", trans.speed if trans.dur is None else speed_for(trans.dur))
    dur = f"{{{NS_P14}}}dur"
    parent = el.getparent()
    in_choice = parent is not None and _local(parent) == "Choice"
    if el.get(dur) is not None or (in_choice and trans.dur is not None):
        el.set(dur, str(max(1, trans.length_ms)))
    for name, value in (
        ("advClick", None if trans.click else "0"),
        ("advTm", None if trans.after is None else str(int(round(trans.after * 1000)))),
    ):
        if value is None:
            el.attrib.pop(name, None)
        else:
            el.set(name, value)


def _sound_xml(trans: Transition, resolver: Callable[[str], str] | None) -> str:
    if not trans.sound:
        return ""
    rid = resolver(SOUND_KEY) if resolver else ""
    if not rid:
        # A sound without its file makes PowerPoint repair the deck.
        logger.warning("Transition sound %r has no file; it is not saved", trans.sound)
        return ""
    return (
        f'<p:sndAc><p:stSnd><p:snd r:embed="{rid}" name={quoteattr(trans.sound)}/>'
        "</p:stSnd></p:sndAc>"
    )


def transition_to_xml(
    trans: Transition | None, media_resolver: Callable[[str], str] | None = None
) -> str:
    """The slide's ``<p:transition>``, or "" for a slide without one.

    ``spd`` has three steps. Any other duration goes into ``p14:dur``, inside
    ``mc:AlternateContent`` as PowerPoint writes it, with ``spd`` for older readers.
    """
    if not trans:
        return ""
    kept = _loaded_xml(trans, media_resolver)
    if kept is not None:
        return kept
    if trans.type == "none" and trans.click and trans.after is None and not trans.sound:
        return ""

    speed = trans.speed if trans.dur is None else speed_for(trans.dur)
    attrs = [f'spd="{speed or "fast"}"']
    if not trans.click:
        attrs.append('advClick="0"')
    if trans.after is not None:
        attrs.append(f'advTm="{int(round(trans.after * 1000))}"')
    body = _effect_xml(trans) + _sound_xml(trans, media_resolver)
    plain = f"<p:transition {' '.join(attrs)}>{body}</p:transition>"
    if trans.type == "none" or trans.dur is None or trans.dur == TRANSITION_SPEEDS[speed]:
        return plain
    exact = f'<p:transition {" ".join(attrs)} p14:dur="{max(1, trans.dur)}">{body}</p:transition>'
    return (
        f'<mc:AlternateContent xmlns:mc="{NS_MC}"><mc:Choice xmlns:p14="{NS_P14}" Requires="p14">'
        f"{exact}</mc:Choice><mc:Fallback>{plain}</mc:Fallback></mc:AlternateContent>"
    )
