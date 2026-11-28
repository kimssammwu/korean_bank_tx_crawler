"""Collect synthetic RealGrid pages without a browser or bank request.

The actual parser, collector, snapshot validation and client pause behavior run
against prepared HTML snapshots. Only browser setup and the local accessibility
button event are replaced. Identical transaction values must remain distinct;
the widget's consecutive DOM row indices establish page movement instead.
"""

from datetime import date
import json
import unittest
from unittest.mock import patch

from selenium.common.exceptions import TimeoutException

from simple_bank_korea.ibk import browser, crawler
from simple_bank_korea.ibk.errors import AuthenticationPaused, QueryUnconfirmed
from tests_offline.test_ibk_browser import CREDS, END, ROW_A, START, FakeDriver, fast_collection
from tests_offline.test_ibk_realgrid_parser import realgrid_html


_MISSING = object()


def grid_snapshot(indices=range(10), *, view_changes=None, **options):
    indices = tuple(indices)
    following = options.get("next_enabled")
    if following is None:
        following = len(indices) == 10
    view = {
        "result_visible": True, "grid_visible": True, "empty_visible": False,
        "notice_visible": False, "table_count": 1, "canvas_count": 1,
        "canvas_table_count": 1, "canvas_row_count": len(indices) + 1,
        "canvas_next_present": True, "canvas_next_enabled": following,
        "query_ready": True, "continuation_ready": True,
        "server_has_more": False, "server_page": 1,
    }
    for key, value in (view_changes or {}).items():
        if value is _MISSING:
            view.pop(key, None)
        else:
            view[key] = value
    return {"html": realgrid_html(indices, **options), "view": view}


def advance_page(driver, page, direction="next"):
    if direction != "next":
        raise AssertionError("Collection must start at row zero without resetting the widget")
    driver.page_index += 1


class RealGridCollectionTests(unittest.TestCase):
    def successful_collection(self, pages, *, max_pages=100):
        driver = FakeDriver(pages)
        with fast_collection(driver), \
                patch.object(browser, "_click_realgrid_page", side_effect=advance_page) as click:
            snapshot = browser.collect(driver, CREDS, START, END, timeout=1, max_pages=max_pages)
        driver.submit.click.assert_called_once()
        driver.next.click.assert_not_called()
        for call in click.call_args_list:
            self.assertIs(call.args[0], driver)
            self.assertEqual(call.kwargs.get("direction", "next"), "next")
        return snapshot, driver, click

    def failed_collection(self, pages, *, max_pages=100, click_action=advance_page,
                          expected_clicks=None):
        driver = FakeDriver(pages)
        client = crawler.IBKClient(timeout=1, max_pages=max_pages)
        with fast_collection(driver), \
                patch.object(browser, "_click_realgrid_page", side_effect=click_action) as click, \
                patch.object(crawler, "resolve_period", return_value=(START, END)), \
                patch.object(crawler, "collect_snapshot", side_effect=lambda *args: browser.collect(
                    driver, CREDS, START, END, timeout=1, max_pages=max_pages)) as collect:
            with self.assertRaises(QueryUnconfirmed) as caught:
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            self.assertTrue(client.auth_paused)
            with self.assertRaises(AuthenticationPaused):
                client.get_snapshot(CREDS.account, CREDS.birthday, CREDS.password)
            collect.assert_called_once()
        driver.submit.click.assert_called_once()
        driver.next.click.assert_not_called()
        if expected_clicks is not None:
            self.assertEqual(click.call_count, expected_clicks)
        report = caught.exception.diagnostic()
        self.assertTrue(report["submission_attempted"])
        self.assertIn("cause", report)
        shown = json.dumps(report, ensure_ascii=False)
        for private in (CREDS.account, CREDS.birthday, CREDS.password, ROW_A[3], "<table"):
            self.assertNotIn(private, shown)
        return caught.exception, driver, click

    def test_two_full_pages_and_terminal_empty_keep_twenty_identical_transactions(self):
        pages = [
            grid_snapshot(range(10)),
            grid_snapshot(range(10, 20)),
            grid_snapshot((), empty=True, previous_enabled=True, next_enabled=False),
        ]
        result, _, click = self.successful_collection(pages)
        self.assertTrue(result.complete)
        self.assertFalse(result.empty_confirmed)
        self.assertEqual(result.expected_count, 20)
        self.assertEqual(len(result.transactions), 20)
        self.assertEqual([row.source_index for row in result.transactions], list(range(20)))
        self.assertEqual({(row.date, row.amount, row.balance, row.transaction_by)
                          for row in result.transactions}, {
            (result.transactions[0].date, ROW_A[1], ROW_A[2], ROW_A[3]),
        })
        self.assertEqual(result.current_balance, 2500)
        self.assertEqual(click.call_count, 2)

    def test_short_last_page_excludes_each_summary_without_a_declared_total(self):
        for length in (1, 3):
            with self.subTest(last_page_rows=length):
                result, _, click = self.successful_collection([
                    grid_snapshot(range(10)),
                    grid_snapshot(range(10, 10 + length), next_enabled=False),
                ])
                self.assertEqual(len(result.transactions), 10 + length)
                self.assertEqual(result.expected_count, 10 + length)
                self.assertTrue(result.complete)
                self.assertFalse(result.empty_confirmed)
                self.assertEqual(click.call_count, 1)

    def test_one_short_page_needs_no_local_page_click(self):
        result, _, click = self.successful_collection([grid_snapshot(range(3), next_enabled=False)])
        self.assertEqual(len(result.transactions), 3)
        self.assertEqual(result.expected_count, 3)
        click.assert_not_called()

    def test_initial_explicit_empty_needs_completion_and_cannot_contradict_a_total(self):
        result, _, click = self.successful_collection([
            grid_snapshot((), empty=True, previous_enabled=False, next_enabled=False),
        ])
        self.assertEqual(result.transactions, ())
        self.assertEqual(result.expected_count, 0)
        self.assertTrue(result.complete)
        self.assertTrue(result.empty_confirmed)
        click.assert_not_called()
        self.failed_collection([
            grid_snapshot((), empty=True, previous_enabled=False, next_enabled=False, total=1),
        ], expected_clicks=0)
        self.failed_collection([
            grid_snapshot((), empty=True, previous_enabled=False, next_enabled=False,
                          view_changes={"server_has_more": _MISSING}),
        ], expected_clicks=0)

    def test_initial_server_continuation_and_unready_or_malformed_state_stop_before_paging(self):
        cases = (
            {"server_has_more": True}, {"server_has_more": _MISSING},
            {"server_has_more": "N"}, {"server_has_more": 0},
            {"server_page": _MISSING}, {"server_page": 2},
            {"server_page": True}, {"server_page": "1"},
            {"query_ready": False}, {"query_ready": _MISSING},
            {"continuation_ready": False}, {"continuation_ready": _MISSING},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                self.failed_collection([grid_snapshot(view_changes=changes)], expected_clicks=0)

    def test_initial_page_must_begin_at_zero_and_have_consistent_previous_state(self):
        cases = (
            grid_snapshot(range(10, 20)),
            grid_snapshot(range(10), previous_enabled=True),
            grid_snapshot(range(10, 20), previous_enabled=False),
        )
        for index, page in enumerate(cases):
            with self.subTest(case=index):
                self.failed_collection([page], expected_clicks=0)

    def test_page_limit_does_not_publish_a_partial_result_or_click_past_limit(self):
        pages = [grid_snapshot(range(10)), grid_snapshot(range(10, 20))]
        self.failed_collection(pages, max_pages=1, expected_clicks=0)
        self.failed_collection(pages, max_pages=2, expected_clicks=1)

    def test_no_advance_does_not_repeat_the_page_click(self):
        _, driver, _ = self.failed_collection(
            [grid_snapshot(range(10))], click_action=lambda *_args, **_kwargs: None,
            expected_clicks=1)
        self.assertGreaterEqual(driver.clock.value, 1)
        self.assertLess(driver.clock.value, 5)

    def test_gap_and_backtrack_never_become_complete_results(self):
        for indices in (range(11, 14), range(9, 12), range(0, 3)):
            with self.subTest(indices=tuple(indices)):
                self.failed_collection([
                    grid_snapshot(range(10)), grid_snapshot(indices, next_enabled=False),
                ], expected_clicks=1)

    def test_account_period_and_balance_must_remain_consistent_across_local_pages(self):
        changes = (
            {"account": "00000000000002"},
            {"start": date(2026, 11, 22)},
            {"end": date(2026, 11, 27)},
            {"balance": 2501},
        )
        for options in changes:
            with self.subTest(options=options):
                self.failed_collection([
                    grid_snapshot(range(10)),
                    grid_snapshot(range(10, 13), next_enabled=False, **options),
                ], expected_clicks=1)

    def test_server_state_change_after_a_local_page_stops_without_any_server_query(self):
        for changes in ({"server_has_more": True}, {"server_has_more": _MISSING},
                        {"server_page": 2}, {"query_ready": False},
                        {"continuation_ready": False}):
            with self.subTest(changes=changes):
                self.failed_collection([
                    grid_snapshot(range(10)),
                    grid_snapshot(range(10, 13), next_enabled=False, view_changes=changes),
                ], expected_clicks=1)

    def test_declared_total_must_match_the_verified_local_rows(self):
        for first_total, final_total in ((11, 11), (13, 14), (13, None), (None, 13)):
            with self.subTest(first_total=first_total, final_total=final_total):
                self.failed_collection([
                    grid_snapshot(range(10), total=first_total),
                    grid_snapshot(range(10, 13), next_enabled=False, total=final_total),
                ], expected_clicks=1)
        result, _, _ = self.successful_collection([
            grid_snapshot(range(10), total=13),
            grid_snapshot(range(10, 13), next_enabled=False, total=13),
        ])
        self.assertEqual(result.expected_count, 13)

    def test_local_button_failure_pauses_without_retry_or_reusing_previous_result(self):
        error, _, _ = self.failed_collection(
            [grid_snapshot(range(10))], click_action=TimeoutException("SYNTHETIC_PRIVATE_DRIVER_DETAIL"),
            expected_clicks=1)
        self.assertNotIn("SYNTHETIC_PRIVATE_DRIVER_DETAIL", json.dumps(error.diagnostic()))


if __name__ == "__main__":
    unittest.main()
