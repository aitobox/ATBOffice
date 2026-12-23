# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide transitions (``<p:transition>``) for the PPTX writer."""

from __future__ import annotations

import logging
from collections.abc import Callable
from xml.sax.saxutils import quoteattr

from atboffice.modules.presentation.io.xml_utils import NS_R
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


def _unchanged_xml(trans: Transition, resolver: Callable[[str], str] | None) -> str | None:
    """The markup the transition was loaded from, or None when it no longer applies."""
    if trans.source is None or trans.source.values != trans.values():
        return None
    root = ET.fromstring(trans.source.xml)
    embeds = [el for el in root.iter() if el.get(f"{{{NS_R}}}embed")]
    if not embeds:
        return trans.source.xml
    rid = resolver(SOUND_KEY) if resolver else ""
    if not rid:
        return None
    for el in embeds:
        el.set(f"{{{NS_R}}}embed", rid)
    return ET.tostring(root, encoding="unicode")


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
    kept = _unchanged_xml(trans, media_resolver)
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
