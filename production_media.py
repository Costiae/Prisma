"""Turn approved story and design inputs into reviewable media and Ren'Py cues."""

from hashlib import sha256
from io import BytesIO
from json import dumps
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

from image_toolkit import choice, number, string
from prisma import LINE_CUES, anchor_scenario, normalize_scenario, parse_scenario
from prisma_workflow import verify_mp3


CUE_PORTS = {'background': ('background-image', 'cg-image'), 'show': ('character-portrait', 'character-sprites'),
             'music': ('music-assets',), 'sound': ('sound-assets',), 'voice': ('voice-audio',)}


def output(port, value, *refs):
    return {port: value, 'output_references': {port: [{'kind': kind, 'id': ident} for kind, ident in refs]}}


class ProductionMedia:
    def __init__(self, images, pipeline, studio):
        self.images, self.pipeline, self.studio = images, pipeline, studio
        self.resources, self.library = images.resources, images.library

    def binding_refs(self, project, context, port):
        binding = context['bindings'].get(port)
        if not binding:
            return None, []
        entry = self.pipeline._entry(project, binding['version'])
        refs = self.pipeline._output(context['registry'], binding['source'], entry, binding['output'])
        return binding, refs

    def record(self, project, kind, ident, *, shared=False):
        if not isinstance(ident, str) or not ident:
            raise ValueError('请选择有效的项目资源。')
        record = self.library.get(kind, ident)
        if record['project_id'] != project and not (shared and record['project_id'] is None):
            raise ValueError('此资源不属于当前项目。')
        return record

    def asset(self, project, ident, media):
        record = self.record(project, 'asset', ident, shared=True)
        meta = self.resources.asset(ident)
        if meta['media_type'] != media:
            raise ValueError('所选素材的媒体类型与当前节点不匹配。')
        return record, meta, self.resources.asset_path(meta)

    def scenario(self, project, context):
        binding, refs = self.binding_refs(project, context, 'scenario')
        ids = [row['id'] for row in refs if row['kind'] == 'scenario']
        if len(ids) != 1:
            raise ValueError('请通过一份包含台词的 Scenario。')
        metadata = self.record(project, 'scenario', ids[0])['metadata']
        return ids[0], binding['version'], metadata.get('scenario', metadata.get('text'))

    @staticmethod
    def line(document, ident):
        found = [(scene, line) for scene in parse_scenario(document)
                 for line in scene.lines if line.id == ident]
        if not found:
            raise ValueError('这个台词 ID 不在已通过的 Scenario 中。')
        return found[0]

    def options(self, data):
        project, node = data['project_id'], data['node']
        report = self.pipeline.inputs(data)
        registry = self.pipeline.registry_for(project)
        picked = report['status']['bindings']
        context = {'registry': registry, 'bindings': picked}
        ports = {}
        for port, binding in picked.items():
            kind = dict(registry.nodes[binding['source']].method.returns)[binding['output']]
            _, refs = self.binding_refs(project, context, port)
            ports[port] = {'type': kind, 'refs': refs}
        lines = []
        if any(ref['kind'] == 'scenario' for ref in ports.get('scenario', {}).get('refs', [])):
            _, _, document = self.scenario(project, context)
            lines = [{'id': line.id, 'scene': scene.id, 'speaker': line.speaker, 'text': line.text[:140]}
                     for scene in parse_scenario(document, allow_unresolved=True) for line in scene.lines]
        assets = []
        for row in self.library.list(kind='asset', project=project, query=data.get('query', ''), limit=100)['items']:
            try:
                metadata = self.resources.asset(row['id'])
            except (FileNotFoundError, ValueError):
                continue
            if row['available'] is not False:
                generation = metadata.get('generation', {})
                label = generation.get('name') or generation.get('variant') or row['label']
                assets.append({'id': row['id'], 'label': label, 'media_type': metadata['media_type'],
                               'url': metadata.get('url'), 'generation': generation})
        definition = registry.instances.get(node, {}).get('definition_id', node)
        designs = self.library.list(kind='cg-design', project=project, limit=100)['items'] if definition == 'cg-assets' else []
        with self.library.connection() as db:
            jobs = db.execute("""SELECT id,state,label FROM records WHERE kind='job' AND project_id=?
                       AND json_extract(metadata,'$.options.pipeline_node')=? ORDER BY updated DESC LIMIT 15""",
                              (project, node)).fetchall()
        return {'ports': ports, 'lines': lines, 'assets': assets, 'jobs': [dict(row) for row in jobs],
                'cg_designs': [{'id': row['id'], 'label': row['label']} for row in designs],
                'project_revision': self.resources.project_record(project)['metadata']['revision']}

    def voice_profile(self, data, context):
        project = data['project_id']
        binding, refs = self.binding_refs(project, context, 'character-overview')
        character = data['character_id']
        if not any(ref['kind'] == 'character-design' and ref['id'] == character for ref in refs):
            raise ValueError('请选择通过的角色设计。')
        role = self.record(project, 'character-design', character)
        mode = choice(data.get('engine', 'provider'), ('provider', 'import'), '声线来源')
        voice = string(data['voice'], '音色', 100)
        speed = number(data.get('speed', 1), '语速', 0.25, 4)
        profile = dict(schema_version=1, character_id=character, character=role['label'],
                       character_version=binding['version'], engine=mode, voice=voice, speed=speed,
                       direction=string(data.get('direction', ''), '声线方向', 600, required=False))
        links = [('uses_character', 'character-design', character),
                 ('from_node_version', self.pipeline._version_kind(binding['version']), binding['version'])]
        if mode == 'provider':
            provider, model = self.studio.providers.resolve_node_model('audio', data.get('model_override'))
            profile['model_override'] = {'provider_id': provider['id'], 'model': model['id']}
            links.append(('uses_model', 'model', f'{provider["id"]}:{model["id"]}'))
        if ref_id := data.get('reference_asset'):
            _, refs = self.binding_refs(project, context, 'voice-reference')
            if not any(ref['kind'] == 'asset' and ref['id'] == ref_id for ref in refs):
                raise ValueError('声线参考须来自已通过的人声参考节点。')
            self.asset(project, ref_id, 'audio')
            profile['reference_asset'] = ref_id
            links.append(('uses_reference', 'asset', ref_id))
        ident = self.resources.note('voice-profile', f'{role["label"]} · {voice}', profile, links, project=project)
        return output('voice', dict(id=ident, **profile), ('voice-profile', ident))

    def voice_take(self, data, context):
        project = data['project_id']
        scenario, version, document = self.scenario(project, context)
        scene, line = self.line(document, data['line_id'])
        binding, refs = self.binding_refs(project, context, 'voice-baseline')
        matches = [self.record(project, 'voice-profile', ref['id'])
                   for ref in refs if ref['kind'] == 'voice-profile']
        matches = [ref for ref in matches if ref['metadata']['character'] == line.speaker
                   and data.get('profile_id', ref['id']) == ref['id']]
        if len(matches) != 1:
            raise ValueError('这句对白需要说话人的已通过声线。')
        take = matches[0]
        profile = take['metadata']
        text = string(data.get('text', line.text), '日语台词', 4096)
        generation = dict(media_role='voice', profile_id=take['id'], profile_version=binding['version'],
                          character_id=profile['character_id'], character=profile['character'], voice=profile['voice'],
                          speed=profile['speed'], language='ja', text=text, line_id=line.id, scene=scene.id,
                          scenario_id=scenario, scenario_version=version, source_line=line.source, source_text=line.text)
        links = [('uses_voice_profile', 'voice-profile', take['id']), ('from_scenario', 'scenario', scenario)]
        if profile['engine'] == 'provider':
            if data.get('asset_id'):
                raise ValueError('当前声线配置为在线合成。请用导入型声线登记外部音频。')
            asset = self.studio.speech(dict(project_id=project, text=text, voice=profile['voice'], speed=profile['speed'],
                                          line_id=line.id, model_override=profile['model_override'],
                                          run_id=data.get('run_id'), _generation=generation, _links=links))
        else:
            if not data.get('asset_id'):
                raise ValueError('请先导入外部生成的配音，再选用音频。')
            _, meta, path = self.asset(project, data['asset_id'], 'audio')
            generation['engine'] = 'import'
            asset = self.resources.register_asset(meta['name'], blob=path.read_bytes(), project=project,
                                                 generation=generation, links=links, origin=data['asset_id'])
        result = output('audio', asset, ('asset', asset['id']))
        if 'run_id' in asset:
            result['run_id'] = asset['run_id']
        return result

    @staticmethod
    def request_audio(operation, payload):
        key = os.environ.get('ELEVENLABS_API_KEY', '').strip()
        if not key:
            raise ValueError('在线音乐和音效需要启动 Prisma 时设置 ELEVENLABS_API_KEY。')
        request = Request(f'https://api.elevenlabs.io/v1/{operation}?output_format=mp3_44100_128',
                          data=dumps(payload, ensure_ascii=False).encode(),
                          headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
        try:
            with urlopen(request, timeout=240) as response:
                blob = response.read(45 * 1024 * 1024 + 1)
                trace = {'request_id': response.headers.get('request-id'),
                         'character_cost': response.headers.get('character-cost')}
        except HTTPError as error:
            raise ValueError(f'ElevenLabs 音频请求失败（HTTP {error.code}）。') from error
        if len(blob) > 45 * 1024 * 1024:
            raise ValueError('音频结果超过 45 MiB。')
        return verify_mp3(blob), trace

    def audio_take(self, data, context):
        project = data['project_id']
        scenario_id, version, document = self.scenario(project, context)
        scene, line = self.line(document, data['line_id'])
        node = context['registry'].instances.get(context['node'], {}).get('definition_id', context['node'])
        music = node == 'music-assets'
        role = 'music' if music else 'sound'
        mode = choice(data.get('engine', 'import'), ('import', 'elevenlabs'), '音频来源')
        prompt = string(data.get('prompt', ''), '音频提示词', 4000, required=False)
        links = [('from_scenario', 'scenario', scenario_id)]
        if music and not prompt:
            _, refs = self.binding_refs(project, context, 'background-assets')
            for ref in refs:
                if ref['kind'] != 'scene-design':
                    continue
                stage = self.record(project, 'scene-design', ref['id'])['metadata']
                if stage['id'] == scene.id:
                    entry = next((item for item in stage.get('music_prompts', [])
                                  if item.get('line_id') == line.id or item.get('at') == line.source), None)
                    if entry:
                        prompt = entry['prompt']
                        links.append(('uses_scene_design', 'scene-design', ref['id']))
                    break
        loop = data.get('loop', music)
        if type(loop) is not bool:
            raise ValueError('循环须是布尔值。')
        generation = dict(media_role=role, name=string(data['name'], '音频名称', 100), engine=mode, prompt=prompt,
                          scenario_id=scenario_id, scenario_version=version, scene=scene.id,
                          source_line=line.source, line_id=line.id, loop=loop)
        origin = None
        if mode == 'import':
            origin = data.get('asset_id')
            _, meta, path = self.asset(project, origin, 'audio')
            name, blob = meta['name'], path.read_bytes()
            if meta['name'].lower().endswith('.wav'):
                try:
                    with wave.open(BytesIO(blob), 'rb') as reader:
                        generation['audio_seconds'] = round(reader.getnframes() / reader.getframerate(), 3)
                except (wave.Error, EOFError) as error:
                    raise ValueError('无法读取 WAV 音频。') from error
        else:
            if not prompt or data.get('asset_id'):
                raise ValueError('在线生成需要提示词。已有音频可走导入入口。')
            if music:
                length = number(data.get('seconds', 40), 'BGM 时长', 3, 600)
                payload = dict(prompt=prompt, music_length_ms=round(length * 1000), model_id='music_v2_5',
                               force_instrumental=True)
                operation = 'music'
            else:
                length = number(data.get('seconds', 2), '音效时长', 0.5, 30)
                payload = dict(text=prompt, duration_seconds=length, model_id='eleven_text_to_sound_v3', loop=loop)
                operation = 'sound-generation'
            blob, trace = self.request_audio(operation, payload)
            generation.update(requested_seconds=length, model=payload['model_id'], provider='elevenlabs', request=trace)
            name = f'{role}-{sha256(blob).hexdigest()[:12]}.mp3'
        asset = self.resources.register_asset(name, blob=blob, project=project, generation=generation, links=links, origin=origin)
        return output('audio', asset, ('asset', asset['id']))

    def bind(self, data, context):
        project = data['project_id']
        action = choice(data['action'], tuple(CUE_PORTS), '演出动作')
        scenario, version, document = self.scenario(project, context)
        scene, line = self.line(document, data['line_id'])
        ident = data['asset_id']
        # Resolve named output types, so the same operation also works on custom graph instances.
        authorized = None
        for port, binding in context['bindings'].items():
            source = context['registry'].nodes[binding['source']]
            kind = dict(source.method.returns)[binding['output']]
            if kind not in CUE_PORTS[action] and kind != 'media-set':
                continue
            _, refs = self.binding_refs(project, context, port)
            authorized = next((ref['kind'] for ref in refs if ref['kind'] in ('asset', 'artifact')
                               and ref['id'] == ident), None)
            if authorized:
                break
        if not authorized:
            raise ValueError('请选择从对应上游通过的媒体产物。')
        media = 'image' if action in ('background', 'show') else 'audio'
        if authorized == 'artifact':
            ref = self.record(project, 'artifact', ident)['metadata']
            if media != 'image' or ref.get('category') != 'images':
                raise ValueError('所选任务产物不是可用图像。')
            path = self.images.artifact(ref['job_id'], 'images', ref['name'])
            asset = self.resources.register_asset(ref['name'], blob=path.read_bytes(), project=project,
                                                  links=[('from_artifact', 'artifact', ident)],
                                                  generation={'job_id': ref['job_id']})
            ident = asset['id']
        else:
            _, asset, _ = self.asset(project, ident, media)
        generation = asset.get('generation', {})
        if action in ('music', 'sound', 'voice') and generation.get('media_role') not in (None, action):
            raise ValueError('音频用途与所选演出动作不符。')
        if action == 'voice' and (line.speaker is None or generation.get('line_id', line.id) != line.id
                                   or generation.get('character', line.speaker) != line.speaker
                                   or generation.get('source_text', line.text) != line.text):
            raise ValueError('所选配音与当前说话人或台词不符。')
        with self.resources.lock:
            project_data = self.resources.load_project({'id': project})
            if normalize_scenario(project_data['scenario']) != normalize_scenario(document):
                raise ValueError('项目当前剧本与已通过版本不同，请先同步并通过剧本。')
            if data.get('base_revision', project_data['revision']) != project_data['revision']:
                raise ValueError('工程版本已经变化，请刷新后再绑定。')
            assets = dict(project_data['assets'])
            name = asset['name']
            if name in assets and assets[name] != ident:
                suffix = Path(name).suffix
                name = f'{Path(name).stem[:135]}-{ident[:12]}{suffix}'
            assets[name] = ident
            value = name
            if action == 'show':
                actor = string(data.get('actor') or generation.get('character') or line.speaker or '', '角色', 100)
                value = {'actor': actor, 'file': name}
            elif action == 'music':
                loop = data.get('loop', generation.get('loop', True))
                if type(loop) is not bool:
                    raise ValueError('循环须是布尔值。')
                value = {'file': name, 'loop': loop}
            _, cues = anchor_scenario(document, project_data['cues'])
            actions = cues.setdefault(LINE_CUES, {}).setdefault(line.id, [])
            replacement = {action: value}
            def same_slot(item):
                if action == 'show':
                    return isinstance(item.get('show'), dict) and item['show'].get('actor') == value['actor']
                return action in item if action != 'sound' else item == replacement
            index = next((i for i, item in enumerate(actions) if same_slot(item)), len(actions))
            actions[:] = [item for item in actions if not same_slot(item)]
            actions.insert(index, replacement)
            self.studio.preview_script({'project_id': project, 'scenario': document, 'cues': cues, 'asset_ids': assets})
            saved = self.resources.save_project({**project_data, 'assets': assets, 'cues': cues})
            revision = self.library.get('revision', saved['revision'])['metadata']
            return output('cues', dict(id=revision['cues_id'], revision=saved['revision'], line_id=line.id,
                                       scenario_id=scenario, scenario_version=version, action=replacement),
                          ('cues', revision['cues_id']))
