#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
case "${1:-}" in
    --offline) export UV_OFFLINE=1 AI_OFFLINE=1 ;;
    --agent-only|'') ;;
    *) echo "Usage: ./setup.sh [--offline|--agent-only]" >&2; exit 2 ;;
esac
mkdir -p context .cache/tiktoken
[[ -e context/work.md ]] || cp examples/work.md context/work.md
export UV_CACHE_DIR="$PWD/.cache/uv" UV_PYTHON_INSTALL_DIR="$PWD/.cache/python"
export UV_NO_CONFIG=1 UV_HTTP_TIMEOUT=150
if [[ -x .cache/bin/uv ]]; then uv="$PWD/.cache/bin/uv"; else uv=$(command -v uv) || { echo "Install uv first" >&2; exit 1; }; fi
token=.cache/tiktoken/9b5ad71b2ce5302211f9c61530b329a4922fc6a4
if [[ ! -s "$token" && -z "${AI_OFFLINE:-}" ]]; then
    curl -fsSL --retry 4 https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken -o "$token.tmp"
    mv "$token.tmp" "$token"
fi
echo "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7  $token" | sha256sum -c -
if [[ ! -x .aider-env/bin/python ]]; then
    "$uv" venv --python 3.12 .aider-env
fi
"$uv" pip install --python .aider-env/bin/python -r aider-requirements.txt
.aider-env/bin/python -I local_aider.py --version
if [[ "${1:-}" != --agent-only ]]; then ./install.py; fi
if [[ "${1:-}" == --offline && -f .cache/vulkan.tar.gz ]]; then ./install.py --vulkan; fi
mkdir -p "$HOME/.local/bin"
link="$HOME/.local/bin/ai"
if [[ ! -e "$link" && ! -L "$link" ]]; then
    ln -s "$PWD/ai" "$link"
elif [[ "$(realpath -m "$link")" != "$PWD/ai" ]]; then
    echo "$link already exists. Use $PWD/ai directly." >&2
fi
echo 'Ready. Run ./check.sh to start the server and test both base models.'
