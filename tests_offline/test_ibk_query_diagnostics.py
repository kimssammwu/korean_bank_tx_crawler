"""Submission failures retain safe causes without retrying a bank query.

HTML and credentials are synthetic. The integration cases run the collector,
parser and client pause logic using a fake browser; no Chrome or bank requests.
"""

from datetime import date
import json
import traceback
import unittest
from unittest.mock import patch

from selenium.common.exceptions import TimeoutException

from simple_bank_korea.ibk import browser, crawler
from simple_bank_korea.ibk.errors import (
    AuthenticationError, AuthenticationPaused, BankNotice, BankUnavailable,
    BrowserInteractionError, IBKError, IncompleteResult, ParseError,
    QueryUnconfirmed, SecurityProgramRequired, _query_failure_cause,
)
from simple_bank_korea.ibk.parser import parse_page
from tests_offline.test_ibk_browser import (
    CREDS, END, ROW_A, START, FakeDriver, fast_collection, html_page,
)


PRIVATE = "synthetic-private-account-and-driver-payload"


class QueryCauseTests(unittest.TestCase):
    def assert_private_values_absent(self, value):
        shown = json.dumps(value, ensure_ascii=False)
        for private in (PRIVATE, CREDS.account, CREDS.birthday, CREDS.password,
                        "<body>", "<input", "https://invalid.example"):
            self.assertNotIn(private, shown)

    def test_existing_exception_without_a_cause_keeps_its_contract(self):
        error = QueryUnconfirmed("Synthetic response missing", stage="submission",
                                 submission_attempted=True)
        self.assertIsInstance(error, IBKError)
        self.assertEqual(error.exit_code, 17)
        self.assertEqual(error.diagnostic(), {
            "status": "query_unconfirmed", "message": "Synthetic response missing",
            "stage": "submission", "submission_attempted": True,
        })

    def test_known_causes_keep_fixed_messages_and_use_class_instead_of_mutable_code(self):
        cases = (
            (ParseError("지원하는 거래내역 결과를 찾을 수 없습니다."), "parse_failed", "unsupported_result"),
            (IncompleteResult("결과의 계좌번호를 확인하지 못했습니다."), "incomplete", "account_missing"),
            (IncompleteResult("결과에 표시된 조회기간이 요청 기간과 일치하지 않습니다."),
             "incomplete", "period_mismatch"),
            (SecurityProgramRequired("IBK 보안프로그램 설치 페이지로 이동했습니다."),
             "security_program_required", "security_installation_redirect"),
            (BankUnavailable("은행 서비스를 현재 이용할 수 없습니다."), "bank_unavailable", "service_unavailable"),
        )
        for error, status, reason in cases:
            with self.subTest(reason=reason):
                expected_message = error.args[0]
                error.code = PRIVATE
                error.stage = "result.parse"
                cause = _query_failure_cause(error)
                self.assertEqual(cause, {"status": status, "reason": reason,
                                         "message": expected_message, "stage": "result.parse"})

    def test_unknown_messages_and_metadata_never_enter_nested_cause_or_traceback(self):
        for error_type, status in ((ParseError, "parse_failed"), (IncompleteResult, "incomplete"),
                                   (BrowserInteractionError, "browser_interaction_failed"),
                                   (BankNotice, "bank_notice"), (IBKError, "ibk_error")):
            with self.subTest(error_type=error_type.__name__):
                original = error_type(PRIVATE, stage=PRIVATE)
                original.code = PRIVATE
                cause = _query_failure_cause(original)
                self.assertEqual(cause["status"], status)
                self.assertEqual(cause["stage"], "unknown")
                error = QueryUnconfirmed("Synthetic response missing", cause=cause)
                rendered = "".join(traceback.format_exception_only(type(error), error))
                self.assert_private_values_absent(error.diagnostic())
                self.assert_private_values_absent(rendered)
                self.assertIn("[cause:", rendered)

    def test_supplied_or_mutated_cause_is_rebuilt_from_fixed_registry(self):
        source = {"status": "parse_failed", "reason": "unsupported_result",
                  "message": PRIVATE, "stage": "result.parse", "html": PRIVATE}
        error = QueryUnconfirmed("Synthetic response missing", cause=source)
        self.assertEqual(error.diagnostic()["cause"]["message"], "지원하는 거래내역 결과를 찾을 수 없습니다.")
        self.assertIn("[cause: unsupported_result; stage: result.parse]", str(error))
        source["reason"] = PRIVATE
        returned = error.diagnostic()["cause"]
        returned["message"] = PRIVATE
        self.assertEqual(error.diagnostic()["cause"]["reason"], "unsupported_result")
        error.cause.update({"reason": PRIVATE, "stage": PRIVATE, "message": PRIVATE, "url": PRIVATE})
        self.assertEqual(error.diagnostic()["cause"]["reason"], "result_parse_failed")
        self.assertEqual(error.diagnostic()["cause"]["stage"], "unknown")
        self.assert_private_values_absent(error.diagnostic())
        self.assert_private_values_absent(str(error))
        for value in (PRIVATE, [], False, {"status": [], "reason": {}, "stage": []},
                      {"status": "parse_failed", "reason": "account_missing", "message": PRIVATE}):
            with self.subTest(value_type=type(value).__name__):
                error.cause = value
                self.assert_private_values_absent(error.diagnostic())
                self.assert_private_values_absent(str(error))

    def test_result_view_copies_only_structural_scalars_and_resanitizes_mutations(self):
        expected = {
            "result_visible": True, "grid_visible": True, "empty_visible": False,
            "notice_visible": False, "canvas_next_present": True, "canvas_next_enabled": False,
            "table_count": 2, "canvas_count": 0, "canvas_table_count": 1, "canvas_row_count": 100_000,
        }
        source = {**expected, "html": PRIVATE, "text": PRIVATE,
                  "url": "https://invalid.example", "account": CREDS.account}
        error = QueryUnconfirmed("Synthetic response missing", result_view=source)
        self.assertEqual(error.diagnostic()["result_view"], expected)
        source["table_count"] = 99
        returned = error.diagnostic()["result_view"]
        returned["result_visible"] = PRIVATE
        returned["html"] = PRIVATE
        self.assertEqual(error.diagnostic()["result_view"], expected)

        error.result_view.update({"result_visible": PRIVATE, "canvas_row_count": 100_001,
                                  "html": PRIVATE, "url": "https://invalid.example"})
        sanitized = {key: value for key, value in expected.items()
                     if key not in {"result_visible", "canvas_row_count"}}
        self.assertEqual(error.diagnostic()["result_view"], sanitized)
        self.assert_private_values_absent(error.diagnostic())
        self.assert_private_values_absent(str(error))

    def test_result_view_rejects_wrong_types_and_out_of_range_counts(self):
        source = {"result_visible": 1, "grid_visible": "true", "empty_visible": [],
                  "notice_visible": None, "canvas_next_present": {}, "canvas_next_enabled": 0,
                  "table_count": True, "canvas_count": -1, "canvas_table_count": 100_001,
                  "canvas_row_count": 1.5, "text": PRIVATE}
        error = QueryUnconfirmed("Synthetic response missing", result_view=source)
        self.assertEqual(error.diagnostic()["result_view"], {})
        for value in (PRIVATE, [], False, 1):
            with self.subTest(value_type=type(value).__name__):
                error.result_view = value
                self.assertEqual(error.diagnostic()["result_view"], {})
                self.assert_private_values_absent(error.diagnostic())
        error.result_view = None
        self.assertNotIn("result_view", error.diagnostic())


class QueryCollectionCauseTests(unittest.TestCase):
    def collect_with_client(self, driver):
        client = crawler.IBKClient(timeout=1)
        with fast_collection(driver), \
                patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=lambda *args: browser.collect(
                    driver, CREDS, START, END, timeout=1)) as collect:
            with self.assertRaises(QueryUnconfirmed) as caught:
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            self.assertTrue(client.auth_paused)
            with self.assertRaises(AuthenticationPaused):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            collect.assert_called_once()
            driver.submit.click.assert_called_once()
        return caught.exception

    def test_real_parser_and_context_failures_remain_distinguishable_after_submission(self):
        cases = (
            ("<body><p>" + PRIVATE + "</p></body>", "parse_failed", "unsupported_result", "result.parse"),
            (html_page([ROW_A], total=1, account=None), "incomplete", "account_missing", "result.context"),
            (html_page([ROW_A], total=1, account="00000000000002"),
             "incomplete", "account_mismatch", "result.context"),
            (html_page([ROW_A], total=1, start=date(2026, 11, 22)),
             "incomplete", "period_mismatch", "result.context"),
            (html_page([ROW_A], total=1).replace("<td>1000</td>", "<td>" + PRIVATE + "</td>", 1),
             "parse_failed", "amount_format_invalid", "result.parse"),
        )
        for html, status, reason, stage in cases:
            with self.subTest(reason=reason):
                error = self.collect_with_client(FakeDriver([html]))
                report = error.diagnostic()
                self.assertEqual(error.stage, "submission")
                self.assertIs(report["submission_attempted"], True)
                self.assertEqual(report["cause"]["status"], status)
                self.assertEqual(report["cause"]["reason"], reason)
                self.assertEqual(report["cause"]["stage"], stage)
                QueryCauseTests().assert_private_values_absent(report)
                self.assertNotIn(html, str(error))

    def test_click_and_result_read_driver_errors_have_different_fixed_stages(self):
        for phase, stage in (("click", "submission.click"), ("read", "result.read")):
            driver = FakeDriver([html_page([ROW_A], total=1)])
            if phase == "click":
                driver.submit.click.side_effect = TimeoutException(PRIVATE)
            else:
                driver.execute_script.side_effect = TimeoutException(PRIVATE)
            with self.subTest(phase=phase):
                error = self.collect_with_client(driver)
                report = error.diagnostic()
                self.assertEqual(report["cause"]["reason"], "browser_interaction_failed")
                self.assertEqual(report["cause"]["stage"], stage)
                self.assertEqual(report["webdriver_error"], "TimeoutException")
                self.assertNotIn("result_view", report)
                QueryCauseTests().assert_private_values_absent(report)

    def test_cause_and_view_come_from_the_same_last_failed_snapshot(self):
        driver = FakeDriver()
        last_view = {"result_visible": True, "table_count": 2, "canvas_count": 0,
                     "notice_visible": False}
        driver.execute_script.side_effect = [
            {"html": "<body>" + PRIVATE + "</body>",
             "view": {"result_visible": False, "table_count": 0}},
            {"html": html_page([ROW_A], total=1, account=None),
             "view": {**last_view, "html": PRIVATE, "account": CREDS.account}},
        ]
        report = self.collect_with_client(driver).diagnostic()
        self.assertEqual(report["cause"]["reason"], "account_missing")
        self.assertEqual(report["cause"]["stage"], "result.context")
        self.assertEqual(report["result_view"], last_view)
        self.assertEqual(driver.execute_script.call_count, 2)
        QueryCauseTests().assert_private_values_absent(report)

    def test_later_read_failure_does_not_reuse_an_earlier_parse_view(self):
        driver = FakeDriver()
        driver.execute_script.side_effect = [
            {"html": "<body>" + PRIVATE + "</body>",
             "view": {"notice_visible": True, "table_count": 3}},
            TimeoutException(PRIVATE),
        ]
        report = self.collect_with_client(driver).diagnostic()
        self.assertEqual(report["cause"]["reason"], "browser_interaction_failed")
        self.assertEqual(report["cause"]["stage"], "result.read")
        self.assertNotIn("result_view", report)
        self.assertEqual(driver.execute_script.call_count, 2)
        QueryCauseTests().assert_private_values_absent(report)

    def test_malformed_snapshot_has_a_safe_read_failure_and_no_view(self):
        driver = FakeDriver()
        driver.execute_script.side_effect = lambda *_: PRIVATE
        report = self.collect_with_client(driver).diagnostic()
        self.assertEqual(report["cause"]["reason"], "browser_interaction_failed")
        self.assertEqual(report["cause"]["stage"], "result.read")
        self.assertNotIn("result_view", report)
        driver.execute_script.assert_called_once()
        QueryCauseTests().assert_private_values_absent(report)

    def test_unchanged_result_timeout_keeps_wait_stage_without_new_submission(self):
        html = html_page([ROW_A], total=1)
        driver = FakeDriver([html])
        previous = browser._signature(parse_page(html))
        with fast_collection(driver), self.assertRaises(IncompleteResult) as caught:
            browser._read_result(driver, CREDS, START, END, 1, previous=previous)
        self.assertEqual(_query_failure_cause(caught.exception), {
            "status": "incomplete", "reason": "result_timeout", "stage": "result.wait",
            "message": "조회 결과 또는 페이지 변경을 확인하지 못했습니다.",
        })
        driver.submit.click.assert_not_called()

    def test_valid_unchanged_page_supersedes_an_earlier_parse_failure_at_timeout(self):
        html = html_page([ROW_A], total=1)
        current_view = {"result_visible": True, "grid_visible": True, "table_count": 2}
        driver = FakeDriver()
        driver.execute_script.side_effect = [
            {"html": "<body>" + PRIVATE + "</body>", "view": {"notice_visible": True}},
            {"html": html, "view": current_view},
        ]
        previous = browser._signature(parse_page(html))
        with fast_collection(driver), self.assertRaises(IncompleteResult) as caught:
            browser._read_result(driver, CREDS, START, END, 1, previous=previous)
        cause = _query_failure_cause(caught.exception)
        self.assertEqual(cause["reason"], "result_timeout")
        self.assertEqual(cause["stage"], "result.wait")
        self.assertEqual(caught.exception._result_view, current_view)
        self.assertEqual(driver.execute_script.call_count, 2)
        driver.submit.click.assert_not_called()

    def test_authentication_error_is_not_wrapped_or_retried(self):
        driver = FakeDriver(["<body><h1>비밀번호 오류</h1></body>"])
        client = crawler.IBKClient(timeout=1)
        with fast_collection(driver), \
                patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=lambda *args: browser.collect(
                    driver, CREDS, START, END, timeout=1)) as collect:
            with self.assertRaises(AuthenticationError) as caught:
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            self.assertEqual(caught.exception.stage, "submission")
            self.assertTrue(client.auth_paused)
            with self.assertRaises(AuthenticationPaused):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            collect.assert_called_once()
            driver.submit.click.assert_called_once()


if __name__ == "__main__":
    unittest.main()
