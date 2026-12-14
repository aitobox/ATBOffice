# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

# tests/test_release_workflow.py
import fnmatch
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")


def test_release_workflow_syntax():
    workflow_path = Path(".github/workflows/release.yml")
    assert workflow_path.exists()
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))

    # Verify triggers
    triggers = data.get("on") or data.get(True)
    tags = triggers["push"]["tags"]

    # Verify real semver tags match the glob patterns
    def matches_any(tag: str) -> bool:
        return any(fnmatch.fnmatch(tag, pattern) for pattern in tags)

    assert matches_any("0.1.0")
    assert matches_any("1.2.3")
    assert matches_any("v0.1.0")
    assert matches_any("v2.0.0")
    assert matches_any("test0.1.0")
    assert matches_any("test-rc1")

    # Verify workflow_dispatch manual trigger
    assert "workflow_dispatch" in triggers
    dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
    assert "version" in dispatch_inputs
    assert "platform" in dispatch_inputs
    assert "publish_release" in dispatch_inputs
    assert "macos_target" in dispatch_inputs
    assert "macos_build_number" in dispatch_inputs
    assert dispatch_inputs["platform"]["options"] == ["all", "macos", "linux", "windows"]
    assert dispatch_inputs["macos_target"]["options"] == ["all", "dmg", "mas-pkg"]

    # Verify jobs
    jobs = data["jobs"]
    assert "build-macos" in jobs
    assert "build-linux" in jobs
    assert "build-windows" in jobs
    assert "publish-release" in jobs
    assert jobs["publish-release"]["needs"] == ["build-macos", "build-linux", "build-windows"]

    macos_steps = jobs["build-macos"]["steps"]
    install_step = next(s for s in macos_steps if s.get("name") == "Install build dependencies")
    assert "PySide6>=6.6,<6.11" in install_step["run"]

    dmg_upload = next(s for s in macos_steps if s.get("name") == "Upload macOS DMG Artifact")
    assert dmg_upload["with"]["name"] == "macos-dmg"
    assert dmg_upload["with"]["path"] == "dist/*.dmg"

    pkg_upload = next(s for s in macos_steps if s.get("name") == "Upload macOS MAS PKG Artifact")
    assert pkg_upload["with"]["name"] == "macos-mas-pkg"
    assert pkg_upload["with"]["path"] == "dist/*.pkg"

    publish_steps = jobs["publish-release"]["steps"]
    manifest_step = next(
        s
        for s in publish_steps
        if s.get("name") == "Generate unified latest.json and checksums.txt"
    )
    manifest_script = manifest_step["run"]
    assert "scripts/ci/generate_latest_json.py" in manifest_script
    assert "darwin-aarch64" in manifest_script
    assert "linux-x86_64" in manifest_script
    assert "windows-x86_64" in manifest_script
    assert "*.pkg" not in manifest_script
    assert "release_assets/latest.json" in manifest_script

    notes_step = next(
        s
        for s in publish_steps
        if s.get("name") == "Extract Release Notes (with RUNNER_TEMP backup)"
    )
    assert "RUNNER_TEMP" in notes_step["run"]
    assert "CHANGELOG.md" in notes_step["run"]

    upload_step = next(
        s
        for s in publish_steps
        if s.get("name") == "Create or Update GitHub Release & Upload Assets"
    )
    assert "gh release upload" in upload_step["run"]
    assert "--clobber" in upload_step["run"]
    assert "release_assets/latest.json" in upload_step["run"]


def test_no_malformed_github_env_in_workflow():
    workflow_path = Path(".github/workflows/release.yml")
    content = workflow_path.read_text(encoding="utf-8")
    for line in content.splitlines():
        if ">> $GITHUB_ENV" in line:
            # Must be KEY=VALUE or KEY<<EOF
            echo_part = line.split(">>")[0].strip()
            assert "=" in echo_part or "<<" in echo_part, f"Malformed GITHUB_ENV write: {line}"
