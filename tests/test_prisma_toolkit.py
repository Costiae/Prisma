"""Exercise the toolkit from a directory that does not contain Studio or any models."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from prisma_toolkit.scenario import draft_scenario, parse_scenario

ROOT = Path(__file__).resolve().parents[1]


class Toolkit(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(ROOT / 'prisma_toolkit', self.root / 'prisma_toolkit',
                        ignore=shutil.ignore_patterns('__pycache__'))

    def cli(self, *args, status=0):
        # A developer may run these tests during an active production session.
        env = {k: v for k, v in os.environ.items() if k not in ("PRISMA_PROJECT", "PRISMA_RUN")}
        result = subprocess.run([sys.executable, '-B', '-E', '-S', '-X', 'utf8', '-m', 'prisma_toolkit', *args],
                                cwd=self.root, capture_output=True, encoding='utf-8', env=env)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout if not status else result.stderr

    def write(self, name, obj):
        (self.root / name).write_text(json.dumps(obj), encoding='utf-8')

    def test_layered_actor_carries_across_lines_and_tracks_only_visible_assets(self):
        data, _ = draft_scenario("一\n二\n三\n四", {}, None)
        self.write("draft.json", data)
        for f in ("base", "calm", "cry", "other"):
            (self.root / (f + ".png")).write_bytes(f.encode())

        def pose(face):
            return {"show": {"actor": "a", "size": [500, 800], "pos": [0.32, 0],
                             "layers": [{"at": [0, 200], "file": "base.png"},
                                        {"at": [0, 0], "file": face + ".png"}]}}

        cues = {"1:1": {"1": [pose("calm"), {"show": {"actor": "b", "file": "other.png"}}],
                        "2": [pose("cry")], "4": [{"hide": "a"}]}}
        self.write("cues.json", cues)
        opts = ["--cues", "cues.json"]
        before = json.loads(self.cli("review", "draft.json", *opts))
        self.write("before.json", before)
        rows = before["timeline"]
        self.assertEqual(set(rows[2]["files"]), {"cry.png", "base.png", "other.png"})
        self.assertEqual(rows[3]["actors"], {"b": "other.png"})
        (self.root / "cry.png").write_bytes(b"new")
        delta = json.loads(self.cli("review", "draft.json", *opts, "--before", "before.json"))
        self.assertEqual([c["id"] for c in delta["changes"]], [r["id"] for r in rows[1:3]])
        self.cli("build", "draft.json", "out", *opts)
        script = (self.root / "out/game/script.rpy").read_text("utf8")
        self.assertEqual(script.count("Composite((500, 800), (0, 200)"), 2)
        self.assertIn("as sprite_1 at Transform(pos=(0.32, 0.0)", script)
        self.assertEqual(len(list((self.root / "out/game/prisma_assets").iterdir())), 4)
        for invalid in ({"size": [0, 10]}, {"layers": []}, {"pos": [True, 1]},
                        {"layers": [{"file": "calm.png", "at": [500, 0]}]},
                        {"height": "1) malicious"}, {"file": "other.png"}):
            self.write("bad.json", {"1:1": {"1": [{"show": {**pose("calm")["show"], **invalid}}]}})
            self.assertIn("scene 1:1", self.cli("review", "draft.json", "--cues", "bad.json", status=2))

    def test_raw_to_build_and_revise_in_isolation(self):
        source = ROOT / 'examples' / 'crossing'
        self.cli('draft', source / 'raw.md', 'draft.json', '--speakers', source / 'speakers.json')
        self.assertEqual({p.name for p in self.root.iterdir()}, {'prisma_toolkit', 'draft.json'})
        data = json.loads((self.root / 'draft.json').read_text(encoding='utf-8'))
        target = data['chapters'][0]['scenes'][0]['lines'][1]
        self.write('cues.json', {'by_line_id': {target['id']: [{'voice': 'take.wav'}]}})
        take = self.root / 'take.wav'
        take.write_bytes(b'original')
        (self.root / 'sample.ttf').write_bytes(b'font')
        options = ['--cues', 'cues.json', '--font', 'sample.ttf']
        before = json.loads(self.cli('review', 'draft.json', *options))
        self.write('baseline.json', before)
        target['text'] = 'You already paid.'
        self.write('new.json', data)
        diff = ['review', 'new.json', *options, '--before', 'baseline.json', '--changes-only']
        report = json.loads(self.cli(*diff))
        self.assertEqual([r['id'] for r in report['changes']], [target['id']])
        self.assertNotIn('timeline', report)
        self.assertEqual(report['issues'][0]['code'], 'voice_unchanged_after_edit')
        take.write_bytes(b'retake')
        updated = json.loads(self.cli(*diff))
        self.assertEqual(updated['issues'], [])
        self.assertIn('files', updated['changes'][0]['after'])
        self.cli('build', 'new.json', 'out', *options)
        script = (self.root / 'out/game/script.rpy').read_text(encoding='utf-8').splitlines()
        for row in before['timeline']:
            self.assertIn(f"# {row['scene']}/{row['index']}", script[row['script_line'] - 1])
        self.assertEqual({p.read_bytes() for p in (self.root / 'out/game/prisma_assets').iterdir()},
                         {b'retake', b'font'})
        self.assertIn('already exists', self.cli('build', 'draft.json', 'out', status=2))
        self.assertIn('requires --before', self.cli('review', 'draft.json', '--changes-only', status=2))

    def test_reuse_shifted_text_without_guessing_repeated_speakers(self):
        raw = '# 夜\n「はい」\n「はい」\n「駅です」'
        original, _ = draft_scenario(raw, {'2': 'A', '3': 'B', '4': 'A'}, None)
        shifted, pending = draft_scenario('\n' + raw, {}, None, previous=original)
        self.assertEqual(pending, [])
        old = parse_scenario(original)[0].lines
        lines = parse_scenario(shifted)[0].lines
        self.assertEqual([(r.id, r.speaker) for r in old], [(r.id, r.speaker) for r in lines])
        self.assertEqual(lines[0].source, 3)
        inserted, pending = draft_scenario(raw + '\n雨', {}, None, previous=original)
        self.assertEqual(pending, [2, 3])
        self.assertEqual(parse_scenario(inserted, allow_unresolved=True)[0].lines[2].id, old[2].id)

    def test_effects_across_scenes_and_same_name_replacement(self):
        doc, _ = draft_scenario('One\nTwo\n---\nThree\nFour', {}, None)
        self.write('doc.json', doc)
        for name in ('sky.png', 'actor.png', 'cue.wav'):
            (self.root / name).write_bytes(name.encode())
        self.write('cues.json', {
            '1:1': {'1': [{'background': 'sky.png'}, {'show': {'actor': 'M', 'file': 'actor.png'}},
                          {'music': {'file': 'cue.wav', 'loop': True}}, {'sound': 'cue.wav'}]},
            '1:2': {'2': [{'hide': 'M'}, {'music': None}]},
        })
        args = ['review', 'doc.json', '--cues', 'cues.json']
        first = json.loads(self.cli(*args))
        rows = first['timeline']
        self.assertEqual(rows[2]['actors'], {'M': 'actor.png'})
        self.assertTrue(rows[2]['music']['loop'])
        self.assertEqual(rows[2]['sounds'], [])
        self.assertEqual(rows[3]['actors'], {})
        self.assertIsNone(rows[3]['music'])
        self.write('base.json', first)
        (self.root / 'actor.png').write_bytes(b'new expression')
        result = json.loads(self.cli(*args, '--before', 'base.json'))
        self.assertEqual([c['id'] for c in result['changes']], [r['id'] for r in rows[:3]])
        self.write('bad.json', {'version': 1, 'lines': 2, 'timeline': [rows[0], rows[0]]})
        self.assertIn('duplicate', self.cli(*args, '--before', 'bad.json', status=2))
