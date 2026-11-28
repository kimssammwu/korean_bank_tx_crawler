"""Pixel-only keypad recognition using small cells from two public UI captures.

The source captures contained no entered credentials. Only 21 x 22 cell crops
are embedded below; bank-page content, the large center logo, and controls are
omitted. Synthetic canvases preserve cell pixels and observed placements.
"""

import base64
from io import BytesIO
import unittest

from PIL import Image, ImageDraw, ImageFilter

from simple_bank_korea.ibk.keypad_image import KeypadRecognitionError, recognize_keypad

_CENTERS = (
    (64, 50), (105, 50), (146, 50), (187, 50),
    (64, 91), (187, 91), (64, 132), (187, 132),
    (64, 173), (105, 173), (146, 173), (187, 173),
)
_LABELS_A = ("8", "9", "0", "1", None, None, "7", "2", "6", "5", "4", "3")
_LABELS_B = ("8", "9", "0", "1", "7", "2", "6", "3", None, "5", "4", None)


def cells(encoded):
    with Image.open(BytesIO(base64.b64decode(encoded))) as strip:
        return [strip.crop((i * 21, 0, (i + 1) * 21, 22)).convert("RGB") for i in range(12)]


def canvas(parts):
    image = Image.new("RGB", (249, 193), "white")
    for part, (x, y) in zip(parts, _CENTERS):
        image.paste(part, (x - 10, y - 12))
    return image


def encode(image, format="PNG", **kwargs):
    stream = BytesIO()
    image.save(stream, format=format, **kwargs)
    return stream.getvalue()


def expected(labels):
    return {digit: center for digit, center in zip(labels, _CENTERS) if digit is not None}


class KeypadImageTests(unittest.TestCase):
    def reject(self, image):
        with self.assertRaises(KeypadRecognitionError) as caught:
            recognize_keypad(encode(image))
        self.assertEqual(str(caught.exception), "숫자 키패드 화면을 확실하게 인식하지 못했습니다.")

    def test_two_independent_capture_cell_sets_have_correct_digit_locations(self):
        for encoded, labels in ((_CAPTURE_A, _LABELS_A), (_CAPTURE_B, _LABELS_B)):
            with self.subTest(layout=labels):
                self.assertEqual(recognize_keypad(encode(canvas(cells(encoded)))), expected(labels))

    def test_recognizes_new_arrangements_instead_of_reusing_a_capture_order(self):
        parts = cells(_CAPTURE_B)
        for order in (tuple(reversed(range(12))), tuple(range(5, 12)) + tuple(range(5))):
            labels = [_LABELS_B[i] for i in order]
            self.assertEqual(recognize_keypad(encode(canvas([parts[i] for i in order]))), expected(labels))

    def test_two_x_scale_and_one_pixel_edge_rounding_keep_css_coordinates(self):
        for encoded, labels in ((_CAPTURE_A, _LABELS_A), (_CAPTURE_B, _LABELS_B)):
            image = canvas(cells(encoded))
            for scale in (1, 2):
                large = image.resize((249 * scale, 193 * scale), getattr(Image, "Resampling", Image).BICUBIC)
                boxes = ((0, 0, large.width, large.height), (1, 0, large.width, large.height),
                         (0, 1, large.width, large.height), (0, 0, large.width - 1, large.height),
                         (0, 0, large.width, large.height - 1), (1, 1, large.width, large.height))
                for box in boxes:
                    with self.subTest(scale=scale, box=box, labels=labels):
                        self.assertEqual(recognize_keypad(encode(large.crop(box))), expected(labels))

    def test_one_pixel_padding_does_not_rescale_the_glyphs(self):
        image = canvas(cells(_CAPTURE_A))
        for scale in (1, 2):
            large = image.resize((249 * scale, 193 * scale), getattr(Image, "Resampling", Image).BICUBIC)
            for offset in ((0, 0), (1, 0), (0, 1), (1, 1)):
                padded = Image.new("RGB", (large.width + 1, large.height + 1), "white")
                padded.paste(large, offset)
                with self.subTest(scale=scale, offset=offset):
                    self.assertEqual(recognize_keypad(encode(padded)), expected(_LABELS_A))

    def test_unverified_dimensions_and_distorted_aspect_ratio_are_rejected(self):
        image = canvas(cells(_CAPTURE_A))
        for size in ((251, 193), (249, 195), (374, 290), (747, 579), (193, 249), (498, 193)):
            with self.subTest(size=size):
                self.reject(image.resize(size))

    def test_duplicate_or_missing_digit_does_not_authorize_a_partial_mapping(self):
        for replacement in (cells(_CAPTURE_A)[0], cells(_CAPTURE_A)[4], Image.new("RGB", (21, 22), "white")):
            parts = cells(_CAPTURE_A)
            parts[1] = replacement
            self.reject(canvas(parts))

    def test_white_or_unknown_blue_cells_are_not_assumed_to_be_blanks(self):
        for color in ("white", "#007ab0"):
            parts = cells(_CAPTURE_A)
            parts[4] = Image.new("RGB", (21, 22), color)
            self.reject(canvas(parts))

    def test_unknown_glyph_and_displaced_cell_fail_without_guessing(self):
        parts = cells(_CAPTURE_A)
        wrong = Image.new("RGB", (21, 22), "white")
        draw = ImageDraw.Draw(wrong)
        draw.line((5, 4, 15, 17), fill="#555555", width=2)
        draw.line((15, 4, 5, 17), fill="#555555", width=2)
        parts[0] = wrong
        self.reject(canvas(parts))
        image = canvas(cells(_CAPTURE_A))
        part = image.crop((54, 38, 75, 60))
        ImageDraw.Draw(image).rectangle((54, 38, 74, 59), fill="white")
        image.paste(part, (60, 38))
        self.reject(image)

    def test_ambiguous_zero_nine_blend_is_rejected_by_confidence_margin(self):
        parts = cells(_CAPTURE_A)
        parts[2] = Image.blend(parts[1], parts[2], 0.5)
        self.reject(canvas(parts))

    def test_blurred_faint_and_rotated_digits_are_rejected(self):
        image = canvas(cells(_CAPTURE_B))
        self.reject(image.filter(ImageFilter.GaussianBlur(1.0)))
        self.reject(Image.blend(image, Image.new("RGB", image.size, "white"), 0.65))
        self.reject(image.rotate(180))

    def test_transparency_and_blank_images_are_rejected(self):
        image = canvas(cells(_CAPTURE_A)).convert("RGBA")
        image.putalpha(200)
        self.reject(image)
        self.reject(Image.new("RGB", (249, 193), "white"))

    def test_jpeg_decode_keeps_the_visible_layout(self):
        image = canvas(cells(_CAPTURE_A))
        self.assertEqual(recognize_keypad(encode(image, "JPEG", quality=100, subsampling=0)), expected(_LABELS_A))

    def test_malformed_input_has_fixed_errors_without_payload_or_image_details(self):
        private = b"synthetic-private-keypad-input"
        for data in (None, b"", private, b"\x00" * 1_000_001, bytearray(private)):
            with self.subTest(kind=type(data).__name__), self.assertRaises(KeypadRecognitionError) as caught:
                recognize_keypad(data)
            self.assertEqual(str(caught.exception), "숫자 키패드 화면을 확실하게 인식하지 못했습니다.")
            self.assertNotIn(private.decode(), repr(caught.exception))


_CAPTURE_A = (
    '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'
    'Bw4cKOmvXNu2vLx88+bNU6dOEUJee+215ubm2dnZgYGBfD7f3t6+cSpPKKWapmEY3d/fj8I/dOjQnj17AoHA+Pj4zMxMd3c3Op+C'
    'rUcX5O7p0NDQyZMnCSG9vb0NDQ3bt2/fuXNnZWVlMBjM53OiKHpyQLKJ58nn86dPnz579uzs7GxPT09xfOHNvwkhMzMz58+fv3Dh'
    'QiwW6+zsrKurW1tbu3DhwtLSUkdHR3FKw7tmQxRFzLgZY319faqq/vznP4/FYrW1tQsLCzdu3DBNU5ZlwzAYY153SQhBByqK4tra'
    '2qeffqpp2jvvvNPS0mLb9o4dOwDgk08+qaqq+sEPfpBKpcLhsNcqe722bduDg4ODg4Pf/e539+/fryjK9u3bb9269eGHH3788ce/'
    '+MUvCjxMyaOtrc00TVVV7969Ozs7q2kapbR0WOlYOAkL4PE6PJyft0gYdI36FI7nSbRqXNdbmqKPbSLrMH33Yf+D0ZqQ+HpL0z8d'
    'O9zVLIEDKoAGAAATa9rs4roTjGazGV+YtwVhOZdb8AvtL9VPX3mQWl15sDBTE1VqKpV9rdv+w7GDO+tkV3oYAVNK6+rq6urqnKfH'
    'o0eP0um0z+d76623GGO6rhfbSzeVBABZlt95553y8vKGhgbUor6+voGBga6urm3btm2U7bmOIp1Onz9/fnl5+Wc/+9nOnTv9fr9h'
    'GK2trePj4wBQMi7FB90ADCMKn8938OBBN0DVdZ3n+WLgbgL6e/funTlzZsuWLW5auNGBIdzWrVvr6+sbGxvb2towuIhGo/Pz81NT'
    'U2tra1VVVaUTWaR7BEGQJIkQsrKyomlaLBZDfO/bt880zZGREdu2RVEsCBAppZRSN9Odn59XFOXw4cOKogQCAcuyvvGNb+zZs+fv'
    'f/87Y8yLeAS9ZVmMMXTB8Xh8YGDA7/e7sw8EAnv37n355ZeXl5dfBPEYR+7evRuN0/z8POZGpXNZWwfHdACyALcfza/m1v0BG2hC'
    '0qaCZCWTXl3N5mwFNEYSurVuc+s2PE5mPuvvH5ubtQhwvJkDJwcwA3Bh8hEEJUHhg1v8hKgclxLFrMpSLEznc2ssFNbE8FzauXTr'
    'wbnLN6cX4o5HekiSuGwBZiOCINy4cWNmZua9996rq6uzLEtRFG/25hUgAESj0Z6enp07d+7cuRMT0IaGhm3btmGKvJGsMOjH9z54'
    '8GB8fPz999/v6OhAxAuCsHXr1q6uLgAIBoPFMnQnjMQoviscDmMq6dKvG2XV3nwUb3McZ3Jy8p//+Z9lWT58+HAmk1lbWyt+kOd5'
    '1HaUmyiKhw8f3r9/fzAY9Pl8giDU1tY2Njbm8/lMJrMhe4MWFzlXTdMOHToUCATGxsYIIWVlZYuLi7Ish8Nh1OzihBpVHCMtN21V'
    'VRVjdMdxWlpa/H4//iz2sO5Fy7ImJydjsVhDQwP+zOfzlNKuri7TNFOp1Iux70TX9UQiUVVVVVNTY1nWhkS1YwNwJkAaYHRugcry'
    'SzWRxmggJqa2+dQq26iV/BUMJOoLKuGmhubabdtyuiFIPtmvMAIELB44C2BShVuT8xWRaFU4JHOkgrcaOfUlKylpibKAaHMmF5Tr'
    'Wtqrd7QqoSoQFEnxF1NYlFJ02YiDxcXFK1euNDU1dXV1IdvtxvEFmHOdGMdx5eXl+LjjOG5usBHn5r7L5/NlMpm//OUvkUikqakJ'
    'B8SgC+PmXC6naVqxDF3YIHJQi1zQo5ESBAG5/wKqFANa7+TR6p0/f35tbe3YsWNVVVXRaNRLBhZvNB6u4eB5Hh2LIAjpdJoQUpLv'
    '4l17g4wHx3GKorz55ps3b978wx/+0Nzc/Pbbb3/++ecVFRWoOqIoFsflKGVBEGRZzmazmFOLomhZlizLKHfk4AooCFdrMd0OBAKZ'
    'TAYfxIhLFEVVVSORiCRJBV5ik2SIUppMJvP5vKZpLmm9gYoIKYDJBEzF8w71b9sSWU4sSXbyvddfezC+OPdouXIeKuKZxo6G3Xv2'
    'nvyXExJztpQF9+2tIQDAuAABDWBxEZIpaoHetmvnnJ4P5LSfv37o/uXLWYPz59Jg56ob61p2vHLxb6d53ldRUdn1ypZ0FpTAs80r'
    'QJLjODdu3GCM9fb2Il+Jhq1gCwt+4jgIo2AwmM/nR0dHCSHV1dUbrR5RIggCSuz111+fnZ398ssv79y5I8tyJBKpq6s7duyY3+8v'
    'SR1ibI1vzGQyqVQqnU6vrKz86U9/SqfTZWVl7e3tR44cAYB0OokLcZkPl+ZGu0YpTafTfX19t2/f3r9//1tvvXXlypV4PK7r+guy'
    'dhit6Lo+Nzf3j3/8Y2Rk5MiRI7FYbEPQ4+xR3BzHIUAtyxoZGRkaGtI07e2339Y0DWNKwzDcjIo8Dexcd9nT03P16tWPPvroRz/6'
    'kaqqq6ur9+7du3Xrlpt5eIqUAMAhLSAIAjqHQCCAjDXSz5g3h8Phjbj2YhYI119WVobENtbqSuOeExjHrdpwZ1pbyXPMH5A5Qba4'
    'ILCIwK2a1p69e66cubEtGHqta0//tSuWmqVgtrU1yTiYIzAGaRsePU7qTiBA5ApKsryiWImyldXOUED3R09euFSzrXbfgX1X+29m'
    'M/lqRWnZ2UwAygOFYHUtAsdxmqadPXvWsqzu7m734ouWCxnTNE2W5eHh4YmJiY6ODi/aSlL1qqoibTI1NSXLcllZ2fe+97319fWh'
    'oaHTp0+Pjo7+5Cc/QbPoTY0w/XMnhuaytrY2Fou1trZqmvbgwYNPP/30zp07P/3pTzeZAxpp0zSnpqbGxsYikcjXv/51v98vy7Ik'
    'SWgBS6ZkXgPKGMtkMhcvXhwbG9M0zTTN7u7uo0ePluRqnzkXjMlkWV5ZWTl58iTmnfl8fnp6+vLly6dPn04kEp2dnZWVlQWah5BC'
    'Ztfv9//whz8MBoNXr15dWFgQRRGT0e7u7r/97W+maQoCfb4y98RcYcVbURRd11G+LjGPIDBNs9hLFOPGHdO2bZ/PZz09SoOe92UJ'
    'ZCncm08YpNzvi8oUmKoYqpROW6IkMQBeIIat8gqVgmJWTVaF+IOHujicPeEcCqsZuPd4Vef8AZ2wDGhJs85fWS4GeFFOSLLGnEAo'
    'bJmmbWmcY1aGlAN7d3EMeFJi59DiEEJyudzi4mJzc7NbJ9kE9N7CEKJQkqSpqakvvvhCFMXXXnvNZXhKWkcs6+IgMzMz3/nOd1pb'
    'Wx3HaWpqikajoVBoYGDAja8KPCqWRDDA8Pv9nZ2d4XC4ubkZc9BYLHbp0qWhoSHbtk3T8uLP2/yCWzM4OPjxxx+bpvm1r31t+/bt'
    'yWQym80KgqCq6lfWttANBgKBjo6OaDQ6NzenadrCwsKHH3747W9/u5i84r2VIDS3H3zwwcLCwm9/+9va2tpcLtfZ2VlfX3/27NnL'
    'ly+/+eabxb0QgiAg3NEJ+ny+3t7effv2pVKp6upqVKfBwUHsiNB1tUD5cKfdRA0tOqaernVZXV198XYJdIi4zbguWZZL11YIpwM8'
    'XoO7ow/TeZlJRjYPnL9SUZrtLcLsVP7e1K3d+zpOnj13YehG4ystd2aHy4LwSluMAhDHtglVAWbT7OHKrOGPmJKoUkgQSPh80w6b'
    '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'
)

_CAPTURE_B = (
    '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'
)
