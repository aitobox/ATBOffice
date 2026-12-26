#!/bin/bash
# Package build/linux/${APP_SLUG}.dist into unified Linux release formats in build/linux/out:
#
#   ${APP_NAME}-<ver>-linux-<arch>.tar.gz     install_source = tarball   (x86_64 and arm64)
#   ${APP_NAME}-<ver>-linux-x86_64.AppImage   install_source = appimage  (appimagetool, x86_64)
#   ${APP_NAME}-<ver>-linux-<arch>.deb        install_source = deb       (nfpm, x86_64 and arm64)
#   ${APP_NAME}-<ver>-linux-<arch>.rpm        install_source = rpm       (nfpm, x86_64 and arm64)
#   PKGBUILD & .SRCINFO                       AUR recipe for the x86_64 tarball
#
# Env:
#   APP_NAME          Display name / artifact prefix (default: ATBOffice)
#   APP_SLUG          Lowercase slug (default: atboffice)
#   APP_VERSION       Version override (falls back to project.version in pyproject.toml
#                     when unset or non-numeric such as test* tags)
#   RELEASE_TAG       GitHub Release tag preserved verbatim for AUR PKGBUILD source URLs
#   PYTHON_BIN        Python interpreter (default: python3)
#   LINUX_BUILD_DIR   Build directory (default: build/linux)
#   ICON_SVG          Path to SVG icon (default: src/atboffice/resources/icons/app_icon.svg)
#   ICON_PNG          Path to 256x256 PNG icon (default: src/atboffice/resources/icons/atboffice-256.png)
#   NFPM              nfpm binary (default: nfpm)
#   APPIMAGETOOL      appimagetool binary (default: appimagetool)
#   TARGET_ARCH       x86_64 | arm64 (default: host uname -m)
#   PACKAGE_FORMATS   all | tarball (default: all)

set -euo pipefail

PROJECT_ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$PROJECT_ROOT"

APP_NAME="${APP_NAME:-ATBOffice}"
APP_SLUG="${APP_SLUG:-atboffice}"
PY="${PYTHON_BIN:-python3}"
NFPM="${NFPM:-nfpm}"
APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
BUILD_DIR="${LINUX_BUILD_DIR:-$PROJECT_ROOT/build/linux}"
DIST_DIR="$BUILD_DIR/${APP_SLUG}.dist"
STAGE_DIR="$BUILD_DIR/stage"
OUT_DIR="$BUILD_DIR/out"
PACKAGING="$PROJECT_ROOT/packaging/linux"
ICON_SVG="${ICON_SVG:-$PROJECT_ROOT/src/atboffice/resources/icons/app_icon.svg}"
ICON_PNG="${ICON_PNG:-$PROJECT_ROOT/src/atboffice/resources/icons/atboffice-256.png}"

RAW_ARCH="${TARGET_ARCH:-$(uname -m)}"
case "$RAW_ARCH" in
    x86_64|amd64) TARGET_ARCH=x86_64 ;;
    aarch64|arm64) TARGET_ARCH=arm64 ;;
    *)
        echo "Error: TARGET_ARCH must be x86_64 or arm64, got '$RAW_ARCH'." >&2
        exit 1
        ;;
esac
case "$TARGET_ARCH" in
    x86_64)
        GLIBC_MIN="2.28"
        GLIBCXX_MIN="3.4.25"
        DISTROS="Ubuntu 20.04+, Debian 10+, Fedora 36+, RHEL/AlmaLinux/Rocky 8+, openSUSE Leap 15+"
        NFPM_ARCH="amd64"
        ;;
    arm64)
        GLIBC_MIN="2.31"
        GLIBCXX_MIN="3.4.28"
        DISTROS="Ubuntu 20.04+, Debian 11+, Raspberry Pi OS Bullseye+, Fedora 36+, RHEL/AlmaLinux/Rocky 9+"
        NFPM_ARCH="arm64"
        ;;
esac
export NFPM_ARCH
PACKAGE_FORMATS="${PACKAGE_FORMATS:-all}"
case "$PACKAGE_FORMATS" in
    all|tarball) ;;
    *)
        echo "Error: PACKAGE_FORMATS must be all or tarball, got '$PACKAGE_FORMATS'." >&2
        exit 1
        ;;
esac

resolve_pyproject_version() {
    "$PY" -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])'
}

RAW_VER="${APP_VERSION:-}"
if [ -z "$RAW_VER" ] && [ -n "${RELEASE_TAG:-}" ]; then
    RAW_VER="${RELEASE_TAG}"
fi
RAW_VER="${RAW_VER#v}"
RAW_VER="${RAW_VER#V}"
if [ -z "$RAW_VER" ] || ! [[ "$RAW_VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+([._][0-9A-Za-z]+)*$ ]]; then
    APP_VERSION=$(resolve_pyproject_version)
    APP_VERSION="${APP_VERSION#v}"
    APP_VERSION="${APP_VERSION#V}"
    if [ -n "$RAW_VER" ]; then
        echo "Note: '${RAW_VER}' is not a numeric package version; falling back to pyproject.toml version '${APP_VERSION}'."
    fi
else
    APP_VERSION="$RAW_VER"
fi
if ! [[ "$APP_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([._][0-9A-Za-z]+)*$ ]]; then
    echo "Error: APP_VERSION must look like 1.2.3 (optional prerelease suffix), got '$APP_VERSION'." >&2
    exit 1
fi
export APP_VERSION

if [ ! -x "$DIST_DIR/$APP_NAME" ]; then
    echo "Error: $DIST_DIR/$APP_NAME is missing. Build the bundle first." >&2
    exit 1
fi

rm -rf "$STAGE_DIR" "$OUT_DIR"
mkdir -p "$STAGE_DIR" "$OUT_DIR"

stage_bundle() {
    local dest="$1" source="$2"
    mkdir -p "$dest"
    cp -a "$DIST_DIR/." "$dest/"
    chmod -R a+rX "$dest"
    [ -f "$PROJECT_ROOT/LICENSE" ] && install -m 0644 "$PROJECT_ROOT/LICENSE" "$dest/LICENSE"
    [ -f "$PROJECT_ROOT/docs/LICENSE-COMMERCIAL.md" ] && install -m 0644 "$PROJECT_ROOT/docs/LICENSE-COMMERCIAL.md" "$dest/LICENSE-COMMERCIAL.md"
    printf '%s\n' "$source" > "$dest/install_source"
}

# 1. Portable tarball.
TAR_TOP="${APP_NAME}-${APP_VERSION}-linux-${TARGET_ARCH}"
TARBALL="$OUT_DIR/${TAR_TOP}.tar.gz"
echo "Packaging $TARBALL"
stage_bundle "$STAGE_DIR/$TAR_TOP" tarball
install -d -m 0755 "$STAGE_DIR/$TAR_TOP/bin"
install -m 0755 "$PACKAGING/bin-${APP_SLUG}" "$STAGE_DIR/$TAR_TOP/bin/${APP_SLUG}"
sed -e "s/@APP_NAME@/${APP_NAME}/g" \
    -e "s/@APP_SLUG@/${APP_SLUG}/g" \
    -e "s/@VERSION@/${APP_VERSION}/g" \
    -e "s/@ARCH@/${TARGET_ARCH}/g" \
    -e "s/@GLIBC_MIN@/${GLIBC_MIN}/g" \
    -e "s/@GLIBCXX_MIN@/${GLIBCXX_MIN}/g" \
    -e "s#@DISTROS@#${DISTROS}#g" \
    "$PACKAGING/TARBALL_README.txt.in" > "$STAGE_DIR/$TAR_TOP/README.txt"
chmod 0644 "$STAGE_DIR/$TAR_TOP/README.txt"
[ -f "$PACKAGING/${APP_SLUG}.desktop" ] && install -m 0644 "$PACKAGING/${APP_SLUG}.desktop" "$STAGE_DIR/$TAR_TOP/${APP_SLUG}.desktop"
[ -f "$ICON_SVG" ] && install -m 0644 "$ICON_SVG" "$STAGE_DIR/$TAR_TOP/${APP_SLUG}.svg"
[ -f "$ICON_PNG" ] && install -m 0644 "$ICON_PNG" "$STAGE_DIR/$TAR_TOP/${APP_SLUG}.png"
tar -C "$STAGE_DIR" --owner=0 --group=0 --numeric-owner -czf "$TARBALL" "$TAR_TOP"

if [ "$PACKAGE_FORMATS" = "tarball" ]; then
    test -s "$TARBALL"
    echo "Linux tarball for $TARGET_ARCH is in $OUT_DIR:"
    ls -l "$OUT_DIR"
    exit 0
fi

EXPECTED_ARTIFACTS=("$TARBALL")

# 2. AppImage (x86_64 only).
if [ "$TARGET_ARCH" = "x86_64" ]; then
    APPIMAGE="$OUT_DIR/${APP_NAME}-${APP_VERSION}-linux-x86_64.AppImage"
    APPDIR="$STAGE_DIR/${APP_NAME}.AppDir"
    echo "Packaging $APPIMAGE"
    stage_bundle "$APPDIR" appimage
    install -m 0755 "$PACKAGING/AppRun" "$APPDIR/AppRun"
    [ -f "$PACKAGING/${APP_SLUG}.desktop" ] && install -m 0644 "$PACKAGING/${APP_SLUG}.desktop" "$APPDIR/${APP_SLUG}.desktop"
    if [ -f "$ICON_PNG" ]; then
        install -m 0644 "$ICON_PNG" "$APPDIR/${APP_SLUG}.png"
        ln -sf "${APP_SLUG}.png" "$APPDIR/.DirIcon"
    fi
    ARCH=x86_64 "$APPIMAGETOOL" --no-appstream "$APPDIR" "$APPIMAGE"
    chmod 0755 "$APPIMAGE"
    EXPECTED_ARTIFACTS+=("$APPIMAGE")
fi

# 3 & 4. Debian and RPM packages (share one staged tree; only install_source differs).
NFPM_CONFIG="$BUILD_DIR/nfpm.yaml"
sed "s#\./build/linux/stage/${APP_SLUG}#${STAGE_DIR}/${APP_SLUG}#" "$PACKAGING/nfpm.yaml" > "$NFPM_CONFIG"
stage_bundle "$STAGE_DIR/${APP_SLUG}" deb
DEB="$OUT_DIR/${APP_NAME}-${APP_VERSION}-linux-${TARGET_ARCH}.deb"
echo "Packaging $DEB"
"$NFPM" pkg --config "$NFPM_CONFIG" --packager deb --target "$DEB"

printf '%s\n' rpm > "$STAGE_DIR/${APP_SLUG}/install_source"
RPM="$OUT_DIR/${APP_NAME}-${APP_VERSION}-linux-${TARGET_ARCH}.rpm"
echo "Packaging $RPM"
"$NFPM" pkg --config "$NFPM_CONFIG" --packager rpm --target "$RPM"
EXPECTED_ARTIFACTS+=("$DEB" "$RPM")

# 5. AUR recipe pinned to the x86_64 tarball's checksum.
if [ "$TARGET_ARCH" = "x86_64" ] && [ -f "$PACKAGING/aur/PKGBUILD.in" ]; then
    AUR_TAG="${RELEASE_TAG:-v${APP_VERSION}}"
    echo "Rendering $OUT_DIR/PKGBUILD (+ .SRCINFO) for tag ${AUR_TAG}"
    "$PY" "$PROJECT_ROOT/scripts/linux/render_aur_pkgbuild.py" \
        --version "$APP_VERSION" --tag "$AUR_TAG" --tarball "$TARBALL" \
        --output "$OUT_DIR/PKGBUILD" --srcinfo-output "$OUT_DIR/.SRCINFO"
    EXPECTED_ARTIFACTS+=("$OUT_DIR/PKGBUILD" "$OUT_DIR/.SRCINFO")
fi

for artifact in "${EXPECTED_ARTIFACTS[@]}"; do
    if [ ! -s "$artifact" ]; then
        echo "Error: $artifact was not produced." >&2
        exit 1
    fi
done
echo "Linux packages are in $OUT_DIR:"
ls -l "$OUT_DIR"
