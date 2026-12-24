#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
for f in *.sh desktop/*.sh packaging/*.sh packaging/AppRun; do bash -n "$f"; done
python3 - <<'PY'
import configparser, json, pathlib, re, subprocess
P = pathlib.Path
for f in ['ask','ai','ai2','packaging/qt-libs.py',*P('.').glob('*.py')]:
    compile(P(f).read_text(), str(f), 'exec')
rows=json.loads(P('downloads.json').read_text())
cfg=configparser.ConfigParser(interpolation=None)
cfg.read('models.ini')
assert [cfg[x]['model'] for x in ('code','general')] == [x[0] for x in rows[1:3]]
assert len(set(row[0] for row in rows)) == len(rows)
embedding=json.loads(P('embedding.json').read_text())
assert embedding[0].startswith('models/') and embedding[0].endswith('.gguf')
vulkan=json.loads(P('vulkan.json').read_text())
assert vulkan[0]=='.cache/vulkan.tar.gz'
for name,url,size,digest in rows+[embedding, vulkan]:
    assert url.startswith('https://') and size>0 and re.fullmatch('[a-f0-9]{64}',digest),name
    if name.endswith('.gguf') and name!=embedding[0]:
        assert name in [cfg[s]['model'] for s in cfg.sections()],name
for doc in P('.').glob('*.md'):
    for path in re.findall(r'\]\(([^):]+)\)',doc.read_text()):
        assert P(path.split('#')[0]).exists(),(doc,path)
if P('.git').exists():
    for name in subprocess.check_output(['git','ls-files','-z']).decode().split('\0'):
        if not name: continue
        assert not name.startswith(('models/','runtime/','context/','.cache/','.aider','dist/','.env')),name
        assert not name.lower().endswith(('.gguf','.q4nx','.deb','.appimage','.tar','.tar.gz','.partial')),name
        assert P(name).stat().st_size < 1_000_000,name
print('Source checks passed')
PY
python3 -m unittest test_project_review test_project_memory test_project_tools test_release test_desktop test_harness test_v2 >/dev/null
if command -v node >/dev/null && node -e 'process.exit(typeof Response?.json === "function" ? 0 : 1)' 2>/dev/null; then
    node test_web.js
    sed -n '/^<script>$/,/^<\/script>/p' project_v2.html | sed '1d;$d' | node --check
fi
./ai2 --help >/dev/null
./ai --help >/dev/null
./ask --help >/dev/null
