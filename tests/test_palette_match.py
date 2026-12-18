from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from PIL import Image

from image_toolkit import ImageToolkit, sha256_file
from palette_match import palette_match


class PaletteMatch(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = Mock(directory=self.root)
        self.records = {}
        for name, color in [('source', (8, 15, 65)), ('palette', (46, 90, 168))]:
            file = self.root / (name + '.png')
            img = Image.new('RGB', (16, 12), color)
            img.putpixel((6, 4), (1, 2, 4))
            img.putpixel((7, 4), (240, 222, 120))
            img.putpixel((8, 4), (7, 14, 64))
            img.save(file)
            self.records[name] = dict(id=name, kind='generate', state='done', options={'project_id': 'p'},
                                      images=[dict(name=file.name, sha256=sha256_file(file))])
        self.api = SimpleNamespace(jobs=SimpleNamespace(get=self.records.__getitem__,
                                                       start=lambda kind, opts, fn: fn(self.job)),
                                   artifact=lambda ident, kind, name: self.root / name,
                                   record_inputs=ImageToolkit.record_inputs)
        self.req = dict(source_job='source', palette_job='palette', project_id='p',
                        source_point=[4, 4], palette_point=[4, 4], box=[2, 2, 9, 7])

    def test_only_selected_fill_changes(self):
        palette_match(self.api, self.req)
        record = self.job.update.call_args.kwargs
        file = self.root / 'images' / record['images'][0]['name']
        self.assertEqual(sha256_file(file), record['images'][0]['sha256'])
        with Image.open(file) as result:
            self.assertEqual(result.getpixel((4, 4)), (46, 90, 168))
            self.assertEqual(result.getpixel((8, 4)), (45, 89, 167))
            self.assertEqual(result.getpixel((1, 4)), (8, 15, 65))
            self.assertEqual(result.getpixel((6, 4)), (1, 2, 4))
            self.assertEqual(result.getpixel((7, 4)), (240, 222, 120))
        self.assertEqual(record['changed_pixels'], 61)
        original = dict(id='old', inputs=self.job.update.call_args_list[0].kwargs['inputs'])
        with self.assertRaisesRegex(ValueError, '不一致'):
            palette_match(self.api, dict(self.req, tolerance=27), original)

    def test_rejects_invalid_sources_and_bounds(self):
        for fields in (dict(box=[0, 0, 17, 10]), dict(project_id='q'), dict(source_point=[1, 1]),
                       dict(palette_point=[0, 1]), dict(source_point=[True, 1]), dict(tolerance=0)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                palette_match(self.api, dict(self.req, **fields))
        self.records['palette']['images'][0]['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, '修改'):
            palette_match(self.api, self.req)
