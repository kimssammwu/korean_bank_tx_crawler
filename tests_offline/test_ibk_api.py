"""Public contracts only: synthetic snapshots and mocked collectors, no bank I/O."""

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch

import simple_bank_korea
from simple_bank_korea import ibk
from simple_bank_korea.ibk import crawler
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BankUnavailable,
    ConfigurationError,
    IncompleteResult,
    QueryUnconfirmed,
)
from simple_bank_korea.ibk.models import KST, Snapshot, Transaction


TODAY = date(2026, 11, 28)
START = date(2026, 10, 30)
NOW = datetime(2026, 11, 28, 23, tzinfo=KST)
ACCOUNT = "00000000000001"
BIRTHDAY = "000101"
PASSWORD = "0007"


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz is not None else NOW.replace(tzinfo=None)


def sample_snapshot(*, alias="ibk", start=START, end=TODAY):
    oldest = Transaction(datetime(2026, 11, 26, tzinfo=KST), 1000, None, "합성 날짜만", 0, "day")
    duplicate = Transaction(datetime(2026, 11, 27, 10, 22, tzinfo=KST), -500, None, "합성 동일 거래", 1, "minute")
    latest = Transaction(datetime(2026, 11, 28, 9, 1, 2, tzinfo=KST), 2000, 0, "합성 최신 거래", 3)
    return Snapshot(alias, start, end, NOW, (oldest, duplicate, duplicate, latest),
                    current_balance=None, complete=True, expected_count=4)


class DispatchTests(unittest.TestCase):
    def test_ibk_aliases_dispatch_without_coercing_credentials_or_options(self):
        result = [{"synthetic": True}]
        with patch.object(crawler, "get_transactions", return_value=result) as get:
            for name in ("ibk", " IBK ", "기업", "기업은행", "ibk기업은행"):
                with self.subTest(name=name):
                    get.reset_mock()
                    self.assertIs(simple_bank_korea.get_transactions(
                        name, ACCOUNT, BIRTHDAY, PASSWORD, days=7, max_pages=3, headless=True), result)
                    get.assert_called_once_with(bank_num=ACCOUNT, birthday=BIRTHDAY, password=PASSWORD,
                                                days=7, max_pages=3, headless=True)

    def test_legacy_banks_keep_their_dispatch_contract_using_fake_modules(self):
        aliases = {
            "kb": ("kb", "kookmin", "국민", "국민은행"),
            "hana": ("hana", "hanabank", "하나", "하나은행"),
            "woori": ("woori", "wooribank", "우리", "우리은행"),
        }
        for bank, names in aliases.items():
            package_name = f"simple_bank_korea.{bank}"
            module_name = package_name + ".crawler"
            package = ModuleType(package_name)
            package.__path__ = []
            fake = ModuleType(module_name)
            result = [{"synthetic_legacy_bank": bank}]
            fake.get_transactions = MagicMock(return_value=result)
            package.crawler = fake
            with patch.dict(sys.modules, {package_name: package, module_name: fake}):
                for name in names:
                    with self.subTest(bank=name):
                        fake.get_transactions.reset_mock()
                        # Existing banks keep receiving the caller's exact types.
                        actual = simple_bank_korea.get_transactions(
                            name, 1234567890, 990101, 1234, days=7, headless=True)
                        self.assertIs(actual, result)
                        fake.get_transactions.assert_called_once_with(
                            bank_num=1234567890, birthday=990101, password=1234, days=7, headless=True)

    def test_unsupported_bank_is_rejected(self):
        with self.assertRaises(ValueError):
            simple_bank_korea.get_transactions("not-a-bank", ACCOUNT, BIRTHDAY, PASSWORD)

    def test_package_import_does_not_import_bank_or_browser_modules(self):
        # Block the relevant imports in a fresh Python process. A regression fails
        # before any crawler or Selenium module can execute.
        script = """
import importlib.abc
import sys
class NoBankImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('selenium', 'simple_bank_korea.kb', 'simple_bank_korea.hana',
                   'simple_bank_korea.woori', 'simple_bank_korea.ibk')
        if any(fullname == prefix or fullname.startswith(prefix + '.') for prefix in blocked):
            raise AssertionError('Eager crawler/browser import: ' + fullname)
sys.meta_path.insert(0, NoBankImports())
import simple_bank_korea
assert callable(simple_bank_korea.get_transactions)
"""
        result = subprocess.run([sys.executable, "-c", script],
                                cwd=Path(__file__).resolve().parent.parent,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


class PublicAPITests(unittest.TestCase):
    def setUp(self):
        fixed = patch.object(crawler, "datetime", FrozenDateTime)
        fixed.start()
        self.addCleanup(fixed.stop)

    def test_get_transactions_returns_newest_first_naive_korean_times(self):
        source = sample_snapshot()
        with patch.object(crawler, "collect_snapshot", return_value=source):
            rows = ibk.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD)
        self.assertEqual([row["date"] for row in rows], [
            datetime(2026, 11, 28, 9, 1, 2),
            datetime(2026, 11, 27, 10, 22),
            datetime(2026, 11, 27, 10, 22),
            datetime(2026, 11, 26),
        ])
        self.assertTrue(all(row["date"].tzinfo is None for row in rows))
        self.assertEqual([row["amount"] for row in rows], [2000, -500, -500, 1000])
        self.assertEqual([row["balance"] for row in rows], [0, None, None, None])
        self.assertEqual([row["time_precision"] for row in rows], ["second", "minute", "minute", "day"])
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1], rows[2])
        self.assertEqual([row["source_index"] for row in rows], [3, 1, 1, 0])
        self.assertEqual(source.transactions, sample_snapshot().transactions)

    def test_utc_snapshot_rows_are_converted_to_korean_naive_time(self):
        source = sample_snapshot()
        utc_row = Transaction(datetime(2026, 11, 25, 16, tzinfo=timezone.utc), 500, None, "합성 UTC")
        source = replace(source, transactions=(utc_row,), expected_count=1)
        with patch.object(crawler, "collect_snapshot", return_value=source):
            rows = ibk.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD)
        self.assertEqual(rows[0]["date"], datetime(2026, 11, 26, 1))
        self.assertIsNone(rows[0]["date"].tzinfo)

    def test_get_snapshot_preserves_aware_korean_times_and_missing_balance(self):
        source = sample_snapshot()
        with patch.object(crawler, "collect_snapshot", return_value=source):
            result = ibk.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD)
        self.assertIs(result, source)
        self.assertIs(result.observed_at.tzinfo, KST)
        self.assertTrue(all(row.date.tzinfo is KST for row in result.transactions))
        self.assertIsNone(result.current_balance)
        self.assertIsNone(result.transactions[0].balance)

    def test_default_period_and_string_credentials_reach_collector_unchanged(self):
        with patch.object(crawler, "collect_snapshot", return_value=sample_snapshot()) as collect:
            ibk.get_snapshot(" 000-000000-00-001 ", BIRTHDAY, PASSWORD)
        options, credentials, start, end = collect.call_args.args
        self.assertEqual(credentials.account, ACCOUNT)
        self.assertEqual(credentials.birthday, BIRTHDAY)
        self.assertEqual(credentials.password, PASSWORD)
        self.assertEqual(credentials.alias, "ibk")
        self.assertIsNone(options.profile_dir)
        self.assertEqual((start, end), (START, TODAY))
        for secret in (ACCOUNT, BIRTHDAY, PASSWORD):
            self.assertNotIn(secret, repr(credentials))

    def test_integer_credentials_are_rejected_before_collector_is_called(self):
        original = {"bank_num": ACCOUNT, "birthday": BIRTHDAY, "password": PASSWORD}
        with patch.object(crawler, "collect_snapshot") as collect:
            for field in original:
                for value in (1, True, None):
                    inputs = {**original, field: value}
                    with self.subTest(field=field, value_type=type(value).__name__), \
                            self.assertRaises(ConfigurationError):
                        ibk.get_snapshot(**inputs)
            collect.assert_not_called()

    def test_explicit_period_alias_and_browser_options_are_forwarded(self):
        start = date(2026, 11, 21)
        source = sample_snapshot(alias="fixture", start=start)
        profile = Path("synthetic-profile")
        with patch.object(crawler, "collect_snapshot", return_value=source) as collect:
            result = ibk.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD,
                                      start_date=start, end_date=TODAY, alias="fixture",
                                      headless=True, profile_dir=profile, timeout=12,
                                      chrome_binary="synthetic-chrome", driver_path="synthetic-driver",
                                      max_pages=7)
        options, credentials, actual_start, actual_end = collect.call_args.args
        self.assertEqual((actual_start, actual_end, credentials.alias), (start, TODAY, "fixture"))
        self.assertEqual((options.headless, options.profile_dir, options.timeout), (True, profile, 12))
        self.assertEqual((options.binary, options.driver_path, options.max_pages),
                         ("synthetic-chrome", "synthetic-driver", 7))
        self.assertIs(result, source)

    def test_incomplete_or_context_mismatched_snapshot_is_not_returned(self):
        source = sample_snapshot()
        cases = (
            replace(source, complete=False),
            replace(source, expected_count=5),
            replace(source, alias="different"),
            replace(source, start=START - timedelta(days=1)),
        )
        for index, value in enumerate(cases):
            with self.subTest(case=index), patch.object(crawler, "collect_snapshot", return_value=value):
                with self.assertRaises(IncompleteResult):
                    ibk.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD)

    def test_confirmed_empty_snapshot_returns_empty_list(self):
        empty = replace(sample_snapshot(), transactions=(), expected_count=0, empty_confirmed=True)
        with patch.object(crawler, "collect_snapshot", return_value=empty):
            self.assertEqual(ibk.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD), [])

    def test_invalid_public_period_is_rejected_before_collection(self):
        cases = ({"days": 0}, {"days": True}, {"days": 367},
                 {"start_date": START}, {"end_date": TODAY},
                 {"start_date": START, "end_date": TODAY, "days": 7})
        with patch.object(crawler, "collect_snapshot") as collect:
            for options in cases:
                with self.subTest(options=options), self.assertRaises(ConfigurationError):
                    ibk.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD, **options)
            collect.assert_not_called()


class ClientPauseTests(unittest.TestCase):
    def setUp(self):
        fixed = patch.object(crawler, "datetime", FrozenDateTime)
        fixed.start()
        self.addCleanup(fixed.stop)

    def test_authentication_and_unknown_result_pause_until_manual_resume(self):
        for error_type in (AuthenticationError, QueryUnconfirmed):
            client = ibk.IBKClient()
            source = sample_snapshot()
            with self.subTest(error=error_type.__name__), \
                    patch.object(crawler, "collect_snapshot", side_effect=[error_type("synthetic"), source]) as collect:
                with self.assertRaises(error_type):
                    client.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD)
                self.assertTrue(client.auth_paused)
                self.assertEqual(collect.call_count, 1)
                for _ in range(2):
                    with self.assertRaises(AuthenticationPaused):
                        client.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD)
                self.assertEqual(collect.call_count, 1)
                client.resume_auth()
                self.assertFalse(client.auth_paused)
                self.assertIs(client.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD), source)
                self.assertEqual(collect.call_count, 2)

    def test_non_authentication_failure_does_not_create_an_auth_pause(self):
        client = ibk.IBKClient()
        with patch.object(crawler, "collect_snapshot", side_effect=[BankUnavailable("synthetic"), sample_snapshot()]):
            with self.assertRaises(BankUnavailable):
                client.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD)
            self.assertFalse(client.auth_paused)
            self.assertEqual(len(client.get_transactions(ACCOUNT, BIRTHDAY, PASSWORD)), 4)

    def test_diagnose_uses_no_credentials_and_does_not_clear_pause(self):
        client = ibk.IBKClient()
        with patch.object(crawler, "collect_snapshot", side_effect=AuthenticationError("synthetic")) as collect:
            with self.assertRaises(AuthenticationError):
                client.get_snapshot(ACCOUNT, BIRTHDAY, PASSWORD)
            report = {"status": "form_visible", "scope": "entry_page_only"}
            with patch.object(crawler, "doctor", return_value=report) as doctor:
                self.assertIs(client.diagnose(observe_seconds=3), report)
                doctor.assert_called_once_with(client.options, observe_seconds=3, include_alert_text=False)
            self.assertTrue(client.auth_paused)
            collect.assert_called_once()


class PeriodTests(unittest.TestCase):
    def test_default_is_thirty_inclusive_calendar_days(self):
        start, end = crawler.resolve_period(TODAY)
        self.assertEqual((start, end), (START, TODAY))
        self.assertEqual((end - start).days + 1, 30)

    def test_one_day_means_today_and_positive_day_count_is_inclusive(self):
        self.assertEqual(crawler.resolve_period(TODAY, 1), (TODAY, TODAY))
        self.assertEqual(crawler.resolve_period(TODAY, 7), (date(2026, 11, 22), TODAY))

    def test_days_rejects_nonpositive_noninteger_and_excessive_values(self):
        for value in (0, -1, True, 1.5, "7", 367):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                crawler.resolve_period(TODAY, value)

    def test_six_calendar_month_boundary_is_inclusive(self):
        boundary = date(2026, 5, 28)
        self.assertEqual(crawler.resolve_period(TODAY, start_date=boundary, end_date=TODAY),
                         (boundary, TODAY))
        with self.assertRaises(ConfigurationError):
            crawler.resolve_period(TODAY, start_date=boundary - timedelta(days=1), end_date=TODAY)
        with self.assertRaises(ConfigurationError):
            crawler.resolve_period(TODAY, 366)

    def test_six_month_boundary_clamps_to_last_day_of_shorter_month(self):
        today = date(2024, 8, 31)
        boundary = date(2024, 2, 29)
        self.assertEqual(crawler.resolve_period(today, start_date=boundary, end_date=today),
                         (boundary, today))
        with self.assertRaises(ConfigurationError):
            crawler.resolve_period(today, start_date=date(2024, 2, 28), end_date=today)

    def test_explicit_dates_must_be_complete_ordered_and_not_future(self):
        cases = (
            {"start_date": START},
            {"end_date": TODAY},
            {"start_date": TODAY, "end_date": START},
            {"start_date": START, "end_date": TODAY + timedelta(days=1)},
            {"start_date": "2026-10-30", "end_date": TODAY},
            {"start_date": datetime(2026, 10, 30), "end_date": TODAY},
            {"start_date": START, "end_date": datetime(2026, 11, 28)},
        )
        for index, options in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ConfigurationError):
                crawler.resolve_period(TODAY, **options)

    def test_explicit_dates_and_days_cannot_be_combined(self):
        with self.assertRaises(ConfigurationError):
            crawler.resolve_period(TODAY, 30, start_date=START, end_date=TODAY)


if __name__ == "__main__":
    unittest.main()
