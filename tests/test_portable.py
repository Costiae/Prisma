"""End-to-end checks. Run with python3 -m unittest discover -s tests."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from zipfile import ZipFile

from prisma_toolkit.workspace import Work
from prisma_toolkit.scenario import draft_scenario, read_mapping

ROOT = Path(__file__).resolve().parents[1]
LINE = 'line-3a71bbba3a9ba846-3'


def cli(folder, *args, fail=False, offline=False):
    env = os.environ.copy()
    if offline:
        env['PATH'] = ''
    command = ['-m', 'prisma_toolkit.portable'] if folder == ROOT else [str(folder/'go.py')]
    proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', *command, *args], env=env,
                          cwd=folder, text=True, capture_output=True, encoding='utf-8')
    if fail:
        assert proc.returncode, proc.stdout
        return proc.stdout+proc.stderr
    assert not proc.returncode, proc.stderr
    return proc.stdout.strip()


def change(folder, text='Keep it.'):
    p = folder/'work/scenario/main.json'
    p.write_text(p.read_text('utf8').replace('Keep the change.', text), 'utf8')


def tones(folder):
    import math
    import struct
    for i in (1, 2):
        with wave.open(str(folder/f'work/assets/tone{i}.wav'), 'wb') as f:
            f.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            f.writeframes(b''.join(struct.pack('<h', int(9000*math.sin(i*n*.1))) for n in range(24000)))
    spec = dict(version=1, edition='direction/edition.json', methods={'a': 'A', 'b': 'B'},
                tests={LINE: dict(a='assets/tone1.wav', b='assets/tone2.wav')})
    (folder/'work/direction/voices.json').write_text(json.dumps(spec), encoding='utf8')


class Portable(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.temp = Path(scratch.name)
        self.a = self.temp/'设备 A'
        self.b = self.temp/'设备 B'
        self.c = self.temp/'new'
        # Construct a legacy project from the public example without a binary fixture.
        v1 = self.temp/'old'
        work = Work.init(v1/'work')
        src = ROOT/'examples/crossing'
        text = (src/'raw.md').read_text('utf8')
        doc, _ = draft_scenario(text, read_mapping(src/'speakers.json'), None)
        (work.root/'source/original.md').write_text(text, encoding='utf8')
        (work.root/'scenario/main.json').write_text(json.dumps(doc), encoding='utf8')
        (work.root/'direction/next.md').write_text('Check the ending', encoding='utf8')
        (work.root/'direction/edition.json').write_text(json.dumps(
            dict(version=1, scenario='scenario/main.json', title='Last Crossing', handoff='direction/next.md',
                 include=['source/original.md'])), encoding='utf8')
        (v1/'snapshot.json').write_text(json.dumps(dict(version=1, project=work.project['id'])), encoding='utf8')
        self.bundle = Path(cli(ROOT, 'pack', '--project', v1))
        cli(ROOT, 'restore', self.bundle, '--to', self.a)
        cli(ROOT, 'restore', self.bundle, '--to', self.b)

    def test_preview_and_integrity(self):
        cli(self.a, 'verify')
        self.assertTrue(Path(cli(self.a, 'preview')).is_file())
        for name in ('play.html', 'start.template', 'work/source/original.md'):
            (self.a/name).unlink()
            self.assertIn(name, cli(self.a, 'verify', fail=True))

    def test_delta_new_working_files_and_deletion(self):
        for name in ('reviews/user.json', 'assets/pending.txt', '.prisma/decisions/story.md', 'direction/voice-review.json'):
            (self.a/'work'/name).write_text('demo')
        (self.a/'work/assets/.env').write_text('private')
        change(self.a)
        self.assertIn('--next', cli(self.a, 'pack', fail=True))
        delta = cli(self.a, 'pack', '--delta', '--next', 'review')
        with ZipFile(delta) as z:
            self.assertNotIn('work/source/original.md', z.namelist())
            self.assertNotIn('work/assets/.env', z.namelist())
        self.assertIn('incoming-newer', cli(self.b, 'compare', delta))
        cli(self.b, 'restore', delta, '--to', self.c)
        cli(self.c, 'verify')
        self.assertIn('Keep it.', (self.c/'play.html').read_text('utf8'))
        for name in ('reviews/user.json', 'assets/pending.txt', '.prisma/decisions/story.md', 'direction/voice-review.json'):
            self.assertEqual('demo', (self.c/'work'/name).read_text())
        d = self.temp/'next'
        shutil.copytree(self.c, d)
        (d/'work/assets/pending.txt').unlink()
        deletion = cli(d, 'pack', '--delta', '--next', 'removed')
        out = self.temp/'after'
        cli(self.c, 'restore', deletion, '--to', out)
        self.assertFalse((out/'work/assets/pending.txt').exists())
        cli(out, 'verify')

    def test_conflict_and_no_overwrite(self):
        change(self.a, 'Stay.')
        change(self.b, 'Wait.')
        left = cli(self.a, 'pack', '--next', 'A')
        right = cli(self.b, 'pack', '--next', 'B', '--delta')
        self.assertIn('overlapping', cli(self.a, 'compare', right, fail=True))
        cli(self.a, 'restore', right, '--to', self.c, fail=True)
        cli(self.a, 'restore', left, '--to', self.c)
        self.assertIn('diverged', cli(self.c, 'compare', right, fail=True))
        cli(self.c, 'restore', right, '--to', self.temp/'f', fail=True)
        cli(self.a, 'restore', left, '--to', self.b, fail=True)
        self.assertIn('Wait.', (self.b/'work/scenario/main.json').read_text())

    def test_invalid_archive(self):
        attack = self.temp/'test.prisma'
        shutil.copyfile(self.bundle, attack)
        with ZipFile(attack, 'a') as z:
            z.writestr('../unexpected.txt', 'oops')
        cli(ROOT, 'restore', attack, '--to', self.c, fail=True)
        self.assertFalse(self.c.exists())
        self.assertFalse((self.temp/'unexpected.txt').exists())

    def test_no_handoff_and_no_ffmpeg(self):
        p = self.a/'work/direction/edition.json'
        ed = json.loads(p.read_text())
        ed.pop('handoff')
        p.write_text(json.dumps(ed))
        cli(ROOT, 'pack', '--project', self.a/'work', fail=True)
        tones(self.a)
        out = cli(self.a, 'pack', '--voices', 'direction/voices.json', '--next', 'voice', offline=True)
        cli(ROOT, 'restore', out, '--to', self.c)
        self.assertIn('pending', cli(self.c, 'status', offline=True))
        self.assertTrue((self.c/'work/assets/tone2.wav').exists())
        cli(self.c, 'verify')

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires ffmpeg')
    def test_existing_voice_fallback(self):
        tones(self.a)
        z = cli(self.a, 'pack', '--voices', 'direction/voices.json', '--next', 'voice')
        cli(ROOT, 'restore', z, '--to', self.c)
        replay = cli(self.c, 'pack', offline=True)
        with ZipFile(replay) as archive:
            self.assertIn('listen.html', archive.namelist())
        change(self.c)
        changed = cli(self.c, 'pack', '--next', 'review', offline=True)
        with ZipFile(changed) as archive:
            self.assertNotIn('listen.html', archive.namelist())
            self.assertIn('work/assets/tone1.wav', archive.namelist())

    def test_symlink_and_metadata(self):
        link = self.a/'work/assets/test.txt'
        try:
            link.symlink_to(self.b/'go.py')
        except OSError as exc:
            self.skipTest(str(exc))
        cli(self.a, 'pack', '--next', 'test', fail=True)
        entry = self.b/'project.prisma'
        entry.write_bytes(entry.read_bytes().replace(b'Last Crossing', b'Stage 2'))
        cli(self.b, 'verify', fail=True)

    def test_plain_unzip_can_edit(self):
        dest = self.temp/'plain'
        with ZipFile(self.bundle) as z:
            z.extractall(dest)
        cli(dest, 'verify')
        change(dest)
        delta = cli(dest, 'pack', '--delta', '--next', 'check')
        with ZipFile(delta) as z:
            self.assertGreater(json.loads(z.read('delta.json'))['player_tail'], 8192)
        cli(self.a, 'restore', delta, '--to', self.c)
        cli(self.c, 'verify')

    def test_changed_handoff_and_corrupt_delta(self):
        change(self.a)
        (self.a/'work/direction/next.md').write_text('Review next')
        delta = cli(self.a, 'pack', '--delta')
        bad = self.temp/'bad.delta.prisma'
        with ZipFile(delta) as original, ZipFile(bad, 'w') as z:
            for name in original.namelist():
                z.writestr(name, original.read(name)+(b'bad' if name == 'play.html' else b''))
        cli(self.b, 'restore', bad, '--to', self.c, fail=True)
        self.assertFalse(self.c.exists())
        cli(self.b, 'restore', delta, '--to', self.c)
        self.assertIn('Review next', cli(self.c, 'status'))
