#!/bin/bash
# Build ATBOffice for Linux as a Nuitka standalone bundle at build/linux/${APP_SLUG}.dist.
#
# Run inside quay.io/pypa/manylinux_2_28_x86_64 (glibc 2.28) for x86_64 release builds,
# or python:3.12-bullseye (glibc 2.31) for arm64 release builds.
#
# Env:
#   APP_NAME                  Output executable filename (default: ATBOffice)
#   APP_SLUG                  Bundle directory slug (default: atboffice -> build/linux/atboffice.dist)
#   PACKAGE_NAME              Python package name (default: atboffice)
#   ENTRY_POINT               Python entry point script (default: scripts/build/entrypoint/atboffice_launcher.py)
#   GUI_TOOLKIT               pyside6 | none (default: pyside6)
#   ICON_PATH                 Linux PNG icon path (default: src/atboffice/resources/icons/atboffice-256.png)
#   PYTHON_BIN                Python interpreter (default: python3)
#   LINUX_BUILD_DIR           Build directory (default: build/linux)
#   NUITKA_VERSION            Optional exact Nuitka version check (unset = accept installed version)
#   BUILD_WEBENGINE           1 to keep QtWebEngine, 0 to exclude (default: 0)
#   NUITKA_JOBS               Parallel C compiler jobs (optional)
#   NUITKA_LOW_MEMORY         1 to pass --low-memory (default: 0)
#   EXTRA_NUITKA_ARGS         Optional extra Nuitka flags (space-separated)
#   PRE_PACKAGE_HOOK          Optional executable hook called as: <hook> <dist_dir>
#   SKIP_BUNDLE_PORTABLE_LIBS 1 to skip copying XCB glue libraries (default: 0; skipped if GUI_TOOLKIT=none)

set -euo pipefail

PROJECT_ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$PROJECT_ROOT"

APP_NAME="${APP_NAME:-ATBOffice}"
APP_SLUG="${APP_SLUG:-atboffice}"
PACKAGE_NAME="${PACKAGE_NAME:-$APP_SLUG}"
ENTRY_POINT="${ENTRY_POINT:-scripts/build/entrypoint/atboffice_launcher.py}"
GUI_TOOLKIT="${GUI_TOOLKIT:-pyside6}"
ICON_PATH="${ICON_PATH:-src/atboffice/resources/icons/atboffice-256.png}"
PY="${PYTHON_BIN:-python3}"
BUILD_DIR="${LINUX_BUILD_DIR:-$PROJECT_ROOT/build/linux}"
DIST_DIR="$BUILD_DIR/${APP_SLUG}.dist"

if [ -n "${NUITKA_VERSION:-}" ]; then
    INSTALLED_NUITKA=$("$PY" -c "import importlib.metadata as m; print(m.version('nuitka'))" 2>/dev/null || true)
    if [ "$INSTALLED_NUITKA" != "$NUITKA_VERSION" ]; then
        echo "Error: nuitka==$NUITKA_VERSION is required (found: ${INSTALLED_NUITKA:-none})." >&2
        exit 1
    fi
fi

NUITKA_ARGS=(
    --standalone
    --lto=no
    --output-filename="$APP_NAME"
    --include-package="$PACKAGE_NAME"
    --include-package-data="$PACKAGE_NAME"
    --include-package-data=certifi
    --nofollow-import-to=objc
    --nofollow-import-to=AppKit
    --nofollow-import-to=Foundation
    --nofollow-import-to=Cocoa
    --nofollow-import-to=CoreServices
    --nofollow-import-to=pytest
    --nofollow-import-to="*.tests"
    --nofollow-import-to="*.testing"
    --nofollow-import-to=ruff
    --nofollow-import-to=pyright
    --output-dir="$BUILD_DIR"
    --assume-yes-for-downloads
    --show-memory
    --show-progress
)

# The MCP server's packages, listed once for every platform.
while IFS= read -r mcp_arg; do
    NUITKA_ARGS+=( "$mcp_arg" )
done < <("$PY" -c "from scripts.build.common import get_mcp_include_args as get; print(*get(), sep='\n')")

if [ -f "$ICON_PATH" ]; then
    NUITKA_ARGS+=( "--linux-icon=$ICON_PATH" )
fi

if [ "$GUI_TOOLKIT" = "pyside6" ]; then
    NUITKA_ARGS+=(
        --enable-plugin=pyside6
        --include-qt-plugins=sensible,platforms,platforminputcontexts,wayland-shell-integration,wayland-decoration-client,wayland-graphics-integration-client,xcbglintegrations,imageformats,iconengines,tls,multimedia,printsupport
    )
    if [ "${BUILD_WEBENGINE:-0}" = "0" ]; then
        NUITKA_ARGS+=(
            --nofollow-import-to=PySide6.QtWebEngineWidgets
            --nofollow-import-to=PySide6.QtWebEngineCore
            --nofollow-import-to=PySide6.QtQml
            --nofollow-import-to=PySide6.QtQuick
            --nofollow-import-to=PySide6.QtQuickWidgets
        )
    fi

    # Include PySide6 qtbase_*.qm catalogs matching scripts/build/common.py.
    while IFS= read -r qm_arg; do
        [ -n "$qm_arg" ] && NUITKA_ARGS+=( "$qm_arg" )
    done < <("$PY" - << 'PY_QT_QM'
from pathlib import Path
try:
    from PySide6.QtCore import QLibraryInfo
except ImportError:
    raise SystemExit(0)
trans_dir_raw = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
if not trans_dir_raw:
    raise SystemExit(0)
trans_dir = Path(trans_dir_raw)
for loc in ("zh_CN", "zh_TW", "ja", "ko", "fr", "de", "es", "ru"):
    qm_file = trans_dir / f"qtbase_{loc}.qm"
    if qm_file.is_file():
        print(f"--include-data-files={qm_file}=PySide6/Qt/translations/{qm_file.name}")
PY_QT_QM
    )
fi

if [ -f LICENSE ]; then
    NUITKA_ARGS+=( "--include-data-files=LICENSE=LICENSE" )
fi
if [ -f docs/LICENSE-COMMERCIAL.md ]; then
    NUITKA_ARGS+=( "--include-data-files=docs/LICENSE-COMMERCIAL.md=LICENSE-COMMERCIAL.md" )
fi
if [ -n "${NUITKA_JOBS:-}" ]; then
    NUITKA_ARGS+=( "--jobs=$NUITKA_JOBS" )
fi
if [ "${NUITKA_LOW_MEMORY:-0}" = "1" ]; then
    NUITKA_ARGS+=( "--low-memory" )
fi
if [ -n "${EXTRA_NUITKA_ARGS:-}" ]; then
    # shellcheck disable=SC2206
    EXTRA_ARR=($EXTRA_NUITKA_ARGS)
    NUITKA_ARGS+=( "${EXTRA_ARR[@]}" )
fi

ENTRY_STEM=$(basename "$ENTRY_POINT" .py)
mkdir -p "$BUILD_DIR"
rm -rf "$BUILD_DIR/${ENTRY_STEM}.dist" "$DIST_DIR"

# PyPA manylinux images archive libpython*.a; Nuitka standalone needs it unpacked to embed Python.
if [ -f /opt/_internal/static-libs-for-embedding-only.tar.xz ]; then
    PY_STATIC_LIB=$("$PY" -c "import os, sysconfig; print(os.path.join(sysconfig.get_config_var('LIBPL') or '', sysconfig.get_config_var('LIBRARY') or ''))")
    if [ -n "$PY_STATIC_LIB" ] && [ ! -f "$PY_STATIC_LIB" ]; then
        echo "Extracting manylinux static libpython archive for Nuitka embedding..."
        (cd /opt/_internal && tar xf static-libs-for-embedding-only.tar.xz)
    fi
fi

echo "Ensuring bundled CJK fonts are present and verified..."
if ! "$PY" scripts/fetch_fonts.py --verify; then
    if [ "${SKIP_FETCH_FONTS:-0}" = "1" ]; then
        echo "Error: Bundled CJK fonts missing or invalid and SKIP_FETCH_FONTS=1." >&2
        exit 1
    fi
    "$PY" scripts/fetch_fonts.py
    "$PY" scripts/fetch_fonts.py --verify
fi

echo "Building ${APP_NAME} with Nuitka..."
PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}src" "$PY" -m nuitka "${NUITKA_ARGS[@]}" "$ENTRY_POINT"

mv "$BUILD_DIR/${ENTRY_STEM}.dist" "$DIST_DIR"
if [ ! -x "$DIST_DIR/$APP_NAME" ]; then
    echo "Error: Nuitka did not produce $DIST_DIR/$APP_NAME." >&2
    exit 1
fi

# Prune embedded KMS/DRM framebuffer plugins (eglfs); desktop Linux uses Wayland/X11/offscreen
# and Nuitka omits libQt6EglFsKmsGbmSupport.so.6 for libqeglfs-kms-integration.so.
rm -rf "$DIST_DIR/PySide6/qt-plugins/egldeviceintegrations"

# Optional hook to copy helper binaries, compile .mo catalogs, or prune bundle files.
if [ -n "${PRE_PACKAGE_HOOK:-}" ]; then
    if [ ! -x "$PRE_PACKAGE_HOOK" ]; then
        echo "Error: PRE_PACKAGE_HOOK '$PRE_PACKAGE_HOOK' is missing or not executable." >&2
        exit 1
    fi
    echo "Running PRE_PACKAGE_HOOK: $PRE_PACKAGE_HOOK"
    "$PRE_PACKAGE_HOOK" "$DIST_DIR"
fi

# Portable GUI tarballs must start on distributions without libxcb-cursor0 and friends.
if [ "$GUI_TOOLKIT" = "pyside6" ] && [ "${SKIP_BUNDLE_PORTABLE_LIBS:-0}" != "1" ]; then
    bash "$PROJECT_ROOT/scripts/linux/bundle_portable_libs.sh" "$DIST_DIR"
fi

echo "Build completed: $DIST_DIR"
