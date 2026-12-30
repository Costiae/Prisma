"""Prisma v2. Self-contained ZIP or a forward-only update from an exact base."""
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
from zipfile import ZipInfo, ZipFile, ZIP_DEFLATED, ZIP_STORED

from prisma_toolkit.workspace import child, PRIVATE, PUBLIC
from prisma_toolkit.renpy import reserved_windows_name

ENTRY = 'project.prisma'
RECEIPT = 'work/.prisma/history/transfer.json'
STATE = 'work/.prisma/state.json'
TASKS = 'work/.prisma/tasks.json'
NEEDS = 'work/.prisma/requirements.json'
REQUIRED = {RECEIPT, STATE, TASKS, NEEDS, 'work/.prisma/project.json', 'go.py',
            'START.html', 'play.html', 'AGENTS.md', 'README.md'}
DIRECTORIES = tuple('work/'+d+'/' for d in (*PUBLIC, *PRIVATE, 'reviews'))
BLOCK = 1024 * 1024
COMPRESSED = {'.wav', '.mp3', '.ogg', '.opus', '.flac', '.png', '.jpg', '.jpeg', '.webp', '.zip', '.mp4'}


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+'\n').encode()


def digest(source):
    if isinstance(source, bytes):
        return hashlib.sha256(source).hexdigest()
    with source.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def validate_names(names):
    found, dirs = {}, set()
    for name in names:
        parts = name.split('/')
        if any(not p or p.endswith((' ', '.')) or p.casefold() == '.git' or
               reserved_windows_name(p) or re.search(r'[<>:"|?*\\\x00-\x1f]', p) for p in parts):
            raise ValueError('路径不可移植 ' + name)
        for i in range(1, len(parts)+1):
            prefix = '/'.join(parts[:i])
            key = unicodedata.normalize('NFC', prefix).casefold()
            if found.setdefault(key, prefix) != prefix:
                raise ValueError('路径大小写或 Unicode 冲突 ' + prefix)
            if i < len(parts):
                dirs.add(prefix)
    if dirs.intersection(names):
        raise ValueError('文件与目录同名')


def revision(doc):
    return digest(encode({k: v for k, v in doc.items() if k != 'revision'}))


def parse(raw):
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get('version') != 2 or data.get('kind') != 'prisma-project'
            or data.get('revision') != revision(data)):
        raise ValueError('工程入口版本或摘要异常')
    files = data['files']
    required = REQUIRED | {'work/'+data['spec']}
    if 'transport.py' not in files:
        required.update({'prisma_toolkit/portable.py', 'prisma_toolkit/transport.py'})
    if data.get('voices'):
        required.add('work/'+data['voices'])
    if data.get('listening') == 'ready':
        required.add('listen.html')
    if (not required.issubset(files) or ENTRY in files or 'delta.json' in files
            or not all(re.fullmatch('[a-f0-9]{64}', value) for value in files.values())):
        raise ValueError('工程清单不完整')
    validate_names([*files, ENTRY, 'delta.json'])
    return data


def read_project(root):
    return parse(child(root, ENTRY).read_bytes())


def changes(root, data):
    diff = []
    for name, value in data['files'].items():
        path = child(root, name)
        if not path.is_file() or digest(path) != value:
            diff.append(name)
    return diff


def relation(local, other):
    if local['project'] != other['project']:
        return 'unrelated'
    if local['revision'] == other['revision']:
        return 'identical'
    if local['revision'] in other['ancestors']:
        return 'incoming-newer'
    if other['revision'] in local['ancestors']:
        return 'local-newer'
    return 'diverged'


def different(before, after):
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def store(z, name, src, expected):
    if isinstance(src, bytes):
        z.writestr(name, src)
        return
    method = ZIP_STORED if src.suffix.lower() in COMPRESSED else ZIP_DEFLATED
    info = ZipInfo(name)
    info.compress_type = method
    sha = hashlib.sha256()
    with src.open('rb') as f, z.open(info, 'w', force_zip64=True) as dst:
        while block := f.read(BLOCK):
            sha.update(block)
            dst.write(block)
    if sha.hexdigest() != expected:
        raise ValueError('打包期间文件有变动 ' + name)


def shared_tail(old, new):
    """A text edit changes the player payload but often leaves all media and JS identical."""
    marker = b',"media":{'
    if not old.is_file() or old.stat().st_size < 8192:
        return 0
    with old.open('rb') as a, new.open('rb') as b, \
            mmap.mmap(a.fileno(), 0, access=mmap.ACCESS_READ) as before, \
            mmap.mmap(b.fileno(), 0, access=mmap.ACCESS_READ) as after:
        i, j = before.find(marker), after.find(marker)
        if min(i, j) < 0 or len(before)-i != len(after)-j:
            return 0
        for offset in range(0, len(after)-j, BLOCK):
            if before[i+offset:i+offset+BLOCK] != after[j+offset:j+offset+BLOCK]:
                return 0
        return len(after)-j


def write_bundle(target, doc, sources, base=None, base_dir=None):
    """Delta omits unchanged files. Their exact bytes come from the verified base."""
    parse(encode(doc))
    baseline = base['files'] if base else {}
    with ZipFile(target, 'x', compression=ZIP_DEFLATED, compresslevel=4) as z:
        z.writestr(ENTRY, encode(doc))
        tail = 0
        if not base:
            for directory in DIRECTORIES:
                z.mkdir(directory)
        if base:
            old = child(base_dir, 'play.html')
            if (baseline['play.html'] != doc['files']['play.html'] and old.is_file()
                    and digest(old) == baseline['play.html']):
                tail = shared_tail(old, sources['play.html'])
            z.writestr('delta.json', encode(dict(version=1, base=base['revision'], player_tail=tail)))
        for name, value in doc['files'].items():
            if name == 'play.html' and tail:
                player = sources[name]
                with player.open('rb') as f:
                    z.writestr(name, f.read(player.stat().st_size-tail))
            elif baseline.get(name) != value:
                store(z, name, sources[name], value)


def restore(archive, destination, base_dir=None):
    dest = Path(destination).absolute()
    if os.path.lexists(dest) or not dest.parent.is_dir():
        raise ValueError('请在现有目录下选择一个尚不存在的新目录')
    with ZipFile(archive) as z:
        parts = z.namelist()
        if len(parts) != len(set(parts)) or ENTRY not in parts:
            raise ValueError('工程入口缺失或有重名文件')
        data = parse(z.read(ENTRY))
        baseline = {}
        expected = {ENTRY}
        tail = 0
        if 'delta.json' in parts:
            expected.add('delta.json')
            delta = json.loads(z.read('delta.json'))
            if base_dir is None:
                raise ValueError('增量包需要已解压的基础版本')
            base = read_project(base_dir)
            if (delta.get('version') != 1 or delta.get('base') != base['revision']
                    or data['parent'] != base['revision'] or relation(base, data) != 'incoming-newer'):
                raise ValueError('版本分叉或基础版本不匹配，已停止')
            if changed := changes(base_dir, base):
                raise ValueError('基础版本有本地改动 ' + ', '.join(changed[:10]))
            baseline = base['files']
            tail = delta.get('player_tail', 0)
            if type(tail) is not int or not 0 <= tail <= child(base_dir, 'play.html').stat().st_size:
                raise ValueError('无效的播放器增量')
        else:
            expected.update(set(parts).intersection(DIRECTORIES))
        expected.update(k for k, v in data['files'].items() if baseline.get(k) != v)
        if set(parts) != expected:
            raise ValueError('归档文件与清单不一致')
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            root = Path(tmp).resolve() / 'stage'
            root.mkdir()
            for d in DIRECTORIES:
                (root/d).mkdir(parents=True, exist_ok=True)
            for name, value in data['files'].items():
                path = child(root, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                source = z.open(name) if name in expected else child(base_dir, name).open('rb')
                with source, path.open('xb') as out:
                    shutil.copyfileobj(source, out, BLOCK)
                    if tail and name == 'play.html':
                        with child(base_dir, name).open('rb') as original:
                            original.seek(-tail, os.SEEK_END)
                            shutil.copyfileobj(original, out, BLOCK)
                if digest(path) != value:
                    raise ValueError('还原校验失败 ' + name)
            (root/ENTRY).write_bytes(encode(data))
            if os.path.lexists(dest):
                raise ValueError('目标目录已存在')
            root.rename(dest)
    return dest
