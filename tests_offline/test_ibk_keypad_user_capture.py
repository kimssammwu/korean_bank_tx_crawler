"""Exact sparse digit from the user's previously failing 249 x 193 PNG.

The source file's SHA256 matched the user's failure report. Only its 21 x 22
digit-1 crop, at (177, 79), is embedded; there are no input fields, page text,
controls, or bank logos in this crop. The other eleven cells reuse an existing
independent public-UI fixture, arranged in the source capture's layout.

The original cell at index 5 has 24 dark pixels and bbox [11, 6, 19, 19]. It
failed a11's fixed 25-pixel minimum, but matches the existing digit-1 reference
at distance 0.148148 with a 0.551852 margin from the nearest other digit.
"""

import base64
from io import BytesIO
import unittest

from PIL import Image

from simple_bank_korea.ibk.keypad_image import recognize_keypad
from tests_offline.test_ibk_keypad_image import (
    _CAPTURE_D, canvas, cells, encode, expected,
)


_ONE_CROP = (
    "iVBORw0KGgoAAAANSUhEUgAAABUAAAAWCAIAAACg4UBvAAAAZElEQVR42mP8//8/AwWAiYEyQKl+FqyiL168uHLlyqxZsxgY"
    "GFatWkWa/j9//uTl5RHrgP+4wd69e0NDQ58/f45HzUCH36j+oa2fETP/9vT0nDp1Ck3Q2dk5PT2dKP2j4U9H/QBO3FgW"
    "uCyK5gAAAABJRU5ErkJggg=="
)
_LABELS = (None, "9", "0", None, "8", "1", "7", "2", "6", "5", "4", "3")


def user_one_parts():
    parts = cells(_CAPTURE_D)
    with Image.open(BytesIO(base64.b64decode(_ONE_CROP))) as crop:
        parts[3] = crop.convert("RGB")
    parts[0], parts[4] = parts[4], parts[0]
    parts[3], parts[5] = parts[5], parts[3]
    return parts


class KeypadUserCaptureTests(unittest.TestCase):
    def test_exact_failed_digit_is_recognized_in_original_and_changed_positions(self):
        parts = user_one_parts()
        for order in (tuple(range(12)), tuple(reversed(range(12)))):
            with self.subTest(order=order):
                image = canvas([parts[index] for index in order])
                labels = [_LABELS[index] for index in order]
                self.assertEqual(recognize_keypad(encode(image)), expected(labels))


if __name__ == "__main__":
    unittest.main()
