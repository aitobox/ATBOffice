# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Real audio/video preview playback for media shapes on the editing canvas."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QImage

try:  # QtMultimedia is optional (minimal Qt builds)
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
except ImportError:  # pragma: no cover - depends on the Qt build
    QMediaPlayer = None  # type: ignore[assignment,misc]
    QAudioOutput = None  # type: ignore[assignment,misc]
    QVideoSink = None  # type: ignore[assignment,misc]


def multimedia_available() -> bool:
    return QMediaPlayer is not None


class MediaPlayback(QObject):
    """Plays a shape's embedded media; repaints ``on_change`` as the position moves."""

    def __init__(
        self,
        media_item: Any,
        on_change: Any,
        parent: QObject | None = None,
        presentation: Any = None,
    ) -> None:
        super().__init__(parent)
        self.media_item = media_item
        self._on_change = on_change
        self.presentation = presentation
        self.player: Any = None
        self.audio: Any = None
        self.video_sink: Any = None
        self.current_frame: QImage | None = None
        self.error = ""
        self._tmp: Path | None = None

    def on_change(self) -> None:
        import shiboken6

        owner = getattr(self._on_change, "__self__", None)
        if owner is not None and not shiboken6.isValid(owner):
            self.release()
            return
        self._on_change()

    def _source(self) -> QUrl | None:
        item = self.media_item
        data = getattr(item, "media_bytes", None)
        path = getattr(item, "media_path", "")
        if not data and self.presentation is not None and path:
            media_map = getattr(self.presentation, "props", {}).get("_media_map", {})
            data = media_map.get(path)
        if data:
            if self._tmp is None:
                suffix = "." + (getattr(item, "extension", "") or "bin")
                fd, name = tempfile.mkstemp(prefix="atb_media_", suffix=suffix)
                with open(fd, "wb") as fh:
                    fh.write(data)
                self._tmp = Path(name)
            return QUrl.fromLocalFile(str(self._tmp))
        if path and Path(path).exists():
            return QUrl.fromLocalFile(str(Path(path).resolve()))
        return None

    def _on_video_frame(self, frame: Any) -> None:
        if frame is not None and frame.isValid():
            img = frame.toImage()
            if not img.isNull():
                self.current_frame = img
                self.on_change()

    def _on_media_status_changed(self, status: Any) -> None:
        pb = getattr(self.media_item, "playback", None)
        end_status = getattr(getattr(QMediaPlayer, "MediaStatus", None), "EndOfMedia", None)
        if pb and getattr(pb, "loop", False) and status == end_status and self.player is not None:
            self.player.setPosition(0)
            self.player.play()

    def _ensure_player(self) -> bool:
        if self.player is not None:
            return True
        if not multimedia_available():
            self.error = "unavailable"
            return False
        source = self._source()
        if source is None:
            self.error = "no-media"
            return False
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        pb = getattr(self.media_item, "playback", None)
        if pb is not None and hasattr(self.audio, "setVolume"):
            vol = max(0.0, min(1.0, float(getattr(pb, "volume", 0.8))))
            self.audio.setVolume(vol)
        self.player.setAudioOutput(self.audio)
        if getattr(self.media_item, "is_video", False) and QVideoSink is not None:
            self.video_sink = QVideoSink(self)
            self.video_sink.videoFrameChanged.connect(self._on_video_frame)
            if hasattr(self.player, "setVideoSink"):
                self.player.setVideoSink(self.video_sink)
        self.player.positionChanged.connect(lambda _p: self.on_change())
        self.player.durationChanged.connect(lambda _d: self.on_change())
        self.player.mediaStatusChanged.connect(self._on_media_status_changed)
        self.player.errorOccurred.connect(self._on_error)
        self.player.setSource(source)
        return True

    def _on_error(self, *_args: Any) -> None:
        self.error = self.player.errorString() if self.player is not None else "error"
        self.on_change()

    def play(self) -> bool:
        if not self._ensure_player():
            return False
        self.player.play()
        return True

    def pause(self) -> None:
        if self.player is not None:
            self.player.pause()

    def stop(self) -> None:
        if self.player is not None:
            self.player.stop()

    def position(self) -> int:
        return int(self.player.position()) if self.player is not None else 0

    def duration(self) -> int:
        return int(self.player.duration()) if self.player is not None else 0

    def fraction(self) -> float:
        dur = self.duration()
        return max(0.0, min(1.0, self.position() / dur)) if dur > 0 else 0.0

    def release(self) -> None:
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        if self._tmp is not None:
            self._tmp.unlink(missing_ok=True)
            self._tmp = None


def fmt_ms(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 60:02d}:{s % 60:02d}"
