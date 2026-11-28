"""Pure-data validation tests; no bank, browser, credentials file or database."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone, tzinfo
import unittest

from simple_bank_korea.ibk.errors import IncompleteResult, ParseError
from simple_bank_korea.ibk.models import KST, Snapshot, Transaction
from simple_bank_korea.ibk.validation import validate_snapshot


def row(**overrides):
    return replace(
        Transaction(
            date=datetime(2026, 11, 26, 12, 30, tzinfo=KST),
            amount=1000,
            balance=2000,
            transaction_by="합성 검증용 거래",
        ),
        **overrides,
    )


def result(*rows, **overrides):
    return replace(
        Snapshot(
            alias="synthetic",
            start=date(2026, 11, 21),
            end=date(2026, 11, 28),
            observed_at=datetime(2026, 11, 28, 21, tzinfo=KST),
            transactions=tuple(rows),
            current_balance=2000,
            complete=True,
            expected_count=len(rows),
        ),
        **overrides,
    )


class UndefinedTimezone(tzinfo):
    def utcoffset(self, dt):
        return None


class SnapshotValidationTests(unittest.TestCase):
    def test_valid_result_is_the_same_immutable_object(self):
        original = result(row())
        self.assertIs(validate_snapshot(original), original)
        with self.assertRaises(FrozenInstanceError):
            original.current_balance = 1
        with self.assertRaises(FrozenInstanceError):
            original.transactions[0].amount = 1

    def test_zero_amount_and_zero_balances_are_preserved(self):
        original = result(row(amount=0, balance=0), current_balance=0)
        verified = validate_snapshot(original)
        self.assertEqual(verified.transactions[0].amount, 0)
        self.assertEqual(verified.transactions[0].balance, 0)
        self.assertEqual(verified.current_balance, 0)

    def test_negative_balances_and_missing_optional_balances_are_valid(self):
        for balance in (-3000, None):
            original = result(row(amount=-1000, balance=balance), current_balance=balance)
            with self.subTest(balance=balance):
                self.assertIs(validate_snapshot(original), original)

    def test_identical_transactions_and_source_positions_are_not_removed(self):
        duplicate = row()
        original = result(duplicate, duplicate)
        self.assertIs(validate_snapshot(original), original)
        self.assertEqual(len(original.transactions), 2)
        self.assertEqual([tx.source_index for tx in original.transactions], [0, 0])

    def test_incomplete_unknown_or_inconsistent_counts_are_rejected(self):
        candidates = (
            result(row(), complete=False),
            result(row(), complete=1),
            result(row(), expected_count=None),
            result(row(), expected_count=-1),
            result(row(), expected_count=True),
            result(row(), expected_count="1"),
            result(row(), expected_count=1.0),
            result(row(), expected_count=2),
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate), self.assertRaises(IncompleteResult):
                validate_snapshot(candidate)

    def test_zero_count_requires_explicit_empty_confirmation(self):
        with self.assertRaises(IncompleteResult):
            validate_snapshot(result())
        original = result(empty_confirmed=True, current_balance=0)
        self.assertIs(validate_snapshot(original), original)
        self.assertEqual(original.expected_count, 0)
        with self.assertRaises(IncompleteResult):
            validate_snapshot(result(row(), empty_confirmed=True))

    def test_truthy_nonboolean_empty_flag_is_not_confirmation(self):
        for flag in (1, "true", None):
            with self.subTest(flag=flag), self.assertRaises(ParseError):
                validate_snapshot(result(empty_confirmed=flag))

    def test_period_validation_rejects_non_dates_reversal_and_unobserved_future(self):
        candidates = (
            result(row(), start="2026-11-21"),
            result(row(), start=datetime(2026, 11, 21, tzinfo=KST)),
            result(row(), end=datetime(2026, 11, 28, tzinfo=KST)),
            result(row(), start=date(2026, 11, 29)),
            result(row(), end=date(2026, 11, 29)),
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate), self.assertRaises(ParseError):
                validate_snapshot(candidate)

    def test_individual_rows_must_be_within_period_and_no_later_than_observation(self):
        moments = (
            datetime(2026, 11, 20, 23, 59, 59, tzinfo=KST),
            datetime(2026, 11, 29, tzinfo=KST),
            datetime(2026, 11, 28, 21, 0, 1, tzinfo=KST),
        )
        for when in moments:
            with self.subTest(when=when), self.assertRaises(ParseError):
                validate_snapshot(result(row(date=when)))
        self.assertIsNotNone(validate_snapshot(result(row(date=datetime(2026, 11, 28, 21, tzinfo=KST)))))

    def test_aware_utc_is_compared_in_korean_calendar_without_mutation(self):
        # Nov 25 15:00 UTC belongs to Nov 26 in Korea.
        utc = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
        original = result(row(date=utc, time_precision="day"), start=date(2026, 11, 26), end=date(2026, 11, 26))
        self.assertIs(validate_snapshot(original), original)
        self.assertIs(original.transactions[0].date, utc)
        with self.assertRaises(ParseError):
            validate_snapshot(replace(original, start=date(2026, 11, 25), end=date(2026, 11, 25)))

    def test_missing_or_undefined_timezone_is_rejected_for_rows_and_observation(self):
        times = (
            datetime(2026, 11, 26, 12),
            datetime(2026, 11, 26, 12, tzinfo=UndefinedTimezone()),
            date(2026, 11, 26),
            "2026-11-26T12:00:00+09:00",
        )
        for when in times:
            with self.subTest(when=when, target="row"), self.assertRaises(ParseError):
                validate_snapshot(result(row(date=when)))
            with self.subTest(when=when, target="observation"), self.assertRaises(ParseError):
                validate_snapshot(result(row(), observed_at=when))

    def test_precision_requires_matching_time_components(self):
        for precision, when in (
            ("day", datetime(2026, 11, 26, tzinfo=KST)),
            ("minute", datetime(2026, 11, 26, 12, 30, tzinfo=KST)),
            ("second", datetime(2026, 11, 26, 12, 30, 59, tzinfo=KST)),
        ):
            with self.subTest(precision=precision):
                self.assertIsNotNone(validate_snapshot(result(row(date=when, time_precision=precision))))
        invalid = (
            row(time_precision="day"),
            row(date=datetime(2026, 11, 26, 12, 30, 1, tzinfo=KST), time_precision="minute"),
            row(date=datetime(2026, 11, 26, 12, 30, 0, 1, tzinfo=KST)),
            row(time_precision="unknown"),
            row(time_precision=[]),
        )
        for tx in invalid:
            with self.subTest(row=tx), self.assertRaises(ParseError):
                validate_snapshot(result(tx))

    def test_money_types_are_strict_without_coercing_floats_booleans_or_strings(self):
        for value in (True, False, 1.0, "1000"):
            for target in ("amount", "balance", "current_balance"):
                candidate = result(row(**{target: value})) if target != "current_balance" else result(row(), current_balance=value)
                with self.subTest(value=value, target=target), self.assertRaises(ParseError):
                    validate_snapshot(candidate)
        with self.assertRaises(ParseError):
            validate_snapshot(result(row(amount=None)))

    def test_mutable_rows_or_unknown_transaction_objects_are_rejected(self):
        for rows in ([row()], ({"amount": 1000},), (None,)):
            with self.subTest(rows=rows), self.assertRaises(ParseError):
                validate_snapshot(result(row(), transactions=rows))
        with self.assertRaises(ParseError):
            validate_snapshot({"complete": True})

    def test_source_position_description_alias_and_currency_are_validated(self):
        candidates = (
            result(row(source_index=-1)),
            result(row(source_index=True)),
            result(row(source_index=1.0)),
            result(row(transaction_by=None)),
            result(row(transaction_by="redacted\x00text")),
            result(row(), alias=""),
            result(row(), alias=" bad "),
            result(row(), alias="line\nbreak"),
            result(row(), currency="USD"),
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate), self.assertRaises(ParseError):
                validate_snapshot(candidate)


if __name__ == "__main__":
    unittest.main()
