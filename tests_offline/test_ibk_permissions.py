"""Offline permission/profile tests: fake Chrome, synthetic states, no bank access.

These tests do not establish Chrome's actual permission-name support or that a
permission is saved by a real browser. Profile reuse checks the library's path
and cleanup behavior; permission transitions simulate a user's manual action.
"""

from contextlib import contextmanager, redirect_stderr
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from selenium.common.exceptions import (
    JavascriptException,
    TimeoutException,
    UnexpectedAlertPresentException,
    WebDriverException,
)

from simple_bank_korea import ibk
from simple_bank_korea.ibk import browser, crawler, profile
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BrowserPermissionRequired,
    ConfigurationError,
)
from tests_offline.test_ibk_browser import (
    CREDS, END, FORM_READY, ROW_A, START, fast_collection, html_page,
)
from tests_offline.test_ibk_diagnostics import DiagnosticDriver, fake_open


UNKNOWN = {"loopback-network": "unknown", "local-network": "unknown"}


class PermissionDriver(DiagnosticDriver):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.execute_cdp_cmd = MagicMock()


@contextmanager
def fake_chrome(*drivers):
    """Run real profile/open-browser cleanup, with no Chrome process or network."""
    actual_probe = browser.probe_page

    def probe(driver, *, seconds, include_alert_text=False):
        return actual_probe(driver, seconds=seconds, include_alert_text=include_alert_text,
                            clock=driver.clock.now, sleep=driver.clock.sleep)

    with patch("selenium.webdriver.Chrome", side_effect=drivers) as chrome, \
            patch("selenium.webdriver.chrome.service.Service"), \
            patch.object(browser, "probe_page", side_effect=probe), \
            patch.object(profile, "probe_page", side_effect=probe):
        yield chrome


class PermissionAssertions(unittest.TestCase):
    def assert_no_account_or_permission_changes(self, driver):
        for field in driver.fields.values():
            field.click.assert_not_called()
            field.clear.assert_not_called()
            field.send_keys.assert_not_called()
        driver.submit.click.assert_not_called()
        driver.radio.click.assert_not_called()
        driver.notice.accept.assert_not_called()
        driver.notice.dismiss.assert_not_called()
        driver.execute_cdp_cmd.assert_not_called()
        driver.execute_script.assert_not_called()
        driver.save_screenshot.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()


class BrowserPermissionTests(PermissionAssertions):
    def test_permission_reader_normalizes_states_and_queries_no_legacy_name(self):
        cases = [
            ({"loopback-network": state, "local-network": "granted"},
             {"loopback-network": state, "local-network": "granted"})
            for state in ("granted", "prompt", "denied", "unsupported", "unknown")
        ]
        cases.extend((
            (None, UNKNOWN),
            ([], UNKNOWN),
            ("granted", UNKNOWN),
            ({}, UNKNOWN),
            ({"loopback-network": True, "local-network": ["granted"]}, UNKNOWN),
            ({"loopback-network": "GRANTED", "local-network": "unexpected"}, UNKNOWN),
            ({"local-network-access": "granted"}, UNKNOWN),
            ({"loopback-network": "granted"}, {"loopback-network": "granted", "local-network": "unknown"}),
        ))
        for raw, expected in cases:
            with self.subTest(raw=raw):
                driver = PermissionDriver()
                driver.execute_async_script = MagicMock(return_value=raw)
                self.assertEqual(browser._browser_permissions(driver), expected)
                driver.execute_async_script.assert_called_once()
                script = driver.execute_async_script.call_args.args[0]
                self.assertNotIn("local-network-access", script)
                self.assert_no_account_or_permission_changes(driver)

    def test_javascript_and_driver_failures_are_unknown_without_exposing_details(self):
        for failure in (JavascriptException, TimeoutException, WebDriverException):
            with self.subTest(failure=failure.__name__):
                driver = PermissionDriver()
                driver.execute_async_script.side_effect = failure("synthetic-private-driver-detail")
                self.assertEqual(browser._browser_permissions(driver), UNKNOWN)
                self.assert_no_account_or_permission_changes(driver)

    def test_unexpected_alert_is_not_swallowed_and_reaches_existing_notice_diagnosis(self):
        driver = PermissionDriver()
        notice = "합성 권한 조회 중 은행 안내"
        failure = UnexpectedAlertPresentException("synthetic-driver-detail", alert_text=notice)
        driver.execute_async_script.side_effect = failure
        with self.assertRaises(UnexpectedAlertPresentException) as caught:
            browser._browser_permissions(driver)
        self.assertIs(caught.exception, failure)
        with fake_open(driver):
            result = ibk.diagnose(observe_seconds=1, include_alert_text=True)
        self.assertEqual((result["status"], result["stage"]), ("bank_notice", "probe"))
        self.assertEqual(result["alert"]["text"], notice)
        self.assertFalse(result["credentials_submitted"])
        self.assert_no_account_or_permission_changes(driver)

    def test_probe_rechecks_permission_transitions_for_the_full_observation_window(self):
        for initial, final in (("prompt", "granted"), ("granted", "denied")):
            with self.subTest(initial=initial, final=final):
                driver = PermissionDriver()
                driver.execute_async_script.side_effect = lambda *_: {
                    "loopback-network": initial if driver.clock.now() < 1 else final,
                    "local-network": "prompt",
                }
                result = browser.probe_page(driver, seconds=2, clock=driver.clock.now,
                                            sleep=driver.clock.sleep)
                self.assertEqual(driver.clock.now(), 2)
                self.assertGreater(driver.execute_async_script.call_count, 1)
                self.assertEqual(result["browser_permissions"]["loopback-network"], final)
                self.assertEqual(result["status"], "form_visible")
                self.assert_no_account_or_permission_changes(driver)

    def test_form_visible_with_prompt_is_reported_without_claiming_permission_granted(self):
        for directory, mode in ((None, "temporary"), (Path("synthetic-profile"), "persistent")):
            with self.subTest(mode=mode):
                driver = PermissionDriver()
                states = {"loopback-network": "prompt", "local-network": "prompt"}
                driver.execute_async_script = MagicMock(return_value=states)
                with fake_open(driver):
                    result = ibk.diagnose(headless=False, profile_dir=directory, observe_seconds=1)
                self.assertEqual(result["status"], "form_visible")
                self.assertEqual(result["readonly_fields"], [])
                self.assertEqual(result["browser_permissions"], states)
                self.assertEqual(result["profile_mode"], mode)
                self.assertFalse(result["headless"])
                self.assertFalse(result["credentials_submitted"])
                self.assertEqual(driver.clock.now(), 1)
                self.assert_no_account_or_permission_changes(driver)

    def test_granted_permission_does_not_replace_missing_form_fields(self):
        driver = PermissionDriver()
        del driver.fields["acnt_pwd"]
        result = browser.probe_page(driver, seconds=0, clock=driver.clock.now,
                                    sleep=driver.clock.sleep)
        self.assertEqual(result["browser_permissions"]["loopback-network"], "granted")
        self.assertEqual(result["status"], "not_ready")
        self.assert_no_account_or_permission_changes(driver)

    def test_collect_rejects_every_ungranted_or_unknown_loopback_state_before_any_input(self):
        cases = [({"loopback-network": state, "local-network": "granted"}, state)
                 for state in ("prompt", "denied", "unsupported", "unknown")]
        cases.extend(((None, "unknown"), ({}, "unknown"),
                      ({"loopback-network": True, "local-network": "granted"}, "unknown")))
        for states, expected in cases:
            with self.subTest(states=states):
                driver = PermissionDriver()
                probe = {**FORM_READY, "browser_permissions": states}
                with fast_collection(driver, probe=probe), \
                        patch.object(browser, "_select_date") as dates, \
                        patch.object(browser, "_choose_all_transactions") as selection, \
                        self.assertRaises(BrowserPermissionRequired) as caught:
                    browser.collect(driver, CREDS, START, END)
                error = caught.exception
                self.assertEqual((error.code, error.exit_code, error.stage),
                                 ("browser_permission_required", 19, "probe"))
                self.assertEqual(error.browser_permissions["loopback-network"], expected)
                self.assertEqual(error.diagnostic()["browser_permissions"], error.browser_permissions)
                dates.assert_not_called()
                selection.assert_not_called()
                self.assert_no_account_or_permission_changes(driver)

    def test_loopback_granted_allows_collection_when_local_network_is_prompt_or_denied(self):
        for local in ("prompt", "denied"):
            with self.subTest(local=local):
                driver = PermissionDriver([html_page([ROW_A], total=1)])
                probe = {**FORM_READY, "browser_permissions": {
                    "loopback-network": "granted", "local-network": local}}
                with fast_collection(driver, probe=probe):
                    snapshot = browser.collect(driver, CREDS, START, END)
                self.assertTrue(snapshot.complete)
                self.assertEqual(len(snapshot.transactions), 1)
                driver.submit.click.assert_called_once()
                driver.fields["acnt_pwd"].send_keys.assert_called_once_with(CREDS.password)
                driver.execute_cdp_cmd.assert_not_called()


class ProfilePreparationTests(PermissionAssertions):
    def test_invalid_setup_or_missing_terminal_is_rejected_before_browser_creation(self):
        callback = MagicMock()
        operations = (
            ("temporary", lambda: ibk.prepare_profile(None, wait_for_user=callback)),
            ("empty", lambda: ibk.prepare_profile("", wait_for_user=callback)),
            ("blank", lambda: ibk.prepare_profile("   ", wait_for_user=callback)),
            ("headless", lambda: ibk.IBKClient(headless=True, profile_dir="synthetic-profile").prepare_profile(wait_for_user=callback)),
            ("invalid_callback", lambda: ibk.prepare_profile("synthetic-profile", wait_for_user=True)),
            ("no_tty", lambda: ibk.prepare_profile("synthetic-profile")),
        )
        with patch.object(profile, "open_browser") as launch, patch.object(profile.sys, "stdin") as stdin:
            stdin.isatty.return_value = False
            for name, operation in operations:
                with self.subTest(case=name), self.assertRaises(ConfigurationError):
                    operation()
            launch.assert_not_called()
            callback.assert_not_called()

    def test_initial_bank_notice_still_waits_for_callback_then_reenters_once(self):
        notices = ("합성 은행 안내", "Agent가 설치되어 있지 않습니다.", "비밀번호가 일치하지 않습니다.")
        for notice in notices:
            with self.subTest(notice=notice), TemporaryDirectory() as directory:
                driver = PermissionDriver()
                driver.alert_text = notice

                def navigate(url):
                    if driver.get.call_count == 1:
                        raise UnexpectedAlertPresentException("synthetic-detail", alert_text=notice)
                    driver._navigate(url)

                def manual_step():
                    self.assertEqual(driver.get.call_count, 1)
                    driver.quit.assert_not_called()
                    self.assert_no_account_or_permission_changes(driver)
                    # Simulate the user handling the notice, not an automatic action.
                    driver.alert_text = None

                driver.get.side_effect = navigate
                callback = MagicMock(side_effect=manual_step)
                with fake_chrome(driver), patch.object(profile.sys, "stdin") as stdin:
                    stdin.isatty.return_value = False
                    result = ibk.prepare_profile(directory, wait_for_user=callback, observe_seconds=1)
                callback.assert_called_once_with()
                self.assertEqual(driver.get.call_count, 2)
                self.assertEqual([call.args for call in driver.get.call_args_list], [(browser.QUICK_URL,)] * 2)
                self.assertTrue(result["manual_step_completed"])
                self.assertEqual((result["status"], result["profile_mode"]), ("form_visible", "persistent"))
                self.assertFalse(result["credentials_submitted"])
                driver.quit.assert_called_once()
                self.assert_no_account_or_permission_changes(driver)

    def test_manual_completion_does_not_claim_permission_was_granted(self):
        with TemporaryDirectory() as directory:
            driver = PermissionDriver()
            driver.execute_async_script = MagicMock(return_value={
                "loopback-network": "prompt", "local-network": "prompt"})
            with fake_chrome(driver):
                result = ibk.prepare_profile(directory, wait_for_user=lambda: None, observe_seconds=1)
            self.assertTrue(result["manual_step_completed"])
            self.assertEqual(result["browser_permissions"]["loopback-network"], "prompt")
            self.assertFalse(result["credentials_submitted"])
            self.assert_no_account_or_permission_changes(driver)

    def test_callback_cancellation_or_failure_closes_browser_and_preserves_profile(self):
        cases = ((KeyboardInterrupt, KeyboardInterrupt), (EOFError, ConfigurationError),
                 (RuntimeError, ConfigurationError))
        for failure, expected in cases:
            with self.subTest(failure=failure.__name__), TemporaryDirectory() as directory:
                marker = Path(directory) / "synthetic-marker.txt"
                marker.write_text("synthetic marker", encoding="utf-8")
                driver = PermissionDriver()
                callback = MagicMock(side_effect=failure("synthetic-private-callback-detail"))
                with fake_chrome(driver), self.assertRaises(expected) as caught:
                    ibk.prepare_profile(directory, wait_for_user=callback, observe_seconds=1)
                if expected is ConfigurationError:
                    self.assertNotIn("synthetic-private-callback-detail", str(caught.exception))
                self.assertEqual(driver.get.call_count, 1)
                driver.quit.assert_called_once()
                self.assertEqual(marker.read_text(encoding="utf-8"), "synthetic marker")
                self.assert_no_account_or_permission_changes(driver)

    def test_default_terminal_wait_keeps_browser_open_until_user_returns(self):
        with TemporaryDirectory() as directory:
            driver = PermissionDriver()

            def user_returns():
                self.assertEqual(driver.get.call_count, 1)
                driver.quit.assert_not_called()
                self.assert_no_account_or_permission_changes(driver)
                return ""

            with fake_chrome(driver), patch.object(profile.sys, "stdin") as stdin, \
                    patch("builtins.input", side_effect=user_returns) as input_call, \
                    redirect_stderr(io.StringIO()):
                stdin.isatty.return_value = True
                result = ibk.prepare_profile(directory, observe_seconds=1)
            input_call.assert_called_once_with()
            self.assertTrue(result["manual_step_completed"])
            driver.quit.assert_called_once()
            self.assert_no_account_or_permission_changes(driver)

    def test_prepared_profile_is_reused_without_clearing_client_authentication_pause(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            marker = path / "synthetic-marker.txt"
            marker.write_text("synthetic marker", encoding="utf-8")
            client = ibk.IBKClient(profile_dir=path)
            with patch.object(crawler, "collect_snapshot", side_effect=AuthenticationError("Synthetic auth failure")):
                with self.assertRaises(AuthenticationError):
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password, days=1)
            self.assertTrue(client.auth_paused)
            first, second = PermissionDriver(), PermissionDriver()
            with fake_chrome(first, second) as chrome, \
                    patch.object(browser.tempfile, "TemporaryDirectory") as temporary_profile:
                client.prepare_profile(wait_for_user=lambda: None, observe_seconds=1)
                self.assertTrue(client.auth_paused)
                result = ibk.diagnose(headless=True, profile_dir=path, observe_seconds=1)
                with self.assertRaises(AuthenticationPaused):
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password, days=1)
                self.assertEqual(chrome.call_count, 2)
                temporary_profile.assert_not_called()
            self.assertEqual(result["profile_mode"], "persistent")
            self.assertEqual(marker.read_text(encoding="utf-8"), "synthetic marker")
            options = [call.kwargs["options"] for call in chrome.call_args_list]
            for item in options:
                self.assertIn("--user-data-dir=" + str(path.absolute()), item.arguments)
            self.assertNotIn("--headless=new", options[0].arguments)
            self.assertIn("--headless=new", options[1].arguments)
            for driver in (first, second):
                driver.quit.assert_called_once()
                driver.set_script_timeout.assert_called_once_with(5)
                self.assert_no_account_or_permission_changes(driver)


if __name__ == "__main__":
    unittest.main()
