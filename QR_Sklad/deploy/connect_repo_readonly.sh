#!/usr/bin/env bash
# Read-only remote Git connection and exact-SHA checkout.
# Does NOT install dependencies, run migrations, create secrets, or start services.
set -Eeuo pipefail

readonly REPOSITORY_SSH="git@github.com:k-sharov-reg-gpt/Project-Systems.git"
readonly DEFAULT_BRANCH="integration/qr-sklad-operational-mvp-2026-12-13"

usage() {
  echo "Usage: bash connect_repo_readonly.sh <40-char-reviewed-commit-sha> [target-dir]" >&2
  echo "Optional: set GIT_SSH_COMMAND to a read-only deploy-key command." >&2
  exit 2
}

[[ $# -ge 1 && $# -le 2 ]] || usage
readonly REVIEWED_SHA="$1"
readonly TARGET_DIR="${2:-/opt/qr-sklad}"
readonly BRANCH="${QR_SKLAD_GIT_BRANCH:-$DEFAULT_BRANCH}"

[[ "$REVIEWED_SHA" =~ ^[0-9a-f]{40}$ ]] || usage
[[ "$BRANCH" == "$DEFAULT_BRANCH" ]] || {
  echo "Refusing unexpected branch: $BRANCH" >&2
  exit 2
}

if ! command -v git >/dev/null 2>&1; then
  echo "git is required; no changes made." >&2
  exit 2
fi

if [[ -e "$TARGET_DIR" && ! -d "$TARGET_DIR/.git" ]]; then
  echo "Target exists but is not a Git checkout: $TARGET_DIR" >&2
  exit 2
fi

if [[ ! -d "$TARGET_DIR/.git" ]]; then
  parent="$(dirname "$TARGET_DIR")"
  mkdir -p "$parent"
  git clone --no-checkout "$REPOSITORY_SSH" "$TARGET_DIR"
fi

actual_origin="$(git -C "$TARGET_DIR" remote get-url origin)"
if [[ "$actual_origin" != "$REPOSITORY_SSH" ]]; then
  echo "Refusing unexpected origin URL; expected the QR-Sklad repository." >&2
  exit 2
fi

if [[ -n "$(git -C "$TARGET_DIR" status --porcelain)" ]]; then
  echo "Refusing checkout: working tree has local changes. Preserve/review them first." >&2
  exit 2
fi

git -C "$TARGET_DIR" fetch --no-tags origin \
  "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"

git -C "$TARGET_DIR" cat-file -e "$REVIEWED_SHA^{commit}" 2>/dev/null || {
  echo "Reviewed SHA is not present in fetched branch history; no checkout performed." >&2
  exit 2
}

git -C "$TARGET_DIR" merge-base --is-ancestor "$REVIEWED_SHA" "refs/remotes/origin/$BRANCH" || {
  echo "Reviewed SHA is not an ancestor of the approved integration branch." >&2
  exit 2
}

git -C "$TARGET_DIR" checkout --detach "$REVIEWED_SHA"
actual_sha="$(git -C "$TARGET_DIR" rev-parse HEAD)"
[[ "$actual_sha" == "$REVIEWED_SHA" ]] || {
  echo "SHA verification failed after checkout." >&2
  exit 1
}

echo "READ-ONLY GIT CONNECTION VERIFIED"
echo "Repository: $REPOSITORY_SSH"
echo "Branch: $BRANCH"
echo "Detached commit: $actual_sha"
echo "Working tree: clean"
echo "No dependencies installed; no database or services changed."
