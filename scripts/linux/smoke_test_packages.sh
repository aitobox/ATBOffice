#!/bin/bash
# Install and smoke-test each Linux package format inside a clean distribution container.
#
# Usage: scripts/linux/smoke_test_packages.sh <artifact_dir> <format>...
#   formats: deb, rpm-dnf, rpm-zypper, appimage, tarball, tarball-clean
#
# Env:
#   APP_NAME        Display name / artifact prefix (default: ATBOffice)
#   APP_SLUG        Lowercase slug / binary symlink (default: atboffice)
#   TARGET_ARCH     x86_64 | arm64 (default: host uname -m)
#   SMOKE_ARGS      Headless self-check flag (default: --smoke-test)
#   MCP_SMOKE       1 to also talk to the built-in MCP server over pipes (default: 1)
#   SMOKE_LINK_DIR  Where to test launcher symlink (default: /usr/local/bin)

set -euo pipefail

APP_NAME="${APP_NAME:-ATBOffice}"
APP_SLUG="${APP_SLUG:-atboffice}"
GUI_TOOLKIT="${GUI_TOOLKIT:-pyside6}"
SMOKE_ARGS="${SMOKE_ARGS:---smoke-test}"
MCP_SMOKE="${MCP_SMOKE:-1}"

ARTIFACT_DIR=$(cd "${1:?Usage: $0 <artifact_dir> <format>...}" && pwd)
shift
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"
export PYTHONUTF8=1

RAW_ARCH="${TARGET_ARCH:-$(uname -m)}"
case "$RAW_ARCH" in
    x86_64|amd64) TARGET_ARCH=x86_64 ;;
    aarch64|arm64) TARGET_ARCH=arm64 ;;
    *)
        echo "Error: TARGET_ARCH must be x86_64 or arm64, got '$RAW_ARCH'." >&2
        exit 1
        ;;
esac

one() {
    local pattern="$1" matches
    matches=( "$ARTIFACT_DIR"/$pattern )
    if [ "${#matches[@]}" -ne 1 ] || [ ! -f "${matches[0]}" ]; then
        echo "Error: Expected exactly one $pattern in $ARTIFACT_DIR." >&2
        exit 1
    fi
    printf '%s\n' "${matches[0]}"
}

expect_marker() {
    local file="$1" expected="$2" actual
    actual=$(tr -d '[:space:]' < "$file")
    if [ "$actual" != "$expected" ]; then
        echo "Error: $file says '$actual', expected '$expected'." >&2
        exit 1
    fi
}

# Start the given command as a headless MCP server, as an MCP client would, and
# expect answers to `initialize` and `tools/list`. The input stays open until
# they came: a server may drop work in progress once its client is gone.
check_mcp() {
    [ "$MCP_SMOKE" = "1" ] || return 0
    local work pid waited status=0
    work=$(mktemp -d)
    mkfifo "$work/input"
    "$@" --mcp --headless < "$work/input" > "$work/output" 2> "$work/errors" &
    pid=$!
    trap '' PIPE # A program that ends at once must be reported, not end this script.
    exec 3> "$work/input"
    printf '%s\n' \
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke-test","version":"1"}}}' \
        '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
        '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' >&3 2>/dev/null || true
    trap - PIPE
    for ((waited = 0; waited < 60; waited++)); do
        if grep -qE '"id": ?2' "$work/output" || ! kill -0 "$pid" 2>/dev/null; then
            break
        fi
        sleep 1
    done
    exec 3>&-
    wait "$pid" || status=$?
    if [ "$status" -ne 0 ] || ! grep -q '"serverInfo"' "$work/output" ||
        ! grep -q '"export_document"' "$work/output"; then
        echo "Error: $* --mcp --headless did not answer as an MCP server (exit $status)." >&2
        cat "$work/output" "$work/errors" >&2
        exit 1
    fi
    rm -rf "$work"
    echo "   -> the MCP server answers over stdio"
}

check_run() {
    local exe="$1"
    "$exe" --version | tee "/tmp/${APP_SLUG}-version.txt"
    grep -qiE "(${APP_NAME}|${APP_SLUG})" "/tmp/${APP_SLUG}-version.txt"
    if [ -n "$SMOKE_ARGS" ]; then
        # shellcheck disable=SC2086
        "$exe" $SMOKE_ARGS
    fi
    check_mcp "$exe"
}

check_system_install() {
    local expected="$1"
    check_run "$APP_SLUG"
    test -f "/usr/share/applications/${APP_SLUG}.desktop"
    expect_marker "/opt/${APP_SLUG}/install_source" "$expected"
}

apt_update_clean() {
    if [ -f /etc/apt/sources.list ] && grep -q 'bullseye-security' /etc/apt/sources.list; then
        sed -i 's|http://deb.debian.org/debian-security|http://archive.debian.org/debian-security|g' /etc/apt/sources.list
        apt-get -o Acquire::Check-Valid-Until=false update
    else
        apt-get update
    fi
}

install_bare_desktop_runtime() {
    if [ "$GUI_TOOLKIT" = "none" ]; then
        if ! command -v tar >/dev/null 2>&1 || ! command -v gzip >/dev/null 2>&1; then
            if command -v apt-get >/dev/null 2>&1; then
                apt_update_clean
                DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tar gzip
            elif command -v dnf >/dev/null 2>&1; then
                dnf install -y tar gzip findutils
            fi
        fi
        return 0
    fi
    if command -v apt-get >/dev/null 2>&1; then
        apt_update_clean
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
            libegl1 libgl1 libfontconfig1 libdbus-1-3 libxkbcommon0 libxkbcommon-x11-0 libglib2.0-0 \
            libgssapi-krb5-2 libpulse0 libxcb-randr0 libxcb-render0 libxcb-shm0 \
            tar gzip
    elif command -v dnf >/dev/null 2>&1; then
        dnf install -y --setopt=install_weak_deps=False \
            mesa-libEGL mesa-libGL fontconfig dbus-libs libxkbcommon libxkbcommon-x11 glib2 \
            krb5-libs pulseaudio-libs \
            tar gzip findutils
    else
        echo "Error: No apt-get or dnf to install bare desktop runtime." >&2
        exit 1
    fi
    if ldconfig -p 2>/dev/null | grep 'libxcb-cursor\.so\.0' >/dev/null; then
        echo "Error: libxcb-cursor.so.0 is installed on host; clean tarball test needs it absent." >&2
        exit 1
    fi
}

check_ldd() {
    local file="$1" missing
    missing=$(ldd "$file" 2>&1 | grep 'not found' || true)
    if [ -n "$missing" ]; then
        echo "Error: $file has unresolved libraries:" >&2
        echo "$missing" >&2
        exit 1
    fi
    echo "   -> ldd resolves every library of $file"
}

check_portable_tarball() {
    local tarball work top app link_dir plugin found_plugin=0
    tarball=$(one "${APP_NAME}-*-linux-${TARGET_ARCH}.tar.gz")
    work=$(mktemp -d)
    tar -xzf "$tarball" -C "$work"
    top=$(basename "$tarball" .tar.gz)
    app="$work/$top"

    test -x "$app/bin/${APP_SLUG}"
    check_run "$app/bin/${APP_SLUG}"
    link_dir="${SMOKE_LINK_DIR:-/usr/local/bin}"
    if [ ! -w "$link_dir" ]; then
        link_dir="$work/link-bin"
        mkdir -p "$link_dir"
    fi
    ln -sf "$app/bin/${APP_SLUG}" "$link_dir/${APP_SLUG}"
    "$link_dir/${APP_SLUG}" --version | grep -qiE "(${APP_NAME}|${APP_SLUG})"
    "$app/$APP_NAME" --version | grep -qiE "(${APP_NAME}|${APP_SLUG})"

    expect_marker "$app/install_source" tarball
    grep -q "glibc >=" "$app/README.txt"

    check_ldd "$app/$APP_NAME"
    while IFS= read -r -d '' plugin; do
        found_plugin=1
        check_ldd "$plugin"
    done < <(find "$app" -name 'libqxcb.so' -type f -print0)
    if [ -d "$app/PySide6" ] && [ "$found_plugin" -ne 1 ]; then
        echo "Error: Qt's xcb platform plugin (libqxcb.so) is missing from $top." >&2
        exit 1
    fi
}

for format in "$@"; do
    echo "=== $format ==="
    case "$format" in
        deb)
            apt_update_clean
            DEBIAN_FRONTEND=noninteractive apt-get install -y "$(one "${APP_NAME}-*-linux-${TARGET_ARCH}.deb")"
            check_system_install deb
            ;;
        rpm-dnf)
            dnf install -y "$(one "${APP_NAME}-*-linux-${TARGET_ARCH}.rpm")"
            check_system_install rpm
            ;;
        rpm-zypper)
            rpm_pkg=$(one "${APP_NAME}-*-linux-${TARGET_ARCH}.rpm")
            zypper_cmd=(zypper --non-interactive install --allow-unsigned-rpm "$rpm_pkg")
            if command -v timeout >/dev/null 2>&1; then
                zypper_cmd=(timeout 180 "${zypper_cmd[@]}")
            fi
            zypper_ok=0
            for attempt in 1 2 3 4 5; do
                if [ "$attempt" -gt 1 ]; then
                    zypper --non-interactive clean --metadata >/dev/null 2>&1 || true
                fi
                if "${zypper_cmd[@]}"; then
                    zypper_ok=1
                    break
                fi
                echo "zypper install failed (attempt ${attempt}/5); retrying in 10s..." >&2
                sleep 10
            done
            [ "$zypper_ok" -eq 1 ]
            check_system_install rpm
            ;;
        appimage)
            appimage=$(one "${APP_NAME}-*-linux-x86_64.AppImage")
            chmod +x "$appimage"
            "$appimage" --appimage-extract-and-run --version
            if [ -n "$SMOKE_ARGS" ]; then
                # shellcheck disable=SC2086
                "$appimage" --appimage-extract-and-run $SMOKE_ARGS
            fi
            check_mcp "$appimage" --appimage-extract-and-run
            work=$(mktemp -d)
            (cd "$work" && "$appimage" --appimage-extract >/dev/null)
            expect_marker "$work/squashfs-root/install_source" appimage
            ;;
        tarball)
            check_portable_tarball
            ;;
        tarball-clean)
            install_bare_desktop_runtime
            check_portable_tarball
            ;;
        *)
            echo "Error: Unknown format: $format" >&2
            exit 1
            ;;
    esac
    echo "PASS: $format"
done
