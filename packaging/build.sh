#!/usr/bin/env bash
# Build the installable desktop application without adding binaries to the source tree.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(dpkg --print-architecture)" == amd64 ]] || { echo "Target: Linux amd64" >&2; exit 1; }
version=$(./ai --version | cut -d' ' -f2)
out="$PWD/dist/desktop"
build="$PWD/.cache/desktop"
mkdir -p "$build" "$out"
stage=$(mktemp -d "$build/package.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
export QT_QPA_PLATFORM=offscreen
export XDG_CONFIG_HOME="$stage/config"
cmake -S desktop -B "$build/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$build/build" --parallel 2
if [[ "${1:-}" != --reuse-engine ]]; then
    packaging/engine.sh "$build/engine.tar.zst"
fi
app="$stage/OfflineAI.AppDir"
usr="$app/usr"
dest="$usr/lib/offline-ai"
mkdir -p "$usr/bin" "$dest" "$usr/share/applications" "$usr/share/icons/hicolor/256x256/apps" \
         "$usr/share/doc/offline-ai" "$app/DEBIAN"
install -m755 "$build/build/offline-ai" "$usr/bin/"
strip --strip-unneeded "$usr/bin/offline-ai"
install -m755 packaging/bootstrap.sh "$dest/"
install -m644 "$build/engine.tar.zst" "$dest/"
install -m644 packaging/offline-ai.desktop "$usr/share/applications/"
install -m644 README.md *-FA.md "$usr/share/doc/offline-ai/"
desktop-file-validate "$usr/share/applications/offline-ai.desktop"
"$usr/bin/offline-ai" --icon "$usr/share/icons/hicolor/256x256/apps/offline-ai.png"
cat > "$app/DEBIAN/control" <<CONTROL
Package: offline-ai
Version: $version
Architecture: amd64
Section: devel
Priority: optional
Maintainer: Offline AI project <mganjizade@users.noreply.github.com>
Homepage: https://github.com/mganjizade/Offline-ai
Installed-Size: $(du -sk "$usr" | cut -f1)
Depends: libqt5core5t64 (>= 5.15), libqt5gui5t64, libqt5widgets5t64, libqt5network5t64, libstdc++6, libc6, libgomp1, libssl3t64, libzstd1, zlib1g, python3 (>= 3.11), curl, git, bash, tar, zstd, util-linux, systemd
Recommends: bubblewrap, fonts-noto-core, qtwayland5
Description: Offline AI project assistant with a Persian Qt interface
 Plan, review, approve and test code changes with a local model.
 Model weights are installed separately.
CONTROL
deb="offline-ai_${version}_amd64.deb"
image="Offline-AI-${version}-x86_64.AppImage"
dpkg-deb --root-owner-group -Zzstd -z1 --threads-max=2 --build "$app" "$stage/$deb"
mv "$app/DEBIAN" "$stage/control"
python3 packaging/qt-libs.py "$app"
cp packaging/AppRun "$app/"
cp packaging/offline-ai.desktop "$app/"
cp "$usr/share/icons/hicolor/256x256/apps/offline-ai.png" "$app/"
printf '[Paths]\nPlugins=../plugins\nLibraries=../lib/qt\n' > "$usr/bin/qt.conf"
tool=$(realpath "$(command -v appimagetool)")
offset=$("$tool" --appimage-offset)
[[ "$offset" =~ ^[0-9]+$ ]]
head -c "$offset" "$tool" > "$stage/runtime"
ARCH=x86_64 "$tool" --appimage-extract-and-run --no-appstream --runtime-file "$stage/runtime" \
    --mksquashfs-opt=-processors --mksquashfs-opt=3 "$app" "$stage/$image"
chmod +x "$stage/$image"
mv -f "$stage/$deb" "$stage/$image" "$out/"
(cd "$out" && sha256sum "$deb" "$image" > SHA256SUMS && sha256sum --check SHA256SUMS)
