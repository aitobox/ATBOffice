# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Show > Record: narration for each slide, recorded while the show runs (#807).

:class:`NarrationRecorder` writes one sound file per slide shown. When the show ends
:func:`add_narration` puts each file on its slide as a sound that starts by itself.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, QUrl

from atboffice.modules.presentation.models.media_item import MediaItem, PlaybackSettings
from atboffice.modules.presentation.models.shape import Line, Shape
from atboffice.modules.presentation.tools.pictures import unique_shape_id

logger = logging.getLogger(__name__)

NARRATION_NAME = "Narration"
_ICON_SIZE = 32.0
#: How long to wait for the last sound files to be finished, in ms.
_FLUSH_TIMEOUT_MS = 4000


def microphone_available() -> bool:
    """True when this machine can record sound."""
    try:
        from PySide6.QtMultimedia import QMediaDevices
    except ImportError:
        logger.debug("QtMultimedia is not installed; narration is off")
        return False
    return not QMediaDevices.defaultAudioInput().isNull()


class NarrationRecorder(QObject):
    """Records the microphone while a show runs, one file per visit to a slide."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._dir = tempfile.TemporaryDirectory(prefix="atboffice-narration-")
        self._takes: list[tuple[int, Path, Any, Any]] = []  # slide, file, recorder, session
        self.error: str = ""

    def start(self, slide_index: int) -> None:
        """Finish the current take and start one for ``slide_index``."""
        from PySide6.QtMultimedia import (
            QAudioInput,
            QMediaCaptureSession,
            QMediaFormat,
            QMediaRecorder,
        )

        self.stop()
        path = Path(self._dir.name) / f"take_{len(self._takes)}.m4a"
        session = QMediaCaptureSession(self)
        session.setAudioInput(QAudioInput(session))
        recorder = QMediaRecorder(self)
        session.setRecorder(recorder)
        fmt = QMediaFormat(QMediaFormat.FileFormat.Mpeg4Audio)
        fmt.setAudioCodec(QMediaFormat.AudioCodec.AAC)
        recorder.setMediaFormat(fmt)
        recorder.setOutputLocation(QUrl.fromLocalFile(str(path)))
        recorder.errorOccurred.connect(self._on_error)
        recorder.record()
        self._takes.append((slide_index, path, recorder, session))

    def _on_error(self, _code: Any, message: str) -> None:
        logger.warning("Narration could not be recorded: %s", message)
        self.error = message

    def stop(self) -> None:
        if self._takes:
            self._takes[-1][2].stop()

    def finish(self, done: Callable[[dict[int, bytes]], None]) -> None:
        """Stop, wait for the files, then call ``done`` with ``{slide: sound}``.

        A slide shown twice keeps its last take, as in PowerPoint.
        """
        self.stop()
        waited = [0]

        def check() -> None:
            busy = any(
                r.recorderState() != r.RecorderState.StoppedState for _i, _p, r, _s in self._takes
            )
            if busy and waited[0] < _FLUSH_TIMEOUT_MS:
                waited[0] += 50
                QTimer.singleShot(50, self, check)
                return
            sounds = {
                index: path.read_bytes()
                for index, path, _r, _s in self._takes
                if path.exists() and path.stat().st_size
            }
            self._takes.clear()
            self._dir.cleanup()
            done(sounds)

        check()


def is_narration(shape: Shape) -> bool:
    item = shape.media_item
    return shape.name.startswith(NARRATION_NAME) and item is not None and item.is_audio


def add_narration(pres: Any, slide_index: int, data: bytes, ext: str = "m4a") -> Shape:
    """Put ``data`` on the slide as its narration, replacing an earlier one."""
    import uuid

    slide = pres.slides[slide_index]
    slide.shapes = [s for s in slide.shapes if not is_narration(s)]
    key = f"ppt/media/media_{uuid.uuid4().hex[:8]}.{ext}"
    pres.props.setdefault("_media_map", {})[key] = data
    shape = Shape(
        id=unique_shape_id(slide, "nar"),
        type="image",
        name=f"{NARRATION_NAME} {slide_index + 1}",
        x=round(float(pres.w) - _ICON_SIZE - 12.0, 2),
        y=round(float(pres.h) - _ICON_SIZE - 12.0, 2),
        w=_ICON_SIZE,
        h=_ICON_SIZE,
        line=Line.none(),
        media=key,
        media_item=MediaItem(
            media_type="audio",
            media_path=key,
            media_bytes=data,
            original_element="audioFile",
            playback=PlaybackSettings(auto_play=True, hide_while_not_playing=True),
        ),
    )
    slide.add_shape(shape)
    return shape


def clear_narration(pres: Any, slide_indexes: list[int]) -> int:
    """Remove the narration of the slides; returns how many sounds went."""
    gone = 0
    for index in slide_indexes:
        slide = pres.slides[index]
        kept = [s for s in slide.shapes if not is_narration(s)]
        gone += len(slide.shapes) - len(kept)
        slide.shapes = kept
    return gone


__all__ = [
    "NarrationRecorder",
    "add_narration",
    "clear_narration",
    "is_narration",
    "microphone_available",
]
