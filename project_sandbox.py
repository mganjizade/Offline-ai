"""Opt-in disposable, network-isolated execution for Aider run/test commands."""

import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from project_search import sources


def stage(root, target):
    total = 0
    for src in sources(root, code_only=False):
        total += src.stat().st_size
        if total > 512 * 1024**2:
            raise ValueError("Sandbox input exceeds 512 MiB. Select a smaller project.")
        dest = target / src.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        dest.chmod(0o700 if os.access(src, os.X_OK) else 0o600)


def run(root, command, timeout=180, *, tools=None, limits=False):
    if not Path("/usr/bin/bwrap").is_file():
        raise ValueError("Install bubblewrap first. Command was not run.")
    with tempfile.TemporaryDirectory(prefix="ai-build-", dir="/tmp") as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        stage(root, work)
        args = [
            "/usr/bin/bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--ro-bind",
            "/usr",
            "/usr",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--bind",
            str(work),
            "/work",
            "--chdir",
            "/work",
        ]
        for name in ("bin", "sbin", "lib", "lib64"):
            if Path("/usr", name).exists():
                args.extend(["--symlink", "usr/" + name, "/" + name])
        for item in ("/etc/ld.so.cache", "/etc/alternatives", "/etc/localtime"):
            if Path(item).exists():
                args.extend(["--ro-bind", item, item])
        if tools:
            if not tools.is_dir():
                raise ValueError("Run setup-v2-tools.sh")
            args.extend(
                [
                    "--ro-bind",
                    str(tools),
                    "/opt/tools",
                    "--setenv",
                    "PATH",
                    "/opt/tools/bin:/usr/bin:/bin",
                    "--setenv",
                    "LD_LIBRARY_PATH",
                    "/opt/tools/lib/x86_64-linux-gnu",
                    "--setenv",
                    "TESSDATA_PREFIX",
                    "/opt/tools/share/tesseract-ocr/5/tessdata",
                    "--setenv",
                    "PYTHONPATH",
                    "/opt/tools/lib/python3/dist-packages",
                ]
            )
        args.append("--")
        if tools or limits:
            args.extend(
                [
                    "/usr/bin/prlimit",
                    "--as=4294967296",
                    "--fsize=67108864",
                    "--cpu=" + str(timeout),
                    "--",
                ]
            )
        args.extend(["/bin/sh", "-c", command])
        # Do not forward credentials or project-supplied shell startup files.
        with tempfile.TemporaryFile() as output:
            proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin"},
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                code = proc.wait(timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                return 124, "Sandbox execution timed out or was interrupted."
            size = output.tell()
            output.seek(max(0, size - 32000))
            text = output.read().decode("utf-8", errors="replace")
            return code, ("[truncated]\n" if size > 32000 else "") + text


def enable(root):
    import aider.commands as commands

    def isolated(command, **kwargs):
        try:
            code, output = run(root, command)
        except (ValueError, OSError) as exc:
            code, output = 125, f"Sandbox failed: {exc}"
        print(output, flush=True)
        return code, output

    commands.run_cmd = isolated

    # These commands launch separate host-side tools rather than using cmd_run.
    def blocked(self, args):
        """Disabled during sandboxed testing."""
        self.io.tool_error("Disabled in --sandbox mode")

    for name in ("git", "editor", "edit", "lint", "load", "web", "voice", "commit", "undo"):
        setattr(commands.Commands, "cmd_" + name, blocked)
    print("Sandbox enabled for /run, !, /test and --test. Changes to the copy are discarded.")
