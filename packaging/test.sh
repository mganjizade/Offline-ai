#!/usr/bin/env bash
# Exercise both install formats with isolated home, project and settings.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
version=$(./ai --version | cut -d' ' -f2)
out="$PWD/dist/desktop"
(cd "$out" && sha256sum --check SHA256SUMS)
mkdir -p .cache/desktop
stage=$(mktemp -d "$PWD/.cache/desktop/check.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cd "$stage"
export HOME="$PWD/home" QT_QPA_PLATFORM=offscreen XDG_DATA_HOME="$PWD/data" XDG_CONFIG_HOME="$PWD/config"
unset OFFLINE_AI_HOME
mkdir -p "$HOME" "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" demo
git -C demo init -qb main
deb="$out/offline-ai_${version}_amd64.deb"
image="$out/Offline-AI-${version}-x86_64.AppImage"
[[ $(dpkg-deb -f "$deb" Version) == "$version" ]]
dpkg-deb -x "$deb" deb
desktop-file-validate deb/usr/share/applications/offline-ai.desktop
deb/usr/lib/offline-ai/bootstrap.sh
engine="$XDG_DATA_HOME/offline-ai/engine"
test ! -e "$engine/.cache/ai-history"
test -z "$(find "$engine" -iname '*.gguf' -o -iname '*.q4nx')"
"$HOME/.local/bin/ai" --version
"$engine/.aider-env/bin/python" -I "$engine/local_aider.py" --version
"$engine/runtime/llama-server" --version
deb/usr/bin/offline-ai --project "$PWD/demo" --smoke-test
"$image" --appimage-extract >/dev/null
cmp deb/usr/lib/offline-ai/engine.tar.zst squashfs-root/usr/lib/offline-ai/engine.tar.zst
squashfs-root/AppRun --project "$PWD/demo" --smoke-test
"$image" --appimage-extract-and-run --project "$PWD/demo" --screenshot "$PWD/preview.png"
test -s preview.png
cp preview.png "$root/.cache/desktop/package-preview.png"
echo "Verified Debian, AppImage and isolated offline bootstrap."
