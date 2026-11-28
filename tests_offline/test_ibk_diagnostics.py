"""Offline notice diagnostics: no Chrome, bank requests, or real credentials."""

from contextlib import contextmanager
import json
from pathlib import Path
import traceback
import unittest
from unittest.mock import MagicMock, PropertyMock, patch

from selenium.common.exceptions import (
    NoAlertPresentException,
    UnexpectedAlertPresentException,
    WebDriverException,
)

from simple_bank_korea import ibk
from simple_bank_korea.ibk import browser, crawler
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BankNotice,
    BankUnavailable,
    ConfigurationError,
    QueryUnconfirmed,
    SecurityProgramRequired,
)
from tests_offline.test_ibk_browser import CREDS, END, START, FakeDriver, fast_collection


# Synthetic secrets are included deliberately to detect accidental output.
NOTICE = "합성 은행 안내입니다. 계좌 000-000000-00-001 생년월일 000101 비밀번호 1234"
DRIVER_DETAIL = "synthetic-driver-private-detail"


class DiagnosticSwitch:
    def __init__(self, driver):
        self.driver = driver

    @property
    def alert(self):
        if self.driver.alert_text is None:
            raise NoAlertPresentException()
        self.driver.notice.text = self.driver.alert_text
        return self.driver.notice


class DiagnosticDriver(FakeDriver):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.notice = MagicMock(name="synthetic_alert")
        self.switch_to = DiagnosticSwitch(self)
        self.save_screenshot = MagicMock()
        self.get_screenshot_as_png = MagicMock()


@contextmanager
def fake_open(driver):
    """Return a fake driver and run the actual probe with its virtual clock."""
    context = MagicMock()
    context.__enter__.return_value = driver
    actual_probe = browser.probe_page

    def probe(target, *, seconds, include_alert_text=False):
        return actual_probe(target, seconds=seconds, include_alert_text=include_alert_text,
                            clock=driver.clock.now, sleep=driver.clock.sleep)

    with patch.object(browser, "open_browser", return_value=context), \
            patch.object(browser, "probe_page", side_effect=probe):
        yield


class DiagnosticAssertions(unittest.TestCase):
    def assert_no_input_or_capture(self, driver):
        for field in driver.fields.values():
            field.click.assert_not_called()
            field.clear.assert_not_called()
            field.send_keys.assert_not_called()
            self.assertNotIn((("value",), {}), [(call.args, call.kwargs) for call in field.get_attribute.call_args_list])
        driver.submit.click.assert_not_called()
        driver.notice.accept.assert_not_called()
        driver.notice.dismiss.assert_not_called()
        driver.execute_script.assert_not_called()
        driver.save_screenshot.assert_not_called()
        driver.get_screenshot_as_png.assert_not_called()

    def assert_anonymous(self, value):
        encoded = json.dumps(value, ensure_ascii=False)
        for secret in (NOTICE, "000-000000-00-001", CREDS.account, CREDS.birthday, CREDS.password, DRIVER_DETAIL):
            self.assertNotIn(secret, encoded)


class AlertDiagnosticsTests(DiagnosticAssertions):
    def test_known_notice_kinds_keep_existing_exception_categories(self):
        cases = (
            ("비밀번호가 일치하지 않습니다.", "authentication", AuthenticationError),
            ("보안프로그램을 설치해 주세요.", "security_program", SecurityProgramRequired),
            ("IPinside를 설치해 주세요.", "security_program", SecurityProgramRequired),
            ("지원하지 않는 운영체제입니다. IPinside를 확인하세요.", "unsupported_environment", BankNotice),
            ("지원되지 않는 브라우저입니다.", "unsupported_environment", BankNotice),
            ("현재 시스템 점검 중입니다.", "maintenance", BankNotice),
            (NOTICE, "unknown", BankNotice),
        )
        for text, kind, expected in cases:
            with self.subTest(kind=kind, expected=expected.__name__):
                error = browser._alert_error(text)
                self.assertIsInstance(error, expected)
                self.assertEqual(error.alert["kind"], kind)
                self.assertRegex(error.alert["id"], r"^[0-9a-f]{12}$")
                self.assertNotIn("text", error.alert)
                self.assertNotIn(text, str(error))
                self.assertNotIn(text, repr(error))
        self.assertIsInstance(browser._alert_error(NOTICE), BankUnavailable)

    def test_agent_install_notice_boundaries_and_existing_priority(self):
        cases = (
            ("에이전트가 설치되어 있지 않습니다.", "security_program_required", "security_program"),
            ("AGENT가 설치되지 않았습니다.", "security_program_required", "security_program"),
            ("Agent 설치가 필요합니다.", "security_program_required", "security_program"),
            ("에이전트를 설치해 주세요.", "security_program_required", "security_program"),
            ("User-Agent 정보입니다.", "bank_notice", "unknown"),
            ("User-Agent가 설치되어 있지 않습니다.", "bank_notice", "unknown"),
            ("User Agent 설치가 필요합니다.", "bank_notice", "unknown"),
            ("Agent가 설치되어 있습니다.", "bank_notice", "unknown"),
            ("Agent 설치가 완료되었습니다.", "bank_notice", "unknown"),
            ("에이전트가 정상적으로 삭제되었습니다.", "bank_notice", "unknown"),
            ("Agent 설치/삭제 방법 안내입니다.", "bank_notice", "unknown"),
            ("Agent 설치가 필요하지 않습니다.", "bank_notice", "unknown"),
            ("Agent가 설치되지 않아도 됩니다.", "bank_notice", "unknown"),
            ("지원하지 않는 운영체제입니다. Agent 설치가 필요합니다.", "bank_notice", "unsupported_environment"),
            ("비밀번호가 일치하지 않습니다. Agent 설치가 필요합니다.", "authentication_failed", "authentication"),
        )
        for text, status, kind in cases:
            with self.subTest(text=text):
                error = browser._alert_error(text)
                self.assertEqual((error.code, error.alert["kind"]), (status, kind))

    def test_anonymous_id_is_stable_and_does_not_contain_notice_text(self):
        first = browser._alert_error(NOTICE, stage="probe")
        second = browser._alert_error(NOTICE)
        changed = browser._alert_error(NOTICE + " 추가 안내")
        self.assertEqual(first.alert["id"], second.alert["id"])
        self.assertNotEqual(first.alert["id"], changed.alert["id"])
        self.assertEqual(first.diagnostic()["stage"], "probe")
        self.assert_anonymous(first.diagnostic())

    def test_opt_in_exposes_text_only_in_structured_diagnostic_not_exception_args(self):
        error = browser._alert_error(NOTICE, include_alert_text=True, stage="probe")
        self.assertEqual(error.alert["text"], NOTICE)
        self.assertEqual(error.diagnostic()["alert"]["text"], NOTICE)
        self.assertNotIn(NOTICE, str(error))
        self.assertNotIn(NOTICE, repr(error))
        self.assertNotIn(NOTICE, repr(error.args))

    def test_opt_in_text_has_length_limit_and_no_dangerous_ascii_control_characters(self):
        controls = "".join(chr(n) for n in list(range(0, 9)) + [11, 12] + list(range(14, 32)) + [127])
        text = controls + "합성 안내\n\t" + "가" * 2500
        shown = browser._alert_error(text, include_alert_text=True).alert["text"]
        self.assertLessEqual(len(shown), 2000)
        for character in controls:
            self.assertNotIn(character, shown)
        self.assertIn("합성 안내", shown)

    def test_error_constructor_and_diagnostic_copy_the_alert_mapping(self):
        metadata = {"kind": "unknown", "id": "abcdef012345"}
        error = BankNotice("Safe message", alert=metadata, stage="probe")
        metadata["text"] = NOTICE
        report = error.diagnostic()
        report["alert"]["kind"] = "changed"
        self.assertEqual(error.alert, {"kind": "unknown", "id": "abcdef012345"})
        self.assertNotIn("text", error.diagnostic()["alert"])

    def test_unexpected_exception_text_is_not_exposed_by_traceback(self):
        driver = DiagnosticDriver()
        switch = MagicMock()
        type(switch).alert = PropertyMock(side_effect=UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE))
        driver.switch_to = switch
        try:
            browser._check_alert(driver)
        except BankNotice as error:
            shown = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            self.assertTrue(error.__suppress_context__)
            self.assertNotIn(NOTICE, shown)
            self.assertNotIn(DRIVER_DETAIL, shown)
            self.assert_anonymous(error.diagnostic())
        else:
            self.fail("Expected a classified bank notice")


class UnexpectedAlertFallbackTests(DiagnosticAssertions):
    def test_exception_text_takes_precedence_without_requerying_the_alert(self):
        driver = MagicMock()
        alert_property = PropertyMock(side_effect=AssertionError("must not requery"))
        type(driver.switch_to).alert = alert_property
        error = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE)
        self.assertEqual(browser._unexpected_alert_text(driver, error), NOTICE)
        alert_property.assert_not_called()

    def test_missing_or_empty_exception_text_requeries_alert_once(self):
        for missing in (None, ""):
            driver = MagicMock()
            notice = MagicMock()
            notice.text = NOTICE
            alert_property = PropertyMock(return_value=notice)
            type(driver.switch_to).alert = alert_property
            error = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=missing)
            with self.subTest(missing=missing):
                self.assertEqual(browser._unexpected_alert_text(driver, error), NOTICE)
                alert_property.assert_called_once_with()
                notice.accept.assert_not_called()
                notice.dismiss.assert_not_called()

    def test_fallback_no_alert_or_driver_failure_returns_no_text_safely(self):
        for failure in (NoAlertPresentException(DRIVER_DETAIL), WebDriverException(DRIVER_DETAIL)):
            driver = MagicMock()
            alert_property = PropertyMock(side_effect=failure)
            type(driver.switch_to).alert = alert_property
            with self.subTest(failure=type(failure).__name__):
                self.assertIsNone(browser._unexpected_alert_text(
                    driver, UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=None)))
                alert_property.assert_called_once_with()

    def test_repeated_unexpected_alert_uses_new_text_without_recursive_retry(self):
        driver = MagicMock()
        alert_property = PropertyMock(side_effect=UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE))
        type(driver.switch_to).alert = alert_property
        self.assertEqual(browser._unexpected_alert_text(
            driver, UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=None)), NOTICE)
        alert_property.assert_called_once_with()


class ProbeAndDoctorTests(DiagnosticAssertions):
    def test_reported_missing_agent_notice_is_security_requirement_without_submission(self):
        # Replay the reported wording with a fake driver, never a live bank session.
        text = "Agent가 설치되어 있지 않습니다. 설치페이지로 이동하시겠습니까?"
        driver = DiagnosticDriver()
        driver.alert_text = text
        driver.capabilities["browserVersion"] = "157.0.0.0"
        with fake_open(driver):
            result = ibk.diagnose(headless=True, observe_seconds=1, include_alert_text=True)
        self.assertEqual((result["status"], result["alert"]["kind"], result["stage"]),
                         ("security_program_required", "security_program", "probe"))
        self.assertEqual(result["scope"], "entry_page_only")
        self.assertFalse(result["credentials_submitted"])
        self.assertTrue(result["headless"])
        self.assertEqual(result["browser_version"], "157.0.0.0")
        self.assertEqual(result["alert"]["text"], text)
        self.assertEqual(result["fields"], [])
        self.assert_no_input_or_capture(driver)

    def test_probe_generic_notice_keeps_stage_and_prevents_all_input(self):
        driver = DiagnosticDriver()
        driver.alert_text = NOTICE
        with self.assertRaises(BankNotice) as caught:
            browser.probe_page(driver, seconds=1, clock=driver.clock.now, sleep=driver.clock.sleep)
        self.assertEqual(caught.exception.stage, "probe")
        self.assertEqual(caught.exception.alert["kind"], "unknown")
        self.assert_anonymous(caught.exception.diagnostic())
        self.assert_no_input_or_capture(driver)

    def test_doctor_returns_anonymous_notice_and_observed_headless_setting(self):
        for headless in (False, True):
            driver = DiagnosticDriver()
            driver.alert_text = NOTICE
            with self.subTest(headless=headless), fake_open(driver):
                result = browser.doctor(browser.BrowserOptions(headless=headless), observe_seconds=1)
            self.assertEqual(result["status"], "bank_notice")
            self.assertEqual(result["stage"], "probe")
            self.assertEqual(result["scope"], "entry_page_only")
            self.assertFalse(result["credentials_submitted"])
            self.assertIs(result["headless"], headless)
            self.assertEqual(result["browser_version"], "synthetic-test")
            self.assertEqual(result["alert"]["kind"], "unknown")
            self.assertNotIn("text", result["alert"])
            self.assert_anonymous(result)
            self.assert_no_input_or_capture(driver)

    def test_public_diagnose_and_client_diagnose_forward_explicit_opt_in(self):
        for public in (ibk.diagnose, ibk.IBKClient().diagnose):
            driver = DiagnosticDriver()
            driver.alert_text = NOTICE
            with self.subTest(public=public.__qualname__), fake_open(driver):
                result = public(observe_seconds=1, include_alert_text=True)
            self.assertEqual(result["alert"]["text"], NOTICE)
            self.assertFalse(result["credentials_submitted"])
            self.assert_no_input_or_capture(driver)

    def test_navigation_unexpected_alert_is_classified_without_probe_or_input(self):
        driver = DiagnosticDriver()
        driver.get.side_effect = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE)
        with fake_open(driver):
            result = browser.doctor(browser.BrowserOptions(), observe_seconds=1, include_alert_text=True)
        self.assertEqual(result["stage"], "navigation")
        self.assertEqual(result["status"], "bank_notice")
        self.assertEqual(result["alert"]["text"], NOTICE)
        driver.find_elements.assert_not_called()
        self.assert_no_input_or_capture(driver)

    def test_probe_unexpected_alert_from_body_or_field_lookup_keeps_its_stage(self):
        for interrupted_at in ("body", "field"):
            driver = DiagnosticDriver()
            original_find = driver._find_elements
            def interrupted(by, value):
                if (interrupted_at == "body" and (by, value) == ("tag name", "body")) or (
                    interrupted_at == "field" and by in ("id", "name")):
                    raise UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE)
                return original_find(by, value)
            driver.find_elements.side_effect = interrupted
            with self.subTest(interrupted_at=interrupted_at), fake_open(driver):
                result = browser.doctor(browser.BrowserOptions(), observe_seconds=1, include_alert_text=True)
            self.assertEqual(result["stage"], "probe")
            self.assertEqual(result["alert"]["text"], NOTICE)
            self.assert_no_input_or_capture(driver)

    def test_navigation_missing_exception_text_uses_remaining_dialog(self):
        driver = DiagnosticDriver()
        driver.alert_text = NOTICE
        driver.get.side_effect = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=None)
        with fake_open(driver):
            result = browser.doctor(browser.BrowserOptions(), observe_seconds=1, include_alert_text=True)
        self.assertEqual(result["stage"], "navigation")
        self.assertEqual(result["alert"]["text"], NOTICE)
        self.assert_no_input_or_capture(driver)

    def test_known_security_and_auth_notices_become_structured_diagnosis(self):
        cases = (("nProtect 보안프로그램 설치가 필요합니다.", "security_program_required", "security_program"),
                 ("비밀번호가 일치하지 않습니다.", "authentication_failed", "authentication"))
        for text, status, kind in cases:
            driver = DiagnosticDriver()
            driver.alert_text = text
            with self.subTest(status=status), fake_open(driver):
                result = browser.doctor(browser.BrowserOptions(), observe_seconds=1)
            self.assertEqual((result["status"], result["alert"]["kind"], result["stage"]), (status, kind, "probe"))
            self.assertFalse(result["credentials_submitted"])
            self.assert_no_input_or_capture(driver)

    def test_non_boolean_opt_in_is_rejected_before_browser_creation(self):
        with patch.object(browser, "open_browser") as launch:
            for invalid in ("false", "true", 0, 1, None, [], {}):
                operations = (
                    lambda: browser.doctor(browser.BrowserOptions(), include_alert_text=invalid),
                    lambda: ibk.diagnose(include_alert_text=invalid),
                    lambda: ibk.IBKClient().diagnose(include_alert_text=invalid),
                )
                for index, operation in enumerate(operations):
                    with self.subTest(value_type=type(invalid).__name__, operation=index), self.assertRaises(ConfigurationError):
                        operation()
            launch.assert_not_called()

    def test_doctor_structures_ibk_failure_but_reraises_configuration_error(self):
        with patch.object(browser, "open_browser", side_effect=BankUnavailable("Safe browser failure")):
            result = browser.doctor(browser.BrowserOptions(), observe_seconds=1)
        self.assertEqual((result["status"], result["stage"]), ("bank_unavailable", "browser_start"))
        self.assertFalse(result["credentials_submitted"])
        with patch.object(browser, "open_browser", side_effect=ConfigurationError("Safe configuration error")):
            with self.assertRaises(ConfigurationError):
                browser.doctor(browser.BrowserOptions(), observe_seconds=1)

    def test_normal_probe_still_observes_full_window_without_authentication(self):
        driver = DiagnosticDriver()
        with fake_open(driver):
            result = browser.doctor(browser.BrowserOptions(), observe_seconds=2)
        self.assertEqual(result["status"], "form_visible")
        self.assertEqual(driver.clock.now(), 2)
        self.assertFalse(result["credentials_submitted"])
        self.assert_no_input_or_capture(driver)

    def test_browser_preserves_unhandled_prompts_and_closes_fake_driver(self):
        from selenium import webdriver
        driver = DiagnosticDriver()
        driver.set_page_load_timeout = MagicMock()
        with patch.object(browser, "_private_profile", return_value=Path("unused")), \
                patch.object(webdriver, "Chrome", return_value=driver) as chrome, \
                patch("selenium.webdriver.chrome.service.Service"):
            with browser.open_browser(browser.BrowserOptions(profile_dir=Path("unused"))) as opened:
                self.assertIs(opened, driver)
        options = chrome.call_args.kwargs["options"]
        self.assertEqual(options.to_capabilities()["unhandledPromptBehavior"], "ignore")
        driver.quit.assert_called_once()
        driver.notice.accept.assert_not_called()
        driver.notice.dismiss.assert_not_called()


class CollectionDiagnosticTests(DiagnosticAssertions):
    def test_pre_auth_notice_preserves_context_without_submitting_credentials(self):
        for when in ("navigation", "probe"):
            driver = DiagnosticDriver()
            if when == "navigation":
                driver.get.side_effect = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE)
            else:
                driver.alert_text = NOTICE
            with self.subTest(stage=when), self.assertRaises(BankNotice) as caught:
                browser.collect(driver, CREDS, START, END, timeout=1)
            self.assertEqual(caught.exception.stage, when)
            self.assert_anonymous(caught.exception.diagnostic())
            self.assert_no_input_or_capture(driver)

    def test_submission_notices_preserve_anonymous_details_and_pause_client(self):
        for unexpected in (False, True):
            driver = DiagnosticDriver()
            if unexpected:
                driver.submit.click.side_effect = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=NOTICE)
            else:
                driver.submit.click.side_effect = lambda: setattr(driver, "alert_text", NOTICE)
            client = ibk.IBKClient()
            def collect(options, credentials, start, end):
                return browser.collect(driver, credentials, start, end, timeout=1)
            with self.subTest(unexpected=unexpected), fast_collection(driver), \
                    patch.object(crawler, "resolve_period", return_value=(START, END)), \
                    patch.object(crawler, "collect_snapshot", side_effect=collect) as call:
                with self.assertRaises(QueryUnconfirmed) as caught:
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
                self.assertEqual(caught.exception.stage, "submission")
                self.assertEqual(caught.exception.alert["kind"], "unknown")
                self.assert_anonymous(caught.exception.diagnostic())
                self.assertTrue(client.auth_paused)
                with self.assertRaises(AuthenticationPaused):
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
                call.assert_called_once()
            driver.submit.click.assert_called_once()
            driver.notice.accept.assert_not_called()
            driver.notice.dismiss.assert_not_called()

    def test_submission_authentication_alerts_keep_auth_type_stage_and_pause(self):
        for unexpected in (False, True):
            driver = DiagnosticDriver()
            text = "비밀번호가 일치하지 않습니다."
            if unexpected:
                driver.submit.click.side_effect = UnexpectedAlertPresentException(DRIVER_DETAIL, alert_text=text)
            else:
                driver.submit.click.side_effect = lambda: setattr(driver, "alert_text", text)
            client = ibk.IBKClient()
            def collect(options, credentials, start, end):
                return browser.collect(driver, credentials, start, end, timeout=1)
            with self.subTest(unexpected=unexpected), fast_collection(driver), \
                    patch.object(crawler, "resolve_period", return_value=(START, END)), \
                    patch.object(crawler, "collect_snapshot", side_effect=collect) as call:
                with self.assertRaises(AuthenticationError) as caught:
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
                self.assertEqual(caught.exception.stage, "submission")
                self.assertEqual(caught.exception.alert["kind"], "authentication")
                self.assertTrue(client.auth_paused)
                with self.assertRaises(AuthenticationPaused):
                    client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
                call.assert_called_once()
            driver.submit.click.assert_called_once()


if __name__ == "__main__":
    unittest.main()
