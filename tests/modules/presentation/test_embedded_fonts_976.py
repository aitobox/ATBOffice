# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#976: the fonts a deck brings along are used while it is open."""

from __future__ import annotations

import gc
import io
import struct
import sys
import threading
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QFontDatabase, QGuiApplication, QRawFont

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.utils import embedded_fonts, font_registry
from atboffice.utils.embedded_fonts import FontSource, decode_font, release_pending_fonts
from atboffice.utils.microtype_express import unpack_font
from atboffice.utils.sfnt import FontFormatError, read_tables, rename_font

DECK = Path(__file__).parents[2] / "docs/powerpoint/craft"
DECK /= "libreoffice__fdad6eb17039__BoldonseFontEmbedded.pptx"
PART = "ppt/fonts/font1.fntdata"
PLAIN = (font_registry.FONTS_DIR / "Carlito-Regular.ttf").read_bytes()
GUID = "{1DB8F7A4-0C2E-4B6D-9F31-0123456789AB}"


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _deck(font: bytes) -> bytes:
    parts = {**_parts(DECK.read_bytes()), PART: font}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return out.getvalue()


def _eot(font: bytes, flags: int = 0) -> bytes:
    header = bytearray(100)
    struct.pack_into("<4I", header, 0, 100 + len(font), len(font), 0x00020001, flags)
    struct.pack_into("<H", header, 34, 0x504C)
    return bytes(header) + font


def _known(family: str) -> bool:
    return family in QFontDatabase.families()


@pytest.fixture(autouse=True)
def _clean_registry(qapp):  # noqa: ANN001, ANN202
    gc.collect()
    release_pending_fonts()
    yield
    gc.collect()
    release_pending_fonts()
    assert font_registry._EMBEDDED == {}


def test_embedded_font_is_registered_with_the_deck_and_released_after_it() -> None:
    assert not _known("Boldonse")
    pres = read_pptx(DECK.read_bytes())
    assert _known("Boldonse")
    assert font_registry.slide_font_families("Boldonse")[0] == "Boldonse"
    assert font_registry.resolve_font_family("boldonse") == "Boldonse"
    again = read_pptx(DECK.read_bytes())
    assert len(font_registry._EMBEDDED) == 1
    del pres
    gc.collect()
    release_pending_fonts()
    assert _known("Boldonse")  # the other deck still uses it
    again.props["_embedded_fonts"].release()
    assert not _known("Boldonse")
    assert font_registry.resolve_font_family("Boldonse") != "Boldonse"


def test_undo_copies_share_the_embedded_fonts() -> None:
    from atboffice.modules.presentation.commands.history import snapshot_presentation

    pres = read_pptx(DECK.read_bytes())
    copy = snapshot_presentation(pres)
    del pres
    gc.collect()
    release_pending_fonts()
    assert _known("Boldonse")
    copy.props["_embedded_fonts"].release()


def test_embedded_font_draws_the_text() -> None:
    from atboffice.modules.presentation.views.slide_renderer import slide_png

    pres = read_pptx(DECK.read_bytes())
    with_font = slide_png(pres, 0)[0]
    pres.props["_embedded_fonts"].release()
    assert slide_png(pres, 0)[0] != with_font


def test_embedded_fonts_are_saved_unchanged() -> None:
    pres = read_pptx(DECK.read_bytes())
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[0].shapes.append(shape)
    before, after = _parts(DECK.read_bytes()), _parts(write_pptx(pres))
    assert after[PART] == before[PART]
    assert b"<p:embeddedFontLst>" in after["ppt/presentation.xml"]
    assert set(after) == set(before)


def test_compressed_font_is_unpacked_whole() -> None:
    font = decode_font(_parts(DECK.read_bytes())[PART])
    tables = read_tables(font)
    assert len(tables[b"post"]) == 2485 and len(tables[b"cvt "]) == 108
    assert len(tables[b"loca"]) == 4 * (428 + 1)
    raw = QRawFont(QByteArray(font), 100.0)
    assert raw.isValid() and raw.familyName() == "Boldonse"
    # A glyph fills the box its header states, so the points were read correctly.
    (index,) = raw.glyphIndexesForString("B")
    start, end = struct.unpack_from(">2I", tables[b"loca"], 4 * index)
    _count, x0, y0, x1, y1 = struct.unpack_from(">5h", tables[b"glyf"][start:end])
    box, scale = raw.pathForGlyph(index).boundingRect(), 100.0 / raw.unitsPerEm()
    assert (box.width(), box.height()) == pytest.approx(
        ((x1 - x0) * scale, (y1 - y0) * scale), abs=0.5
    )


@pytest.mark.parametrize("wrapping", ["plain", "eot", "eot-xor", "guid"])
def test_other_wrappings_of_embedded_fonts(wrapping: str) -> None:
    key = bytes.fromhex(GUID.strip("{}").replace("-", ""))[::-1]
    data = {
        "plain": PLAIN,
        "eot": _eot(PLAIN),
        "eot-xor": _eot(bytes(b ^ 0x50 for b in PLAIN), 0x10000000),
        "guid": bytes(b ^ key[i % 16] for i, b in enumerate(PLAIN[:32])) + PLAIN[32:],
    }[wrapping]
    assert decode_font(data, f"word/fonts/{GUID}.odttf") == PLAIN


def test_damaged_embedded_font_is_logged_and_the_deck_opens(caplog) -> None:  # noqa: ANN001
    good = _parts(DECK.read_bytes())[PART]
    tables = b"".join(b"%04d" % i + bytes(12) for i in range(5000))
    crowded = b"\0\1\0\0" + struct.pack(">4H", 5000, 0, 0, 0) + tables
    for bad in (b"", b"\0" * 200, crowded, good[:9000], good[:400] + b"\xff" * (len(good) - 400)):
        caplog.clear()
        pres = read_pptx(_deck(bad))
        assert len(pres.slides) == 1
        assert not _known("Boldonse")
        assert "Boldonse" in caplog.text


def test_every_damaged_byte_is_a_format_error_or_a_font() -> None:
    packed = _parts(DECK.read_bytes())[PART][270:]
    for pos in range(0, len(packed), 2503):
        damaged = packed[:pos] + bytes((packed[pos] ^ 0xFF,)) + packed[pos + 1 :]
        try:
            unpack_font(damaged)
        except FontFormatError:
            pass


def test_installed_font_is_preferred_to_an_embedded_one() -> None:
    font_registry.register_bundled_fonts()
    assert font_registry.register_embedded_font("Carlito", "Regular", PLAIN) is None


def test_font_goes_by_the_name_the_deck_uses() -> None:
    fonts = embedded_fonts.EmbeddedFonts()
    names = ["测试宋体 Heavy", "测试宋体 Light"]
    fonts.load([FontSource(name, "Regular", PLAIN, "font.fntdata") for name in names])
    registered = [font_registry.embedded_family(name) for name in names]
    assert all(family and _known(family) for family in registered)
    assert len(set(registered)) == len(names)
    # The offscreen platform on Windows reads family names with FreeType, which keeps
    # only Latin-1 ("???? Heavy"); the deck's name still finds its own face.
    if not (sys.platform == "win32" and QGuiApplication.platformName() == "offscreen"):
        assert registered == names
    fonts.release()
    assert not any(_known(family) for family in registered if family)
    assert read_tables(rename_font(PLAIN, "X", "Bold", "X-Bold"))[b"glyf"]


def test_large_fonts_are_unpacked_on_another_thread(monkeypatch, qtbot) -> None:  # noqa: ANN001
    monkeypatch.setattr(embedded_fonts, "_AT_ONCE", 0)
    threads = []
    decode = FontSource.decode

    def noted(self: FontSource) -> bytes | None:
        threads.append(threading.current_thread())
        return decode(self)

    monkeypatch.setattr(FontSource, "decode", noted)
    pres = read_pptx(DECK.read_bytes())
    fonts = pres.props["_embedded_fonts"]
    ready: list[bool] = []
    fonts.when_ready(lambda: ready.append(_known("Boldonse")))
    assert fonts.pending and not _known("Boldonse")
    qtbot.waitUntil(lambda: ready == [True], timeout=10000)
    assert not fonts.pending
    assert threads and threads[0] is not threading.main_thread()


def test_large_fonts_of_a_deck_closed_meanwhile_are_not_registered(monkeypatch, qtbot) -> None:  # noqa: ANN001
    monkeypatch.setattr(embedded_fonts, "_AT_ONCE", 0)
    fonts = read_pptx(DECK.read_bytes()).props["_embedded_fonts"]
    fonts.release()
    qtbot.waitUntil(lambda: not fonts.pending, timeout=10000)
    assert not _known("Boldonse")


def test_large_fonts_wait_until_the_deck_is_open(monkeypatch, qtbot) -> None:  # noqa: ANN001
    """#1032: unpacking competes with the window for the interpreter."""
    monkeypatch.setattr(embedded_fonts, "_AT_ONCE", 0)
    usual = sys.getswitchinterval()
    turns: list[float] = []
    decode = FontSource.decode

    def noted(self: FontSource) -> bytes | None:
        turns.append(sys.getswitchinterval())
        return decode(self)

    monkeypatch.setattr(FontSource, "decode", noted)
    fonts = read_pptx(DECK.read_bytes()).props["_embedded_fonts"]
    threads = [t for t in threading.enumerate() if t.name == "embedded-fonts"]
    assert fonts.pending and not threads and not turns
    qtbot.waitUntil(lambda: not fonts.pending, timeout=10000)
    assert _known("Boldonse")
    assert turns and turns[0] <= embedded_fonts._TURN_SECONDS * 1.01
    assert sys.getswitchinterval() == pytest.approx(usual)
    fonts.release()


def test_switch_interval_is_restored_after_overlapping_documents() -> None:
    usual = sys.getswitchinterval()
    first, second = embedded_fonts._short_turns(), embedded_fonts._short_turns()
    first.__enter__()
    second.__enter__()
    first.__exit__(None, None, None)
    assert sys.getswitchinterval() < usual
    second.__exit__(None, None, None)
    assert sys.getswitchinterval() == pytest.approx(usual)


def test_capture_waits_for_large_fonts(monkeypatch, qtbot) -> None:  # noqa: ANN001
    from types import SimpleNamespace

    from scripts.office_diff.capture import wait_for_embedded_fonts

    monkeypatch.setattr(embedded_fonts, "_AT_ONCE", 0)
    pres = read_pptx(DECK.read_bytes())
    window = SimpleNamespace(presentation_view=SimpleNamespace(presentation=pres))
    assert not wait_for_embedded_fonts(window, limit=0.0)
    assert wait_for_embedded_fonts(window, limit=10.0)
    assert _known("Boldonse")
    pres.props["_embedded_fonts"].release()
    assert wait_for_embedded_fonts(SimpleNamespace(), limit=0.0)


def test_window_redraws_when_large_fonts_are_ready(monkeypatch, qtbot) -> None:  # noqa: ANN001
    from atboffice.ui.shell.lectern_window import LecternWindow

    monkeypatch.setattr(embedded_fonts, "_AT_ONCE", 0)
    window = LecternWindow()
    qtbot.addWidget(window)
    redrawn: list[bool] = []
    view = window.presentation_view.workspace
    refresh = view.refresh_from_model
    monkeypatch.setattr(
        view, "refresh_from_model", lambda: (redrawn.append(_known("Boldonse")), refresh())
    )
    assert window.do_open(DECK)
    qtbot.waitUntil(lambda: redrawn == [True], timeout=10000)
    view.presentation.props["_embedded_fonts"].release()


def test_opening_another_deck_releases_the_fonts(qtbot) -> None:  # noqa: ANN001
    from atboffice.ui.shell.lectern_window import LecternWindow

    window = LecternWindow()
    qtbot.addWidget(window)
    assert window.open_file(DECK) and _known("Boldonse")
    window.open_file(DECK.with_name("atboffice__gradfill_flip.pptx"))
    gc.collect()
    qtbot.waitUntil(lambda: not _known("Boldonse"), timeout=5000)


def test_reading_off_the_gui_thread_registers_nothing() -> None:
    done: list[bool] = []

    def work() -> None:
        read_pptx(DECK.read_bytes())
        done.append(_known("Boldonse"))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert done == [False]


def test_capitals_of_a_tall_face_are_not_cut_off() -> None:
    from PySide6.QtGui import QImage

    from atboffice.modules.presentation.views.slide_renderer import slide_png

    def ink_rows(spacing: float) -> int:
        pres = read_pptx(DECK.read_bytes())
        text = pres.slides[0].shapes[0].text
        assert text is not None
        text.paragraphs[0].runs[0].text = "H"
        text.paragraphs[0].props["lnSpc"] = {"pct": spacing}
        image = QImage.fromData(slide_png(pres, 0, 720)[0])
        pres.props["_embedded_fonts"].release()
        rows = range(image.height())
        return sum(
            any(image.pixelColor(x, y).lightness() < 128 for x in range(0, image.width(), 2))
            for y in rows
        )

    assert ink_rows(100.0) == pytest.approx(ink_rows(250.0), abs=1)
