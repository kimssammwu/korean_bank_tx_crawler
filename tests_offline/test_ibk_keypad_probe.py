"""Credential-free keypad diagnostic boundaries; no browser or bank requests."""
from contextlib import ExitStack, contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import tempfile
import traceback
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image
from selenium.common.exceptions import WebDriverException

from simple_bank_korea.ibk import keypad, keypad_probe, keypad_storage
from simple_bank_korea.ibk.browser import BrowserOptions, FIELD_NAMES
from simple_bank_korea.ibk.errors import BrowserInteractionError, ConfigurationError
from simple_bank_korea.ibk.keypad_image import KeypadRecognitionError


PRIVATE_DETAIL = "synthetic-private-driver-detail-account-000000000001"
MAPPING = {str(digit): (64 + (digit % 4) * 41, 50 + (digit // 4) * 41) for digit in range(10)}


def image_bytes(*, image_format="PNG", size=(249, 193)):
    output = BytesIO()
    Image.new("RGB", size, "white").save(output, format=image_format)
    return output.getvalue()


class Simulation:
    def __init__(self):
        self.driver = MagicMock(name="driver")
        self.driver.capabilities = {"browserVersion": "157.0.8103.78"}
        self.fields = {name: MagicMock(name=name) for name in FIELD_NAMES.values()}
        self.guard_results = []
        self.guard_calls = 0
        self.ratio = 1.25
        self.clock = 0.0
        self.open_calls = 0
        self.frame = keypad.KeypadFrame(MagicMock(name="panel"),
                                       (100.0, 200.0, 249.0, 193.0),
                                       image_bytes(), b"internal-image-identity")
        self.probe = {"status": "form_visible", "fields": list(FIELD_NAMES), "readonly_fields": [],
                      "browser_permissions": {"loopback-network": "granted", "local-network": "prompt"}}
        self.driver.execute_script.side_effect = self.script

    def script(self, source, *arguments):
        if "Array.from(arguments).every" in source:
            self.guard_calls += 1
            if len(arguments) != 3 or set(arguments) != set(self.fields.values()):
                raise AssertionError("All three visible fields must be checked together.")
            return self.guard_results.pop(0) if self.guard_results else True
        if source == "return window.devicePixelRatio;":
            return self.ratio
        raise AssertionError("Unexpected script in a credential-free probe.")

    def sleep(self, seconds):
        self.clock += seconds

    @contextmanager
    def browser(self, options):
        self.open_calls += 1
        try:
            yield self.driver
        finally:
            self.driver.quit()

    @contextmanager
    def installed(self):
        with ExitStack() as stack:
            self.open_mock = stack.enter_context(patch.object(keypad_probe, "open_browser", side_effect=self.browser))
            self.navigate = stack.enter_context(patch.object(keypad_probe, "_navigate"))
            self.page = stack.enter_context(patch.object(keypad_probe, "probe_page", return_value=self.probe))
            self.ensure = stack.enter_context(patch.object(keypad_probe, "_ensure_bank_page"))
            stack.enter_context(patch.object(keypad_probe, "_find_field", side_effect=lambda driver, name: self.fields[name]))
            self.capture = stack.enter_context(patch.object(keypad_probe, "_capture", return_value=self.frame))
            self.recognize = stack.enter_context(patch.object(keypad_probe, "recognize_keypad", return_value=dict(MAPPING)))
            self.numeric_click = stack.enter_context(patch.object(keypad, "_click", side_effect=AssertionError("Digit click")))
            stack.enter_context(patch.object(keypad_probe.time, "monotonic", side_effect=lambda: self.clock))
            stack.enter_context(patch.object(keypad_probe.time, "sleep", side_effect=self.sleep))
            yield self


class KeypadProbeTests(unittest.TestCase):
    def assert_no_credentials_or_submission(self, simulation, result=None):
        for element in simulation.fields.values():
            element.send_keys.assert_not_called()
            element.clear.assert_not_called()
            self.assertFalse(any(call.args == ("value",) for call in element.get_attribute.call_args_list))
        simulation.numeric_click.assert_not_called()
        simulation.driver.submit.click.assert_not_called()
        simulation.driver.get_screenshot_as_png.assert_not_called()
        simulation.driver.save_screenshot.assert_not_called()
        if result is not None:
            self.assertEqual(result["scope"], "keypad_only")
            self.assertIs(result["credentials_submitted"], False)
            self.assertIs(result["submission_attempted"], False)
            self.assertEqual(result["key_clicks"], 0)
            encoded = json.dumps(result)
            for forbidden in (PRIVATE_DETAIL, "internal-image-identity", "https://", "image_path", "mapping"):
                self.assertNotIn(forbidden, encoded)

    def test_success_focuses_only_selected_empty_field_and_does_not_write(self):
        for field in ("password", "birthday"):
            with self.subTest(field=field), Simulation().installed() as simulation, \
                    patch.object(keypad_probe, "_save_png") as save:
                result = keypad_probe.inspect_keypad(BrowserOptions(), field=field, observe_seconds=2)
                self.assertEqual(result["status"], "keypad_recognized")
                self.assertEqual(result["recognized_digits"], 10)
                self.assertEqual(result["stage"], "keypad_probe." + field + ".recognize")
                self.assertEqual(result["image_size"], [249, 193])
                self.assertEqual(result["panel_size"], [249.0, 193.0])
                self.assertEqual(result["device_pixel_ratio"], 1.25)
                self.assertIs(result["image_saved"], False)
                simulation.fields[FIELD_NAMES[field]].click.assert_called_once_with()
                for other, name in FIELD_NAMES.items():
                    if other != field:
                        simulation.fields[name].click.assert_not_called()
                simulation.page.assert_called_once_with(simulation.driver, seconds=2)
                simulation.driver.quit.assert_called_once_with()
                self.assertEqual(simulation.guard_calls, 3)
                save.assert_not_called()
                self.assert_no_credentials_or_submission(simulation, result)

    def test_nonempty_or_unverified_fields_stop_before_first_focus_or_capture(self):
        for guard in (False, None, 0, 1, [], PRIVATE_DETAIL):
            with self.subTest(guard=guard), Simulation().installed() as simulation:
                simulation.guard_results = [guard]
                result = keypad_probe.inspect_keypad(BrowserOptions())
                self.assertEqual(result["status"], "browser_interaction_failed")
                self.assertEqual(result["stage"], "keypad_probe.password.focus")
                for element in simulation.fields.values():
                    element.click.assert_not_called()
                simulation.capture.assert_not_called()
                simulation.driver.quit.assert_called_once_with()
                self.assert_no_credentials_or_submission(simulation, result)

    def test_nonempty_after_focus_or_after_capture_or_before_save_prevents_export(self):
        for guards, capture_count in (([True, False], 0), ([True, True, False], 1),
                                      ([True, True, True, False], 1)):
            with self.subTest(guards=guards), tempfile.TemporaryDirectory() as directory, \
                    Simulation().installed() as simulation:
                target = Path(directory) / "empty-panel.png"
                simulation.guard_results = list(guards)
                result = keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
                self.assertEqual(result["status"], "browser_interaction_failed")
                self.assertIs(result["image_saved"], False)
                self.assertFalse(target.exists())
                self.assertEqual(simulation.capture.call_count, capture_count)
                simulation.driver.quit.assert_called_once_with()
                self.assert_no_credentials_or_submission(simulation, result)

    def test_explicit_png_export_keeps_original_bytes_and_private_mode(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"
            result = keypad_probe.inspect_keypad(BrowserOptions(), image_path=str(target))
            self.assertIs(result["image_saved"], True)
            self.assertEqual(target.read_bytes(), simulation.frame.png)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(simulation.guard_calls, 4)
            self.assert_no_credentials_or_submission(simulation, result)

    def test_recognition_failure_returns_safe_metadata_and_exports_last_valid_frame(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "failure.png"
            simulation.recognize.side_effect = KeypadRecognitionError(
                "cell_shape_unrecognized", image_size=(249, 193), image_format="PNG")
            result = keypad_probe.inspect_keypad(BrowserOptions(timeout=1), image_path=target)
            self.assertEqual(result["status"], "browser_interaction_failed")
            self.assertEqual(result["stage"], "keypad_probe.password.recognize")
            self.assertEqual(result["keypad_diagnostic"], {
                "reason": "cell_shape_unrecognized", "image_size": [249, 193], "image_format": "PNG"})
            self.assertNotIn("recognized_digits", result)
            self.assertIs(result["image_saved"], True)
            self.assertEqual(target.read_bytes(), simulation.frame.png)
            self.assertLessEqual(simulation.clock, 1)
            self.assertGreater(simulation.capture.call_count, 1)
            simulation.fields[FIELD_NAMES["password"]].click.assert_called_once_with()
            self.assert_no_credentials_or_submission(simulation, result)

    def test_image_readiness_retry_is_bounded_at_eight_seconds(self):
        with Simulation().installed() as simulation:
            simulation.recognize.side_effect = KeypadRecognitionError("layout_ambiguous")
            result = keypad_probe.inspect_keypad(BrowserOptions(timeout=180))
            self.assertEqual(simulation.clock, 8)
            self.assertEqual(result["keypad_diagnostic"]["reason"], "layout_ambiguous")
            simulation.fields[FIELD_NAMES["password"]].click.assert_called_once_with()
            self.assert_no_credentials_or_submission(simulation, result)

    def test_capture_failure_never_exports_a_frame_from_an_earlier_attempt(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"
            simulation.capture.side_effect = [simulation.frame] + [
                KeypadRecognitionError("image_changed_during_capture") for _ in range(20)]
            simulation.recognize.side_effect = KeypadRecognitionError("layout_incomplete")
            result = keypad_probe.inspect_keypad(BrowserOptions(timeout=1), image_path=target)
            self.assertEqual(result["keypad_diagnostic"]["reason"], "image_changed_during_capture")
            self.assertIs(result["image_saved"], False)
            self.assertFalse(target.exists())
            simulation.driver.quit.assert_called_once_with()
            self.assert_no_credentials_or_submission(simulation, result)

    def test_capture_state_guard_failure_is_not_retried_or_exported(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"
            simulation.capture.side_effect = BrowserInteractionError("확인된 숫자 보안 입력기 상태와 다릅니다.")
            result = keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
            self.assertEqual(result["status"], "browser_interaction_failed")
            self.assertIs(result["image_saved"], False)
            simulation.capture.assert_called_once_with(simulation.driver, "acnt_pwd")
            self.assertFalse(target.exists())

    def test_form_or_loopback_permission_failure_stops_before_any_focus(self):
        cases = ({"status": "not_ready"},
                 {"status": "security_program_required"},
                 {"browser_permissions": {"loopback-network": "denied"}},
                 {"browser_permissions": {"loopback-network": "prompt"}},
                 {"browser_permissions": {"loopback-network": "unknown"}})
        for changed in cases:
            with self.subTest(changed=changed), Simulation().installed() as simulation:
                simulation.probe.update(changed)
                result = keypad_probe.inspect_keypad(BrowserOptions())
                self.assertNotEqual(result["status"], "keypad_recognized")
                for element in simulation.fields.values():
                    element.click.assert_not_called()
                simulation.capture.assert_not_called()
                self.assert_no_credentials_or_submission(simulation, result)

    def test_invalid_arguments_fail_before_browser_start(self):
        cases = ((None, {}), (BrowserOptions(timeout=float("nan")), {}),
                 (BrowserOptions(timeout=True), {}), (BrowserOptions(headless=1), {}),
                 (BrowserOptions(), {"field": "account"}), (BrowserOptions(), {"field": []}),
                 (BrowserOptions(), {"observe_seconds": True}),
                 (BrowserOptions(), {"observe_seconds": float("inf")}),
                 (BrowserOptions(), {"observe_seconds": 0}),
                 (BrowserOptions(), {"image_path": 42}),
                 (BrowserOptions(), {"image_path": ""}),
                 (BrowserOptions(), {"image_path": "secret\x00.png"}),
                 (BrowserOptions(), {"image_path": "panel.jpg"}))
        for options, arguments in cases:
            with self.subTest(options=options, arguments=arguments), Simulation().installed() as simulation:
                with self.assertRaises(ConfigurationError):
                    keypad_probe.inspect_keypad(options, **arguments)
                simulation.open_mock.assert_not_called()

    def test_existing_path_or_missing_parent_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory) / "existing.png"
            existing.write_bytes(b"keep-existing-content")
            for target in (existing, Path(directory) / "missing" / "panel.png"):
                with self.subTest(target=target), Simulation().installed() as simulation:
                    with self.assertRaises(ConfigurationError):
                        keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
                    simulation.open_mock.assert_not_called()
            self.assertEqual(existing.read_bytes(), b"keep-existing-content")

    @unittest.skipUnless(os.name == "posix", "POSIX symlink check")
    def test_dangling_symlink_is_rejected_before_browser(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"
            target.symlink_to(Path(directory) / "absent.png")
            with self.assertRaises(ConfigurationError):
                keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
            simulation.open_mock.assert_not_called()

    def test_file_appearing_after_initial_validation_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"

            def capture(*arguments):
                target.write_bytes(b"concurrent-content")
                return simulation.frame

            simulation.capture.side_effect = capture
            with self.assertRaises(ConfigurationError) as caught:
                keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
            self.assertEqual(target.read_bytes(), b"concurrent-content")
            self.assertEqual(caught.exception.stage, "keypad_probe.password.save_image")
            simulation.driver.quit.assert_called_once_with()

    def test_invalid_export_bytes_format_or_size_fail_closed(self):
        bad_images = (b"not-an-image-" + PRIVATE_DETAIL.encode(),
                      image_bytes(image_format="JPEG"), b"x" * 1_000_001,
                      image_bytes(size=(4097, 1)))
        for data in bad_images:
            with self.subTest(byte_count=len(data)), tempfile.TemporaryDirectory() as directory, \
                    Simulation().installed() as simulation:
                target = Path(directory) / "panel.png"
                simulation.capture.return_value = keypad.KeypadFrame(
                    simulation.frame.element, simulation.frame.rect, data, b"internal")
                with self.assertRaises(ConfigurationError) as caught:
                    keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
                self.assertNotIn(PRIVATE_DETAIL, str(caught.exception))
                self.assertFalse(target.exists())
                simulation.driver.quit.assert_called_once_with()

    def test_save_os_error_is_not_swallowed_and_never_discloses_original_error(self):
        with tempfile.TemporaryDirectory() as directory, Simulation().installed() as simulation:
            target = Path(directory) / "panel.png"
            with patch.object(keypad_storage.os, "open", side_effect=PermissionError(PRIVATE_DETAIL)):
                try:
                    keypad_probe.inspect_keypad(BrowserOptions(), image_path=target)
                except ConfigurationError as error:
                    self.assertEqual(error.stage, "keypad_probe.password.save_image")
                    self.assertNotIn(PRIVATE_DETAIL, traceback.format_exc())
                else:
                    self.fail("Save failure must propagate.")
            self.assertFalse(target.exists())
            simulation.driver.quit.assert_called_once_with()

    def test_webdriver_error_is_sanitized_and_browser_always_closes(self):
        with Simulation().installed() as simulation:
            simulation.fields[FIELD_NAMES["password"]].click.side_effect = WebDriverException(PRIVATE_DETAIL)
            result = keypad_probe.inspect_keypad(BrowserOptions())
            self.assertEqual(result["status"], "browser_interaction_failed")
            self.assertEqual(result["webdriver_error"], "WebDriverException")
            self.assertEqual(result["stage"], "keypad_probe.password.focus")
            simulation.capture.assert_not_called()
            simulation.driver.quit.assert_called_once_with()
            self.assert_no_credentials_or_submission(simulation, result)

    def test_metadata_never_returns_nonfinite_ratio_or_unexpected_version(self):
        for ratio in (float("nan"), float("inf"), True, PRIVATE_DETAIL, -1):
            with self.subTest(ratio=ratio), Simulation().installed() as simulation:
                simulation.ratio = ratio
                simulation.driver.capabilities["browserVersion"] = PRIVATE_DETAIL
                result = keypad_probe.inspect_keypad(BrowserOptions())
                self.assertIsNone(result["device_pixel_ratio"])
                self.assertEqual(result["browser_version"], "unknown")
                self.assert_no_credentials_or_submission(simulation, result)


if __name__ == "__main__":
    unittest.main()
