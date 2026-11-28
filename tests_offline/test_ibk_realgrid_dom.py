"""Opt-in Chrome tests over synthetic data: pages; never contact a bank.

These execute the production DOM extraction and accessibility pager scripts in
an actual browser. They deliberately preserve Chrome's sandbox and fail, rather
than download or weaken browser configuration, when opted in without the
required installed Chrome and ChromeDriver. Normal offline discovery skips them.
"""

import os
from pathlib import Path
import shutil
import unittest
from urllib.parse import quote

from selenium import webdriver
from selenium.webdriver.chrome.service import Service

from simple_bank_korea.ibk import browser
from simple_bank_korea.ibk.errors import IBKError
from simple_bank_korea.ibk.parser import parse_page


_SYNTHETIC_PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>Synthetic grid DOM test</title>
<style>
  canvas { display: block; width: 500px; height: 200px; }
  .hidden-fixture { display: none; }
</style></head><body>
<form id="query-form">
  <input name="in_cus_acn" value="FORM_VALUE_MUST_NOT_LEAK">
  <input type="password" name="acnt_pwd" value="PASSWORD_MUST_NOT_LEAK">
  <input type="hidden" name="rnno" value="HIDDEN_VALUE_MUST_NOT_LEAK">
  <input type="hidden" id="W_SRVR_DATA_DLPR_EN" name="W_SRVR_DATA_DLPR_EN" value="N">
  <input type="hidden" id="pageIndex" name="pageIndex" value="1">
  <div id="btn_def"><a href="#">조회</a></div>
  <section id="result_area">
    <div id="invi_area4"><table>
      <tr><th>계좌번호</th><td colspan="3"><span id="spn_cus_acn_4">000-000000-00-001</span></td></tr>
      <tr><th>현재잔액</th><td><span id="spn_ldgr_bal_4">1,000</span></td></tr>
      <tr><th>조회시작일자</th><td><span id="spn_inq_stdd_4">2026-11-21</span></td>
          <th>조회종료일자</th><td><span id="spn_inq_endd_4">2026-11-28</span></td></tr>
    </table></div>
    <div id="no_data" style="display:none"><span id="grid_msg"></span></div>
    <div id="grid_area"><canvas id="realgrid-canvas" width="500" height="200"></canvas></div>
    <div id="btn_def2"><span>조회 끝</span></div>
  </section>
</form>
<div class="hidden-fixture">HIDDEN_TEXT_MUST_NOT_LEAK</div>
<canvas id="unrelated-canvas" width="500" height="200"></canvas>
<div class="hidden-fixture"><canvas id="hidden-canvas" width="500" height="200"></canvas></div>
<script>
  // All callbacks and transactions are synthetic; there are no requests.
  const totalRows = __TOTAL_ROWS__;
  let localStart = 0;
  window.fixtureStats = {submits: 0, nextClicks: 0, previousClicks: 0};
  document.getElementById('query-form').addEventListener('submit', event => {
    window.fixtureStats.submits++;
    event.preventDefault();
  });

  const table = document.createElement('table');
  table.innerHTML = '<caption>리얼그리드 테이블</caption><thead><tr>' +
    '<th scope="col">순번</th><th scope="col">거래일시</th><th scope="col">출금금액</th>' +
    '<th scope="col">입금금액</th><th scope="col">잔액</th><th scope="col">거래내용</th>' +
    '</tr></thead><tbody></tbody><tfoot><tr><td></td></tr></tfoot>';
  const tbody = table.querySelector('tbody');
  const footer = table.querySelector('tfoot td');
  const previous = document.createElement('button');
  const next = document.createElement('button');
  previous.title = 'prev page';
  next.title = 'next page';
  previous.tabIndex = next.tabIndex = -1;
  // Match the public widget: no type=button and no preventDefault in these
  // callbacks. The production pager must avoid the native form-submit default.
  footer.append(previous, next);
  previous.addEventListener('click', () => {
    window.fixtureStats.previousClicks++;
    localStart -= 10;
    render();
  });
  next.addEventListener('click', () => {
    window.fixtureStats.nextClicks++;
    localStart += 10;
    render();
  });

  function render() {
    const size = Math.min(totalRows - localStart, 10);
    previous.disabled = localStart === 0;
    next.disabled = size < 10;
    tbody.replaceChildren();
    for (let offset = 0; offset < size; offset++) {
      const index = localStart + offset;
      const row = document.createElement('tr');
      row.id = String(index);
      row.innerHTML = '<td id="indicator">' + (index + 1) + ' 행</td>' +
        '<td id="col_0"><span>2026-11-26 09:00:00</span></td>' +
        '<td id="col_1"><span>0</span></td>' +
        '<td id="col_2"><span>1,000</span></td>' +
        '<td id="col_3"><span>1,000</span></td>' +
        '<td id="col_4"><span>합성 동일 거래</span></td>';
      tbody.appendChild(row);
    }
    const lastRow = document.createElement('tr');
    if (size > 0) {
      lastRow.innerHTML = '<td colspan="1">합계 행</td><td>소계금액</td>' +
        '<td>0</td><td>20,000</td><td></td><td></td>';
    } else {
      lastRow.innerHTML = '<td colspan="6">데이터가 존재하지 않습니다.</td>';
    }
    tbody.appendChild(lastRow);
  }
  render();
  const active = document.getElementById('realgrid-canvas');
  active.appendChild(table);
  active.getContext('2d').fillRect(0, 0, 10, 10);
  for (const [id, marker] of [
    ['unrelated-canvas', 'UNRELATED_FALLBACK_MUST_NOT_LEAK'],
    ['hidden-canvas', 'HIDDEN_FALLBACK_MUST_NOT_LEAK']
  ]) {
    const other = document.createElement('table');
    other.innerHTML = '<tbody><tr><td>' + marker + '</td></tr></tbody>';
    document.getElementById(id).appendChild(other);
  }
</script></body></html>
"""


@unittest.skipUnless(os.environ.get("IBK_RUN_DOM_TESTS") == "1",
                     "Set IBK_RUN_DOM_TESTS=1 with installed Chrome/ChromeDriver for synthetic DOM tests")
class RealGridDOMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
        driver_path = shutil.which("chromedriver")
        if not driver_path:
            installed = os.environ.get("CHROMEWEBDRIVER")
            candidate = Path(installed) / "chromedriver" if installed else None
            if candidate is not None and candidate.is_file():
                driver_path = str(candidate)
        if not binary or not driver_path:
            raise RuntimeError("Opt-in DOM tests require installed Chrome and ChromeDriver; no download is attempted")
        options = webdriver.ChromeOptions()
        options.binary_location = binary
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1280,900")
        cls.driver = webdriver.Chrome(service=Service(executable_path=driver_path), options=options)
        cls.addClassCleanup(cls.driver.quit)
        cls.driver.set_page_load_timeout(10)
        cls.driver.set_script_timeout(5)

    def setUp(self):
        source = _SYNTHETIC_PAGE.replace("__TOTAL_ROWS__", "20")
        self.driver.get("data:text/html;charset=utf-8," + quote(source))

    def snapshot(self):
        html, view = browser._result_snapshot(self.driver)
        return parse_page(html), html, view

    def stats(self):
        return self.driver.execute_script("return {...window.fixtureStats};")

    def test_snapshot_preserves_active_canvas_table_without_other_hidden_content(self):
        geometry = self.driver.execute_script("""
          return {
            canvas: document.getElementById('realgrid-canvas').getClientRects().length,
            fallback: document.querySelector('#realgrid-canvas table').getClientRects().length
          };
        """)
        self.assertGreater(geometry["canvas"], 0)
        self.assertEqual(geometry["fallback"], 0)
        page, html, view = self.snapshot()
        self.assertEqual(len(page.transactions), 10)
        self.assertEqual(page.realgrid.row_indices, tuple(range(10)))
        self.assertFalse(page.realgrid.previous_enabled)
        self.assertTrue(page.realgrid.next_enabled)
        self.assertFalse(page.realgrid.terminal_empty)
        self.assertEqual(page.account_number, "00000000000001")
        self.assertTrue(view["grid_visible"])
        self.assertTrue(view["query_ready"])
        self.assertTrue(view["continuation_ready"])
        self.assertFalse(view["server_has_more"])
        self.assertEqual(view["server_page"], 1)
        for forbidden in ("FORM_VALUE_MUST_NOT_LEAK", "PASSWORD_MUST_NOT_LEAK",
                          "HIDDEN_VALUE_MUST_NOT_LEAK", "HIDDEN_TEXT_MUST_NOT_LEAK",
                          "UNRELATED_FALLBACK_MUST_NOT_LEAK", "HIDDEN_FALLBACK_MUST_NOT_LEAK",
                          "<script", "<input"):
            self.assertNotIn(forbidden, html)
        self.assertEqual(self.driver.find_element("name", "in_cus_acn").get_attribute("value"),
                         "FORM_VALUE_MUST_NOT_LEAK")
        self.assertEqual(self.stats(), {"submits": 0, "nextClicks": 0, "previousClicks": 0})

    def test_completion_flags_reject_wrong_form_invalid_values_and_loading(self):
        self.driver.execute_script("""
          document.getElementById('W_SRVR_DATA_DLPR_EN').value = 'unknown';
          document.getElementById('pageIndex').value = '0';
        """)
        _, _, view = self.snapshot()
        self.assertNotIn("server_has_more", view)
        self.assertNotIn("server_page", view)
        self.driver.execute_script("""
          const more = document.getElementById('W_SRVR_DATA_DLPR_EN');
          more.value = 'N';
          document.body.appendChild(more);
          const page = document.getElementById('pageIndex');
          page.value = '1';
          document.body.appendChild(page);
          const loading = document.createElement('div');
          loading.className = 'loading';
          loading.textContent = 'Synthetic loading';
          document.body.appendChild(loading);
        """)
        _, _, view = self.snapshot()
        self.assertNotIn("server_has_more", view)
        self.assertNotIn("server_page", view)
        self.assertFalse(view["query_ready"])
        self.assertFalse(view["continuation_ready"])

    def test_fixture_detects_native_form_submit_from_unprotected_button(self):
        self.driver.execute_script("document.querySelector('#realgrid-canvas button[title=\"next page\"]').click();")
        self.assertEqual(self.stats(), {"submits": 1, "nextClicks": 1, "previousClicks": 0})

    def test_production_pager_finishes_exact_multiple_without_submitting_form(self):
        first, _, _ = self.snapshot()
        browser._click_realgrid_page(self.driver, first)
        second, _, _ = self.snapshot()
        self.assertEqual(second.realgrid.row_indices, tuple(range(10, 20)))
        self.assertEqual(browser._signature(second), browser._signature(first))
        self.assertTrue(second.realgrid.previous_enabled)
        self.assertTrue(second.realgrid.next_enabled)
        self.assertEqual(self.stats(), {"submits": 0, "nextClicks": 1, "previousClicks": 0})

        browser._click_realgrid_page(self.driver, second)
        terminal, _, _ = self.snapshot()
        self.assertEqual(terminal.transactions, ())
        self.assertEqual(terminal.realgrid.row_indices, ())
        self.assertTrue(terminal.realgrid.previous_enabled)
        self.assertFalse(terminal.realgrid.next_enabled)
        self.assertTrue(terminal.realgrid.terminal_empty)
        self.assertFalse(terminal.empty_confirmed)
        self.assertEqual(self.stats(), {"submits": 0, "nextClicks": 2, "previousClicks": 0})
        self.assertTrue(self.driver.current_url.startswith("data:text/html"))

    def test_stale_page_is_rejected_before_a_second_click(self):
        first, _, _ = self.snapshot()
        browser._click_realgrid_page(self.driver, first)
        with self.assertRaises(IBKError):
            browser._click_realgrid_page(self.driver, first)
        self.assertEqual(self.stats(), {"submits": 0, "nextClicks": 1, "previousClicks": 0})


if __name__ == "__main__":
    unittest.main()
