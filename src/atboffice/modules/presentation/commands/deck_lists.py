# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``lectern.section.*``, ``lectern.custom_show.*`` and the design's theme effects (#805, #807)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.presentation.commands._common import (
    invalid,
    lectern,
    slide_index,
    spec_factory,
)
from atboffice.modules.presentation.commands.session import SCOPE_SLIDES, SCOPE_THEME
from atboffice.modules.presentation.models.deck_lists import (
    CustomShow,
    Section,
    normalize_sections,
    section_index_of,
)
from atboffice.modules.presentation.models.theme_effects import THEME_EFFECTS


def _sections(pres: Any) -> dict[str, Any]:
    normalize_sections(pres)
    return {"sections": [{"name": s.name, "slides": len(s.slides)} for s in pres.sections]}


def _section(pres: Any, index: int) -> int:
    if not 0 <= index < len(pres.sections):
        raise invalid(f"section {index} does not exist", sections=len(pres.sections))
    return index


@dataclass
class AddSectionParams:
    """Start a section named ``name`` at slide position ``slide`` (counted from 0)."""

    slide: int
    name: str


def add_section(session: DocumentSession, params: AddSectionParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    at = slide_index(pres, params.slide)
    name = params.name.strip()
    if not name:
        raise invalid("a section needs a name")
    holder = section_index_of(pres, at)
    if holder is not None and pres.sections[holder].slides[0] == pres.slides[at].id:
        raise invalid(f"a section already starts at slide {at}", slide=at)
    with s.edit(kind="section") as deck:
        ids = [sl.id for sl in deck.slides]
        if holder is None:
            # As PowerPoint does, the slides before the first section get one of their own.
            deck.sections = [Section(name="Default Section", slides=ids[:at])] if at else []
            deck.sections.append(Section(name=name, slides=ids[at:]))
        else:
            old = deck.sections[holder]
            cut = old.slides.index(ids[at])
            deck.sections.insert(holder + 1, Section(name=name, slides=old.slides[cut:]))
            old.slides = old.slides[:cut]
    return _sections(s.presentation)


@dataclass
class RenameSectionParams:
    """Give section ``section`` (counted from 0) a new ``name``."""

    section: int
    name: str


def rename_section(session: DocumentSession, params: RenameSectionParams) -> dict[str, Any]:
    s = lectern(session)
    index = _section(s.presentation, params.section)
    if not params.name.strip():
        raise invalid("a section needs a name")
    with s.edit(kind="section") as deck:
        deck.sections[index].name = params.name.strip()
    return _sections(s.presentation)


@dataclass
class RemoveSectionParams:
    """Remove section ``section``, or every section when omitted. The slides stay."""

    section: int | None = None


def remove_section(session: DocumentSession, params: RemoveSectionParams) -> dict[str, Any]:
    s = lectern(session)
    if params.section is not None:
        _section(s.presentation, params.section)
    with s.edit(kind="section") as deck:
        normalize_sections(deck)
        if params.section is None or len(deck.sections) == 1:
            deck.sections = []
        else:
            gone = deck.sections.pop(params.section)
            # The slides join the section before; those of the first one, the section after.
            if params.section:
                deck.sections[params.section - 1].slides += gone.slides
            else:
                deck.sections[0].slides = gone.slides + deck.sections[0].slides
    return _sections(s.presentation)


@dataclass
class SetCustomShowParams:
    """Create the custom show ``name``, or replace its ``slides`` (positions from 0, in order).

    ``new_name`` renames it.
    """

    name: str
    slides: list[int] = field(default_factory=list)
    new_name: str | None = None


def _shows(pres: Any) -> dict[str, Any]:
    return {"custom_shows": [{"name": c.name, "slides": len(c.slides)} for c in pres.custom_shows]}


def set_custom_show(session: DocumentSession, params: SetCustomShowParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    name = (params.new_name if params.new_name is not None else params.name).strip()
    if not name:
        raise invalid("a custom show needs a name")
    if not params.slides:
        raise invalid("name at least one slide")
    if name != params.name and any(c.name == name for c in pres.custom_shows):
        raise invalid(f"a custom show {name!r} already exists", name=name)
    ids = [pres.slides[slide_index(pres, i)].id for i in params.slides]
    with s.edit(kind="custom_show") as deck:
        show = next((c for c in deck.custom_shows if c.name == params.name), None)
        if show is None:
            used = {c.id for c in deck.custom_shows}
            number = next(n for n in range(len(used) + 1) if n not in used)
            show = CustomShow(name=name, id=number)
            deck.custom_shows.append(show)
        elif deck.show.custom_show == show.name:
            deck.show.custom_show = name
        show.name = name
        show.slides = ids
    return _shows(s.presentation)


@dataclass
class DeleteCustomShowParams:
    """Delete the custom show ``name``. Its slides stay in the deck."""

    name: str


def delete_custom_show(session: DocumentSession, params: DeleteCustomShowParams) -> dict[str, Any]:
    s = lectern(session)
    if all(c.name != params.name for c in s.presentation.custom_shows):
        raise invalid(f"no custom show {params.name!r}", name=params.name)
    with s.edit(kind="custom_show") as deck:
        deck.custom_shows = [c for c in deck.custom_shows if c.name != params.name]
        if deck.show.custom_show == params.name:
            deck.show.custom_show = ""
    return _shows(s.presentation)


@dataclass
class SetEffectsParams:
    """Theme effects ``effects`` for the design of slide ``slide`` (every design when omitted)."""

    effects: str
    slide: int | None = None


def set_effects(session: DocumentSession, params: SetEffectsParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    if params.effects not in THEME_EFFECTS:
        raise invalid(f"unknown effects {params.effects!r}", effects=sorted(THEME_EFFECTS))
    at = None if params.slide is None else slide_index(pres, params.slide)
    styles = THEME_EFFECTS[params.effects][1]
    with s.edit(kind="theme_effects") as deck:
        one = None if at is None else deck.get_design_for_slide(deck.slides[at])
        for design in [one] if one is not None else deck.designs.values():
            design.effects = copy.deepcopy(styles)
    return {"effects": params.effects}


@dataclass
class SetFontsParams:
    """Theme fonts for the design of slide ``slide`` (every design when omitted)."""

    major: str
    minor: str
    slide: int | None = None


def set_fonts(session: DocumentSession, params: SetFontsParams) -> dict[str, Any]:
    s = lectern(session)
    pres = s.presentation
    if not params.major.strip() or not params.minor.strip():
        raise invalid("name a heading font and a body font")
    at = None if params.slide is None else slide_index(pres, params.slide)
    with s.edit(kind="theme_fonts") as deck:
        one = None if at is None else deck.get_design_for_slide(deck.slides[at])
        for design in [one] if one is not None else deck.designs.values():
            design.fonts = {**design.fonts, "major": params.major, "minor": params.minor}
    return {"major": params.major, "minor": params.minor}


def commands() -> list[CommandSpec]:
    spec = spec_factory(SCOPE_SLIDES)
    return [
        spec(
            "lectern.section.add",
            "新增节",
            add_section,
            AddSectionParams,
            "Start a named section of slides at a slide.",
        ),
        spec(
            "lectern.section.rename",
            "重命名节",
            rename_section,
            RenameSectionParams,
            "Rename a section.",
        ),
        spec(
            "lectern.section.remove",
            "删除节",
            remove_section,
            RemoveSectionParams,
            "Remove a section, or all sections; the slides stay.",
        ),
        spec(
            "lectern.custom_show.set",
            "自定义放映",
            set_custom_show,
            SetCustomShowParams,
            "Create or change a custom show: a named selection of slides in show order.",
        ),
        spec(
            "lectern.custom_show.delete",
            "删除自定义放映",
            delete_custom_show,
            DeleteCustomShowParams,
            "Delete a custom show; the slides stay.",
        ),
        spec(
            "lectern.design.set_effects",
            "主题效果",
            set_effects,
            SetEffectsParams,
            "Choose the shadow set that shapes following the theme's effect styles get.",
            change_scope=SCOPE_THEME,
        ),
        spec(
            "lectern.design.set_fonts",
            "主题字体",
            set_fonts,
            SetFontsParams,
            "Choose the heading and body font of the design.",
            change_scope=SCOPE_THEME,
        ),
    ]
