#!/usr/bin/env bash
set -eu
cd "$(dirname "$(realpath "$0")")"
python3 - <<'PY'
import json,pathlib
for file,url,total,_ in json.load(open("downloads.json")) + [json.load(open("embedding.json")),json.load(open("vulkan.json"))]:
    p=pathlib.Path(file)
    ready=p.exists() and p.stat().st_size==total
    size=total if ready else sum(x.stat().st_size for x in pathlib.Path('.cache').glob(p.name+'.[0-9]*') if x.exists())
    print(f'{p.name}: {100*size/total:.1f}% ({size/1e9:.2f}/{total/1e9:.2f} GB)'+(' installed' if ready else ' pending'))
PY
systemctl --user is-active mtg-local-ai.service || true
echo "Browser gateway: $(systemctl --user is-active mtg-local-ai-web.service || true)"
