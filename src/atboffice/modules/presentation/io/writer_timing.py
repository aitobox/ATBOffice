# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide timing (``<p:timing>``): animations, their build list and media playback.

The structure is the one PowerPoint writes. A click is a ``<p:par>``; inside it each run
of effects that start together is a ``<p:par>`` of its own, and one that starts *after*
the previous effects waits in its ``delay`` for as long as those take.
"""

from __future__ import annotations

import json
import logging
from itertools import count

from atboffice.modules.presentation.models.animation_directions import subtype_of
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Animation, Slide
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

ENTR_TO_PID = {
    "appear": 1,
    "flyIn": 2,
    "blinds": 3,
    "box": 4,
    "checkerboard": 5,
    "circle": 6,
    "diamond": 8,
    "dissolve": 9,
    "fade": 10,
    "peekIn": 12,
    "plus": 13,
    "randomBars": 14,
    "split": 16,
    "strips": 18,
    "wedge": 20,
    "wheel": 21,
    "wipe": 22,
    "zoom": 23,
    "ascend": 42,
    "descend": 47,
    "spinner": 49,
    "expand": 55,
}

EXIT_TO_PID = {
    "disappear": 1,
    "flyOut": 2,
    "descend": 47,
    "fade": 10,
    "zoom": 23,
}

EMPH_TO_PID = {
    "growShrink": 6,
    "spin": 8,
    "transparency": 9,
    "teeter": 32,
    "blink": 35,
}


def _motion_path(pts: list[list[float]]) -> str:
    """DrawingML motion path (``M x y L x y ... E``) relative to the shape position."""
    if not pts:
        return "M 0 0 L 0.25 0 E"
    first, *rest = pts
    segs = [f"M {first[0]:g} {first[1]:g}"] + [f"L {p[0]:g} {p[1]:g}" for p in rest]
    return " ".join(segs) + " E"


def _animation_behaviors(a: Animation, tgt: str, dur: int, ids: count) -> str:
    """Behaviour list (``p:set``/``p:animEffect``/``p:animMotion``...) for one effect."""

    def bhvr(attr: str | None, d: int) -> str:
        names = f"<p:attrNameLst><p:attrName>{attr}</p:attrName></p:attrNameLst>" if attr else ""
        return (
            f'<p:cBhvr><p:cTn id="{next(ids)}" dur="{d}" fill="hold">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
            f"{tgt}{names}</p:cBhvr>"
        )

    def visibility(val: str) -> str:
        return f'<p:set>{bhvr("style.visibility", 1)}<p:to><p:strVal val="{val}"/></p:to></p:set>'

    if a.cls == "entr":
        xml = visibility("visible")
        if a.eff not in ("appear",):
            xml += f'<p:animEffect transition="in" filter="fade">{bhvr(None, dur)}</p:animEffect>'
    elif a.cls == "exit":
        xml = ""
        if a.eff not in ("appear", "disappear"):
            xml += f'<p:animEffect transition="out" filter="fade">{bhvr(None, dur)}</p:animEffect>'
        xml += visibility("hidden")
    elif a.cls == "path":
        xml = (
            f'<p:animMotion origin="layout" path="{_motion_path(a.pts)}" '
            f'pathEditMode="relative">{bhvr("ppt_x", dur)}</p:animMotion>'
        )
    elif a.eff == "spin":
        by = int(round(float(a.amount or 360) * 60000))
        xml = f'<p:animRot by="{by}">{bhvr("r", dur)}</p:animRot>'
    else:
        by = int(round(float(a.amount or 150) * 1000)) if a.eff == "growShrink" else 150000
        xml = f'<p:animScale>{bhvr(None, dur)}<p:by x="{by}" y="{by}"/></p:animScale>'
    return xml


_EMPTY_TIMING = (
    "<p:timing><p:tnLst><p:par>"
    '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"/>'
    "</p:par></p:tnLst></p:timing>"
)


def _media_shapes(slide: Slide) -> list[Shape]:
    """The slide's sounds and videos; a plain picture has a media item (type "image") too."""
    return [
        sh
        for sh in slide.shapes
        if sh.media_item and (sh.media_item.is_audio or sh.media_item.is_video)
    ]


def timing_key(slide: Slide) -> str:
    """The animations and media playback of ``slide`` as text, to tell whether they changed."""
    media = [(sh.id, sh.media_item.playback.to_dict()) for sh in _media_shapes(slide)]
    return json.dumps([[a.to_dict() for a in slide.animations], media], sort_keys=True)


def _kept_media_timing(slide: Slide, resolved_ids: dict[str, str]) -> str | None:
    """The loaded timing of a slide with media, while nobody changed what plays on it (#1039).

    The model has no media calls (play, pause, stop), so writing the timing anew loses them.
    None when it changed or acts on a shape that is gone.
    """
    if not slide.raw_timing_xml or slide.raw_timing_key != timing_key(slide):
        return None
    root = ET.fromstring(slide.raw_timing_xml)
    if any(el.get("spid", "") not in resolved_ids for el in root.iter() if "spid" in el.attrib):
        return None
    return _retarget_timing(slide.raw_timing_xml, resolved_ids)


def _retarget_timing(raw_xml: str, resolved_ids: dict[str, str]) -> str:
    """Point a kept ``<p:timing>`` at the ids its shapes are saved with."""
    root = ET.fromstring(raw_xml)
    for elem in root.iter():
        spid = elem.get("spid")
        if spid is None:
            continue
        if spid not in resolved_ids:
            # The shape was deleted: its timeline has nothing left to act on.
            logger.info("Dropping slide timing: it targets shape %s, which is gone", spid)
            return _EMPTY_TIMING
        elem.set("spid", resolved_ids[spid])
    return ET.tostring(root, encoding="unicode")


def _preset_id(a: Animation) -> int:
    if a.cls == "exit":
        return EXIT_TO_PID.get(a.eff, ENTR_TO_PID.get(a.eff, 10))
    if a.cls == "emph":
        return EMPH_TO_PID.get(a.eff, 6)
    return 0 if a.cls == "path" else ENTR_TO_PID.get(a.eff, 10)


def _length(a: Animation) -> int:
    """Milliseconds from the start of the effect's turn to its end."""
    playing = 0 if a.eff in ("appear", "disappear") else _duration(a)
    return int(a.delay or 0) + playing


def _duration(a: Animation) -> int:
    return max(1, int(a.dur if a.dur is not None else 500))


class _Builds:
    """Gives each effect on a ``<p:sp>`` its ``grpId`` and writes ``<p:bldLst>``."""

    def __init__(self, slide: Slide, resolved_ids: dict[str, str], sp_ids: frozenset[str]) -> None:
        self._sp_ids = sp_ids
        self._shapes = {resolved_ids.get(sh.id): sh for sh in slide.shapes}
        self._count: dict[str, int] = {}
        #: (shape, class, effect) of a build by paragraph -> its group and paragraphs.
        self._by_paragraph: dict[tuple[str, str, str], tuple[int, set[int]]] = {}
        self._entries: list[str] = []

    def group(self, a: Animation, sh_id: str) -> int | None:
        if sh_id not in self._sp_ids:
            return None  # Pictures, tables and groups are not in the build list.
        key = (sh_id, a.cls, a.eff)
        if a.para is not None and key in self._by_paragraph:
            group, seen = self._by_paragraph[key]
            if a.para not in seen:
                seen.add(a.para)
                return group
        group = self._count.get(sh_id, 0)
        self._count[sh_id] = group + 1
        attrs = f'spid="{sh_id}" grpId="{group}"'
        if a.para is not None:
            self._by_paragraph[key] = (group, {a.para})
            attrs += ' build="p"'
        elif self._has_background(sh_id):
            attrs += ' animBg="1"'
        self._entries.append(f"<p:bldP {attrs}/>")
        return group

    def _has_background(self, sh_id: str) -> bool:
        shape = self._shapes.get(sh_id)
        if shape is None:
            return False
        return any(getattr(part, "type", "none") != "none" for part in (shape.fill, shape.line))

    def to_xml(self) -> str:
        return f"<p:bldLst>{''.join(self._entries)}</p:bldLst>" if self._entries else ""


def _effect(a: Animation, sh_id: str, group: int | None, ids: count) -> str:
    node_type = {"click": "clickEffect", "after": "afterEffect"}.get(a.start, "withEffect")
    para = f'<p:txEl><p:pRg st="{a.para}" end="{a.para}"/></p:txEl>' if a.para is not None else ""
    tgt = f'<p:tgtEl><p:spTgt spid="{sh_id}">{para}</p:spTgt></p:tgtEl>'
    grp_attr = f' grpId="{group}"' if group is not None else ""
    return (
        f'<p:par><p:cTn id="{next(ids)}" presetID="{_preset_id(a)}" presetClass="{a.cls}" '
        f'presetSubtype="{subtype_of(a.dir)}" fill="hold"{grp_attr} '
        f'nodeType="{node_type}">'
        f'<p:stCondLst><p:cond delay="{int(a.delay or 0)}"/></p:stCondLst>'
        f"<p:childTnLst>{_animation_behaviors(a, tgt, _duration(a), ids)}</p:childTnLst>"
        "</p:cTn></p:par>"
    )


def _par(ids: count, conditions: str, children: str) -> str:
    return (
        f'<p:par><p:cTn id="{next(ids)}" fill="hold"><p:stCondLst>{conditions}</p:stCondLst>'
        f"<p:childTnLst>{children}</p:childTnLst></p:cTn></p:par>"
    )


def _click_groups(
    animations: list[Animation],
    resolved_ids: dict[str, str],
    ids: count,
    builds: _Builds,
    main_seq_id: int | None = None,
) -> str:
    """One ``<p:par>`` per click, holding one ``<p:par>`` per run of simultaneous effects.

    ``main_seq_id`` is the main sequence's id; without it the groups belong to a trigger
    shape, whose click starts them at once.
    """
    clicks: list[list[list[Animation]]] = []
    for a in animations:
        if a.start == "click" or not clicks:
            clicks.append([[a]])
        elif a.start == "after":
            clicks[-1].append([a])
        else:
            clicks[-1][-1].append(a)

    xml = ""
    for runs in clicks:
        inner = ""
        offset = 0
        for run in runs:
            effects = ""
            for a in run:
                sh_id = resolved_ids.get(a.sid, a.sid)
                effects += _effect(a, sh_id, builds.group(a, sh_id), ids)
            inner += _par(ids, f'<p:cond delay="{offset}"/>', effects)
            offset += max(_length(a) for a in run)
        wait = f'<p:cond delay="{"0" if main_seq_id is None else "indefinite"}"/>'
        if main_seq_id is not None and runs[0][0].start != "click":
            # The slide opens with this group: it begins with the sequence, not on a click.
            wait += f'<p:cond evt="onBegin" delay="0"><p:tn val="{main_seq_id}"/></p:cond>'
        xml += _par(ids, wait, inner)
    return xml


def _media_node(shape: Shape, sh_id: str, ids: count) -> str:
    """The playback node of a sound or a video."""
    item = shape.media_item
    pb = item.playback if item else None
    vol = int((pb.volume if pb else 0.8) * 100000)
    show_when_stopped = "0" if (pb and pb.hide_while_not_playing) else "1"
    repeat_attr = ' repeatCount="indefinite"' if (pb and pb.loop) else ""
    tag = "p:audio" if item is not None and item.is_audio else "p:video"
    start_delay = "0" if (pb and pb.auto_play) else "indefinite"
    return (
        f'<{tag}><p:cMediaNode vol="{vol}" showWhenStopped="{show_when_stopped}">'
        f'<p:cTn id="{next(ids)}" fill="hold"{repeat_attr}>'
        f'<p:stCondLst><p:cond delay="{start_delay}"/></p:stCondLst>'
        "</p:cTn>"
        f'<p:tgtEl><p:spTgt spid="{sh_id}"/></p:tgtEl>'
        f"</p:cMediaNode></{tag}>"
    )


def _interactive_sequence(target: str, groups: str, seq_id: int) -> str:
    click = (
        f'<p:cond evt="onClick" delay="0"><p:tgtEl><p:spTgt spid="{target}"/></p:tgtEl></p:cond>'
    )
    return (
        f'<p:seq concurrent="1" nextAc="seek"><p:cTn id="{seq_id}" restart="whenNotActive" '
        'fill="hold" evtFilter="cancelBubble" nodeType="interactiveSeq">'
        f"<p:stCondLst>{click}</p:stCondLst>"
        '<p:endSync evt="end" delay="0"><p:rtn val="all"/></p:endSync>'
        f"<p:childTnLst>{groups}</p:childTnLst></p:cTn>"
        f"<p:nextCondLst>{click}</p:nextCondLst></p:seq>"
    )


def _turn(event: str) -> str:
    """The condition that moves the main sequence on (``onNext``) or back (``onPrev``)."""
    return f'<p:cond evt="{event}" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond>'


_MAIN_SEQ_ID = 2


def timing_to_xml(
    slide: Slide, resolved_ids: dict[str, str], sp_ids: frozenset[str] = frozenset()
) -> str:
    """The slide's ``<p:timing>``, or "" when nothing on it plays.

    ``resolved_ids`` maps model shape ids to the saved ones; ``sp_ids`` are the saved ids
    of the slide's ``<p:sp>`` shapes, the only ones the build list names.
    """
    media_shapes = _media_shapes(slide)
    # An effect whose shape is gone has nothing to play on, and PowerPoint rejects its id.
    animations = [a for a in slide.animations or [] if a.sid in resolved_ids]

    if not media_shapes and not animations:
        if getattr(slide, "raw_timing_xml", None):
            return _retarget_timing(slide.raw_timing_xml, resolved_ids)
        if getattr(slide, "has_timing", False):
            return _EMPTY_TIMING
        return ""

    kept = _kept_media_timing(slide, resolved_ids) if media_shapes else None
    if kept is not None:
        return kept

    ids = count(_MAIN_SEQ_ID + 1)
    # CT_TimeNodeList takes <p:audio>/<p:video>, never a bare <p:cMediaNode>. They sit beside
    # the main sequence, as PowerPoint writes them.
    media = "".join(_media_node(sh, resolved_ids.get(sh.id, "2"), ids) for sh in media_shapes)

    builds = _Builds(slide, resolved_ids, sp_ids)
    main = [a for a in animations if not a.trigger_sid]
    main_seq = ""
    if main:
        groups = _click_groups(main, resolved_ids, ids, builds, _MAIN_SEQ_ID)
        main_seq = (
            '<p:seq concurrent="1" nextAc="seek">'
            f'<p:cTn id="{_MAIN_SEQ_ID}" dur="indefinite" nodeType="mainSeq">'
            f"<p:childTnLst>{groups}</p:childTnLst></p:cTn>"
            f"<p:prevCondLst>{_turn('onPrev')}</p:prevCondLst>"
            f"<p:nextCondLst>{_turn('onNext')}</p:nextCondLst>"
            "</p:seq>"
        )

    triggers: dict[str, list[Animation]] = {}
    for a in animations:
        if a.trigger_sid:
            triggers.setdefault(a.trigger_sid, []).append(a)
    interactive = ""
    for sid, effects in triggers.items():
        target = resolved_ids.get(sid)
        if target is None:  # the trigger was deleted, and its effects with it
            continue
        seq_id = next(ids)
        interactive += _interactive_sequence(
            target, _click_groups(effects, resolved_ids, ids, builds), seq_id
        )

    return (
        "<p:timing><p:tnLst><p:par>"
        '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        f"<p:childTnLst>{main_seq}{interactive}{media}</p:childTnLst>"
        "</p:cTn>"
        f"</p:par></p:tnLst>{builds.to_xml()}</p:timing>"
    )
