"""A rejected cell reports bounded measurements, never digit labels or pixels."""

import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from simple_bank_korea.ibk import keypad_image
from tests_offline.test_ibk_keypad_image import _CAPTURE_A, canvas, cells, encode


def cell_detail(index=3, check="digit_shape", **extra):
    return {"index": index, "check": check, "dark_pixels": 32,
            "blue_pixels": 0, "bbox": [10, 6, 17, 19], **extra}


class KeypadCellDiagnosticTests(unittest.TestCase):
    def failure_for(self, image):
        with self.assertRaises(keypad_image.KeypadRecognitionError) as caught:
            keypad_image.recognize_keypad(encode(image))
        return caught.exception.diagnostic()

    def test_real_cell_rejections_identify_the_check_without_a_digit_label(self):
        empty = cells(_CAPTURE_A)
        empty[3] = Image.new("RGB", (21, 22), "white")

        foreign_dark = cells(_CAPTURE_A)
        foreign_dark[4].putpixel((9, 10), (40, 40, 40))

        logo_geometry = cells(_CAPTURE_A)
        logo_geometry[4] = Image.new("RGB", (21, 22), "white")
        ImageDraw.Draw(logo_geometry[4]).rectangle((5, 4, 10, 9), fill=(0, 120, 180))

        logo_shape = cells(_CAPTURE_A)
        logo_shape[4] = Image.new("RGB", (21, 22), "white")
        draw = ImageDraw.Draw(logo_shape[4])
        draw.rectangle((1, 1, 18, 18), fill=(0, 120, 180))
        draw.rectangle((5, 5, 14, 14), fill="white")

        digit_geometry = cells(_CAPTURE_A)
        digit_geometry[3] = Image.new("RGB", (21, 22), "white")
        ImageDraw.Draw(digit_geometry[3]).line((10, 4, 10, 16), fill="#555555", width=2)

        digit_shape = cells(_CAPTURE_A)
        digit_shape[3] = Image.new("RGB", (21, 22), "white")
        draw = ImageDraw.Draw(digit_shape[3])
        draw.line((6, 4, 13, 15), fill="#555555", width=2)
        draw.line((13, 4, 6, 15), fill="#555555", width=2)

        ambiguous = cells(_CAPTURE_A)
        ambiguous[2] = Image.blend(ambiguous[1], ambiguous[2], 0.5)

        cases = ((empty, 3, "empty"), (foreign_dark, 4, "logo_foreign_dark"),
                 (logo_geometry, 4, "logo_geometry"), (logo_shape, 4, "logo_shape"),
                 (digit_geometry, 3, "digit_geometry"), (digit_shape, 3, "digit_shape"),
                 (ambiguous, 2, "digit_ambiguous"))
        for parts, index, check in cases:
            with self.subTest(check=check):
                report = self.failure_for(canvas(parts))
                self.assertEqual(report["image_size"], [249, 193])
                self.assertEqual(report["image_format"], "PNG")
                details = report["cell"]
                self.assertEqual(details["index"], index)
                self.assertEqual(details["check"], check)
                self.assertLessEqual(set(details), {
                    "index", "check", "dark_pixels", "blue_pixels", "bbox", "distance", "margin",
                })
                self.assertEqual("distance" in details, check in {"logo_shape", "digit_shape", "digit_ambiguous"})
                self.assertEqual("margin" in details, check in {"digit_shape", "digit_ambiguous"})
                if check == "empty":
                    self.assertEqual(details, {"index": 3, "check": "empty", "dark_pixels": 0,
                                               "blue_pixels": 0, "bbox": None})
                if check == "digit_shape":
                    self.assertGreater(details["distance"], 0.27)
                if check == "digit_ambiguous":
                    self.assertLess(details["margin"], 0.16)

    def test_no_cell_details_are_added_to_decode_or_layout_failures(self):
        with self.assertRaises(keypad_image.KeypadRecognitionError) as caught:
            keypad_image.recognize_keypad(b"synthetic-invalid-image")
        self.assertEqual(set(caught.exception.diagnostic()), {"reason", "image_size", "image_format"})
        duplicate = cells(_CAPTURE_A)
        duplicate[1] = duplicate[0]
        report = self.failure_for(canvas(duplicate))
        self.assertEqual(report["reason"], "layout_incomplete")
        self.assertNotIn("cell", report)

    def test_cell_metadata_is_copied_filtered_and_resanitized(self):
        private = "synthetic-private-image-reference"
        supplied = cell_detail(distance=0.123456789, margin=0.234567891, url=private, digit="8")
        error = keypad_image.KeypadRecognitionError("cell_shape_unrecognized", cell=supplied)
        details = error.diagnostic()["cell"]
        self.assertEqual(details, cell_detail(distance=0.123457, margin=0.234568))
        supplied["bbox"][0] = 0
        details["bbox"][1] = 0
        self.assertEqual(error.diagnostic()["cell"]["bbox"], [10, 6, 17, 19])
        error.cell["payload"] = private
        self.assertNotIn(private, str(error.diagnostic()))
        self.assertNotIn(private, repr(error))
        error.cell["index"] = private
        self.assertNotIn("cell", error.diagnostic())

    def test_invalid_cell_values_do_not_enter_diagnostics(self):
        invalid = ({"index": True}, {"index": -1}, {"index": 12}, {"check": "unknown"},
                   {"dark_pixels": 901}, {"dark_pixels": True}, {"blue_pixels": -1},
                   {"bbox": [10, 6, 31, 19]}, {"bbox": [10, 6, 10, 19]},
                   {"distance": float("nan")}, {"distance": 1.1}, {"margin": float("inf")},
                   {"distance": 10 ** 400}, {"distance": -(10 ** 400)},
                   {"margin": 10 ** 400}, {"margin": -(10 ** 400)})
        for update in invalid:
            with self.subTest(update=update):
                error = keypad_image.KeypadRecognitionError("cell_shape_unrecognized", cell=cell_detail(**update))
                self.assertNotIn("cell", error.diagnostic())
        self.assertNotIn("cell", keypad_image.KeypadRecognitionError(cell={"check": "empty"}).diagnostic())

    def test_normalization_keeps_one_coherent_failure_and_existing_reason_priority(self):
        def failure(reason, index, distance):
            check = "digit_ambiguous" if reason == "digit_ambiguous" else "digit_shape"
            return keypad_image.KeypadRecognitionError(reason, cell=cell_detail(
                index=index, check=check, distance=distance, margin=0.1))

        first = failure("cell_shape_unrecognized", 3, 0.8)
        farther = failure("cell_shape_unrecognized", 8, 0.6)
        tied = failure("cell_shape_unrecognized", 8, 0.7)
        ambiguous = failure("digit_ambiguous", 1, 0.2)
        layout = keypad_image.KeypadRecognitionError("layout_incomplete")
        cases = (([first, farther], farther), ([farther, tied], farther),
                 ([farther, ambiguous], ambiguous), ([ambiguous, layout], layout))
        for errors, selected in cases:
            with self.subTest(reasons=[error.reason for error in errors]):
                with patch.object(keypad_image, "_normalizations", return_value=(
                        tuple(object() for _ in errors), (248, 192), "PNG")), \
                        patch.object(keypad_image, "_recognize_image", side_effect=errors):
                    with self.assertRaises(keypad_image.KeypadRecognitionError) as caught:
                        keypad_image.recognize_keypad(b"synthetic-input")
                report = caught.exception.diagnostic()
                self.assertEqual(report["reason"], selected.reason)
                self.assertEqual(report.get("cell"), selected.diagnostic().get("cell"))
                self.assertEqual(report["image_size"], [248, 192])


if __name__ == "__main__":
    unittest.main()
