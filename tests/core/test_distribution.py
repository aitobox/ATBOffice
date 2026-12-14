# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Mac App Store distribution detection, updater hiding, and QSettings domain."""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QMainWindow

from atboffice.core.distribution import is_mas_build
from atboffice.core.settings import (
    MAS_APPLICATION_NAME,
    MAS_ORGANIZATION_DOMAIN,
    AppSettings,
    create_qsettings,
)
from atboffice.core.updater import check_for_updates


def test_is_mas_build_false_on_non_darwin(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("APP_SANDBOX_CONTAINER_ID", "com.aitobox.atboffice")
    assert is_mas_build() is False


def test_is_mas_build_true_when_sandbox_env_set(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("APP_SANDBOX_CONTAINER_ID", "com.aitobox.atboffice")
    assert is_mas_build() is True


def test_is_mas_build_from_bundle_info_plist_and_receipt(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("APP_SANDBOX_CONTAINER_ID", raising=False)

    app_dir = tmp_path / "ATBOffice.app"
    exec_path = app_dir / "Contents" / "MacOS" / "atboffice_launcher"
    exec_path.parent.mkdir(parents=True)
    exec_path.write_bytes(b"")
    info_plist = app_dir / "Contents" / "Info.plist"

    # Regular DMG Info.plist -> False
    info_plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.aitobox.atboffice"}))
    monkeypatch.setattr(sys, "executable", str(exec_path))
    assert is_mas_build() is False

    # MAS Info.plist -> True
    info_plist.write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": "com.aitobox.atboffice",
                "ATBOfficeDistributionChannel": "mas",
            }
        )
    )
    assert is_mas_build() is True

    # Receipt file alone -> True
    info_plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.aitobox.atboffice"}))
    receipt = app_dir / "Contents" / "_MASReceipt" / "receipt"
    receipt.parent.mkdir(parents=True)
    receipt.write_bytes(b"receipt")
    assert is_mas_build() is True


def test_create_qsettings_routes_domain_in_mas_mode():
    AppSettings.reset_instance()
    try:
        with (
            patch("atboffice.core.settings.is_mas_build", return_value=True),
            patch("atboffice.core.settings.QSettings") as mock_qsettings,
        ):
            create_qsettings()
            mock_qsettings.assert_called_once_with(MAS_ORGANIZATION_DOMAIN, MAS_APPLICATION_NAME)

        with (
            patch("atboffice.core.settings.is_mas_build", return_value=False),
            patch("atboffice.core.settings.QSettings") as mock_qsettings,
        ):
            create_qsettings()
            mock_qsettings.assert_called_once_with("ATBOffice", "ATBOffice")

        with patch("atboffice.core.settings.is_mas_build", return_value=True):
            mas_settings = create_qsettings()
            assert Path(mas_settings.fileName()).name == "aitobox.com__atboffice.ini"
    finally:
        AppSettings.reset_instance()


def test_check_for_updates_noops_in_mas_mode():
    from atboffice.core.update_service import (
        UpdateEnvironmentError,
        UpdateService,
        default_update_config,
    )

    with (
        patch("atboffice.core.distribution.is_mas_build", return_value=True),
        patch("atboffice.core.update_service.is_mas_build", return_value=True),
        patch("atboffice.core.updater.UpdateCheckWorker") as mock_worker,
        patch("atboffice.core.update_service.requests.get") as mock_get,
    ):
        check_for_updates(manual=True)
        svc = UpdateService(default_update_config())
        assert svc.check_for_updates() is None
        try:
            svc.preflight_check("dmg")
            raise AssertionError("Expected UpdateEnvironmentError in MAS mode")
        except UpdateEnvironmentError:
            pass
    mock_worker.assert_not_called()
    mock_get.assert_not_called()


def test_mas_mode_hides_update_entry_points_in_ui(qapp):
    from atboffice.modules.common.assistant_scout import ScoutWidget
    from atboffice.ui.dialogs.about_dialog import AboutDialog
    from atboffice.ui.shell.mac_menu import MacMenuBar
    from atboffice.ui.shell.start_center import StartCenterWindow

    with patch("atboffice.core.distribution.is_mas_build", return_value=True):
        win = QMainWindow()
        menu_bar = MacMenuBar(win)
        assert "check_updates" not in menu_bar.action_map
        win.close()

        about = AboutDialog()
        assert about.btn_check_update.isHidden() is True
        about.close()

        start_center = StartCenterWindow()
        assert start_center.btn_update.isHidden() is True
        start_center.close()

        scout = ScoutWidget()
        added_labels: list[str] = []

        class _FakeAction:
            class _Sig:
                def connect(self, _fn):
                    pass

            triggered = _Sig()

            def setShortcut(self, _s):
                pass

        class _FakeMenu:
            def __init__(self, _parent=None):
                pass

            def addAction(self, text):
                added_labels.append(text)
                return _FakeAction()

            def addSeparator(self):
                pass

            def exec(self, _pos):
                pass

        with patch("atboffice.modules.common.assistant_scout.QMenu", _FakeMenu):
            scout.contextMenuEvent(None)
        assert len(added_labels) == 4
        assert not any("更新" in label or "Update" in label for label in added_labels)
        scout.close()
