#!/usr/bin/env bash
# Independent v2 web and CLI release. Never copy a working model store.
set -euo pipefail
cd "$(dirname "$0")/.."
version=2.0.0~preview2
out="$PWD/dist/v2"
mkdir -p "$out" .cache/desktop
stage=$(mktemp -d "$PWD/.cache/desktop/v2.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
app=$stage/OfflineAI2.AppDir
dest=$app/usr/lib/offline-ai2
src=$stage/src
mkdir -p "$dest" "$app"/{DEBIAN,usr/bin,usr/share/applications,usr/share/icons/hicolor/256x256/apps} "$src"/{examples,.cache/ollama-v2/engine}
cp -p ai ai2 ask project_*.py project_web.js project_v2.html desktop_io.py models.ini downloads.json embedding.json vulkan.json install.py setup-ollama.sh setup-v2-tools.sh up.sh down.sh status.sh README.md *-FA.md "$src/"
cp -p examples/work.md "$src/examples"
python3 - "$src" <<'PY'
import sys,json,hashlib,shutil,pathlib
name,_,size,sha=json.load(open("downloads.json"))[0]
with open(name,"rb") as f:assert hashlib.file_digest(f,'sha256').hexdigest()==sha
shutil.copyfile(name,pathlib.Path(sys.argv[1])/name)
PY
archive=.cache/ollama-v2/ollama.tar.zst
echo "48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99  $archive" | sha256sum -c -
tar --zstd -xf "$archive" -C "$src/.cache/ollama-v2/engine" --exclude='lib/ollama/cuda*'
tar -C "$src" --owner=0 --group=0 --numeric-owner --sort=name -I 'zstd -T3 -4' -cf "$dest/v2.tar.zst" .
install -m755 packaging/v2-launch.sh "$dest/launch"
ln -s ../lib/offline-ai2/launch "$app/usr/bin/offline-ai2"
cat > "$app/DEBIAN/control" <<CONTROL
Package: offline-ai2
Version: $version
Architecture: amd64
Section: devel
Priority: optional
Maintainer: Offline AI <mganjizade@users.noreply.github.com>
Depends: python3 (>= 3.11), systemd, git, bubblewrap, tar, zstd, util-linux, zenity, xdg-utils, libgomp1, curl
Recommends: poppler-utils, fonts-noto-core
Description: Offline AI v2 local web assistant and CLI
 GGUF model weights must be supplied separately.
CONTROL
cat > "$app/offline-ai2.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Offline AI 2
Exec=offline-ai2
Icon=offline-ai2
Terminal=true
Categories=Development;
DESKTOP
desktop-file-validate "$app/offline-ai2.desktop"
cp "$app/offline-ai2.desktop" "$app/usr/share/applications/"
cmake -S desktop -B .cache/desktop/build -DCMAKE_BUILD_TYPE=Release
cmake --build .cache/desktop/build --parallel 2
QT_QPA_PLATFORM=offscreen .cache/desktop/build/offline-ai --icon "$app/offline-ai2.png"
cp "$app/offline-ai2.png" "$app/usr/share/icons/hicolor/256x256/apps/"
deb="offline-ai2_${version}_amd64.deb"
image="Offline-AI-2-preview2-x86_64.AppImage"
dpkg-deb --root-owner-group -Zzstd -z1 --threads-max=2 --build "$app" "$stage/$deb"
mv "$app/DEBIAN" "$stage/control"
ln -s usr/lib/offline-ai2/launch "$app/AppRun"
tool=$(realpath "$(command -v appimagetool)")
offset=$("$tool" --appimage-offset)
head -c "$offset" "$tool" > "$stage/runtime"
ARCH=x86_64 "$tool" --appimage-extract-and-run --no-appstream --runtime-file "$stage/runtime" --mksquashfs-opt=-processors --mksquashfs-opt=3 "$app" "$stage/$image"
chmod +x "$stage/$image"
export HOME="$stage/home" XDG_DATA_HOME="$stage/data"
mkdir -p "$HOME" "$XDG_DATA_HOME"
dpkg-deb -x "$stage/$deb" "$stage/check"
engine=$("$stage/check/usr/bin/offline-ai2" --install-path | tail -1)
"$engine/ai2" --version
"$engine/ai2" tools | grep /patch
"$engine/.cache/ollama-v2/engine/bin/ollama" --version
test -z "$(find "$engine" -iname '*.gguf' -o -name '*.sqlite' -o -name '*.key')"
export XDG_DATA_HOME="$stage/second"
"$stage/$image" --appimage-extract-and-run --version
"$stage/$image" --appimage-extract-and-run tools | grep /patch
mv "$stage/$deb" "$stage/$image" "$out/"
(cd "$out" && sha256sum "$deb" "$image" >SHA256SUMS && sha256sum -c SHA256SUMS)
