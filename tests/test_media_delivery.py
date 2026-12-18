"""Export the same approved-form Scenario with and without an audiovisual cue sheet."""

from base64 import b64decode
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import wave
from zipfile import ZipFile

from image_toolkit import ImageToolkit
from prisma_mcp import PrismaMCP
from script_story import inspect_story


PIXEL = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aKVoAAAAASUVORK5CYII=')
SCENARIO = {'version': 1, 'chapters': [{
    'id': '1', 'title': '夜の駅', 'scenes': [{
        'id': '1:1', 'lines': [{'id': 'station-voice', 'speaker': '凛', 'text': '終電が来た。'},
                               {'id': 'station-exit', 'speaker': None, 'text': 'ホームから出た。'}],
    }],
}]}


def tone(value):
    buffer = BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        wav.writeframes(struct.pack('<80h', *([value, -value] * 40)))
    return buffer.getvalue()


class MediaDelivery(unittest.TestCase):
    def setUp(self):
        workdir = TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        home = Path(workdir.name)
        self.images = ImageToolkit(Path(__file__).resolve().parents[1], workspace=home,
                                   reference=home / 'reference', use_existing=False)
        self.prisma = PrismaMCP(self.images, 'http://localhost:8765')

    def export(self, **data):
        result = self.prisma.invoke('renpy_export', {'scenario': SCENARIO, **data})
        return ZipFile(result['path'])

    def test_text_and_media_exports_preserve_the_same_anchored_dialogue(self):
        with self.export() as plain:
            script = plain.read('game/script.rpy').decode()
            self.assertIn('終電が来た。', script)
            self.assertFalse(any(name.startswith('game/prisma_assets/') for name in plain.namelist()))

        files = {'station.png': PIXEL, 'score.wav': tone(30), 'door.wav': tone(60),
                 'voice.wav': tone(90), 'voice-new.wav': tone(120)}
        asset_ids = {name: self.images.resources.register_asset(name, blob=blob)['id'] for name, blob in files.items()}
        cues = {'by_line_id': {'station-voice': [
            {'background': 'station.png'}, {'show': {'actor': '凛', 'file': 'station.png'}},
            {'music': {'file': 'score.wav', 'loop': True}}, {'sound': 'door.wav'}, {'voice': 'voice.wav'},
        ], 'station-exit': [{'music': {'file': 'score.wav', 'loop': False}}, {'music': None}]}}
        replaced = self.prisma.invoke('script_bind', {'scenario': SCENARIO, 'cues': cues, 'scene': '1:1',
                     'index': 1, 'line_id': 'station-voice', 'cue': {'voice': 'voice-new.wav'}, 'asset_ids': asset_ids})
        self.assertNotIn('voice.wav', replaced['used_assets'])
        self.assertEqual(replaced['points'][0]['id'], 'station-voice')
        with self.export(cues=replaced['cues'], asset_ids=asset_ids) as media:
            script = media.read('game/script.rpy').decode()
            self.assertEqual(script, replaced['script'])
            expected = {'game/' + name for name in replaced['managed_assets']}
            self.assertTrue(expected.issubset(media.namelist()))
            self.assertCountEqual([media.read(name) for name in expected], [
                files['station.png'], files['score.wav'], files['door.wav'], files['voice-new.wav']])
            playback = [row for row in inspect_story({'text': script, 'label': 'scene_1_1'})['rows']
                        if row.get('action') == 'music']
            self.assertEqual([row['loop'] for row in playback], [True, False])
            self.assertLess(script.index('    voice '), script.index('終電が来た。'))
            self.assertLess(script.index('    stop music'), script.index('ホームから出た。'))

    def test_review_reuses_rule_draft_ids_and_reports_only_affected_lines(self):
        def call(tool, **args):
            return self.prisma.invoke(tool, args)

        raw = '# 夜の駅\n「終電が来た。」\nホームから出た。'
        original = call('scenario_draft', raw=raw, speakers={'2': '凛'}, mode='rules')
        shifted = call('scenario_draft', raw='\n' + raw, previous=original['scenario'], mode='rules')
        self.assertFalse(shifted['pending'])
        before = call('script_review', scenario=original['scenario'])
        after = call('script_review', scenario=shifted['scenario'], before=before, changes_only=True)
        self.assertEqual(after['changes'], [])
        self.assertNotIn('timeline', after)
        shifted['scenario']['chapters'][0]['scenes'][0]['lines'][1]['direction'] = '遠くを見る'
        change = call('script_review', scenario=shifted['scenario'], before=before, changes_only=True)
        self.assertEqual(change['changes'][0]['after'], {'direction': '遠くを見る'})
        with self.assertRaisesRegex(ValueError, '请选择项目'):
            call('script_review')

    def test_legacy_and_invalid_bgm_settings(self):
        asset = self.images.resources.register_asset('score.wav', blob=tone(30))
        args = {'scenario': SCENARIO, 'asset_ids': {'score.wav': asset['id']}}
        legacy = self.prisma.invoke('script_preview', {**args, 'cues': {
            'by_line_id': {'station-voice': [{'music': 'score.wav'}]}}})
        music = next(line for line in legacy['script'].splitlines() if line.strip().startswith('play music'))
        self.assertTrue(music.endswith('.wav"'))
        with self.assertRaisesRegex(ValueError, 'boolean loop'):
            self.prisma.invoke('script_preview', {**args, 'cues': {
                'by_line_id': {'station-voice': [{'music': {'file': 'score.wav', 'loop': 'no'}}]}}})

    def test_chapter_brief_uses_the_published_scenario(self):
        resources = self.images.resources
        project = resources.save_project({'title': 'Station', 'raw': 'The station', 'scenario': SCENARIO})['id']

        def call(tool, **data):
            return self.prisma.invoke(tool, {'project_id': project, **data})

        call('pipeline_action', node='raw', decision='pass', base='', capture_project=True)
        approved = call('pipeline_action', node='scenario', decision='pass', base='', capture_project=True)['changed']['scenario']
        evidence = {'1:1': {'summary': '凛发现末班车到站。', 'line_ids': ['station-voice']}}
        run = call('pipeline_run', node='chapter-brief', arguments={'chapter_id': '1', 'summaries': evidence})
        self.assertEqual(run['brief']['scenario_version'], approved['id'])
        self.assertEqual(run['brief']['scenes'][0]['evidence'][0]['text'], '終電が来た。')
        published = call('pipeline_action', node='chapter-brief', decision='pass', base='', run_id=run['workflow_run_id'])
        self.assertEqual(published['changed']['chapter-brief']['outputs']['brief'][0]['id'], run['brief']['id'])
        evidence['1:1']['line_ids'] = ['invented-line']
        with self.assertRaisesRegex(ValueError, '台词 ID'):
            call('pipeline_run', node='chapter-brief', arguments={'summaries': evidence})

    def test_published_asset_briefs_link_scenario_and_actual_line_ids(self):
        resources = self.images.resources
        project = resources.save_project({'title': 'Station', 'raw': '# Station\nThe train arrived.'})['id']
        self.prisma.invoke('pipeline_action', {'project_id': project, 'node': 'raw', 'decision': 'pass', 'base': '',
                                              'capture_project': True})
        plan = self.prisma.invoke('scenario_production_import', {'project_id': project, 'annotations': [{
            'scenes': [{'at': 2, 'place': 'Station', 'background': 'Empty platform', 'music': 'Slow strings'}],
            'dialogue': [], 'viewpoint': [], 'music': [], 'characters': [],
            'cg': [{'at': 2, 'title': 'Train', 'composition': 'Train in motion', 'why': 'Arrival'}],
        }]})
        published = self.prisma.invoke('scenario_production_publish', {'project_id': project, 'id': plan['id'],
                                      'base': '', 'style': {'summary': 'Train arrival', 'background': 'Pencil', 'music': 'Strings'}})
        scene = resources.library.get('scene-design', published['scene_ids']['1:1'])['metadata']
        cg = resources.library.get('cg-design', published['cg_ids']['cg-2'])['metadata']
        self.assertEqual(scene['background_request']['line_id'], 'raw-2')
        self.assertEqual(scene['music_prompts'][0]['line_id'], 'raw-2')
        self.assertEqual(cg['line_id'], 'raw-2')
        self.assertEqual(cg['scenario_id'], published['scenario_id'])
        self.assertEqual(scene['scenario_id'], published['scenario_id'])


if __name__ == '__main__':
    unittest.main()
