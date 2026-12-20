#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
unit=mtg-local-ai.service
url=http://127.0.0.1:8080
systemctl --user show-environment >/dev/null
if ! systemctl --user is-active --quiet "$unit"; then
    [[ -x runtime/llama-server ]] || { echo "Run ./install.py first" >&2; exit 1; }
    systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
        --property=Type=exec --property=TimeoutStopSec=30 \
        --setenv="LD_LIBRARY_PATH=$PWD/runtime" \
        "$PWD/runtime/llama-server" --host 127.0.0.1 --port 8080 \
        --models-preset "$PWD/models.ini" --models-max 1 --offline --cors-origins localhost \
        -c 16384 -np 1 -t 10 -ngl 0
fi
for i in {1..60}; do
    systemctl --user is-active --quiet "$unit" || break
    if curl --noproxy '*' -fs --max-time 2 "$url/health" >/dev/null; then
        echo "Local AI: $url"
        exit 0
    fi
    sleep 0.5
done
journalctl --user -u "$unit" -n 25 --no-pager >&2
exit 1
