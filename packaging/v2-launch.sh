#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(dirname "$(realpath "$0")")
base="${XDG_DATA_HOME:-$HOME/.local/share}/offline-ai-v2"
mkdir -p "$base"
key=$(sha256sum "$here/v2.tar.zst" | cut -c1-16)
engine="$base/$key"
(
    flock 9
    if [[ ! -x "$engine/ai2" ]]; then
        stage=$(mktemp -d "$base/.install.XXXXXX")
        tar --zstd -xf "$here/v2.tar.zst" -C "$stage"
        AI_OFFLINE=1 "$stage/install.py" --runtime-only
        mkdir -p "$base/models"
        rmdir "$stage/models"
        ln -s "$base/models" "$stage/models"
        mv -T "$stage" "$engine"
    fi
) 9>"$base/setup.lock"
if [[ "${1:-}" == --install-path ]]; then echo "$engine"; exit 0; fi
if [[ $# -gt 0 ]]; then exec "$engine/ai2" "$@"; fi
if [[ ! -f "$engine/models/Qwen3-8B-Q4_K_M.gguf" ]]; then
    source=$(zenity --file-selection --directory --title='پوشهٔ مدل‌های GGUF شامل Qwen3-8B-Q4_K_M.gguf را انتخاب کنید') || exit 0
    "$engine/install.py" --from-dir "$source"
fi
project=$(zenity --file-selection --directory --title='پوشهٔ پروژه را انتخاب کنید') || exit 0
"$engine/setup-ollama.sh"
exec "$engine/ai2" gui --project "$project" --open --port 0
