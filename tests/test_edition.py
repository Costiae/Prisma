"""A fresh portable work must also work outside the tool repository."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from prisma_toolkit.edition import run_edition
from prisma_toolkit.workspace import Work


class EditionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.work = Work.init(self.home / 'original')
        self.root = self.work.root
        self.spec = {
            'version': 1, 'title': 'Ferry </script>', 'style': 'ja', 'hide_viewpoint': True,
            'scenario': 'scenario/script.json', 'cues': 'direction/cues.json',
            'media': 'assets', 'font': 'assets/type.ttf', 'include': ['source/original.md'],
            'handoff': '.prisma/decisions/next.md',
            'cast': {'ferryman': {'name': 'Mara', 'size': [400, 1000], 'pos': [.28, 0],
                                 'layers': [{'file': 'body.png', 'at': [0, 300]}],
                                 'expressions': {tag: [{'file': tag+'.png', 'at': [0, 0]}]
                                                 for tag in ('quiet', 'startled', 'smiling')}}}
        }
        self.lines = [
            dict(id='a', viewpoint='reader', speaker='ferryman', text='「Yesterday?」'),
            dict(id='b', viewpoint='ferryman', speaker='ferryman', text='（Again）', direction='thought'),
            dict(id='c', viewpoint='reader', speaker='ferryman', text='Not again', direction='thought'),
            dict(id='d', viewpoint='reader', text='Lights out.'),
            dict(id='e', viewpoint='reader', speaker='reader', text='Wait!'),
        ]
        self.cues = {'by_line_id': {
            'a': [{'background': 'pier.jpg'}, {'show': {'actor': 'ferryman', 'expression': 'quiet'}},
                  {'music': {'file': 'theme.ogg', 'loop': False}}],
            'b': [{'show': {'actor': 'ferryman', 'expression': 'startled'}}],
            'd': [{'hide': 'ferryman'}, {'music': None}],
        }}
        for name in ['body.png', 'quiet.png', 'startled.png', 'smiling.png', 'theme.ogg', 'pier.jpg', 'type.ttf']:
            (self.root / 'assets' / name).write_bytes(name.encode())
        for name in ['source/original.md', 'source/private.txt', '.prisma/decisions/next.md', 'assets/unused.png']:
            (self.root / name).write_text('local', encoding='utf-8')
        self.write()

    def write(self):
        chapter = dict(id='1', title='Ferry', scenes=[dict(id='1:1', lines=self.lines)])
        for path, obj in [('direction/edition.json', self.spec), ('direction/cues.json', self.cues),
                          ('scenario/script.json', dict(version=1, chapters=[chapter]))]:
            (self.root / path).write_text(json.dumps(obj), encoding='utf-8')

    def output(self, target, work=None):
        return Path(run_edition(work or self.work, target)['output'])

    def test_one_stage_two_outputs(self):
        out = self.output('both')
        report = json.loads((out / 'review.json').read_text(encoding='utf-8'))
        html = (out / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('Ferry </script>', html)
        self.assertNotIn(str(self.root), html)
        payload = json.loads(html.split('id="payload">')[1].split('</script>')[0])
        self.assertEqual(payload['lines'], report['timeline'])
        script = (out / 'renpy/game/script.rpy').read_text(encoding='utf-8')
        a, b, c, d, e = report['timeline']
        self.assertEqual((a['speaker'], a['text']), ('Mara', '「Yesterday?」'))
        self.assertEqual((b['speaker'], b['text'], b['actors']), (None, 'Again', {}))
        self.assertEqual((c['speaker'], c['text']), ('Mara', '（Not again）'))
        self.assertIn('startled.png', c['files'])
        self.assertEqual(c['actors']['ferryman']['pos'], [.28, 0])
        self.assertFalse(c['music']['loop'])
        self.assertFalse(d['actors'])
        self.assertIsNone(d['music'])
        self.assertEqual(e['text'], '「Wait!」')
        for row in payload['lines']:
            self.assertIn(row['text'], script)
            for name in row['files'].values():
                self.assertIn(name, payload['media'])
                self.assertTrue((out / 'renpy/game' / name).is_file())
        self.assertEqual(self.work.inspect('inspect')['untracked'], [])

    def test_reader_metadata_and_voice_travel_with_work(self):
        self.spec['player'] = 'direction/player.json'
        config = {'version': 1, 'lines': {'a': {'alternate': '声</script>', 'particles': 2, 'event': True}}}
        player = self.root / self.spec['player']
        player.write_text(json.dumps(config), encoding='utf-8')
        self.cues['by_line_id']['a'].append({'voice': 'line.ogg'})
        (self.root / 'assets/line.ogg').write_bytes(b'voice')
        self.write()
        html = (self.output('web') / 'index.html').read_text(encoding='utf-8')
        payload = json.loads(html.split('id="payload">')[1].split('</script>')[0])
        self.assertEqual(payload['player'], config)
        self.assertEqual(payload['lines'][0]['voice'], 'line.ogg')
        self.assertIsNone(payload['lines'][1]['voice'])
        self.assertNotIn('声</script>', html)
        for name in ('shell.css', 'reader.js', 'home.js', 'mixer.js', 'staging.js'):
            self.assertNotIn('/*' + name + '*/', html)
        with zipfile.ZipFile(self.output('pack') / 'edition.zip') as z:
            self.assertEqual(json.loads(z.read(self.spec['player'])), config)
            self.assertIn('assets/line.ogg', z.namelist())
        for lines in ({'unknown': {}}, {'b': {'particles': 9}}, {'b': {'script': 'x'}}, {'b': {'center': 1}}):
            config['lines'] = lines
            player.write_text(json.dumps(config), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'player'):
                self.output('web')
        self.spec['player'] = '../other.json'
        self.write()
        with self.assertRaises(ValueError):
            self.output('pack')

    def test_title_shortcuts_and_music_envelopes(self):
        self.spec['player'] = 'direction/player.json'
        self.write()
        player = self.root / self.spec['player']
        opts = dict(version=1, cover='b', titleBreak=3, highlights={'a': 'Boarding'}, accent='#d8b47c',
                    lines={'a': {'fadeMs': 0}, 'd': {'fadeMs': 1750}})
        player.write_text(json.dumps(opts), encoding='utf8')
        out = self.output('both')
        html = (out / 'index.html').read_text(encoding='utf8')
        data = json.loads(html.split('id="payload">')[1].split('</script>')[0])
        self.assertEqual(data['player'], opts)
        self.assertIn('id="homeRail"', html)
        self.assertIn('id="startBtn"', html)
        self.assertIn('id="quitBtn"', html)
        self.assertIn('data-page="extra"', html)
        self.assertIn('id="quickMenu"', html)
        self.assertIn('id="debugSlot"', html)
        self.assertIn('id="bgmBanner"', html)
        self.assertIn('id="dock"', html)
        theme = (out / 'renpy/game/prisma_theme.rpy').read_text(encoding='utf8')
        self.assertIn('PRISMA_ACCENT = "#d8b47c"', theme)
        self.assertIn('screen prisma_review_dock():', theme)
        self.assertIn('screen file_slots(title):', theme)
        self.assertIn('screen extra():', theme)
        self.assertIn('key "K_F5" action QuickSave()', theme)
        self.assertIn('key "K_F11" action Preference("display", "toggle")', theme)
        for change in [{'cover': 'gone'}, {'titleBreak': 0}, {'highlights': {'x': 'gone'}},
                       {'highlights': {'a': ''}}, {'highlights': []}, {'accent': 'gold'}, {'accent': '#123'},
                       {'palette': {'preset': 'unknown'}}, {'palette': {'tone': 'sepia'}},
                       {'palette': {'font': 'mono'}}, {'palette': {'primary': 'red'}},
                       {'palette': {'secondary': '#12345'}}, {'palette': {'extra': 1}},
                       *[{'lines': {'a': {'fadeMs': v}}} for v in [-1, 5001, True, '400']]]:
            with self.subTest(change=change):
                player.write_text(json.dumps({**opts, **change}), encoding='utf8')
                with self.assertRaisesRegex(ValueError, 'player'):
                    self.output('web')

    def test_palette_color_set_drives_html_and_renpy_tokens(self):
        self.spec['player'] = 'direction/player.json'
        self.write()
        opts = dict(version=1, palette=dict(preset='sakura', tone='light', font='serif', primary='#c4536e', secondary='#5b82a8'))
        (self.root / self.spec['player']).write_text(json.dumps(opts), encoding='utf8')
        out = self.output('both')
        html = (out / 'index.html').read_text(encoding='utf8')
        self.assertNotIn('/*palette.css*/', html)
        self.assertIn('--accent:#c4536e', html)
        self.assertIn('--secondary:#5b82a8', html)
        self.assertIn('--on-accent:#ffffff', html)
        self.assertIn('--font-story:"Source Han Serif SC"', html)
        theme = (out / 'renpy/game/prisma_theme.rpy').read_text(encoding='utf8')
        self.assertIn('PRISMA_TONE = "light"', theme)
        self.assertIn('PRISMA_ACCENT = "#c4536e"', theme)
        self.assertIn('PRISMA_SECONDARY = "#5b82a8"', theme)
        self.assertIn('PRISMA_ON_ACCENT = "#ffffff"', theme)
        self.assertIn('PRISMA_SCRIM_6 =', theme)

    def test_asset_inspector_uses_identity_and_never_scans_directory(self):
        cast = self.spec['cast']['ferryman']
        # Two names can intentionally share a file, while camera placement is independent.
        cast['expressions']['thinking'] = cast['expressions']['quiet']
        self.cues['by_line_id']['c'] = [
            {'show': {'actor': 'ferryman', 'expression': 'thinking', 'pos': [.63, 0]}},
            {'show': {'actor': 'bird', 'file': 'bird.png'}}, {'background': 'sunset.jpg'}]
        self.spec.update(images=['detail.png'], player='direction/options.json')
        (self.root / self.spec['player']).write_text(
            json.dumps(dict(version=1, lines={'c': {'event': True}})), encoding='utf8')
        for name in ['bird.png', 'sunset.jpg', 'detail.png']:
            (self.root / 'assets' / name).write_bytes(name.encode())
        self.write()
        def payload(folder):
            html = (folder / 'index.html').read_text(encoding='utf8')
            self.assertNotIn('/*inspector.', html)
            return json.loads(html.split('id="payload">')[1].split('</script>')[0])
        public = payload(self.output('web'))
        self.assertFalse(public['catalog']['complete'])
        for name in ['detail.png', 'smiling.png', 'startled.png']:
            self.assertNotIn(name, public['catalog']['files'])
        out = self.output('assets')
        data = payload(out)
        catalog = json.loads((out / 'assets.json').read_text(encoding='utf8'))
        self.assertEqual(catalog, data['catalog'])
        self.assertTrue(catalog['complete'])
        self.assertNotIn('unused.png', catalog['files'])
        for name in ['detail.png', 'smiling.png', 'startled.png']:
            self.assertNotIn(catalog['files'][name], public['media'])
        self.assertTrue(set(catalog['files'].values()) <= data['media'].keys())
        self.assertNotIn(str(self.root), json.dumps(catalog))
        items = {(x['kind'], x['title']): x for x in catalog['items']}
        self.assertEqual(items['pose', 'quiet']['uses'], [{'first': 'a', 'last': 'a'}])
        self.assertEqual(items['pose', 'thinking']['uses'], [{'first': 'c', 'last': 'c'}])
        self.assertEqual(items['pose', 'bird.png']['uses'], [{'first': 'c', 'last': 'e'}])
        self.assertFalse(items['pose', 'smiling']['uses'])
        self.assertFalse(items['pose', 'startled']['uses'])
        self.assertEqual(items['pose', 'quiet']['layers'][0]['at'], [0, 300])
        self.assertIn(('cg', 'sunset.jpg'), items)
        self.assertIn(('background', 'sunset.jpg'), items)
        self.assertIn(('image', 'detail.png'), items)
        self.assertIn(('layer', 'smiling.png'), items)
        with zipfile.ZipFile(self.output('pack') / 'edition.zip') as z:
            self.assertIn('assets/detail.png', z.namelist())
        for value in ['../private.png', 'theme.ogg', 'missing.png', None]:
            self.spec['images'] = [value]
            self.write()
            with self.assertRaises(ValueError):
                self.output('assets')

    def test_round_trip_and_detect_changed_media(self):
        before = self.output('both')
        pack = self.output('pack') / 'edition.zip'
        moved = self.home / 'another folder' / '渡口'
        with zipfile.ZipFile(pack) as z:
            names = z.namelist()
            self.assertIn('assets/smiling.png', names)
            self.assertIn('.prisma/decisions/next.md', names)
            self.assertIn('source/original.md', names)
            self.assertNotIn('source/private.txt', names)
            self.assertNotIn('assets/unused.png', names)
            self.assertFalse(any(p.startswith('.prisma/runs/') and not p.endswith('/') for p in names))
            z.extractall(moved)
        work = Work(moved)
        self.assertEqual(work.project, self.work.project)
        self.assertGreater(run_edition(work, 'verify')['verified'], 10)
        after = self.output('both', work)
        for name in ('review.json', 'index.html', 'renpy/game/script.rpy'):
            self.assertEqual((before / name).read_bytes(), (after / name).read_bytes())
        self.assertEqual(work.inspect('inspect')['untracked'], [])
        (moved / 'assets/quiet.png').write_bytes(b'new')
        with self.assertRaisesRegex(ValueError, 'quiet.png'):
            run_edition(work, 'verify')
        (moved / 'assets/smiling.png').unlink()
        with self.assertRaisesRegex(ValueError, 'smiling.png'):
            run_edition(work)
        self.assertEqual(work.inspect()['active'], [])

    def test_paths_and_unknown_references_fail_closed(self):
        for name in ['../other', 'source/../assets/quiet.png', 'C:/secret', '.prisma/runs/x',
                     'assets/aux.txt', '/etc/passwd', r'assets\quiet.png', 'assets//quiet.png']:
            with self.subTest(name=name):
                self.spec['include'] = [name]
                self.write()
                with self.assertRaises(ValueError):
                    self.output('pack')
        self.spec['include'] = []
        self.cues['by_line_id']['b'][0]['show']['expression'] = 'missing'
        self.write()
        with self.assertRaisesRegex(ValueError, 'unknown expression'):
            run_edition(self.work)
        self.assertEqual(self.work.inspect()['active'], [])

    def test_pov_hide_does_not_revive_exited_character(self):
        self.cues['by_line_id']['b'] = [{'hide': 'ferryman'}]
        del self.cues['by_line_id']['d']
        self.write()
        rows = json.loads((self.output('check') / 'review.json').read_text(encoding='utf-8'))['timeline']
        self.assertFalse(rows[2]['actors'])

    def test_verbatim_text_only_and_run_isolation(self):
        (self.root / 'direction/text.json').write_text(
            json.dumps(dict(version=1, scenario=self.spec['scenario'])), encoding='utf8')
        ident = self.work.start()['id']
        args = (self.work, 'web', 'direction/text.json', ident)
        out = Path(run_edition(*args)['output'])
        with self.assertRaisesRegex(ValueError, 'already exists'):
            run_edition(*args)
        self.assertEqual(self.work.finish(ident)['outside_run'], {})
        rows = json.loads((out / 'review.json').read_text(encoding='utf-8'))['timeline']
        self.assertEqual(rows[1]['speaker'], 'ferryman')
        self.assertEqual(rows[1]['text'], '（Again）')
        self.assertTrue((out / 'index.html').is_file())
