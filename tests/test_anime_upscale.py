"""Exercise artifact handling with no network, Vulkan or preinstalled models."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

import anime_upscale as sr
from image_toolkit import ImageToolkit, sha256_file


class AnimeUpscale(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.tools = root / sr.VERSION
        self.tools.mkdir()
        (self.tools / sr.EXE).touch()
        self.source = root / 'candidate.png'
        Image.new('RGB', (12, 10), 'blue').save(self.source)
        parent = dict(id='a' * 16, options=dict(project_id='b' * 16), state='done', kind='generate',
                      images=[dict(name=self.source.name, sha256=sha256_file(self.source))])
        self.data = dict(source_job=parent['id'], source_name=self.source.name, model='realesr-animevideov3')
        self.job = Mock(directory=root)
        self.images = SimpleNamespace(windows=True, tools=root, artifact=Mock(return_value=self.source),
                                      jobs=SimpleNamespace(get=lambda _: parent, start=lambda _, opts, work: work(self.job)),
                                      record_inputs=ImageToolkit.record_inputs)

    def test_bad_sources_and_settings(self):
        for fields in (dict(project_id='c' * 16), dict(source_name='../candidate.png'),
                       dict(model='unknown'), dict(gpu=-1), dict(gpu=True)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                sr.upscale(self.images, {**self.data, **fields})
        self.images.artifact.assert_not_called()

    def test_check_tool_and_input(self):
        with self.assertRaisesRegex(ValueError, '校验失败'):
            sr.upscale(self.images, self.data)
        self.source.write_bytes(b'changed')
        with patch.object(sr, 'verify'), self.assertRaisesRegex(ValueError, '已被修改'):
            sr.upscale(self.images, self.data)
        self.job.run.assert_not_called()

    @patch.object(sr, 'verify')
    def test_validated_png_and_replay(self, _):
        def fake_run(command, cwd):
            self.assertEqual(cwd, self.tools)
            self.assertEqual(command[command.index('-g') + 1], '1')
            Image.new('RGB', (24, 20), 'blue').save(command[command.index('-o') + 1])

        self.job.run.side_effect = fake_run
        sr.upscale(self.images, dict(self.data, gpu=1))
        record = self.job.update.call_args.kwargs['images'][0]
        self.assertEqual(record['sha256'], sha256_file(self.job.directory / 'images' / record['name']))
        self.assertEqual((record['width'], record['height']), (24, 20))
        original = dict(id='d' * 16, inputs=self.job.update.call_args_list[0].kwargs['inputs'])
        with self.assertRaisesRegex(ValueError, '不一致'):
            sr.upscale(self.images, dict(self.data, gpu=0), original)
        self.job.run.assert_called_once()
