"""Synthetic HTML following IBK's public RealGrid accessibility renderer.

No account response or transaction data is copied from the bank. The fixture
uses public DOM structure, fabricated metadata and deliberately repeatable rows.
"""

from html import escape
import re
import unittest

from simple_bank_korea.ibk.errors import IncompleteResult, ParseError
from simple_bank_korea.ibk.parser import RealGridPage, parse_page
from tests_offline.test_ibk_browser import CREDS, END, ROW_A, START, html_page


HEADERS = ("순번", "거래일시", "출금금액", "입금금액", "잔액", "거래내용",
           "상대계좌번호", "상대은행", "CMS코드", "거래구분", "미결제(수표/어음)")


def realgrid_html(indices=range(10), *, previous_enabled=None, next_enabled=None,
                  empty=False, summary=True, total=None, account=CREDS.account,
                  start=START, end=END, balance=2500, rows=None):
    """Build one accessibility window; index and pager state are independently selectable."""
    indices = tuple(indices)
    rows = tuple(rows) if rows is not None else (ROW_A,) * len(indices)
    if len(rows) != len(indices):
        raise ValueError("Synthetic rows must match indices")
    if previous_enabled is None:
        previous_enabled = bool(indices and indices[0] > 0)
    if next_enabled is None:
        next_enabled = len(indices) == 10
    metadata = '<div id="invi_area4"><table><tbody>'
    if account is not None:
        metadata += '<tr><th>계좌번호</th><td colspan="3"><span id="spn_cus_acn_4">' + escape(account) + '</span></td></tr>'
    metadata += ('<tr><th>현재잔액</th><td><span id="spn_ldgr_bal_4">' + str(balance)
                 + '</span></td><th>출금가능금액</th><td></td></tr>')
    metadata += ('<tr><th>조회시작일자</th><td><span id="spn_inq_stdd_4">' + start.isoformat()
                 + '</span></td><th>조회종료일자</th><td><span id="spn_inq_endd_4">' + end.isoformat()
                 + '</span></td></tr></tbody></table></div>')
    if total is not None:
        metadata += f'<p>총 {total}건</p>'
    table = '<table><caption>리얼그리드 테이블</caption><thead><tr>'
    table += ''.join('<th scope="col">' + escape(value) + '</th>' for value in HEADERS)
    table += '</tr></thead><tbody>'
    for index, (when, amount, remaining, memo) in zip(indices, rows):
        table += f'<tr id="{index}"><td id="indicator">{index + 1} 행</td>'
        values = (when, max(0, -amount), max(0, amount), remaining, memo, '', '', '', '', '')
        table += ''.join(f'<td id="col_{column}"><span>{escape(str(value))}</span></td>'
                         for column, value in enumerate(values))
        table += '</tr>'
    if empty:
        table += f'<tr><td colspan="{len(HEADERS)}">데이터가 존재하지 않습니다.</td></tr>'
    if summary and indices:
        withdrawal = sum(max(0, -row[1]) for row in rows)
        deposit = sum(max(0, row[1]) for row in rows)
        table += ('<tr><td>합계 행</td><td>소계금액</td><td>' + str(withdrawal)
                  + '</td><td>' + str(deposit) + '</td>' + '<td></td>' * 7 + '</tr>')
    table += '</tbody><tfoot><tr><td>'
    for name, enabled in (("prev page", previous_enabled), ("next page", next_enabled)):
        disabled = '' if enabled else ' disabled=""'
        table += f'<button title="{name}" tabindex="-1"{disabled}></button>'
    table += '</td></tr></tfoot></table>'
    return '<body><form><div id="result_area">' + metadata + '<div id="grid_area"><canvas>' + table + '</canvas></div></div></form></body>'


class RealGridParserTests(unittest.TestCase):
    def test_public_ten_rows_plus_body_summary_is_ten_transactions(self):
        page = parse_page(realgrid_html())
        self.assertEqual(len(page.transactions), 10)
        self.assertEqual(page.realgrid, RealGridPage(tuple(range(10)), False, True, False))
        self.assertFalse(page.has_more)
        self.assertIsNone(page.total_count)
        self.assertEqual(page.account_number, CREDS.account)
        self.assertEqual((page.period_start, page.period_end), (START, END))
        self.assertEqual(page.current_balance, 2500)

    def test_short_last_window_preserves_identical_transactions(self):
        page = parse_page(realgrid_html(range(10, 13)))
        self.assertEqual(page.realgrid, RealGridPage((10, 11, 12), True, False, False))
        self.assertEqual(len(page.transactions), 3)
        self.assertEqual(len({(row.date, row.amount, row.balance, row.transaction_by)
                              for row in page.transactions}), 1)

    def test_exact_multiple_terminal_empty_is_not_whole_result_empty(self):
        page = parse_page(realgrid_html((), previous_enabled=True, next_enabled=False,
                                      empty=True, total=20))
        self.assertEqual(page.realgrid, RealGridPage((), True, False, True))
        self.assertEqual(page.transactions, ())
        self.assertFalse(page.empty_confirmed)
        self.assertEqual(page.total_count, 20)

    def test_first_empty_window_is_explicit_but_has_no_inferred_total(self):
        page = parse_page(realgrid_html((), empty=True))
        self.assertEqual(page.realgrid, RealGridPage((), False, False, True))
        self.assertTrue(page.empty_confirmed)
        self.assertIsNone(page.total_count)
        with self.assertRaises(IncompleteResult):
            parse_page(realgrid_html((), empty=True, total=1))

    def test_normal_html_and_proposed_canvas_without_bank_context_keep_old_contract(self):
        html = html_page([ROW_A], total=1)
        for source in (html, html.replace('<body>', '<body><canvas>').replace('</body>', '</canvas></body>')):
            with self.subTest(source=source[:30]):
                page = parse_page(source)
                self.assertEqual(len(page.transactions), 1)
                self.assertIsNone(page.realgrid)

    def test_row_indices_and_indicator_must_be_consistent(self):
        cases = (
            realgrid_html((0, 2)), realgrid_html((0, 0)),
            realgrid_html((100001,)), realgrid_html((0,)).replace('id="0"', 'id="00"'),
            realgrid_html((0,)).replace('id="0"', 'id="-1"'),
            realgrid_html((0,)).replace('>1 행<', '>2 행<'),
            realgrid_html((0,)).replace('id="indicator"', 'id="wrong"'),
            realgrid_html((0,), previous_enabled=True),
            realgrid_html((10,), previous_enabled=False),
        )
        for html in cases:
            with self.subTest(html=html[-400:]), self.assertRaises(ParseError):
                parse_page(html)

    def test_unknown_or_malformed_body_rows_are_not_silently_skipped(self):
        baseline = realgrid_html((0,))
        cases = (
            baseline.replace('id="0"', ''),
            baseline.replace('합계 행', '다른 행'),
            baseline.replace('소계금액', '거래 정보'),
            baseline.replace('<td>합계 행</td>', '<td colspan="2">합계 행</td>'),
            baseline.replace('<td>소계금액</td><td>0</td>', '<td>소계금액</td><td>비공개 오류</td>'),
            baseline.replace('</tbody><tfoot>', '<tr><td>모르는 행</td></tr></tbody><tfoot>'),
            realgrid_html((), empty=False),
            realgrid_html((0,), empty=True),
        )
        for html in cases:
            with self.subTest(html=html[-400:]), self.assertRaises(ParseError):
                parse_page(html)

    def test_optional_indicator_and_auxiliary_columns_keep_summary_alignment(self):
        original = realgrid_html((0, 1))
        no_indicator = original.replace('<th scope="col">순번</th>', '')
        no_indicator = re.sub(r'<td id="indicator">[0-9]+ 행</td>', '', no_indicator)
        no_indicator = no_indicator.replace('<td>합계 행</td>', '')
        page = parse_page(no_indicator)
        self.assertEqual(page.realgrid.row_indices, (0, 1))
        self.assertEqual(len(page.transactions), 2)

        auxiliary = original.replace('<th scope="col">순번</th>',
            '<th scope="col">순번</th><th scope="col">행 상태</th><th scope="col">선택</th>')
        auxiliary = re.sub(r'(<td id="indicator">[0-9]+ 행</td>)',
            r'\1<td id="state"></td><td id="checkbox"><input type="checkbox"></td>', auxiliary)
        auxiliary = auxiliary.replace('<td>합계 행</td>', '<td colspan="3">합계 행</td>')
        page = parse_page(auxiliary)
        self.assertEqual(page.realgrid.row_indices, (0, 1))
        self.assertEqual(len(page.transactions), 2)

    def test_continuation_empty_cannot_claim_a_zero_total(self):
        with self.assertRaises(IncompleteResult):
            parse_page(realgrid_html((), empty=True, previous_enabled=True, total=0))

    def test_pager_shape_and_empty_sentinel_are_narrowly_checked(self):
        cases = (
            realgrid_html().replace('</canvas>', '<table><tbody><tr><td>추가 표</td></tr></tbody></table></canvas>'),
            realgrid_html().replace('</canvas>', '</canvas><canvas></canvas>'),
            realgrid_html().replace('title="next page"', 'title="unknown"'),
            realgrid_html().replace('title="prev page"', 'title="next page"'),
            realgrid_html().replace('</td></tr></tfoot>', '<button title="extra"></button></td></tr></tfoot>'),
            realgrid_html((), empty=True, next_enabled=True),
            realgrid_html((), empty=True).replace('데이터가 존재하지 않습니다.', '임의 메시지'),
            realgrid_html((), empty=True).replace('colspan="11"', 'colspan="10"'),
        )
        for html in cases:
            with self.subTest(html=html[-400:]), self.assertRaises(ParseError):
                parse_page(html)

    def test_global_empty_matching_does_not_accept_realgrid_sentinel_elsewhere(self):
        html = html_page([], total=0, empty=True).replace('조회된 내역이 없습니다.', '데이터가 존재하지 않습니다.')
        with self.assertRaises(ParseError):
            parse_page(html)

    def test_external_server_paging_is_distinct_from_local_grid_paging(self):
        html = realgrid_html((0,), next_enabled=False).replace('</form>',
            '<nav class="pagination"><a rel="next">더보기</a></nav></form>')
        page = parse_page(html)
        self.assertTrue(page.has_more)
        self.assertFalse(page.realgrid.next_enabled)


if __name__ == '__main__':
    unittest.main()
