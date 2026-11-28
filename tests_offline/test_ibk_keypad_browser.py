"""Offline contracts for optional IBK keypad input; no real bank submission.

Integration tests retain the collector's input ordering and submission boundary.
Keypad state-machine tests replace only browser observations and pointer input.
"""

from contextlib import ExitStack, contextmanager
import json
import traceback
import unittest
from unittest.mock import MagicMock, call, patch

import simple_bank_korea
from simple_bank_korea import ibk
from simple_bank_korea.ibk import browser, crawler, keypad
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BrowserInteractionError,
    ConfigurationError,
)
from tests_offline.test_ibk_api import FrozenDateTime, sample_snapshot
from tests_offline.test_ibk_browser import (
    CREDS, END, FORM_READY, ROW_A, START, FakeClock, FakeDriver, element, fast_collection, html_page,
)


IMAGE_ID = b"\x11" * 32
CHANGED_IMAGE_ID = b"\x22" * 32


def activate_keypad(field):
    """Synthetic focus handler reflecting the observed bank's protected inputs."""
    field.is_enabled.return_value = False
    field.get_attribute.side_effect = lambda name: "true" if name == "readonly" else None


def close_keypad(field):
    # The bank restores enabled but leaves readonly in place when it closes.
    field.is_enabled.return_value = True
    field.get_attribute.side_effect = lambda name: "true" if name == "readonly" else None


def protected_driver(*, initial_readonly=False):
    driver = FakeDriver([html_page([ROW_A], total=1)])
    for field_id in ("acnt_pwd", "rnno"):
        field = element(readonly=initial_readonly)
        field.click.side_effect = lambda field=field: activate_keypad(field)
        driver.fields[field_id] = field
    return driver


class KeypadDiagnosticTests(unittest.TestCase):
    def test_normal_traceback_includes_recognition_reason_and_image_dimensions(self):
        error = BrowserInteractionError(
            "Synthetic recognition failure",
            keypad_diagnostic={"reason": "cell_shape_unrecognized", "image_size": [372, 288],
                               "image_format": "PNG"},
            stage="input.password.keypad.recognize", submission_attempted=False,
        )
        rendered = "".join(traceback.format_exception_only(type(error), error))
        self.assertIn("[keypad: cell_shape_unrecognized; image: 372x288 PNG]", rendered)
        self.assertEqual(error.diagnostic()["message"], str(error))

    def test_traceback_revalidates_mutated_metadata_without_exposing_payloads(self):
        private = "https://invalid.example/private-keypad-token"
        error = BrowserInteractionError("Synthetic recognition failure", keypad_diagnostic={})
        error.keypad_diagnostic.update({"reason": private, "image_size": [private, 193],
                                       "image_format": private, "pixels": private})
        rendered = "".join(traceback.format_exception_only(type(error), error))
        self.assertIn("[keypad: unrecognized_keypad; image: unknown OTHER]", rendered)
        self.assertNotIn(private, rendered)
        error.keypad_diagnostic = private
        self.assertIn("[keypad: unrecognized_keypad; image: unknown unknown]", str(error))
        self.assertNotIn(private, str(error))

    def test_existing_browser_error_context_and_inheritance_are_preserved(self):
        error = BrowserInteractionError(
            "Synthetic browser failure", stage="input.password.focus",
            webdriver_error="ElementClickInterceptedException",
            field_state={"displayed": True, "enabled": False, "readonly": True},
            submission_attempted=False,
        )
        self.assertIsInstance(error, ibk.BankUnavailable)
        self.assertEqual(error.exit_code, 20)
        self.assertEqual(error.diagnostic(), {
            "status": "browser_interaction_failed", "message": "Synthetic browser failure",
            "stage": "input.password.focus", "webdriver_error": "ElementClickInterceptedException",
            "field_state": {"displayed": True, "enabled": False, "readonly": True},
            "submission_attempted": False,
        })

    def test_keypad_diagnostic_keeps_only_fixed_fields_and_copies_dimensions(self):
        private = "https://invalid.example/private-keypad-token"
        supplied = {"reason": "cell_shape_unrecognized", "image_size": [249, 193],
                    "image_format": "PNG", "url": private, "digit_map": {"0": [64, 50]}}
        expected = {"reason": "cell_shape_unrecognized", "image_size": [249, 193], "image_format": "PNG"}
        error = BrowserInteractionError("Synthetic recognition failure", keypad_diagnostic=supplied)
        supplied["image_size"][0] = 1
        first = error.diagnostic()["keypad_diagnostic"]
        self.assertEqual(first, expected)
        first["image_size"][0] = 2
        first["url"] = private
        self.assertEqual(error.diagnostic()["keypad_diagnostic"], expected)
        # Even mutation of the public stored metadata cannot add a raw payload.
        error.keypad_diagnostic["url"] = private
        self.assertNotIn(private, json.dumps(error.diagnostic()))

    def test_untrusted_diagnostic_values_cannot_publish_payloads_or_unbounded_sizes(self):
        private = "https://invalid.example/private-keypad-token"
        invalid_sizes = (None, [], [249], [249, 193, 1], [True, 193], [249.0, 193],
                         [0, 193], [-1, 193], [1_000_001, 193], [private, 193], {"value": private})
        for size in invalid_sizes:
            supplied = {"reason": private, "image_size": size, "image_format": private,
                        "pixels": private, "credentials": private}
            with self.subTest(size=size):
                error = BrowserInteractionError("Synthetic recognition failure", keypad_diagnostic=supplied)
                report = error.diagnostic()
                self.assertEqual(report["keypad_diagnostic"], {
                    "reason": "unrecognized_keypad", "image_size": None, "image_format": "OTHER",
                })
                self.assertNotIn(private, json.dumps(report))
        for source in (private, [], False, 1):
            with self.subTest(source_type=type(source).__name__):
                report = BrowserInteractionError("Synthetic failure", keypad_diagnostic=source).diagnostic()
                self.assertEqual(report["keypad_diagnostic"], {
                    "reason": "unrecognized_keypad", "image_size": None, "image_format": None,
                })


class KeypadOptionTests(unittest.TestCase):
    def test_virtual_keypad_is_opt_in_and_requires_an_actual_bool(self):
        self.assertIs(browser.BrowserOptions().virtual_keypad, False)
        self.assertIs(ibk.IBKClient().options.virtual_keypad, False)
        with patch.object(crawler, "collect_snapshot") as collect:
            for invalid in (None, 0, 1, "true", [], {}):
                with self.subTest(value_type=type(invalid).__name__):
                    with self.assertRaises(ConfigurationError):
                        browser.validate_options(browser.BrowserOptions(virtual_keypad=invalid))
                    with self.assertRaises(ConfigurationError):
                        ibk.IBKClient(virtual_keypad=invalid)
                    with self.assertRaises(ConfigurationError):
                        ibk.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password,
                                         virtual_keypad=invalid)
            collect.assert_not_called()

    def test_public_api_preserves_explicit_keypad_choice(self):
        operations = (
            lambda enabled: ibk.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password,
                                             virtual_keypad=enabled),
            lambda enabled: ibk.get_transactions(CREDS.account, CREDS.birthday, CREDS.password,
                                                 virtual_keypad=enabled),
            lambda enabled: simple_bank_korea.get_transactions(
                "ibk", CREDS.account, CREDS.birthday, CREDS.password, virtual_keypad=enabled),
        )
        with patch.object(crawler, "datetime", FrozenDateTime):
            for index, operation in enumerate(operations):
                for enabled in (False, True):
                    with self.subTest(api=index, enabled=enabled), \
                            patch.object(crawler, "collect_snapshot", return_value=sample_snapshot()) as collect:
                        operation(enabled)
                    self.assertIs(collect.call_args.args[0].virtual_keypad, enabled)

    def test_direct_collect_rejects_invalid_keypad_option_before_navigation(self):
        for invalid in (None, 0, 1, "true"):
            driver = FakeDriver()
            with self.subTest(value_type=type(invalid).__name__), self.assertRaises(ConfigurationError):
                browser.collect(driver, CREDS, START, END, virtual_keypad=invalid)
            driver.get.assert_not_called()
            driver.submit.click.assert_not_called()


class KeypadRoutingTests(unittest.TestCase):
    def test_default_still_stops_when_focus_locks_password(self):
        driver = protected_driver()
        with patch.object(keypad, "fill_keypad") as fill:
            with self.assertRaises(BrowserInteractionError) as caught:
                browser._fill_field(driver, "password", CREDS.password)
        self.assertEqual(caught.exception.stage, "input.password.inspect_after_focus")
        fill.assert_not_called()
        driver.fields["acnt_pwd"].clear.assert_not_called()
        driver.fields["acnt_pwd"].send_keys.assert_not_called()

    def test_opt_in_routes_only_locked_protected_fields_to_keypad(self):
        for label, field_id, value in (("password", "acnt_pwd", CREDS.password),
                                       ("birthday", "rnno", CREDS.birthday)):
            driver = protected_driver()
            with self.subTest(label=label), patch.object(keypad, "fill_keypad") as fill:
                browser._fill_field(driver, label, value, virtual_keypad=True, timeout=7)
            fill.assert_called_once_with(driver, field_id, value, timeout=7)
            driver.fields[field_id].click.assert_called_once()
            driver.fields[field_id].clear.assert_not_called()
            driver.fields[field_id].send_keys.assert_not_called()

    def test_opt_in_keeps_direct_input_when_protected_field_is_editable(self):
        driver = FakeDriver()
        with patch.object(keypad, "fill_keypad") as fill:
            browser._fill_field(driver, "password", CREDS.password, virtual_keypad=True)
        fill.assert_not_called()
        driver.fields["acnt_pwd"].clear.assert_called_once()
        driver.fields["acnt_pwd"].send_keys.assert_called_once_with(CREDS.password)

    def test_account_never_uses_keypad_even_when_focus_locks_it(self):
        driver = FakeDriver()
        field = driver.fields["in_cus_acn"]
        field.click.side_effect = lambda: activate_keypad(field)
        with patch.object(keypad, "fill_keypad") as fill:
            with self.assertRaises(BrowserInteractionError):
                browser._fill_field(driver, "account", CREDS.account, virtual_keypad=True)
        fill.assert_not_called()
        field.clear.assert_not_called()
        field.send_keys.assert_not_called()

    def test_enabled_readonly_protected_field_can_be_focused_with_opt_in(self):
        driver = protected_driver(initial_readonly=True)
        with patch.object(keypad, "fill_keypad") as fill:
            browser._fill_field(driver, "password", CREDS.password, virtual_keypad=True)
        driver.fields["acnt_pwd"].click.assert_called_once()
        fill.assert_called_once_with(driver, "acnt_pwd", CREDS.password, timeout=45)
        driver.fields["acnt_pwd"].clear.assert_not_called()
        driver.fields["acnt_pwd"].send_keys.assert_not_called()

    def test_collection_accepts_only_protected_readonly_probe_with_opt_in(self):
        driver = protected_driver(initial_readonly=True)
        probe = {**FORM_READY, "readonly_fields": ["password", "birthday"]}
        lengths = {"acnt_pwd": 0, "rnno": 0}

        def fill(target, field_id, value, *, timeout):
            self.assertIs(target, driver)
            close_keypad(driver.fields[field_id])
            lengths[field_id] = len(value)

        context = MagicMock()
        context.__enter__.return_value = driver
        options = browser.BrowserOptions(virtual_keypad=True, timeout=1)
        with patch.object(browser, "open_browser", return_value=context), \
                fast_collection(driver, probe=probe), \
                patch.object(keypad, "_length", side_effect=lambda _, field_id: lengths[field_id]), \
                patch.object(keypad, "fill_keypad", side_effect=fill) as keypad_input:
            result = browser.collect_snapshot(options, CREDS, START, END)
        self.assertTrue(result.complete)
        keypad_input.assert_has_calls([
            call(driver, "acnt_pwd", CREDS.password, timeout=1),
            call(driver, "rnno", CREDS.birthday, timeout=1),
        ])
        self.assertEqual(keypad_input.call_count, 2)
        driver.fields["in_cus_acn"].send_keys.assert_called_once_with(CREDS.account)
        for field_id in ("acnt_pwd", "rnno"):
            driver.fields[field_id].clear.assert_not_called()
            driver.fields[field_id].send_keys.assert_not_called()
        driver.submit.click.assert_called_once()

    def test_unsupported_readonly_probe_stops_before_any_input(self):
        cases = ((False, ["password"]), (True, ["account"]),
                 (True, ["password", "account"]), (True, ["unexpected"]))
        for enabled, readonly in cases:
            driver = protected_driver()
            probe = {**FORM_READY, "readonly_fields": readonly}
            with self.subTest(enabled=enabled, readonly=readonly), \
                    fast_collection(driver, probe=probe), \
                    patch.object(keypad, "fill_keypad") as fill:
                with self.assertRaises(ConfigurationError):
                    browser.collect(driver, CREDS, START, END, virtual_keypad=enabled)
            fill.assert_not_called()
            driver.submit.click.assert_not_called()
            for field in driver.fields.values():
                field.click.assert_not_called()
                field.send_keys.assert_not_called()

    def test_keypad_failure_prevents_later_field_and_submission_without_retry(self):
        driver = protected_driver()
        error = BrowserInteractionError("Synthetic keypad failed", stage="input.password.keypad.verify")
        client = ibk.IBKClient(virtual_keypad=True)

        def collect(options, credentials, start, end):
            return browser.collect(driver, credentials, start, end, virtual_keypad=options.virtual_keypad)

        with fast_collection(driver), \
                patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=collect), \
                patch.object(keypad, "fill_keypad", side_effect=error) as fill:
            with self.assertRaises(BrowserInteractionError) as caught:
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
        self.assertEqual(caught.exception.stage, "input.password.keypad.verify")
        self.assertIs(caught.exception.submission_attempted, False)
        self.assertFalse(client.auth_paused)
        fill.assert_called_once()
        driver.fields["rnno"].click.assert_not_called()
        driver.fields["acnt_pwd"].clear.assert_not_called()
        driver.fields["acnt_pwd"].send_keys.assert_not_called()
        driver.submit.click.assert_not_called()

    def test_actual_recognition_timeout_retains_metadata_before_any_key_or_query(self):
        driver = protected_driver()
        frame = keypad.KeypadFrame(element(), (100.0, 100.0, 249.0, 193.0),
                                   b"synthetic-keypad-pixels", IMAGE_ID)
        recognition_error = keypad.KeypadRecognitionError(
            reason="cell_shape_unrecognized", image_size=(249, 193), image_format="PNG",
        )
        with fast_collection(driver), \
                patch.object(keypad, "_capture", return_value=frame), \
                patch.object(keypad, "_length", return_value=0), \
                patch.object(keypad, "recognize_keypad", side_effect=recognition_error), \
                patch.object(keypad, "_click") as click:
            with self.assertRaises(BrowserInteractionError) as caught:
                browser.collect(driver, CREDS, START, END, timeout=1, virtual_keypad=True)
        report = caught.exception.diagnostic()
        self.assertEqual(report["stage"], "input.password.keypad.recognize")
        self.assertIs(report["submission_attempted"], False)
        self.assertEqual(report["keypad_diagnostic"], {
            "reason": "cell_shape_unrecognized", "image_size": [249, 193], "image_format": "PNG",
        })
        click.assert_not_called()
        driver.fields["acnt_pwd"].clear.assert_not_called()
        driver.fields["acnt_pwd"].send_keys.assert_not_called()
        driver.fields["rnno"].click.assert_not_called()
        driver.submit.click.assert_not_called()

    def test_keypad_authentication_notice_preserves_client_pause(self):
        driver = protected_driver()
        error = AuthenticationError("Synthetic authentication notice", stage="input.password.keypad.click")
        client = ibk.IBKClient(virtual_keypad=True)

        def collect(options, credentials, start, end):
            return browser.collect(driver, credentials, start, end, virtual_keypad=options.virtual_keypad)

        with fast_collection(driver), \
                patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=collect) as collection, \
                patch.object(keypad, "fill_keypad", side_effect=error) as fill:
            with self.assertRaises(AuthenticationError):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            self.assertTrue(client.auth_paused)
            with self.assertRaises(AuthenticationPaused):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
        collection.assert_called_once()
        fill.assert_called_once()
        driver.submit.click.assert_not_called()

    def test_password_reset_during_birthday_input_is_caught_before_submission(self):
        driver = protected_driver()
        lengths = {"acnt_pwd": 0, "rnno": 0}

        def fill(target, field_id, value, *, timeout):
            lengths[field_id] = len(value)
            close_keypad(driver.fields[field_id])
            if field_id == "rnno":
                # A late page handler resets a previously completed password.
                lengths["acnt_pwd"] = 0

        with fast_collection(driver), \
                patch.object(keypad, "fill_keypad", side_effect=fill) as keypad_input, \
                patch.object(keypad, "_length", side_effect=lambda _, field_id: lengths[field_id]):
            with self.assertRaises(BrowserInteractionError) as caught:
                browser.collect(driver, CREDS, START, END, virtual_keypad=True)
        self.assertEqual(keypad_input.call_count, 2)
        self.assertEqual(caught.exception.stage, "submission.verify_inputs")
        self.assertIs(caught.exception.submission_attempted, False)
        driver.submit.click.assert_not_called()
        for field_id in ("acnt_pwd", "rnno"):
            driver.fields[field_id].clear.assert_not_called()
            driver.fields[field_id].send_keys.assert_not_called()

    def test_submission_verifier_rejects_hidden_disabled_or_still_open_inputs(self):
        for bad_field in ("acnt_pwd", "rnno"):
            for state in ("hidden", "disabled", "keypad_open"):
                driver = protected_driver(initial_readonly=True)
                for field_id in ("acnt_pwd", "rnno"):
                    close_keypad(driver.fields[field_id])
                if state == "hidden":
                    driver.fields[bad_field].is_displayed.return_value = False
                elif state == "disabled":
                    driver.fields[bad_field].is_enabled.return_value = False
                else:
                    driver.fields[bad_field + "_layoutSingle"] = element()
                with self.subTest(field=bad_field, state=state), \
                        patch.object(keypad, "_length", side_effect=lambda _, field_id: 4 if field_id == "acnt_pwd" else 6):
                    # Hidden fields can fail the unique-visible field lookup.
                    with self.assertRaises(ibk.IBKError):
                        keypad.verify_completed_inputs(driver)
                driver.submit.click.assert_not_called()


class KeypadSimulation:
    """Observations and input events around the real fill_keypad state machine."""

    def __init__(self, field_id="acnt_pwd", *, auto_close_at=4):
        self.driver = FakeDriver()
        self.clock = FakeClock()
        self.field_id = field_id
        self.field = element(enabled=False, readonly=True)
        self.driver.fields[field_id] = self.field
        self.count = 0
        self.visible = True
        self.auto_close_at = auto_close_at
        self.mapping = {str(digit): (60 + (digit % 3) * 50, 50 + (digit // 3) * 40)
                        for digit in range(10)}
        self.frame = keypad.KeypadFrame(element(), (100.0, 100.0, 249.0, 193.0),
                                       b"synthetic-keypad-pixels", IMAGE_ID)

    def click_once(self, driver, frame, point):
        self.count += 1
        if self.auto_close_at is not None and self.count >= self.auto_close_at:
            self.visible = False
            close_keypad(self.field)

    def close_once(self, driver, field_id):
        self.visible = False
        close_keypad(self.field)

    @contextmanager
    def running(self):
        with ExitStack() as stack:
            self.capture = stack.enter_context(patch.object(keypad, "_capture", return_value=self.frame))
            self.length = stack.enter_context(patch.object(keypad, "_length", side_effect=lambda *_: self.count))
            self.click = stack.enter_context(patch.object(keypad, "_click", side_effect=self.click_once))
            self.close = stack.enter_context(patch.object(keypad, "_close", side_effect=self.close_once))
            self.visibility = stack.enter_context(patch.object(keypad, "_visible", side_effect=lambda *_: self.visible))
            self.recognize = stack.enter_context(patch.object(
                keypad, "recognize_keypad", side_effect=lambda *_: dict(self.mapping)))
            stack.enter_context(patch.object(browser, "_find_field", return_value=self.field))
            stack.enter_context(patch.object(keypad.time, "monotonic", side_effect=self.clock.now))
            stack.enter_context(patch.object(keypad.time, "sleep", side_effect=self.clock.sleep))
            yield self

    def fill(self, value=None, *, timeout=1):
        if value is None:
            value = CREDS.password if self.field_id == "acnt_pwd" else CREDS.birthday
        return keypad.fill_keypad(self.driver, self.field_id, value, timeout=timeout)


class KeypadStateMachineTests(unittest.TestCase):
    def assert_no_direct_input_or_submission(self, simulation):
        simulation.field.clear.assert_not_called()
        simulation.field.send_keys.assert_not_called()
        simulation.driver.submit.click.assert_not_called()
        for invocation in simulation.field.get_attribute.call_args_list:
            self.assertNotIn(invocation.args[0], {"value", "innerHTML", "outerHTML"})
        simulation.field.get_property.assert_not_called()

    def test_password_observes_each_increment_and_accepts_automatic_close(self):
        simulation = KeypadSimulation()
        with simulation.running():
            simulation.fill()
        self.assertEqual(simulation.count, len(CREDS.password))
        self.assertEqual(simulation.click.call_count, len(CREDS.password))
        self.assertEqual([invocation.args[2] for invocation in simulation.click.call_args_list],
                         [simulation.mapping[digit] for digit in CREDS.password])
        self.assertGreaterEqual(simulation.capture.call_count, len(CREDS.password))
        self.assertGreaterEqual(simulation.recognize.call_count, len(CREDS.password))
        simulation.close.assert_not_called()
        self.assertFalse(simulation.visible)
        self.assertTrue(simulation.field.is_enabled())
        self.assertIsNotNone(simulation.field.get_attribute("readonly"))
        self.assert_no_direct_input_or_submission(simulation)

    def test_six_digit_birthday_closes_through_ui_and_keeps_masked_length(self):
        simulation = KeypadSimulation("rnno", auto_close_at=7)
        with simulation.running():
            simulation.fill()
        self.assertEqual(simulation.click.call_count, 6)
        self.assertEqual(simulation.count, 6)
        simulation.close.assert_called_once_with(simulation.driver, "rnno")
        self.assertFalse(simulation.visible)
        self.assertTrue(simulation.field.is_enabled())
        self.assertIsNotNone(simulation.field.get_attribute("readonly"))
        self.assert_no_direct_input_or_submission(simulation)

    def test_nonempty_initial_field_is_not_cleared_or_appended_to(self):
        simulation = KeypadSimulation()
        simulation.count = 2
        with simulation.running(), self.assertRaises(BrowserInteractionError):
            simulation.fill()
        simulation.click.assert_not_called()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 2)
        self.assert_no_direct_input_or_submission(simulation)

    def test_click_with_no_increment_is_not_retried(self):
        simulation = KeypadSimulation()
        with simulation.running():
            simulation.click.side_effect = lambda *_: None
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.verify")
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 0)
        self.assertGreater(simulation.clock.now(), 0)
        self.assert_no_direct_input_or_submission(simulation)

    def test_double_increment_stops_without_attempting_to_correct_input(self):
        simulation = KeypadSimulation()
        with simulation.running():
            simulation.click.side_effect = lambda *_: setattr(simulation, "count", simulation.count + 2)
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.verify")
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 2)
        self.assert_no_direct_input_or_submission(simulation)

    def test_pointer_exception_after_partial_input_is_sanitized_without_retry(self):
        from selenium.common.exceptions import TimeoutException
        simulation = KeypadSimulation()
        private_detail = "synthetic-keypad-private " + " ".join((CREDS.account, CREDS.password, CREDS.birthday))

        def interrupted(*_):
            simulation.count += 1
            raise TimeoutException(private_detail)

        with simulation.running():
            simulation.click.side_effect = interrupted
            try:
                simulation.fill()
            except BrowserInteractionError as error:
                rendered = "".join(traceback.format_exception(type(error), error, error.__traceback__))
                report = error.diagnostic()
                self.assertEqual(error.stage, "input.password.keypad.click")
                self.assertEqual(report["webdriver_error"], "TimeoutException")
                for output in (rendered, str(error), repr(error), json.dumps(report)):
                    for secret in (private_detail, CREDS.account, CREDS.password, CREDS.birthday):
                        self.assertNotIn(secret, output)
            else:
                self.fail("A pointer failure must not be ignored")
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 1)
        self.assert_no_direct_input_or_submission(simulation)

    def test_changed_digit_map_after_one_key_stops_before_the_next_click(self):
        simulation = KeypadSimulation()

        def recognize(_):
            result = dict(simulation.mapping)
            if simulation.count:
                result["0"], result["1"] = result["1"], result["0"]
            return result

        with simulation.running():
            simulation.recognize.side_effect = recognize
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.recognize")
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 1)
        self.assert_no_direct_input_or_submission(simulation)

    def test_changed_image_reference_with_same_digit_map_stops_before_next_click(self):
        simulation = KeypadSimulation()
        changed_frame = keypad.KeypadFrame(simulation.frame.element, simulation.frame.rect,
                                          simulation.frame.png, CHANGED_IMAGE_ID)
        with simulation.running():
            simulation.capture.side_effect = lambda *_: changed_frame if simulation.count else simulation.frame
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.recognize")
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assertEqual(simulation.count, 1)
        self.assert_no_direct_input_or_submission(simulation)

    def test_image_change_during_last_real_pointer_click_cannot_be_reported_complete(self):
        simulation = KeypadSimulation()
        real_click = keypad._click
        simulation.driver.execute = MagicMock()

        def execute(command, payload):
            self.assertEqual(command, "actions")
            simulation.click_once(simulation.driver, simulation.frame, (0, 0))
            return {"value": None}

        def observe(script, *arguments):
            if "getBoundingClientRect" in script:
                return [100.0, 100.0, 249.0, 193.0, 1280, 900, True]
            if "elementFromPoint" in script:
                return True
            self.fail("The pointer adapter must only observe geometry and the click target")

        simulation.driver.execute.side_effect = execute
        simulation.driver.execute_script.side_effect = observe
        with simulation.running(), \
                patch.object(keypad, "_click", side_effect=real_click) as actual_click, \
                patch.object(keypad, "_image_id", side_effect=lambda *_: (
                    CHANGED_IMAGE_ID if simulation.count == 4 else IMAGE_ID)):
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.click")
        self.assertEqual(actual_click.call_count, 4)
        self.assertEqual(simulation.driver.execute.call_count, 4)
        self.assertEqual(simulation.count, 4)
        simulation.close.assert_not_called()
        self.assert_no_direct_input_or_submission(simulation)

    def test_capture_image_change_before_any_input_can_be_reobserved(self):
        simulation = KeypadSimulation()
        observations = 0

        def capture(*_):
            nonlocal observations
            observations += 1
            if observations == 1:
                self.assertEqual(simulation.count, 0)
                raise keypad.KeypadRecognitionError("Synthetic image changed during first capture")
            return simulation.frame

        with simulation.running():
            simulation.capture.side_effect = capture
            simulation.fill()
        self.assertEqual(simulation.click.call_count, 4)
        self.assertEqual(simulation.count, 4)
        self.assert_no_direct_input_or_submission(simulation)

    def test_initial_image_loading_can_be_observed_without_input_retries(self):
        simulation = KeypadSimulation()
        attempts = 0

        def recognize(_):
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                self.assertEqual(simulation.count, 0)
                raise keypad.KeypadRecognitionError("Synthetic loading image")
            return dict(simulation.mapping)

        with simulation.running():
            simulation.recognize.side_effect = recognize
            simulation.fill()
        self.assertGreater(attempts, len(CREDS.password))
        self.assertEqual(simulation.click.call_count, len(CREDS.password))
        self.assertEqual(simulation.count, len(CREDS.password))
        self.assert_no_direct_input_or_submission(simulation)

    def test_unrecognized_image_times_out_before_any_click(self):
        simulation = KeypadSimulation()
        with simulation.running():
            simulation.recognize.side_effect = keypad.KeypadRecognitionError("Synthetic unsupported image")
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill(timeout=1)
        self.assertEqual(caught.exception.stage, "input.password.keypad.recognize")
        simulation.click.assert_not_called()
        simulation.close.assert_not_called()
        self.assertLessEqual(simulation.clock.now(), 1.5)
        self.assert_no_direct_input_or_submission(simulation)

    def test_capture_change_timeout_preserves_reason_without_first_click(self):
        simulation = KeypadSimulation()
        with simulation.running():
            simulation.capture.side_effect = keypad.KeypadRecognitionError(reason="image_changed_during_capture")
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill(timeout=1)
        self.assertEqual(caught.exception.diagnostic()["keypad_diagnostic"], {
            "reason": "image_changed_during_capture", "image_size": None, "image_format": None,
        })
        simulation.recognize.assert_not_called()
        simulation.click.assert_not_called()
        simulation.close.assert_not_called()
        self.assert_no_direct_input_or_submission(simulation)

    def test_recognition_failure_after_partial_input_preserves_metadata_without_retry(self):
        simulation = KeypadSimulation()

        def recognize(_):
            if simulation.count:
                raise keypad.KeypadRecognitionError(
                    reason="digit_ambiguous", image_size=(371, 288), image_format="PNG",
                )
            return dict(simulation.mapping)

        with simulation.running():
            simulation.recognize.side_effect = recognize
            with self.assertRaises(BrowserInteractionError) as caught:
                simulation.fill()
        self.assertEqual(caught.exception.stage, "input.password.keypad.recognize")
        self.assertEqual(caught.exception.diagnostic()["keypad_diagnostic"], {
            "reason": "digit_ambiguous", "image_size": [371, 288], "image_format": "PNG",
        })
        self.assertEqual(simulation.count, 1)
        simulation.click.assert_called_once()
        simulation.close.assert_not_called()
        self.assert_no_direct_input_or_submission(simulation)

    def test_input_change_during_capture_stops_before_another_digit(self):
        for change in ("reset", "enabled", "readonly", "hidden"):
            simulation = KeypadSimulation("rnno", auto_close_at=7)

            def capture(*_):
                if simulation.count == 1:
                    if change == "reset":
                        simulation.count = 0
                    elif change == "enabled":
                        simulation.field.is_enabled.return_value = True
                    elif change == "readonly":
                        simulation.field.get_attribute.side_effect = lambda name: None
                    else:
                        simulation.field.is_displayed.return_value = False
                return simulation.frame

            with self.subTest(change=change), simulation.running():
                simulation.capture.side_effect = capture
                with self.assertRaises(BrowserInteractionError) as caught:
                    simulation.fill()
                self.assertEqual(caught.exception.stage, "input.birthday.keypad.recognize")
                simulation.click.assert_called_once()
                simulation.close.assert_not_called()
                self.assert_no_direct_input_or_submission(simulation)

    def test_incorrect_close_outcomes_stop_without_reentering(self):
        for outcome in ("still_visible", "still_disabled", "length_changed"):
            simulation = KeypadSimulation("rnno", auto_close_at=7)

            def close(*_):
                if outcome == "still_visible":
                    return
                simulation.visible = False
                if outcome == "length_changed":
                    simulation.count = 0
                    close_keypad(simulation.field)

            with self.subTest(outcome=outcome), simulation.running():
                simulation.close.side_effect = close
                with self.assertRaises(BrowserInteractionError) as caught:
                    simulation.fill()
            self.assertIn(caught.exception.stage, {"input.birthday.keypad.close", "input.birthday.keypad.verify"})
            self.assertEqual(simulation.click.call_count, 6)
            simulation.close.assert_called_once()
            self.assert_no_direct_input_or_submission(simulation)


class ScreenshotPanel:
    def __init__(self):
        self.captures = 0

    def is_displayed(self):
        return True

    @property
    def screenshot_as_png(self):
        self.captures += 1
        return b"synthetic-keypad-only-pixels"


class KeypadAdapterTests(unittest.TestCase):
    def test_real_pointer_builder_sends_one_click_at_viewport_coordinates(self):
        driver = FakeDriver()
        driver.execute = MagicMock(return_value={"value": None})
        driver.execute_script.side_effect = [
            [100.0, 200.0, 249.0, 193.0, 1280, 900, True],
            True,
        ]
        frame = keypad.KeypadFrame(element(), (100.0, 200.0, 249.0, 193.0), b"synthetic-pixels", IMAGE_ID)
        with patch.object(keypad, "_image_id", return_value=IMAGE_ID) as image_id:
            keypad._click(driver, frame, (65, 51))
        self.assertEqual(image_id.call_count, 2)
        driver.execute.assert_called_once()
        command, payload = driver.execute.call_args.args
        self.assertEqual(command, "actions")
        self.assertEqual(len(payload["actions"]), 1)
        pointer = payload["actions"][0]
        self.assertEqual(pointer["type"], "pointer")
        self.assertEqual(pointer["parameters"]["pointerType"], "mouse")
        actions = pointer["actions"]
        self.assertEqual([action["type"] for action in actions],
                         ["pointerMove", "pointerDown", "pointerUp"])
        self.assertEqual((actions[0]["origin"], actions[0]["x"], actions[0]["y"]),
                         ("viewport", 165, 251))
        self.assertEqual((actions[1]["button"], actions[2]["button"]), (0, 0))
        self.assertEqual(driver.execute_script.call_args.args[1:], (frame.element, 165, 251))
        for invocation in driver.execute_script.call_args_list:
            self.assertNotIn("dispatchEvent", invocation.args[0])
            self.assertNotIn(".click(", invocation.args[0])
            self.assertNotIn("tk.", invocation.args[0])

    def test_moved_obscured_or_offscreen_keypad_sends_no_pointer_actions(self):
        cases = (
            ([102, 200, 249, 193, 1280, 900, True], True, (65, 51)),
            ([100, 200, 249, 193, 1280, 900, True], False, (65, 51)),
            ([100, 200, 249, 193, 300, 900, True], True, (65, 51)),
            ([100, 200, 249, 193, 1280, 900, True], True, (0, 0)),
        )
        for geometry, unobstructed, point in cases:
            driver = FakeDriver()
            driver.execute = MagicMock(return_value={"value": None})
            driver.execute_script.side_effect = [geometry, unobstructed]
            frame = keypad.KeypadFrame(element(), (100.0, 200.0, 249.0, 193.0), b"synthetic-pixels", IMAGE_ID)
            with self.subTest(geometry=geometry, unobstructed=unobstructed, point=point), \
                    patch.object(keypad, "_image_id", return_value=IMAGE_ID), \
                    self.assertRaises(BrowserInteractionError):
                keypad._click(driver, frame, point)
            driver.execute.assert_not_called()

    def test_changed_image_before_or_during_click_never_repeats_pointer_actions(self):
        for when in ("before", "during"):
            driver = FakeDriver()
            driver.execute = MagicMock(return_value={"value": None})
            driver.execute_script.side_effect = [
                [100.0, 200.0, 249.0, 193.0, 1280, 900, True], True,
            ]
            frame = keypad.KeypadFrame(element(), (100.0, 200.0, 249.0, 193.0),
                                       b"synthetic-pixels", IMAGE_ID)
            observations = [CHANGED_IMAGE_ID] if when == "before" else [IMAGE_ID, CHANGED_IMAGE_ID]
            with self.subTest(when=when), patch.object(keypad, "_image_id", side_effect=observations), \
                    self.assertRaises(BrowserInteractionError):
                keypad._click(driver, frame, (65, 51))
            self.assertEqual(driver.execute.call_count, 0 if when == "before" else 1)

    def capture_driver(self, *, attributes=None, enabled=False):
        driver = FakeDriver()
        field = element(enabled=enabled, readonly=True)
        values = {"type": "password", "data-tk-kbdType": "number", "readonly": "true"}
        values.update(attributes or {})
        field.get_attribute.side_effect = values.get
        panel = ScreenshotPanel()
        driver.fields["acnt_pwd"] = field
        driver.fields["acnt_pwd_layoutSingle"] = panel
        driver.execute = MagicMock(return_value={"value": None})
        driver.save_screenshot = MagicMock()
        driver.get_screenshot_as_png = MagicMock()
        return driver, field, panel

    def test_capture_reads_only_associated_panel_and_checks_geometry_after_image(self):
        driver, field, panel = self.capture_driver()
        geometry = [100, 200, 249, 193, 1280, 900, True]
        driver.execute_script.side_effect = [True, geometry, geometry]
        with patch.object(keypad, "_image_id", return_value=IMAGE_ID) as image_id:
            frame = keypad._capture(driver, "acnt_pwd")
        self.assertIs(frame.element, panel)
        self.assertEqual(frame.rect, (100, 200, 249, 193))
        self.assertEqual(frame.png, b"synthetic-keypad-only-pixels")
        self.assertEqual(frame.image_id, IMAGE_ID)
        self.assertEqual(image_id.call_count, 2)
        self.assertEqual(panel.captures, 1)
        self.assertEqual(driver.execute_script.call_args_list[0].args[1:], (panel, field))
        self.assertEqual(driver.execute_script.call_count, 3)
        driver.execute.assert_not_called()
        driver.save_screenshot.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()
        self.assertEqual({entry.args[0] for entry in field.get_attribute.call_args_list},
                         {"type", "data-tk-kbdType", "readonly"})

    def test_capture_rejects_wrong_input_type_or_association_before_screenshot(self):
        cases = (({"type": "text"}, False, True),
                 ({"data-tk-kbdType": "qwerty"}, False, True),
                 ({"readonly": None}, False, True),
                 ({}, True, True),
                 ({}, False, False))
        for attributes, enabled, associated in cases:
            driver, _, panel = self.capture_driver(attributes=attributes, enabled=enabled)
            driver.execute_script.side_effect = None
            driver.execute_script.return_value = associated
            with self.subTest(attributes=attributes, enabled=enabled, associated=associated), \
                    self.assertRaises(BrowserInteractionError):
                keypad._capture(driver, "acnt_pwd")
            self.assertEqual(panel.captures, 0)
            driver.execute.assert_not_called()
            driver.get_screenshot_as_png.assert_not_called()

    def test_capture_discards_image_when_geometry_changes_during_screenshot(self):
        driver, _, panel = self.capture_driver()
        driver.execute_script.side_effect = [
            True,
            [100, 200, 249, 193, 1280, 900, True],
            [102, 200, 249, 193, 1280, 900, True],
        ]
        with patch.object(keypad, "_image_id", return_value=IMAGE_ID), \
                self.assertRaises(BrowserInteractionError):
            keypad._capture(driver, "acnt_pwd")
        self.assertEqual(panel.captures, 1)
        driver.execute.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()

    def test_capture_rejects_mixed_image_before_and_after_screenshot(self):
        driver, _, panel = self.capture_driver()
        geometry = [100, 200, 249, 193, 1280, 900, True]
        driver.execute_script.side_effect = [True, geometry, geometry]
        with patch.object(keypad, "_image_id", side_effect=[IMAGE_ID, CHANGED_IMAGE_ID]), \
                self.assertRaises(keypad.KeypadRecognitionError) as caught:
            keypad._capture(driver, "acnt_pwd")
        self.assertEqual(caught.exception.diagnostic(), {
            "reason": "image_changed_during_capture", "image_size": None, "image_format": None,
        })
        self.assertEqual(panel.captures, 1)
        driver.execute.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()

    def test_capture_never_screenshots_when_viewport_recovery_fails(self):
        driver, _, panel = self.capture_driver()
        driver.execute_script.side_effect = None
        driver.execute_script.return_value = True
        with patch.object(keypad, "_ensure_panel_visible", side_effect=BrowserInteractionError(
                "숫자 키패드 전체가 화면 안에 표시되지 않았습니다.")) as ensure_visible:
            with self.assertRaises(BrowserInteractionError):
                keypad._capture(driver, "acnt_pwd")
        ensure_visible.assert_called_once_with(driver, panel)
        self.assertEqual(panel.captures, 0)
        driver.get_screenshot_as_png.assert_not_called()


if __name__ == "__main__":
    unittest.main()
