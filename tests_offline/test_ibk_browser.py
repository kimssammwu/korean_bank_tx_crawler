"""Offline browser-adapter tests using synthetic HTML and fake drivers only.

These tests do not launch Selenium, contact IBK, or establish that the live bank
supports this result layout or unattended authentication.
"""

from contextlib import contextmanager
from datetime import date
from html import escape
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from selenium.common.exceptions import NoAlertPresentException

from simple_bank_korea.ibk import browser
from simple_bank_korea.ibk._credentials import Credentials
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    BankUnavailable,
    ConfigurationError,
    IncompleteResult,
    ParseError,
    QueryUnconfirmed,
    SecurityProgramRequired,
)
from simple_bank_korea.ibk.parser import ParsedPage


START = date(2026, 11, 21)
END = date(2026, 11, 28)
CREDS = Credentials(alias="synthetic", account="00000000000001", birthday="000101", password="1234")
FORM_READY = {"scope": "entry_page_only", "status": "form_visible",
              "fields": ["account", "password", "birthday"], "readonly_fields": [],
              "browser_permissions": {"loopback-network": "granted", "local-network": "prompt"}}
ROW_A = ("2026.11.26 09:00:00", 1000, 1000, "합성 입금")
ROW_B = ("2026.11.27 09:00:00", -500, 500, "합성 출금")
ROW_C = ("2026.11.28 09:00:00", 2000, 2500, "합성 입금 2")


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


def element(*, name="", visible=True, enabled=True, readonly=False):
    result = MagicMock()
    result.accessible_name = name
    result.is_displayed.return_value = visible
    result.is_enabled.return_value = enabled
    result.is_selected.return_value = True
    result.get_attribute.side_effect = lambda attribute: "true" if attribute == "readonly" and readonly else None
    return result


class FakeSwitch:
    def __init__(self, driver):
        self.driver = driver

    @property
    def alert(self):
        if self.driver.alert_text is None:
            raise NoAlertPresentException()
        return SimpleNamespace(text=self.driver.alert_text)


class FakeDriver:
    """Only implements the read/input interfaces needed by the adapter."""

    def __init__(self, pages=(), *, clock=None, location=None, body_text=""):
        self.clock = clock or FakeClock()
        self.location = location or (lambda: browser.QUICK_URL)
        self.body_text = body_text
        self.pages = list(pages)
        self.page_index = 0
        self.alert_text = None
        self.switch_to = FakeSwitch(self)
        self.fields = {name: element() for name in browser.FIELD_NAMES.values()}
        self.submit = element(name="조회")
        self.radio = element(name="전체내역")
        self.next = element(name="다음 페이지")
        self.next.click.side_effect = self._advance
        self.capabilities = {"browserVersion": "synthetic-test"}
        self.get = MagicMock(side_effect=self._navigate)
        self.find_elements = MagicMock(side_effect=self._find_elements)
        self.execute_script = MagicMock(side_effect=self._read_html)
        self.execute_async_script = MagicMock(side_effect=lambda *_: {
            "loopback-network": "granted", "local-network": "prompt"})
        self.set_page_load_timeout = MagicMock()
        self.set_script_timeout = MagicMock()
        self.quit = MagicMock()

    @property
    def current_url(self):
        return self.location()

    def _navigate(self, url):
        self.page_index = 0

    def _advance(self):
        self.page_index += 1

    def _read_html(self, script):
        page = self.pages[self.page_index] if self.pages else "<body></body>"
        return page if isinstance(page, dict) else {"html": page, "view": {}}

    def _find_elements(self, by, value):
        if (by, value) == ("tag name", "body"):
            text = self.body_text() if callable(self.body_text) else self.body_text
            return [SimpleNamespace(text=text)]
        if by in {"id", "name"}:
            field = self.fields.get(value)
            return [field] if field is not None else []
        if (by, value) == ("link text", "조회"):
            return [self.submit]
        if (by, value) == ("css selector", "input[type='radio']"):
            return [self.radio]
        if (by, value) == ("css selector", "a,button,input[type='button']"):
            return [self.next] if self.page_index + 1 < len(self.pages) else []
        return []


def html_page(rows=(), *, total=None, account="000-000000-00-001", start=START,
              end=END, more=False, empty=False):
    """A deliberately synthetic supported result format, never a bank capture."""
    metadata = "<table>"
    if account is not None:
        metadata += "<tr><th>계좌번호</th><td>" + escape(account) + "</td></tr>"
    if start is not None:
        metadata += "<tr><th>조회시작일자</th><td>" + start.isoformat() + "</td></tr>"
    if end is not None:
        metadata += "<tr><th>조회종료일자</th><td>" + end.isoformat() + "</td></tr>"
    metadata += "<tr><th>현재잔액</th><td>2500</td></tr></table>"
    count = "" if total is None else f"<p>총 {total}건</p>"
    table = "<table><thead><tr><th>거래일시</th><th>출금액</th><th>입금액</th><th>잔액</th><th>적요</th></tr></thead><tbody>"
    for when, amount, balance, memo in rows:
        table += (f"<tr><td>{escape(when)}</td><td>{max(0, -amount)}</td>"
                  f"<td>{max(0, amount)}</td><td>{balance}</td><td>{escape(memo)}</td></tr>")
    if empty:
        table += '<tr><td colspan="5">조회된 내역이 없습니다.</td></tr>'
    table += "</tbody></table>"
    paging = '<nav class="pagination"><button rel="next">다음 페이지</button></nav>' if more else ""
    return "<body>" + metadata + count + table + paging + "</body>"


@contextmanager
def fast_collection(driver, *, probe=FORM_READY):
    # Native select details and the 15-second entry observation have independent
    # tests. All result parsing, context checks, pagination and input calls stay real.
    with patch.object(browser, "probe_page", return_value=probe), \
            patch.object(browser, "_select_date"), \
            patch.object(browser.time, "monotonic", driver.clock.now), \
            patch.object(browser.time, "sleep", driver.clock.sleep):
        yield


class ProbeTests(unittest.TestCase):
    def assert_no_authentication(self, driver):
        for field in driver.fields.values():
            field.click.assert_not_called()
            field.clear.assert_not_called()
            field.send_keys.assert_not_called()
        driver.submit.click.assert_not_called()
        driver.execute_script.assert_not_called()

    def test_probe_waits_for_late_security_install_redirect_without_input(self):
        clock = FakeClock()
        driver = FakeDriver(clock=clock, location=lambda: (
            browser.QUICK_URL if clock.now() < 1.5 else
            "https://mybank.ibk.co.kr/common/install/install.jsp"
        ))
        result = browser.probe_page(driver, seconds=3, clock=clock.now, sleep=clock.sleep)
        self.assertEqual(result["status"], "security_program_required")
        self.assertGreaterEqual(clock.now(), 1.5)
        self.assertEqual(result["fields"], [])
        self.assert_no_authentication(driver)

    def test_probe_observes_full_window_even_when_form_is_immediately_visible(self):
        driver = FakeDriver()
        result = browser.probe_page(driver, seconds=2, clock=driver.clock.now, sleep=driver.clock.sleep)
        self.assertEqual(result["status"], "form_visible")
        self.assertEqual(result["scope"], "entry_page_only")
        self.assertEqual(driver.clock.now(), 2)
        self.assert_no_authentication(driver)

    def test_probe_reports_readonly_security_field_without_modifying_it(self):
        driver = FakeDriver()
        driver.fields["acnt_pwd"] = element(readonly=True)
        result = browser.probe_page(driver, seconds=0, clock=driver.clock.now, sleep=driver.clock.sleep)
        self.assertEqual(result["readonly_fields"], ["password"])
        self.assert_no_authentication(driver)

    def test_probe_does_not_treat_hidden_or_missing_field_as_ready(self):
        driver = FakeDriver()
        driver.fields["acnt_pwd"].is_displayed.return_value = False
        result = browser.probe_page(driver, seconds=0, clock=driver.clock.now, sleep=driver.clock.sleep)
        self.assertEqual(result["status"], "not_ready")
        self.assertNotIn("password", result["fields"])
        self.assert_no_authentication(driver)

    def test_probe_stops_on_unexpected_redirect(self):
        driver = FakeDriver(location=lambda: "https://mybank.ibk.co.kr.example.invalid/")
        with self.assertRaises(BankUnavailable):
            browser.probe_page(driver, seconds=0, clock=driver.clock.now, sleep=driver.clock.sleep)
        self.assert_no_authentication(driver)

    def test_doctor_uses_entry_probe_and_does_not_authenticate(self):
        driver = FakeDriver()
        context = MagicMock()
        context.__enter__.return_value = driver
        options = browser.BrowserOptions(profile_dir=Path("unused-fake-profile"), headless=True)
        actual_probe = browser.probe_page
        def offline_probe(target, *, seconds, include_alert_text=False):
            return actual_probe(target, seconds=seconds, clock=driver.clock.now, sleep=driver.clock.sleep,
                                include_alert_text=include_alert_text)
        with patch.object(browser, "open_browser", return_value=context), \
                patch.object(browser, "probe_page", side_effect=offline_probe):
            result = browser.doctor(options, observe_seconds=1)
        driver.get.assert_called_once_with(browser.QUICK_URL)
        self.assertEqual(result["browser_version"], "synthetic-test")
        self.assertTrue(result["headless"])
        self.assertEqual(result["scope"], "entry_page_only")
        self.assertEqual(driver.clock.now(), 1)
        self.assert_no_authentication(driver)


class ContextAndAlertTests(unittest.TestCase):
    def test_context_accepts_exact_account_with_formatting_and_exact_period(self):
        page = ParsedPage((), account_number="000-000000-00-001", period_start=START, period_end=END)
        browser.validate_page_context(page, CREDS, START, END)

    def test_context_rejects_absent_masked_or_other_account(self):
        for account in (None, "000-******-00-001", "00000000000002"):
            page = ParsedPage((), account_number=account, period_start=START, period_end=END)
            with self.subTest(account=account), self.assertRaises(IncompleteResult):
                browser.validate_page_context(page, CREDS, START, END)

    def test_context_rejects_absent_or_mismatched_period(self):
        for start, end in ((None, END), (START, None), (date(2026, 11, 22), END), (START, date(2026, 11, 27))):
            page = ParsedPage((), account_number=CREDS.account, period_start=start, period_end=end)
            with self.subTest(start=start, end=end), self.assertRaises(IncompleteResult):
                browser.validate_page_context(page, CREDS, START, END)

    def test_authentication_alert_wording_is_classified_for_pause(self):
        messages = (
            "계좌 비밀번호 오류입니다.",
            "비밀번호가 일치하지 않습니다.",
            "입력하신 비밀번호가 올바르지 않습니다.",
            "입력하신 생년월일이 일치하지 않습니다.",
            "입력하신 계좌정보가 일치하지 않습니다.",
            "본인확인에 실패했습니다.",
            "인증에 실패했습니다.",
        )
        for message in messages:
            driver = FakeDriver()
            driver.alert_text = message
            with self.subTest(message=message), self.assertRaises(AuthenticationError):
                browser._check_alert(driver)

    def test_security_alert_and_generic_notice_are_not_authentication_failures(self):
        driver = FakeDriver()
        driver.alert_text = "보안프로그램 설치를 진행해 주세요."
        with self.assertRaises(SecurityProgramRequired):
            browser._check_alert(driver)
        driver.alert_text = "현재 서비스를 점검하고 있습니다."
        with self.assertRaises(BankUnavailable):
            browser._check_alert(driver)


class CollectionTests(unittest.TestCase):
    def collect(self, driver, *, probe=FORM_READY, max_pages=100):
        with fast_collection(driver, probe=probe):
            return browser.collect(driver, CREDS, START, END, timeout=1.1, max_pages=max_pages)

    def test_default_options_use_temporary_profile_and_bounded_pagination(self):
        options = browser.BrowserOptions()
        self.assertIsNone(options.profile_dir)
        self.assertEqual(options.max_pages, 100)

    def test_max_pages_one_accepts_a_complete_first_page(self):
        driver = FakeDriver([html_page([ROW_A], total=1)])
        result = self.collect(driver, max_pages=1)
        self.assertTrue(result.complete)
        self.assertEqual(len(result.transactions), 1)
        driver.next.click.assert_not_called()

    def test_max_pages_counts_first_page_and_stops_before_an_extra_request(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_B], total=2),
        ])
        with self.assertRaises(IncompleteResult):
            self.collect(driver, max_pages=1)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_not_called()

    def test_max_pages_two_accepts_a_complete_second_page(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_B], total=2),
        ])
        result = self.collect(driver, max_pages=2)
        self.assertTrue(result.complete)
        self.assertEqual(len(result.transactions), 2)
        driver.next.click.assert_called_once()

    def test_invalid_max_pages_fails_before_navigation_or_input(self):
        for limit in (0, -1, True, 1.5, "2", None):
            driver = FakeDriver([html_page([ROW_A], total=1)])
            with self.subTest(limit=limit), self.assertRaises(ConfigurationError):
                self.collect(driver, max_pages=limit)
            driver.get.assert_not_called()
            driver.submit.click.assert_not_called()
            for field in driver.fields.values():
                field.send_keys.assert_not_called()

    def test_collect_snapshot_enforces_the_options_page_limit(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_B], total=2),
        ])
        context = MagicMock()
        context.__enter__.return_value = driver
        options = browser.BrowserOptions(timeout=1.1, max_pages=1)
        with patch.object(browser, "open_browser", return_value=context), fast_collection(driver):
            with self.assertRaises(IncompleteResult):
                browser.collect_snapshot(options, CREDS, START, END)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_not_called()

    def test_complete_single_page_preserves_identical_real_rows(self):
        driver = FakeDriver([html_page([ROW_A, ROW_A], total=2)])
        result = self.collect(driver)
        self.assertTrue(result.complete)
        self.assertEqual(result.expected_count, 2)
        self.assertEqual(len(result.transactions), 2)
        self.assertEqual([row.source_index for row in result.transactions], [0, 1])
        self.assertEqual([row.amount for row in result.transactions], [1000, 1000])
        self.assertEqual(result.current_balance, 2500)
        driver.submit.click.assert_called_once()
        for label, value in (("account", CREDS.account), ("password", CREDS.password), ("birthday", CREDS.birthday)):
            driver.fields[browser.FIELD_NAMES[label]].send_keys.assert_called_once_with(value)

    def test_total_count_missing_cannot_be_promoted_to_complete(self):
        driver = FakeDriver([html_page([ROW_A], total=None)])
        with self.assertRaises(IncompleteResult):
            self.collect(driver)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_not_called()

    def test_truncated_result_without_another_page_fails(self):
        driver = FakeDriver([html_page([ROW_A], total=2)])
        with self.assertRaises(IncompleteResult):
            self.collect(driver)
        driver.submit.click.assert_called_once()

    def test_exact_count_with_active_next_page_is_contradictory(self):
        driver = FakeDriver([html_page([ROW_A], total=1, more=True)])
        with self.assertRaises(IncompleteResult):
            self.collect(driver)
        driver.next.click.assert_not_called()

    def test_real_parser_and_collector_finish_after_verified_second_page(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_B], total=2, more=False),
        ])
        result = self.collect(driver)
        self.assertEqual([row.amount for row in result.transactions], [1000, -500])
        self.assertEqual(result.expected_count, 2)
        self.assertTrue(result.complete)
        driver.next.click.assert_called_once()
        driver.submit.click.assert_called_once()

    def test_duplicate_rows_across_distinct_pages_are_not_deduplicated(self):
        driver = FakeDriver([
            html_page([ROW_A, ROW_B], total=4, more=True),
            html_page([ROW_A, ROW_C], total=4),
        ])
        result = self.collect(driver)
        self.assertEqual(len(result.transactions), 4)
        self.assertEqual([row.source_index for row in result.transactions], [0, 1, 2, 3])
        self.assertEqual(sum(row.amount == 1000 for row in result.transactions), 2)

    def test_changed_total_during_pagination_aborts_snapshot(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_B], total=3, more=True),
        ])
        with self.assertRaises(IncompleteResult):
            self.collect(driver)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_called_once()

    def test_identical_page_content_does_not_falsely_prove_page_advance(self):
        driver = FakeDriver([
            html_page([ROW_A], total=2, more=True),
            html_page([ROW_A], total=2),
        ])
        with self.assertRaises(IncompleteResult):
            self.collect(driver)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_called_once()

    def test_later_page_must_match_account_and_period_too(self):
        for kwargs in ({"account": "00000000000002"}, {"start": date(2026, 11, 22)}):
            driver = FakeDriver([
                html_page([ROW_A], total=2, more=True),
                html_page([ROW_B], total=2, **kwargs),
            ])
            with self.subTest(kwargs=kwargs), self.assertRaises(IncompleteResult):
                self.collect(driver)
            driver.submit.click.assert_called_once()

    def test_empty_confirmation_with_context_can_be_saved_without_total_label(self):
        driver = FakeDriver([html_page(total=None, empty=True)])
        result = self.collect(driver)
        self.assertTrue(result.complete)
        self.assertTrue(result.empty_confirmed)
        self.assertEqual(result.expected_count, 0)
        self.assertEqual(result.transactions, ())

    def test_unknown_blank_result_is_not_an_empty_success(self):
        driver = FakeDriver(["<body><p>일시적으로 응답이 없습니다.</p></body>"])
        with self.assertRaises(QueryUnconfirmed):
            self.collect(driver)
        driver.submit.click.assert_called_once()

    def test_security_or_readonly_probe_prevents_all_input_and_submission(self):
        cases = (
            ({**FORM_READY, "status": "security_program_required"}, SecurityProgramRequired),
            ({**FORM_READY, "readonly_fields": ["password"]}, ConfigurationError),
        )
        for probe, error in cases:
            driver = FakeDriver()
            with self.subTest(probe=probe), self.assertRaises(error):
                self.collect(driver, probe=probe)
            driver.submit.click.assert_not_called()
            for field in driver.fields.values():
                field.send_keys.assert_not_called()

    def test_auth_error_after_submission_is_not_retried(self):
        driver = FakeDriver()

        def reject_credentials():
            driver.alert_text = "비밀번호가 일치하지 않습니다."

        driver.submit.click.side_effect = reject_credentials
        with self.assertRaises(AuthenticationError):
            self.collect(driver)
        driver.submit.click.assert_called_once()
        driver.fields["acnt_pwd"].send_keys.assert_called_once_with(CREDS.password)


if __name__ == "__main__":
    unittest.main()
