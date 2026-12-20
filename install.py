#!/usr/bin/env python3
import concurrent.futures as cf, hashlib, subprocess, json, os, shutil
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
for d in ['models','.cache','runtime']: Path(d).mkdir(exist_ok=True)
Path('context').mkdir(exist_ok=True)
if not Path('context/work.md').exists(): shutil.copyfile('examples/work.md','context/work.md')
def fetch(job):
    url,p,start,end=job
    if p.exists() and p.stat().st_size==end-start+1:return
    subprocess.run(['curl','-fsSL','--retry','6','--retry-all-errors','--connect-timeout','20','--speed-limit','10000','--speed-time','45','-r',f'{start}-{end}','-o',str(p),url],check=True)
    if p.stat().st_size!=end-start+1:raise ValueError(p)
def verify(p,digest):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==digest
def install(row):
    name,url,size,digest=row
    dest=Path(name)
    if not dest.exists() or not verify(dest,digest):
        if os.getenv("AI_OFFLINE") == "1": raise RuntimeError("Missing or corrupt offline file: "+name)
        step=64*1024**2
        jobs=[(url,Path('.cache')/(dest.name+f'.{i}'),i,min(i+step,size)-1) for i in range(0,size,step)]
        with cf.ThreadPoolExecutor(5) as pool:list(pool.map(fetch,jobs))
        tmp=dest.with_suffix('.partial')
        with tmp.open('wb') as out:
            for _,p,*_ in jobs:
                with p.open('rb') as f:shutil.copyfileobj(f,out)
        if not verify(tmp,digest):raise ValueError('SHA256 mismatch '+name)
        tmp.replace(dest)
        for _,p,*_ in jobs:p.unlink()
    print('Verified',name,flush=True)
    if name.endswith('.gz'):
        directory = 'runtime/vulkan' if name == '.cache/vulkan.tar.gz' else 'runtime'
        Path(directory).mkdir(exist_ok=True)
        subprocess.run(['tar','-xzf',name,'--strip-components=1','-C',directory],check=True)
def import_models(source, rows):
    """Import only pinned weights, leaving the source intact."""
    import tempfile
    matches = 0
    for name, _, size, digest in rows:
        dest = Path(name)
        src = source / dest.name
        if not src.is_file():
            continue
        if src.stat().st_size != size:
            raise ValueError(f'Unexpected file size: {src.name}')
        if dest.exists():
            if not verify(dest, digest):
                raise ValueError(f'Existing file differs, move it first: {dest}')
        else:
            print('Copying', src.name, flush=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
                temp = Path(out.name)
                try:
                    with src.open('rb') as stream:
                        shutil.copyfileobj(stream, out, length=4*1024**2)
                    out.close()
                    if not verify(temp, digest):
                        raise ValueError(f'Checksum failed: {src.name}')
                    os.link(temp, dest)
                finally:
                    temp.unlink(missing_ok=True)
        print('Verified', dest, flush=True)
        matches += 1
    if not matches:
        raise ValueError('No matching GGUF filenames. See downloads.json and embedding.json.')


if __name__ == '__main__':
    import argparse, fcntl
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--from-dir', type=Path, help='Copy and verify supported GGUF files from a folder')
    group.add_argument('--models-only', action='store_true', help='Install base models without replacing the runtime')
    group.add_argument('--runtime-only', action='store_true', help='Install CPU runtime only')
    group.add_argument('--vulkan', action='store_true', help='Install the optional Vulkan runtime')
    group.add_argument('--embedding', action='store_true', help='Install optional E5 semantic search model')
    group.add_argument('--extras', action='store_true', help='Install additional models sequentially')
    args = parser.parse_args()
    rows = json.loads(Path('downloads.json').read_text())
    if args.from_dir:
        import_models(args.from_dir, rows[1:] + [json.loads(Path('embedding.json').read_text())])
    elif args.models_only:
        for row in rows[1:3]:
            install(row)
    elif args.runtime_only:
        install(rows[0])
    elif args.vulkan:
        install(json.loads(Path('vulkan.json').read_text()))
    elif args.embedding:
        with open('.cache/embedding.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            install(json.loads(Path('embedding.json').read_text()))
    elif args.extras:
        with open('.cache/extras.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for row in rows[3:]:
                print('Installing', row[0], flush=True)
                install(row)
    else:
        with cf.ThreadPoolExecutor(3) as pool:
            list(pool.map(install, rows[:3]))
