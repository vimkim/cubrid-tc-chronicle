#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

ARCHIFY="${ARCHIFY:-$HOME/.agents/skills/archify}"
if [ ! -f "$ARCHIFY/bin/archify.mjs" ]; then
    echo "Archify not found at $ARCHIFY (set ARCHIFY=/path/to/archify)" >&2
    exit 1
fi

if [ -z "${ARCHIFY_CHROME:-}" ]; then
    for candidate in "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell; do
        if [ -x "$candidate" ]; then
            export ARCHIFY_CHROME="$candidate"
            break
        fi
    done
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir" .archify' EXIT

build_pair() {
    local diagram_type="$1"
    local src="$2"
    local stem="$3"
    local out_dir="$4"
    local html="$tmp_dir/${stem}.html"

    node "$ARCHIFY/bin/archify.mjs" finalize "$diagram_type" "$src" "$html" \
        --repo-root . --quality showcase --json >/dev/null
    rm -f "$out_dir/${stem}-light.svg" "$out_dir/${stem}-dark.svg"
    node "$ARCHIFY/bin/export-svg.mjs" "$html" "$out_dir/${stem}-light.svg" light
    node "$ARCHIFY/bin/export-svg.mjs" "$html" "$out_dir/${stem}-dark.svg" dark
}

build_pair architecture assets/readme/source/how-it-works.json how-it-works assets/readme
build_pair dataflow assets/architecture/source/sync-and-query-flow.json sync-and-query-flow assets/architecture
