# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint R1 parity commands: sections, custom shows, effects, pictures, compare (#800)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.control.commands import CommandBus
from atboffice.modules.presentation.commands.history import snapshot_presentation
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.deck_lists import (
    CustomShow,
    Section,
    custom_show_order,
    normalize_sections,
    section_index_of,
)
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Animation, dup_slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.models.theme_effects import theme_shadow
from atboffice.modules.presentation.slideshow.animations import compile_steps
from atboffice.modules.presentation.tools.compare import apply_change, compare
from atboffice.utils.chinese_convert import to_simplified, to_traditional


class Deck:
    """A headless deck and the bus that edits it."""

    def __init__(self, slides: int = 5, pres: Presentation | None = None) -> None:
        from atboffice.control.session import get_session_manager

        self.pres = pres or Presentation.create_new()
        for _ in range(slides - 1):
            self.pres.add_slide()
        self.bus = CommandBus()
        self.session = get_session_manager().create(kind="presentation", model=self.pres)

    def run(self, command: str, /, **params):
        result = self.bus.execute(self.session.session_id, command, params, origin="agent")
        self.pres = self.session.presentation
        return result

    def ok(self, command: str, /, **params) -> dict:
        result = self.run(command, **params)
        assert result.ok, result.error
        return result.data

    def refused(self, command: str, /, **params) -> None:
        before = snapshot_presentation(self.pres)
        assert not self.run(command, **params).ok
        assert self.pres == before

    def undo(self) -> None:
        self.session.history.undo()
        self.pres = self.session.presentation


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name).decode("utf-8")


def _png(paint=None, w: int = 80, h: int = 60, fmt: str = "PNG") -> bytes:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    if paint is not None:
        painter = QPainter(img)
        paint(painter)
        painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, fmt)
    return bytes(buf.data())


# -- sections (#805) --------------------------------------------------------------------


def _sections(pres: Presentation) -> list[tuple[str, int]]:
    normalize_sections(pres)
    return [(s.name, len(s.slides)) for s in pres.sections]


def test_first_section_leaves_the_slides_before_it_in_a_default_one() -> None:
    deck = Deck()
    deck.ok("lectern.section.add", slide=2, name="Body")
    assert _sections(deck.pres) == [("Default Section", 2), ("Body", 3)]
    deck.ok("lectern.section.add", slide=4, name="End")
    assert _sections(deck.pres) == [("Default Section", 2), ("Body", 2), ("End", 1)]
    deck.refused("lectern.section.add", slide=4, name="Again")
    deck.refused("lectern.section.add", slide=1, name="  ")
    deck.undo()
    assert _sections(deck.pres) == [("Default Section", 2), ("Body", 3)]


def test_rename_and_remove_sections() -> None:
    deck = Deck()
    deck.ok("lectern.section.add", slide=0, name="A")
    deck.ok("lectern.section.add", slide=3, name="B")
    deck.ok("lectern.section.rename", section=0, name="Intro")
    deck.ok("lectern.section.remove", section=1)
    assert _sections(deck.pres) == [("Intro", 5)]
    deck.ok("lectern.section.remove")
    assert deck.pres.sections == [] and len(deck.pres.slides) == 5
    deck.refused("lectern.section.rename", section=0, name="x")


def test_sections_follow_added_moved_and_deleted_slides() -> None:
    deck = Deck()
    deck.ok("lectern.section.add", slide=0, name="A")
    deck.ok("lectern.section.add", slide=2, name="B")
    deck.ok("lectern.slide.add", index=1)
    assert _sections(deck.pres) == [("A", 3), ("B", 3)]
    deck.ok("lectern.slide.move", slide=0, to=5)
    assert _sections(deck.pres) == [("A", 2), ("B", 4)]
    deck.ok("lectern.slide.delete", slides=[0, 1])
    assert _sections(deck.pres) == [("A", 0), ("B", 4)]
    assert section_index_of(deck.pres, 0) == 1


def test_sections_and_custom_shows_round_trip_after_slide_edits() -> None:
    pres = Presentation.create_new()
    for _ in range(3):
        pres.add_slide()
    ids = [s.id for s in pres.slides]
    pres.sections = [Section("One", slides=ids[:2]), Section("Two", slides=ids[2:])]
    pres.custom_shows = [CustomShow("Short", 0, [ids[3], ids[0], ids[3]])]
    pres.show.custom_show = "Short"
    pres.show.show_media_controls = False

    again = read_pptx(write_pptx(pres))
    assert _sections(again) == [("One", 2), ("Two", 2)]
    assert custom_show_order(again, "Short") == [3, 0, 3]
    assert again.show.custom_show == "Short" and again.show.show_media_controls is False

    # A deleted slide must leave both lists, or PowerPoint repairs the file.
    del again.slides[0]
    again.add_slide()
    data = write_pptx(again)
    xml = _part(data, "ppt/presentation.xml")
    third = read_pptx(data)
    assert _sections(third) == [("One", 1), ("Two", 3)]
    assert custom_show_order(third, "Short") == [2, 2]
    assert xml.count("<p14:sectionLst") == 1 and xml.index("custShowLst") < xml.index("extLst")


def test_custom_show_commands() -> None:
    deck = Deck()
    deck.ok("lectern.custom_show.set", name="A", slides=[4, 0])
    deck.ok("lectern.custom_show.set", name="B", slides=[1])
    deck.ok("lectern.show.set_options", custom_show="A")
    deck.ok("lectern.custom_show.set", name="A", slides=[2], new_name="C")
    assert deck.pres.show.custom_show == "C" and custom_show_order(deck.pres, "C") == [2]
    assert len({c.id for c in deck.pres.custom_shows}) == 2
    deck.refused("lectern.custom_show.set", name="C", slides=[2], new_name="B")
    deck.refused("lectern.custom_show.set", name="D", slides=[])
    deck.refused("lectern.custom_show.set", name="D", slides=[9])
    deck.refused("lectern.show.set_options", custom_show="nope")
    deck.refused("lectern.show.set_options", resolution="big")
    deck.ok("lectern.custom_show.delete", name="C")
    assert deck.pres.show.custom_show == ""


# -- theme effects and fonts (#805, #812) ------------------------------------------------


def test_theme_effects_reach_every_shape_that_follows_the_theme() -> None:
    deck = Deck(1)
    deck.pres.slides[0].shapes += [Shape(id="a", effect_ref=2), Shape(id="b")]
    deck.ok("lectern.design.set_effects", effects="soft")
    design = deck.pres.get_design_for_slide(deck.pres.slides[0])
    themed, plain = (deck.pres.slides[0].find_shape(i) for i in "ab")
    assert theme_shadow(design, themed).dist == 3.0
    assert theme_shadow(design, plain) is None

    data = write_pptx(deck.pres)
    assert 'effectRef idx="2"' in _part(data, "ppt/slides/slide1.xml")
    again = read_pptx(data)
    design = again.get_design_for_slide(again.slides[0])
    shape = next(s for s in again.slides[0].shapes if s.effect_ref)
    assert theme_shadow(design, shape).dist == pytest.approx(3.0, abs=0.01)

    # Changing a loaded theme rewrites its effect styles and nothing else in it.
    design.effects = [None, None, None]
    saved = write_pptx(again)
    assert "outerShdw" not in _part(saved, "ppt/theme/theme1.xml")
    assert "fillStyleLst" in _part(saved, "ppt/theme/theme1.xml")
    deck.refused("lectern.design.set_effects", effects="sparkle")


def test_theme_fonts_are_set_and_saved() -> None:
    deck = Deck(1)
    deck.ok("lectern.design.set_fonts", major="Georgia", minor="Verdana")
    again = read_pptx(write_pptx(deck.pres))
    fonts = again.get_design_for_slide(again.slides[0]).fonts
    assert (fonts["major"], fonts["minor"]) == ("Georgia", "Verdana")


# -- animations (#812) -------------------------------------------------------------------


def _animated() -> Deck:
    deck = Deck(1)
    deck.pres.slides[0].shapes += [Shape(id="btn", name="Button"), Shape(id="box", name="Box")]
    deck.pres.slides[0].animations = [
        Animation(id="a1", sid="btn", eff="fade"),
        Animation(id="a2", sid="box", eff="zoom", dur=700, delay=40, trigger_sid="btn"),
    ]
    return deck


def test_triggered_effect_round_trips_and_stays_out_of_the_main_sequence() -> None:
    deck = _animated()
    data = write_pptx(deck.pres)
    xml = _part(data, "ppt/slides/slide1.xml")
    assert xml.count('nodeType="interactiveSeq"') == 1 and "{wait}" not in xml
    slide = read_pptx(data).slides[0]
    names = {s.id: s.name for s in slide.shapes}
    main, triggered = slide.animations
    assert main.trigger_sid is None and names[main.sid] == "Button"
    assert names[triggered.trigger_sid] == "Button" and names[triggered.sid] == "Box"
    assert (triggered.eff, triggered.dur, triggered.delay) == ("zoom", 700, 40)

    assert [i.shape_id for s in compile_steps(slide) for i in s.items] == [main.sid]
    steps = compile_steps(slide, trigger_sid=triggered.trigger_sid)
    assert [i.shape_id for s in steps for i in s.items] == [triggered.sid]


def test_trigger_must_be_a_shape_of_the_slide() -> None:
    deck = _animated()
    values = {"trigger_sid": "nobody"}
    deck.refused("lectern.animation.update", slide=0, animation_id="a1", values=values)


def test_duplicating_a_slide_keeps_its_animations() -> None:
    slide = _animated().pres.slides[0]
    copy_ = dup_slide(slide)
    ids = {s.name: s.id for s in copy_.shapes}
    first, second = copy_.animations
    assert first.sid == ids["Button"] and second.sid == ids["Box"]
    assert second.trigger_sid == ids["Button"]
    assert (second.eff, second.dur, second.delay) == ("zoom", 700, 40)


# -- shapes, text and pictures (#812) ----------------------------------------------------


def test_hidden_shape_and_effects_round_trip() -> None:
    deck = Deck(1)
    deck.pres.slides[0].shapes.append(Shape(id="a", name="A", effect_ref=1))
    deck.ok("lectern.shape.format", slide=0, shape_ids=["a"], hidden=True, name="Star")
    deck.ok("lectern.shape.format", slide=0, shape_ids=["a"], glow={"rad": 6, "color": "#4F81BD"})
    shape = next(s for s in read_pptx(write_pptx(deck.pres)).slides[0].shapes if s.name == "Star")
    assert shape.hidden and shape.glow["rad"] == pytest.approx(6)
    deck.ok("lectern.shape.format", slide=0, shape_ids=["a"], shadow={}, glow={})
    shape = deck.pres.slides[0].find_shape("a")
    assert shape.shadow is None and shape.glow is None and shape.effect_ref == 0
    deck.refused("lectern.shape.format", slide=0, shape_ids=["a"], shadow={"size": 3})


def test_only_the_lines_among_the_shapes_get_arrowheads() -> None:
    deck = Deck(1)
    box = Shape(id="a", name="box", geom="rect", w=80, h=40)
    line = Shape(id="b", name="line", type="line", geom="line", w=80, h=40)
    deck.pres.slides[0].shapes.extend([box, line])
    deck.refused("lectern.shape.format", slide=0, shape_ids=["a"], arrows="end")
    deck.ok("lectern.shape.format", slide=0, shape_ids=["a", "b"], arrows="both")
    saved = {s.name: s for s in read_pptx(write_pptx(deck.pres)).slides[0].shapes}
    assert saved["line"].line.head["type"] == saved["line"].line.tail["type"] == "triangle"
    assert not saved["box"].line.tail
    deck.ok("lectern.shape.format", slide=0, shape_ids=["b"], arrows="none")
    line = deck.pres.slides[0].find_shape("b").line
    assert line.head is None and line.tail is None


def _text_shape(text: str, sid: str = "t") -> Shape:
    runs = [TextRun(text=text)]
    return Shape(id=sid, name=sid, type="text", text=TextBody(paragraphs=[Paragraph(runs=runs)]))


def test_text_effects() -> None:
    deck = Deck(1)
    deck.pres.slides[0].shapes.append(_text_shape("Hi"))
    outline = {"w": 1.0, "color": "#FF0000"}
    deck.ok("lectern.text.set_effects", slide=0, shape_ids=["t"], fill="#00FF00", outline=outline)
    run = deck.pres.slides[0].find_shape("t").text.paragraphs[0].runs[0]
    assert run.color == "#00FF00" and run.outline == outline
    deck.ok("lectern.text.set_effects", slide=0, shape_ids=["t"], outline={}, shadow=True)
    run = deck.pres.slides[0].find_shape("t").text.paragraphs[0].runs[0]
    assert run.outline is None and run.shadow


def _picture_deck(data: bytes, **shape) -> Deck:
    pres = Presentation.create_new()
    pres.props["_media_map"] = {"ppt/media/p.png": data}
    values = {"x": 10.0, "y": 10.0, "w": 80.0, "h": 60.0, **shape}
    pic = Shape(id="p", name="Pic", type="image", media="ppt/media/p.png", **values)
    pres.slides[0].shapes.append(pic)
    return Deck(1, pres)


def _shown(deck: Deck) -> bytes:
    return deck.pres.props["_media_map"][deck.pres.slides[0].find_shape("p").media]


def test_remove_background_keeps_the_subject(qapp) -> None:
    data = _png(lambda p: p.fillRect(QRect(25, 15, 30, 30), QColor("red")))
    deck = _picture_deck(data)
    deck.ok("lectern.picture.apply_effect", slide=0, shape_ids=["p"], effect="remove_background")
    img = QImage.fromData(_shown(deck))
    assert QColor.fromRgba(img.pixel(3, 3)).alpha() == 0
    assert QColor.fromRgba(img.pixel(40, 30)).alpha() == 255
    deck.undo()
    assert _shown(deck) == data
    # Nothing but background: refused, and the picture stays.
    blank = _picture_deck(_png())
    blank.refused(
        "lectern.picture.apply_effect", slide=0, shape_ids=["p"], effect="remove_background"
    )


@pytest.mark.parametrize("effect", ["blur", "soften", "mosaic", "pencil", "photocopy"])
def test_artistic_effects_change_the_pixels_not_the_size(qapp, effect: str) -> None:
    data = _png(lambda p: p.fillRect(QRect(21, 13, 30, 30), QColor("#3060A0")))
    deck = _picture_deck(data)
    deck.ok("lectern.picture.apply_effect", slide=0, shape_ids=["p"], effect=effect)
    before, after = QImage.fromData(data), QImage.fromData(_shown(deck))
    assert after.size() == before.size()
    assert after.convertToFormat(before.format()) != before


def test_compress_reduces_to_the_size_shown(qapp) -> None:
    def noise(painter: QPainter) -> None:
        for i in range(0, 900, 3):
            painter.fillRect(QRect(i, 0, 2, 600), QColor.fromHsv(i % 360, 200, 200))

    deck = _picture_deck(_png(noise, 900, 600), crop={"l": 0.5, "t": 0.0, "r": 0.0, "b": 0.0})
    data = deck.ok("lectern.picture.compress", slide=0, shape_ids=["p"], ppi=96)
    shape = deck.pres.slides[0].find_shape("p")
    assert data["compressed"] == 1 and data["saved_bytes"] > 0 and shape.crop is None
    assert QImage.fromData(_shown(deck)).width() == round(80 / 72 * 96)
    again = deck.ok("lectern.picture.compress", slide=0, shape_ids=["p"], ppi=600)
    assert again == {"compressed": 0, "saved_bytes": 0}


def test_change_picture_keeps_the_place(qapp, tmp_path) -> None:
    new = tmp_path / "new.png"
    new.write_bytes(_png(w=100, h=100))
    deck = _picture_deck(_png())
    deck.ok("lectern.picture.change", slide=0, shape_id="p", path=str(new))
    shape = deck.pres.slides[0].find_shape("p")
    assert (shape.w, shape.h) == (60, 60)
    assert (shape.x + shape.w / 2, shape.y + shape.h / 2) == (50, 40)
    (tmp_path / "bad.png").write_text("no picture")
    for name in ("bad.png", "missing.png"):
        path = str(tmp_path / name)
        deck.refused("lectern.picture.change", slide=0, shape_id="p", path=path)


def test_caption_groups_picture_and_text(qapp) -> None:
    deck = _picture_deck(_png())
    data = deck.ok("lectern.picture.caption", slide=0, shape_ids=["p"], layout="below", text="Cat")
    group = deck.pres.slides[0].find_shape(data["groups"][0])
    assert [k.name for k in group.kids] == ["Pic", "Caption Pic"]
    assert group.kids[1].text.plain_text == "Cat"
    assert group.kids[1].y == group.kids[0].y + group.kids[0].h


# -- Chinese conversion (#812) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("hans", "hant"),
    [
        ("复制标准文件，准备发布", "複製標準文件，準備發佈"),
        ("头发干净，关系复杂", "頭髮乾淨，關係複雜"),
        ("皇后在公里之后", "皇后在公里之後"),
        ("他拿着著名的书", "他拿著著名的書"),
    ],
)
def test_chinese_conversion_both_ways(hans: str, hant: str) -> None:
    assert to_traditional(hans) == hant
    assert to_simplified(hant) == hans


def test_conversion_reads_words_across_runs_and_tables_and_notes() -> None:
    deck = Deck(1)
    shape = _text_shape("头")
    shape.text.paragraphs[0].runs.append(TextRun(text="发", bold=True))
    slide = deck.pres.slides[0]
    slide.shapes.append(shape)
    slide.notes = "备注"
    deck.ok("lectern.text.convert_chinese", to="traditional")
    runs = deck.pres.slides[0].find_shape("t").text.paragraphs[0].runs
    assert [(r.text, r.bold) for r in runs] == [("頭", False), ("髮", True)]
    assert deck.pres.slides[0].notes == "備註"
    deck.refused("lectern.text.convert_chinese", to="klingon")


# -- comments and compare (#812) ---------------------------------------------------------


def test_edit_comment() -> None:
    deck = Deck(1)
    cid = deck.ok("lectern.comment.add", slide=0, text="old")["comment_id"]
    deck.ok("lectern.comment.edit", slide=0, comment_id=cid, text="new")
    assert deck.pres.slides[0].comments[0].text == "new"
    deck.refused("lectern.comment.edit", slide=0, comment_id=cid, text=" ")


def _saved_deck() -> bytes:
    pres = Presentation.create_new()
    pres.slides[0].shapes = [_text_shape("Hello", "t"), Shape(id="old", name="Old")]
    pres.add_slide().shapes = [_text_shape("Second", "s")]
    return write_pptx(pres)


def test_compare_finds_nothing_in_an_untouched_copy() -> None:
    data = _saved_deck()
    assert compare(read_pptx(data), read_pptx(data)) == []


def test_accepting_every_change_gives_the_other_deck() -> None:
    data = _saved_deck()
    mine, theirs = read_pptx(data), read_pptx(data)
    first = theirs.slides[0]
    first.shapes[0].text.paragraphs[0].runs[0].text = "Goodbye"
    first.shapes[1:] = [Shape(id="77", name="New", x=5.0)]
    first.notes = "remember"
    theirs.add_slide().shapes = [_text_shape("Third", "z")]
    theirs = read_pptx(write_pptx(theirs))

    changes = compare(mine, theirs)
    assert sorted(c.kind for c in changes) == [
        "notes_changed",
        "shape_added",
        "shape_changed",
        "shape_removed",
        "slide_added",
    ]
    changed = next(c for c in changes if c.kind == "shape_changed")
    assert (changed.before, changed.after) == ("Hello", "Goodbye")
    assert all(apply_change(mine, c) for c in changes)
    assert compare(mine, theirs) == []
    assert [s.all_text() for s in mine.slides] == [s.all_text() for s in theirs.slides]


def test_a_change_to_something_deleted_since_is_skipped() -> None:
    data = _saved_deck()
    mine, theirs = read_pptx(data), read_pptx(data)
    theirs.slides[0].shapes[0].x += 40
    (change,) = compare(mine, theirs)
    del mine.slides[0].shapes[0]
    assert apply_change(mine, change) is False
