"""File-based Agent runs, independent of the Studio catalog and model backends."""

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

PUBLIC = ('source', 'references', 'scenario', 'direction', 'assets', 'game', 'exports')
PRIVATE = ('.prisma/decisions', '.prisma/history', '.prisma/runs')
BUCKETS = ('scripts', 'intermediate', 'candidates', 'review', 'logs', 'tmp', 'cache')
RUN_ID = re.compile('[0-9a-f]{16}')


def now():
    return datetime.now(timezone.utc).isoformat()


def record(kind, **fields):
    return dict(kind=kind, schema_version=1, id=uuid4().hex[:16], created=now(), **fields)


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or (getattr(info, 'st_file_attributes', 0) or 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def child(root, name):
    """Reject links, junctions and traversal before accessing a managed path."""
    path = Path(name)
    if (path.anchor or not path.parts or ':' in str(path) or '\0' in str(path)
            or any(part.endswith((' ', '.')) for part in path.parts)):
        raise ValueError(f'unsafe project path: {name}')
    current = root
    for part in path.parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if _linked(info) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
            raise ValueError(f'linked path: {current}')
    if not current.resolve().is_relative_to(root):
        raise ValueError(f'outside project: {name}')
    return current


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix='.part') as f:
        temp = Path(f.name)
    try:
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _read(path, kind):
    data = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(data, dict) or data.get('kind') != kind or data.get('schema_version') != 1
            or not RUN_ID.fullmatch(str(data.get('id', '')))):
        raise ValueError(f'invalid {kind} manifest: {path}')
    return data


def _digest(path):
    with path.open('rb') as f:
        return dict(size=os.fstat(f.fileno()).st_size, sha256=hashlib.file_digest(f, 'sha256').hexdigest())


def _walk(root, *, skip_runs=False, project=False):
    """Never descend through filesystem aliases. Paths come from disk, not manifests."""
    def visit(folder):
        for path in sorted(folder.iterdir()):
            key = path.relative_to(root).as_posix()
            if (key == '.git' and (skip_runs or project)) or (skip_runs and key == '.prisma/runs'):
                continue
            info = path.lstat()
            if _linked(info):
                yield key, None
            elif stat.S_ISDIR(info.st_mode):
                yield from visit(path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                yield key, info
            else:
                yield key, None
    yield from visit(root)


def _snapshot(root):
    return {name: [info.st_size, info.st_mtime_ns] if info else None
            for name, info in _walk(root, skip_runs=True)
            if not name.startswith('.prisma/history/') and name != '.prisma/lock'}


def _changes(before, after):
    return {key: 'added' if key not in before else 'removed' if key not in after else 'modified'
            for key in sorted(before.keys() | after.keys())
            if key not in before or key not in after or before[key] != after[key]}


class Work:
    @classmethod
    def init(cls, directory, *, project_id=None):
        root = Path(directory).absolute()
        if root.exists() and (_linked(root.lstat()) or not root.is_dir() or any(root.iterdir())):
            raise ValueError('choose a new or empty project directory')
        root.mkdir(parents=True, exist_ok=True)
        root = root.resolve()
        (root / '.prisma').mkdir()
        for name in PUBLIC + PRIVATE:
            child(root, name).mkdir()
        project = record('agent-project')
        if project_id:
            project['id'] = project_id
        _write(root / '.prisma/project.json', project)
        return cls(root)

    def __init__(self, directory):
        root = Path(directory).absolute()
        if _linked(root.lstat()):
            raise ValueError('linked project directory')
        self.root = root.resolve(strict=True)
        self.project = _read(child(self.root, '.prisma/project.json'), 'agent-project')

    @contextmanager
    def locked(self):
        # OS locks are released on exit, including a crashed CLI or service.
        with child(self.root, '.prisma/lock').open('a+b') as f:
            try:
                if os.name == 'nt':
                    import msvcrt
                    if not f.tell():
                        f.write(b'\0')
                        f.flush()
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError('agent project busy, retry shortly') from exc
            yield

    def folder(self, ident):
        if not isinstance(ident, str) or not RUN_ID.fullmatch(ident):
            raise ValueError('invalid run ID')
        return child(self.root, f'.prisma/runs/{ident}')

    def load(self, ident):
        data = _read(child(self.folder(ident), 'manifest.json'), 'agent-run')
        if (data.get('state') not in ('running', 'done', 'failed')
                or not isinstance(data.get('inputs'), list) or not isinstance(data.get('steps'), list)
                or not isinstance(data.get('baseline' if data.get('state') == 'running' else 'files'), dict)):
            raise ValueError(f'invalid agent run: {ident}')
        if data['id'] != ident or data.get('project_id') != self.project['id']:
            raise ValueError('run does not belong to this project')
        return data

    def _all(self):
        for path in sorted(child(self.root, '.prisma/runs').iterdir()):
            if RUN_ID.fullmatch(path.name):
                yield self.load(path.name)

    def _cleaned(self):
        # A file recreated at the same path after cleanup is a new, unregistered file.
        names = set()
        history = child(self.root, '.prisma/history')
        for path in history.glob('cleanup-*.json'):
            receipt = _read(child(history, path.name), 'agent-cleanup')
            if receipt.get('project_id') != self.project['id']:
                raise ValueError('cleanup receipt belongs to another project')
            names.update(receipt['removed'])
        return names

    def _active(self, ident):
        run = self.load(ident)
        if run['state'] != 'running':
            raise ValueError('run already closed')
        return run

    def _info(self, run):
        ident = run['id']
        base = self.folder(ident)
        env = dict(PRISMA_PROJECT=str(self.root), PRISMA_RUN=ident,
                   PYTHONDONTWRITEBYTECODE='1', XDG_CACHE_HOME=str(base / 'cache'),
                   **{key: str(base / 'tmp') for key in ('TMP', 'TEMP', 'TMPDIR')})
        return dict(id=ident, project_id=self.project['id'], state=run['state'], directory=str(base),
                    cwd=str(base / 'intermediate'), env=env, buckets=list(BUCKETS))

    def start(self, inputs=()):
        with self.locked():
            run = record('agent-run', project_id=self.project['id'], state='running',
                         inputs=[self.input(child(self.root, name)) for name in inputs],
                         python=sys.version.split()[0], steps=[], baseline=_snapshot(self.root))
            base = self.folder(run['id'])
            base.mkdir()
            for name in BUCKETS:
                (base / name).mkdir()
            _write(base / 'manifest.json', run)
            return self._info(run)

    def input(self, path):
        resolved = path.resolve(strict=True)
        if resolved.is_relative_to(self.root):
            return dict(path=resolved.relative_to(self.root).as_posix(), **_digest(resolved))
        # CLI may read an external file. Do not persist a machine-specific path.
        return dict(external=resolved.name, **_digest(resolved))

    @contextmanager
    def step(self, ident, operation, inputs, options):
        with self.locked():
            run = self._active(ident)
            step = dict(operation=operation, started=now(), options=options,
                        inputs={key: self.input(path) for key, path in inputs.items() if path})
            run['steps'].append(step)
            manifest = child(self.folder(ident), 'manifest.json')
            _write(manifest, run)
            try:
                yield step
                step['state'] = 'done'
            except BaseException:
                step['state'] = 'failed'
                raise
            finally:
                step['ended'] = now()
                _write(manifest, run)

    def finish(self, ident, *, failed=False):
        with self.locked():
            run = self._active(ident)
            base = self.folder(ident)
            files = {}
            unexpected = []
            for name, info in _walk(base):
                if name == 'manifest.json':
                    continue
                if not info or name.split('/')[0] not in BUCKETS:
                    unexpected.append(name)
                    continue
                files[name] = _digest(child(base, name))
            changes = _changes(run.pop('baseline'), _snapshot(self.root))
            run.update(state='failed' if failed else 'done', ended=now(), files=files,
                       outside_run=changes, unexpected=unexpected)
            _write(child(base, 'manifest.json'), run)
            return dict(id=ident, state=run['state'], outside_run=changes, unexpected=unexpected,
                        files=len(files), bytes=sum(item['size'] for item in files.values()))

    def inspect(self, mode='status', ident=None):
        if ident:
            data = self.load(ident)
            if data['state'] == 'running':
                data['outside_run'] = _changes(data.pop('baseline'), _snapshot(self.root))
            return data
        runs = list(self._all())
        summary = dict(root=str(self.root), project_id=self.project['id'], runs=len(runs),
                       active=[run['id'] for run in runs if run['state'] == 'running'])
        if mode == 'runs':
            summary['items'] = sorted(
                ({key: run.get(key) for key in ('id', 'created', 'ended', 'state')} for run in runs),
                key=lambda row: row['created'], reverse=True)
            return summary
        known = {r['id']: r for r in runs}
        sizes, unknown, links = {}, [], []
        cleaned = self._cleaned()
        changed = []
        for name, info in _walk(self.root, project=True):
            if not info:
                links.append(name)
                continue
            top = name.split('/')[0]
            sizes[top] = sizes.get(top, 0) + info.st_size
            if top in PUBLIC or top == '.git' or name in ('.prisma/project.json', '.prisma/lock'):
                continue
            if name.startswith(('.prisma/history/', '.prisma/decisions/')):
                continue
            if name.startswith('.prisma/runs/'):
                key, _, rest = name.removeprefix('.prisma/runs/').partition('/')
                run = known.get(key)
                if run and (rest == 'manifest.json'
                            or run['state'] == 'running' and rest.split('/')[0] in BUCKETS):
                    continue
                if run and name not in cleaned and rest in run.get('files', {}):
                    if mode == 'inspect' and _digest(child(self.root, name)) != run['files'][rest]:
                        changed.append(name)
                    continue
            unknown.append(name)
        summary.update(bytes=sum(sizes.values()), by_directory=sizes, untracked_count=len(unknown), linked=links)
        if mode == 'inspect':
            summary.update(untracked=unknown, modified_after_finish=changed)
        return summary

    def clean(self, apply=None, *, intermediate=False):
        """Only remove a verified subset of the closed-run inventory. Never recurse-delete."""
        with self.locked():
            runs = list(self._all())
            active = [r['id'] for r in runs if r['state'] not in ('done', 'failed')]
            if active:
                raise ValueError(f'finish active runs first: {active}')
            cleaned = self._cleaned()
            refs = set()
            for run in runs:
                refs.update(i.get('path') for i in run['inputs'])
                for step in run['steps']:
                    refs.update(i.get('path') for i in step['inputs'].values())
            # Windows paths can differ only in case or separator.
            refs = {os.path.normcase(key) for key in refs if key}
            allowed = {'tmp', 'cache'} | ({'intermediate'} if intermediate else set())
            files, kept = [], []
            for run in runs:
                base = self.folder(run['id'])
                for name, info in _walk(base):
                    if name.split('/')[0] not in allowed:
                        continue
                    key = f".prisma/runs/{run['id']}/{name}"
                    saved = run['files'].get(name)
                    if not info:
                        reason = 'link_or_special_file'
                    elif not saved or key in cleaned:
                        reason = 'unregistered'
                    elif os.path.normcase(key) in refs:
                        reason = 'referenced'
                    elif _digest(child(base, name)) != saved:
                        reason = 'changed'
                    else:
                        files.append(dict(path=key, **saved))
                        continue
                    kept.append(dict(path=key, reason=reason))
            plan = dict(project_id=self.project['id'], files=files, kept=kept, intermediate=intermediate,
                        bytes=sum(f['size'] for f in files))
            token = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
            if apply is None:
                return dict(plan, dry_run=True, token=token)
            if apply != token:
                raise ValueError('cleanup plan changed, preview again')
            receipt = record('agent-cleanup', **plan, removed=[], state='started')
            history = child(self.root, f".prisma/history/cleanup-{receipt['id']}.json")
            _write(history, receipt)
            try:
                for item in files:
                    target = child(self.root, item['path'])
                    if _digest(target)['sha256'] != item['sha256']:
                        raise ValueError('file changed while cleaning')
                    target.unlink()
                    receipt['removed'].append(item['path'])
                receipt['state'] = 'done'
            except BaseException:
                receipt['state'] = 'failed'
                raise
            finally:
                _write(history, receipt)
            return dict(plan, dry_run=False, receipt=receipt['id'])
