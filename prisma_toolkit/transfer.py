"""Move one editable edition. No archive extraction, credentials, or implicit directory scans."""

import hashlib
import json
from zipfile import ZipFile, ZIP_DEFLATED

from .renpy import reserved_windows_name
from .scenario import read_mapping
from .workspace import PUBLIC, PRIVATE, child

RECEIPT = '.prisma/history/transfer.json'
IDENTITY = '.prisma/project.json'


def member(root, name):
    """Portable references must also be valid on a case-sensitive destination."""
    if not isinstance(name, str) or not name or '\\' in name:
        raise ValueError(f'expected a portable relative path: {name!r}')
    parts = name.split('/')
    if (parts[0] not in PUBLIC and not name.startswith('.prisma/decisions/') and name != IDENTITY
            or any(not p or p in ('.', '..', '.git') or reserved_windows_name(p)
                   or any(c in '<>:"|?*' or ord(c) < 32 for c in p) for p in parts)):
        raise ValueError(f'unsafe or non-portable edition input: {name}')
    path = child(root, name)
    if not path.is_file():
        raise ValueError(f'missing edition input: {name}')
    if path.resolve().relative_to(root).as_posix() != name:
        raise ValueError(f'input path case or spelling differs from disk: {name}')
    return path


def write_pack(output, work, spec, inputs):
    """Hash the bytes copied, and reject a source changed since compilation."""
    receipt = dict(version=1, project_id=work.project['id'], spec=spec, files={})
    with ZipFile(output, 'x', compression=ZIP_DEFLATED, compresslevel=4) as archive:
        for folder in PUBLIC + PRIVATE:
            archive.mkdir(folder + '/')
        for name, info in sorted(inputs.items()):
            path = member(work.root, name)
            with path.open('rb') as source, archive.open(name, 'w', force_zip64=True) as dest:
                digest = hashlib.sha256()
                while block := source.read(1024 * 1024):
                    digest.update(block)
                    dest.write(block)
            if digest.hexdigest() != info['sha256']:
                raise ValueError(f'file changed while packing: {name}')
            receipt['files'][name] = info['sha256']
        archive.writestr(RECEIPT, json.dumps(receipt, ensure_ascii=False, indent=2))


def verify(work):
    """Check the transferred snapshot. New files and local runs are intentionally ignored."""
    receipt = read_mapping(child(work.root, RECEIPT))
    files = receipt.get('files')
    if (receipt.get('version') != 1 or receipt.get('project_id') != work.project['id']
            or not isinstance(files, dict) or IDENTITY not in files
            or not isinstance(receipt.get('spec'), str) or receipt['spec'] not in files):
        raise ValueError('invalid transfer receipt or project identity')
    changed = []
    for name, expected in files.items():
        try:
            actual = work.input(member(work.root, name))['sha256']
        except (OSError, ValueError):
            actual = None
        if actual is None or actual != expected:
            changed.append(name)
    if changed:
        raise ValueError('missing or changed transfer files: ' + ', '.join(changed))
    return dict(project_id=receipt['project_id'], spec=receipt['spec'], verified=len(files))
