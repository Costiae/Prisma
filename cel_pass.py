"""Small, replayable cel edits on a versioned RGB candidate."""

import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path


def _point(p, w, h):
    if not (
        isinstance(p, list)
        and len(p) == 2
        and all(type(v) is int for v in p)
        and 0 <= p[0] < w
        and 0 <= p[1] < h
    ):
        raise ValueError('请在画布内指定整数坐标 [x,y]。')
    return tuple(p)


def _shift(image, op):
    box, dy, feather = op['box'], op['dy'], op['feather']
    if not (
        isinstance(box, list)
        and len(box) == 4
        and all(type(i) is int for i in box)
        and type(dy) is int
        and type(feather) is int
    ):
        raise ValueError('位移参数必须为整数。')
    x, y, w, h = box
    if (
        min(x, y) < 0
        or x + w > image.width
        or y + h > image.height
        or not 0 < 2 * abs(dy) <= feather < min(w, h) / 2
        or w * h > 500_000
    ):
        raise ValueError('请检查位移范围、羽化距离与选区面积。')

    # Full integer translation in the core. Only the boundary interpolates.
    def ramp(d):
        a = min(1, d / feather)
        return a * a * (3 - 2 * a)

    src = image.crop((x, y, x + w, y + h))
    out = src.copy()
    pixels = out.load()
    for i in range(1, w - 1):
        delta = dy * ramp(min(i, w - 1 - i))
        for j in range(1, h - 1):
            v = j - delta * ramp(min(j, h - 1 - j))
            if v.is_integer():
                pixels[i, j] = src.getpixel((i, int(v)))
            else:
                a = int(v)
                pixels[i, j] = tuple(
                    round(c + (d - c) * (v - a))
                    for c, d in zip(src.getpixel((i, a)), src.getpixel((i, a + 1)))
                )
    image.paste(out, (x, y))


def _fill(image, op):
    from PIL import Image, ImageChops, ImageDraw

    color, vertices, tol = op['color'], op['polygon'], op['tolerance']
    if not (
        isinstance(color, str)
        and re.fullmatch(r'#[0-9a-fA-F]{6}', color)
        and isinstance(vertices, list)
        and 3 <= len(vertices) <= 512
        and type(tol) is int
        and 1 <= tol <= 96
    ):
        raise ValueError('需要 #RRGGBB 填色、3 至 512 个顶点和 1 至 96 的容差。')
    pts = [_point(v, *image.size) for v in vertices]
    xs, ys = zip(*pts)
    x, y = min(xs), min(ys)
    w, h = max(xs) - x + 1, max(ys) - y + 1
    if w * h > 1_500_000:
        raise ValueError('单次蒙版超过 150 万像素。')
    sample = image.getpixel(_point(op['sample'], *image.size))
    region = image.crop((x, y, x + w, y + h))
    r, g, b = ImageChops.difference(region, Image.new('RGB', (w, h), sample)).split()
    distance = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = distance.point(lambda v: round(255 * max(0, min(1, 2 - 2 * v / tol))))
    clip = Image.new('L', (w * 4, h * 4))
    ImageDraw.Draw(clip).polygon([((i - x) * 4 + 2, (j - y) * 4 + 2) for i, j in pts], fill=255)
    alpha = ImageChops.multiply(mask, clip.resize((w, h), Image.Resampling.BOX))
    image.paste(tuple(bytes.fromhex(color[1:])), (x, y, x + w, y + h), alpha)


def _inks(image, op):
    """Color enclosed white regions in one pass, retaining the original black ink."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    seeds, threshold = op['seeds'], op['threshold']
    if not (
        isinstance(seeds, list)
        and 1 <= len(seeds) <= 256
        and type(threshold) is int
        and 100 <= threshold <= 245
    ):
        raise ValueError('请提供 1 至 256 个填色点和 100 至 245 的线稿阈值。')
    white = image.convert('L').point(lambda v: 255 if v >= threshold else 0)
    # Erosion closes pinholes. Restore the boundary after labeling the regions.
    cells = white.filter(ImageFilter.MinFilter(3)).convert('RGB')
    for seed in seeds:
        if (
            not isinstance(seed, list)
            or len(seed) != 3
            or not isinstance(seed[2], str)
            or not re.fullmatch(r'#[0-9a-fA-F]{6}', seed[2])
        ):
            raise ValueError('填色点需要 [x,y,"#RRGGBB"]。')
        point = _point(seed[:2], *image.size)
        color = tuple(bytes.fromhex(seed[2][1:]))
        if color == (0, 0, 0):
            raise ValueError('纯黑保留给线条，请使用非纯黑填色。')
        if cells.getpixel(point) == (255, 255, 255) and color != (255, 255, 255):
            ImageDraw.floodfill(cells, point, color)
    paint = cells.filter(ImageFilter.MaxFilter(3))

    def holes(layer):
        return ImageChops.lighter(
            ImageChops.lighter(layer.getchannel('R'), layer.getchannel('G')), layer.getchannel('B')
        ).point(lambda v: 255 if v == 0 else 0)

    # Carry the whole color of a neighbor into narrow spaces. Taking per-channel
    # maxima across two different swatches can create a third, unintended hue.
    padded = Image.new('RGB', (image.width + 2, image.height + 2))
    for _ in range(4):
        gap = holes(paint)
        if not gap.getbbox():
            break
        padded.paste(paint, (1, 1))
        for x, y in ((1, 0), (1, 2), (0, 1), (2, 1)):
            other = padded.crop((x, y, x + image.width, y + image.height))
            use = ImageChops.subtract(gap, holes(other))
            paint.paste(other, mask=use)
            gap = ImageChops.subtract(gap, use)
    paint.paste((255, 255, 255), (0, 0, *image.size), holes(paint))
    r, g, b = image.split()
    outside_ink = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v >= 25 else 0)
    image.paste(ImageChops.multiply(image, paint), mask=outside_ink)


def _align(image, op):
    """Map horizontal landmarks on a white turnaround sheet in a single resampling pass."""
    from PIL import Image

    w, h = image.size
    source_x, target_x = _point(op['axis'], w, w)
    levels = op['levels']
    if not (
        isinstance(levels, list)
        and 2 <= len(levels) <= 32
        and all(
            isinstance(row, list) and len(row) == 3 and all(type(n) is int for n in row)
            and 500 <= row[2] <= 1500 for row in levels
        )
        and levels[0][:2] == [0, 0]
        and levels[-1][:2] == [h, h]
        and all(a[0] < b[0] and a[1] < b[1] for a, b in zip(levels, levels[1:]))
    ):
        raise ValueError('比例校准需 2 至 32 行 [原高度,目标高度,宽度千分比]，两列高度从 0 递增至画布高度，宽度为 500 至 1500。')

    # Pillow maps output rectangles back into source quads (NW, SW, SE, NE).
    # Neighbouring bands share an edge. Equal-sized bands allow exact translation.
    edges = [
        (dst, src, source_x - target_x * 1000 / scale, source_x + (w - target_x) * 1000 / scale)
        for src, dst, scale in levels
    ]
    mesh = [
        ((0, top, w, bottom), (left, y, left2, y2, right2, y2, right, y))
        for (top, y, left, right), (bottom, y2, left2, right2) in zip(edges, edges[1:])
    ]
    image.paste(image.transform(image.size, Image.Transform.MESH, mesh, Image.Resampling.BICUBIC,
                                fillcolor=(255, 255, 255)))


def apply_ops(image, operations, check):
    for op in operations:
        check()
        if isinstance(op, dict) and set(op) == {'seeds', 'threshold'}:
            _inks(image, op)
        elif isinstance(op, dict) and set(op) == {'box', 'dy', 'feather'}:
            _shift(image, op)
        elif isinstance(op, dict) and set(op) == {'axis', 'levels'}:
            _align(image, op)
        elif isinstance(op, dict) and set(op) == {'polygon', 'sample', 'color', 'tolerance'}:
            _fill(image, op)
        else:
            raise ValueError('无法识别的绘制步骤。')


def cel_pass(images, data, original=None):
    from PIL import Image, ImageChops, __version__

    from image_toolkit import sha256_file

    ops = data.get('operations')
    if not (isinstance(ops, list) and 1 <= len(ops) <= 64 and isinstance(data.get('source_job'), str)):
        raise ValueError('请选择源图任务并提供 1 至 64 个绘制步骤。')
    task = images.jobs.get(data['source_job'])
    if (
        task['state'] != 'done'
        or task['kind'] not in ('generate', 'palette_match', 'cel_pass')
        or len(task['images']) != 1
        or task['options'].get('project_id') != data.get('project_id')
    ):
        raise ValueError('请使用同一项目中的单张生成图、校色图或分层候选。')
    item = task['images'][0]
    path = images.artifact(task['id'], 'images', item['name'])
    opts = {
        'project_id': data.get('project_id'),
        'source_job': task['id'],
        'source_name': item['name'],
        'operations': ops,
    }
    if original:
        opts['replay_of'] = original['id']

    def work(job):
        job.phase('校验原图并绘制')
        content = path.read_bytes()
        if sha256(content).hexdigest() != item['sha256']:
            raise ValueError('源图校验值不匹配。')
        source = {'job': task['id'], 'name': item['name'], 'sha256': item['sha256']}
        images.record_inputs(
            job,
            {
                'version': 3,
                'pillow': __version__,
                'source': source,
                'operations': ops,
                'code_sha256': sha256_file(Path(__file__)),
            },
            original,
        )
        with Image.open(BytesIO(content)) as src:
            if src.mode != 'RGB' or src.format != 'PNG' or src.width * src.height > 4_000_000:
                raise ValueError('仅支持不超过 400 万像素的 RGB PNG。')
            result = src.copy()
            apply_ops(result, ops, job.check)
            diff = ImageChops.difference(result, src)
            changed = diff.getbbox()
            if not changed:
                raise ValueError('未检测到变化，请检查取样点和区域。')
            job.check()
            folder = job.directory / 'images'
            folder.mkdir()
            out = folder / 'cel-pass.png'
            temp = job.directory / 'cel-pass.tmp'
            try:
                result.save(temp, format='PNG')
                temp.rename(out)
            finally:
                temp.unlink(missing_ok=True)
            job.update(
                images=[
                    {
                        'name': out.name,
                        'label': '分层绘制',
                        'width': result.width,
                        'height': result.height,
                        'sha256': sha256_file(out),
                    }
                ],
                changed_bounds=list(changed),
                note=f'分层绘制 · {len(ops)} 步',
            )

    return images.jobs.start('cel_pass', opts, work)
