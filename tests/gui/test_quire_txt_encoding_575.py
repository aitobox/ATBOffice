"""Quire opens legacy-encoded .txt files without mojibake (issue #575)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.modules.writer.io.text_io import decode_text
from atboffice.modules.writer.models.document import Paragraph, plain_text
from atboffice.ui.shell.quire_window import QuireWindow

CHINESE = "中文测试：编码检测，第二行"


@pytest.mark.parametrize(
    ("data", "encoding"),
    [
        (CHINESE.encode("gbk"), "gb18030"),
        (CHINESE.encode("gb18030"), "gb18030"),
        ("繁體中文測試".encode("big5"), "gb18030"),  # Big5 bytes are valid GB18030 too
        (CHINESE.encode("utf-8"), "utf-8"),
        (b"\xef\xbb\xbf" + CHINESE.encode("utf-8"), "utf-8"),
        (b"\xff\xfe" + CHINESE.encode("utf-16-le"), "utf-16-le"),
        (b"\xfe\xff" + CHINESE.encode("utf-16-be"), "utf-16-be"),
        ("plain ascii text".encode("utf-16-le"), "utf-16-le"),
        ("café déjà vu".encode("cp1252"), "windows-1252"),
    ],
)
def test_decode_text_detects_encoding(data: bytes, encoding: str) -> None:
    decoded = decode_text(data)
    assert decoded.encoding == encoding
    assert not decoded.lossy
    assert "�" not in decoded.text


def test_decode_text_round_trips_gbk_text() -> None:
    assert decode_text(CHINESE.encode("gbk")).text == CHINESE


def test_undecodable_bytes_are_reported() -> None:
    decoded = decode_text(b"\xff\xfe\x00\xd8")  # UTF-16 BOM, then a lone surrogate
    assert decoded.lossy
    assert "�" in decoded.text


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)
    win.close()


def _texts(quire: QuireWindow) -> list[str]:
    blocks = quire.writer_view.canvas_view.doc.main.blocks
    return [plain_text(b) for b in blocks if isinstance(b, Paragraph)]


@pytest.mark.parametrize("encoding", ["gbk", "utf-8", "utf-16"])
def test_quire_opens_text_files_in_their_encoding(quire, tmp_path, encoding: str) -> None:
    path = tmp_path / f"note-{encoding}.txt"
    path.write_bytes("第一行\n第二行 ok".encode(encoding))
    assert quire.do_open(path)
    assert _texts(quire) == ["第一行", "第二行 ok"]


def test_quire_warns_about_undecodable_bytes(quire, tmp_path, monkeypatch) -> None:
    warnings: list[Any] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))
    path = tmp_path / "broken.txt"
    path.write_bytes(b"\xff\xfe" + "ok".encode("utf-16-le") + b"\x00\xd8")
    assert quire.do_open(path)
    assert len(warnings) == 1
    assert "broken.txt" in warnings[0][2]
    assert _texts(quire)[0].startswith("ok")
