"""User-owned MCP configuration. Discovery and each tool invocation are separate grants."""

import json
import os
import re
import select
import subprocess
import time
from pathlib import Path
from urllib.request import build_opener, Request
from urllib.parse import urlsplit
from project_harness import NoRedirect
from project_mcp import VERSION, LIMIT, response_data
from project_v2 import dump, clip

CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "offline-ai/v2-mcp.json"


def isolate(cmd):
    # Expose system binaries and only explicitly selected read-only files.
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
        "--chdir",
        "/tmp",
    ]
    for folder in ("bin", "sbin", "lib", "lib64"):
        if Path("/usr", folder).exists():
            args.extend(["--symlink", "usr/" + folder, "/" + folder])
    for arg in dict.fromkeys(cmd):
        if not arg.startswith("/"):
            continue
        path = Path(arg)
        if path.resolve().is_relative_to("/usr"):
            continue
        if not path.is_file() or path.is_symlink() or ".." in path.parts:
            raise ValueError("Only ordinary files can be mounted for MCP")
        args.extend(["--ro-bind", arg, arg])
    return args + [
        "--",
        "/usr/bin/prlimit",
        "--as=2147483648",
        "--cpu=90",
        "--fsize=33554432",
        "--",
        *cmd,
    ]


def validate(args, schema):
    types = {
        "object": (dict,),
        "array": (list,),
        "number": (int, float),
        "integer": (int,),
        "string": (str,),
        "boolean": (bool,),
        "null": (type(None),),
    }
    kind = schema.get("type")
    if kind and not any(
        type(args) in types.get(t, ()) for t in (kind if isinstance(kind, list) else [kind])
    ):
        raise ValueError("MCP argument type mismatch")
    if "enum" in schema and args not in schema["enum"]:
        raise ValueError("MCP enum")
    if isinstance(args, dict):
        if not set(schema.get("required", [])) <= args.keys():
            raise ValueError("Missing MCP argument")
        for k, v in args.items():
            sub = schema.get("properties", {}).get(k, schema.get("additionalProperties", {}))
            if sub is False:
                raise ValueError("Unexpected MCP field")
            if isinstance(sub, dict):
                validate(v, sub)
    if isinstance(args, list) and isinstance(schema.get("items"), dict):
        for v in args:
            validate(v, schema["items"])


class Client:
    def __init__(self, config):
        self.config = config
        self.proc = None
        self.seq = 0
        self.buffer = b""
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.endpoint = config.get("url")
        if self.endpoint:
            url = urlsplit(self.endpoint)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or url.query
            ):
                raise ValueError("MCP requires HTTPS, no embedded credentials")
            if config.get("tokenEnv"):
                self.headers["Authorization"] = "Bearer " + os.environ[config["tokenEnv"]]
        else:
            cmd = config["command"]
            if not isinstance(cmd, list) or not cmd or not Path(cmd[0]).is_absolute():
                raise ValueError("Use an absolute executable and an argument array")
            self.proc = subprocess.Popen(
                isolate(cmd),
                cwd="/",
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={k: os.environ[k] for k in ("PATH", "LANG", "HOME") if k in os.environ},
                start_new_session=True,
            )

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            self.proc.stdout.close()
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()

    def pipe(self):
        end = time.monotonic() + 35
        while time.monotonic() < end:
            if b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                if line.strip():
                    yield line
                continue
            if len(self.buffer) > LIMIT:
                raise ValueError("MCP response too large")
            if not select.select([self.proc.stdout], [], [], 1)[0]:
                continue
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                raise ValueError("MCP disconnected")
            self.buffer += chunk
        raise TimeoutError("MCP timed out")

    def rpc(self, method, params, notify=False):
        self.seq += 1
        body = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            body["id"] = self.seq
        raw = json.dumps(body).encode()

        def result(lines):
            for line in lines:
                msg = json.loads(line)
                if msg.get("id") != self.seq or msg.get("jsonrpc") != "2.0":
                    continue
                if "error" in msg or msg["result"].get("isError"):
                    raise ValueError("MCP tool failed")
                return msg["result"]
            raise ValueError("MCP missing result")

        if self.proc:
            self.proc.stdin.write(raw + b"\n")
            self.proc.stdin.flush()
            if not notify:
                return result(self.pipe())
        else:
            with build_opener(NoRedirect).open(
                Request(self.endpoint, raw, self.headers), timeout=30
            ) as resp:
                if method == "initialize" and resp.headers.get("Mcp-Session-Id"):
                    self.headers["Mcp-Session-Id"] = resp.headers["Mcp-Session-Id"]
                if not notify:
                    return result(response_data(resp))

    def discover(self):
        init = self.rpc(
            "initialize",
            dict(
                protocolVersion=VERSION,
                capabilities={},
                clientInfo={"name": "offline-ai", "version": "2.0"},
            ),
        )
        version = init.get("protocolVersion")
        if version not in (VERSION, "2025-03-26", "2024-11-05", "2025-11-25"):
            raise ValueError("MCP version")
        self.headers["MCP-Protocol-Version"] = version
        self.rpc("notifications/initialized", {}, True)
        page = {}
        for _ in range(10):
            data = self.rpc("tools/list", page)
            yield from data["tools"]
            if not data.get("nextCursor"):
                return
            page = {"cursor": data["nextCursor"]}

    def invoke(self, name, value, schema=None):
        args = json.loads(value or "{}")
        if not isinstance(args, dict):
            raise ValueError("MCP arguments must be a JSON object")
        validate(args, schema or {})
        data = self.rpc("tools/call", dict(name=name, arguments=args))
        if "structuredContent" in data:
            return dump(data["structuredContent"])
        return "\n".join(x["text"] for x in data.get("content", []) if x.get("type") == "text")


def connect(a, clients, path=CONFIG):
    if a.offline or not path.exists():
        return
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError("Untrusted MCP configuration")
    for alias, config in json.loads(path.read_text())["servers"].items():
        address = config.get("url") or config.get("command")
        if not config.get("enabled", True):
            continue
        if not a.confirm("MCP", "اتصال و دریافت فهرست ابزارها\n" + alias + "\n" + dump(address)):
            continue
        client = Client(config)
        clients.append(client)
        for t in client.discover():
            name = t["name"]
            if name not in config.get("allow", []):
                continue
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", alias):
                raise ValueError("MCP alias")
            desc = (
                clip(t.get("description", ""), 120)
                + " JSON input: "
                + clip(dump(t["inputSchema"]), 560)
            )
            a.register(
                "mcp." + alias + "." + name,
                desc,
                lambda arg, n=name, c=client, s=t["inputSchema"]: c.invoke(n, arg, s),
                "MCP",
            )
            a.tools["mcp." + alias + "." + name].destination = dump(address)
            if len(a.tools) > 32:
                raise ValueError("Too many tools. Narrow the allow list.")
