"""Review multi-file changes against an isolated test run and explicit user consent."""

import json
from pathlib import Path
import shlex
import subprocess
import tempfile
import project_review as review
import project_sandbox as sandbox
from project_memory import fingerprint

TOOLS = Path(__file__).resolve().parent / ".cache/v2-tools/root/usr"


def patch(a, arg):
    from project_v2_tools import file_path

    data = json.loads(arg)
    edits, command = data["changes"], data["test"]
    if (
        not isinstance(edits, list)
        or not 1 <= len(edits) <= 12
        or not isinstance(command, str)
        or not command.strip()
        or len(command) > 500
    ):
        raise ValueError("Provide 1–12 exact edits and one test command")
    changes = {}
    for item in edits:
        name, old, new = (item[k] for k in ("path", "old", "new"))
        if not all(isinstance(s, str) and "\x00" not in s for s in (name, old, new)):
            raise ValueError("Bad patch")
        path = file_path(a, name, True)
        if path.exists() and path.stat().st_size > 2000000:
            raise ValueError("File too large")
        if not path.exists():
            result = subprocess.run(
                ["git", "check-ignore", "--quiet", "--", name], cwd=a.root, capture_output=True
            )
            if result.returncode == 0:
                raise ValueError("Ignored path")
        before, current = changes.get(path, (None, None))
        if path not in changes:
            before = current = review.snapshot(path)
            if before is not None and (
                "PRIVATE KEY-----" in before
                or name in a.files
                and fingerprint(a.root, name) != a.files[name]
            ):
                raise ValueError("Protected or changed file")
        if current is None and old == "":
            after = new
        elif current is not None and old and current.count(old) == 1:
            after = current.replace(old, new, 1)
        else:
            raise ValueError("Expected one unique match in " + name)
        if after == current:
            raise ValueError("Empty patch")
        changes[path] = (before, after)
    diff = "".join(review.diff(str(p.relative_to(a.root)), *pair) for p, pair in changes.items())
    if not diff or len(diff) > 40000:
        raise ValueError("Choose a smaller non-empty patch")
    a.emit("diff", diff)
    a.permit(
        "terminal", "اجرای همین تست قبل و بعد در دو کپی موقت بدون شبکه\n" + command + "\n" + diff
    )
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "source"
        base.mkdir()
        sandbox.stage(a.root, base)
        for path, (old, new) in changes.items():
            dest = base / path.relative_to(a.root)
            if review.snapshot(dest) != old:
                raise ValueError("Snapshot changed")
        before, out = sandbox.run(base, command, timeout=60, limits=True)
        a.emit("test", f"قبل · exit {before}\n" + out[-900:])
        if before in (124, 125, 126, 127):
            raise ValueError("Baseline failed to run: " + out[-300:])
        for path, (_, new) in changes.items():
            review.save(base / path.relative_to(a.root), new)
        after, out = sandbox.run(base, command, timeout=60, limits=True)
        a.emit("test", f"بعد · exit {after}\n" + out[-900:])
        if after:
            raise ValueError(f"Tests failed ({after}), no files changed. " + out[-500:])
    for path in changes:
        if path.suffix == ".py":
            compile(changes[path][1], str(path), "exec")
    report = f"Test {command!r} · baseline exit {before} · patched exit {after}"
    a.permit("patch", report + "\n" + diff + "\n+ .ai/PLAN.md, .ai/CHANGES.md")
    review.review(a.root, changes, confirm=lambda _: "yes", work=a.work, action=report)
    for path in changes:
        name = str(path.relative_to(a.root))
        a.files[name] = fingerprint(a.root, name)
    return report + "\nApplied: " + ", ".join(str(p.relative_to(a.root)) for p in changes)


def ocr(a, arg):
    from project_v2_tools import file_path

    p = file_path(a, arg)
    if (
        p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")
        or p.stat().st_size > 12000000
    ):
        raise ValueError("Expected image up to 12 MB")
    code, out = sandbox.run(
        a.root,
        "tesseract " + shlex.quote("./" + arg) + " stdout -l eng+fas --psm 6",
        timeout=30,
        tools=TOOLS,
    )
    if code:
        raise ValueError("OCR failed. Run setup-v2-tools.sh. " + out[-200:])
    a.files[arg] = fingerprint(a.root, arg)
    return out


# Run the client and the language server inside the same disposable workspace.
CLIENT = r"""
import json,subprocess,sys,pathlib
p=subprocess.Popen(['/opt/tools/bin/pylsp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
def rpc(method,params,id=None):
    msg=dict(jsonrpc='2.0',method=method,params=params)
    if id:msg['id']=id
    body=json.dumps(msg).encode()
    p.stdin.write(b'Content-Length: %d\r\n\r\n'%len(body)+body)
    p.stdin.flush()
    while id:
        size=0
        while True:
            line=p.stdout.readline()
            if not line:raise ValueError('pylsp stopped')
            if not line.strip():break
            if line.lower().startswith(b'content-length:'):size=int(line.split(b':')[1])
        if not 0<size<4000000:raise ValueError('response size')
        res=json.loads(p.stdout.read(size))
        if res.get('id')==id:return res['result']
path=pathlib.Path(sys.argv[1]).resolve()
doc=dict(uri=path.as_uri())
rpc('initialize',dict(processId=None,rootUri='file:///work',capabilities={}),1)
rpc('initialized',{})
rpc('textDocument/didOpen',dict(textDocument=dict(doc,languageId='python',version=1,text=path.read_text())))
for i,method in enumerate(['definition','references'],2):
    args=dict(textDocument=doc,position=dict(line=int(sys.argv[2])-1,character=int(sys.argv[3])-1))
    if i==3:args['context']=dict(includeDeclaration=True)
    for r in (rpc('textDocument/'+method,args,i) or [])[:50]:
        if r['uri'].startswith('file:///work/'):print(method,r['uri'][13:],r['range']['start']['line']+1,sep=':')
p.terminate()
"""


def lsp(a, arg):
    from project_v2_tools import file_path

    name, line, col = arg.rsplit(":", 2)
    if file_path(a, name).suffix != ".py" or min(int(line), int(col)) < 1:
        raise ValueError("Expected file.py:line:column")
    code, out = sandbox.run(
        a.root,
        shlex.join(["/usr/bin/python3", "-I", "-c", CLIENT, name, line, col]),
        timeout=35,
        tools=TOOLS,
    )
    if code:
        raise ValueError("LSP failed. Run setup-v2-tools.sh. " + out[-200:])
    a.files[name] = fingerprint(a.root, name)
    return out
