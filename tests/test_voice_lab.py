import json
import random
import shutil
import tempfile
import unittest
import wave
from pathlib import Path

from prisma_toolkit.edition import run_edition
from prisma_toolkit.workspace import Work


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
class VoiceLabTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Work.init(Path(tmp.name)/'work')
        self.root = self.work.root
        self.records = []
        for i, split in enumerate(('train', 'reference', 'eval')):
            name = f'assets/{i}.wav'
            self.records.append(dict(id=str(i), speaker='A', split=split, text=f'take {i}', file=name))
            with wave.open(str(self.root/name), 'wb') as f:
                f.setparams((1, 2, 24000, 0, 'NONE', ''))
                noise = random.Random(i).randbytes(24000)
                f.writeframes(b''.join(((x-128)*80).to_bytes(2, 'little', signed=True) for x in noise))

    def write(self, path, doc):
        (self.root/path).write_text(json.dumps(doc), 'utf8')

    def build(self, target, **opts):
        self.write('direction/lab.json', dict(version=1, **opts))
        return Path(run_edition(self.work, target, 'direction/lab.json')['output'])

    def test_corpus(self):
        opts = dict(training_allowed=True, speaker='A', records=self.records)
        output = self.build('voice-data', **opts)
        for split, n in [('train', 0), ('eval', 2)]:
            row = json.loads((output/f'{split}_raw.jsonl').read_text('utf8'))
            self.assertEqual(row['text'], f'take {n}')
            self.assertEqual(row['ref_audio'], 'audio/00001.wav')
            self.assertTrue((output/row['audio']).is_file())
        opts['training_allowed'] = False
        with self.assertRaisesRegex(ValueError, 'training_allowed'):
            self.build('voice-data', **opts)
        opts['training_allowed'] = True
        for field, value, error in [('text', 'TAKE 0!', 'text crosses'), ('file', 'assets/0.wav', 'duplicate'),
                                    ('file', '../elsewhere.wav', '.'), ('speaker', 'B', 'single-speaker')]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                self.build('voice-data', **{**opts, 'records':self.records[:2]+[{**self.records[2], field:value}]})

    def test_listen(self):
        lines = [dict(id='a', speaker='A', text='</script>'), dict(id='b', speaker='A', text='hi'),
                 dict(id='c', text='scene')]
        chapter = dict(id='1', title='Test', scenes=[dict(id='1:1', lines=lines)])
        self.write('scenario/script.json', dict(version=1, chapters=[chapter]))
        self.write('direction/edition.json', dict(version=1, scenario='scenario/script.json',
                                                  cues='direction/cues.json', media='assets'))
        self.write('direction/cues.json', dict(by_line_id=dict(a=[dict(voice='0.wav')],
                                                              b=[dict(voice='1.wav')])))
        choices = dict(old='@edition', new='assets/2.wav')
        opts = dict(edition='direction/edition.json', reference='b', methods=dict(old='Old', new='New'))
        out = self.build('voices', tests={'a':choices}, **opts)
        page = (out/'index.html').read_text('utf8')
        self.assertEqual(page.count('data:audio/mpeg;base64,'), 3)
        self.assertIn(r'\u003c/script>', page)
        self.assertNotIn(str(self.root), page)
        for key, error in [('b','reference'), ('c','spoken'), ('d','unknown')]:
            with self.assertRaisesRegex(ValueError, error):
                self.build('voices', tests={key:choices}, **opts)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.build('voices', tests={'a':dict(old='@edition', new='assets/0.wav')}, **opts)
        with self.assertRaisesRegex(ValueError, 'reference recording'):
            self.build('voices', tests={'a':dict(old='@edition', new='assets/1.wav')}, **opts)
