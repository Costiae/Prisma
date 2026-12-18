"""Isolated Windows Vulkan upscaling of a registered Prisma image."""
from pathlib import Path
import shutil
import tempfile
import zipfile

VERSION = 'realesrgan-ncnn-vulkan-20220424-windows'
ARCHIVE = VERSION + '.zip'
URL = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/' + ARCHIVE
SHA256 = 'abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d'
EXE = 'realesrgan-ncnn-vulkan.exe'
MODELS = {'realesrgan-x4plus-anime': 4, 'realesr-animevideov3': 2}
FILES = {
    EXE: '07e49f7cbb4ede01ae4dd4c399d3a7e5846e3d2085c3128eff881e55cb7b1a0c',
    'vcomp140.dll': '8f72ef2e483465444b2059fc6744d6cb22cd8d8a27f6fa56befd2a42dcd0f78b',
    'vcomp140d.dll': '34980f5a28002967d4f2659b10a417b1b9a242e240195947c89195083d146c53',
    'models/realesr-animevideov3-x2.bin': '548a36f9c3f4ab8da56cd3b13badf23968bee207b396dad14d04b830e5f2ab2d',
    'models/realesr-animevideov3-x2.param': 'b88ff4f00ebf019a7fdac17fdd45a7fd3665d37509efc5baf2e4da2e24420a04',
    'models/realesrgan-x4plus-anime.bin': 'fe01c269cfd10cdef8e018ab66ebe750cf79c7af4d1f9c16c737e1295229bacc',
    'models/realesrgan-x4plus-anime.param': '2b8fb6e0ae4d2d85704ca08c119a2f5ea40add4f2ecd512eb7f4cd44b6127ed4',
}


def verify(root):
    from image_toolkit import sha256_file, under
    for name, expected in FILES.items():
        path = root / name
        if not under(root, path) or not path.is_file() or sha256_file(path) != expected:
            raise ValueError(f'Real-ESRGAN 文件缺失或校验失败，请检查本地工具目录中的 {name}。')


def install(images, data):
    if not images.windows:
        raise ValueError('本版 Real-ESRGAN 需要 Windows x64 和 Vulkan。')

    def work(job):
        target = images.tools / VERSION
        job.update(inputs=dict(version=VERSION, url=URL, sha256=SHA256))
        if not target.exists():
            images.tools.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=images.tools) as directory:
                archive = Path(directory) / ARCHIVE
                images.payload(job, URL, archive, sha256=SHA256, limit=48 * 1024**2, label='下载 Real-ESRGAN')
                stage = Path(directory) / VERSION
                (stage / 'models').mkdir(parents=True)
                with zipfile.ZipFile(archive) as source:
                    for name in FILES:
                        job.check()
                        with source.open(name) as src, (stage / name).open('xb') as dest:
                            shutil.copyfileobj(src, dest)
                verify(stage)
                job.check()
                stage.rename(target)
        else:
            verify(target)
        job.update(installation=dict(version=VERSION, files=FILES), note='已校验动漫超分工具和两套模型')

    return images.jobs.start('install', dict(target='upscale', model=VERSION, project_id=data.get('project_id')), work)


def upscale(images, data, original=None):
    from PIL import Image
    from image_toolkit import choice, number, sha256_file
    root = images.tools / VERSION
    if not images.windows or not (root / EXE).is_file():
        raise ValueError('请先在 Windows 本地工具箱安装动漫超分。')
    model = choice(data.get('model'), tuple(MODELS), '超分模型')
    scale = MODELS[model]
    if not isinstance(data.get('source_job'), str):
        raise ValueError('请选择超分源图任务。')
    parent = images.jobs.get(data['source_job'])
    project = parent['options'].get('project_id')
    if data.get('project_id') and project != data['project_id']:
        raise ValueError('超分源图与当前项目不一致。')
    name = data.get('source_name')
    item = next((entry for entry in parent['images'] if entry['name'] == name), None)
    if parent['state'] != 'done' or not item or parent['kind'] != 'generate':
        raise ValueError('请选择已完成生成任务的原始候选图。')
    gpu = data.get('gpu')
    if gpu is not None:
        gpu = number(gpu, 'Vulkan GPU', 0, 31, integer=True)
    source = images.artifact(parent['id'], 'images', name)
    opts = dict(source_job=parent['id'], source_name=name, project_id=project, model=model, scale=scale,
                tile=256, gpu=gpu)
    if original:
        opts['replay_of'] = original['id']

    def work(job):
        job.phase('检查超分模型和源图')
        verify(root)
        digest = sha256_file(source)
        if item.get('sha256') and item['sha256'] != digest:
            raise ValueError('候选图已被修改。')
        with Image.open(source) as im:
            width, height = im.size
            if im.format not in ('PNG', 'JPEG', 'WEBP') or width * height * scale**2 > 40_000_000:
                raise ValueError('只支持 PNG、JPEG、WebP，输出上限为 4000 万像素。')
            im.verify()
        size = (width * scale, height * scale)
        inputs = dict(source=dict(job=parent['id'], name=name, sha256=digest, width=width, height=height),
                      version=VERSION, files=FILES, model=model, scale=scale, tile=opts['tile'], gpu=opts['gpu'])
        images.record_inputs(job, inputs, original)
        job.phase(f'{model} · {width}×{height} → {size[0]}×{size[1]}')
        folder = job.directory / 'images'
        folder.mkdir()
        out = folder / f'{model}-{scale}x.png'
        with tempfile.TemporaryDirectory(dir=job.directory) as tmp:
            result = Path(tmp) / 'output.png'
            command = [str(root / EXE), '-i', str(source), '-o', str(result), '-m', 'models',
                       '-n', model, '-s', str(scale), '-t', str(opts['tile']), '-f', 'png']
            if gpu is not None:
                command.extend(['-g', str(gpu)])
            job.update(command=command)
            job.run(command, cwd=root)
            with Image.open(result) as im:
                if im.format != 'PNG' or im.size != size:
                    raise ValueError('超分输出格式或尺寸异常。')
                im.verify()
            job.check()
            result.rename(out)
        job.update(images=[dict(name=out.name, label=f'{model} · {scale}×', width=size[0], height=size[1],
                                sha256=sha256_file(out))], note=f'{model} · {size[0]}×{size[1]}')

    return images.jobs.start('upscale', opts, work)
