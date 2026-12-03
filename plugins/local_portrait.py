"""Prepare and run a local portrait from an approved character and a model preset."""

import re

from image_library import artifact_id
from image_toolkit import ANIMA_SAMPLERS, DIFFUSERS_SAMPLERS, choice, number, string


NODE = 'local-portrait'


def prompt_text(value, label, *, required=False):
    text = string(value, label, 4000, required=required)
    if re.search(r'<\s*lora\s*[:>]', text, re.IGNORECASE):
        raise ValueError('请在模型预设中选择 LoRA，提示词里不填写 LoRA 标签。')
    return text


def combine(style, character):
    parts = (text.strip(' ,，\n\t') for text in (style, character))
    return ', '.join(filter(None, parts))


class LocalPortrait:
    def __init__(self, images, pipeline):
        self.images = images
        self.pipeline = pipeline
        self.resources = images.resources
        self.library = images.library

    def save_preset(self, data):
        self.pipeline.registry.require_id('models')
        project = data.get('project_id')
        if project:
            self.resources.project_record(project)
        self.images.ensure_library()
        title = string(data.get('name'), '预设名称', 80)
        family = choice(data.get('base_model', 'sd1'), ('sd1', 'sdxl', 'anima'), '底模系列')
        lora = string(data.get('lora', ''), 'LoRA ID', 300, required=False)
        links = [('uses_model', 'model', family)]
        if lora:
            record = self.library.get('lora', lora)
            if record['project_id'] not in (None, project) or record['metadata']['family'] != family:
                raise ValueError('请选择当前项目可用、与底模系列匹配的 LoRA。')
            links.append(('uses_lora', 'lora', lora))
        max_side = {'sd1': 1024, 'sdxl': 1536, 'anima': 1536}[family]
        width = number(data.get('width', 512), '宽度', 256, max_side, integer=True)
        height = number(data.get('height', 896), '高度', 256, max_side, integer=True)
        multiple = 16 if family == 'anima' else 64
        pixel_limit = {'sd1': 655360, 'sdxl': 1048576, 'anima': 2359296}[family]
        if width % multiple or height % multiple or width * height > pixel_limit:
            raise ValueError(f'尺寸须为 {multiple} 的倍数，且总像素不超过 {pixel_limit:,}。')
        samplers = ANIMA_SAMPLERS if family == 'anima' else DIFFUSERS_SAMPLERS
        metadata = {'schema_version': 1, 'name': title, 'base_model': family,
                    'positive': prompt_text(data.get('positive', ''), '风格正面提示词'),
                    'negative': prompt_text(data.get('negative', ''), '风格负面提示词'),
                    'loras': [lora], 'width': width, 'height': height,
                    'steps': number(data.get('steps', 20), '步数', 1, 60, integer=True),
                    'cfg': number(data.get('cfg', 6.5), 'CFG', 1, 15),
                    'sampler': choice(data.get('sampler', samplers[0]), samplers, '采样器'),
                    'weight': number(data.get('weight', 0.35), 'LoRA 强度', 0.05, 1.5),
                    'source': string(data.get('source', ''), '预设来源', 500, required=False)}
        ident = self.resources.note('image-preset', title, metadata, links, project=project)
        return {'id': ident, **metadata}

    def _inputs(self, project):
        return self.pipeline.inputs({'project_id': project, 'node': NODE})

    def options(self, data):
        project = data['project_id']
        inputs = self._inputs(project)
        refs = next((entry['references'] for entry in inputs['inputs'] if entry['node'] == 'character-overview'), [])
        characters = []
        for ref in refs:
            if ref['kind'] != 'character-design':
                continue
            row = self.library.get('character-design', ref['id'])
            meta = row['metadata']
            if row['project_id'] == project and meta.get('portrait_eligible') is not False and meta.get('prompt', '').strip():
                characters.append({'id': row['id'], 'name': row['label'], 'prompt': meta['prompt']})
        presets = [*self.library.list(kind='image-preset', project=project, limit=100)['items'],
                   *self.library.list(kind='image-preset', shared=True, limit=100)['items']]
        catalog = self.images.catalog(project)
        with self.library.connection() as db:
            jobs = db.execute("""SELECT id, state FROM records WHERE kind='job' AND project_id=?
                                 AND json_extract(metadata, '$.options.pipeline_node')=?
                                 ORDER BY updated DESC, id LIMIT 30""", (project, NODE)).fetchall()
        return {'characters': characters, 'presets': [dict(self.library.get('image-preset', item['id'])['metadata'],
                                                        id=item['id']) for item in presets],
                'loras': catalog['loras'], 'inputs': inputs['status']['received'], 'jobs': [dict(row) for row in jobs]}

    def prepare(self, data):
        project = data['project_id']
        options = self.options(data)
        character = next((row for row in options['characters'] if row['id'] == data['character_id']), None)
        preset = next((row for row in options['presets'] if row['id'] == data['preset_id']), None)
        if not character or not preset:
            raise ValueError('请选择角色概览已通过的角色和可用预设。')
        person = self.library.get('character-design', character['id'])['metadata']
        positive = prompt_text(character['prompt'], '角色正面提示词', required=True)
        negative = prompt_text(person.get('negative') or person.get('negative_prompt') or '', '角色负面提示词')
        params = {key: preset[key] for key in ('base_model', 'loras', 'width', 'height', 'steps', 'cfg', 'sampler', 'weight')}
        params['count'] = number(data.get('count', 1), '张数', 1, 4, integer=True)
        seed = data.get('seed')
        params['seed'] = number(seed, 'Seed', 0, 2147483648 - params['count'], integer=True) if seed is not None else None
        context = {'type': NODE, 'schema_version': 1, 'character_id': character['id'], 'character_name': character['name'],
                   'preset_id': preset['id'], 'inputs': options['inputs'], 'parameters': params,
                   'character_positive': positive, 'character_negative': negative,
                   'style_positive': preset['positive'], 'style_negative': preset['negative']}
        merged = {'prompt': prompt_text(combine(preset['positive'], positive), '合成正面提示词', required=True),
                  'negative': prompt_text(combine(preset['negative'], negative), '合成负面提示词'), 'context': context}
        ident = self.resources.note('prompt', f'{character["name"]} · {preset["name"]}', merged,
                                    [('uses_character', 'character-design', character['id']),
                                     ('uses_preset', 'image-preset', preset['id'])], project=project)
        return {'id': ident, **merged}

    def plan(self, project, ident):
        row = self.library.get('prompt', ident)
        meta = row['metadata']
        context = meta.get('context', {})
        if row['project_id'] != project or context.get('type') != NODE:
            raise ValueError('请选择此项目已合成的立绘提示词。')
        if context['inputs'] != self._inputs(project)['status']['received']:
            raise ValueError('上游版本已更新，请重新合成提示词并生成。')
        return meta

    def generate(self, data):
        project, ident = data['project_id'], data['plan_id']
        plan = self.plan(project, ident)
        context = plan['context']
        return self.images.generate(dict(context['parameters'], mode='local', project_id=project, prompt_id=ident,
                                         prompt=plan['prompt'], negative=plan['negative'], pipeline_node=NODE,
                                         pipeline_inputs=context['inputs']))

    def select(self, data):
        project = data['project_id']
        job = self.images.jobs.get(data['job_id'])
        options = job['options']
        if (job['state'] != 'done' or options.get('pipeline_node') != NODE or options.get('project_id') != project
                or data['name'] not in {image['name'] for image in job['images']}):
            raise ValueError('请选用此项目已完成的本地立绘候选。')
        context = self.plan(project, options['prompt_id'])['context']
        path = self.images.artifact(job['id'], 'images', data['name'])
        origin = artifact_id(job['id'], 'images', path.name)
        name = f'portrait-{context["character_id"][:12]}-{job["id"]}-{path.name}'
        asset = self.resources.register_asset(name, blob=path.read_bytes(), project=project,
                                              links=[('from_artifact', 'artifact', origin),
                                                     ('uses_prompt', 'prompt', options['prompt_id']),
                                                     ('uses_character', 'character-design', context['character_id']),
                                                     ('uses_preset', 'image-preset', context['preset_id'])],
                                              generation={'pipeline_node': NODE, 'job_id': job['id'],
                                                          'artifact_id': origin,
                                                          'prompt_id': options['prompt_id'], **context})
        return {'id': asset['id'], 'character_id': context['character_id'], 'name': context['character_name']}
