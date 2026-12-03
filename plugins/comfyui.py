"""Loopback connector for the bundled ComfyUI portrait workflow."""

import hashlib
import json
from pathlib import Path
import re
import uuid
from time import monotonic
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.error import HTTPError

from image_jobs import write_json
from image_toolkit import image_bytes


PLUGIN = 'comfyui'
RECIPE = Path(__file__).resolve().parents[1] / 'examples' / 'comfyui' / 'portrait-r5-144-api.json'
FIELDS = {'base_url': 'http://127.0.0.1:8188', 'checkpoint': '', 'lora': ''}
MAX_IMAGE = 45 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def settings(values):
    if not isinstance(values, dict) or values.keys() - FIELDS.keys():
        raise ValueError('ComfyUI 设置须指定本机服务地址和模型名称。')
    values = {**FIELDS, **values}
    if not all(isinstance(value, str) and len(value) <= 240 for value in values.values()):
        raise ValueError('ComfyUI 设置需要长度不超过 240 的文本。')
    values = {key: value.strip() for key, value in values.items()}
    endpoint = urlsplit(values['base_url'] or FIELDS['base_url'])
    if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', '::1', 'localhost')
            or endpoint.username is not None or endpoint.password is not None
            or endpoint.path not in ('', '/') or endpoint.query or endpoint.fragment or endpoint.port == 0):
        raise ValueError('ComfyUI 服务地址须为本机 HTTP 地址，例如 http://127.0.0.1:8188。')
    for field in ('checkpoint', 'lora'):
        value = values[field].replace('\\', '/')
        if value and (any(part in ('', '.', '..') for part in value.split('/')) or ':' in value):
            raise ValueError('模型名称须为 ComfyUI 模型列表里的相对名称。')
    return dict(values, base_url=f'{endpoint.scheme}://{endpoint.netloc}')


class ComfyUI:
    def __init__(self, plugins):
        self.plugins = plugins
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def recipe(self, plan):
        graph = json.loads(RECIPE.read_text(encoding='utf-8'))
        for ident, key in (('9', 'positive_style'), ('10', 'positive_character'),
                           ('12', 'negative_style'), ('13', 'negative_character')):
            graph[ident]['inputs']['value'] = plan[key]
        graph['1']['inputs']['ckpt_name'] = plan['checkpoint']
        if plan['lora']:
            graph['2']['inputs'].update(lora_name=plan['lora'], strength_model=plan['weight'], strength_clip=plan['weight'])
        else:
            graph.pop('2')
            for ident in ('3', '4'):
                graph[ident]['inputs']['clip'] = ['1', 1]
            graph['6']['inputs']['model'] = ['1', 0]
        graph['5']['inputs'].update(width=plan['width'], height=plan['height'], batch_size=plan['count'])
        graph['6']['inputs'].update(seed=plan['seed'], steps=plan['steps'], cfg=plan['cfg'])
        return graph

    def _request(self, base, path, *, data=None, limit=1024 * 1024):
        body = json.dumps(data).encode() if data is not None else None
        return self._read(base, path, body, 'application/json', limit)

    def _read(self, base, path, body, content_type, limit):
        request = Request(base + path, data=body, headers={'Content-Type': content_type} if body is not None else {})
        try:
            with self.opener.open(request, timeout=20) as response:
                blob = response.read(limit + 1)
        except HTTPError as error:
            detail = error.read(8192).decode('utf-8', errors='replace')
            raise ValueError(f'ComfyUI 返回 HTTP {error.code}：{detail}') from error
        if len(blob) > limit:
            raise ValueError('ComfyUI 响应超过允许大小。')
        return blob

    def _json(self, base, path, *, data=None):
        result = json.loads(self._request(base, path, data=data))
        if not isinstance(result, dict):
            raise ValueError('ComfyUI 返回了无效的任务响应。')
        return result

    def upload(self, base, name, blob):
        boundary = uuid.uuid4().hex
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                  'Content-Type: image/png\r\n\r\n')
        tail = f'\r\n--{boundary}--\r\n'
        result = json.loads(self._read(base, '/upload/image', header.encode() + blob + tail.encode(),
                                       f'multipart/form-data; boundary={boundary}', 65536))
        if (not isinstance(result, dict) or result.get('type') != 'input'
                or result.get('subfolder', '') != ''
                or not isinstance(result.get('name'), str) or not re.fullmatch(r'[A-Za-z0-9_. -]+\.png', result['name'])):
            raise ValueError('ComfyUI 上传返回无效。')
        return result['name']

    def execute(self, job, base, plan):
        self.execute_graph(job, base, plan, self.recipe(plan))

    def execute_graph(self, job, base, plan, graph):
        graph['8']['inputs']['filename_prefix'] = f'Prisma/{job.directory.name}'
        write_json(job.directory / 'comfy-workflow.json', graph)
        checksum = hashlib.sha256((job.directory / 'comfy-workflow.json').read_bytes()).hexdigest()
        system = self._json(base, '/system_stats').get('system', {})
        job.phase('正在向本机 ComfyUI 提交立绘工作流')
        prompt_id = self._json(base, '/prompt', data={'prompt': graph}).get('prompt_id')
        if not isinstance(prompt_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', prompt_id):
            raise ValueError('ComfyUI 未返回有效的外部任务 ID。')
        job.update(external=dict(connector=PLUGIN, prompt_id=prompt_id, workflow_sha256=checksum,
                                 version=system.get('comfyui_version') if isinstance(system, dict) else None))
        job.phase(f'等待 ComfyUI 任务 {prompt_id}')
        deadline = monotonic() + 1200
        while monotonic() < deadline:
            job.check()
            task = self._json(base, '/history/' + quote(prompt_id)).get(prompt_id)
            if task is not None:
                break
            job.stop.wait(1)
        else:
            raise ValueError(f'等待 ComfyUI 任务 {prompt_id} 超时。')
        if task.get('status', {}).get('status_str') == 'error':
            raise ValueError(f'ComfyUI 任务失败：{prompt_id}。请查看 ComfyUI 的执行日志。')
        candidates = task.get('outputs', {}).get('8', {}).get('images', [])
        if not 1 <= len(candidates) <= plan['count']:
            raise ValueError('ComfyUI 没有返回预期数量的候选图片。')
        directory = job.directory / 'images'
        directory.mkdir()
        images = []
        for index, candidate in enumerate(candidates, 1):
            job.check()
            filename = candidate.get('filename', '')
            subfolder = candidate.get('subfolder', '')
            if (not isinstance(filename, str) or not filename.lower().endswith('.png')
                    or '/' in filename or '\\' in filename or not isinstance(subfolder, str)
                    or len(subfolder) > 240 or candidate.get('type') != 'output'):
                raise ValueError('ComfyUI 返回了无效的候选路径。')
            query = urlencode({'filename': filename, 'subfolder': subfolder, 'type': 'output'})
            blob = image_bytes(self._request(base, '/view?' + query, limit=MAX_IMAGE), '.png')
            name = f'comfy-{index:02d}.png'
            (directory / name).write_bytes(blob)
            images.append(dict(name=name, label=f'ComfyUI · {index}', seed=plan['seed'],
                               sha256=hashlib.sha256(blob).hexdigest()))
        job.update(images=images)
