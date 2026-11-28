"""Public IBK library API. No database, scheduler or credential-file dependency.

The bank's authenticated result layout remains unverified. Incomplete or unknown
responses raise an IBKError rather than returning a misleading empty list.
"""
from __future__ import annotations

import calendar
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Iterator, Literal, cast

from .._types import Transaction as TransactionDict
from ._credentials import personal_credentials
from .browser import BrowserOptions, collect_snapshot, doctor, validate_options
from .errors import (AuthenticationError, AuthenticationPaused, ConfigurationError,
                     QueryUnconfirmed, RunAlreadyActive)
from .models import KST, Snapshot
from .profile import prepare_profile as prepare_browser_profile
from .validation import validate_snapshot


def resolve_period(today: date, days: int | None = None, *, start_date: date | None = None,
                   end_date: date | None = None) -> tuple[date, date]:
    """Resolve an inclusive Korean calendar range before any bank request."""
    if (start_date is None) != (end_date is None):
        raise ConfigurationError("start_date와 end_date를 함께 지정하세요.")
    if start_date is not None:
        if days is not None:
            raise ConfigurationError("days와 명시적인 조회기간을 함께 지정할 수 없습니다.")
        if type(start_date) is not date or type(end_date) is not date:
            raise ConfigurationError("조회기간은 datetime.date 값이어야 합니다.")
    else:
        count = 30 if days is None else days
        if type(count) is not int or not 1 <= count <= 366:
            raise ConfigurationError("days는 1~366 사이의 정수여야 합니다. 실제 조회는 최근 6개월로 제한합니다.")
        start_date, end_date = today - timedelta(days=count - 1), today
    index = today.year * 12 + today.month - 1 - 6
    year, month0 = divmod(index, 12)
    month = month0 + 1
    minimum = date(year, month, min(today.day, calendar.monthrange(year, month)[1]))
    if not minimum <= start_date <= end_date <= today:
        raise ConfigurationError("조회기간은 오늘까지 최근 6개월 안에서 시작일 ≤ 종료일이어야 합니다.")
    return start_date, end_date


def _transaction_rows(snapshot: Snapshot) -> list[TransactionDict]:
    # Keep the existing list-of-dicts API's naive datetime convention. Rich
    # snapshots retain timezone-aware KST times; precision is explicit in both.
    return [
        TransactionDict(date=tx.date.astimezone(KST).replace(tzinfo=None), amount=tx.amount,
                        balance=tx.balance, transaction_by=tx.transaction_by,
                        source_index=tx.source_index,
                        time_precision=cast(Literal["day", "minute", "second"], tx.time_precision))
        for tx in sorted(snapshot.transactions, key=lambda row: row.date, reverse=True)
    ]


class IBKClient:
    """One-shot queries with an in-memory authentication pause between calls.

    The client never retains credentials. A fresh client/process has fresh pause
    state; applications running scheduled jobs must persist their own stop flag.
    Browser instances are closed after each operation. Only one operation may
    run at a time on this client.
    """

    def __init__(self, *, headless: bool = False, profile_dir: str | Path | None = None,
                 timeout: float = 45, chrome_binary: str | None = None,
                 driver_path: str | None = None, max_pages: int = 100, virtual_keypad: bool = False):
        if profile_dir is not None and not isinstance(profile_dir, (str, Path)):
            raise ConfigurationError("profile_dir는 경로 문자열 또는 pathlib.Path여야 합니다.")
        if isinstance(profile_dir, str) and (not profile_dir.strip() or "\x00" in profile_dir):
            raise ConfigurationError("profile_dir는 비어 있지 않은 전용 프로필 경로여야 합니다.")
        self.options = BrowserOptions(profile_dir=Path(profile_dir) if profile_dir is not None else None,
                                      headless=headless, timeout=timeout, binary=chrome_binary,
                                      driver_path=driver_path, max_pages=max_pages, virtual_keypad=virtual_keypad)
        validate_options(self.options)
        self._auth_paused = False
        self._lock = Lock()

    @property
    def auth_paused(self) -> bool:
        return self._auth_paused

    @contextmanager
    def _operation(self) -> Iterator[None]:
        if not self._lock.acquire(blocking=False):
            raise RunAlreadyActive("이 IBKClient에서 이미 조회 또는 진단이 실행 중입니다.")
        try:
            yield
        finally:
            self._lock.release()

    def resume_auth(self) -> None:
        """Clear the pause after the caller has checked the bank error manually."""
        with self._operation():
            self._auth_paused = False

    def diagnose(self, *, observe_seconds: float = 15, include_alert_text: bool = False) -> dict[str, Any]:
        """Inspect the entry page without accepting or submitting credentials.

        Raw bank notice text is omitted unless include_alert_text=True. Opted-in
        text is not redacted: inspect it locally before sharing diagnostics.
        """
        with self._operation():
            return doctor(self.options, observe_seconds=observe_seconds, include_alert_text=include_alert_text)

    def diagnose_keypad(self, *, field: str = "password", observe_seconds: float = 15,
                        image_path: str | Path | None = None) -> dict[str, Any]:
        """Inspect a blank secure keypad without entering digits or submitting.

        An optional image_path saves only the keypad image. Diagnosis does not
        change the client's authentication pause or confirm an account query.
        """
        with self._operation():
            from .keypad_probe import inspect_keypad

            return inspect_keypad(self.options, field=field, observe_seconds=observe_seconds,
                                  image_path=image_path)

    def prepare_profile(self, *, wait_for_user: Callable[[], None] | None = None,
                        observe_seconds: float = 15, include_alert_text: bool = False) -> dict[str, Any]:
        """Keep a persistent GUI profile open until the user finishes setup.

        This never changes the client's authentication pause. Completion means
        the manual wait ended, not that a permission or account query succeeded.
        """
        with self._operation():
            return prepare_browser_profile(self.options, wait_for_user=wait_for_user,
                                           observe_seconds=observe_seconds,
                                           include_alert_text=include_alert_text)

    def get_snapshot(self, bank_num: str, birthday: str, password: str,
                     days: int | None = None, *, start_date: date | None = None,
                     end_date: date | None = None, alias: str = "ibk") -> Snapshot:
        with self._operation():
            if self._auth_paused:
                raise AuthenticationPaused("인증 또는 응답 확인 실패로 일시정지했습니다. 본인 확인 후 resume_auth()를 호출하세요.")
            credentials = personal_credentials(bank_num, birthday, password, alias)
            start, end = resolve_period(datetime.now(KST).date(), days,
                                        start_date=start_date, end_date=end_date)
            try:
                snapshot = collect_snapshot(self.options, credentials, start, end)
            except (AuthenticationError, QueryUnconfirmed):
                self._auth_paused = True
                raise
            # Validate again at the public boundary so future adapter changes
            # cannot accidentally return a partial/out-of-period snapshot.
            validate_snapshot(snapshot)
            if snapshot.alias != credentials.alias or snapshot.start != start or snapshot.end != end:
                from .errors import IncompleteResult
                raise IncompleteResult("수집 결과가 요청한 계좌 별칭 또는 조회기간과 일치하지 않습니다.")
            return snapshot

    def get_transactions(self, bank_num: str, birthday: str, password: str,
                         days: int | None = None, *, start_date: date | None = None,
                         end_date: date | None = None, alias: str = "ibk") -> list[TransactionDict]:
        """Return newest-first rows; tied/identical transactions remain intact."""
        return _transaction_rows(self.get_snapshot(bank_num, birthday, password, days,
                                                   start_date=start_date, end_date=end_date, alias=alias))


def get_snapshot(bank_num: str, birthday: str, password: str, days: int | None = None, *,
                 start_date: date | None = None, end_date: date | None = None, alias: str = "ibk",
                 headless: bool = False, profile_dir: str | Path | None = None, timeout: float = 45,
                 chrome_binary: str | None = None, driver_path: str | None = None,
                 max_pages: int = 100, virtual_keypad: bool = False) -> Snapshot:
    """Collect a verified snapshot without saving credentials or transactions.

    This convenience function creates a fresh client. Repeated applications
    should retain an IBKClient to benefit from its authentication pause state.
    """
    return IBKClient(headless=headless, profile_dir=profile_dir, timeout=timeout,
                     chrome_binary=chrome_binary, driver_path=driver_path, max_pages=max_pages,
                     virtual_keypad=virtual_keypad).get_snapshot(
                         bank_num, birthday, password, days, start_date=start_date,
                         end_date=end_date, alias=alias)


def get_transactions(bank_num: str, birthday: str, password: str, days: int | None = None,
                     **kwargs: Any) -> list[TransactionDict]:
    """Return the existing library's dictionary format, ordered newest-first.

    `date` is a naive Korean datetime for compatibility. Use get_snapshot() for
    aware timestamps and a separately observed current balance. Unknown balances
    stay None and no duplicate bank rows are removed.
    """
    return _transaction_rows(get_snapshot(bank_num, birthday, password, days, **kwargs))


def diagnose(*, headless: bool = False, profile_dir: str | Path | None = None,
             timeout: float = 45, chrome_binary: str | None = None,
             driver_path: str | None = None, observe_seconds: float = 15,
             include_alert_text: bool = False) -> dict[str, Any]:
    """Check entry-page readiness only; a visible form is not a successful login.

    include_alert_text=True reveals bounded, unredacted bank notice text. This
    function never accepts account credentials or submits an account query.
    """
    return IBKClient(headless=headless, profile_dir=profile_dir, timeout=timeout,
                     chrome_binary=chrome_binary, driver_path=driver_path).diagnose(
                         observe_seconds=observe_seconds, include_alert_text=include_alert_text)


def diagnose_keypad(*, headless: bool = False, profile_dir: str | Path | None = None,
                    timeout: float = 45, chrome_binary: str | None = None,
                    driver_path: str | None = None, field: str = "password",
                    observe_seconds: float = 15, image_path: str | Path | None = None) -> dict[str, Any]:
    """Inspect an empty password/birthday keypad without account credentials.

    image_path optionally saves the keypad image for local inspection. A
    recognized keypad does not mean an account query or login has succeeded.
    """
    return IBKClient(headless=headless, profile_dir=profile_dir, timeout=timeout,
                     chrome_binary=chrome_binary, driver_path=driver_path).diagnose_keypad(
                         field=field, observe_seconds=observe_seconds, image_path=image_path)


def prepare_profile(profile_dir: str | Path, *, wait_for_user: Callable[[], None] | None = None,
                    timeout: float = 45, chrome_binary: str | None = None,
                    driver_path: str | None = None, observe_seconds: float = 15,
                    include_alert_text: bool = False) -> dict[str, Any]:
    """Open a dedicated GUI profile for manual setup, then diagnose it.

    Without a callback, an interactive terminal waits for Enter. No account
    credentials are accepted or submitted by the library. Reuse profile_dir in
    later calls; manual_step_completed does not mean permission was granted.
    """
    return IBKClient(headless=False, profile_dir=profile_dir, timeout=timeout,
                     chrome_binary=chrome_binary, driver_path=driver_path).prepare_profile(
                         wait_for_user=wait_for_user, observe_seconds=observe_seconds,
                         include_alert_text=include_alert_text)
