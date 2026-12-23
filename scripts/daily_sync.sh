#!/usr/bin/env bash
# Daily cron-safe sync wrapper for TKontu/HowToCook-EN.
# Keeps `master` an exact copy of upstream and updates the generated `english` branch
# in an isolated worktree without ever running upstream scripts.
#
# Usage:
#   scripts/daily_sync.sh --repo /work/howtocook-en [--push] [--dry-run] [--model qwen4-35b-a3b-iq4]
set -euo pipefail

TOOLKIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONTENT_REPO=""
WORKTREE_DIR=""
MODEL="qwen4-35b-a3b-iq4"
LEASE_EST="15m"
DO_PUSH=0
DRY_RUN=0
SKIP_FETCH=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)       CONTENT_REPO="$2"; shift 2 ;;
    --worktree)   WORKTREE_DIR="$2"; shift 2 ;;
    --model)      MODEL="$2"; shift 2 ;;
    --lease-est)  LEASE_EST="$2"; shift 2 ;;
    --push)       DO_PUSH=1; shift ;;
    --dry-run)    DRY_RUN=1; shift ;;
    --no-fetch)   SKIP_FETCH=1; shift ;;
    *)            echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$CONTENT_REPO" ]]; then
  echo "usage: $0 --repo /path/to/HowToCook-EN [--worktree DIR] [--push] [--dry-run] [--no-fetch]" >&2
  exit 2
fi

CONTENT_REPO="$(cd "$CONTENT_REPO" && pwd)"
WORKTREE_DIR="${WORKTREE_DIR:-${CONTENT_REPO}-english}"

if [[ "$SKIP_FETCH" -eq 0 ]]; then
  git -C "$CONTENT_REPO" fetch upstream master
  git -C "$CONTENT_REPO" checkout master
  git -C "$CONTENT_REPO" merge --ff-only upstream/master
fi

UPSTREAM_SHA="$(git -C "$CONTENT_REPO" rev-parse HEAD)"
UPSTREAM_SHORT="$(git -C "$CONTENT_REPO" rev-parse --short HEAD)"

# Prepare isolated worktree for the generated `english` branch
if [[ ! -d "$WORKTREE_DIR/.git" && ! -f "$WORKTREE_DIR/.git" ]]; then
  if git -C "$CONTENT_REPO" show-ref --verify --quiet refs/heads/english; then
    git -C "$CONTENT_REPO" worktree add "$WORKTREE_DIR" english
  elif git -C "$CONTENT_REPO" show-ref --verify --quiet refs/remotes/origin/english; then
    git -C "$CONTENT_REPO" worktree add -b english "$WORKTREE_DIR" origin/english
  else
    git -C "$CONTENT_REPO" worktree add --orphan -b english "$WORKTREE_DIR"
  fi
fi

SYNC_ARGS=(
  --repo "$CONTENT_REPO"
  --out "$WORKTREE_DIR"
  --model "$MODEL"
  --lease-est "$LEASE_EST"
)
if [[ "$DRY_RUN" -eq 1 ]]; then
  SYNC_ARGS+=(--dry-run)
fi

python3 "$TOOLKIT_DIR/sync.py" "${SYNC_ARGS[@]}"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "dry-run complete (upstream $UPSTREAM_SHORT)"
  exit 0
fi

# Commit only if generated files actually changed (ignore runtime lockfile)
git -C "$WORKTREE_DIR" add --all -- ':!.sync.lock'
if git -C "$WORKTREE_DIR" diff --cached --quiet; then
  echo "english branch already up to date at $UPSTREAM_SHORT"
  exit 0
fi

git -C "$WORKTREE_DIR" commit -m "Sync English recipes to upstream ${UPSTREAM_SHORT} (${UPSTREAM_SHA})"

if [[ "$DO_PUSH" -eq 1 ]]; then
  git -C "$CONTENT_REPO" push origin master
  git -C "$WORKTREE_DIR" push origin english
  echo "published master and english for upstream $UPSTREAM_SHORT"
else
  echo "committed locally in $WORKTREE_DIR (pass --push to publish)"
fi
