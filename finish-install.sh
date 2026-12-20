#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
while pgrep -u "$UID" -f '^python3 ./install\.py$' >/dev/null; do sleep 15; done
if [[ ! -s models/Qwen3-8B-Q4_K_M.gguf || ! -s models/qwen2.5-coder-14b-instruct-q4_k_m.gguf ]]; then
    ./install.py
fi
./down.sh
./check.sh
