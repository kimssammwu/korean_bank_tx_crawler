"""Public transaction mapping shared by the bank dispatcher."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from typing_extensions import NotRequired, TypedDict


class Transaction(TypedDict):
    date: datetime
    amount: int
    balance: int | None
    transaction_by: str
    # IBK exposes the source precision instead of inventing an exact time.
    time_precision: NotRequired[Literal["day", "minute", "second"]]
    source_index: NotRequired[int]
