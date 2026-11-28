"""Immutable IBK result values without storage or browser dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo


KST = ZoneInfo("Asia/Seoul")


@dataclass(frozen=True)
class Transaction:
    date: datetime
    amount: int
    balance: int | None
    transaction_by: str
    source_index: int = 0
    time_precision: str = "second"


@dataclass(frozen=True)
class Snapshot:
    alias: str
    start: date
    end: date
    observed_at: datetime
    transactions: tuple[Transaction, ...]
    current_balance: int | None = None
    complete: bool = False
    empty_confirmed: bool = False
    expected_count: int | None = None
    currency: str = "KRW"
