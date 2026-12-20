"""Bundle Qt platform plugins, their user-space dependencies and package notices."""

from pathlib import Path
import shutil
import subprocess
import sys

app = Path(sys.argv[1])
lib = app / "usr/lib/qt"
lib.mkdir(parents=True)
plugins = Path(
    subprocess.check_output(["qmake", "-query", "QT_INSTALL_PLUGINS"], text=True).strip()
)
binaries = [app / "usr/bin/offline-ai"]
for group, pattern in [
    ("platforms", "libqxcb.so"),
    ("platforms", "libqoffscreen.so"),
    ("platforms", "libqwayland*.so"),
    ("xcbglintegrations", "*.so"),
    ("wayland-shell-integration", "*.so"),
    ("wayland-decoration-client", "*.so"),
    ("wayland-graphics-integration-client", "*.so"),
    ("imageformats", "libqjpeg.so"),
]:
    for src in (plugins / group).glob(pattern):
        target = app / "usr/plugins" / group / src.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        binaries.append(target)
deps = {}
for path in binaries:
    for row in subprocess.check_output(["ldd", path], text=True).splitlines():
        if "not found" in row:
            sys.exit(row)
        cols = row.split()
        if len(cols) < 3 or not cols[2].startswith("/"):
            continue
        name = cols[0]
        if name.startswith(
            (
                "libQt5",
                "libicu",
                "libmd4c",
                "libdouble-conversion",
                "libpcre2-16",
                "libxcb-",
                "libxkbcommon",
                "libX11-xcb",
                "libwayland-",
                "libharfbuzz",
                "libgraphite",
                "libbrotli",
                "libjpeg",
                "libpng16",
                "libzstd",
            )
        ):
            deps[name] = Path(cols[2])
for name, path in deps.items():
    shutil.copyfile(path, lib / name)
notices = app / "usr/share/doc/offline-ai/libraries"
notices.mkdir(parents=True)
packages = set()
for package in Path("/var/lib/dpkg/info").glob("*.list"):
    if not package.name.startswith(("lib", "qtwayland")):
        continue
    for line in package.read_text(errors="replace").splitlines():
        if line.rpartition("/")[2] in deps or line.startswith(str(plugins) + "/"):
            packages.add(package.stem.split(":")[0])
            break
for name in packages:
    info = Path("/usr/share/doc") / name / "copyright"
    if info.is_file():
        shutil.copyfile(info, notices / (name + ".txt"))
for name in ("LGPL-2.1", "LGPL-3", "GPL-3"):
    shutil.copyfile(Path("/usr/share/common-licenses") / name, notices / name)
print("Bundled", len(deps), "shared libraries and", len(packages), "notices")
