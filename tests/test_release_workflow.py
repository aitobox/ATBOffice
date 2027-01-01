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
    assert "build_linux_arm64" in dispatch_inputs
    assert "windows_target" in dispatch_inputs
    assert dispatch_inputs["platform"]["options"] == ["all", "macos", "linux", "windows"]
    assert dispatch_inputs["macos_target"]["options"] == ["all", "dmg", "mas-pkg"]
    assert dispatch_inputs["windows_target"]["options"] == ["all", "zip", "exe"]

    # Verify jobs
    jobs = data["jobs"]
    assert "build-macos" in jobs
    assert "build-linux" in jobs
    assert "build-windows" in jobs
    assert "publish-release" in jobs
    assert "publish-linux-channels" in jobs
    assert jobs["publish-release"]["needs"] == ["build-macos", "build-linux", "build-windows"]
    assert "!contains(needs.*.result, 'cancelled')" in jobs["publish-release"]["if"]
    assert jobs["build-linux"]["uses"] == "./.github/workflows/release-linux.yml"
    assert jobs["build-linux"]["permissions"] == {"contents": "write"}
    assert jobs["build-linux"]["secrets"] == "inherit"

    channels_job = jobs["publish-linux-channels"]
    assert channels_job["uses"] == "./.github/workflows/publish-linux-channels.yml"
    assert channels_job["needs"] == ["build-linux", "publish-release"]
    assert "!startsWith(github.ref_name, 'test')" in channels_job["if"]
    assert channels_job["permissions"] == {
        "contents": "write",
        "pages": "write",
        "id-token": "write",
    }

    macos_steps = jobs["build-macos"]["steps"]
    install_step = next(s for s in macos_steps if s.get("name") == "Install build dependencies")
    assert "PySide6>=6.6,<6.11" in install_step["run"]

    dmg_upload = next(s for s in macos_steps if s.get("name") == "Upload macOS DMG Artifact")
    assert dmg_upload["with"]["name"] == "macos-dmg"
    assert dmg_upload["with"]["path"] == "dist/*.dmg"

    pkg_upload = next(s for s in macos_steps if s.get("name") == "Upload macOS MAS PKG Artifact")
    assert pkg_upload["with"]["name"] == "macos-mas-pkg"
    assert pkg_upload["with"]["path"] == "dist/*.pkg"

    windows_steps = jobs["build-windows"]["steps"]
    win_zip_upload = next(
        s for s in windows_steps if s.get("name") == "Upload Windows ZIP Artifact"
    )
    assert win_zip_upload["with"]["name"] == "windows-zip"
    assert win_zip_upload["with"]["path"] == "dist/*.zip"

    win_exe_upload = next(
        s for s in windows_steps if s.get("name") == "Upload Windows Setup EXE Artifact"
    )
    assert win_exe_upload["with"]["name"] == "windows-exe"
    assert win_exe_upload["with"]["path"] == "dist/*.exe"

    for step in windows_steps:
        if_expr = str(step.get("if", ""))
        assert "WINDOWS_CERT_PFX_BASE64" not in if_expr
        assert "WINDOWS_CERT_PASSWORD" not in if_expr

    publish_steps = jobs["publish-release"]["steps"]
    download_steps = [
        s for s in publish_steps if str(s.get("uses", "")).startswith("actions/download-artifact@")
    ]
    assert {s["with"]["name"] for s in download_steps} == {
        "macos-dmg",
        "macos-mas-pkg",
        "linux-packages",
        "windows-zip",
        "windows-exe",
    }
    assert all(not s["with"].get("merge-multiple") for s in download_steps)

    manifest_step = next(
        s
        for s in publish_steps
        if s.get("name") == "Generate unified latest.json and checksums.txt"
    )
    manifest_script = manifest_step["run"]
    assert "scripts/ci/generate_latest_json.py" in manifest_script
    assert "darwin-aarch64" in manifest_script
    assert "linux-x86_64" in manifest_script
    assert "linux-x86_64-tarball" in manifest_script
    assert "linux-x86_64-deb" in manifest_script
    assert "linux-x86_64-rpm" in manifest_script
    assert "linux-aarch64-tarball" in manifest_script
    assert "linux-aarch64-deb" in manifest_script
    assert "linux-aarch64-rpm" in manifest_script
    assert "windows-x86_64" in manifest_script
    assert "windows-x86_64-installer" in manifest_script
    assert '"${INPUT_WINDOWS_TARGET}" == "exe"' in manifest_script
    assert "--write-sidecars" in manifest_script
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
    for pattern in ("*.tar.gz", "*.deb", "*.rpm", "*.exe", "PKGBUILD", ".SRCINFO", "InRelease"):
        assert pattern in upload_step["run"]
    assert '[[ -f "$f" ]]' in upload_step["run"]


def test_linux_release_and_channel_workflows_syntax():
    linux_wf_path = Path(".github/workflows/release-linux.yml")
    channels_wf_path = Path(".github/workflows/publish-linux-channels.yml")
    assert linux_wf_path.exists()
    assert channels_wf_path.exists()

    linux_wf = yaml.safe_load(linux_wf_path.read_text(encoding="utf-8"))
    assert linux_wf["env"]["APP_NAME"] == "ATBOffice"
    assert linux_wf["env"]["APP_SLUG"] == "atboffice"
    assert linux_wf["env"]["ENTRY_POINT"] == "scripts/build/entrypoint/atboffice_launcher.py"

    jobs = linux_wf["jobs"]
    assert "build-packages" in jobs
    assert "build-packages-arm64" in jobs
    assert "smoke-test" in jobs
    assert "smoke-test-tarball-x86_64" in jobs
    assert "smoke-test-tarball-arm64" in jobs
    assert "smoke-test-arm64" in jobs
    assert "publish-linux-release" in jobs

    for zypper_job in ("smoke-test", "smoke-test-arm64"):
        prereq_step = next(
            s
            for s in jobs[zypper_job]["steps"]
            if s.get("name") == "Install checkout prerequisites"
        )
        assert "timeout 180" in prereq_step["run"]

    for build_job in ("build-packages", "build-packages-arm64"):
        step_runs = "\n".join(str(s.get("run", "")) for s in jobs[build_job]["steps"])
        assert "scripts/fetch_fonts.py" in step_runs

    upload_x86 = next(
        s
        for s in jobs["build-packages"]["steps"]
        if s.get("name") == "Upload x86_64 Linux packages"
    )
    assert upload_x86["with"].get("include-hidden-files") is True

    publish_linux_steps = jobs["publish-linux-release"]["steps"]
    upload_merged = next(
        s for s in publish_linux_steps if s.get("name") == "Upload merged Linux packages"
    )
    assert upload_merged["with"]["path"] == "release_assets/"
    assert upload_merged["with"].get("include-hidden-files") is True

    upload_pages = next(
        s
        for s in publish_linux_steps
        if s.get("name") == "Upload Linux RPM repository for GitHub Pages"
    )
    assert upload_pages["with"].get("include-hidden-files") is True

    x86_images = {item["image"] for item in jobs["smoke-test"]["strategy"]["matrix"]["include"]}
    assert {"debian:12", "ubuntu:22.04", "fedora:latest", "opensuse/leap:15.6"} <= x86_images
    tarball_x86_images = set(jobs["smoke-test-tarball-x86_64"]["strategy"]["matrix"]["image"])
    assert {"almalinux:8", "ubuntu:20.04", "ubuntu:24.04", "fedora:latest"} <= tarball_x86_images

    # Verify secret check is never inside step-level `if: env.SECRET != ''`
    channels_wf = yaml.safe_load(channels_wf_path.read_text(encoding="utf-8"))
    assert channels_wf["env"]["AUR_PACKAGE_NAME"] == "atboffice-bin"
    assert "deploy-linux-repos" in channels_wf["jobs"]
    assert "publish-aur" in channels_wf["jobs"]
    for job in channels_wf["jobs"].values():
        for step in job["steps"]:
            if_expr = str(step.get("if", ""))
            assert "LINUX_REPO_GPG_PRIVATE_KEY" not in if_expr
            assert "AUR_SSH_PRIVATE_KEY" not in if_expr

    deploy_steps = channels_wf["jobs"]["deploy-linux-repos"]["steps"]
    assert any("github-pages-${{ github.run_attempt }}" in str(s) for s in deploy_steps)
    assert any(
        str(s.get("uses", "")).startswith("actions/deploy-pages@")
        and s.get("continue-on-error") is True
        for s in deploy_steps
    )


def test_reusable_workflow_caller_permissions():
    """Caller jobs in release.yml must grant all permissions requested by nested jobs."""
    rank = {"none": 0, "read": 1, "write": 2}
    caller_data = yaml.safe_load(Path(".github/workflows/release.yml").read_text(encoding="utf-8"))
    top_perms = caller_data.get("permissions") or {}

    for job_id, job in caller_data["jobs"].items():
        uses = job.get("uses")
        if not uses or not str(uses).startswith("./"):
            continue
        callee_path = Path(str(uses).removeprefix("./"))
        assert callee_path.is_file(), f"Missing reusable workflow {callee_path} for job {job_id}"
        callee_data = yaml.safe_load(callee_path.read_text(encoding="utf-8"))
        caller_perms = job.get("permissions") or top_perms
        callee_top_perms = callee_data.get("permissions") or {}

        for nested_id, nested_job in callee_data["jobs"].items():
            nested_perms = nested_job.get("permissions") or callee_top_perms
            for scope, level in nested_perms.items():
                granted = caller_perms.get(scope, "none")
                assert rank[granted] >= rank[level], (
                    f"Job '{job_id}' grants '{scope}: {granted}', "
                    f"but nested job '{callee_path}:{nested_id}' requests '{scope}: {level}'"
                )


def test_no_malformed_github_env_in_workflow():
    for path_str in (
        ".github/workflows/release.yml",
        ".github/workflows/release-linux.yml",
        ".github/workflows/publish-linux-channels.yml",
    ):
        content = Path(path_str).read_text(encoding="utf-8")
        for line in content.splitlines():
            if ">> $GITHUB_ENV" in line:
                # Must be KEY=VALUE or KEY<<EOF
                echo_part = line.split(">>")[0].strip()
                assert "=" in echo_part or "<<" in echo_part, (
                    f"Malformed GITHUB_ENV write in {path_str}: {line}"
                )


def _run_steps(workflow: str, job: str) -> str:
    """Every ``run`` script of a job, joined."""
    data = yaml.safe_load(Path(f".github/workflows/{workflow}").read_text(encoding="utf-8"))
    return "\n".join(step.get("run", "") for step in data["jobs"][job]["steps"])


@pytest.mark.parametrize(
    ("workflow", "job"),
    [
        ("release.yml", "build-macos"),
        ("release.yml", "build-windows"),
        ("release-linux.yml", "build-packages"),
        ("release-linux.yml", "build-packages-arm64"),
    ],
)
def test_every_release_build_installs_the_mcp_extra(workflow: str, job: str) -> None:
    installs = [line for line in _run_steps(workflow, job).splitlines() if "pip install" in line]
    ours = [line for line in installs if line.rstrip().endswith((" .", " -e .")) or "[mcp]" in line]
    assert ours and all("[mcp]" in line for line in ours)


def test_desktop_releases_are_tried_as_an_mcp_server() -> None:
    """Linux packages are tried by the package smoke tests."""
    assert "--check-mcp" in _run_steps("release.yml", "build-windows")
    macos = _run_steps("release.yml", "build-macos")
    assert "atboffice.mcp.self_test" in macos and "--mcp --headless" in macos
