# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Password-protected files in embedded editors (#1349, #1351)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from atboffice.embed.base import _open_with_password_retry
from atboffice.model.crypto import (
    EncryptedPackageError,
    PasswordCancelled,
    PasswordRequiredError,
)
from atboffice.vfs.crypto import (
    InvalidPasswordError,
    decrypt_package,
    encrypt_package,
    is_encrypted_package,
)
from tests.embed.conftest import FOREIGN_PART, FOREIGN_XML, part
from tests.embed.test_basic_edit import edit, text_of

KINDS = ("docx", "xlsx", "pptx")
SECRET = "Pa55 wörd"


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("A dialog was opened")

    monkeypatch.setattr(QInputDialog, "getText", refuse)
    monkeypatch.setattr(QDialog, "exec", refuse)
    for name in ("warning", "information", "question", "critical"):
        monkeypatch.setattr(QMessageBox, name, refuse)


@pytest.fixture(scope="session")
def protected_samples(samples: dict[str, Path]) -> dict[str, bytes]:
    return {
        kind: encrypt_package(path.read_bytes(), passcode=SECRET) for kind, path in samples.items()
    }


@pytest.fixture
def protected(protected_samples, tmp_path) -> Callable[[str], Path]:
    def make(kind: str) -> Path:
        path = tmp_path / f"secret.{kind}"
        path.write_bytes(protected_samples[kind])
        return path

    return make


class Person:
    """Answers the password question with ``answers``, one after the other."""

    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def __call__(self, name: str) -> str | None:
        self.asked.append(name)
        return self.answers.pop(0)


@pytest.mark.parametrize("kind", KINDS)
def test_wrong_passwords_are_asked_again_and_saving_keeps_the_password(
    kind, protected, open_embed, tmp_path
) -> None:
    path, person = protected(kind), Person("wrong", "Wrong", SECRET)
    widget = open_embed(path, password_provider=person)
    assert widget.heard["load_failed"] == [] and len(widget.heard["document_loaded"]) == 1
    assert SECRET not in str(widget.heard["document_loaded"])
    assert person.asked == [path.name] * 3

    edit(widget)
    changed = text_of(widget)
    widget.save()
    edit(widget)
    copy = widget.save(tmp_path / f"copy.{kind}")
    for saved in (path, copy):
        assert is_encrypted_package(saved)
        assert part(decrypt_package(saved, passcode=SECRET), FOREIGN_PART) == FOREIGN_XML
    assert text_of(open_embed(path, password=SECRET)) == changed


def test_right_password_at_once(protected, open_embed) -> None:
    path, person = protected("docx"), Person(SECRET)
    assert open_embed(path, password_provider=person).heard["load_failed"] == []
    assert person.asked == [path.name]
    # A known password that turned out wrong: the person is asked.
    person = Person(SECRET)
    widget = open_embed(path, password="stale", password_provider=person)
    assert widget.heard["load_failed"] == [] and person.asked == [path.name]


@pytest.mark.parametrize("kind", KINDS)
def test_giving_up_fails_cleanly(kind, protected, open_embed) -> None:
    path = protected(kind)
    cancelled = open_embed(path, password_provider=Person("wrong", None))
    nobody = open_embed(path)
    wrong = open_embed(path, password="wrong")
    for widget in (cancelled, nobody, wrong):
        assert len(widget.heard["load_failed"]) == 1 and widget.heard["load_failed"][0]
        assert widget.heard["document_loaded"] == []
        with pytest.raises(ValueError, match="No document"):
            widget.save()


def test_retry_helper(protected, samples, tmp_path) -> None:
    path = protected("docx")
    assert _open_with_password_retry(samples["docx"]).data is None
    source = _open_with_password_retry(path, password=SECRET)
    assert source.is_encrypted and source.password == SECRET
    with pytest.raises(PasswordRequiredError):
        _open_with_password_retry(path)
    with pytest.raises(InvalidPasswordError):
        _open_with_password_retry(path, password="wrong")
    person = Person(None)
    with pytest.raises(PasswordCancelled):
        _open_with_password_retry(path, password_provider=person)
    assert len(person.asked) == 1
    # A provider that is not a person must not keep the host busy for ever.
    with pytest.raises(InvalidPasswordError):
        _open_with_password_retry(path, password_provider=lambda _name: "wrong")

    damaged = tmp_path / "damaged.docx"
    data = bytearray(path.read_bytes())
    middle = len(data) // 2  # inside the encrypted package
    data[middle : middle + 600] = bytes(600)
    damaged.write_bytes(data)
    asked = Person(SECRET, SECRET)
    with pytest.raises(EncryptedPackageError):
        _open_with_password_retry(damaged, password_provider=asked)
    assert len(asked.asked) == 1


def test_password_of_a_binary_workbook_is_asked_again(tmp_path, open_embed, monkeypatch) -> None:
    """Binary ``.xls`` protection is handled by the reader, not by the package stage."""
    from atboffice.modules.spreadsheet.io import xls_reader
    from tests._legacy_fixtures import build_biff8_xls

    path = tmp_path / "old.xls"
    path.write_bytes(build_biff8_xls())
    read = xls_reader.read_xls

    def locked(source: object, *, password: str | None = None, **options: object) -> object:
        if password != SECRET:
            raise PermissionError("Workbook is encrypted")
        return read(source, **options)

    monkeypatch.setattr(xls_reader, "read_xls", locked)
    person = Person("wrong", SECRET)
    assert open_embed(path, password_provider=person).heard["load_failed"] == []
    assert len(person.asked) == 2
    assert open_embed(path, password=SECRET).heard["load_failed"] == []
    assert len(open_embed(path).heard["load_failed"]) == 1
    assert len(open_embed(path, password_provider=Person(None)).heard["load_failed"]) == 1


@pytest.mark.parametrize(
    ("kind", "plain"), [("xlsx", "plain.xmlss"), ("xlsx", "plain.csv"), ("docx", "plain.rtf")]
)
def test_a_document_saved_without_protection_stays_unprotected(
    kind, plain, protected, open_embed, tmp_path
) -> None:
    path = protected(kind)
    original = path.read_bytes()
    widget = open_embed(path, password=SECRET)
    widget.save(tmp_path / plain)
    again = widget.save(tmp_path / f"again.{kind}")
    assert not is_encrypted_package(again)
    assert open_embed(again).heard["load_failed"] == []
    assert path.read_bytes() == original


def test_protection_moves_along_between_package_formats(protected, open_embed, tmp_path) -> None:
    widget = open_embed(protected("xlsx"), password=SECRET)
    for name in ("macro.xlsm", "back.xlsx"):
        saved = widget.save(tmp_path / name)
        assert is_encrypted_package(saved)
        assert decrypt_package(saved, passcode=SECRET)


def test_a_failed_save_without_protection_keeps_the_password(
    protected, open_embed, tmp_path, monkeypatch
) -> None:
    path = protected("xlsx")
    widget = open_embed(path, password=SECRET)

    def full(_target: Path) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(widget, "_write", full)
        with pytest.raises(OSError, match="disk full"):
            widget.save(tmp_path / "plain.csv")
    widget.save()
    assert is_encrypted_package(path)
