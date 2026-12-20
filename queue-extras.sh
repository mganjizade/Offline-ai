#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
mkdir -p .cache
exec >>.cache/extras.log 2>&1
echo "$(date -Is) Waiting for the two original Qwen downloads"
while systemctl --user is-active --quiet mtg-ai-install.service || pgrep -u "$UID" -f '^python3 ./install\.py$' >/dev/null; do
    sleep 20
done
if [[ ! -s models/Qwen3-8B-Q4_K_M.gguf || ! -s models/qwen2.5-coder-14b-instruct-q4_k_m.gguf ]]; then
    ./install.py
fi
exec ./install.py --extras
