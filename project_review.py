"""Approval gate for Aider 0.86.2 SEARCH/REPLACE batches."""
from datetime import datetime
from contextlib import nullcontext
import difflib
import desktop_io
import os
from pathlib import Path
import tempfile


def checked(root, path):
    path = Path(os.path.abspath(path))
    if (path == root or not path.is_relative_to(root) or path.resolve() != path
            or '.git' in path.relative_to(root).parts
            or path.name.startswith('.env') or path.is_symlink()
            or any(ord(c) < 32 for c in str(path))):
        raise ValueError(f'Unsafe path: {path}')
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError(f'Expected a regular file: {path}')
    return path


def snapshot(path):
    if not path.exists():
        return None
    data = path.read_bytes()
    if b'\0' in data:
        raise ValueError(f'Binary file: {path}')
    return data.decode('utf-8')


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(text.encode('utf-8'))
            if path.exists():
                os.fchmod(f.fileno(), path.stat().st_mode & 0o777)
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def diff(name, old, new):
    lines = difflib.unified_diff((old or '').splitlines(True), (new or '').splitlines(True),
                                 'a/'+name if old is not None else '/dev/null', 'b/'+name if new is not None else '/dev/null')
    return ''.join(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n'
                   for line in lines)


def propose(coder, root, edits):
    from aider.coders.editblock_coder import do_replace, strip_quoted_wrapping
    pending = {}
    for name, before, after in edits:
        path = checked(root, Path(coder.root) / name)
        rel = path.relative_to(root)
        if ('.ai' in rel.parts or str(path) in coder.abs_read_only_fnames
                or (coder.repo and coder.repo.git_ignored_file(str(path)))):
            raise ValueError(f'Protected file: {rel}')
        if path not in pending:
            original = snapshot(path)
            pending[path] = (original, original or '')
        original, current = pending[path]
        crlf = '\r\n' in current and '\n' not in current.replace('\r\n', '')
        if not before.strip():
            updated = current + strip_quoted_wrapping(after, str(path), coder.fence)
        elif original is None:
            raise ValueError(f'SEARCH requires an existing file: {rel}')
        else:
            updated = do_replace(str(path), current.replace('\r\n', '\n'), before, after, coder.fence)
        if updated is None:
            raise ValueError(f'SEARCH did not match {rel}. No changes applied.')
        if crlf:
            updated = updated.replace('\r\n', '\n').replace('\n', '\r\n')
        pending[path] = (original, updated)
    return {p: pair for p, pair in pending.items() if pair[0] != pair[1]}


def review(root, changes, confirm=input, work=None, action='Apply these changes'):
    if not changes:
        return set()
    log = checked(root, root/'.ai/CHANGES.md')
    plan = checked(root, root/'.ai/PLAN.md')
    stamp = datetime.now().astimezone().isoformat(timespec='seconds')
    patches = {p: diff(str(p.relative_to(root)), *pair) for p, pair in changes.items()}
    for path in changes:
        checked(root, path)
    preview = ''.join(patch or f'{p.relative_to(root)} (empty file)\n' for p, patch in patches.items())
    print(''.join(c if c in '\n\t' or c.isprintable() else repr(c)[1:-1] for c in preview))
    try:
        if desktop_io.channel and confirm is input:
            accepted = desktop_io.approved('rollback' if action.startswith('Rollback') else 'edit', preview)
            answer = 'yes' if accepted else 'no'
        else:
            answer = confirm(action + ' and write .ai/{PLAN,CHANGES}.md? [y/N] ')
    except EOFError:
        return set()
    if answer.strip().lower() not in ('y', 'yes', 'بله'):
        desktop_io.emit('status', 'تغییرات رد شد.')
        print('Skipped. No edits applied.')
        return set()
    with work.lock() if work else nullcontext():
        return _apply(root, changes, work, action, preview, log, plan, stamp, patches)


def _apply(root, changes, work, action, preview, log, plan, stamp, patches):
    for path, (old, _) in changes.items():
        if snapshot(checked(root, path)) != old:
            raise ValueError(f'File changed during review: {path}. Please retry.')
    if any('.ai' in p.relative_to(root).parts for p in changes):
        raise ValueError('Project logs cannot be edited directly.')
    if work and work.cycle:
        work.cycle.validate(changes)
    history = snapshot(checked(root, log))
    last_plan = snapshot(checked(root, plan))
    key = work.checkpoint(changes) if work else ''
    entry = f'\n## {stamp} {action} {key}\n\n'
    report = '# آخرین تغییرات تأییدشده\n'+entry+''.join(
        f'- `{p.relative_to(root)}`\n' for p in changes)+'\n```diff\n'+preview+'```\n'
    for path in changes:
        entry += f'### `{path.relative_to(root)}`\n\n```diff\n{patches[path]}```\n\n'
    batch = dict(changes)
    batch[plan] = last_plan, report
    batch[log] = history, (history or '# گزارش تغییرات\n') + entry
    write_batch(root, batch)
    desktop_io.emit('status', f'{len(changes)} فایل تغییر کرد. شناسهٔ بازیابی {key}')
    if work and work.cycle:
        work.cycle.accept(changes)
    return set(changes)


def write_batch(root, batch):
    """Prepare same-filesystem recovery copies before the first replacement."""
    backups = {}
    written = []
    try:
        for path, (old, _) in batch.items():
            if snapshot(checked(root, path)) != old:
                raise ValueError(f'Concurrent modification: {path}')
            if old is not None:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as copy:
                    backups[path] = Path(copy.name), path.stat().st_mode & 0o777
                    copy.write(old.encode('utf-8'))
        for path, (old, new) in batch.items():
            if snapshot(checked(root, path)) != old:
                raise ValueError(f'Concurrent modification: {path}')
            written.append(path)
            if new is None:
                path.unlink()
            else:
                save(path, new)
    except BaseException as error:
        conflicts = []
        for path in reversed(written):
            try:
                observed = snapshot(checked(root, path))
                if observed == batch[path][0]:
                    continue
                if observed != batch[path][1]:
                    raise ValueError('File changed after write')
                if path in backups:
                    copy, mode = backups[path]
                    copy.chmod(mode)
                    copy.replace(path)
                else:
                    path.unlink()
            except (OSError, ValueError) as exc:
                conflicts.append(f'{path} ({exc})')
        if conflicts:
            raise OSError('Incomplete recovery, check checkpoint and files: ' +
                          ', '.join(conflicts)) from error
        raise
    finally:
        for copy, _ in backups.values():
            copy.unlink(missing_ok=True)


def enable(root, record=None, work=None):
    from aider.coders.base_coder import Coder
    from aider import utils
    utils.find_common_root = lambda files: str(root)
    from aider.coders.editblock_coder import EditBlockCoder

    def apply_updates(coder):
        if type(coder) is not EditBlockCoder:
            if coder.edit_format != 'ask':
                coder.io.tool_error('Project mode supports diff or ask only.')
            return set()
        try:
            changes = propose(coder, root, coder.get_edits())
            applied = review(root, changes, work=work)
        except (ValueError, OSError) as exc:
            if work and work.cycle:
                work.cycle.failed_edit = True
            coder.io.tool_error(str(exc))
            if record:
                record(set(), 'خطا در ویرایش، وضعیت فایل‌ها را بررسی کن')
            return set()
        if changes and record:
            record(applied, 'اعمال شد' if applied else 'تأیید نشد و اعمال نشد')
        coder.abs_fnames.update(map(str, applied))
        if applied:
            coder.io.tool_output(f'Applied {len(applied)} file(s). See .ai/CHANGES.md')
        return {coder.get_rel_fname(str(p)) for p in applied}

    Coder.apply_updates = apply_updates
