#!/usr/bin/env bash
# Local installation for Linux x86_64 with CPU or Vulkan.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo "Requires Linux x86_64" >&2; exit 1; }
umask 077
dir="$PWD/.cache/ollama-v2"
mkdir -p "$dir"
archive="$dir/ollama.tar.zst"
digest=48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99
if [[ ! -x "$dir/engine/bin/ollama" ]]; then
    if [[ ! -f "$archive" ]]; then
        curl --fail --location --retry 4 --continue-at - --output "$archive.partial" \
          https://github.com/ollama/ollama/releases/download/v0.40.25/ollama-linux-amd64.tar.zst
        echo "$digest  $archive.partial" | sha256sum -c -
        mv "$archive.partial" "$archive"
    fi
    echo "$digest  $archive" | sha256sum -c -
    mkdir -p "$dir/engine"
    tar --zstd -xf "$archive" -C "$dir/engine" --exclude='lib/ollama/cuda*'
fi
python3 project_ollama.py
mkdir -p "$HOME/.local/bin"
if [[ ! -e "$HOME/.local/bin/ollama" && ! -L "$HOME/.local/bin/ollama" ]]; then
    ln -s "$dir/engine/bin/ollama" "$HOME/.local/bin/ollama"
fi
