"""Source identities for the asset inspector. Camera placement is not a new pose."""

import json
from pathlib import Path

from .presentation import IMAGE_TYPES, named_pose
from .renpy import asset_destination


def image_catalog(config, report, labels, sources, files, *, complete=False):
    """Resolve only validated images. No directory scan or absolute paths in the output."""
    items, images = {}, {}
    # Already compiled media have content-addressed destinations.
    packaged = {name: dest for row in report['timeline'] for name, dest in row['files'].items()}
    cast = config.get('cast', {})
    player = config.get('player', {})

    def entry(key, kind, title, **data):
        ident = json.dumps(key, ensure_ascii=False, separators=(',', ':'))
        return items.setdefault(ident, dict(id=ident, kind=kind, title=title, uses=[], **data))

    def image(name):
        if name not in images:
            path = sources[name]
            dest = packaged.get(name) or asset_destination(path, Path(name).suffix)
            files[dest] = path
            images[name] = dest
        return images[name]

    def plain(name, kind):
        image(name)
        title = player.get('backgrounds', {}).get(name, name) if kind in ('background', 'cg') else name
        return entry([kind, name], kind, title, layers=[dict(file=name, at=[0, 0])])

    def pose(actor, value, tag):
        if isinstance(value, str):
            value = {'file': value}
        layers = value.get('layers') or [dict(file=value['file'], at=[0, 0])]
        for layer in layers:
            image(layer['file'])
        size = value.get('size')
        key = (['named', actor, tag] if tag is not None else
               ['pose', actor, size, [[l['file'], l['at']] for l in layers]])
        name = player.get('actors', {}).get(actor, cast.get(actor, {}).get('name', actor))
        title = tag if tag is not None else layers[-1]['file']
        return entry(key, 'pose', title, actor=actor, name=name, size=size, layers=layers)

    if complete:
        for actor, profile in cast.items():
            for tag in profile.get('expressions', {}):
                pose(actor, named_pose(cast, {'actor': actor, 'expression': tag}), tag)

    def used(item, index):
        # Continuous appearances within a scene are one range, with both endpoints.
        uses = item['uses']
        if uses and uses[-1]['last'] == row['id']:
            return
        if uses and index and uses[-1]['last'] == rows[index-1]['id'] and row['scene'] == rows[index-1]['scene']:
            uses[-1]['last'] = row['id']
        else:
            uses.append(dict(first=row['id'], last=row['id']))

    rows = report['timeline']
    for index, row in enumerate(rows):
        if row['background']:
            event = player.get('lines', {}).get(row['id'], {}).get('event')
            used(plain(row['background'], 'cg' if event else 'background'), index)
        for actor, value in row['actors'].items():
            tag = labels.get(row['id'], {}).get(actor)
            item = pose(actor, value, tag)
            used(item, index)
            for layer in item['layers']:
                used(plain(layer['file'], 'layer'), index)

    if complete:
        for name in config.get('images', []):
            if name not in images:
                plain(name, 'image')
        for name in sources:
            if Path(name).suffix.lower() in IMAGE_TYPES and name not in images:
                plain(name, 'layer')
        for item in list(items.values()):
            if item['kind'] == 'pose':
                for layer in item['layers']:
                    plain(layer['file'], 'layer')
    return dict(version=1, complete=complete, items=list(items.values()), files=images)
