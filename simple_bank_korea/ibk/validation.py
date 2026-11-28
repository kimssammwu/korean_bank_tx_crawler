"""Pure validation at the boundary between collection and public results.

This module does not open a browser, read the clock, save credentials, or require
SQLite. Future rows are judged against the snapshot's observation timestamp.
Validation cannot prove that synthetic or manually constructed input came from
IBK; account identity and visible query context remain the collector's job.
"""

from __future__ import annotations

from datetime import date, datetime

from .errors import IncompleteResult, ParseError
from .models import KST, Snapshot, Transaction


def _korean_time(value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise ParseError("조회 결과에 올바른 일시가 필요합니다.")
    try:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ParseError("조회 결과의 일시는 시간대 정보가 필요합니다.")
        return value.astimezone(KST)
    except (TypeError, ValueError, OverflowError):
        raise ParseError("조회 결과의 시간대 정보를 확인할 수 없습니다.") from None


def _krw(value: int | None, *, optional: bool = False) -> None:
    if optional and value is None:
        return
    # bool is a subclass of int, but is not a financial amount. Neither float
    # conversion nor falsy-value defaulting is appropriate here: 0 is valid.
    if type(value) is not int:
        raise ParseError("원화 금액은 정수여야 합니다.")


def _precision(value: str, when: datetime) -> None:
    if not isinstance(value, str) or value not in {"day", "minute", "second"}:
        raise ParseError("거래시각의 정밀도를 확인할 수 없습니다.")
    if when.microsecond or (value == "minute" and when.second):
        raise ParseError("거래시각과 표시 정밀도가 일치하지 않습니다.")
    if value == "day" and (when.hour or when.minute or when.second):
        raise ParseError("날짜만 제공된 거래는 한국시간 자정으로 표현해야 합니다.")


def validate_snapshot(snapshot: Snapshot) -> Snapshot:
    """Return the same fully validated snapshot, or raise a fixed-message error.

    The supplied values are never coerced, sorted, deduplicated or mutated.
    Identical transaction rows and repeated source indices remain valid; a
    source index describes presentation order, not a permanent bank trade ID.
    """
    if not isinstance(snapshot, Snapshot):
        raise ParseError("지원하는 조회 결과 형식이 아닙니다.")
    if (
        not isinstance(snapshot.alias, str)
        or not snapshot.alias
        or snapshot.alias != snapshot.alias.strip()
        or len(snapshot.alias) > 128
        or not snapshot.alias.isprintable()
    ):
        raise ParseError("조회 결과의 계좌 별칭이 올바르지 않습니다.")
    if type(snapshot.start) is not date or type(snapshot.end) is not date:
        raise ParseError("조회기간은 날짜 형식이어야 합니다.")
    observed = _korean_time(snapshot.observed_at)
    if snapshot.start > snapshot.end or snapshot.end > observed.date():
        raise ParseError("조회기간이 관측 일시와 일치하지 않습니다.")
    if snapshot.currency != "KRW":
        raise ParseError("원화 조회 결과만 지원합니다.")
    if snapshot.complete is not True:
        raise IncompleteResult("전체 거래내역 수집이 확인되지 않았습니다.")
    if not isinstance(snapshot.transactions, tuple):
        raise ParseError("거래내역은 변경할 수 없는 튜플이어야 합니다.")
    if type(snapshot.empty_confirmed) is not bool:
        raise ParseError("빈 거래내역 확인 상태가 올바르지 않습니다.")

    count = len(snapshot.transactions)
    expected = snapshot.expected_count
    if type(expected) is not int or expected < 0 or expected != count:
        raise IncompleteResult("확인된 총건수와 수집된 거래내역 건수가 일치하지 않습니다.")
    if not count and not snapshot.empty_confirmed:
        raise IncompleteResult("거래내역이 없다는 은행의 명시적 확인이 필요합니다.")
    if count and snapshot.empty_confirmed:
        raise IncompleteResult("거래내역과 빈 결과 확인 상태가 서로 모순됩니다.")
    _krw(snapshot.current_balance, optional=True)

    for row in snapshot.transactions:
        if not isinstance(row, Transaction):
            raise ParseError("지원하는 거래내역 행 형식이 아닙니다.")
        when = _korean_time(row.date)
        if not snapshot.start <= when.date() <= snapshot.end:
            raise ParseError("조회기간 밖의 거래내역이 포함되어 있습니다.")
        if when > observed:
            raise ParseError("조회 결과에 관측 일시보다 미래인 거래가 포함되어 있습니다.")
        _krw(row.amount)
        _krw(row.balance, optional=True)
        if not isinstance(row.transaction_by, str) or "\x00" in row.transaction_by:
            raise ParseError("거래 적요 형식이 올바르지 않습니다.")
        if type(row.source_index) is not int or row.source_index < 0:
            raise ParseError("거래내역 행 순번이 올바르지 않습니다.")
        _precision(row.time_precision, when)
    return snapshot
