"""One work-local entry point for reproducible review, playback and transfer."""

import json
import tempfile
from pathlib import Path

from .image_catalog import image_catalog
from .palette import validate_palette
from .presentation import IMAGE_TYPES, prepare, validate_layers
from .renpy import build_project, render_script
from .review import review
from .scenario import parse_scenario, read_mapping
from .transfer import IDENTITY, member, verify, write_pack
from .workspace import child
from .web import validate_player, write_player

DEFAULT_SPEC = 'direction/edition.json'
TARGETS = ('check', 'assets', 'web', 'renpy', 'both', 'pack', 'portable', 'verify', 'voices', 'voice-data')
FIELDS = {'version', 'scenario', 'title', 'cues', 'media', 'font', 'cast', 'style',
          'hide_viewpoint', 'include', 'handoff', 'resolution', 'player', 'images', 'palette'}


def compile_edition(work, spec, step, *, target="check"):
    inputs = step['inputs']
    seen = {}

    def source(name):
        path = member(work.root, name)
        if name not in inputs:
            for prefix in (path.relative_to(work.root), *path.relative_to(work.root).parents):
                key = prefix.as_posix().casefold()
                if seen.setdefault(key, prefix) != prefix:
                    raise ValueError(f'case collision: {prefix} and {seen[key]}')
            inputs[name] = work.input(path)
        return path

    source(IDENTITY)
    doc = read_mapping(source(spec))
    if doc.get('version') != 1 or 'scenario' not in doc or doc.keys() - FIELDS:
        raise ValueError(f'expected v1 edition with scenario, unknown keys: {sorted(doc.keys() - FIELDS)}')
    scenes = parse_scenario(source(doc['scenario']).read_text(encoding='utf-8-sig'))
    cues = read_mapping(source(doc['cues'])) if 'cues' in doc else {}
    title = doc.get('title', scenes[0].chapter)
    if not isinstance(title, str) or not title.strip():
        raise ValueError('expected a non-empty edition title')
    if 'handoff' in doc:
        source(doc['handoff'])
    extra = doc.get('include', [])
    if not isinstance(extra, list):
        raise ValueError('include must be a list of files')
    for name in extra:
        source(name)
    media = doc.get('media')
    if media is not None and (not isinstance(media, str) or not media):
        raise ValueError('media must be a relative folder')

    sources, labels = {}, {}

    def resolve(value):
        path = source(f'{media}/{value}' if media else value)
        if Path(value).suffix.lower() in IMAGE_TYPES:
            sources[value] = path
        return path

    images = doc.get('images', [])
    if not isinstance(images, list):
        raise ValueError('images must be a list of media paths')
    for image in images:
        if not isinstance(image, str) or Path(image).suffix.lower() not in IMAGE_TYPES:
            raise ValueError('expected a registered image path')
        resolve(image)

    cast = doc.get('cast', {})
    if not isinstance(cast, dict):
        raise ValueError('expected a cast object')
    style = doc.get('style', 'verbatim')
    hide = doc.get('hide_viewpoint', False)

    def record_pose(pose, context):
        # The next editor may need dormant expressions and poses hidden by the camera.
        if not pose['actor'].strip():
            raise ValueError(f'{context}: invalid actor')
        if pose.keys() == {'actor', 'file'}:
            names = [pose['file']]
        else:
            validate_layers(pose, context)
            names = [layer['file'] for layer in pose['layers']]
        for name in names:
            if not isinstance(name, str) or Path(name).suffix.lower() not in IMAGE_TYPES:
                raise ValueError(f'{context}: expected an image path')
            resolve(name)

    prepared, bindings = prepare(scenes, cues, cast=cast, style=style, hide_viewpoint=hide,
                                 record_pose=record_pose, expression_labels=labels)
    points, assets = [], {}
    font = source(doc['font']) if 'font' in doc else None
    script, files = render_script(prepared, bindings, work.root, font, project_title=title,
                                  asset_resolver=resolve, source_map=points, asset_map=assets,
                                  config=doc, resolve_font=False)
    report = review(points, assets)
    if 'palette' in doc:
        validate_palette(doc['palette'], 'edition palette')
    if 'player' in doc:
        doc['player'] = validate_player(read_mapping(source(doc['player'])), report)
    if target in ('assets', 'web', 'both'):
        web_files = files.copy()
        catalog = image_catalog(doc, report, labels, sources, web_files, complete=target == 'assets')
        doc['_catalog'] = catalog
        if target == 'assets':
            files = web_files
    return doc, title, report, script, files


def run_edition(work, target='check', spec=DEFAULT_SPEC, run_id=None, *, voices=None, summary=None, next_action=None):
    if target not in TARGETS:
        raise ValueError('unknown edition target')
    if target == 'portable':
        from .portable import package
        return package(work, spec, voices, run_id=run_id, summary=summary, next_action=next_action)
    if any(value is not None for value in (voices, summary, next_action)):
        raise ValueError('voices, summary and next require the portable target')
    if target == 'verify':
        with work.locked():
            return verify(work)
    if target in ('voices', 'voice-data'):
        from .voice_lab import build_lab
        return build_lab(work, target, spec, run_id)
    ident = run_id or work.start()['id']
    try:
        with work.step(ident, 'edition', {}, {'target': target}) as step:
            doc, title, report, script, files = compile_edition(work, spec, step, target=target)
            run_folder = work.folder(ident)
            bucket = child(run_folder, 'review' if target == 'check' else 'candidates')
            output = child(bucket, f'edition-{target}')
            if output.exists():
                raise ValueError(f'output already exists: {output}')
            with tempfile.TemporaryDirectory(dir=bucket) as temp:
                staging = Path(temp) / 'edition'
                staging.mkdir()
                (staging / 'review.json').write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
                if target in ('renpy', 'both'):
                    build_project(staging / 'renpy', script, files, config=doc)
                if target == 'assets':
                    (staging / 'assets.json').write_text(
                        json.dumps(doc['_catalog'], ensure_ascii=False, indent=2), encoding='utf-8')
                if target in ('web', 'both', 'assets'):
                    write_player(staging / 'index.html', title, work.project['id'], report, files, doc)
                if target == 'pack':
                    write_pack(staging / 'edition.zip', work, spec, step['inputs'])
                staging.rename(output)
            step['output'] = output.relative_to(work.root).as_posix()
            result = dict(run_id=ident, output=str(output), title=title, lines=report['lines'],
                          issues=report['issues'], handoff=doc.get('handoff'), inputs=list(step['inputs']))
    except BaseException:
        if not run_id:
            work.finish(ident, failed=True)
        raise
    if not run_id:
        result['run'] = work.finish(ident)
    return result
