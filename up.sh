#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
unit=mtg-local-ai.service
web=mtg-local-ai-web.service
url=http://127.0.0.1:8080
systemctl --user show-environment >/dev/null
if systemctl --user is-active --quiet "$unit"; then
    pid=$(systemctl --user show -p MainPID --value "$unit")
    if ! grep -Fxqz '18080' "/proc/$pid/cmdline"; then
        echo 'Previous server is still running. After ongoing chats finish run ./down.sh and ./up.sh to enable browser search.' >&2
        curl --noproxy '*' -fsS "$url/health"
        exit
    fi
fi
if ! systemctl --user is-active --quiet "$unit"; then
    [[ -x runtime/llama-server ]] || { echo "Run ./install.py first" >&2; exit 1; }
    runtime=runtime
    layers=0
    device=${AI_DEVICE:-auto}
    [[ "$device" =~ ^(auto|cpu|vulkan)$ ]] || { echo "AI_DEVICE must be auto, cpu or vulkan" >&2; exit 2; }
    if [[ "$device" != cpu && -x runtime/vulkan/llama-server ]]; then
        devices=$(LD_LIBRARY_PATH="$PWD/runtime/vulkan" timeout 12 runtime/vulkan/llama-server --list-devices 2>/dev/null || true)
        if [[ "$devices" =~ Vulkan[0-9]+: && "$devices" != *llvmpipe* ]]; then
            if [[ "$device" == vulkan || "$devices" == *"AMD Radeon 890M"* ]]; then
                runtime=runtime/vulkan
                layers=${AI_GPU_LAYERS:-24}
                [[ "$layers" =~ ^[0-9]{1,3}$ ]] || { echo "Invalid AI_GPU_LAYERS" >&2; exit 2; }
            fi
        fi
    fi
    if [[ "$device" == vulkan && "$layers" == 0 ]]; then
        echo "Vulkan unavailable. Check ./ai doctor or use AI_DEVICE=cpu" >&2
        exit 1
    fi
    echo "Starting $runtime | GPU layers $layers"
    systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
        --property=Type=exec --property=TimeoutStopSec=30 \
        --setenv="LD_LIBRARY_PATH=$PWD/$runtime" \
        "$PWD/$runtime/llama-server" --host 127.0.0.1 --port 18080 \
        --models-preset "$PWD/models.ini" --models-max 1 --offline --cors-origins localhost \
        -c 16384 -np 1 -t 10 -ngl "$layers"
fi
if ! systemctl --user is-active --quiet "$web"; then
    systemd-run --user --collect --unit="$web" --working-directory="$PWD" \
        --property=Type=exec --property="BindsTo=$unit" --property="After=$unit" \
        /usr/bin/python3 -I "$PWD/project_web.py"
fi
for i in {1..60}; do
    systemctl --user is-active --quiet "$unit" || break
    systemctl --user is-active --quiet "$web" || break
    if curl --noproxy '*' -fs --max-time 2 "$url/health" >/dev/null; then
        echo "Local AI: $url"
        exit 0
    fi
    sleep 0.5
done
journalctl --user -u "$unit" -u "$web" -n 25 --no-pager >&2
exit 1
