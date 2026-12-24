#!/usr/bin/env bash
# Build a relocatable runtime using a fresh install of the pinned distributions.
# Only the explicit files below enter the archive. User models and chat never do.
set -euo pipefail
cd "$(dirname "$0")/.."
dest=$(realpath -m "$1")
mkdir -p .cache/desktop "$(dirname "$dest")"
stage=$(mktemp -d "$PWD/.cache/desktop/engine.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage"/{.cache/tiktoken,agents,examples,.aider-env}
cp -p ai ai2 project_v2.html ask local_aider.py desktop_io.py project_*.py project_web.js models.ini downloads.json embedding.json vulkan.json \
      setup.sh setup-ollama.sh setup-v2-tools.sh install.py check.sh up.sh down.sh status.sh aider-requirements.txt "$stage/"
cp -p agents/{code,general,qt,kernel,yocto}.md "$stage/agents/"
cp -p examples/work.md "$stage/examples/"
for doc in ROADMAP-FA V2-FA README AGENT-FA MODELS-FA WORKFLOW-FA TRANSFER-FA DEVELOPMENT-FA DESKTOP-FA NPU-FA; do
    if [[ -f "$doc.md" ]]; then cp "$doc.md" "$stage/"; fi
done
token=.cache/tiktoken/9b5ad71b2ce5302211f9c61530b329a4922fc6a4
echo "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7  $token" | sha256sum -c -
cp "$token" "$stage/$token"
python3 - "$stage" <<'PY'
import hashlib, json, pathlib, shutil, sys
for file, _, size, sha in [json.load(open("downloads.json"))[0], json.load(open("vulkan.json"))]:
    path=pathlib.Path(file)
    with path.open("rb") as f:
        assert path.stat().st_size == size and hashlib.file_digest(f, "sha256").hexdigest() == sha
    shutil.copyfile(path, pathlib.Path(sys.argv[1])/path)
PY
export UV_NO_CONFIG=1 UV_CACHE_DIR="$PWD/.cache/uv" UV_PYTHON_INSTALL_DIR="$PWD/.cache/python"
python=$(uv python find --offline --managed-python 3.12)
prefix=$(dirname "$(dirname "$(realpath "$python")")")
[[ "$prefix" == "$PWD"/.cache/python/cpython-3.12.*-linux-x86_64-gnu ]] || exit 1
tar -C "$prefix" --exclude='__pycache__' --exclude='*.pyc' --exclude='site-packages' -cf - \
    bin/python bin/python3 bin/python3.12 lib | tar -C "$stage/.aider-env" -xf -
# uv expands sysconfig at installation time. Rebase it to the runtime prefix.
python3 - "$prefix" "$stage/.aider-env/lib/python3.12" <<'PYTHON'
import sys
from pathlib import Path
for file in Path(sys.argv[2]).glob('_sysconfigdata_*.py'):
    source=file.read_text().replace(sys.argv[1], '@OFFLINE_PYTHON@')
    file.write_text(source + """
import sys
build_time_vars = {k: v.replace('@OFFLINE_PYTHON@', sys.prefix) if isinstance(v, str) else v
                   for k,v in build_time_vars.items()}
""")
PYTHON
site="$stage/.aider-env/lib/python3.12/site-packages"
uv pip install --offline --target "$site" --python "$python" --no-deps --link-mode copy \
    --no-progress -q -r aider-requirements.txt
# Do not ship generated console scripts that point into the build tree.
rm -rf -- "$site/bin"
cat > "$stage/.aider-env/bin/aider" <<'WRAPPER'
#!/bin/sh
exec "$(dirname "$0")/python" -I -m aider "$@"
WRAPPER
chmod +x "$stage/.aider-env/bin/aider"
(
    cd "$stage"
    PYTHONDONTWRITEBYTECODE=1 .aider-env/bin/python -I -B local_aider.py --version
    if find . -iname '*.gguf' -o -name '.env' -o -name ai-history -o -name '*.q4nx' | grep -q .; then exit 1; fi
    LC_ALL=C grep -rlF -- "$OLDPWD/" . > "$OLDPWD/.cache/desktop/build-paths" || true
    if [[ -s "$OLDPWD/.cache/desktop/build-paths" ]]; then echo 'Found a build path in payload' >&2; exit 1; fi
    tar --exclude='*.pyc' --exclude='__pycache__' --owner=0 --group=0 --numeric-owner --sort=name \
        -I 'zstd -T4 -5' -cf "$dest.tmp" .
)
mv "$dest.tmp" "$dest"
