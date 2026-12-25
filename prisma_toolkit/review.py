"""Review a linear Scenario using the compiler's validated source and asset maps."""


def voice_matches(generation, ident, speaker, text):
    """Imported files can lack provenance. Only reject known conflicts."""
    expected = dict(media_role='voice', line_id=ident, character=speaker, source_text=text)
    return speaker is not None and all(generation.get(k, v) == v for k, v in expected.items())


def voice_issues(points, generations):
    for point in points:
        for command in point['cues']:
            name = command.get('voice')
            if name and not voice_matches(generations.get(name, {}), point['id'], point['speaker'], point['text']):
                yield {'id': point['id'], 'file': name, 'code': 'voice_source_mismatch'}


def _timeline(points, assets):
    # Background, sprites and music survive jumps. Only voice and SFX start per line.
    background = music = None
    actors = {}
    for p in points:
        voice, sounds = None, []
        for command in p['cues']:
            action, value = next(iter(command.items()))
            if action == 'background':
                background = value
            elif action == 'show':
                actors[value['actor']] = value['file'] if 'file' in value else value
            elif action == 'hide':
                actors.pop(value)
            elif action == 'music':
                music = value
            elif action == 'voice':
                voice = value
            elif action == 'sound':
                sounds.append(value)
        music_file = music['file'] if isinstance(music, dict) else music
        names = [background, music_file, voice, *sounds]
        for pose in actors.values():
            if isinstance(pose, str):
                names.append(pose)
            else:
                names.extend(layer['file'] for layer in pose['layers'])
        yield {**p, 'background': background, 'actors': actors.copy(), 'music': music,
               'voice': voice, 'sounds': sounds,
               'files': {name: assets[name] for name in names if name}}


def _baseline(before):
    if (not isinstance(before, dict) or before.get('version') != 1
            or not isinstance(before.get('timeline'), list) or before.get('lines') != len(before['timeline'])):
        raise ValueError('expected a complete v1 review with timeline')
    rows = {}
    for row in before['timeline']:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str) or row['id'] in rows
                or not isinstance(row.get('files'), dict) or not isinstance(row.get('voice'), (str, type(None)))):
            raise ValueError('invalid or duplicate line in review timeline')
        rows[row['id']] = row
    return rows


def review(points, assets, before=None, *, changes_only=False, generations=None):
    """Compare by line ID and packaged content, ignoring shifts in source line numbers."""
    rows = list(_timeline(points, assets))
    issues = list(voice_issues(points, generations or {}))
    result = {'version': 1, 'lines': len(rows), 'issues': issues}
    if not changes_only:
        result['timeline'] = rows
    if before is None:
        if changes_only:
            raise ValueError('changes_only requires a previous review')
        return result

    old = _baseline(before)
    current = {r['id'] for r in rows}
    common = iter(ident for ident in old if ident in current)
    conflicts = {issue['id'] for issue in issues}
    changes = []
    for row in rows:
        ident = row['id']
        if ident not in old:
            changes.append({'id': ident, 'kind': 'added', 'after': row})
            continue
        prev = old[ident]
        fields = [k for k in row if k not in ('script_line', 'index') and row[k] != prev.get(k)]
        if next(common) != ident:
            fields.append('index')
        if not fields:
            continue
        changes.append({'id': ident, 'kind': 'edited', 'scene': row['scene'],
                        'before': {k: prev.get(k) for k in fields}, 'after': {k: row[k] for k in fields}})
        if (ident not in conflicts and row['voice'] and prev.get('voice') and ('text' in fields or 'speaker' in fields)
                and row['files'][row['voice']] == prev['files'].get(prev['voice'])):
            issues.append({'id': ident, 'file': row['voice'], 'code': 'voice_unchanged_after_edit'})
    for ident, row in old.items():
        if ident not in current:
            changes.append({'id': ident, 'kind': 'removed', 'before': row})
    result['changes'] = changes
    return result
