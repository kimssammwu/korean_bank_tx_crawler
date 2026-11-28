"""Offline tests over hand-written SYNTHETIC markup; no bank access occurs."""

from datetime import date, datetime, timedelta
from pathlib import Path
import re
import unittest

from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    BankUnavailable,
    IncompleteResult,
    ParseError,
    SecurityProgramRequired,
)
from simple_bank_korea.ibk.models import KST
from simple_bank_korea.ibk.parser import parse_page


FIXTURES = Path(__file__).parent / "fixtures" / "ibk"


def fixture(name: str) -> str:
    return (FIXTURES / ("synthetic_" + name + ".html")).read_text(encoding="utf-8")


class ParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = fixture("success")

    def test_synthetic_success_preserves_values_identity_and_korean_time(self) -> None:
        result = parse_page(self.html)
        self.assertEqual(result.account_number, "00000000000001")
        self.assertEqual(result.period_start, date(2026, 11, 21))
        self.assertEqual(result.period_end, date(2026, 11, 28))
        self.assertEqual(result.current_balance, -5000)
        self.assertEqual(result.total_count, 2)
        self.assertFalse(result.has_more)
        self.assertFalse(result.empty_confirmed)
        self.assertEqual([row.amount for row in result.transactions], [-15000, 10000])
        self.assertEqual([row.balance for row in result.transactions], [-5000, 10000])
        self.assertEqual([row.source_index for row in result.transactions], [0, 1])
        self.assertEqual(result.transactions[0].date, datetime(2026, 11, 28, 9, 30, tzinfo=KST))
        self.assertEqual(result.transactions[0].date.utcoffset(), timedelta(hours=9))
        self.assertEqual(result.transactions[0].time_precision, "second")

    def test_error_words_inside_transaction_memo_are_not_page_errors(self) -> None:
        result = parse_page(self.html)
        self.assertIn("비밀번호 오류", result.transactions[0].transaction_by)
        for memo in ("시스템 점검 중입니다", "보안프로그램 설치가 필요합니다", "비밀번호가 일치하지 않습니다"):
            with self.subTest(memo=memo):
                changed = self.html.replace("비밀번호 오류 환불 안내 — 합성 적요", memo)
                self.assertEqual(parse_page(changed).transactions[0].transaction_by, memo)

    def test_reordered_legacy_canvas_preserves_identical_transactions(self) -> None:
        result = parse_page(fixture("legacy_canvas"))
        self.assertEqual(len(result.transactions), 2)
        self.assertEqual(result.total_count, 2)
        first, second = result.transactions
        self.assertEqual(first.date, datetime(2026, 11, 28, 10, 20, 30, tzinfo=KST))
        self.assertEqual(first.amount, -1000)
        self.assertEqual(first.balance, -1000)
        self.assertEqual(first.transaction_by, "합성 중복 행")
        self.assertEqual((first.date, first.amount, first.balance, first.transaction_by), (second.date, second.amount, second.balance, second.transaction_by))
        self.assertNotEqual(first.source_index, second.source_index)

    def test_date_only_and_minute_values_keep_their_precision(self) -> None:
        for value, precision, hour, minute in (
            ("2026.11.28", "day", 0, 0),
            ("20261128", "day", 0, 0),
            ("2026-11-28 09:30", "minute", 9, 30),
            ("20261128093000", "second", 9, 30),
        ):
            with self.subTest(value=value):
                row = parse_page(self.html.replace("2026.11.28 09:30:00", value)).transactions[0]
                self.assertEqual(row.time_precision, precision)
                self.assertEqual((row.date.hour, row.date.minute), (hour, minute))
        row = parse_page(fixture("legacy_canvas").replace("10:20:30", "10:20", 1)).transactions[0]
        self.assertEqual(row.time_precision, "minute")

    def test_invalid_dates_fail_instead_of_skipping_the_transaction(self) -> None:
        for value in ("2026-02-30 09:30:00", "2026-11-28 24:00:00", "not a date", ""):
            with self.subTest(value=value):
                with self.assertRaises(ParseError):
                    parse_page(self.html.replace("2026.11.28 09:30:00", value))

    def test_current_balance_is_not_inferred_from_last_transaction(self) -> None:
        changed = self.html.replace("<tr><th>현재잔액</th><td>-5,000원</td></tr>", "")
        result = parse_page(changed)
        self.assertIsNone(result.current_balance)
        self.assertEqual(result.transactions[0].balance, -5000)

    def test_absent_transaction_balance_remains_unknown(self) -> None:
        changed = self.html.replace("<td>-5,000</td>", "<td></td>", 1)
        result = parse_page(changed)
        self.assertIsNone(result.transactions[0].balance)

    def test_invalid_or_ambiguous_amounts_are_not_silently_coerced(self) -> None:
        for value in ("1,00", "15,000.25", "unknown", "-15,000", "1e9"):
            with self.subTest(value=value):
                with self.assertRaises(ParseError):
                    parse_page(self.html.replace("<td>15,000</td>", "<td>" + value + "</td>", 1))
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<td>15,000</td><td>0</td>", "<td>15,000</td><td>10</td>", 1))
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<td>15,000</td><td>0</td>", "<td>-</td><td></td>", 1))

    def test_parenthesised_negative_balance_is_preserved(self) -> None:
        changed = self.html.replace("<td>-5,000</td>", "<td>(5,000)</td>", 1)
        self.assertEqual(parse_page(changed).transactions[0].balance, -5000)

    def test_combined_amount_requires_an_explicit_direction(self) -> None:
        html = """<!-- SYNTHETIC, NOT A LIVE BANK RESPONSE -->
        <p>총 2건</p><table><tr><th>일자</th><th>입출금구분</th><th>거래금액</th><th>거래후잔액</th><th>적요</th></tr>
        <tr><td>2026-11-28</td><td>출금</td><td>3,000</td><td>-1,000</td><td>합성 출금</td></tr>
        <tr><td>2026-11-27</td><td>입금</td><td>2,000</td><td>2,000</td><td>합성 입금</td></tr></table>"""
        result = parse_page(html)
        self.assertEqual([row.amount for row in result.transactions], [-3000, 2000])
        self.assertEqual([row.time_precision for row in result.transactions], ["day", "day"])
        with self.assertRaises(ParseError):
            parse_page(html.replace("<td>출금</td>", "<td>이체</td>"))

    def test_explicit_empty_result_preserves_account_balance(self) -> None:
        result = parse_page(fixture("empty"))
        self.assertEqual(result.transactions, ())
        self.assertTrue(result.empty_confirmed)
        self.assertEqual(result.total_count, 0)
        self.assertEqual(result.current_balance, 50000)
        self.assertEqual(result.account_number, "00000000000001")
        self.assertFalse(result.has_more)

    def test_supported_empty_wording_and_message_outside_table(self) -> None:
        html = fixture("empty")
        result = parse_page(html.replace("조회된 내역이 없습니다.", "거래내역조회 결과가 없습니다."))
        self.assertTrue(result.empty_confirmed)
        changed = html.replace('<tbody><tr><td colspan="5">조회된 내역이 없습니다.</td></tr></tbody>', "<tbody></tbody>")
        changed = changed.replace("</body>", "<p>조회된 내역이 없습니다.</p></body>")
        self.assertTrue(parse_page(changed).empty_confirmed)

    def test_zero_count_without_confirmation_does_not_clear_data(self) -> None:
        changed = fixture("empty").replace("조회된 내역이 없습니다.", "")
        with self.assertRaises(ParseError):
            parse_page(changed)
        with self.assertRaises(ParseError):
            parse_page("<p>총 0건</p><p>조회된 내역이 없습니다.</p>")

    def test_empty_marker_conflicting_with_rows_or_positive_count_fails(self) -> None:
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("</body>", "<p>조회된 내역이 없습니다.</p></body>"))
        with self.assertRaises(IncompleteResult):
            parse_page(fixture("empty").replace("총 0건", "총 1건"))
        with self.assertRaises(IncompleteResult):
            parse_page(fixture("empty").replace("</body>", '<nav class="pagination"><a rel="next">다음</a></nav></body>'))

    def test_known_failure_pages_are_classified_without_credentials(self) -> None:
        cases = (
            ("<h1>보안프로그램 설치</h1><p>합성 설치 페이지</p>", SecurityProgramRequired),
            ("<div role='alert'>비밀번호가 일치하지 않습니다.</div>", AuthenticationError),
            ("<h1>인증 오류</h1>", AuthenticationError),
            ("<p>시스템 점검 중입니다.</p>", BankUnavailable),
        )
        for html, expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaises(expected):
                    parse_page("<!-- SYNTHETIC -->" + html)

    def test_error_text_in_hidden_or_non_result_content_is_ignored(self) -> None:
        noise = """<div hidden role='alert'>비밀번호가 일치하지 않습니다.</div>
        <div style='display:none'><h1>보안프로그램 설치</h1></div>
        <script>var error = '인증에 실패했습니다';</script>
        <footer><p>시스템 점검 중입니다.</p></footer>
        <nav><p>서비스 이용이 불가능합니다.</p></nav>"""
        self.assertEqual(len(parse_page(self.html.replace("</body>", noise + "</body>")).transactions), 2)

    def test_request_input_values_are_not_result_metadata(self) -> None:
        changed = re.sub(r'<table class="summary">.*?</table>', "", self.html, flags=re.S)
        changed = changed.replace("<form>", '<form><label>계좌번호<input value="12345678901234"></label><input name="period_start" value="2026-11-21">')
        result = parse_page(changed)
        self.assertIsNone(result.account_number)
        self.assertIsNone(result.period_start)
        self.assertIsNone(result.period_end)
        self.assertIsNone(result.current_balance)

    def test_masked_account_does_not_establish_identity(self) -> None:
        result = parse_page(self.html.replace("000-000000-00-001", "000-******-**-001"))
        self.assertIsNone(result.account_number)

    def test_account_digit_length_matches_configuration_contract(self) -> None:
        for length in (10, 18, 19, 20):
            with self.subTest(length=length):
                account = "0" * (length - 1) + "1"
                result = parse_page(self.html.replace("000-000000-00-001", account))
                self.assertEqual(result.account_number, account)
        for length in (9, 21):
            with self.subTest(length=length):
                with self.assertRaises(ParseError):
                    parse_page(self.html.replace("000-000000-00-001", "0" * length))

    def test_conflicting_metadata_and_invalid_period_fail(self) -> None:
        conflict = "<table><tr><th>계좌번호</th><td>11111111111111</td></tr></table>"
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("</body>", conflict + "</body>"))
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<td>2026-11-21</td>", "<td>2026-12-01</td>"))

    def test_missing_total_is_unknown_not_a_completeness_guarantee(self) -> None:
        result = parse_page(self.html.replace("<p>총 2건</p>", ""))
        self.assertIsNone(result.total_count)
        self.assertFalse(result.has_more)
        # A label which might mean the current page's count is not a total.
        for label in ("조회건수", "거래건수"):
            with self.subTest(label=label):
                changed = self.html.replace("<p>총 2건</p>", "<table><tr><th>" + label + "</th><td>2건</td></tr></table>")
                self.assertIsNone(parse_page(changed).total_count)

    def test_overall_total_does_not_force_next_page_on_the_last_page(self) -> None:
        result = parse_page(self.html.replace("총 2건", "총 12건"))
        self.assertFalse(result.has_more)
        self.assertEqual(result.total_count, 12)
        last_page = self.html.replace("총 2건", "총 12건").replace("</body>", '<nav class="pagination"><span>6 / 6</span><a aria-disabled="true">다음</a></nav></body>')
        self.assertFalse(parse_page(last_page).has_more)
        next_page = self.html.replace("총 2건", "총 12건").replace("</body>", '<nav class="pagination"><a href="?page=2">다음</a></nav></body>')
        self.assertTrue(parse_page(next_page).has_more)
        with self.assertRaises(IncompleteResult):
            parse_page(self.html.replace("총 2건", "총 1건"))

    def test_pagination_detects_more_and_respects_disabled_controls(self) -> None:
        cases = (
            ('<nav class="pagination"><a href="?page=2">다음</a></nav>', True),
            ('<nav class="paging"><a aria-disabled="true">다음</a></nav>', False),
            ('<nav class="pager"><button disabled>더보기</button></nav>', False),
            ('<nav class="pagination"><span>1 / 3</span></nav>', True),
            ('<nav class="pagination"><span>3 / 3</span></nav>', False),
            ('<nav><a href="help">다음</a></nav>', False),
            ('<a rel="next" href="?page=2">다음</a>', True),
        )
        for controls, expected in cases:
            with self.subTest(controls=controls):
                result = parse_page(self.html.replace("</body>", controls + "</body>"))
                self.assertEqual(result.has_more, expected)

    def test_unknown_empty_and_placeholder_pages_fail_closed(self) -> None:
        for html in ("", " ", "<html><body>안녕하세요</body></html>", "<input name='account' value='12345678901234'>", "<table><tr><th>일자</th><th>금액</th></tr><tr><td>2026-11-28</td><td>10</td></tr></table>"):
            with self.subTest(html=html):
                with self.assertRaises(ParseError):
                    parse_page(html)

    def test_missing_row_cells_and_unsupported_headers_fail(self) -> None:
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<td>10,000</td><td>10,000</td>", "<td>10,000</td>", 1))
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<th>잔액</th>", "<th>알수없는금액</th>"))
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("<th>잔액</th>", '<th colspan="2">잔액</th>'))

    def test_multiple_visible_transaction_tables_fail_hidden_copy_is_ignored(self) -> None:
        table = re.search(r'<table id="synthetic-transactions">.*?</table>', self.html, flags=re.S).group()
        with self.assertRaises(ParseError):
            parse_page(self.html.replace("</body>", table + "</body>"))
        result = parse_page(self.html.replace("</body>", '<div aria-hidden="true">' + table + "</div></body>"))
        self.assertEqual(len(result.transactions), 2)

    def test_exceptions_do_not_echo_untrusted_financial_content(self) -> None:
        sentinel = "private-synthetic-value-do-not-log"
        with self.assertRaises(ParseError) as caught:
            parse_page(self.html.replace("<td>15,000</td>", "<td>" + sentinel + "</td>", 1))
        self.assertNotIn(sentinel, str(caught.exception))

    def test_oversized_or_excessively_nested_html_is_rejected(self) -> None:
        with self.assertRaises(ParseError):
            parse_page("x" * (4 * 1024 * 1024 + 1))
        with self.assertRaises(ParseError):
            parse_page("<div>" * 150 + "</div>" * 150)


if __name__ == "__main__":
    unittest.main()
