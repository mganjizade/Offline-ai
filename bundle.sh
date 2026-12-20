#!/usr/bin/env bash
# Package the committed project, the managed Python distribution and the
# project's public PyPI cache. Never copy project context or chat history.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
case "${1:-}" in
    '') name=AI-portable.tar ;;
    --all) name=AI-portable-all.tar ;;
    *) echo 'Usage: ./bundle.sh [--all]' >&2; exit 2 ;;
esac
git diff --quiet HEAD -- || { echo "Commit changes before packaging." >&2; exit 1; }
mkdir -p dist
out="dist/$name"
[[ ! -e "$out" && ! -e "$out.sha256" ]] || { echo "$out already exists" >&2; exit 1; }
stage=$(mktemp -d "$PWD/.cache/bundle.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage/.cache/bin"
cp -L "$(command -v uv)" "$stage/.cache/bin/uv"
mkdir "$stage/source"
git archive --format=tar HEAD | tar -xf - -C "$stage/source"
tar --format=gnu -cf "$stage/$name" -C "$stage/source" .
python3 - "${1:-}" "$stage/$name" <<'PY'
import hashlib, json, pathlib, subprocess, sys
rows = json.loads(pathlib.Path('downloads.json').read_text())
files = rows if sys.argv[1] else rows[:3]
embedding = json.loads(pathlib.Path('embedding.json').read_text())
vulkan = json.loads(pathlib.Path('vulkan.json').read_text())
if pathlib.Path(vulkan[0]).exists():
    files.append(vulkan)
if pathlib.Path(embedding[0]).exists():
    files.append(embedding)
for name, _, size, digest in files:
    p = pathlib.Path(name)
    if p.is_symlink() or not p.is_file() or p.stat().st_size != size:
        sys.exit(f'Missing or incomplete: {name}')
    with p.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            sys.exit(f'Checksum failed: {name}')
    print('Verified',name,flush=True)
    subprocess.run(['tar','-rf',sys.argv[2],name],check=True)
PY
tar -rf "$stage/$name" --exclude='__pycache__' --exclude='*.pyc' \
   .cache/python/cpython-3.12.*-linux-x86_64-gnu \
   .cache/uv/archive-v0 .cache/uv/simple-*/pypi .cache/uv/wheels-*/pypi \
   .cache/tiktoken/9b5ad71b2ce5302211f9c61530b329a4922fc6a4 \
   -C "$stage" .cache/bin/uv
(cd "$stage" && sha256sum "$name" > "$name.sha256")
mv "$stage/$name" "$stage/$name.sha256" dist/
echo "Created $out and $out.sha256"
