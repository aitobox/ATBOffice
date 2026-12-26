# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The fonts an Office document carries with it (#976).

PowerPoint wraps them as Embedded OpenType, most often compressed; Word and others scramble
the first 32 bytes with a GUID (ISO/IEC 29500-2, 17.8.1); some writers store plain fonts.
:func:`decode_font` reads all three. :class:`EmbeddedFonts` makes the fonts of a document
known to Qt for as long as the document is open.
"""

from __future__ import annotations

import logging
import re
import struct
import sys
import threading
import weakref
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from atboffice.utils.font_registry import register_embedded_font, release_embedded_font
from atboffice.utils.microtype_express import unpack_font
from atboffice.utils.sfnt import FONT_TAGS, FontFormatError

logger = logging.getLogger(__name__)

_EOT_MAGIC = 0x504C
_EOT_COMPRESSED = 0x00000004
_EOT_XOR = 0x10000000
_GUID = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}", re.IGNORECASE)
#: Compressed fonts up to this many bytes together are unpacked while the document opens;
#: more would hold up the window (about a second for each megabyte).
_AT_ONCE = 512 * 1024
#: Larger ones wait this long, so that the document is read and on the screen first.
_SETTLE_MS = 500
#: How long the unpacking thread may hold up the window at a time (Python's default is 5 ms).
_TURN_SECONDS = 0.0002


def _is_eot(data: bytes) -> bool:
    return len(data) >= 82 and struct.unpack_from("<H", data, 34)[0] == _EOT_MAGIC


def _from_eot(data: bytes) -> bytes:
    total, size, _version, flags = struct.unpack_from("<4I", data)
    # The names in between vary in length; the font is what the file ends with.
    if not 0 < size <= total - 82 or total > len(data):
        raise FontFormatError("the sizes in the Embedded OpenType header are wrong")
    font = data[total - size : total]
    if flags & _EOT_XOR:
        font = bytes(byte ^ 0x50 for byte in font)
    return unpack_font(font) if flags & _EOT_COMPRESSED else font


def _unscramble(data: bytes, guid: str) -> bytes:
    key = bytes.fromhex(guid.replace("-", ""))[::-1]
    return bytes(byte ^ key[i % 16] for i, byte in enumerate(data[:32])) + data[32:]


def decode_font(data: bytes, key: str = "") -> bytes:
    """The TrueType or OpenType font in ``data``.

    ``key`` is text that holds the GUID of a scrambled font: its ``fontKey`` or the name of
    its part. Raises :class:`FontFormatError` when ``data`` is no font.
    """
    if data[:4] in FONT_TAGS:
        return data
    font = b""
    if _is_eot(data):
        font = _from_eot(data)
    elif guid := _GUID.search(key):
        font = _unscramble(data, guid.group(0))
    if font[:4] not in FONT_TAGS:
        raise FontFormatError("not an embedded font")
    return font


@dataclass(frozen=True)
class FontSource:
    """One face a document embeds: ``family`` is what the document calls it."""

    family: str
    style: str  # "Regular", "Bold", "Italic" or "Bold Italic"
    data: bytes
    part: str

    def decode(self) -> bytes | None:
        """The font, or None (logged) when it cannot be read."""
        try:
            return decode_font(self.data, self.part)
        except FontFormatError as exc:
            logger.warning("Embedded font %s (%s) is not used: %s", self.family, self.part, exc)
        except Exception:  # a font is never worth not opening the document
            logger.exception("Embedded font %s (%s) is not used", self.family, self.part)
        return None


def _in_gui_thread() -> bool:
    app = QGuiApplication.instance()
    return app is not None and QThread.currentThread() is app.thread()


#: Registrations of documents that are gone, until the GUI thread takes them back.
_to_release: list[str] = []


def release_pending_fonts() -> None:
    """Take back the fonts of documents that are gone."""
    while _to_release:
        release_embedded_font(_to_release.pop())


def _forget(keys: list[str]) -> None:
    """Called when a document's fonts are garbage, on any thread and maybe while painting."""
    _to_release.extend(keys)
    if keys and _in_gui_thread() and not QCoreApplication.closingDown():
        QTimer.singleShot(0, release_pending_fonts)


_turns = threading.Lock()
_turns_taken = 0
_usual_turn = 0.0


@contextmanager
def _short_turns() -> Iterator[None]:
    """Let the window interrupt this thread often.

    Unpacking is plain Python. The window needs the interpreter back after nearly every call
    into Qt and would wait a full turn each time, which made a deck open many times slower
    (#1032).
    """
    global _turns_taken, _usual_turn
    with _turns:
        if _turns_taken == 0:
            _usual_turn = sys.getswitchinterval()
            sys.setswitchinterval(min(_TURN_SECONDS, _usual_turn))
        _turns_taken += 1
    try:
        yield
    finally:
        with _turns:
            _turns_taken -= 1
            if _turns_taken == 0:
                sys.setswitchinterval(_usual_turn)


class _Relay(QObject):
    """Brings fonts unpacked on a worker thread to the GUI thread."""

    unpacked = Signal(object, object)  # weak reference to EmbeddedFonts, [(source, font)]

    def __init__(self) -> None:
        super().__init__()
        self.unpacked.connect(self._deliver)

    def _deliver(self, owner: Any, fonts: list[tuple[FontSource, bytes | None]]) -> None:
        target = owner()
        if target is not None:
            target._finish(fonts)


_relay: _Relay | None = None


class EmbeddedFonts:
    """The registered fonts of one document; undo copies of the document share it.

    They are taken back when the last copy is gone, or by :meth:`release`.
    """

    def __init__(self) -> None:
        self._keys: list[str] = []
        self._released = False
        self._pending = False
        self._ready: Callable[[], None] | None = None
        self._finalizer = weakref.finalize(self, _forget, self._keys)
        self._finalizer.atexit = False

    def __deepcopy__(self, memo: dict[int, Any]) -> EmbeddedFonts:
        return self

    @property
    def pending(self) -> bool:
        """True while large fonts are still being unpacked."""
        return self._pending

    def load(self, sources: Iterable[FontSource]) -> None:
        """Register ``sources``; large ones follow later, see :meth:`when_ready`.

        Does nothing outside the GUI thread: fonts are only needed to draw.
        """
        if not _in_gui_thread():
            return
        release_pending_fonts()
        later: list[FontSource] = []
        room = _AT_ONCE
        for source in sources:
            slow = _is_eot(source.data)
            if slow and len(source.data) > room:
                later.append(source)
                continue
            room -= len(source.data) if slow else 0
            self._register(source, source.decode())
        if later:
            self._load_later(later)

    def when_ready(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` on the GUI thread once fonts that were pending can be used."""
        if self._pending:
            self._ready = callback

    def release(self) -> None:
        """Take the fonts back now."""
        self._released = True
        self._ready = None
        while self._keys:
            release_embedded_font(self._keys.pop())

    def _register(self, source: FontSource, font: bytes | None) -> None:
        key = register_embedded_font(source.family, source.style, font) if font else None
        if key is not None:
            self._keys.append(key)

    def _load_later(self, sources: list[FontSource]) -> None:
        global _relay
        if _relay is None:
            _relay = _Relay()
        self._pending = True
        relay, owner = _relay, weakref.ref(self)

        def work() -> None:
            with _short_turns():
                fonts = [(s, s.decode()) for s in sources if owner() is not None]
            try:
                relay.unpacked.emit(owner, fonts)
            except RuntimeError:
                logger.debug("The application closed before its fonts were unpacked")

        def start() -> None:
            target = owner()
            if target is None:
                return
            if target._released:
                target._pending = False
                return
            threading.Thread(target=work, name="embedded-fonts", daemon=True).start()

        QTimer.singleShot(_SETTLE_MS, relay, start)

    def _finish(self, fonts: list[tuple[FontSource, bytes | None]]) -> None:
        self._pending = False
        if self._released:
            return
        for source, font in fonts:
            self._register(source, font)
        callback, self._ready = self._ready, None
        if callback is not None:
            callback()
