"""Register a CharaDesign master, refine it in ComfyUI, and review derived images."""

from hashlib import sha256
from pathlib import Path
import struct
import secrets

from image_library import artifact_id
from image_toolkit import image_bytes, number, string
from plugins.comfyui import PLUGIN
from plugins.local_portrait import combine, prompt_text
from prisma import normalize_scenario
from production_media import output


def png_canvas(blob):
    blob = image_bytes(blob, '.png')
    if len(blob) < 33 or blob[8:16] != b'\x00\x00\x00\rIHDR':
        raise ValueError('请选择带有有效画布信息的 PNG。')
    width, height, _, color = struct.unpack('>IIBB', blob[16:26])
    if not 1 <= width <= 8192 or not 1 <= height <= 8192 or width * height > 16_777_216:
        raise ValueError('PNG 画布最大为 8192 像素单边及 16,777,216 像素总面积。')
    offset, transparent = 8, color in (4, 6)
    while not transparent and offset + 12 <= len(blob):
        length, kind = struct.unpack_from('>I4s', blob, offset)
        if kind in (b'IDAT', b'IEND'):
            break
        transparent = kind == b'tRNS' and offset + 12 + length <= len(blob)
        offset += length + 12
    return {'width': width, 'height': height, 'alpha': transparent}


def same_canvas(left, right):
    return left['width'] == right['width'] and left['height'] == right['height']


def edit_graph(connector, params, source, mask=None):
    graph = connector.recipe(params)
    graph.pop('5')
    graph['15'] = dict(class_type='LoadImage', inputs={'image': source})
    pixels = ['15', 0]
    if params['media_role'] == 'hires':
        graph['16'] = dict(class_type='ImageScale', inputs=dict(image=pixels, upscale_method='lanczos',
                          width=params['width'], height=params['height'], crop='disabled'))
        pixels = ['16', 0]
    graph['18'] = dict(class_type='VAEEncode', inputs=dict(pixels=pixels, vae=['1', 2]))
    latent = ['18', 0]
    if mask:
        graph['17'] = dict(class_type='LoadImageMask', inputs=dict(image=mask, channel='red'))
        graph['25'] = dict(class_type='SetLatentNoiseMask', inputs={'samples': latent, 'mask': ['17', 0]})
        latent = ['25', 0]
    graph['6']['inputs'].update(latent_image=latent, denoise=params['denoise'])
    render = ['7', 0]
    if mask:
        graph['19'] = dict(class_type='ImageCompositeMasked', inputs=dict(destination=pixels, source=render,
                           mask=['17', 0], x=0, y=0, resize_source=False))
        render = ['19', 0]
    if params['publish_alpha']:
        # LoadImage and JoinImageWithAlpha both use masks where white is transparent.
        alpha = ['15', 1]
        if params['media_role'] == 'hires':
            graph['21'] = dict(class_type='MaskToImage', inputs={'mask': alpha})
            graph['22'] = dict(class_type='ImageScale', inputs=dict(image=['21', 0], upscale_method='bilinear',
                              width=params['width'], height=params['height'], crop='disabled'))
            graph['23'] = dict(class_type='ImageToMask', inputs={'image': ['22', 0], 'channel': 'red'})
            alpha = ['23', 0]
        graph['24'] = dict(class_type='JoinImageWithAlpha', inputs={'image': render, 'alpha': alpha})
        render = ['24', 0]
    graph['8']['inputs']['images'] = render
    return graph


class ProductionImages:
    def __init__(self, media, connector):
        self.media, self.comfy = media, connector
        self.images, self.pipeline, self.resources = media.images, media.pipeline, media.resources

    def _png(self, project, ident):
        _, meta, path = self.media.asset(project, ident, 'image')
        if Path(meta['name']).suffix.lower() != '.png':
            raise ValueError('母版、差分和遮罩请使用 PNG。')
        blob = path.read_bytes()
        return meta, blob, png_canvas(blob)

    def master(self, data, context):
        project = data['project_id']
        binding, designs = self.media.binding_refs(project, context, 'character-overview')
        character = data['character_id']
        if not any(ref['kind'] == 'character-design' and ref['id'] == character for ref in designs):
            raise ValueError('请选择通过的角色设计。')
        record = self.media.record(project, 'character-design', character)
        ident = data.get('asset_id')
        if not ident:
            _, candidates = self.media.binding_refs(project, context, 'portrait-candidate')
            matches = [ref['id'] for ref in candidates if ref['kind'] == 'asset' and
                       self.resources.asset(ref['id']).get('generation', {}).get('character_id') == character]
            if len(matches) != 1:
                raise ValueError('请选择已导入的 PNG 或此角色唯一的已通过立绘候选。')
            ident = matches[0]
        meta, blob, canvas = self._png(project, ident)
        version = dict(media_role='portrait-master', character_id=character, character=record['label'],
                       character_version=binding['version'], canvas=canvas, source_asset=ident,
                       anchor='center-bottom', notes=string(data.get('notes', ''), '母版说明', 600, required=False))
        original = meta.get('generation', {})
        if original.get('character_id', character) != character:
            raise ValueError('所选角色与立绘生成记录不一致。')
        version.update({key: original[key] for key in ('job_id', 'prompt_id') if key in original})
        links = [('uses_character', 'character-design', character)]
        if version.get('job_id'):
            links.append(('produced_by', 'job', version['job_id']))
        asset = self.resources.register_asset(meta['name'], blob=blob, project=project, origin=ident,
                                               generation=version, links=links)
        return output('portrait', asset, ('asset', asset['id']))

    def _base(self, data, context):
        project = data['project_id']
        binding, refs = self.media.binding_refs(project, context, 'portrait-baseline')
        matching = [ref['id'] for ref in refs if ref['kind'] == 'asset' and data.get('base_asset_id', ref['id']) == ref['id']]
        if len(matching) != 1:
            raise ValueError('请选择已通过的母版。')
        ident = matching[0]
        meta, blob, canvas = self._png(project, ident)
        generation = meta.get('generation', {})
        if not generation.get('character_id'):
            raise ValueError('所选立绘缺少角色关联，请先登记 CharaDesign 母版。')
        return binding, ident, generation, blob, canvas

    @staticmethod
    def _intent(data, context):
        node = context['registry'].instances.get(context['node'], {}).get('definition_id', context['node'])
        stage = {'sprite-assets': 'expression', 'portrait-face': 'face', 'portrait-refine': 'hires'}.get(node)
        if stage is None or ('stage' in data and data['stage'] != stage):
            raise ValueError('所选工序与当前立绘节点不同。')
        variant = string(data.get('variant', ''), '差分名称', 80, required=stage == 'expression')
        return stage, variant or stage

    def submit(self, data, context):
        project = data['project_id']
        binding, base, gen, blob, canvas = self._base(data, context)
        stage, variant = self._intent(data, context)
        if PLUGIN not in self.pipeline.plugins.enabled:
            raise ValueError('请先启用 ComfyUI 连接器。')
        config = self.pipeline.plugins.get_settings({'id': PLUGIN})['values']
        if not config['checkpoint']:
            raise ValueError('请在 ComfyUI 连接器设置中填写 checkpoint。')
        if canvas['width'] % 8 or canvas['height'] % 8:
            raise ValueError('送入 ComfyUI 的母版宽高须为 8 的倍数。')
        mask_id, mask = data.get('mask_asset_id'), None
        if stage != 'hires':
            if not mask_id:
                raise ValueError('局部重绘需要和母版同尺寸的黑白 PNG 遮罩。')
            _, mask, mask_canvas = self._png(project, mask_id)
            if not same_canvas(canvas, mask_canvas):
                raise ValueError('遮罩尺寸须与母版一致。')
        scale = 2 if stage == 'hires' else 1
        width, height = canvas['width'] * scale, canvas['height'] * scale
        if width * height > 4_194_304 or max(width, height) > 3072:
            raise ValueError('细化后的总像素须不超过 4,194,304，单边不超过 3072。')
        portrait_prompt = self.media.record(project, 'character-design', gen['character_id'])['metadata'].get('prompt', '')
        change = prompt_text(data['prompt'], '重绘提示词', required=True)
        negative = prompt_text(data.get('negative', ''), '负面提示词')
        seed = data.get('seed')
        params = dict(project_id=project, pipeline_node=context['node'], pipeline_inputs=context['received'],
                      pipeline_input_sources={port: value['source'] for port, value in context['bindings'].items()},
                      base_asset_id=base, base_version=binding['version'], media_role=stage, variant=variant,
                      mask_asset_id=mask_id if mask else None, mode='comfyui', width=width, height=height,
                      base_sha256=sha256(blob).hexdigest(), mask_sha256=sha256(mask).hexdigest() if mask else None,
                      publish_alpha=canvas['alpha'], checkpoint=config['checkpoint'], lora=config['lora'], count=1,
                      positive_style=portrait_prompt, positive_character=change, negative_style='', negative_character=negative,
                      prompt=combine(portrait_prompt, change), negative=negative,
                      seed=number(seed if seed is not None else secrets.randbelow(2_147_483_647), 'Seed', 0, 2_147_483_647,
                                  integer=True),
                      weight=number(data.get('weight', .35), 'LoRA 强度', .05, 1.5),
                      steps=number(data.get('steps', 20), '步数', 1, 60, integer=True),
                      cfg=number(data.get('cfg', 6.5), 'CFG', 1, 15),
                      denoise=number(data.get('denoise', .25 if stage == 'hires' else .4), '重绘强度', .05, .95))
        endpoint = config['base_url']
        if replay := data.get('replay_of'):
            original = self.images.jobs.get(replay)['options']
            recorded = {key: value for key, value in original.items() if key != 'replay_of'}
            if recorded != params:
                raise ValueError('任务输入或模型配置已有变化，请开始新任务。')
            params['replay_of'] = replay

        def execute(job):
            stem = f'prisma-{job.directory.name}'
            source = self.comfy.upload(endpoint, f'{stem}-base.png', blob)
            mask_name = self.comfy.upload(endpoint, f'{stem}-mask.png', mask) if mask else None
            graph = edit_graph(self.comfy, params, source, mask_name)
            self.comfy.execute_graph(job, endpoint, params, graph)

        return self.images.jobs.start('generate', params, execute)

    def review(self, data, context):
        project = data['project_id']
        binding, base, gen, _, canvas = self._base(data, context)
        stage, variant = self._intent(data, context)
        ident = data.get('asset_id')
        job_id = data.get('job_id')
        if bool(ident) == bool(job_id):
            raise ValueError('请选择一个导入的 PNG 或本节点运行完成的候选。')
        links = [('uses_portrait', 'asset', base), ('from_node_version', self.pipeline._version_kind(binding['version']), binding['version'])]
        if ident:
            meta, blob, result = self._png(project, ident)
            name, origin = meta['name'], ident
        else:
            job = self.images.jobs.get(job_id)
            options = job['options']
            if (job['state'] != 'done' or options.get('project_id') != project or options.get('pipeline_node') != context['node']
                    or options.get('base_asset_id') != base or options.get('base_version') != binding['version']
                    or options.get('media_role') != stage or options.get('variant') != variant
                    or options.get('pipeline_inputs') != context['received']):
                raise ValueError('请选择基于此母版版本生成且已完成的候选。')
            candidates = [item['name'] for item in job['images']]
            name = data.get('filename') or (candidates[0] if len(candidates) == 1 else '')
            if name not in candidates:
                raise ValueError('候选文件名不属于该任务。')
            blob = self.images.artifact(job_id, 'images', name).read_bytes()
            result = png_canvas(blob)
            links.append(('from_artifact', 'artifact', artifact_id(job_id, 'images', name)))
            if options.get('mask_asset_id'):
                links.append(('uses_mask', 'asset', options['mask_asset_id']))
            name, origin = f'{stage}-{job_id}-{name}', None
        if stage == 'hires':
            if (result['width'] * canvas['height'] != canvas['width'] * result['height']
                    or result['width'] <= canvas['width']):
                raise ValueError('高分辨率细化须放大母版并保留画布比例。')
        elif not same_canvas(canvas, result):
            raise ValueError('局部修脸及表情差分须与母版同画布。')
        if canvas['alpha'] and not result['alpha']:
            raise ValueError('候选缺少母版的透明通道。')
        ancestry = dict(media_role=stage, variant=variant, character_id=gen['character_id'], character=gen.get('character'),
                        base_asset_id=base, root_asset_id=gen.get('root_asset_id', base), base_version=binding['version'],
                        canvas=result, job_id=job_id, graph_revision=context['graph_revision'],
                        review=string(data.get('notes', ''), '差分检查说明', 600, required=False))
        asset = self.resources.register_asset(name, blob=blob, project=project, origin=origin, generation=ancestry, links=links)
        return output('sprites' if stage == 'expression' else 'portrait', asset, ('asset', asset['id']))

    def compare(self, data, context):
        _, base, _, _, canvas = self._base(data, context)
        _, _, candidate = self._png(data['project_id'], data['asset_id'])
        return {'base': {'id': base, 'canvas': canvas}, 'candidate': {'id': data['asset_id'], 'canvas': candidate},
                'same_canvas': same_canvas(canvas, candidate)}

    def _cg_context(self, data, context):
        project = data['project_id']
        scenario, version, document = self.media.scenario(project, context)
        design = self.media.record(project, 'cg-design', data['design_id'])
        meta = design['metadata']
        if meta.get('scenario_id') not in (None, scenario):
            anchor = self.media.record(project, 'scenario', meta['scenario_id'])['metadata']
            if normalize_scenario(anchor.get('scenario', anchor.get('text'))) != normalize_scenario(document):
                raise ValueError('事件 CG 需求来自另一版 Scenario。请先重新发布需求。')
        scene, line = self.media.line(document, meta.get('line_id') or f'raw-{meta["at"]}')
        links = [('from_scenario', 'scenario', scenario), ('uses_cg_design', 'cg-design', design['id'])]
        references, descriptions = {}, []
        for port in ('portrait', 'background'):
            ident = data.get(f'{port}_asset_id')
            if ident:
                _, refs = self.media.binding_refs(project, context, port)
                if not any(ref['kind'] == 'asset' and ref['id'] == ident for ref in refs):
                    raise ValueError('CG 参考须从对应的已通过图像中选取。')
                links.append((f'uses_{port}', 'asset', ident))
                references[port] = ident
                _, asset, _ = self.media.asset(project, ident, 'image')
                source = asset.get('generation', {})
                description = source.get('prompt')
                if port == 'portrait' and source.get('character_id'):
                    char = self.media.record(project, 'character-design', source['character_id'])
                    description = char['metadata'].get('prompt')
                if description:
                    descriptions.append(description)
        generation = dict(media_role='cg', design_id=design['id'], scenario_id=scenario, scenario_version=version,
                          line_id=line.id, scene=scene.id, prompt=meta['prompt'], references=references)
        return generation, descriptions, links

    def cg_submit(self, data, context):
        generation, descriptions, _ = self._cg_context(data, context)
        prompt = ', '.join(part for part in (generation['prompt'], *descriptions, data.get('prompt')) if part)
        original = self.images.jobs.get(data['replay_of']) if data.get('replay_of') else None
        if original:
            options = original['options']
            if (options.get('cg_context') != generation or options.get('pipeline_inputs') != context['received']
                    or options.get('project_id') != data['project_id'] or options.get('pipeline_node') != context['node']):
                raise ValueError('上游输入已变化，请基于当前版本开始新任务。')
            payload = options
        else:
            payload = {key: data[key] for key in ('project_id', 'size', 'quality', 'model_override') if key in data}
            payload.update(mode='online', count=1, prompt=prompt, pipeline_node=context['node'],
                           pipeline_inputs=context['received'],
                           pipeline_input_sources={port: value['source'] for port, value in context['bindings'].items()})
        return self.images.generate(payload, original=original, cg_context=generation)

    def cg(self, data, context):
        generation, _, links = self._cg_context(data, context)
        project = data['project_id']
        ident, job_id = data.get('asset_id'), data.get('job_id')
        if bool(ident) == bool(job_id):
            raise ValueError('请选择一个导入的 CG 或已完成的生成任务。')
        if ident:
            _, candidate, path = self.media.asset(project, ident, 'image')
            name = candidate['name']
            generation.update(source_asset=ident, job_id=candidate.get('generation', {}).get('job_id'))
        else:
            job = self.images.jobs.get(job_id)
            options = job['options']
            if (job['state'] != 'done' or options.get('project_id') != project or options.get('pipeline_node') != context['node']
                    or options.get('cg_context') != generation or options.get('pipeline_inputs') != context['received']):
                raise ValueError('请选择基于本节点已通过输入成功生成的 CG。')
            candidates = [image['name'] for image in job['images']]
            name = data.get('filename') or (candidates[0] if len(candidates) == 1 else '')
            if name not in candidates:
                raise ValueError('候选文件名不属于该任务。')
            path = self.images.artifact(job_id, 'images', name)
            links.append(('from_artifact', 'artifact', artifact_id(job_id, 'images', name)))
            name = f'cg-{job_id}-{name}'
            generation.update(job_id=job_id, prompt_id=options['prompt_id'], prompt=options['prompt'])
        asset = self.resources.register_asset(name, blob=path.read_bytes(), project=project,
                                              origin=ident, generation=generation, links=links)
        return output('image', asset, ('asset', asset['id']))
