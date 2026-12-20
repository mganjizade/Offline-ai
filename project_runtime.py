"""Model and profile routing, diagnostics and local resource readings."""

import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

VERSION = "1.1.0"
PROFILES = ("auto", "code", "qt", "kernel", "yocto")
KEYWORDS = {
    "yocto": r"\b(yocto|bitbake|bbappend|openembedded)\b|یوکتو",
    "kernel": r"\b(kernel|kconfig|kbuild|kunit|kmod)\b|کرنل|هسته لینوکس",
    "qt": r"\b(qt[56]?|qml|qobject|qwidget|qmake)\b|کیوت",
}


def profile_for(root, prompt, selected="auto"):
    if selected != "auto":
        return selected
    for name, pattern in KEYWORDS.items():
        if re.search(pattern, prompt, re.I):
            return name
    if (
        (root / "conf/layer.conf").is_file()
        or any(root.glob("meta-*/conf/layer.conf"))
        or any(root.glob("*.bb"))
    ):
        return "yocto"
    if (root / "Kconfig").is_file() or (root / "Kbuild").is_file():
        return "kernel"
    if any(root.glob("*.pro")) or any(root.glob("*.qml")):
        return "qt"
    cmake = root / "CMakeLists.txt"
    if cmake.is_file() and not cmake.is_symlink():
        with cmake.open(errors="replace") as f:
            if re.search(r"\bQt(?:5|6)?\b|qt_add_", f.read(32000), re.I):
                return "qt"
    return "code"


def select_model(available, prompt, coding):
    if coding or re.search(
        r"\b(code|debug|python|cmake|compiler|git|build|test|rust|linux|cpp)\b|c\+\+|کد|باگ|برنامه|تست|کامپایل",
        prompt,
        re.I,
    ):
        order = ["code", "general", "nemotron"]
    elif prompt and prompt.isascii() and len(prompt) <= 180:
        order = ["nemotron", "general", "code"]
    else:
        order = ["general", "code", "nemotron"]
    return next((name for name in order if name in available), order[0])


def resources():
    fields = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value, *_ = line.split()
        fields[name] = int(value) / 1024**2
    total, free = fields["MemTotal:"], fields["MemAvailable:"]
    return f"RAM {total - free:.1f}/{total:.1f} GiB used | {free:.1f} GiB available"


def doctor(root, models):
    missing = []
    print(
        f"ai {VERSION} | {resources()} | disk free {shutil.disk_usage(root).free / 1024**3:.1f} GiB"
    )

    def check(label, ready, hint, required=True):
        if required and not ready:
            missing.append(label)
        print(f"{label} " + ("OK" if ready else ("missing " if required else "optional ") + hint))

    for cmd in ("git", "curl", "systemctl", "systemd-run", "bwrap"):
        check(
            cmd,
            shutil.which(cmd),
            "install " + ("bubblewrap" if cmd == "bwrap" else cmd),
            cmd != "bwrap",
        )
    check("Aider", os.access(root / ".aider-env/bin/aider", os.X_OK), "./setup.sh --agent-only")
    check("CPU runtime", os.access(root / "runtime/llama-server", os.X_OK), "./install.py")
    rows = json.loads((root / "downloads.json").read_text())
    embedding = json.loads((root / "embedding.json").read_text())
    sizes = {name: size for name, _, size, _ in rows + [embedding]}
    for name in [*models.sections(), "E5"]:
        file = embedding[0] if name == "E5" else models[name]["model"]
        target = root / file
        ok = target.is_file() and target.stat().st_size == sizes.get(file, target.stat().st_size)
        option = (
            " --embedding"
            if name == "E5"
            else " --extras"
            if name not in ("general", "code")
            else ""
        )
        check("Model " + name, ok, "./install.py" + option, name in ("code", "general"))
    gpu = root / "runtime/vulkan/llama-server"
    devices = ""
    if gpu.is_file():
        try:
            result = subprocess.run(
                [gpu, "--list-devices"],
                env=dict(os.environ, LD_LIBRARY_PATH=str(gpu.parent)),
                capture_output=True,
                text=True,
                timeout=12,
            )
            devices = " ".join(
                line.strip() for line in result.stdout.splitlines() if "Vulkan" in line
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    print(devices or "Vulkan unavailable (optional, ./install.py --vulkan and a working driver)")
    npu = Path("/sys/class/accel/accel0/device/driver")
    if npu.is_symlink() and npu.resolve().name == "amdxdna":
        import resource
        limit = resource.getrlimit(resource.RLIMIT_MEMLOCK)[0]
        size = f"{limit // 1024**2} MiB" if limit >= 0 else "unlimited"
        print(f"AMD NPU detected | memlock {size} | GGUF uses CPU or Vulkan. See NPU-FA.md")
    if shutil.which("systemctl"):
        try:
            result = subprocess.run(
                ["systemctl", "--user", "show", "-p", "MainPID", "--value", "mtg-local-ai.service"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            pid = int(result.stdout.strip())
            if pid > 0:
                argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
                if "-ngl" in argv and argv[0].endswith("/llama-server"):
                    print(f"Active service GPU layers {argv[argv.index('-ngl') + 1]}")
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            pass
    conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=2)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        print("Server", response.status, response.read(150).decode(errors="replace"))
    except (OSError, http.client.HTTPException):
        print("Server unreachable. Start with ./up.sh in a user systemd session.")
    finally:
        conn.close()
    return int(bool(missing))
