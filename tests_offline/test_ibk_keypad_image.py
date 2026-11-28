"""Pixel-only keypad recognition using small cells from public UI captures.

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

    def test_independent_capture_with_cyan_logo_edge_is_recognized(self):
        # This real third capture failed in a6: one desaturated cyan logo edge
        # was mistaken for a grey digit stroke. Numeric masks are unchanged.
        self.assertEqual(recognize_keypad(encode(canvas(cells(_CAPTURE_C)))), expected(_LABELS_A))

    def test_independent_birthday_capture_with_blue_logo_edge_is_recognized(self):
        # A second real failure has a blue rather than cyan low-chroma edge.
        # The ten digit cells already passed without changing their thresholds.
        self.assertEqual(recognize_keypad(encode(canvas(cells(_CAPTURE_D)))), expected(_LABELS_A))

    def test_logo_does_not_hide_neutral_strokes_or_detached_cyan_pixels(self):
        for point, color in (((63, 89), (170, 170, 170)),
                             ((52, 79), (152, 178, 179)),
                             ((63, 89), (40, 40, 40))):
            image = canvas(cells(_CAPTURE_C))
            image.putpixel(point, color)
            with self.subTest(point=point, color=color), self.assertRaises(KeypadRecognitionError) as caught:
                recognize_keypad(encode(image))
            self.assertEqual(caught.exception.reason, "cell_shape_unrecognized")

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

    def test_fractional_device_scales_keep_css_click_coordinates(self):
        for encoded, labels in ((_CAPTURE_A, _LABELS_A), (_CAPTURE_B, _LABELS_B),
                                (_CAPTURE_C, _LABELS_A), (_CAPTURE_D, _LABELS_A)):
            image = canvas(cells(encoded))
            for scale in (1.25, 1.49, 1.4916666746, 1.5, 1.75, 2.5, 3.0):
                size = (round(249 * scale), round(193 * scale))
                scaled = image.resize(size, getattr(Image, "Resampling", Image).BICUBIC)
                with self.subTest(scale=scale, size=size, labels=labels):
                    self.assertEqual(recognize_keypad(encode(scaled)), expected(labels))

    def test_unverified_dimensions_and_distorted_aspect_ratio_are_rejected(self):
        image = canvas(cells(_CAPTURE_A))
        for size in ((251, 193), (249, 195), (374, 294), (193, 249), (498, 193),
                     (224, 174), (996, 772), (249, 579)):
            with self.subTest(size=size):
                self.reject(image.resize(size))

    def test_decode_size_and_format_failures_keep_only_safe_metadata(self):
        cases = (
            (b"not an image", "image_decode_failed", None, None),
            (encode(Image.new("RGB", (374, 294), "white")), "unsupported_image_size", [374, 294], "PNG"),
            (encode(Image.new("RGB", (249, 193), "white"), "GIF"),
             "unsupported_image_format", [249, 193], "GIF"),
            (encode(Image.new("RGBA", (249, 193), (255, 255, 255, 200))),
             "image_not_opaque", [249, 193], "PNG"),
        )
        for payload, reason, size, format_name in cases:
            with self.subTest(reason=reason), self.assertRaises(KeypadRecognitionError) as caught:
                recognize_keypad(payload)
            self.assertEqual(caught.exception.diagnostic(),
                             {"reason": reason, "image_size": size, "image_format": format_name})

    def test_shape_ambiguity_and_duplicate_failures_keep_their_reason(self):
        ambiguous = cells(_CAPTURE_A)
        ambiguous[2] = Image.blend(ambiguous[1], ambiguous[2], 0.5)
        duplicate = cells(_CAPTURE_A)
        duplicate[1] = duplicate[0]
        cases = ((Image.new("RGB", (249, 193), "white"), "cell_shape_unrecognized"),
                 (canvas(ambiguous), "digit_ambiguous"), (canvas(duplicate), "layout_incomplete"))
        for image, reason in cases:
            with self.subTest(reason=reason), self.assertRaises(KeypadRecognitionError) as caught:
                recognize_keypad(encode(image))
            self.assertEqual(caught.exception.reason, reason)
            self.assertEqual(caught.exception.image_size, (249, 193))
            self.assertEqual(caught.exception.image_format, "PNG")

    def test_diagnostic_rejects_arbitrary_details_and_returns_a_copy(self):
        private = "synthetic-private-image-reference"
        error = KeypadRecognitionError(private, image_size=(True, private), image_format=private)
        self.assertEqual(error.diagnostic(), {"reason": "unrecognized_keypad", "image_size": None,
                                             "image_format": "OTHER"})
        self.assertNotIn(private, str(error))
        self.assertNotIn(private, repr(error))
        error = KeypadRecognitionError("image_changed_during_capture", image_size=(249, 193), image_format="PNG")
        diagnostic = error.diagnostic()
        diagnostic["image_size"][0] = 1
        self.assertEqual(error.image_size, (249, 193))
        self.assertEqual(error.diagnostic()["image_size"], [249, 193])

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
    'iVBORw0KGgoAAAANSUhEUgAAAPwAAAAWCAIAAABrFmbUAAAb5UlEQVR42u17WWwc17nmf+pUVVdVb1zEbjUXi6JIiiZpSqQkarUI'
    'y4ydxEhmcW7sIInlPCQIEuRhMMjDIC95yIuBIMC8JRhnAAeBIwtXgGPK1woUhdqshZIoUgtFkeIm7s2l9669zjz8UqnU3aQ1c4E7'
    'GMytB6K6WHXqnP98//b9fxHHceBfcTAgBNj/5kPkuQH+7x2E2AAMGAADIASAA8IxAAKOOzPCAMDBWdvAAIB7bgEoPQqMBwLAnl4g'
    'AMQC4v4GAArAeZdNPD8dx3Ech1JKCMGfHMflcjm/34835PN5RVHw+nPyZ8w0TVEU8Rwfx0PXdUEQOI4zTVMQhJIScAdkjDHGHMex'
    'bZsQggMahoH/5Xl+IxlaluU4Dt7vXuF53jRN27Z5nuc4juO4p3JwngqB22jAbDYbCAS8yzEMwzu+d/K6ruNbJEkyTZMQYts2x3Eb'
    'rffJvjPG/nWgfw7C/28dFlgUTGLbwCjYFERRI5DW9DLJBwAmQF7NVUl+O5ulAckiTAXHASYAIcz0ASWEc0DVLEPit1gWx1HgGFAN'
    'gIBj25xiA7OAOlk7K1HJNjifqHjkxggIxQDCLaSU4pVEIlFeXp5Op0OhkBejXkwXoM22bcdxcNcty3IVqeSh67rP50MM4G2uhuTz'
    'eUEQ8FxVVdu2EYsFKofQdF/hnSHO56nGSi8IeldnBEFAVf8/21zDMEzTdK2G93jybk3TUASutnmvow3AxW9kMPDEtm18n/fxfD7v'
    'mquCB/F+27ZN08RB8FnTNPGGZDLpbv8LrhbHcUdwHMc9L7wTOAc4cAAIb4niOoHP7k1/Pjp/bjZ5X4U0gCD7TR2oLwAWn1EdHXgb'
    'RAaUJz6OCAQ4hzk+XmbAGTxMWnBycOHEzcz9DKz6aZITDapYEOBpZcbiODHIgDcMxzRtAI4Adadhmqau64wxnud9Ph8CCPdCEATG'
    'GCJe07QCM+8izzAM27ZRVSiliNQXMWc+n8/dX8uyNE3DpxhjiqIIgqDruq7rsiwXIx6lynEcIcRxHHwQZ4j/cjVhE0dRvHeotzia'
    'oiiIkGLYWJZV4O7QTem6jhASRbEk4gstfT6fZ4xRSiVJct2Kq22u3ym29Gh13DWj/ShQdxwtk8kEg8HibUPBeW2GqqqyLLsGyfW5'
    'LyI4y7I4juN5Hl/qAqLI0gOAQ2zbokIcYDAB//2z/gzn84mBturIsfrKo3UCF4doGICASUGjwAB4G3wMKHpsSwXRpztcnIcvUvA/'
    '+vqNNGyL1jZGQ93bovsqgc+CFAJFAg6AAhAA2wZKgOeeod67cMYYGntN03AXEE+U0oLoxbWpqqpyHOcKHBfrDXu827FJhONGUzhC'
    'LpeTJMmVm7uPxRuHEMRXpFKpUCik6zpO3mPss4qifKWlx1e7Zp7jOEmSXFEUvBfnjJbCVV2csGmaPM8TQrwoco/nluG6EsbYmTNn'
    'JiYmlpaWQqHQq6++unfvXkS8YRiO4xRMAt+KUmOMDQ8Pj42NjY2NYRh65MiRo0ePiqLoOE6B2ngdK248Y2xmZubq1atLS0vZbDYY'
    'DHZ2dra0tESj0WQyWVZW9pWg5zhuZWVlfHx8eHhYUZQf//jHlFKMEwrupAAOcEA5DWAV4OpsdnDdzgiCYzoT68tqJrs0F8zcn1IY'
    '7O7oeKVTAQqaDlU+oDaAA8AAeBkATBPSPHw5vXJXdWQpND63cG1xdS5DEhVlubFxURTb25uiMSgLQkAAjgIFsByg3DPMOY6zvLw8'
    'PDx8//59V4ymaVJKFUVZW1v71a9+RSn1ai8iFeNpvLi8vByPx69fv57JZEzTDAaDBw8ebGpq2iTARR3DoRDx09PT169fX1lZSafT'
    'fr9/x44d9fX17e3tJUHvqisCYGpqqr+/f319XZIktLiyLHd1dR09evQFoxRKKdqpdDr98ccfB4PBd999t9i/oV1w52zb9tzc3PT0'
    '9NjYWDweF0UxEom0t7e3t7cXIx4A6K9//WucvWEYPM9jRnX+/PmLFy/6/f433nhDEIQvvvhiaGjo4MGDlmWJoliweNuyvNMaGBjo'
    '7+8fHR199913Ozo68PGRkZHW1lZZlgviS3cXcYMBYGFh4dSpU5OTk4cPH+7q6nIcZ3R09ObNm9u3b49EIi8iuPv37//5z3++fPny'
    'xMSEZVk9PT08z5dcPAHgwCFA8gDzAJ9en3uUI6YYIWKV7sD4wiPdx/sra06c/vuFO/cHxtbmcj6HDwkAAQV4BsCBzYNFgAgwn4P/'
    'eX5kRZeIzfNKWZoGVjIG0cxUUvty4OHFa3cex5NLCc1kCu8T/CJw5Im9QcwRQhRFkSSpvLy8vr6+ubm5sbGxurp6amrq1q1bzc3N'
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


# Independent public UI capture: only the same twelve small credential-free cells.
_CAPTURE_C = (
    'iVBORw0KGgoAAAANSUhEUgAAAPwAAAAWCAIAAABrFmbUAAAclUlEQVR4nO17+2+U193n9zz3Z64ee2xsbAMGbHwFGxMgaULSsKSl'
    'gYS0arV6oyjVKt28vWlV7faH95f9A6pVW6mXSEm3aVXoaksEel8CCRTCzRjHhkBqjOOXi++Xscdje27P9ZyzP3ztx+OZMZvdlVZa'
    'dY/QaDw85/L9fj/ne38I5xz+j4YLXALy5Z9nK58CAKx8/l8cueQSi4NAQKQgZAEsAAZAADQAFUAGIMCACwAAhAEwAL5yfgFABC4A'
    'OECAArFAygK4AAqADOADEIFxYABAQOIAFAAARADinWEt0zjnjDFRFPO+m6apaRoA2LatKIr3PKWUMSZJEiGrCzHGXNfNfcybXkD7'
    '6hRcx/tzYWGhrKwM/0wmk6FQiHOeuwsAALicCpSvTqSU2rbNOff5fIwxy7IEQVBV1TvayueT5G4Yhq7r3rFN0xRFUZblwicRt4wx'
    'QoggCN4UPGomk9F1HX8vpJ38fYM+TUEUmW4K8ADg4mh8gdk1paXPhbUNAGEAYjBBQdADENcxF2VdAQ7AZXAVcERQTJCoQeQ5UP7b'
    'o+kU6LtrSqo5tGmgUk5FG0CQQc4aQHSwKJSIQLgLDAAEEAUAYIwhVlRVRSGhIAkhlFLEvQd3x3EKEUAppZSi7EVRpJQ6juO6rs/n'
    'wwUty1oGXzHQu66LwHUcB1fANQEAv+Mz+MWDOMqdcYbnzPk9fzDGOOeCAISQLy93xhgevth9y3/SdV2kF09OVoZhGIqiLFORQ/vy'
    'WXO1CN4Sx3GQU96uyB2PR6u7UkpW5Iec8rSL4zimaQaDwWw2iwpAWEusx1xcNpPJ+P1+FK23nSiKnHPOuSeDQrKRyNzTGoYhiqJH'
    'lAeg3LHMBwqGCw85nL718FF8dmtF5V3F92/qN++pDmqUhHVIJsHvA0WSJD0MYAOnwAlwARQAzgGEJCXXJ+Y+7p+cMeXrt+Z3RyN2'
    'U2nDBmJYNKiqOgDokAWQRaAAkssBGAiAghcEAXnFOXcchxCC7DVNEw+PmhvpKtRQCI480rwFUXHmqNv84UnTdV1ZlimlpmkSQlRV'
    'tW1bEARCSDqdDgQCRacLguA4jgf6ubm5cDhMCMGbmauGKXXWE1/RI5mmyRgLBAKEkNVLmzPwqiuKIgiCoiieoHN3WQ8zy/DFU2Yy'
    'GUVR/H5/b2/vjRs3stksALzwwgsdHR0+n8/jDqU09xCCKNqOjVfKtu3BwcGBgYGHDx+mUqm2tratW7c2NTWVlJQUpRAB7f3p9/sH'
    'Bgbu3bs3OTlpGIamae3t7S+88IIoinhtClfA6Qh0SqllWUtLS/fv37979+6mTZsOHz6MAitKPANZABkoCBzu3E8/nshkjdCs6+tL'
    'ZXlmPm27j+71UUfZt2ffniZdAqCuHJBkv8AIB2BgqVS1AUDPcrgzMD/y2J61+byQTcWdhcW5xkotHR8JCGJTbUtrcwQECEmgAkiy'
    'DLbpKVrEZSqV+vTTTwcGBizLAgDLsiRJ0jTNtm1d13/0ox9ZlqXreq7fAgCO43DO8ceZmZmRkZH+/v50Om1ZVjQa3b17d1NTEwAs'
    'Li6ux3+P+cjA8fHx7u7upaWlpaUlSZI2b97c2NjY1tbmbVdoZyRJkmWZcz41NXXq1ClJklKpFK4cDodbW1t3796N+u7LgB4RPz09'
    'ffXqVUrpoUOHKioqipoRD9CO44yNjY2Ojg4NDdm2bdu2pmn79u3bu3evz+crquwkbwlCCLLvxo0bp06d2rp161e/+tXBwcGzZ88O'
    'DAy89dZbeGU1TfOMHQ7TMDSfjm7ozMzMb37zG0VR3nzzTdu2h4aGzpw5c+vWrbfeegsnKko+AagnJEmilGYymTNnzqRSqWeffbay'
    'snJqaurmzZu3b98+cuRIc3Oz5/DlUp57ZxD0v/vd7yYmJiYmJnbt2nX06FFY30RSkDkIEgPwQde9oYwY9pWWxxOGwUuuPJhxlLSq'
    'hK/f/Oyfbw5WR8v3tGw/8FRD+1afAIJKgAjAwXaIYBOYoHA3ljakMMgBiwpjZsqKm4vEERbpg88+qwyNba6qbm7Y2rq9cksJ2VIm'
    'KYoEDN08QK4Gg8EtW7YoiiLLMooKAD7++OO7d+/u3btXEARd1wv9VM+hn52d7evr6+vrq6ioePrpp2VZ/uyzzz788MOBgYE33ngj'
    'FAqtg7FlZYd2vqen58KFC6lU6qWXXiotLc1kMrFY7Pz5821tbel0WlXVPMRzxogoeOoGheX3+99++220AISQysrKoqpqvSEIguu6'
    'ly9f/uCDDzZu3PiNb3wDiims3CBkYmLixo0bd+7caWpq6uzsVBQFaf/iiy+OHTtWlHbJ2wzVBiHko48+isViP/jBD7Zt29be3j46'
    'OnrhwoXvfOc7mqZhVJF381DrE0Li8fj7779vWdYPf/jD1tZWAGhpabl+/frJkydPnDjx1ltvKYpimtnVuAoAOS6KInpgV69effTo'
    '0cGDBw8fPgwAra2tgUDg3XffdRynubm5qKrIQ7MoiseOHTNN8/bt27Ozs5xzBFBR3rkgcIAMh/sJuL+4sKiXGyBYnNPSsOuyO7HY'
    'szubR9J3rTR9ODkzvcB6PvtbZdD9D//uWy0bw7oCEjhUDsUBPk3ArXQmo4dckDQQjSwQIgXB196w79InfxuJzXb3j1f29DfXRnZv'
    'C7352ot1UZ0INJd7ALB9+/Zt27Z5ZxsdHZ2eng6Hw0eOHMFf0JQX0s45l2V548aN7e3tzc3NdXV1hBBRFK9duzY4ODg3N1deXl7I'
    'N28wxiils7Ozp0+fNgzj4MGDhw4dAgDLsmZnZ0tLSwHA7/cXag0iCLCimx3HsSyLUlpVVbVz507PIqHD/YTd8yXiuteuXbt9+3Yo'
    'FDIMYz23nhCCfh26QLt27aqpqamvr6+trcXo6MKFCw8ePEin00VBL3iHk2VZlmXTNIeHh6PRKAogk8kcOnRI07S5uTlkroehPOIB'
    'QJKkO3fuVFVVtba2mqaZTCaDweDXvva1+vr6W7du4TN5zhmuidraMIzLly/7fL6DBw8CQDweB4B9+/Z1dHTMzs4CQJ5xR+JxYLQk'
    'SZLP52toaNixY0cgEJiZmUkmk4iAoheGA7gAth8+/nw8K0vg11yZqVGdKylXypiMBsrKTe6TfdWCtqH/i9i13sHB4dgXjyeSLtgE'
    'AMAFiLvwt9GFlMs1TQJIA0somrNkJ8fn42rIn7VlEEKSElkylVv3Ri53fzYem8s61kpAD4wxwzAMw/DI4ZxblnXx4sVkMvnaa681'
    'Njaig5sneCQZZ0Uikc7Ozm9+85uNjY2qqoqi2NDQsH379sXFxVgs9oRcheu6giBwzgcHB4eHh7/97W+/+uqr6NbKslxbW3vw4EH0'
    '8gHANM0nrINKs6SkRFEUxpjjOAAgrIyiGZjCMTEx8cEHH2QymZdffpkQMj4+jqFO3mMeNwRBKCkpaWlpefHFF2tra5EnLS0tW7du'
    'XVpaSiaTRXdZxqvHPl3XW1pa0DNBf3F+fh4jG3Qt0I3JXcKxbfwdrTPKTNO0UCiEKaddu3bhlbVtO09y6CaiUbNte3JyMhqNomaK'
    'RqN4CZuamvx+/xM4hUfinAuCIEkSHtXn80UiEYyEMLtXOFEEoABLAJ8OP5QVZVNlWVAzdTJd65vXM4983ArJ4MQzmbnMvs6v7m5/'
    'dmPltvlERg+VcAlsABvUDEA8CTOPpmo0f3Opr041dWu0aZNSHRUCGlcEEB2Iiv6dm5o3btwm+aJc9Km+oM2pC8uCRNdF13VMHQKA'
    'ZVnJZPLzzz8vKytD+65pWq5B9yZ6aPY4gLjEXIJhGJIkYWS5HutQFxBCTp48WV5e3tnZyRjzMqQAQClFvHLO80w0Dkw26LpummY4'
    'HMaT5Fok0zQFQcjTlbl/IhWu605OTp44cULTtFdffVXXdU3TvKxU4bHRtqCm89YRBME0zUQikUwmJUmqqKgoSrXgrUIpzWazkiS9'
    '8sorpmn+6U9/ev/99xOJxLlz56qrqzFxi9FD3iFkRUEHDi0d6nLLspB9juNgVg4AFEVBLbK6vbB669CKIYuRKYyxYDC4bdu2ZDL5'
    'BDUDKxoFv+P9MU3Tdd1UKuU4TuGZl08OwABuL8DwQlqjSkdNtDqgRiH13edb33i2tYQ5xIJgILht8+bdLdHY5FRmKbmppraxqVoC'
    'sMEBUJcAplMwM5OIaIFNAW2j5D5VWfLKzh37Kyq2SApJMYWxqmjJs195Op5IulwqraiqrSvTFR9Z4by9ojJQZowxXde7u7snJye/'
    '//3vowWAlcxY7sh1GxAZhBBMVDuO4/f7R0dHdV0vKysreuG9ZSmlruvOzc09/fTTg4ODZ86c+dWvfvXzn//8vffe6+vrQztpWRYh'
    'JE/jmobh5esAIB6Pz87OWpb13nvv/eIXv3j33Xdv3LiBaXvIiZhxiKLokeZx4ObNm6Ojo9u3b29rayspKXFdN51OQ4EHi8dWFEVV'
    'VbSNGBASQubm5mKx2KVLl7744ovGxsb1wolV5UEpxRAqGAw6jhOLxWZnZwcHB2Ox2E9/+lNPJRTmjzhjsiyjtA4cOHDlypU//OEP'
    'b7/9NgCMjIx0dXWNjY3JsoxKPU9biKKIpgr1vaIoyAJMBKE/gzoM7896dQoP05RSTOGhPHBNyM1V5+5OgYjQP55JMl/YCFbbML2Y'
    'jjJnR3ZhYnHm37703KkLlyrD2tGXvnLt4h2Jmgq3Ols6ojJIAAoQgUOGQNeDWUPWRJtFQyX2KI1kjVaTRHnILY9ev969qSqya19j'
    '1+dX0tmlykiwpaUeOc5X8qWeHsX8hiAIs7OzN2/ejEajoVDIO7OnCzw/TZIkD0m5aXVcp7+/f3x8vK6uTlEUL/tcOHAKekQ9PT2c'
    '8y1btmzYsCGbzY6NjR0/frynp+fHP/4xTs8zNZquA1m+e5IklZSUVFZWlpeXNzU12bb96NGjs2fP3r9///XXX/dSf7nDc1YFQUgm'
    'kz09PefPn6+trT106FBNTU1/fz9jDD3yQvfM8/VRo3HOs9nsuXPn+vv7fT6fbduNjY2vvPKKpmmFyQ/IBT2iJB6P//rXv66pqfnu'
    'd7+byWR6e3sppadPn56cnDx69GjRBBD69OhaHDlyRBCEO3fu/OxnPyOEhMPhqqqqlpaW4eFhnJincb1MFn7xkqGYnHYcx3EcRVEC'
    'gUBhfQBWQhz0jvB/MXeLJhUtL+TY6PzBIEmhe/BRSvSHXL9kgyL6BUp8giBY2YBP1XRxemZUVaGqwj/Q92DHZt8ze1qV5bIrtwCG'
    'szAUjy+YtDSgWQyyLgSJPDOdKPVF/AH543RKUUlVdUnv7TnXTQf00N7du7AoK66tzuT6KqZpjo6Otre3l5SUCDnBIqxTbYC1Mboo'
    'itPT06dPnzZN8+DBg5gZK0L7ykDDCADJZLKzs3PHjh242vT09NLSUl9fHz6DyrUo/1ET79+/v7KycvPmzZFIRJbl+vr6kydP9vb2'
    'fu973yvcFHUQ0iXLcn9/f1dXlyzLx44d27Fjh2malNJQKJRMJrFkli83xtCyoSECAL/ff+DAga1bt05OTsbj8VQq9Ze//KWjo2P/'
    '/v2Fuy+zAy9EOp3+5S9/ubCw8JOf/KS+vp5S2tDQcO/evd7e3suXLx89etTLjOZiyLYsRVMx81hbW3vs2LE9e/YgZDVN27Bhw+3b'
    'tyORCEZsfv+aa4f0YPlDFEXMMXtaWZZlQsjjx4/RPS08vW3bkiSJouj9L0ZRHjjwPsB6eXoOj+fgQTLJyqszicBkGuaJT9bCC/4K'
    's6Tyr7d6t7XucD7quXm7u7muYVNtpKIUntpZrgJo4IocYgSGl2AiucRkn+grnQeYVII0WGq3lV27OsUnaG1Ha//Zf+m6fP6ZjuZE'
    'rKd2Q3BnkyAACMAZ5yJZxQ2s+KloElVVbWho8NSzZ99zxe9NzE1uOI4zPz9/6dKlsbGxw4cPt7S0oOlbz633PNJEIvHUU081NTUx'
    'xrAkEgwGv/71rw8ODnoF47w+CEapyyj+kslkSktLMRhDhkcikQMHDoyMjACAZVmiSHIliKRhvJtKpXp7ewcGBoLB4NmzZy9evGjb'
    'tuM4jx8//vDDD9Pp9IsvvpgnPo8cNHe4TigU2rt3r+u6CwsLw8PDH3/88cWLF58Eei9IHR8fLy8vb2lpwRKdKIr79++3LKu7u9vj'
    'UZ7WREmg704ICYVCnZ2dnmDm5ubOnDnjOM6KylnjX6KCR5IsywqFQp4tTqVSmMqcmZlZzzp7ChKrEoh+WZaxhInlLeRLUTOXcWA6'
    'vhhPzFjRMFWCsQwscbBM+Mvtgdijf02kjDf2vOCPBK91X44G9C2byxqqtLACMoDIASgxBIgvzKeNRZvBork0uqDNi9LkfCJ7c3Jp'
    'dKwmWLKrqXEhk304Mhr2BzZXBdoba3wAAgNJIK7LRXmZBC/yc12Xcx6PxwkhdXV1HsO9El4ublDwGP4irDF2unLlSk9PT1tb2/PP'
    'P49yKRqA4kDOy7K8a9euyclJrIijKxwIBBRFwfQXIjtP4wqiCGw5HkWowIr+QkT5/X7LsmzbtiwrFMqv6RqGgZ0XmqYdPHhw7969'
    'mEK0LMswjMnJyenp6W3btlVVVRVaaSQWVpSaF2RjXItJzFQqdf78+byoevnk3je8XqqqYoQhSdLMzAwWCIPBIOZrGWOmaeb5WNKK'
    'V5qbwkcLZVnW/Px8JpNpaGjwdsljOtYakXH79++PxWL9/f2WZQWDQZ/PF4/H79+/j05bUbHhjrIsBwIBXddlWcboB9uksDqI2afC'
    'uYIKuk63lUmaNWXRqQeT4/GF+BITLozHBqhMyjanLKCCygj5tPf6TGz8+Wf3igAiADABmORzIUCz1SFR0zJzyZGH00OzRiLJae/o'
    '6IKkxpmQZQRkf4Zon3z6qSY7X+ncLlDQCBBgEl9VXVj8R6CIoriwsEApxcyDl+XgnK+X8JYkCWWfSCROnTrV3d1dUVHx8ssvb9iw'
    'AQCwbavoROSMaZrZbPZb3/oWIWRoaAi5Z9u267qPHz8uKSnBPDXWaPOmo0eKXxYWFkzTDAQCiBnTNIeGhvx+v6IoRZPlGMUBgKIo'
    '9fX1u3fv7ujo2LVr1549e/bt24es2L9//86dO4ueHLGOR00kEt6ZkeRMJoO4KprAWM0h4OGeeeaZRCLxzjvvLC0tVVZWqqp6/fr1'
    'P//5z4lEAt1lzA/kLpFKJtH8ua7717/+9fe///3Dhw81TbMs68qVK8ePH1dV1auwFAkJVkp6FRUVzz//vCiKx48fR4ijkUokEnv2'
    '7CkaiXurefYuHo8HAgEUEgb4+HthrhcAVAl2VId/fOS5V9s2tm9SgnQuYiRLiZK0RBaqMqjuOmBkWSAYzmQyBNz2XRUrLBOAQKkC'
    'T2+pfv25ztf21O/bGNjEM1Ezo3M3rOtJ00qksj4JFCE0O7WkBSKq6LZsk0MiaASAAZFW/YTcTklRFDOZjCAImKX1IraiLooXwVNK'
    'h4aGPvnkk66urmAweOjQoaamJrQhUBCA5g60Az6fr7y8vKqq6o9//GNfXx/qr97e3nPnznlNHOFweO1UwXEdtNLYQ/HOO++cOHFi'
    'cXFRVdVkMnnnzp2rV696TTu2vebGogXjnKODCgCY3QYA7CPw+XzoO0CxzJVHlOu6vb29x48ff++99/Ccc3NzMzMzXV1dH3300Wpi'
    'dG0kvKaHKZVKUUr7+vouXryoqiqWYHVdr66urq+v37lzp2EYrusGg8Hc82OXJZLR19d34cIF9ALDK2PHjh04FwB0HVG43G2HgZBh'
    'GGgl0un01atX79+/n0wmfT6fZVlVVVXt7e379u0DgEQigQYnT/BYYREEYXx8/N69e11dXZzzpaWlRCLR3t6uquru3bvR1ufTz5kr'
    'sCRIQ4YxaeujU/bccGZ0Kdu1OL5gmM2lm3ZUbfrzf/2Dn9EKjb18YOc//fuv6AABAJEBMLAlMAEMgJgBozFjbi4zNLvYMx0bSRtU'
    'CnRu7wjEzYv//NFcemlrtfb6i1v/4z885wOQGAMzC6oGogQ5QSoWjy3LOnny5KVLl377298Gg0H01z2I5OLey3ICwOTk5NmzZy9c'
    'uCDLckVFRW1tLeavDMOora198803i9C+tssS61PXrl2bnp72+/0o5S1btjQ3N9fU1BSzkwxA8Dj/6NGj69evj42NYRqRc+73++vq'
    '6pqbm2trayVJKug1LN5liTTOz893d3dfvnz5jTfe6OjoKAzfvUDFtu2RkZG7d+8+ePDA7/ejc48dl1u2bGlra6urqxOFnLmEgQd6'
    'bJsGANu2U6kUWljUjoSQYDBYW1u7TjDkuja3XQfTXslkcmpqCg2cYRhVVVXhcNjv9+dk3IjHMgCwbVdRFI8GzPfPzMxwzhOJBCEk'
    'Go1GIhFd14s65XnFC9M0x8bGkCLHcVCLmKa5cePGmpqaIoLnDggu5dQivgUQXIBMEiYW4T7A8Ly10af+99//y8OBgVK/prqp//yf'
    '/vHw0xUKgI6gB+ACuA4VJdFhQEQABsMJGOYwasAXE/MS1y+f+HB2PJYFvrXa/19++u22Wl9EkYC5bjoj+YPYWryMoBXX07KseDye'
    'SCS8Nq/1hldPZIwlk8m5ubnFxUVYydnjFVIUpaysLBqNLrNuHdAjcB3HmZ6eRtFjv0kkEsESYbH9GcBqNOI4ztTUVDKZxPIQeuqR'
    'SKSsrAynO44jy7nALQ569Dhc181kMoODgw0NDaWlpYWgz+2rNU0zHo8vLi56+X70ZsPhcHl5uaqqa6nOAT3khCCYQ0BFklsIzGvw'
    'X1lmtZ/eS9nmCia3LTmbzfp8mscyJN7rAcyttGNN26tzeemtPB5563u94GgxVVXNjWC8IjEAFLCAMeAMZBuAA4gAJkAawOBgZGH4'
    'Qbz7xvWpsdGdTfWvvvxSTbnMXdAkEHEd4pldAThwAg6ACbDgQMYF04AHA4/7ej9bMozqaPif/vEVdXn3FUNPVkuJeaWGJ0efOLB8'
    '4aEBL7n3FgXWoTFXu4qYAtCj9HN3R4Zj5OqJo1hllDGWH9riKPrmx5fU9JCTG+Q5/bNfZqzbZIVSwmXyQP+/O/4ffomEEwAAfBOC'
    'rNDAgVNKHSYIsmC4kEikMslkMODbWBnBFDuemCDoOazmo8gyRQhqCpDK8tj8AuUk4tdqS/XVe7J8W/LvcK4C+1KkfDlYrN7/AtDn'
    '9tNj8oSsvLySa0kwH712o2UJYsrIQzlqH7TbXvC9cgFyXfP/idyLGvZC8nNb9osS7rquIivA/z/ova/FQI+DAbhrX+tzHBAJKNJa'
    '0C8vhFDGtCMTRIkToAB85f1CEUDl3sJrQJ9ru72+pidk1osOSqmX08RGo8I3S/Jo9zS9txHiHnNB3nnWP4YnwfwGb286plO9+lHO'
    'm5brDu9+Yq0gN6RZQ0dBeIO5b74yIKcZMS+KBfL3DXogyyqg6CcFcBgwBpIEAgClIInLmj6HXLayJvM0PQBQANsFIgLy3DJZWBWW'
    'nyfexGUVm9s49L9AR47gvc6lPCjkQ7aYT48XpqjrCGvNyFrwMUo55PgS3nUtelTGmCiIQNiTJe7BF9GP5Z2iF6+Qutwy3JrDF1D9'
    'pAL138Fgy0avyKdAAGQBuAAEvRoRBADmYXt5CCs49n5lAALhgG/LoKb3a553IeQpPMycrNdO+IThSdfrxQAA27bRRYEcBcyLvTWH'
    'SOAcOAiMM5dyzDFwDpQybwtCAP9xDkBEDz8EBAAOhOSuAwCUrTppHjUcCEcmesZhfaooW36SAzBOvC0Kn8z7nYPAvatMCCrz1WuR'
    'c0H+B5PJd5WVpdIpAAAAAElFTkSuQmCC'
)


# Independent birthday keypad capture: no form fields, only twelve small cells.
_CAPTURE_D = (
    'iVBORw0KGgoAAAANSUhEUgAAAPwAAAAWCAIAAABrFmbUAAAcxklEQVR4nO17eXBc1dXnufetvakXWVtbkmV5w/KGd4xwLOMQoAyE'
    '5auvwpDFAf6YcVKVSvwHmSxV/JEwpCqUgQp8KWAyIZMFis0CG0hsLFvG8oa8yLtlWYu1L713v/3e+eNIz61W2+GrqXwzU5NTKlX3'
    '6/vuO/ee3z33d865j3DO4X9LbOAikC/fnk39pwAw9f8/UPKHS4ADI0BNDkkCGgfgoBDwElAAJADitp8cIANgwOk0tQkzAbKcJIGY'
    'DoRFUAC8AIL7OwcA4AS7sYHzyS9UxAa6rguCIEkS55wxJggCAFiWJUkSACSTyUAgQCnlnNu2jRcBgHPuOA6llFKKXwkhtm2Louiq'
    'Ztu2IAiETJln+tgBwDRNWZaxpa7riqKIoojtTdOUJIkQEo/Hw+EwAGSzWZ/P5/YNXOQw+VAAcJ+LejqOQwiRJAnV+5J2d0f9d8U0'
    'TUopPtSdN8uybNv2eDzYRtM0RVEmFcgbO/n/GfScMAaGAOI4k7oo/NvH7ZR71yxYXCfAHfPAy0GwHVESAIBwsCydgiHIAugWSH7g'
    'ElAAMwcqiQHtAfmFTw45SumauQ1LQ+TOMCg2OKJOHaKC4tjgKKCZWlAEAAaMAlAQlZvpqGmax+PRNI1z7vV68SJjbApARb66V/A/'
    'LglRFKctgxmgd280DAOxouu6LMuO47jg03VdVdUZOtrARcYnn4XrJJfLSZLkLpvputmU0i9jd8656wUcx+Gc/91lgMuMUor+IpfL'
    '5XK5WbNmTW904+MNr2BZliAIlFLTNG3bTiQS2WxWVVWv11taWprL5XD2U6lUSUnJtN4YM21LUSZNaBjG8PCwLMu5XM7v95eUlOBE'
    'FDghFMdxBEFw/Q1+jcfjlmUNDQ1VV1dzziORiG3bsizPNLM7ZneWGWM4U319faIo1tXVOY5j27arXr4wcDgwAMIpHB2B1sHM8Hhs'
    '/5XEymDg3LXIfaujicGB+rm1tg2lQRBklYDEjaxX8QAQ0IHLQESFA0tzcf/53sP9eprm9rR91jR3dt+8yObbK4YGxqqromERZAVs'
    'ACp7OACxcsAcECYH4o59fHx8bGxMVdVQKMQ5TyQSACBJ0ujoaF1dXTab9Xg8rhUAgFKK7lkQBMSrZVmxWMw0zUAgMDExEQwGy8vL'
    'RVG8tfscGRkpLS3FNZZOpwOBQDKZREM4jhMMBlVVtW07mUxGIpECNFNKLctijOH0xmIxn8+naZogCGgIr9cbCoUQVMVWThExTdPj'
    '8RiGMTIyUl5eTinNH7ULG/yPzp5zblmW4ziJRMLr9YbDYcSbuw0WiJjfEU6NZVlvvvnm9evXCSGJROKuu+5qamqKRqO44n0+X4ES'
    'hFIcczqdtm376NGj7e3tExMTjDGv1ztnzpzGxsZly5Zxzg3DUJRps486uZoRQpqbmy9dujQ2NiZJkqIo0Wh0/fr1S5cuzW+WL5xz'
    'F/Smaeq6fubMmY6OjuPHj9fV1f34xz9GQBRdMBwYA2owMUeh7WTXuOnRSkp7DceyaP+1IbPEf2LfMcdq37B23bpVs/0ylJUIEaUE'
    'AGQARoAIIDmC7ghZAU5cSMXS4TQNR2cv/GJ4YGjsytlM5trFL8A0V9y2avVtS0q9ML8SJAKq6AXHgSn0IOJjsVh7e/vRo0fHx8cF'
    'QUA/ret6LpcLh8PPPfcc8oT8accN3e/349dLly6dP3++s7NzcHBQEISKiorbb7+9oaGhtrZ2pq/Jn72Kigr8bJrm5cuXjxw50tnZ'
    'qSiKaZpLlixZsmRJU1MTIaS0tLTgXkPXFY+KmHEc59SpU6+88ko6nY5Go6Zpcs6rqqo2bNiwYcOGkpKSL4l4x3FkWT569Oi7776b'
    'y+V27Ngxb948l664gh7d9esnT548ffp0X19fPB7nnNfU1CxdunTdunU1NTVF7X5jOlCtZDL5zjvvHDt27Jvf/GZjY2MsFnv22Wff'
    'eeedDz74QFVVdEuFy862iUAJIYFA4PDhw6+88sqKFSteeOEFSmlHR8e777778ssvf//731+xYgUAaFq2YAycc9Secz4wMLBv3z5V'
    'VX/yk59EIpGOjo69e/e++uqrjz/+eFNTU1GPlU/PcJt7//33keS5WzYhpOiCIcAoUIPCiA6dveMG8UGoAkxj0EpPxDPqpZ5l6+55'
    '83dvH7zwsfwmn12q/OfvPDCvwrNwtrdcBkWdJAgWgYEUdI3aRC5X1NLRnGmbRKmo7MjRsvlr3/sfvz9yPhGkh+5csnj9wtqG2f7V'
    'C8vCHiFfDcZYJBK55557mpqaRFEUBMG2bcuyXn/99UOHDj344IPBYBAAEolEKBRy73JH5DhOb29vW1vbkSNH1q9fv337dkmSdu/e'
    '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'
)
