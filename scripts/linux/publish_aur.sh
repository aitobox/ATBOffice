#!/bin/bash
# Push rendered PKGBUILD and .SRCINFO to the AUR Git repository (idempotent).
#
# Usage: scripts/linux/publish_aur.sh <pkgbuild_path> <srcinfo_path> [version]
#
# Environment:
#   AUR_SSH_PRIVATE_KEY   Required SSH private key authorized for the AUR package.
#   AUR_PACKAGE_NAME      AUR package name (default: atboffice-bin).
#   AUR_REPO_URL          AUR git remote URL (default: ssh://aur@aur.archlinux.org/<pkg>.git).
#   AUR_GIT_USER_NAME     Git committer name (default: AiToBox Release Bot).
#   AUR_GIT_USER_EMAIL    Git committer email (default: aitobox@outlook.com).
#   AUR_SSH_KNOWN_HOSTS   Optional pre-populated known_hosts content (skips ssh-keyscan).
#   AUR_DRY_RUN           Set to 1 to commit locally without pushing.

set -euo pipefail

PKGBUILD_PATH="${1:-}"
SRCINFO_PATH="${2:-}"
VERSION="${3:-}"

if [ -z "$PKGBUILD_PATH" ] || [ -z "$SRCINFO_PATH" ]; then
    echo "Usage: $0 <pkgbuild_path> <srcinfo_path> [version]" >&2
    exit 1
fi

if [ ! -s "$PKGBUILD_PATH" ]; then
    echo "Error: PKGBUILD not found or empty at '$PKGBUILD_PATH'." >&2
    exit 1
fi
if [ ! -s "$SRCINFO_PATH" ]; then
    echo "Error: .SRCINFO not found or empty at '$SRCINFO_PATH'." >&2
    exit 1
fi

if [ -z "$VERSION" ]; then
    VERSION=$(awk -F= '/^pkgver=/{print $2; exit}' "$PKGBUILD_PATH" | tr -d "'\"" | tr -d '[:space:]')
fi
VERSION="${VERSION:-unknown}"

AUR_PACKAGE_NAME="${AUR_PACKAGE_NAME:-atboffice-bin}"
AUR_REPO_URL="${AUR_REPO_URL:-ssh://aur@aur.archlinux.org/${AUR_PACKAGE_NAME}.git}"
AUR_GIT_USER_NAME="${AUR_GIT_USER_NAME:-AiToBox Release Bot}"
AUR_GIT_USER_EMAIL="${AUR_GIT_USER_EMAIL:-aitobox@outlook.com}"
AUR_DRY_RUN="${AUR_DRY_RUN:-0}"

if [ -z "${AUR_SSH_PRIVATE_KEY:-}" ]; then
    echo "Error: AUR_SSH_PRIVATE_KEY is not set." >&2
    exit 1
fi

WORK_DIR=$(mktemp -d)
cleanup() {
    rm -rf "$WORK_DIR"
}
trap cleanup EXIT INT TERM

if [[ "$AUR_REPO_URL" == ssh://* ]] || [[ "$AUR_REPO_URL" == *@*:* ]]; then
    SSH_DIR="$WORK_DIR/ssh"
    mkdir -p "$SSH_DIR"
    chmod 700 "$SSH_DIR"

    KEY_PATH="$SSH_DIR/id_aur"
    printf '%s\n' "$AUR_SSH_PRIVATE_KEY" > "$KEY_PATH"
    chmod 600 "$KEY_PATH"

    KNOWN_HOSTS="$SSH_DIR/known_hosts"
    if [ -n "${AUR_SSH_KNOWN_HOSTS:-}" ]; then
        printf '%s\n' "$AUR_SSH_KNOWN_HOSTS" > "$KNOWN_HOSTS"
    else
        ssh-keyscan -t ed25519,rsa aur.archlinux.org > "$KNOWN_HOSTS" 2>/dev/null
    fi
    chmod 644 "$KNOWN_HOSTS"

    export GIT_SSH_COMMAND="ssh -i $KEY_PATH -o IdentitiesOnly=yes -o UserKnownHostsFile=$KNOWN_HOSTS -o StrictHostKeyChecking=yes"
fi

CLONE_DIR="$WORK_DIR/aur-repo"
echo "Cloning AUR repository $AUR_REPO_URL..."
if ! git clone --branch master "$AUR_REPO_URL" "$CLONE_DIR" 2>/dev/null; then
    rm -rf "$CLONE_DIR"
    git clone "$AUR_REPO_URL" "$CLONE_DIR"
fi

cd "$CLONE_DIR"
# Ensure initial empty AUR repos use master (AUR's required default branch).
if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
    git checkout -B master
fi

cp -f "$PKGBUILD_PATH" "$CLONE_DIR/PKGBUILD"
cp -f "$SRCINFO_PATH" "$CLONE_DIR/.SRCINFO"

git config user.name "$AUR_GIT_USER_NAME"
git config user.email "$AUR_GIT_USER_EMAIL"

if [ -z "$(git status --porcelain)" ]; then
    echo "AUR package ${AUR_PACKAGE_NAME} (${VERSION}) is already up to date."
    exit 0
fi

git add PKGBUILD .SRCINFO
git commit -m "Update ${AUR_PACKAGE_NAME} to ${VERSION}"

if [ "$AUR_DRY_RUN" = "1" ]; then
    echo "AUR_DRY_RUN=1: committed locally without pushing."
    exit 0
fi

CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD)
if [ "$CURRENT_BRANCH" = "HEAD" ] || [ -z "$CURRENT_BRANCH" ]; then
    CURRENT_BRANCH="master"
fi
git push origin "HEAD:refs/heads/${CURRENT_BRANCH}"
echo "Pushed ${AUR_PACKAGE_NAME} ${VERSION} to AUR (${CURRENT_BRANCH})."
