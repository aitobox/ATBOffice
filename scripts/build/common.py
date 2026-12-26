# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Common utilities for Nuitka packaging and distribution scripts."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path


def get_project_root() -> Path:
    """Return the absolute path to the project root directory."""
    current_file = Path(__file__).resolve()
    return current_file.parent.parent.parent


def get_icon_path(filename: str) -> Path:
    """Return the path to a committed icon resource, raising if missing."""
    path = get_project_root() / "src" / "atboffice" / "resources" / "icons" / filename
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing icon asset: {path}. Run 'python scripts/build/generate_icons.py' first."
        )
    return path


def get_build_asset_path(filename: str) -> Path:
    """Return the path to a committed packaging asset, raising if missing."""
    path = get_project_root() / "scripts" / "build" / "assets" / filename
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing build asset: {path}. Run 'python scripts/build/generate_icons.py' first."
        )
    return path


def get_app_version() -> str:
    """Resolve the application version from package or environment fallback."""
    project_root = get_project_root()
    sys_path_added = False
    src_dir = project_root / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
        sys_path_added = True

    try:
        from atboffice import __version__

        return __version__
    except ImportError:
        # Fallback to reading pyproject.toml or env
        pyproject = project_root / "pyproject.toml"
        if pyproject.exists():
            for line in pyproject.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("version ="):
                    return line.split("=")[1].strip().strip("\"'")
        return os.environ.get("RELEASE_VERSION", "0.1.0")
    finally:
        if sys_path_added and str(src_dir) in sys.path:
            sys.path.remove(str(src_dir))


def get_artifact_name(platform_name: str, arch: str, ext: str, version: str | None = None) -> str:
    """Generate standardized artifact name: ATBOffice-<version>-<platform>-<arch>.<ext>."""
    ver = (version or get_app_version()).strip()
    # Release tags use a "v" prefix (v1.2.3); artifact names use the bare version.
    if len(ver) > 1 and ver[0] in "vV" and ver[1].isdigit():
        ver = ver[1:]
    ext_clean = ext.lstrip(".")
    return f"ATBOffice-{ver}-{platform_name}-{arch}.{ext_clean}"


def ensure_bundled_cjk_fonts(*, allow_fetch: bool = True) -> None:
    """Verify bundled CJK fonts exist and match SHA-256, fetching them if missing."""
    script = get_project_root() / "scripts" / "fetch_fonts.py"
    if not script.is_file():
        raise RuntimeError(f"Missing font fetch script: {script}")
    verify_res = subprocess.run([sys.executable, str(script), "--verify"], check=False)
    if verify_res.returncode == 0:
        return
    if not allow_fetch:
        raise RuntimeError(
            "Bundled CJK fonts are missing or invalid. Run 'python scripts/fetch_fonts.py' first."
        )
    fetch_res = subprocess.run([sys.executable, str(script)], check=False)
    if fetch_res.returncode != 0:
        raise RuntimeError(
            "Failed to fetch and verify bundled CJK fonts via 'scripts/fetch_fonts.py'."
        )


def ensure_clean_dir(path: Path) -> None:
    """Ensure a directory exists and is empty."""
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def get_nuitka_env() -> dict[str, str]:
    """Return environment dictionary with src/ injected into PYTHONPATH."""
    env = os.environ.copy()
    src_dir = str(get_project_root() / "src")
    existing_pythonpath = env.get("PYTHONPATH", "")
    if existing_pythonpath:
        env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_pythonpath}"
    else:
        env["PYTHONPATH"] = src_dir
    return env


def get_nuitka_entry_script() -> Path:
    """Return the isolated Nuitka entry script outside ``src/atboffice``."""
    path = get_project_root() / "scripts" / "build" / "entrypoint" / "atboffice_launcher.py"
    if not path.is_file():
        raise FileNotFoundError(f"Missing Nuitka entry script: {path}")
    return path


_QT_BASE_QM_LOCALES = ("zh_CN", "zh_TW", "ja", "ko", "fr", "de", "es", "ru")


def get_qt_translation_include_args() -> list[str]:
    """Return Nuitka ``--include-data-files`` flags for PySide6 ``qtbase_*.qm`` catalogs."""
    try:
        from PySide6.QtCore import QLibraryInfo
    except ImportError:
        return []

    trans_dir_raw = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not trans_dir_raw:
        return []
    trans_dir = Path(trans_dir_raw)
    if not trans_dir.is_dir():
        return []

    args: list[str] = []
    for loc in _QT_BASE_QM_LOCALES:
        qm_file = trans_dir / f"qtbase_{loc}.qm"
        if qm_file.is_file():
            args.append(f"--include-data-files={qm_file}=PySide6/Qt/translations/{qm_file.name}")
    return args


#: What the MCP server runs on. uvicorn and anyio choose modules by name at run
#: time, where Nuitka cannot see them, so whole packages are included. The SDK
#: speaks HTTP through httpx2 from 2.x on and through httpx before, so only one
#: of the two is there.
MCP_RUNTIME_PACKAGES = (
    "mcp",
    "mcp_types",
    "uvicorn",
    "starlette",
    "sse_starlette",
    "httpx",
    "httpx2",
    "anyio",
    "pydantic",
    "pydantic_core",
)

#: Modules ATBOffice itself looks up by name when a document is exported.
EXPORT_MODULES = (
    "atboffice.modules.writer.views.export_pages",
    "atboffice.modules.spreadsheet.views.export_pages",
    "atboffice.modules.presentation.views.export_pages",
    "atboffice.ui.printing.page_export",
)


def get_mcp_include_args() -> list[str]:
    """Nuitka flags that put the MCP server into a build.

    ``mcp`` stays an optional dependency of the package, so a build without it
    is possible, and says so; release builds install ``.[mcp]`` and prove the
    result with :func:`check_mcp_server`.
    """
    args = [f"--include-module={module}" for module in EXPORT_MODULES]
    if importlib.util.find_spec("mcp") is None:
        print(
            "Warning: the 'mcp' extra is not installed; this build has no MCP server. "
            "Install it with: python -m pip install '.[mcp]'",
            file=sys.stderr,
        )
        return args
    args += [
        f"--include-package={package}"
        for package in MCP_RUNTIME_PACKAGES
        if importlib.util.find_spec(package) is not None
    ]
    # The SDK's own command line needs packages nothing here uses.
    args += ["--nofollow-import-to=mcp.cli", "--nofollow-import-to=pydantic.mypy"]
    return args


def check_mcp_server(executable: Path) -> None:
    """Run a built application as an MCP server over pipes and ask it for its tools.

    Raises:
        RuntimeError: It does not answer as an MCP client needs.
    """
    command = [
        sys.executable,
        "-m",
        "atboffice.mcp.self_test",
        str(executable),
        "--mcp",
        "--headless",
    ]
    print(f"Checking the MCP server of {executable}", flush=True)
    result = subprocess.run(command, check=False, env=get_nuitka_env())
    if result.returncode != 0:
        raise RuntimeError(f"{executable} does not work as an MCP server")


def get_base_nuitka_args(output_dir: Path) -> list[str]:
    """Return base Nuitka flags common to all platforms."""
    main_script = get_nuitka_entry_script()

    return [
        sys.executable,
        "-m",
        "nuitka",
        "--standalone",
        "--enable-plugin=pyside6",
        "--include-package-data=atboffice",
        "--include-package-data=certifi",
        *get_qt_translation_include_args(),
        *get_mcp_include_args(),
        "--assume-yes-for-downloads",
        "--show-memory",
        "--show-progress",
        f"--output-dir={output_dir}",
        str(main_script),
    ]
