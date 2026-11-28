"""Sparse rendered digits must still satisfy shape and full-layout checks.

The positive cells are derived by blending an existing credential-free public
capture's digit 7 with white, preserving its antialiased shape. The 24-pixel
case reproduces the reported index/count/bbox, but is NOT the user's unprovided
failed PNG and does not identify the digit in that PNG. A synthetic X produces
the same measurements and must still be rejected by shape matching.
"""

import unittest

from PIL import Image

from simple_bank_korea.ibk.keypad_image import KeypadRecognitionError, recognize_keypad
from tests_offline.test_ibk_keypad_image import (
    _CAPTURE_D, _LABELS_A, canvas, cells, encode, expected,
)


_LABELS = list(_LABELS_A)
_LABELS[5], _LABELS[6] = _LABELS[6], _LABELS[5]


def sparse_parts(alpha=0.32):
    parts = cells(_CAPTURE_D)
    parts[6] = Image.blend(parts[6], Image.new("RGB", parts[6].size, "white"), alpha)
    # Put the sparse rendered digit at the reported cell index while keeping
    # every digit and both visible blank marks in the independent layout.
    parts[5], parts[6] = parts[6], parts[5]
    return parts


class SparseKeypadTests(unittest.TestCase):
    def failure_for(self, parts):
        with self.assertRaises(KeypadRecognitionError) as caught:
            recognize_keypad(encode(canvas(parts)))
        return caught.exception.diagnostic()

    def test_24_pixel_rendering_with_reported_geometry_has_correct_digit_map(self):
        # a11 rejected at index 5/digit_geometry: 24 dark, 0 blue,
        # bbox [11, 6, 19, 19]. Its shape distance is 0.225806, within 0.27.
        self.assertEqual(recognize_keypad(encode(canvas(sparse_parts()))), expected(_LABELS))

    def test_23_pixel_rendering_still_has_to_match_a_known_shape(self):
        # A nearby rendering has the same bbox and distance 0.258065. This
        # guards against merely changing the old cutoff from 25 to 24.
        self.assertEqual(recognize_keypad(encode(canvas(sparse_parts(0.34)))), expected(_LABELS))

    def test_same_24_pixel_count_and_bbox_do_not_authorize_an_unknown_shape(self):
        parts = sparse_parts()
        unknown = Image.new("RGB", (21, 22), "white")
        points = {(round(y * 7 / 12), y) for y in range(13)}
        points |= {(7 - round(y * 7 / 12), y) for y in range(13)}
        points.remove((1, 2))
        points.remove((6, 2))
        self.assertEqual(len(points), 24)
        for x, y in points:
            unknown.putpixel((x + 6, y + 3), (85, 85, 85))
        parts[5] = unknown
        report = self.failure_for(parts)
        self.assertEqual(report["reason"], "cell_shape_unrecognized")
        detail = report["cell"]
        self.assertEqual(detail["index"], 5)
        self.assertEqual(detail["check"], "digit_shape")
        self.assertEqual(detail["dark_pixels"], 24)
        self.assertEqual(detail["blue_pixels"], 0)
        self.assertEqual(detail["bbox"], [11, 6, 19, 19])
        self.assertGreater(detail["distance"], 0.27)

    def test_further_thinning_still_fails_the_original_shape_distance(self):
        report = self.failure_for(sparse_parts(0.412))
        self.assertEqual(report["reason"], "cell_shape_unrecognized")
        self.assertEqual(report["cell"]["index"], 5)
        self.assertEqual(report["cell"]["check"], "digit_shape")
        self.assertEqual(report["cell"]["dark_pixels"], 22)
        self.assertGreater(report["cell"]["distance"], 0.27)

    def test_duplicate_or_missing_digit_still_rejects_the_whole_keypad(self):
        for replacement in (5, 6):
            with self.subTest(replacement=replacement):
                parts = sparse_parts()
                parts[0] = parts[replacement].copy()
                report = self.failure_for(parts)
                self.assertEqual(report["reason"], "layout_incomplete")


if __name__ == "__main__":
    unittest.main()
