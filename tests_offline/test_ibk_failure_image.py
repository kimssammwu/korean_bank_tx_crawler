"""Explicit export of the exact failed keypad frame; no browser or bank calls.

The PNGs below are synthetic blank panels. Integration coverage runs the real
collector, recognition rejection and browser cleanup with a fake WebDriver.
State-machine cases distinguish current failure pixels from stale frames.
"""

import base64
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from simple_bank_korea.ibk import browser, keypad
from simple_bank_korea.ibk.errors import BrowserInteractionError, ConfigurationError
from simple_bank_korea.ibk.keypad_image import KeypadRecognitionError, recognize_keypad
from tests_offline.test_ibk_browser import CREDS, END, START, fast_collection
from tests_offline.test_ibk_input_diagnostics import fake_browser_lifecycle
from tests_offline.test_ibk_keypad_browser import IMAGE_ID, KeypadSimulation, protected_driver


PRIVATE_DETAIL = "https://invalid.example/synthetic-private-keypad-reference"


def png_bytes(color="white", *, image_format="PNG"):
    output = BytesIO()
    Image.new("RGB", (249, 193), color).save(output, format=image_format)
    return output.getvalue()


def failure(image=None):
    return BrowserInteractionError(
        "Synthetic keypad recognition failure",
        stage="input.password.keypad.recognize", submission_attempted=False,
        keypad_diagnostic={"reason": "cell_shape_unrecognized", "image_size": [249, 193],
                           "image_format": "PNG", "url": PRIVATE_DETAIL},
        keypad_png=image,
    )


class FailureImageExportTests(unittest.TestCase):
    def test_export_is_explicit_and_preserves_original_bytes_without_logging_them(self):
        payload = png_bytes()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "failed.png"
            error = failure(payload)
            shown = json.dumps(error.diagnostic()) + str(error) + repr(error)
            self.assertNotIn(PRIVATE_DETAIL, shown)
            self.assertNotIn(base64.b64encode(payload).decode("ascii"), shown)
            self.assertNotIn(repr(payload), shown)
            self.assertEqual(list(Path(folder).iterdir()), [])

            self.assertIs(error.save_keypad_image(target), True)
            self.assertEqual(target.read_bytes(), payload)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertNotIn(str(target), json.dumps(error.diagnostic()))

    def test_missing_or_unbounded_image_does_not_create_a_file(self):
        for data in (None, bytearray(png_bytes()), b"x" * 1_000_001):
            with self.subTest(kind=type(data).__name__), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / "failed.png"
                self.assertIs(failure(data).save_keypad_image(target), False)
                self.assertFalse(target.exists())

    def test_invalid_or_non_png_payload_does_not_write_or_replace_original_failure(self):
        for data in (b"not a PNG", png_bytes(image_format="JPEG")):
            with self.subTest(signature=data[:8]), tempfile.TemporaryDirectory() as folder:
                error = failure(data)
                report = error.diagnostic()
                target = Path(folder) / "failed.png"
                with self.assertRaises(ConfigurationError):
                    error.save_keypad_image(target)
                self.assertFalse(target.exists())
                self.assertEqual(error.diagnostic(), report)
                self.assertEqual(error.exit_code, 20)

    def test_existing_files_and_symlinks_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            original = directory / "original.png"
            original.write_bytes(b"keep this file")
            link = directory / "link.png"
            link.symlink_to(original)
            dangling = directory / "dangling.png"
            dangling.symlink_to(directory / "absent.png")
            for target in (original, link, dangling):
                with self.subTest(name=target.name), self.assertRaises(ConfigurationError):
                    failure(png_bytes()).save_keypad_image(target)
            self.assertEqual(original.read_bytes(), b"keep this file")
            self.assertTrue(link.is_symlink())
            self.assertTrue(dangling.is_symlink())
            self.assertFalse((directory / "absent.png").exists())


class FailureImageCollectionTests(unittest.TestCase):
    def test_real_recognition_failure_exports_after_browser_cleanup_before_any_key_or_query(self):
        driver = protected_driver()
        payload = png_bytes()
        frame = keypad.KeypadFrame(driver.fields["acnt_pwd"],
                                   (100.0, 100.0, 249.0, 193.0), payload, IMAGE_ID)
        options = browser.BrowserOptions(profile_dir=Path("unused-fake-profile"),
                                         timeout=1, virtual_keypad=True)
        with tempfile.TemporaryDirectory() as folder, \
                fake_browser_lifecycle(driver), fast_collection(driver), \
                patch.object(keypad, "_capture", return_value=frame) as capture, \
                patch.object(keypad, "_length", return_value=0), \
                patch.object(keypad, "_click") as click:
            with self.assertRaises(BrowserInteractionError) as caught:
                browser.collect_snapshot(options, CREDS, START, END)
            error = caught.exception
            self.assertEqual(error.stage, "input.password.keypad.recognize")
            self.assertIs(error.submission_attempted, False)
            self.assertEqual(error.diagnostic()["keypad_diagnostic"]["reason"], "cell_shape_unrecognized")
            driver.quit.assert_called_once_with()
            click.assert_not_called()
            driver.fields["rnno"].click.assert_not_called()
            driver.submit.click.assert_not_called()
            self.assertEqual(list(Path(folder).iterdir()), [])

            capture_count = capture.call_count
            target = Path(folder) / "failed.png"
            self.assertIs(error.save_keypad_image(target), True)
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(capture.call_count, capture_count)
            driver.quit.assert_called_once_with()

    def test_initial_timeout_exports_last_failed_frame_instead_of_first_frame(self):
        simulation = KeypadSimulation()
        first = replace(simulation.frame, png=png_bytes("white"))
        last = replace(simulation.frame, png=png_bytes("#eeeeee"))
        captures = []

        def capture(*_):
            frame = first if not captures else last
            captures.append(frame)
            return frame

        with simulation.running():
            simulation.capture.side_effect = capture
            simulation.recognize.side_effect = recognize_keypad
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill(timeout=1)
        self.assertGreater(len(captures), 1)
        simulation.click.assert_not_called()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "last.png"
            self.assertIs(caught.exception.save_keypad_image(target), True)
            self.assertEqual(target.read_bytes(), last.png)
            self.assertNotEqual(target.read_bytes(), first.png)

    def test_failed_initial_recapture_does_not_retain_previous_attempts_frame(self):
        for capture_error in (
            KeypadRecognitionError("image_changed_during_capture"),
            BrowserInteractionError("Synthetic panel no longer in view"),
        ):
            simulation = KeypadSimulation()
            current = replace(simulation.frame, png=png_bytes())
            attempts = 0

            def capture(*_):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    return current
                raise capture_error

            with self.subTest(error=type(capture_error).__name__), simulation.running():
                simulation.capture.side_effect = capture
                simulation.recognize.side_effect = recognize_keypad
                with self.assertRaises(BrowserInteractionError) as caught:
                    simulation.fill(timeout=1)
            self.assertGreater(attempts, 1)
            simulation.recognize.assert_called_once_with(current.png)
            simulation.click.assert_not_called()
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / "must-not-exist.png"
                self.assertIs(caught.exception.save_keypad_image(target), False)
                self.assertFalse(target.exists())

    def test_partial_input_failure_exports_current_frame_without_retrying_a_key(self):
        simulation = KeypadSimulation()
        first = replace(simulation.frame, png=png_bytes("white"))
        failed = replace(simulation.frame, png=png_bytes("#eeeeee"))

        def capture(*_):
            return failed if simulation.count else first

        def recognize(data):
            if simulation.count:
                self.assertEqual(data, failed.png)
                raise KeypadRecognitionError("digit_ambiguous", image_size=(249, 193), image_format="PNG")
            return dict(simulation.mapping)

        with simulation.running():
            simulation.capture.side_effect = capture
            simulation.recognize.side_effect = recognize
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(simulation.count, 1)
        simulation.click.assert_called_once()
        self.assertEqual(simulation.capture.call_count, 3)
        simulation.close.assert_not_called()
        simulation.driver.submit.click.assert_not_called()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "partial.png"
            self.assertIs(caught.exception.save_keypad_image(target), True)
            self.assertEqual(target.read_bytes(), failed.png)

    def test_partial_input_recapture_failure_cannot_export_the_previous_digit_frame(self):
        simulation = KeypadSimulation()
        current = replace(simulation.frame, png=png_bytes())

        def capture(*_):
            if simulation.count:
                raise KeypadRecognitionError("image_changed_during_capture")
            return current

        with simulation.running():
            simulation.capture.side_effect = capture
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(simulation.count, 1)
        simulation.click.assert_called_once()
        self.assertEqual(simulation.capture.call_count, 3)
        self.assertEqual(simulation.recognize.call_count, 2)
        simulation.close.assert_not_called()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "must-not-exist.png"
            self.assertIs(caught.exception.save_keypad_image(target), False)
            self.assertFalse(target.exists())
