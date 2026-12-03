"""Project-scoped prepare, generate, and select operations for portrait groups."""

import secrets

from image_library import artifact_id
from image_toolkit import ONLINE_SIZES, choice, number
from plugins.comfyui import ComfyUI, PLUGIN
from plugins.local_portrait import combine, prompt_text


class PortraitWorkflow:
    def __init__(self, images, pipeline):
        self.images, self.pipeline = images, pipeline
        self.resources, self.library = images.resources, images.library
        self.comfy = ComfyUI(pipeline.plugins)

    def _source(self, args, context, port):
        project = args['project_id']
        binding = context['bindings'][port]
        registry = context['registry']
        entry = self.pipeline._entry(project, binding['version'])
        refs = self.pipeline._output(registry, binding['source'], entry, binding['output'])
        return binding, entry, refs

    def prepare(self, args, context):
        project = args['project_id']
        design, _, refs = self._source(args, context, 'characters')
        requested = args.get('character_id')
        characters = [self.library.get('character-design', ref['id'])
                      for ref in refs if ref['kind'] == 'character-design' and (not requested or requested == ref['id'])]
        characters = [row for row in characters if row['project_id'] == project
                      and row['metadata'].get('portrait_eligible') is not False and row['metadata'].get('prompt')]
        if len(characters) != 1:
            raise ValueError('请从已通过的角色设计中指定一个可制作立绘的角色 ID。')
        character = characters[0]
        meta = character['metadata']
        binding, _, model_refs = self._source(args, context, 'model')
        source = context['registry'].instances.get(binding['source'], {})
        engine = 'comfyui' if source.get('definition_id') in ('portrait-comfy-model', 'models') else 'online'
        values = dict(engine=engine, node=context['node'],
                      group=context['registry'].instances[context['node']].get('parent_group'),
                      character_id=character['id'], character_version=design['version'],
                      model_version=binding['version'],
                      positive_style=prompt_text(args.get('positive_style', ''), '风格正面提示词'),
                      negative_style=prompt_text(args.get('negative_style', ''), '风格负面提示词'),
                      positive_character=prompt_text(meta['prompt'], '角色提示词', required=True),
                      negative_character=prompt_text(meta.get('negative') or meta.get('negative_prompt') or '', '角色负面提示词'),
                      count=number(args.get('count', 1), '候选数', 1, 4, integer=True))
        links = [('uses_character', 'character-design', character['id'])]
        if engine == 'online':
            model = next((ref['id'] for ref in model_refs if ref['kind'] == 'model' and ':' in ref['id']), None)
            if not model:
                raise ValueError('请先设置并通过一个在线图像模型。')
            provider_id, model_id = model.split(':', 1)
            values.update(model_override={'provider_id': provider_id, 'model': model_id},
                          size=choice(args.get('size', '1024x1536'), ONLINE_SIZES, '在线分辨率'),
                          quality=choice(args.get('quality', 'medium'), ('low', 'medium', 'high'), '质量'))
            links.append(('uses_model', 'model', model))
        else:
            config = self.pipeline.plugins.get_settings({'id': PLUGIN})['values']
            if not config['checkpoint']:
                raise ValueError('请在 ComfyUI 连接器设置中填写 checkpoint 名称。')
            seed = args.get('seed') if args.get('seed') is not None else secrets.randbelow(2_147_483_647)
            values.update(checkpoint=config['checkpoint'], lora=config['lora'],
                          seed=number(seed, 'Seed', 0, 2_147_483_647, integer=True),
                          width=number(args.get('width', 512), '宽度', 256, 1024, integer=True),
                          height=number(args.get('height', 896), '高度', 256, 1024, integer=True),
                          steps=number(args.get('steps', 20), '采样步数', 1, 60, integer=True),
                          cfg=number(args.get('cfg', 6.5), 'CFG', 1, 15),
                          weight=number(args.get('weight', 0.35), 'LoRA 强度', 0.05, 1.5))
            if values['width'] % 64 or values['height'] % 64 or values['width'] * values['height'] > 655_360:
                raise ValueError('本地尺寸须为 64 的倍数，总像素最多 655,360。')
        positive = prompt_text(combine(values['positive_style'], values['positive_character']), '正面提示词', required=True)
        negative = prompt_text(combine(values['negative_style'], values['negative_character']), '负面提示词')
        record = dict(prompt=positive, negative=negative, context=values)
        plan = self.resources.note('prompt', f'{character["label"]} · 立绘方案', record, links, project=project)
        return {'plan': {'id': plan, 'engine': engine, 'prompt': positive, 'negative': negative},
                'output_references': {'plan': [{'kind': 'prompt', 'id': plan}]}}

    def generate(self, args, context):
        project = args['project_id']
        _, entry, _ = self._source(args, context, 'plan')
        plan = entry.get('output_values', {}).get(context['bindings']['plan']['output'])
        if not isinstance(plan, dict) or not isinstance(plan.get('id'), str):
            raise ValueError('请先通过合成立绘提示词的运行结果。')
        record = self.library.get('prompt', plan['id'])
        meta = record['metadata']
        params = meta.get('context', {})
        group = context['registry'].instances[context['node']].get('parent_group')
        if record['project_id'] != project or params.get('group') != group or params.get('engine') not in ('comfyui', 'online'):
            raise ValueError('立绘方案不属于此 Group。')
        common = dict(project_id=project, pipeline_node=context['node'],
                      pipeline_inputs=context['received'], prompt_id=plan['id'], count=params['count'])
        if params['engine'] == 'online':
            prompt = meta['prompt'] + (f'\nAvoid: {meta["negative"]}' if meta['negative'] else '')
            job = self.images.generate(dict(common, mode='online', prompt=prompt,
                                            model_override=params['model_override'],
                                            size=params['size'], quality=params['quality']))
        else:
            if PLUGIN not in self.pipeline.plugins.enabled:
                raise ValueError('请启用 ComfyUI 连接器。')
            endpoint = self.pipeline.plugins.get_settings({'id': PLUGIN})['values']['base_url']
            options = {**params, **common, 'mode':'comfyui', 'group': group, 'prompt': meta['prompt'], 'negative': meta['negative']}
            job = self.images.jobs.start('generate', options, lambda work: self.comfy.execute(work, endpoint, params))
        return {**job, 'candidates': {'job_id': job['id'], 'plan_id': plan['id']}}

    def select(self, args, context):
        project = args['project_id']
        binding, entry, _ = self._source(args, context, 'candidates')
        candidates = entry.get('output_values', {}).get(binding['output'])
        if not isinstance(candidates, dict):
            raise ValueError('请先审核立绘候选任务。')
        job = self.images.jobs.get(candidates['job_id'])
        options = job['options']
        if (job['state'] != 'done' or options.get('project_id') != project
                or options.get('pipeline_node') != binding['source']):
            raise ValueError('候选任务尚未完成或不属于此节点实例。')
        names = [image['name'] for image in job['images']]
        name = args.get('name') or (names[0] if len(names) == 1 else None)
        if name not in names:
            raise ValueError('请填写本任务要选用的候选文件名。')
        prompt_id = candidates['plan_id']
        meta = self.library.get('prompt', prompt_id)['metadata']['context']
        artifact = artifact_id(job['id'], 'images', name)
        graph = context['graph_revision']
        asset = self.resources.register_asset(
            f'portrait-{job["id"]}-{name}', blob=self.images.artifact(job['id'], 'images', name).read_bytes(),
            project=project, links=[('from_artifact', 'artifact', artifact), ('uses_prompt', 'prompt', prompt_id),
                                    ('uses_character', 'character-design', meta['character_id']),
                                    ('from_node_version', 'node-version', binding['version'])],
            generation={'engine': meta['engine'], 'job_id': job['id'], 'prompt_id': prompt_id,
                        'character_id': meta['character_id'], 'character_version': meta['character_version'],
                        'source_version': binding['version'], 'graph_revision': graph,
                        'group': meta['group'], 'pipeline_node': context['node']})
        return {'portrait': {'asset_id': asset['id'], 'job_id': job['id'], 'name': asset['name']},
                'output_references': {'portrait': [{'kind': 'asset', 'id': asset['id']}]}}
