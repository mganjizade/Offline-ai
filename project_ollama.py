"""Loopback-only Ollama backend for Offline AI 2. Never pull a model on demand."""

import hashlib
import http.client
import json
import os
import re
import subprocess
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / ".cache/ollama-v2/engine/bin/ollama"
STORE = ROOT / ".cache/ollama-v2/models"
ALIASES = {
    "general": "offline-qwen3:8b",
    "code": "offline-qwen2.5-coder:14b",
    "nemotron": "offline-nemotron:4b",
    "general-uncensored": "offline-qwen3-abliterated:8b",
    "code-uncensored": "offline-qwen2.5-coder-abliterated:14b",
}


def api(path, payload=None, timeout=420):
    with closing(http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)) as conn:
        conn.request(
            "GET" if payload is None else "POST",
            "/api/" + path,
            None if payload is None else json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        raw = response.read(5_000_000)
        if response.status != 200:
            try:
                reason = json.loads(raw).get("error", "")[:350]
            except ValueError:
                reason = ""
            raise ValueError(f"Ollama HTTP {response.status} — {reason}")
        return json.loads(raw)


def installed():
    tags = api("tags", timeout=8)["models"]
    names = {m["name"] for m in tags if not m.get("remote_host") and not m.get("remote_model")}
    return [k for k, v in ALIASES.items() if v in names]


def ensure():
    try:
        return installed()
    except OSError:
        if not ENGINE.is_file():
            raise ValueError("Ollama روی پورت 11434 فعال نیست. راهنمای V2-FA.md را ببینید.")
    subprocess.run(
        [
            "systemd-run",
            "--user",
            "--collect",
            "--unit=mtg-ollama-v2.service",
            "--working-directory=" + str(ROOT),
            "--property=Type=exec",
            "--setenv=OLLAMA_HOST=127.0.0.1:11434",
            "--setenv=OLLAMA_NO_CLOUD=1",
            "--setenv=OLLAMA_MODELS=" + str(STORE),
            "--setenv=OLLAMA_MAX_LOADED_MODELS=1",
            "--setenv=OLLAMA_NUM_PARALLEL=1",
            "--setenv=OLLAMA_VULKAN=1",
            "--setenv=OLLAMA_IGPU_ENABLE=1",
            "--setenv=OLLAMA_KEEP_ALIVE=2m",
            str(ENGINE),
            "serve",
        ],
        check=True,
    )
    for _ in range(60):
        time.sleep(0.25)
        try:
            return installed()
        except OSError:
            pass
    raise TimeoutError("Ollama startup timed out")


def import_models(models):
    # Reuse an existing verified file as a local blob. Ollama owns the extra
    # directory entry, so removing its copy will not remove the original GGUF.
    known = {
        path: (size, sha)
        for path, _, size, sha in json.loads((ROOT / "downloads.json").read_text())
    }
    available = ensure()
    for alias, name in ALIASES.items():
        path = models[alias]["model"]
        source = ROOT / path
        if alias in available or not source.is_file():
            continue
        # Do not place files in a store belonging to a different Ollama service.
        pid = subprocess.check_output(
            ["systemctl", "--user", "show", "mtg-ollama-v2.service", "-p", "MainPID", "--value"],
            text=True,
        ).strip()
        if not pid.isdigit() or pid == "0" or not Path("/proc", pid, "exe").samefile(ENGINE):
            raise ValueError("Port 11434 is in use by another Ollama instance. See V2-FA.md.")
        size, sha = known[path]
        if source.is_symlink() or source.stat().st_size != size:
            raise ValueError(f"Invalid GGUF: {path}")
        with source.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                raise ValueError(f"Checksum: {path}")
        dest = STORE / "blobs" / ("sha256-" + sha)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            os.link(source, dest)
        if not dest.samefile(source):
            raise ValueError("Unexpected blob: " + str(dest))
        print("Importing", name, flush=True)
        result = api(
            "create",
            {
                "model": name,
                "files": {source.name: "sha256:" + sha},
                "stream": False,
                "parameters": {"num_ctx": 16384},
            },
        )
        if result.get("status") != "success":
            raise ValueError(str(result)[:200])
    return installed()


def stream_chat(payload, emit):
    payload["stream"] = True
    parts = []
    with closing(http.client.HTTPConnection("127.0.0.1", 11434, timeout=420)) as conn:
        conn.request("POST", "/api/chat", json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Ollama HTTP {response.status}")
        for line in response:
            row = json.loads(line)
            if row.get("error"):
                raise ValueError(str(row["error"])[:200])
            token = row.get("message", {}).get("content", "")
            if token:
                parts.append(token)
                emit("delta", token)
            if row.get("done"):
                return {"message": {"content": "".join(parts)}}
    raise ValueError("Incomplete Ollama response")


def complete(data, emit=None):
    payload = dict(
        model=ALIASES[data["model"]],
        messages=data["messages"],
        stream=False,
        options=dict(
            temperature=data["temperature"], num_ctx=16384, num_predict=data["max_tokens"]
        ),
    )
    if data["model"].startswith("general"):
        payload["think"] = False
    if "response_format" in data:
        payload["format"] = data["response_format"]["schema"]
    result = stream_chat(payload, emit) if emit else api("chat", payload)
    answer = result["message"]["content"].strip()
    if not answer:
        raise ValueError("Ollama returned no text")
    return re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()


if __name__ == "__main__":
    import configparser

    os.umask(0o077)
    config = configparser.ConfigParser(interpolation=None)
    config.read(ROOT / "models.ini")
    print(import_models(config))
