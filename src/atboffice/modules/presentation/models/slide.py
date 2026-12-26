# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide and transition models for Lectern presentations."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field, fields
from typing import Any

from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.custom_layouts import is_custom_key
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.layouts import layout_frames, make_layout_placeholder
from atboffice.modules.presentation.models.shape import Fill, Shape

#: Milliseconds each speed plays for, as PowerPoint times ``p:transition/@spd``.
TRANSITION_SPEEDS = {"fast": 500, "med": 750, "slow": 1000}


def speed_for(ms: int) -> str:
    """The speed whose time is nearest above ``ms``: PowerPoint saves 0.7 s as "med"."""
    return next((name for name, limit in TRANSITION_SPEEDS.items() if ms <= limit), "slow")


@dataclass(frozen=True)
class TransitionSource:
    """The markup a transition was loaded from, and the values that were read from it.

    PowerPoint has effects Lectern does not know (``p14:vortex``, Morph...). A transition
    nobody changed is saved as it was loaded, so these are kept.
    """

    xml: str
    values: dict[str, Any]


@dataclass
class Transition:
    """Slide transition animation and advance timing."""

    type: str = "none"  # "none", "fade", "wipe", "push", "split", etc.
    speed: str = "fast"  # "fast", "med", "slow"
    click: bool = True  # Advance on mouse click
    after: float | None = None  # Advance automatically after N seconds
    dir: str | None = None
    thruBlk: bool = False
    spokes: int | None = None
    orient: str | None = None
    dur: int | None = None  # milliseconds; None plays for as long as ``speed`` says
    sound: str = ""
    sound_key: str = ""  # the sound's file in the deck's media, when it is not a built-in one
    source: TransitionSource | None = field(default=None, repr=False, compare=False)

    def values(self) -> dict[str, Any]:
        """Every setting, for telling what changed since the transition was loaded."""
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != "source"}

    @property
    def length_ms(self) -> int:
        """How long the effect plays."""
        return self.dur if self.dur is not None else TRANSITION_SPEEDS.get(self.speed, 500)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "type": self.type,
            "spd": self.speed,
            "click": self.click,
            "after": self.after,
        }
        if self.dir is not None:
            d["dir"] = self.dir
        if self.thruBlk:
            d["thruBlk"] = True
        if self.spokes is not None:
            d["spokes"] = self.spokes
        if self.orient is not None:
            d["orient"] = self.orient
        if self.dur is not None:
            d["dur"] = self.dur
        if self.sound:
            d["sound"] = self.sound
        if self.sound_key:
            d["sound_key"] = self.sound_key
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Transition:
        if not data:
            return cls()
        return cls(
            type=str(data.get("type", "none")),
            speed=str(data.get("spd", data.get("speed", "fast"))),
            click=bool(data.get("click", True)),
            after=float(data["after"]) if data.get("after") is not None else None,
            dir=str(data["dir"]) if data.get("dir") is not None else None,
            thruBlk=bool(data.get("thruBlk", False)),
            spokes=int(data["spokes"]) if data.get("spokes") is not None else None,
            orient=str(data["orient"]) if data.get("orient") is not None else None,
            dur=int(data["dur"]) if data.get("dur") is not None else None,
            sound=str(data.get("sound", "") or ""),
            sound_key=str(data.get("sound_key", "") or ""),
        )


def default_amount(eff: str) -> float:
    """PowerPoint's default for an effect with an amount: grow to 150 %, or one full turn."""
    return 150.0 if eff == "growShrink" else 360.0


@dataclass
class Animation:
    """Shape entry/exit/emphasis/motion-path animation on a slide."""

    id: str
    sid: str  # Target shape id
    cls: str = "entr"  # "entr", "emph", "exit", "path"
    eff: str = "appear"  # Effect name (e.g. flyIn, zoom, spin, right)
    dir: str | None = None
    start: str = "click"  # "click", "with", "after"
    dur: int = 500  # duration in milliseconds
    delay: int = 0  # delay in milliseconds
    by: str = "all"  # "all" or "para" (by paragraph)
    repeat: int = 1  # for emphasis (e.g. spin, teeter)
    amount: float | None = None  # spin: degrees, growShrink: percent; None picks the default
    pts: list[list[float]] = field(default_factory=list)  # for motion paths
    para: int | None = None  # specific paragraph index when expanded
    # Shape whose click starts this effect, instead of its turn on the slide.
    trigger_sid: str | None = None

    def __post_init__(self) -> None:
        if self.amount is None:
            self.amount = default_amount(self.eff)

    # Backwards compatibility properties
    @property
    def type(self) -> str:
        return self.eff

    @type.setter
    def type(self, val: str) -> None:
        self.eff = val

    @property
    def trigger(self) -> str:
        return self.start

    @trigger.setter
    def trigger(self, val: str) -> None:
        self.start = val

    @property
    def duration(self) -> float:
        return self.dur / 1000.0

    @duration.setter
    def duration(self, val: float) -> None:
        self.dur = int(val * 1000)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "sid": self.sid,
            "cls": self.cls,
            "eff": self.eff,
            "type": self.eff,
            "dir": self.dir,
            "start": self.start,
            "trigger": self.start,
            "dur": self.dur,
            "duration": self.dur / 1000.0,
            "delay": self.delay,
            "by": self.by,
            "repeat": self.repeat,
            "amount": self.amount,
        }
        if self.trigger_sid:
            d["triggerSid"] = self.trigger_sid
        if self.pts:
            d["pts"] = self.pts
        if self.para is not None:
            d["para"] = self.para
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Animation:
        eff = str(data.get("eff", data.get("type", "appear")))
        cls_val = str(data.get("cls", "entr"))
        start = str(data.get("start", data.get("trigger", "click")))
        dur = int(data.get("dur", int(float(data.get("duration", 0.5)) * 1000)))
        return cls(
            id=str(data.get("id", f"a_{uuid.uuid4().hex[:6]}")),
            sid=str(data.get("sid", "")),
            cls=cls_val,
            eff=eff,
            dir=str(data["dir"]) if data.get("dir") is not None else None,
            start=start,
            dur=dur,
            delay=int(data.get("delay", 0)),
            by=str(data.get("by", "all")),
            repeat=int(data.get("repeat", 1)),
            amount=float(data["amount"]) if data.get("amount") is not None else None,
            pts=[list(p) for p in data.get("pts", [])] if "pts" in data else [],
            para=int(data["para"]) if data.get("para") is not None else None,
            trigger_sid=data.get("triggerSid") or None,
        )


@dataclass
class Slide:
    """Individual slide holding shapes, layout type, and speaker notes."""

    id: str
    layout: str = "text"
    design_id: str = ""
    shapes: list[Shape] = field(default_factory=list)
    notes: str = ""
    transition: Transition = field(default_factory=Transition)
    animations: list[Animation] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    hidden: bool = False
    bg: Fill | None = None
    hide_master: bool = False
    has_timing: bool = False
    raw_timing_xml: str | None = None
    # What ``raw_timing_xml`` says as the model reads it (io.writer_timing.timing_key); the
    # markup is saved again while the slide still says the same. A duplicate has none.
    raw_timing_key: str = field(default="", repr=False, compare=False)
    is_imported: bool = False
    clr_map_ovr: dict[str, str] = field(default_factory=dict)
    hf: Any | None = None
    # Numeric id from <p:sldId id="..."> (256..2^31-1). Kept on save because section
    # lists and custom shows reference slides by it. None for slides created here.
    pres_slide_id: int | None = None
    # Background graphics of the slide's own layout (loaded from a file). Drawn above
    # the master's graphics, which the layout can hide (showMasterSp="0").
    layout_decos: list[Shape] = field(default_factory=list)
    layout_hides_master: bool = False
    # SourceControls of a loaded slide with ActiveX controls. A duplicate has none.
    source_controls: Any = field(default=None, repr=False, compare=False)

    def add_shape(self, shape: Shape) -> None:
        self.shapes.append(shape)

    def remove_shape(self, shape_id: str) -> bool:
        for i, s in enumerate(self.shapes):
            if s.id == shape_id:
                del self.shapes[i]
                return True
            if s.type == "group" and s.kids:
                for j, k in enumerate(s.kids):
                    if k.id == shape_id:
                        del s.kids[j]
                        return True
        return False

    def find_shape(self, shape_id: str) -> Shape | None:
        for s in self.shapes:
            if s.id == shape_id:
                return s
            if s.type == "group":
                for k in s.kids:
                    if k.id == shape_id:
                        return k
        return None

    def get_title(self) -> str:
        for s in self.shapes:
            if s.placeholder and s.placeholder.type in ("title", "ctrTitle") and s.text:
                return s.text.plain_text.strip().replace("\n", " ")
        return ""

    def all_text(self) -> str:
        out: list[str] = []
        for s in self.shapes:
            if s.text:
                out.append(s.text.plain_text)
            if s.kids:
                for k in s.kids:
                    if k.text:
                        out.append(k.text.plain_text)
        return "\n".join(out)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "layout": self.layout,
            "design": self.design_id,
            "shapes": [s.to_dict() for s in self.shapes],
            "notes": self.notes,
            "trans": self.transition.to_dict(),
            "anims": [a.to_dict() for a in self.animations],
            "comments": [c.to_dict() for c in self.comments],
            "hidden": self.hidden,
        }
        if self.bg is not None:
            d["bg"] = self.bg.to_dict()
        if self.hide_master:
            d["hide_master"] = True
            d["hideMaster"] = True
        if self.clr_map_ovr:
            d["clrMapOvr"] = dict(self.clr_map_ovr)
        if self.layout_decos:
            d["layoutDeco"] = [s.to_dict() for s in self.layout_decos]
        if self.layout_hides_master:
            d["layoutHidesMaster"] = True
        if self.hf is not None and hasattr(self.hf, "to_dict"):
            d["hf"] = self.hf.to_dict()
        elif isinstance(self.hf, dict):
            d["hf"] = dict(self.hf)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Slide:
        bg_data = data.get("bg")
        bg_fill = Fill.from_dict(bg_data) if bg_data else None
        hide_master = bool(data.get("hide_master", data.get("hideMaster", False)))
        hf_val = None
        if data.get("hf") is not None:
            from atboffice.modules.presentation.models.presentation import HeaderFooterSettings

            hf_val = HeaderFooterSettings.from_dict(data.get("hf"))
        return cls(
            id=str(data.get("id", f"sl_{uuid.uuid4().hex[:8]}")),
            layout=str(data.get("layout", "text")),
            design_id=str(data.get("design", "")),
            shapes=[Shape.from_dict(s) for s in data.get("shapes", [])],
            notes=str(data.get("notes", "")),
            transition=Transition.from_dict(data.get("trans")),
            animations=[Animation.from_dict(a) for a in data.get("anims", [])],
            comments=[Comment.from_dict(c) for c in data.get("comments", [])],
            hidden=bool(data.get("hidden", False)),
            bg=bg_fill,
            hide_master=hide_master,
            clr_map_ovr=dict(data.get("clrMapOvr", {})),
            hf=hf_val,
            layout_decos=[Shape.from_dict(s) for s in data.get("layoutDeco", []) or []],
            layout_hides_master=bool(data.get("layoutHidesMaster", False)),
        )


def adopt_layout(slide: Slide, key: str, design: DesignTemplate) -> None:
    """Put ``slide`` on layout ``key``: a custom layout brings its graphics and background.

    A slide that leaves a custom layout drops them again. A background of the slide's own
    stays, and a slide moving between built-in layouts keeps what its file gave it.
    """
    custom = design.custom_layout(key)
    if custom is not None or is_custom_key(slide.layout):
        slide.layout_decos = custom.graphics() if custom is not None else []
        slide.layout_hides_master = custom is not None and custom.hides_master
        inherited = getattr(slide, "_inherited_bg", None)
        if slide.bg is None or slide.bg.to_dict() == inherited:
            if custom is not None and custom.bg is not None:
                slide.bg = copy.deepcopy(custom.bg)
                slide._inherited_bg = custom.bg.to_dict()  # type: ignore[attr-defined]
            elif slide.bg is not None and inherited != design.bg.to_dict():
                slide.bg = None
    slide.layout = key


def create_slide(
    layout: str,
    design: DesignTemplate,
    slide_id: str | None = None,
) -> Slide:
    """Create a new slide with placeholders built for the requested layout and design."""
    s = Slide(
        id=slide_id or f"sl_{uuid.uuid4().hex[:8]}",
        layout=layout,
        design_id=design.id,
    )
    for fr in layout_frames(layout, design):
        s.shapes.append(make_layout_placeholder(layout, fr, design))
    adopt_layout(s, layout, design)
    return s


def dup_slide(slide: Slide) -> Slide:
    """Deep clone a slide with brand new shape IDs and re-mapped animation targets."""
    new_slide_id = f"sl_{uuid.uuid4().hex[:8]}"
    id_map: dict[str, str] = {}

    def clone_shape_with_new_id(sh: Shape) -> Shape:
        new_sh = copy.deepcopy(sh)
        nid = f"s_{uuid.uuid4().hex[:8]}"
        id_map[sh.id] = nid
        new_sh.id = nid
        # If it's a non-special placeholder, strip placeholder link in duplicated user shapes
        if new_sh.placeholder and new_sh.placeholder.type not in ("dt", "ftr", "sldNum"):
            # keep placeholder info
            pass
        if new_sh.kids:
            new_sh.kids = [clone_shape_with_new_id(k) for k in new_sh.kids]
        return new_sh

    new_shapes = [clone_shape_with_new_id(s) for s in slide.shapes]

    new_anims: list[Animation] = []
    for a in slide.animations:
        clone = copy.deepcopy(a)
        clone.id = f"a_{uuid.uuid4().hex[:6]}"
        clone.sid = id_map.get(a.sid, a.sid)
        if a.trigger_sid:
            clone.trigger_sid = id_map.get(a.trigger_sid, a.trigger_sid)
        new_anims.append(clone)

    new_comments: list[Comment] = []
    for cm in slide.comments:
        new_cm = copy.deepcopy(cm)
        new_cm.id = f"cm_{uuid.uuid4().hex[:8]}"
        if new_cm.shape_id:
            new_cm.shape_id = id_map.get(new_cm.shape_id, new_cm.shape_id)
        for rep in new_cm.replies:
            rep.id = f"rep_{uuid.uuid4().hex[:8]}"
        new_comments.append(new_cm)

    return Slide(
        id=new_slide_id,
        layout=slide.layout,
        design_id=slide.design_id,
        shapes=new_shapes,
        notes=slide.notes,
        transition=copy.deepcopy(slide.transition),
        animations=new_anims,
        comments=new_comments,
        hidden=slide.hidden,
        bg=copy.deepcopy(slide.bg),
        hide_master=slide.hide_master,
        clr_map_ovr=dict(slide.clr_map_ovr),
        hf=copy.deepcopy(slide.hf),
        is_imported=slide.is_imported,
        layout_decos=slide.layout_decos,
        layout_hides_master=slide.layout_hides_master,
    )
