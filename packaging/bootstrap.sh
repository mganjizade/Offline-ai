#!/usr/bin/env bash
# Expand the clean, packaged CPU/Qt companion into a per-user writable location.
set -euo pipefail
umask 077
here=$(dirname "$(realpath "$0")")
base="${XDG_DATA_HOME:-$HOME/.local/share}/offline-ai"
mkdir -p "$base"
exec 9>"$base/setup.lock"
flock -n 9 || { echo "An installation is in progress." >&2; exit 1; }
if [[ -f "$base/engine/desktop_io.py" && -x "$base/engine/ai" ]]; then
    echo "Keeping existing installation at $base/engine"
    exit 0
fi
[[ ! -e "$base/engine" && ! -L "$base/engine" ]] || { echo "Directory already exists: $base/engine" >&2; exit 1; }
stage=$(mktemp -d "$base/.install.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
echo 'در حال آماده‌سازی موتور آفلاین…'
tar --zstd -xf "$here/engine.tar.zst" -C "$stage"
(
    cd "$stage"
    AI_OFFLINE=1 ./install.py --runtime-only
    if [[ -f .cache/vulkan.tar.gz ]]; then AI_OFFLINE=1 ./install.py --vulkan; fi
    .aider-env/bin/python -I local_aider.py --version
)
mv -T "$stage" "$base/engine"
mkdir -p "$HOME/.local/bin"
if [[ ! -e "$HOME/.local/bin/ai" && ! -L "$HOME/.local/bin/ai" ]]; then
    ln -s "$base/engine/ai" "$HOME/.local/bin/ai"
fi
echo "Ready: $base/engine"
