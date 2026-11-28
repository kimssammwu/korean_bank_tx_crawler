"""Input failures and lifecycle diagnostics using fake drivers only.

These tests neither start Chrome nor contact a bank. Synthetic secrets in
driver exceptions exercise the boundary that must not print driver payloads.
"""

from contextlib import contextmanager
import json
from pathlib import Path
import traceback
import unittest
from unittest.mock import MagicMock, call, patch

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    InvalidElementStateException,
    NoSuchWindowException,
    SessionNotCreatedException,
    StaleElementReferenceException,
    TimeoutException,
    UnexpectedAlertPresentException,
    WebDriverException,
)

from simple_bank_korea import ibk
from simple_bank_korea.ibk import browser, crawler
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BankUnavailable,
    BrowserInteractionError,
    QueryUnconfirmed,
)
from tests_offline.test_ibk_browser import (
    CREDS, END, START, element, fast_collection,
)
from tests_offline.test_ibk_diagnostics import DiagnosticDriver


PRIVATE_DETAIL = (
    "synthetic-private-driver-payload "
    + " ".join((CREDS.account, CREDS.birthday, CREDS.password))
    + ' <input value="synthetic-private-value">'
)


@contextmanager
def fake_browser_lifecycle(driver):
    """Run the actual browser context manager with a patched constructor."""
    with patch.object(browser, "_private_profile", return_value=Path("unused-fake-profile")), \
            patch("selenium.webdriver.Chrome", return_value=driver) as chrome, \
            patch("selenium.webdriver.chrome.service.Service"):
        yield chrome


class InputDiagnosticTests(unittest.TestCase):
    def capture_failure(self, error_type, operation):
        try:
            operation()
        except error_type as error:
            shown = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            self.assert_anonymous(error.diagnostic())
            self.assert_anonymous(str(error))
            self.assert_anonymous(repr(error))
            self.assert_anonymous(shown)
            return error
        self.fail("Expected a classified input or browser error")

    def assert_anonymous(self, value):
        shown = json.dumps(value, ensure_ascii=False)
        for secret in (PRIVATE_DETAIL, "synthetic-private-driver-payload", "synthetic-private-value",
                       CREDS.account, CREDS.birthday, CREDS.password):
            self.assertNotIn(secret, shown)

    def assert_no_value_capture(self, driver):
        for field in driver.fields.values():
            for invocation in field.get_attribute.call_args_list:
                self.assertNotIn(invocation.args[0], {"value", "outerHTML", "innerHTML"})
            field.get_property.assert_not_called()
        driver.execute_script.assert_not_called()
        driver.save_screenshot.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()
        driver.notice.accept.assert_not_called()
        driver.notice.dismiss.assert_not_called()

    def collect(self, driver):
        with fast_collection(driver):
            return browser.collect(driver, CREDS, START, END, timeout=1)

    def assert_password_failure_stopped(self, driver):
        driver.fields["in_cus_acn"].send_keys.assert_called_once_with(CREDS.account)
        driver.fields["rnno"].send_keys.assert_not_called()
        driver.submit.click.assert_not_called()
        self.assert_no_value_capture(driver)

    def test_clear_failure_survives_real_browser_context_without_private_payload(self):
        driver = DiagnosticDriver()
        password = driver.fields["acnt_pwd"]
        password.clear.side_effect = InvalidElementStateException(PRIVATE_DETAIL)
        options = browser.BrowserOptions(profile_dir=Path("unused-fake-profile"))
        with fake_browser_lifecycle(driver), fast_collection(driver):
            error = self.capture_failure(BrowserInteractionError, lambda: browser.collect_snapshot(
                options, CREDS, START, END))
        report = error.diagnostic()
        self.assertIsInstance(error, BankUnavailable)
        self.assertEqual((error.code, error.exit_code), ("browser_interaction_failed", 20))
        self.assertEqual(report["stage"], "input.password.clear")
        self.assertEqual(report["webdriver_error"], "InvalidElementStateException")
        self.assertIs(report["submission_attempted"], False)
        password.clear.assert_called_once()
        password.send_keys.assert_not_called()
        driver.quit.assert_called_once()
        self.assert_password_failure_stopped(driver)

    def test_intercepted_focus_keeps_specific_exception_and_does_not_clear(self):
        driver = DiagnosticDriver()
        password = driver.fields["acnt_pwd"]
        password.click.side_effect = ElementClickInterceptedException(PRIVATE_DETAIL)
        error = self.capture_failure(BrowserInteractionError, lambda: self.collect(driver))
        self.assertEqual(error.stage, "input.password.focus")
        self.assertEqual(error.diagnostic()["webdriver_error"], "ElementClickInterceptedException")
        password.click.assert_called_once()
        password.clear.assert_not_called()
        password.send_keys.assert_not_called()
        self.assert_password_failure_stopped(driver)

    def test_click_triggered_readonly_or_disabled_field_stops_before_clear(self):
        for changed_state in ("readonly", "enabled"):
            driver = DiagnosticDriver()
            password = driver.fields["acnt_pwd"]
            state = {"readonly": False, "enabled": True}
            password.get_attribute.side_effect = lambda name: (
                "true" if name == "readonly" and state["readonly"] else None)
            password.is_enabled.side_effect = lambda: state["enabled"]
            password.click.side_effect = lambda: state.update({
                changed_state: changed_state == "readonly"})
            with self.subTest(changed_state=changed_state):
                error = self.capture_failure(BrowserInteractionError, lambda: self.collect(driver))
                report = error.diagnostic()
                self.assertEqual(report["stage"], "input.password.inspect_after_focus")
                self.assertEqual(report["field_state"][changed_state], changed_state == "readonly")
                self.assertNotIn("webdriver_error", report)
                self.assertIs(report["submission_attempted"], False)
                password.clear.assert_not_called()
                password.send_keys.assert_not_called()
                self.assert_password_failure_stopped(driver)

    def test_clear_triggered_readonly_state_stops_before_typing(self):
        driver = DiagnosticDriver()
        password = driver.fields["acnt_pwd"]
        state = {"readonly": False}
        password.get_attribute.side_effect = lambda name: (
            "true" if name == "readonly" and state["readonly"] else None)
        password.clear.side_effect = lambda: state.update(readonly=True)
        error = self.capture_failure(BrowserInteractionError, lambda: self.collect(driver))
        self.assertEqual(error.stage, "input.password.inspect_after_clear")
        self.assertIs(error.diagnostic()["field_state"]["readonly"], True)
        password.clear.assert_called_once()
        password.send_keys.assert_not_called()
        self.assert_password_failure_stopped(driver)

    def test_focus_replaced_element_is_refound_once_before_clear_and_typing(self):
        driver = DiagnosticDriver()
        original = driver.fields["acnt_pwd"]
        replacement = element()
        original.click.side_effect = lambda: driver.fields.update(acnt_pwd=replacement)
        with patch.object(browser, "_find_field", wraps=browser._find_field) as find:
            browser._fill_field(driver, "password", CREDS.password)
        self.assertEqual(find.call_args_list, [call(driver, "acnt_pwd"), call(driver, "acnt_pwd")])
        original.click.assert_called_once()
        original.clear.assert_not_called()
        original.send_keys.assert_not_called()
        replacement.click.assert_not_called()
        replacement.clear.assert_called_once()
        replacement.send_keys.assert_called_once_with(CREDS.password)
        driver.submit.click.assert_not_called()
        self.assert_no_value_capture(driver)

    def test_partial_type_failure_is_not_retried_or_submitted(self):
        driver = DiagnosticDriver()
        password = driver.fields["acnt_pwd"]
        password.send_keys.side_effect = StaleElementReferenceException(PRIVATE_DETAIL)
        error = self.capture_failure(BrowserInteractionError, lambda: self.collect(driver))
        self.assertEqual(error.stage, "input.password.type")
        self.assertEqual(error.diagnostic()["webdriver_error"], "StaleElementReferenceException")
        self.assertIs(error.diagnostic()["submission_attempted"], False)
        password.click.assert_called_once()
        password.clear.assert_called_once()
        password.send_keys.assert_called_once_with(CREDS.password)
        self.assert_password_failure_stopped(driver)

    def test_lookup_and_state_read_failures_are_distinguished(self):
        driver = DiagnosticDriver()
        with patch.object(browser, "_find_field", side_effect=NoSuchWindowException(PRIVATE_DETAIL)):
            error = self.capture_failure(BrowserInteractionError, lambda: browser._fill_field(
                driver, "password", CREDS.password))
        self.assertEqual(error.stage, "input.password.locate")
        self.assertEqual(error.diagnostic()["webdriver_error"], "NoSuchWindowException")
        password = driver.fields["acnt_pwd"]
        password.get_attribute.side_effect = NoSuchWindowException(PRIVATE_DETAIL)
        error = self.capture_failure(BrowserInteractionError, lambda: browser._fill_field(
            driver, "password", CREDS.password))
        self.assertEqual(error.stage, "input.password.inspect")
        password.click.assert_not_called()
        password.clear.assert_not_called()
        password.send_keys.assert_not_called()
        self.assert_no_value_capture(driver)

    def test_refind_failure_does_not_use_detached_previous_element(self):
        driver = DiagnosticDriver()
        password = driver.fields["acnt_pwd"]
        with patch.object(browser, "_find_field", side_effect=[
                password, StaleElementReferenceException(PRIVATE_DETAIL)]):
            error = self.capture_failure(BrowserInteractionError, lambda: browser._fill_field(
                driver, "password", CREDS.password))
        self.assertEqual(error.stage, "input.password.refind")
        password.click.assert_called_once()
        password.clear.assert_not_called()
        password.send_keys.assert_not_called()
        self.assert_no_value_capture(driver)

    def test_nonstandard_exception_class_name_is_not_exposed(self):
        driver = DiagnosticDriver()
        exception_type = type("SyntheticPrivateDriverName", (WebDriverException,), {})
        driver.fields["acnt_pwd"].clear.side_effect = exception_type(PRIVATE_DETAIL)
        error = self.capture_failure(BrowserInteractionError, lambda: self.collect(driver))
        report = error.diagnostic()
        self.assertEqual(report["webdriver_error"], "WebDriverException")
        self.assertNotIn(exception_type.__name__, json.dumps(report))
        self.assert_password_failure_stopped(driver)

    def test_input_failure_does_not_pause_client_or_retry_collection(self):
        driver = DiagnosticDriver()
        driver.fields["acnt_pwd"].clear.side_effect = InvalidElementStateException(PRIVATE_DETAIL)
        client = ibk.IBKClient()
        with patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=lambda *args: self.collect(driver)) as collect:
            self.capture_failure(BrowserInteractionError, lambda: client.get_snapshot(
                CREDS.account, CREDS.birthday, CREDS.password))
        self.assertFalse(client.auth_paused)
        collect.assert_called_once()
        self.assert_password_failure_stopped(driver)

    def test_authentication_notice_during_input_preserves_authentication_pause(self):
        driver = DiagnosticDriver()
        driver.fields["acnt_pwd"].click.side_effect = UnexpectedAlertPresentException(
            PRIVATE_DETAIL, alert_text="비밀번호가 일치하지 않습니다.")
        client = ibk.IBKClient()
        with patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=lambda *args: self.collect(driver)) as collect:
            error = self.capture_failure(AuthenticationError, lambda: client.get_snapshot(
                CREDS.account, CREDS.birthday, CREDS.password))
            self.assertTrue(client.auth_paused)
            with self.assertRaises(AuthenticationPaused):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
        self.assertEqual(error.stage, "input.password.focus")
        self.assertEqual(error.alert["kind"], "authentication")
        self.assertIs(error.diagnostic()["submission_attempted"], False)
        collect.assert_called_once()
        self.assert_password_failure_stopped(driver)

    def test_submit_and_first_result_driver_failures_pause_without_retry(self):
        for phase in ("click", "result"):
            driver = DiagnosticDriver()
            if phase == "click":
                driver.submit.click.side_effect = TimeoutException(PRIVATE_DETAIL)
            else:
                driver.execute_script.side_effect = TimeoutException(PRIVATE_DETAIL)
            client = ibk.IBKClient()
            with self.subTest(phase=phase), \
                    patch.object(crawler, "resolve_period", return_value=(START, END)), \
                    patch.object(crawler, "collect_snapshot", side_effect=lambda *args: self.collect(driver)) as collect:
                error = self.capture_failure(QueryUnconfirmed, lambda: client.get_snapshot(
                    CREDS.account, CREDS.birthday, CREDS.password))
                self.assertEqual(error.stage, "submission")
                self.assertEqual(error.diagnostic()["webdriver_error"], "TimeoutException")
                self.assertIs(error.diagnostic()["submission_attempted"], True)
                self.assertTrue(client.auth_paused)
                with self.assertRaises(AuthenticationPaused):
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
                collect.assert_called_once()
                driver.submit.click.assert_called_once()
                for label, value in (("account", CREDS.account), ("password", CREDS.password),
                                     ("birthday", CREDS.birthday)):
                    driver.fields[browser.FIELD_NAMES[label]].send_keys.assert_called_once_with(value)

    def test_constructor_and_setup_failure_have_start_stage_and_safe_payload(self):
        for phase in ("constructor", "setup"):
            driver = DiagnosticDriver()
            with self.subTest(phase=phase), fake_browser_lifecycle(driver) as chrome:
                if phase == "constructor":
                    chrome.side_effect = SessionNotCreatedException(PRIVATE_DETAIL)
                    expected_type = "SessionNotCreatedException"
                else:
                    driver.set_page_load_timeout.side_effect = TimeoutException(PRIVATE_DETAIL)
                    expected_type = "TimeoutException"

                def operation():
                    with browser.open_browser(browser.BrowserOptions(profile_dir=Path("unused-fake-profile"))):
                        self.fail("Failed browser setup must not yield a driver")

                error = self.capture_failure(BrowserInteractionError, operation)
                self.assertEqual(error.stage, "browser_start")
                self.assertEqual(error.diagnostic()["webdriver_error"], expected_type)
                if phase == "setup":
                    driver.quit.assert_called_once()
                else:
                    driver.quit.assert_not_called()

    def test_unhandled_session_failure_is_not_called_a_browser_start_failure(self):
        for error_type in (TimeoutException, ValueError):
            driver = DiagnosticDriver()
            with self.subTest(error_type=error_type.__name__), fake_browser_lifecycle(driver):
                def operation():
                    with browser.open_browser(browser.BrowserOptions(profile_dir=Path("unused-fake-profile"))):
                        raise error_type(PRIVATE_DETAIL)

                error = self.capture_failure(BrowserInteractionError, operation)
                self.assertEqual(error.stage, "browser_session")
                if error_type is TimeoutException:
                    self.assertEqual(error.diagnostic()["webdriver_error"], "TimeoutException")
                driver.quit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
