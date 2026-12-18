"""Deterministic cel fill correction between two versioned Prisma candidates."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from statistics import median

VERSION = 'rgb-delta-feather-v1'


def _tuple(value, length, label):
    if not isinstance(value, list) or len(value) != length or any(type(v) is not int or v < 0 for v in value):
        raise ValueError(f'{label}需要 {length} 个非负整数。')
    return value


def _sample(image, point):
    x, y = point
    if not (1 <= x < image.width - 1 and 1 <= y < image.height - 1):
        raise ValueError('取样点须在图像内，并距边界至少一个像素。')
    pixels = image.load()
    return tuple(median(pixels[i, j][c] for i in range(x-1, x+2) for j in range(y-1, y+2))
                 for c in range(3))


def _match(image, box, old, new, tolerance):
    # Full delta near the selected fill. Smoothly taper toward ink and unrelated colors.
    x, y, w, h = box
    delta = tuple(b - a for a, b in zip(old, new))
    pixels = image.load()
    count = 0
    for j in range(y, y + h):
        for i in range(x, x + w):
            rgb = pixels[i, j]
            d = max(abs(rgb[c] - old[c]) for c in range(3))
            if d >= tolerance:
                continue
            t = min(1.0, (tolerance - d) / (0.75 * tolerance))
            alpha = t * t * (3 - 2 * t)
            result = tuple(max(0, min(255, round(rgb[c] + delta[c] * alpha))) for c in range(3))
            if result != rgb:
                pixels[i, j] = result
                count += 1
    return count


def palette_match(images, data, original=None):
    from PIL import Image, __version__ as pillow_version
    from image_toolkit import number, sha256_file

    def candidate(key):
        if not isinstance(data.get(key), str):
            raise ValueError('请选择已完成的单图任务。')
        task = images.jobs.get(data[key])
        if (task['state'] != 'done' or task['kind'] not in ('generate', 'palette_match')
                or len(task['images']) != 1 or task['options'].get('project_id') != data.get('project_id')):
            raise ValueError('请使用同一项目的单张生成图或校色图。')
        item = task['images'][0]
        path = images.artifact(task['id'], 'images', item['name'])
        return path, dict(job=task['id'], name=item['name'], sha256=item['sha256'])

    source_path, source = candidate('source_job')
    palette_path, palette = candidate('palette_job')
    box = _tuple(data.get('box'), 4, '校色框')
    point = _tuple(data.get('source_point'), 2, '源图取样点')
    target = _tuple(data.get('palette_point'), 2, '标准色取样点')
    tolerance = number(data.get('tolerance', 36), '容差', 1, 128, integer=True)
    x, y, w, h = box
    if not (x <= point[0] < x+w and y <= point[1] < y+h and w*h <= 1_000_000):
        raise ValueError('取样点必须在校色框内，框面积不能超过 100 万像素。')
    opts = dict(source_job=source['job'], source_name=source['name'], palette_job=palette['job'],
                palette_name=palette['name'], project_id=data.get('project_id'), source_point=point,
                palette_point=target, box=box, tolerance=tolerance)
    if original:
        opts['replay_of'] = original['id']

    def read(path, entry):
        content = path.read_bytes()
        if sha256(content).hexdigest() != entry['sha256']:
            raise ValueError('源图或色样文件已被修改。')
        with Image.open(BytesIO(content)) as im:
            if im.format != 'PNG' or im.mode != 'RGB' or im.width * im.height > 16_000_000:
                raise ValueError('仅支持不超过 1600 万像素的 RGB PNG。')
            return im.copy()

    def work(job):
        job.phase('核对色样与源图')
        with read(palette_path, palette) as ref:
            new = _sample(ref, target)
        with read(source_path, source) as result:
            if x+w > result.width or y+h > result.height:
                raise ValueError('校色框超出画布。')
            old = _sample(result, point)
            inputs = dict(version=VERSION, pillow=pillow_version, source=source, palette=palette,
                          box=box, source_point=point, palette_point=target, tolerance=tolerance,
                          source_rgb=list(old), palette_rgb=list(new), code_sha256=sha256_file(Path(__file__)))
            images.record_inputs(job, inputs, original)
            job.check()
            count = _match(result, box, old, new, tolerance)
            if not count:
                raise ValueError('未检测到需要校正的色差。')
            job.check()
            folder = job.directory / 'images'
            folder.mkdir()
            out = folder / 'palette-match.png'
            tmp = job.directory / 'palette-match.tmp'
            try:
                result.save(tmp, format='PNG')
                tmp.rename(out)
            finally:
                tmp.unlink(missing_ok=True)
            job.update(images=[dict(name=out.name, label='局部校色', width=result.width,
                                    height=result.height, sha256=sha256_file(out))],
                       changed_pixels=count, note=f'局部校色 · {count} 像素')

    return images.jobs.start('palette_match', opts, work)
