from unittest import TestCase

from PIL import Image, ImageChops

from cel_pass import apply_ops


class CelPassTests(TestCase):
    def setUp(self):
        self.src = Image.new('RGB', (52, 64), '#ffefda')
        self.src.paste((9, 10, 11), (17, 23, 30, 31))
        self.shift = {'box': [3, 8, 42, 40], 'dy': -4, 'feather': 11}
        self.fill = {
            'sample': [4, 4],
            'color': '#ebced8',
            'tolerance': 20,
            'polygon': [[11, 9], [38, 9], [38, 38], [11, 38]],
        }

    def test_translation_preserves_ink_then_fill(self):
        out = self.src.copy()
        apply_ops(out, [self.shift], lambda: None)
        self.assertEqual(ImageChops.difference(out, self.src).getbbox(), (17, 19, 30, 31))
        self.assertEqual(out.crop((17, 19, 30, 27)).tobytes(), self.src.crop((17, 23, 30, 31)).tobytes())
        apply_ops(out, [self.fill], lambda: None)
        self.assertEqual(out.getpixel((22, 21)), (9, 10, 11))
        self.assertEqual(out.getpixel((22, 29)), (235, 206, 216))
        self.assertEqual(out.getpixel((4, 4)), self.src.getpixel((4, 4)))

    def test_align_keeps_translated_band_exact(self):
        out = self.src.copy()
        levels = [[0, 0, 900], [16, 21, 1000], [38, 43, 1000], [64, 64, 900]]
        apply_ops(out, [{'axis': [26, 23], 'levels': levels}], lambda: None)
        self.assertEqual(out.size, self.src.size)
        self.assertEqual(out.crop((0, 21, 49, 43)).tobytes(), self.src.crop((3, 16, 52, 38)).tobytes())
        self.assertEqual(out.getpixel((51, 24)), (255, 255, 255))

    def test_align_resizes_around_axis(self):
        out = self.src.copy()
        op = {'axis': [24, 26], 'levels': [[0, 0, 500], [32, 16, 500], [64, 64, 500]]}
        apply_ops(out, [op], lambda: None)
        self.assertEqual(out.getpixel((26, 13)), (9, 10, 11))
        for p in ((20, 13), (32, 13), (26, 25)):
            self.assertEqual(out.getpixel(p), self.src.getpixel((0, 0)))

    def test_reject_invalid_ops(self):
        for item in [
            None,
            {},
            dict(self.shift, dy=True),
            dict(self.shift, dy=-6),
            dict(self.fill, sample=[99, 1]),
            dict(self.fill, color='blue'),
            {'axis': [26, 52], 'levels': [[0, 0, 1000], [64, 64, 1000]]},
            {'axis': [26, 26], 'levels': [[0, 0, 1000], [64, 63, 1000]]},
            {'axis': [26, 26], 'levels': [[0, 0, 1000], [16, 0, 900], [64, 64, 1000]]},
            {'axis': [26, 26], 'levels': [[0, 0, 1000], [True, 12, 900], [64, 64, 1000]]},
            {'axis': [26, 26], 'levels': [[0, 0, 1000], [64, 64, 0]]},
        ]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                apply_ops(self.src, [item], lambda: None)

    def test_bucket_preserves_black_and_other_cells(self):
        img = Image.new('RGB', (40, 40), 'white')
        img.paste((0, 0, 0), (20, 0, 21, 40))
        img.putpixel((20, 6), (17, 20, 21))
        apply_ops(img, [{'seeds': [[4, 4, '#123456']], 'threshold': 195}], lambda: None)
        self.assertEqual(img.getpixel((4, 4)), (18, 52, 86))
        self.assertEqual(img.getpixel((20, 4)), (0, 0, 0))
        self.assertEqual(img.getpixel((20, 6)), (17, 20, 21))
        self.assertEqual(img.getpixel((21, 4)), (255, 255, 255))
