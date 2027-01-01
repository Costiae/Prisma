"""Carry one editable Prisma work between computers. Python 3.11+, standard library."""
import argparse
import html
import json
import os
from pathlib import Path
import shutil
from string import Template
import sys
import tempfile
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

from .edition import DEFAULT_SPEC, compile_edition, run_edition
from .palette import css_vars
from .scenario import read_mapping
from .transfer import member, verify
from .web import write_player
from .workspace import Work, child
from .transport import (ENTRY, STATE, TASKS, NEEDS, RECEIPT, changes, digest, different, encode,
                        parse, read_project, relation, restore, revision, write_bundle)

ROOT = Path(__file__).resolve().parents[1]
# A repository keeps launcher templates separate from its own README and agent instructions.
BUNDLE = ROOT/'prisma_toolkit'/'bundle'
if not BUNDLE.is_dir():
    BUNDLE = ROOT
KIT = ('go.py', 'start.template', 'AGENTS.md', 'README.md', 'kit-files.txt')
AUTO = ('assets', 'direction', 'scenario', 'reviews', '.prisma/decisions')
EXT = set('.md .txt .json .jsonl .csv .yaml .yml .toml .rpy .srt .vtt .png .jpg .jpeg .webp .avif .psd .kra '
          '.wav .mp3 .flac .ogg .opus .m4a .mp4 .webm .ttf .otf .ttc'.split())


def discover(root):
    """Extra working material. Never traverse caches, exports, model stores or linked trees."""
    found = {}
    for folder in AUTO:
        start = child(root, folder)
        if not start.exists():
            continue
        if not start.is_dir():
            raise ValueError('需要目录 ' + folder)

        def fail(err):
            raise err
        for path, dirs, files in os.walk(start, onerror=fail):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for d in dirs:
                child(root, (Path(path)/d).relative_to(root))
            for f in files:
                rel = (Path(path)/f).relative_to(root).as_posix()
                if (f.startswith('.') or Path(f).suffix.lower() not in EXT or
                        Path(f).stem.lower() in {'credentials', 'secrets', 'tokens', 'auth'}):
                    continue
                p = child(root, rel)
                if not p.is_file():
                    raise ValueError('无效输入 ' + rel)
                found['work/'+rel] = p
    return found


def read_note(work, doc):
    if doc.get('handoff'):
        return member(work.root, doc['handoff']).read_text('utf-8-sig').strip()
    return ''


def tasks(work):
    path = child(work.root, '.prisma/tasks.json')
    data = read_mapping(path) if path.exists() else {'version': 1, 'items': []}
    if data.get('version') != 1 or not isinstance(data.get('items'), list):
        raise ValueError('任务清单格式错误')
    ids = set()
    for item in data['items']:
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id']
                or item['id'] in ids or item.get('status') not in ('todo', 'doing', 'done', 'blocked')
                or not isinstance(item.get('title'), str) or not item['title'].strip()
                or not isinstance(item.get('needs', []), list)
                or not all(isinstance(x, str) for x in item.get('needs', []))):
            raise ValueError('任务 ID、标题、状态或设备要求无效')
        ids.add(item['id'])
    return data


def capabilities(queue):
    tools = {'python': True, 'browser': True, 'ffmpeg': bool(shutil.which('ffmpeg'))}
    result = []
    for t in queue['items']:
        missing = [k for k in t.get('needs', []) if not tools.get(k)]
        status = {'todo': '待办', 'doing': '进行中', 'done': '完成', 'blocked': '阻塞'}[t['status']]
        if missing and t['status'] != 'done':
            status += ' · 待确认 ' + ', '.join(missing)
        result.append(status+'  '+t['title'])
    return result


def collect_voices(work, voices, spec, inputs):
    config = read_mapping(member(work.root, voices))
    if config.get('version') != 1 or config.get('edition') != spec or not config.get('tests'):
        raise ValueError('盲听需引用本工程入口并提供测试项')
    names = [voices]
    if not isinstance(config['tests'], dict) or not isinstance(config.get('methods'), dict):
        raise ValueError('盲听清单格式错误')
    for options in config['tests'].values():
        if not isinstance(options, dict) or set(options) != set(config['methods']):
            raise ValueError('盲听候选不完整')
        names.extend(n for n in options.values() if n != '@edition')
    for name in names:
        inputs[name] = work.input(member(work.root, name))


def landing(doc, state, queue, meta, names):
    def link(name):
        return 'work/'+quote(name, safe='/')
    audio = {'ready': '<a href="listen.html">配音盲听 ↗</a>',
             'pending': '<small>候选录音已携带，盲听页待重建</small>', 'none': ''}
    items = ['〔'+{'todo': '待办', 'doing': '进行中', 'done': '完成', 'blocked': '阻塞'}[i['status']]+'〕'+i['title']
             for i in queue['items']]
    return Template((BUNDLE/'start.template').read_text('utf8')).substitute(
        palette=css_vars(doc),
        title=html.escape(meta['title']), lines=meta['lines'], count=len(names),
        handoff=html.escape(state['next']), stage=html.escape(state['summary']),
        tasks=html.escape('\n'.join(items) or '没有另列的任务'),
        revision=meta['run'], scenario=link(doc['scenario']), spec=link(meta['spec']),
        audio=audio[meta['listening']], checklist=html.escape('\n'.join(sorted(names)))).encode()


def package(work, spec, voices=None, *, base=None, run_id=None, delta=False, summary=None, next_action=None):
    """Build one version in an isolated run, optionally using the received version as a base."""
    if delta and not base:
        raise ValueError('首次打包需先生成完整的 v2 工程')
    run = run_id or work.start()['id']
    try:
        lab = None
        if voices and shutil.which('ffmpeg'):
            lab = run_edition(work, 'voices', voices, run)
        with work.step(run, 'portable', {}, dict(spec=spec, voices=voices, delta=delta)) as step:
            doc, title, report, _, media = compile_edition(work, spec, step, target='web')
            inputs = step['inputs']
            if voices:
                collect_voices(work, voices, spec, inputs)
            if lab:
                lab_step = next(item for item in work.load(run)['steps'] if
                                item.get('output') == Path(lab['output']).relative_to(work.root).as_posix())
                for name, info in lab_step['inputs'].items():
                    if inputs.get(name) != info:
                        raise ValueError('盲听输入发生变化 '+name)
            voice_deps = set(inputs)
            sources = discover(work.root)
            for name, info in inputs.items():
                sources['work/'+name] = member(work.root, name)
            for name, path in sources.items():
                if name[5:] not in inputs:
                    inputs[name[5:]] = work.input(path)
            hashes = {k: v['sha256'] for k, v in inputs.items()}
            queue = tasks(work)
            sources[TASKS] = encode(queue)
            tracked = {'work/'+k: v for k, v in hashes.items()}
            tracked[TASKS] = digest(sources[TASKS])
            note = read_note(work, doc)
            previous = {}
            changed = []
            if base:
                old = {n: h for n, h in base['files'].items() if n.startswith('work/')
                       and n not in (STATE, NEEDS, RECEIPT)}
                changed = different(old, tracked)
                if digest(child(work.root, '.prisma/state.json')) != base['files'][STATE]:
                    raise ValueError('state.json 是生成记录，请用 --next 和 --summary 更新')
                previous = read_mapping(child(work.root, '.prisma/state.json'))
                if (voices, spec) != (base['voices'], base['spec']):
                    changed.append('project.prisma')
            handoff_changed = bool(note and 'work/'+doc['handoff'] in changed)
            if changed and not handoff_changed and not (next_action or '').strip():
                raise ValueError('工程已变动，请更新交接说明，或用 --next 写明下一步。涉及 '+', '.join(changed[:5]))
            next_step = (next_action or (note if handoff_changed else previous.get('next', note))).strip()
            if not next_step:
                raise ValueError('缺少交接说明，请用 --next 写明下一步')
            state = dict(version=1, next=next_step, changed=changed, summary=summary or
                         (f'更新了 {len(changed)} 项工程内容' if changed else previous.get('summary', '首次交接')))
            sources[STATE] = encode(state)
            sources[NEEDS] = encode(dict(version=1, review=['browser'], edit=['Python >=3.11'],
                                         voice_rebuild=['ffmpeg + loudnorm + libmp3lame'] if voices else [],
                                         optional=sorted({n for t in queue['items'] for n in t.get('needs', [])})))
            sources[RECEIPT] = encode(dict(version=1, project_id=work.project['id'], spec=spec,
                                           files={k: v for k, v in hashes.items() if not k.startswith('reviews/')}))
            meta = dict(version=2, kind='prisma-project', project=work.project['id'], title=title,
                        run=run, lines=report['lines'], spec=spec, voices=voices, toolkit='prisma-portable-v2',
                        parent=base['revision'] if base else None,
                        ancestors=base['ancestors']+[base['revision']] if base else [],
                        state=STATE, tasks=TASKS, requirements=NEEDS, listening='none')
            if lab:
                sources['listen.html'] = Path(lab['output'])/'index.html'
                meta['listening'] = 'ready'
            elif voices:
                # Reuse only a verified page built from unchanged edition and voice inputs.
                old_page = work.root.parent/'listen.html'
                if (base and base['listening'] == 'ready' and voices == base['voices']
                        and old_page.is_file() and not old_page.is_symlink()
                        and digest(old_page) == base['files']['listen.html']
                        and all(base['files'].get('work/'+name) == hashes[name] for name in voice_deps)):
                    sources['listen.html'] = old_page
                    meta['listening'] = 'ready'
                else:
                    meta['listening'] = 'pending'
            sources['START.html'] = landing(doc, state, queue, meta, hashes)
            for name in KIT:
                sources[name] = child(BUNDLE, name)
            for name in (BUNDLE/'kit-files.txt').read_text('utf8').splitlines():
                sources[name] = child(ROOT, name)
            bucket = child(work.folder(run), 'candidates')
            output = bucket/('Prisma-'+run+('.delta.prisma' if delta else '.prisma'))
            if output.exists():
                raise ValueError(f'output already exists: {output}')
            with tempfile.TemporaryDirectory(dir=bucket) as tmp:
                player = Path(tmp)/'play.html'
                write_player(player, title, work.project['id'], report, media, doc, audio_root=work.root)
                sources['play.html'] = player
                meta['files'] = {k: tracked[k] if k in tracked else digest(v) for k, v in sources.items()}
                meta['revision'] = revision(meta)
                target = Path(tmp)/'project.zip'
                write_bundle(target, meta, sources, base if delta else None, work.root.parent)
                target.rename(output)
            step['output'] = output.relative_to(work.root).as_posix()
    except BaseException:
        if not run_id:
            work.finish(run, failed=True)
        raise
    result = dict(run_id=run, output=str(output), revision=meta['revision'], listening=meta['listening'],
                  lines=report['lines'], inputs=sorted(hashes))
    if not run_id:
        result['run'] = work.finish(run)
    return result


def dirty(root, base):
    return sorted(set(changes(root, base)) | (discover(root/'work').keys()-base['files'].keys()))


def run(args):
    root = args.project.resolve() if args.project else ROOT
    if args.action == 'restore':
        if not args.archive or not args.to:
            raise ValueError('restore 需要归档路径及 --to 新目录')
        if (root/ENTRY).exists():
            with ZipFile(args.archive) as z:
                if 'delta.json' in z.namelist() and dirty(root, read_project(root)):
                    raise ValueError('基础版本存在改动，保留当前目录。请指定未修改的基础版本。')
        print(restore(args.archive, args.to, root if (root/ENTRY).exists() else None))
        return
    base = read_project(root) if (root/ENTRY).is_file() else None
    old = read_mapping(root/'snapshot.json') if not base and (root/'snapshot.json').is_file() else {}
    data = base or old
    work = Work(root/'work' if data else root)
    spec = args.spec or data.get('spec', DEFAULT_SPEC)
    voices = args.voices or data.get('voices')
    if data and data['project'] != work.project['id']:
        raise ValueError('工程身份不一致')
    if args.action == 'verify':
        with work.locked():
            if base:
                if diff := dirty(root, base):
                    raise ValueError('以下文件新增、缺失或已变动 '+', '.join(diff[:15]))
                print('校验通过，共', len(base['files']), '份文件，含工具、预览、交接记录与工程输入。')
            else:
                print('旧版作品输入校验通过', verify(work)['verified'])
    elif args.action == 'pack':
        result = package(work, spec, voices, base=base, delta=args.delta,
                         summary=args.summary, next_action=args.next)
        if result['listening'] == 'pending':
            print('已保留盲听输入，本机缺少 FFmpeg，需另行生成试听页。', file=sys.stderr)
        print(result['output'])
    elif args.action == 'compare':
        if not base or not args.archive:
            raise ValueError('compare 需要 v2 基础工程和待比较版本')
        if args.archive.is_dir():
            other = read_project(args.archive.resolve())
        else:
            with ZipFile(args.archive) as z:
                other = parse(z.read(ENTRY))
        status = relation(base, other)
        local = dirty(root, base)
        fields = different(base['files'], other['files'])
        result = dict(relation=status, local_changes=local, files=fields,
                      overlapping=sorted(set(fields) & set(local)))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if local or status in ('diverged', 'unrelated'):
            raise SystemExit(3)
    elif args.action == 'preview':
        print(Path(run_edition(work, 'web', spec)['output'])/'index.html')
    else:
        doc = read_mapping(member(work.root, spec))
        print('作品目录', work.root, '\n剧本', doc['scenario'])
        if base:
            state = read_mapping(child(root, STATE))
            print('版本', base['revision'][:12], '\n进度', state['summary'], '\n下一步', state['next'])
            if state['changed']:
                print('上次变更', ', '.join(state['changed'][:8]))
            if diff := dirty(root, base):
                print('本地有变动，预览和说明可能已过期', ', '.join(diff[:8]))
            if voices:
                print('盲听页', base['listening'])
        else:
            print('交接', read_note(work, doc) or '未填写')
        print('本机 Python', sys.version.split()[0], '· FFmpeg', shutil.which('ffmpeg') or '未检测到')
        for line in capabilities(tasks(work)):
            print(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='status',
                        choices=('status', 'verify', 'preview', 'pack', 'compare', 'restore'))
    parser.add_argument('archive', type=Path, nargs='?')
    parser.add_argument('--project', type=Path, help='unpacked project or original work directory')
    parser.add_argument('--spec', help='edition path inside work')
    parser.add_argument('--voices', help='listening spec inside work')
    parser.add_argument('--next', help='next action for the receiving device')
    parser.add_argument('--summary', help='progress since the previous handoff')
    parser.add_argument('--delta', action='store_true', help='package only changes from the received version')
    parser.add_argument('--to', type=Path, help='new destination for restore')
    args = parser.parse_args()
    if args.action != 'pack' and (args.delta or args.next or args.summary or args.voices):
        parser.error('--delta, --next, --summary and --voices require pack')
    if args.archive and args.action not in ('compare', 'restore'):
        parser.error('archive only applies to compare and restore')
    run(args)


def entrypoint():
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except (BadZipFile, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit('Prisma: '+str(error))


if __name__ == '__main__':
    entrypoint()
