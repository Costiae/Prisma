"""Offline review player. Its sole stage input is the compiler's review timeline."""

import base64
import json
import re
from pathlib import Path

from .palette import css_vars, validate_palette
from .renpy import project_resolution

TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
         '.ogg': 'audio/ogg', '.opus': 'audio/ogg', '.mp3': 'audio/mpeg', '.wav': 'audio/wav',
         '.flac': 'audio/flac', '.ttf': 'font/ttf', '.otf': 'font/otf', '.ttc': 'font/collection'}
HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')


def validate_player(options, report):
    """The shell accepts declarative data only, never work-local HTML or code."""
    if not isinstance(options, dict) or type(options.get('version')) is not int or options.get('version') != 1:
        raise ValueError('expected player v1 object')
    if options.keys() - {'version', 'actors', 'music', 'backgrounds', 'scenes', 'lines',
                         'cover', 'highlights', 'titleBreak', 'accent', 'palette'}:
        raise ValueError('invalid player v1 options')
    if 'accent' in options and (not isinstance(options['accent'], str) or not HEX_COLOR.fullmatch(options['accent'])):
        raise ValueError('expected player accent hex color #RRGGBB')
    if 'palette' in options:
        validate_palette(options['palette'], 'player palette')
    for group in ('actors', 'music', 'backgrounds', 'scenes'):
        labels = options.get(group, {})
        if not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values()):
            raise ValueError(f'expected string labels for {group}')
    lines = options.get('lines', {})
    if not isinstance(lines, dict):
        raise ValueError('expected player lines keyed by line ID')
    ids = {line['id'] for line in report['timeline']}
    if 'cover' in options and (not isinstance(options['cover'], str) or options['cover'] not in ids):
        raise ValueError('expected player cover line ID')
    if 'titleBreak' in options and (type(options['titleBreak']) is not int or options['titleBreak'] < 1):
        raise ValueError('expected positive player titleBreak')
    highlights = options.get('highlights', {})
    if (not isinstance(highlights, dict) or highlights.keys() - ids
            or not all(isinstance(v, str) and v.strip() for v in highlights.values())):
        raise ValueError('expected player highlights keyed by line ID')
    if unknown := lines.keys() - ids:
        raise ValueError(f'unknown player line: {sorted(unknown)[0]}')
    for ident, settings in lines.items():
        if (not isinstance(settings, dict)
                or settings.keys() - {'alternate', 'alternateSpeaker', 'center', 'particles', 'event', 'thought', 'fadeMs'}
                or any(type(settings.get(k, False)) is not bool for k in ('center', 'event', 'thought'))
                or any(not isinstance(settings.get(k, ''), str) for k in ('alternate', 'alternateSpeaker'))
                or type(settings.get('fadeMs', 0)) is not int or not 0 <= settings.get('fadeMs', 0) <= 5000
                or type(settings.get('particles', 0)) is not int or settings.get('particles', 0) not in (0, 1, 2)):
            raise ValueError(f'invalid player settings for {ident}')
    return options


def write_player(path, title, project_id, report, files, config, *, audio_root=None):
    template = Path(__file__).with_name('player.html').read_text(encoding='utf-8')
    template = template.replace('/*palette.css*/', css_vars(config))
    for part in ('shell.css', 'inspector.css', 'reader.js', 'inspector.js', 'home.js', 'mixer.js', 'staging.js'):
        template = template.replace('/*' + part + '*/', Path(__file__).with_name(part).read_text(encoding='utf-8'))
    payload = dict(title=title, project=project_id, size=project_resolution(config),
                   lines=report['timeline'], catalog=config.get('_catalog', {'items': []}),
                   player=config.get('player', {}), media={})
    if audio_root is not None:
        # The bundled player and work/ travel together. Standalone previews still inline everything.
        from urllib.parse import quote
        template = template.replace('media-src data: blob:', 'media-src data: blob: file:')
    for name, source in files.items():
        mime = TYPES[Path(name).suffix]
        if audio_root is not None and mime.startswith('audio/'):
            payload['media'][name] = 'work/' + quote(source.relative_to(audio_root).as_posix())
            continue
        if mime.startswith('font/'):
            payload['font'] = name
        payload['media'][name] = 'data:' + mime + ';base64,' + base64.b64encode(source.read_bytes()).decode()
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    path.write_text(template.replace('__PRISMA_DATA__', data.replace('<', r'\u003c')), encoding='utf-8', newline='\n')
