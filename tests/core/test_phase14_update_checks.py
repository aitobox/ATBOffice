# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #561: one update check at a time, skip this version, no releases is not an error."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest
import requests
from PySide6.QtWidgets import QMessageBox

from atboffice.core import updater
from atboffice.core.settings import get_app_settings
from atboffice.core.updater import UpdateCheckWorker, VersionInfo
from atboffice.ui.dialogs.update_dialog import UpdateDialog

NEW = VersionInfo(
    version="99.0.0",
    tag_name="v99.0.0",
    name="ATBOffice 99.0.0",
    body="notes",
    html_url="https://github.com/aitobox/ATBOffice/releases/tag/v99.0.0",
    published_at="2026-12-01",
)


@pytest.fixture
def shown(monkeypatch):
    """Record update dialogs and message boxes instead of showing them."""
    seen: list[str] = []
    monkeypatch.setattr(updater, "is_mas_build", lambda: False, raising=False)
    monkeypatch.setattr("atboffice.core.distribution.is_mas_build", lambda: False)
    monkeypatch.setattr(UpdateDialog, "exec", lambda self: seen.append("dialog") or 0)
    for level in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, level, lambda *a, _l=level, **k: seen.append(_l))
    get_app_settings().set_value(updater.SKIPPED_VERSION_KEY, "")
    yield seen
    updater.stop_update_checks()
    get_app_settings().set_value(updater.SKIPPED_VERSION_KEY, "")


def _fake_run(release: threading.Event, info: VersionInfo | None = NEW):
    def run(self: UpdateCheckWorker) -> None:
        release.wait(5)
        self.check_completed.emit(info is not None, info)

    return run


def test_repeated_clicks_share_one_check_and_one_dialog(qtbot, monkeypatch, shown):
    release = threading.Event()
    monkeypatch.setattr(UpdateCheckWorker, "run", _fake_run(release))

    for _ in range(3):
        updater.check_for_updates(manual=True)
    assert len(updater._active_workers) == 1

    release.set()
    qtbot.waitUntil(lambda: not updater._active_workers, timeout=5000)
    assert shown == ["dialog"]


def test_a_new_check_starts_after_the_last_one_ends(qtbot, monkeypatch, shown):
    release = threading.Event()
    release.set()
    monkeypatch.setattr(UpdateCheckWorker, "run", _fake_run(release))
    updater.check_for_updates(manual=True)
    qtbot.waitUntil(lambda: not updater._active_workers, timeout=5000)
    updater.check_for_updates(manual=True)
    qtbot.waitUntil(lambda: not updater._active_workers, timeout=5000)
    assert shown == ["dialog", "dialog"]


def test_skip_this_version_stops_the_prompt(qtbot, monkeypatch, shown):
    dlg = UpdateDialog(info=NEW, current_version="1.0.0")
    qtbot.addWidget(dlg)
    dlg.btn_skip.click()
    assert get_app_settings().get_value(updater.SKIPPED_VERSION_KEY) == "99.0.0"

    release = threading.Event()
    release.set()
    monkeypatch.setattr(UpdateCheckWorker, "run", _fake_run(release))
    updater.check_for_updates(manual=True)
    qtbot.waitUntil(lambda: not updater._active_workers, timeout=5000)
    assert shown == ["information"]


def test_a_newer_release_than_the_skipped_one_prompts_again(qtbot, monkeypatch, shown):
    get_app_settings().set_value(updater.SKIPPED_VERSION_KEY, "98.0.0")
    release = threading.Event()
    release.set()
    monkeypatch.setattr(UpdateCheckWorker, "run", _fake_run(release))
    updater.check_for_updates(manual=True)
    qtbot.waitUntil(lambda: not updater._active_workers, timeout=5000)
    assert shown == ["dialog"]


def test_no_releases_is_up_to_date_not_a_network_error(qapp, monkeypatch):
    monkeypatch.setattr("atboffice.core.update_service.is_mas_build", lambda: False)
    worker = UpdateCheckWorker(current_version="0.4.0")
    done: list[tuple[bool, object]] = []
    failed: list[str] = []
    worker.check_completed.connect(lambda has, info: done.append((has, info)))
    worker.check_failed.connect(failed.append)
    fake_resp = MagicMock(status_code=404, reason="Not Found")
    err = requests.HTTPError("404 Not Found", response=fake_resp)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = err
    with patch("atboffice.core.update_service.requests.get", return_value=mock_resp):
        worker.run()
    assert failed == []
    assert done == [(False, None)]


def test_server_errors_are_still_reported(qapp, monkeypatch):
    monkeypatch.setattr("atboffice.core.update_service.is_mas_build", lambda: False)
    worker = UpdateCheckWorker(current_version="0.4.0")
    failed: list[str] = []
    worker.check_failed.connect(failed.append)
    fake_resp = MagicMock(status_code=500, reason="Server Error")
    err = requests.HTTPError("500 Server Error", response=fake_resp)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = err
    with patch("atboffice.core.update_service.requests.get", return_value=mock_resp):
        worker.run()
    assert len(failed) == 1
    assert "500" in failed[0]
