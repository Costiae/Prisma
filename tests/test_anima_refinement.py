"""Check the opt-in Windows Anima request path without loading a model."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from image_toolkit import ImageToolkit


class AnimaRefinement(unittest.TestCase):
    def test_sampling_uses_commit_headroom_and_preserves_replay_mode(self):
        from anima_windows_sampling import _swap_count
        self.assertEqual(_swap_count(6500, None), 20)
        self.assertEqual(_swap_count(9216, None), 0)
        self.assertEqual(_swap_count(None, None), 0)
        for available, previous in [(6100, 0), (11500, 20)]:
            with self.subTest(available=available):
                self.assertEqual(_swap_count(available, {'runtime': {'blocks_to_swap': previous}}), previous)

    def test_single_attention_reference_preserves_full_canvas(self):
        source = 'a' * 16
        self.backend.jobs.get = lambda ident: dict(id=ident, kind='generate', state='done',
                                                  options={}, images=[dict(name='source.png')])
        self.request.update(hires=False, reference_job=source, reference_mode='attention')
        with patch.dict('sys.modules', anima_windows_sampling=Mock()):
            result = self.generate()
            self.assertEqual(result['reference_mode'], 'attention')
            self.assertEqual(result['reference_start'], 0.20)
            self.assertEqual(result['reference_strength'], 1.0)
            self.assertEqual(result['reference_layers'], 'wide')
            reduced = self.generate(reference_strength=0.35, reference_layers='middle')
            self.assertEqual(reduced['reference_strength'], 0.35)
            self.assertEqual(reduced['reference_layers'], 'middle')
            self.assertEqual(self.generate(reference_strength=0)['reference_strength'], 0)
            self.assertEqual(result['sampler'], 'er_sde')
            self.assertNotIn('reference_width', result)
            self.assertEqual(self.generate(reference_start=0)['reference_start'], 0)
            for bad in (dict(reference_mode='panel'), dict(reference_mode='unknown'),
                        dict(reference_strength=-1), dict(reference_strength=True), dict(reference_strength=1.1),
                        dict(reference_layers='bad'), dict(reference_mode='panel', reference_strength=1),
                        dict(reference_mode='panel', reference_start=0.2), dict(second_reference_job='b' * 16),
                        dict(reference_start=0.9), dict(reference_start=True), dict(width=768), dict(hires=True),
                        dict(pose_source=source), dict(sampler='euler'), dict(steps=0)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(**bad)
            self.request.pop('reference_job')
            with self.assertRaises(ValueError):
                self.generate()

    def test_stacked_panel_keeps_budget_and_checks_both_sources(self):
        first, second = 'a' * 16, 'b' * 16
        jobs = {ident: dict(id=ident, kind='generate', state='done', options={},
                           images=[dict(name='source.png')]) for ident in (first, second)}
        self.backend.jobs.get = jobs.__getitem__
        self.request.update(hires=False, width=512, height=608,
                            reference_job=first, second_reference_job=second)
        with patch.dict('sys.modules', anima_windows_sampling=Mock()):
            result = self.generate()
            self.assertEqual(result['reference_width'], 400)
            self.assertEqual(result['second_reference_job'], second)
            for bad in (dict(second_reference_job=first), dict(second_reference_job=None),
                        dict(width=640), dict(reference_job=None), dict(pose_source=first)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(**bad)
            for bad in (dict(state='running'), dict(images=[]), dict(kind='train'),
                        dict(options={'project_id': second})):
                with self.subTest(bad=bad), patch.dict(jobs[second], bad), self.assertRaises(ValueError):
                    self.generate()

    def test_local_detail_bounds_and_exclusivity(self):
        first = 'a' * 16
        self.backend.jobs.get = lambda ident: dict(id=first, kind='generate', state='done',
                                                  options={}, images=[dict(name='source.png')])
        boxes = [[224, 211, 54, 65], [311, 226, 34, 58]]
        self.request.update(hires=False, pose_source=first, detail_boxes=boxes, width=448, height=640)
        with patch.dict('sys.modules', anima_windows_sampling=Mock()):
            result = self.generate()
            self.assertEqual(result['detail_boxes'], boxes)
            self.assertEqual(result['detail_sigma'], 0.32)
            self.assertNotIn('keep_top', result)
            for bad in ([], [boxes[0]] * 5, [[0, 0, 16]], [[-1, 0, 16, 16]], [[0, 0, 15, 16]],
                        [[0, 0, 449, 16]], [[0, 0, 16, 641]], [[False, 0, 16, 16]], 'invalid'):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(detail_boxes=bad)
            for bad in (dict(hires=True), dict(keep_top=400), dict(sampler='euler'),
                        dict(reference_job=first), dict(detail_sigma=1.1), dict(detail_sigma=0)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(**bad)
            self.request.pop('detail_boxes')
            with self.assertRaises(ValueError):
                self.generate(detail_sigma=0.32)

    def setUp(self):
        self.backend = SimpleNamespace(
            windows=True, loras=lambda: {},
            resources=SimpleNamespace(prompt=lambda *args, **kwargs: 'prompt'),
            jobs=SimpleNamespace(start=lambda kind, options, work: options))
        self.request = dict(mode='local', prompt='blue cape', base_model='anima',
                            width=640, height=928, seed=123, hires=True)

    def generate(self, **changes):
        return ImageToolkit.generate(self.backend, {**self.request, **changes})

    def test_opt_in_and_legacy_defaults(self):
        sampler = Mock()
        with patch.dict('sys.modules', anima_windows_sampling=sampler):
            refined = self.generate()
            self.assertTrue(refined['hires'])
            self.assertEqual(refined['hires_sigma'], 0.4)
            self.assertEqual(refined['sampler'], 'er_sde')
            self.assertEqual((refined['width'], refined['height']), (640, 928))
            self.assertIs(sampler.start_anima_windows_sampling.call_args.args[1], refined)
            self.assertEqual(self.generate(hires_sigma=0.16)['hires_sigma'], 0.16)
            self.request.pop('hires')
            ordinary = self.generate()
            self.assertNotIn('hires', ordinary)
            self.assertNotIn('hires_sigma', ordinary)
            self.assertEqual(ordinary['sampler'], 'euler')

    def test_rejects_unsupported_requests_before_queueing(self):
        for sigma in (0, -0.1, 1.1, '0.4', True, None, float('nan')):
            with self.subTest(sigma=sigma), self.assertRaises(ValueError):
                self.generate(hires_sigma=sigma)
        with self.assertRaises(ValueError):
            self.generate(hires=False, hires_sigma=0.16)
        for change in (dict(mode='online'), dict(base_model='sd1'), dict(sampler='euler'),
                       dict(width=624), dict(height=912), dict(height=992), dict(hires='true')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.generate(**change)
        self.backend.windows = False
        with self.assertRaises(ValueError):
            self.generate()

    def test_same_project_pose_source_requires_one_image(self):
        source = dict(id='a' * 16, kind='generate', state='done', options={}, images=[dict(name='base.png')])
        self.backend.jobs.get = lambda ident: source
        self.request.update(hires=False, pose_source=source['id'], keep_top=476)
        with patch.dict('sys.modules', anima_windows_sampling=Mock()):
            result = self.generate()
            self.assertEqual(result['pose_source'], source['id'])
            self.assertEqual(result['keep_top'], 476)
            self.assertEqual(result['sampler'], 'er_sde')
            for bad in (dict(hires=True), dict(sampler='euler'), dict(keep_top=927),
                        dict(keep_top=-1), dict(weights=[0.2]), dict(mode='online')):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(**bad)
            for bad in (dict(options={'project_id': 'b' * 16}), dict(state='running'),
                        dict(kind='train'), dict(images=[]), dict(images=[{}, {}])):
                self.backend.jobs.get = lambda ident: {**source, **bad}
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate()

    def test_reference_panel_budget_and_exclusivity(self):
        source = dict(id='a' * 16, kind='generate', state='done', options={}, images=[dict(name='base.png')])
        self.backend.jobs.get = lambda ident: source
        self.request.update(hires=False, reference_job=source['id'], width=448, height=640)
        with patch.dict('sys.modules', anima_windows_sampling=Mock()):
            result = self.generate()
            self.assertEqual(result['reference_job'], source['id'])
            self.assertEqual(result['reference_width'], 432)
            self.assertEqual(result['sampler'], 'er_sde')
            self.assertEqual(self.generate(width=896, height=480)['reference_width'], 320)
            for bad in (dict(hires=True), dict(keep_top=250), dict(pose_source=source['id']),
                        dict(width=640, height=928), dict(sampler='euler'), dict(weights=[0.2])):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    self.generate(**bad)
            source['options']['project_id'] = 'b' * 16
            with self.assertRaises(ValueError):
                self.generate()
