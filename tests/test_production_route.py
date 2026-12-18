"""Review a complete visual-novel scene from a clean workspace without downloading models."""

from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

from image_toolkit import ImageToolkit
from prisma_mcp import PrismaMCP

from test_media_delivery import SCENARIO, tone


def png(width=16, height=24, fill=(50, 80, 160, 255)):
    def chunk(kind, payload):
        data = kind + payload
        return struct.pack('>I', len(payload)) + data + struct.pack('>I', zlib.crc32(data))
    scanlines = (bytes(1) + bytes(fill) * width) * height
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(scanlines)) + chunk(b'IEND', b''))


class ProductionRoute(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        images = ImageToolkit(Path(__file__).resolve().parents[1], workspace=self.root,
                              reference=self.root / 'reference', use_existing=False)
        self.service = PrismaMCP(images, 'http://localhost:8765')
        self.resources = images.resources
        self.scenario = {'version': 1, 'chapters': [{**SCENARIO['chapters'][0],
            'scenes': [{'id': '1:1', 'lines': [
                {'id': 'station-open', 'speaker': None, 'text': 'ホームに立った。'},
                *SCENARIO['chapters'][0]['scenes'][0]['lines'][:1],
                {'id': 'station-reply', 'speaker': '凛', 'text': '帰ろう。'},
                *SCENARIO['chapters'][0]['scenes'][0]['lines'][1:],
            ]}]}]}
        self.project = self.resources.save_project({'title': 'Station', 'raw': '# Station\nThe train has arrived.',
                                                    'scenario': self.scenario})['id']
        self.call('pipeline_graph_save', base='', template='visual-novel')
        self.review('raw', capture_project=True)
        self.approved_scenario = self.review('scenario', capture_project=True)
        self.scenario_id = self.approved_scenario['references'][0]['id']
        self.character = self.resources.note('character-design', '凛', {'name': '凛', 'prompt': 'short hair',
                                          'line_ids': ['station-voice']}, project=self.project)
        self.review('character-overview', references=[{'kind': 'character-design', 'id': self.character}])

    def call(self, tool, **data):
        return self.service.invoke(tool, {'project_id': self.project, **data})

    def review(self, node, **data):
        head = self.call('pipeline_state')['nodes'].get(node, {})
        return self.call('pipeline_action', node=node, decision='pass', base=head.get('id', ''), **data)['changed'][node]

    def run_stage(self, node, operation=None, **arguments):
        return self.call('pipeline_run', node=node, **({'operation': operation} if operation else {}), arguments=arguments)

    def submit_and_review(self, node, **arguments):
        result = self.run_stage(node, **arguments)
        self.review(node, run_id=result['workflow_run_id'])
        return result

    def asset(self, name, blob):
        return self.resources.register_asset(name, blob=blob, project=self.project)['id']

    def export(self):
        project = self.resources.load_project({'id': self.project})
        preview = self.call('script_preview', scenario=self.scenario, cues=project['cues'], asset_ids=project['assets'])
        previous = self.call('script_editor_open')
        script = self.call('script_editor_save', base=previous['id'], text=preview['script'],
                           managed_assets=preview['managed_assets'])
        self.review('script', references=[{'kind': 'script', 'id': script['id']}])
        result = self.call('renpy_export', script_id=script['id'])
        return ZipFile(result['path'])

    def test_full_scene_from_approved_outputs_to_export(self):
        with self.export() as text:
            self.assertFalse(any(name.startswith('game/prisma_assets/') for name in text.namelist()))
        master = self.submit_and_review('portrait-baseline', character_id=self.character,
                                        asset_id=self.asset('master.png', png()))['portrait']
        hires = self.submit_and_review('portrait-refine', base_asset_id=master['id'],
                                       asset_id=self.asset('hires.png', png(32, 48)))['portrait']
        face = self.submit_and_review('portrait-face', base_asset_id=hires['id'],
                                      asset_id=self.asset('face.png', png(32, 48)))['portrait']
        variation = self.asset('surprised.png', png(32, 48, (80, 80, 160, 255)))
        compared = self.run_stage('sprite-assets', 'production_portrait_compare', asset_id=variation, base_asset_id=face['id'])
        self.assertTrue(compared['same_canvas'])
        sprite = self.submit_and_review('sprite-assets', base_asset_id=face['id'], asset_id=variation,
                                        variant='睁眼惊讶')['sprites']
        self.assertEqual(sprite['generation']['root_asset_id'], master['id'])
        with self.assertRaisesRegex(ValueError, '同画布'):
            self.run_stage('sprite-assets', asset_id=self.asset('wrong.png', png()), variant='wrong', base_asset_id=face['id'])

        style = self.resources.note('work-style', 'Station', {'music': 'strings'}, project=self.project)
        self.review('content-overview', references=[{'kind': 'work-style', 'id': style}])
        background_brief = self.resources.note('scene-design', 'Station', {'id': '1:1', 'music': []}, project=self.project)
        self.review('background-assets', references=[{'kind': 'scene-design', 'id': background_brief}])
        self.review('online', content='Images are supplied by the artist in this test.')
        background = self.asset('station.png', png(32, 24))
        self.review('background-generation', references=[{'kind': 'asset', 'id': background}])
        design = self.resources.note('cg-design', 'Arrival', {'scenario_id': self.scenario_id,
            'line_id': 'station-exit', 'prompt': 'An evening platform'}, project=self.project)
        cg = self.submit_and_review('cg-assets', design_id=design, asset_id=self.asset('event.png', png(32, 24, (90,0,0,255))),
                                    portrait_asset_id=face['id'], background_asset_id=background)['image']
        self.assertEqual(cg['generation']['references']['portrait'], face['id'])

        voice = self.submit_and_review('voice-baseline', character_id=self.character,
                                       engine='import', voice='Rin reference', speed=.92)['voice']
        def voice_take(line, frame):
            return self.submit_and_review('voice-assets', line_id=line, profile_id=voice['id'],
                                          asset_id=self.asset('dialogue.wav', tone(frame)))['audio']
        original = voice_take('station-voice', 31)
        reply = voice_take('station-reply', 44)
        retake = voice_take('station-voice', 59)
        self.assertNotEqual(retake['id'], original['id'])
        self.assertEqual(retake['generation']['profile_id'], original['generation']['profile_id'])
        approved = self.call('pipeline_state')['published']['voice-assets']['outputs']['audio']
        self.assertEqual({ref['id'] for ref in approved}, {retake['id'], reply['id']})
        bgm = self.submit_and_review('music-assets', line_id='station-open', name='Station theme',
                                     asset_id=self.asset('station-score.wav', tone(11)), loop=True)['audio']
        sound = self.submit_and_review('sound-assets', line_id='station-reply', name='Footsteps',
                                       asset_id=self.asset('footsteps.wav', tone(22)), loop=False)['audio']
        for action, line, ident in [
            ('background', 'station-open', background), ('music', 'station-open', bgm['id']),
            ('show', 'station-open', face['id']), ('show', 'station-voice', sprite['id']),
            ('voice', 'station-voice', retake['id']), ('voice', 'station-reply', reply['id']),
            ('sound', 'station-reply', sound['id']), ('background', 'station-exit', cg['id']),
        ]:
            self.submit_and_review('cues', action=action, line_id=line, asset_id=ident)
        with self.assertRaisesRegex(ValueError, '说话人或台词不符'):
            self.run_stage('cues', action='voice', line_id='station-reply', asset_id=retake['id'])
        final = self.resources.load_project({'id': self.project})
        self.assertEqual(len(final['cues']['by_line_id']), 4)
        with self.export() as archive:
            script = archive.read('game/script.rpy').decode()
            self.assertIn(' loop', script)
            self.assertEqual(script.count('    voice '), 2)
            self.assertEqual(script.count('    play sound'), 1)
            self.assertLess(script.index('    play music'), script.index('ホームに立った。'))
            self.assertLess(script.index('    voice '), script.index('終電が来た。'))
            packaged = [archive.read(path) for path in archive.namelist() if path.endswith('.wav')]
            self.assertCountEqual(packaged, [tone(sample) for sample in (11, 22, 44, 59)])

    def test_retake_after_rewrite_preserves_unaffected_voice_and_blocks_stale_delivery(self):
        self.submit_and_review('voice-baseline', character_id=self.character, engine='import', voice='Rin')
        def take(line, sample):
            return self.submit_and_review('voice-assets', line_id=line,
                                          asset_id=self.asset('line.wav', tone(sample)))['audio']['id']

        first = take('station-voice', 11)
        second = take('station-reply', 22)
        for line, ident in [('station-voice', first), ('station-reply', second)]:
            self.submit_and_review('cues', action='voice', line_id=line, asset_id=ident)
        project = self.resources.load_project({'id': self.project})
        self.scenario = project['scenario']
        self.scenario['chapters'][0]['scenes'][0]['lines'][1]['text'] = '終電はもう行った。'
        self.resources.save_project(project)
        self.review('scenario', capture_project=True)
        def changes():
            return self.call('script_review', before_revision=project['revision'], changes_only=True)

        diff = changes()
        self.assertEqual([r['id'] for r in diff['changes']], ['station-voice'])
        self.assertEqual([issue['code'] for issue in diff['issues']], ['voice_source_mismatch'])
        with self.assertRaisesRegex(ValueError, '说话人或台词不符'):
            self.service.invoke('renpy_export', dict(scenario=self.scenario, cues=project['cues'], asset_ids=project['assets']))
        with self.assertRaisesRegex(ValueError, '说话人或台词不符'):
            self.export()
        draft = self.call('script_editor_open')
        checked = self.call('script_editor_check', files=draft['files'], managed_assets=draft['managed_assets'])
        self.assertIn('说话人或台词不符', checked['issues'][0]['message'])
        new = take('station-voice', 33)
        approved = self.call('pipeline_state')['published']['voice-assets']['outputs']['audio']
        self.assertEqual({ref['id'] for ref in approved}, {new, second})
        self.submit_and_review('cues', action='voice', line_id='station-voice', asset_id=new)
        self.assertEqual(changes()['issues'], [])
        with self.export() as archive:
            self.assertCountEqual([archive.read(n) for n in archive.namelist() if n.endswith('.wav')],
                                  [tone(22), tone(33)])

    def test_online_cg_and_audio_share_provider_and_review_records(self):
        style = self.resources.note('character-design', '凛', {'prompt': 'blue coat'}, project=self.project)
        self.review('character-overview', references=[{'kind': 'character-design', 'id': style}])
        portrait = self.submit_and_review('portrait-baseline', character_id=style,
                                          asset_id=self.asset('master.png', png()))['portrait']
        design = self.resources.note('cg-design', 'Departure', {'scenario_id': self.scenario_id,
            'line_id': 'station-exit', 'prompt': 'An empty platform'}, project=self.project)
        def online(job, options, provider):
            self.assertEqual(options['prompt'], 'An empty platform, blue coat, wide shot')
            directory = job.directory / 'images'
            directory.mkdir()
            (directory / 'event.png').write_bytes(png(32, 24))
            job.update(images=[{'name': 'event.png', 'label': 'Fixture'}], provider_request={'model': provider['id']})
        providers = self.service.images.api_providers
        with patch.object(providers, 'resolve_node_model', return_value=(
                {'id': 'fixture', 'base_url': 'https://example.com/v1'}, {'id': 'fixture-image'})), \
                patch.object(self.service.images, 'online_generate', online):
            job = self.run_stage('cg-assets', 'production_cg_submit', design_id=design,
                                 portrait_asset_id=portrait['id'], prompt='wide shot')
            self.wait_job(job)
            replay = self.service.invoke('image_replay', {'id': job['id']})
            self.assertEqual(self.wait_job(replay)['options']['replay_of'], job['id'])
        cg = self.submit_and_review('cg-assets', design_id=design, portrait_asset_id=portrait['id'],
                                    job_id=job['id'])['image']
        self.assertEqual(cg['generation']['job_id'], job['id'])
        self.assertEqual(cg['generation']['references']['portrait'], portrait['id'])
        with patch.object(self.service.media, 'request_audio', return_value=(b'ID3 fixture', {'request_id': 'fixture'})) as request:
            bgm = self.submit_and_review('music-assets', line_id='station-open', name='Departure',
                                         engine='elevenlabs', prompt='Quiet strings', seconds=8)
            request.assert_called_once_with('music', {'prompt': 'Quiet strings', 'music_length_ms': 8000,
                                            'model_id': 'music_v2_5', 'force_instrumental': True})
        usage = self.call('pipeline_usage', run_id=bgm['workflow_run_id'])
        self.assertEqual(usage['totals']['audio_requested_seconds'], 8)
        self.assertEqual(usage['totals']['provider_calls'], 1)

    def wait_job(self, job):
        limit = monotonic() + 5
        while True:
            state = self.service.images.jobs.get(job['id'])
            if state['state'] not in ('queued', 'running') or monotonic() >= limit:
                break
            sleep(.02)
        self.assertEqual(state['state'], 'done', state)
        return state

    def test_comfyui_masked_candidate_keeps_mother_and_mask_provenance(self):
        self.service.invoke('plugin_set_enabled', {'id': 'comfyui', 'enabled': True})
        self.service.invoke('plugin_save_settings', {'id': 'comfyui', 'values': {'checkpoint': 'fixture.safetensors'}})
        master = self.submit_and_review('portrait-baseline', character_id=self.character,
                                        asset_id=self.asset('master.png', png()))['portrait']
        mask = self.asset('face-mask.png', png(fill=(255, 255, 255, 255)))
        def execute(job, base, plan, graph):
            self.assertEqual(graph['17']['class_type'], 'LoadImageMask')
            self.assertEqual(graph['19']['inputs']['mask'], ['17', 0])
            self.assertEqual(graph['24']['inputs']['alpha'], ['15', 1])
            self.assertEqual(graph['25']['inputs']['mask'], ['17', 0])
            directory = job.directory / 'images'
            directory.mkdir()
            (directory / 'variant.png').write_bytes(png())
            job.update(images=[{'name': 'variant.png', 'label': 'Fixture'}])
        connector = self.service.production_images.comfy
        with patch.object(connector, 'upload', side_effect=lambda _, name, blob: name), patch.object(connector, 'execute_graph', execute):
            job = self.run_stage('portrait-face', 'production_portrait_submit', base_asset_id=master['id'],
                                 mask_asset_id=mask, prompt='relax the eyebrows', seed=24)
            state = self.wait_job(job)
            replay = self.service.invoke('image_replay', {'id': job['id']})
            self.assertEqual(self.wait_job(replay)['options']['replay_of'], job['id'])
        jobs = self.call('production_media_options', node='portrait-face')['jobs']
        self.assertEqual({row['id'] for row in jobs}, {job['id'], replay['id']})
        chosen = self.submit_and_review('portrait-face', job_id=job['id'], base_asset_id=master['id'])['portrait']
        self.assertEqual(chosen['generation']['job_id'], job['id'])
        self.assertEqual(state['options']['mask_asset_id'], mask)
        self.assertEqual(state['options']['seed'], 24)


if __name__ == '__main__':
    unittest.main()
