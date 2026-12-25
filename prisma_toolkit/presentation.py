"""Optional authoring conventions. Lower to ordinary Scenario and cues before export."""

from dataclasses import replace

from .scenario import LINE_CUES, resolve_cues


IMAGE_TYPES = frozenset({".png", ".jpg", ".jpeg", ".webp"})


def validate_layers(value, context):
    """Validate a complete pose. Coordinates inside the sprite are in source pixels."""
    if not {"actor", "size", "layers"} <= value.keys() <= {"actor", "size", "layers", "pos", "height"}:
        raise ValueError(f"{context}: show requires actor and file, or actor, size and layers")
    size = value["size"]
    if (not isinstance(size, list) or len(size) != 2
            or not all(type(n) is int and 1 <= n <= 8192 for n in size)):
        raise ValueError(f"{context}: invalid portrait size")
    pos, scale = value.get("pos", [0.5, 0]), value.get("height", 1)
    if (not isinstance(pos, list) or len(pos) != 2
            or not all(type(n) in (int, float) and 0 <= n <= 1 for n in pos)
            or type(scale) not in (int, float) or not 0.01 <= scale <= 4):
        raise ValueError(f"{context}: invalid portrait placement")
    if not isinstance(value["layers"], list) or not value["layers"]:
        raise ValueError(f"{context}: expected non-empty portrait layers")
    for layer in value["layers"]:
        if not isinstance(layer, dict) or set(layer) != {"file", "at"}:
            raise ValueError(f"{context}: each layer requires file and at")
        at = layer["at"]
        if (not isinstance(at, list) or len(at) != 2
                or not all(type(n) is int and 0 <= n < limit for n, limit in zip(at, size))):
            raise ValueError(f"{context}: invalid layer offset")
    return size, pos, scale


def named_pose(cast, cue):
    """A named expression replaces only the variable layers of the master pose."""
    if not isinstance(cue, dict) or 'expression' not in cue:
        return cue
    if not {'actor', 'expression'} <= cue.keys() <= {'actor', 'expression', 'pos', 'height'}:
        raise ValueError('named show requires actor, expression and optional pos/height')
    actor, tag = cue['actor'], cue['expression']
    if not isinstance(actor, str) or actor not in cast or not isinstance(tag, str):
        raise ValueError(f'unknown actor or expression: {actor!r}, {tag!r}')
    profile = cast[actor]
    options = profile.get('expressions', {})
    if tag not in options:
        raise ValueError(f'unknown expression {actor}.{tag}')
    pose = {k: profile[k] for k in ('size', 'pos', 'height') if k in profile}
    pose.update({k: v for k, v in cue.items() if k != 'expression'})
    return dict(pose, layers=profile.get('layers', []) + options[tag])


def _display(line, cast, style):
    speaker = line.speaker
    name = cast.get(speaker, {}).get('name', speaker)
    if style == 'verbatim':
        return replace(line, speaker=name)
    text = line.text
    thought = line.direction == 'thought'
    if thought or not speaker:
        if (text[0], text[-1]) in [('（', '）'), ('《', '》')]:
            text = text[1:-1]
        if not speaker or speaker == line.viewpoint:
            return replace(line, speaker=None, text=text)
        text = '（' + text + '）'
    elif not (text.startswith('「') and text.endswith('」')):
        text = '「' + text + '」'
    return replace(line, speaker=name, text=text)


def prepare(scenes, cues, *, cast=None, style='verbatim', hide_viewpoint=False, record_pose=None, expression_labels=None):
    """Keep the author's intended poses even while the camera hides one actor."""
    if style not in ('verbatim', 'ja') or type(hide_viewpoint) is not bool:
        raise ValueError('expected style ja/verbatim and boolean hide_viewpoint')
    if cast is None:
        cast = {}
    if not isinstance(cast, dict):
        raise ValueError('cast must be an object')
    for actor, profile in cast.items():
        if (not actor.strip() or not isinstance(profile, dict)
                or profile.keys() - {'name', 'size', 'layers', 'expressions', 'pos', 'height'}
                or not isinstance(profile.get('name', actor), str) or not profile.get('name', actor).strip()
                or not isinstance(profile.get('layers', []), list)
                or not isinstance(profile.get('expressions', {}), dict)
                or any(not tag.strip() or not isinstance(layers, list)
                       for tag, layers in profile.get('expressions', {}).items())):
            raise ValueError(f'invalid cast profile: {actor}')
        if record_pose:
            for tag in profile.get('expressions', {}):
                record_pose(named_pose(cast, {'actor': actor, 'expression': tag}), f'{actor}.{tag}')
    positions = resolve_cues(scenes, cues)
    desired, visible, bindings, active_tags = {}, {}, {}, {}
    result = []
    for scene in scenes:
        lines = []
        for i, line in enumerate(scene.lines, 1):
            lines.append(_display(line, cast, style))
            actions = positions[scene.id].get(str(i), [])
            if not isinstance(actions, list):
                raise ValueError(f'{line.id}: expected a cue list')
            commands = []
            for command in actions:
                if not isinstance(command, dict) or len(command) != 1:
                    raise ValueError(f'{line.id}: expected one action per cue')
                if 'show' in command:
                    pose = named_pose(cast, command['show'])
                    if not isinstance(pose, dict) or not isinstance(pose.get('actor'), str):
                        raise ValueError(f'{line.id}: invalid show')
                    if hide_viewpoint and record_pose:
                        record_pose(pose, line.id)
                    actor = pose['actor']
                    if 'expression' in command['show']:
                        active_tags[actor] = command['show']['expression']
                    else:
                        active_tags.pop(actor, None)
                    desired[actor] = pose
                    command = {'show': pose}
                elif 'hide' in command:
                    actor = command['hide']
                    if not isinstance(actor, str) or actor not in desired:
                        raise ValueError(f'{line.id}: cannot hide absent actor')
                    del desired[actor]
                    active_tags.pop(actor, None)
                if not hide_viewpoint or not ('show' in command or 'hide' in command):
                    commands.append(command)
            if hide_viewpoint:
                current = {k: v for k, v in desired.items() if k != line.viewpoint}
                commands.extend({'hide': k} for k in visible if k not in current)
                commands.extend({'show': v} for k, v in current.items() if visible.get(k) != v)
                visible = current
            if expression_labels is not None and active_tags:
                expression_labels[line.id] = active_tags.copy()
            if commands:
                bindings[line.id] = commands
        result.append(replace(scene, lines=lines))
    return result, {LINE_CUES: bindings}
