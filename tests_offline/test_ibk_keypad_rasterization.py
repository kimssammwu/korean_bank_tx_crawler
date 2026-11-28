"""Regression cells derived from the user-supplied 371 x 288 keypad PNG.

Only a 36 x 36 crop containing the visible digit 1 is embedded. The crop was
taken at (261, 54); it contains no input field, page text, or central bank logo.
The other eleven cells come from the independent public-UI fixture already
used by test_ibk_keypad_image. Resizing this crop on its original-size white
canvas preserves the source pixel alignment without distributing the panel.

The uploaded PNG itself was recognized by a9. Its BILINEAR and NEAREST 249 x
193 derivatives reproduced the reported error; they are rendering regressions,
not evidence that either filter was used by the user's failing browser capture.
"""

import base64
from io import BytesIO
import unittest

from PIL import Image, ImageDraw

from simple_bank_korea.ibk.keypad_image import KeypadRecognitionError, recognize_keypad
from tests_offline.test_ibk_keypad_image import (
    _CAPTURE_B, _LABELS_B, canvas, cells, encode, expected,
)


_RESAMPLING = getattr(Image, "Resampling", Image)
_ONE_CROP = (
    "iVBORw0KGgoAAAANSUhEUgAAACQAAAAkCAIAAABuYg/PAAABNUlEQVR42u3WPauDMBQG4CR+kgpuHRQnV4f+i+7Sn1xc"
    "hULdBFuKFIoofqYk8dzhcu9yh3awhV7yrgk8nEPCORgA0LtC0BujsM/D9CfvwU+klN8P2DAMQsjyGAD0fV/X9fV6"
    "TdO0qqrVahXHcRAEC2MAwDk/HA5FUdxutyzLmqZxXXe73b6kjYyx/X6fZRlCaJ5nTdN+G4sxXhLDGFNKd7td3/dCiKIo"
    "jsfj+Xzuum6aJkrpwpXpuh6GIUKIc04IKcvydDpxzoUQ6p8pTGEKU9jLJzXnnDEmpZznWQjRdd39fgeAYRiappFSGoZhmqZp"
    "mo8HyMMlNc/zJEkul8swDAAwjmPbtuM4rtdrSqlt22EYbjabKIoWqIxS6vu+ZVmMsb+nmqZ5nuc4zjNtxGr9VpjC/hf2BQ40"
    "ro8VMsa3AAAAAElFTkSuQmCC"
)


def upload_one_parts(resample):
    native = Image.new("RGB", (371, 288), "white")
    with Image.open(BytesIO(base64.b64decode(_ONE_CROP))) as source:
        native.paste(source.convert("RGB"), (261, 54))
    normalized = native.resize((249, 193), resample)
    parts = cells(_CAPTURE_B)
    parts[3] = normalized.crop((177, 38, 198, 60))
    return parts


class KeypadRasterizationTests(unittest.TestCase):
    def test_observed_thin_one_remains_recognized_with_other_reference_variants(self):
        parts = upload_one_parts(_RESAMPLING.LANCZOS)
        self.assertEqual(recognize_keypad(encode(canvas(parts))), expected(_LABELS_B))

    def test_thin_one_survives_two_independent_css_size_resamplings(self):
        # Both derivatives failed a9's digit-shape check, although their digit
        # is unambiguous. All other cells are unchanged independent fixtures.
        for resample in (_RESAMPLING.BILINEAR, _RESAMPLING.NEAREST):
            with self.subTest(resample=resample):
                parts = upload_one_parts(resample)
                self.assertEqual(recognize_keypad(encode(canvas(parts))), expected(_LABELS_B))

    def test_thin_one_is_recognized_when_the_keypad_order_changes(self):
        parts = upload_one_parts(_RESAMPLING.BILINEAR)
        for order in (tuple(reversed(range(12))), tuple(range(5, 12)) + tuple(range(5))):
            with self.subTest(order=order):
                reordered = canvas([parts[index] for index in order])
                labels = [_LABELS_B[index] for index in order]
                self.assertEqual(recognize_keypad(encode(reordered)), expected(labels))

    def test_duplicate_thin_one_still_rejects_the_whole_keypad(self):
        parts = upload_one_parts(_RESAMPLING.BILINEAR)
        parts[4] = parts[3].copy()
        with self.assertRaises(KeypadRecognitionError) as caught:
            recognize_keypad(encode(canvas(parts)))
        self.assertEqual(caught.exception.reason, "layout_incomplete")

    def test_plain_stem_and_cross_do_not_become_digit_one(self):
        for with_crossbar in (False, True):
            with self.subTest(with_crossbar=with_crossbar):
                parts = upload_one_parts(_RESAMPLING.BILINEAR)
                unknown = Image.new("RGB", (21, 22), "white")
                draw = ImageDraw.Draw(unknown)
                draw.line((10, 4, 10, 16), fill="#555555", width=2)
                if with_crossbar:
                    draw.line((7, 10, 13, 10), fill="#555555", width=2)
                parts[3] = unknown
                with self.assertRaises(KeypadRecognitionError):
                    recognize_keypad(encode(canvas(parts)))
