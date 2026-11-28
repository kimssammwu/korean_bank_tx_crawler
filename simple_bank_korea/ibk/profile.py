"""Keep a dedicated GUI profile open for the user's manual browser setup.

Only the user changes browser permissions or handles bank notices. This module
does not receive account credentials, grant permissions, or expose a WebDriver
to the waiting callback.
"""
from __future__ import annotations

import math
import sys
from datetime import datetime
from typing import Any, Callable

from .browser import BrowserOptions, _navigate, open_browser, probe_page, validate_options
from .errors import (AuthenticationError, BankNotice, ConfigurationError, IBKError,
                     SecurityProgramRequired)
from .models import KST


def _terminal_wait() -> None:
    print(
        "열린 IBK 화면에서 Chrome 권한 요청과 공식 보안프로그램 안내를 직접 확인하세요.\n"
        "계좌번호·생년월일·비밀번호는 입력하지 마세요.\n"
        "처리를 마치면 이 터미널에서 Enter를 누르세요. 창은 그때까지 유지됩니다: ",
        end="", file=sys.stderr, flush=True,
    )
    input()


def prepare_profile(options: BrowserOptions, *, wait_for_user: Callable[[], None] | None = None,
                    observe_seconds: float = 15, include_alert_text: bool = False) -> dict[str, Any]:
    """Wait for manual setup, then inspect the entry page in the same profile.

    ``manual_step_completed`` means the wait returned; it does not prove that any
    permission was granted or that the bank Agent works. ``credentials_submitted``
    describes this library's actions, not actions a person takes in the GUI.
    """
    validate_options(options)
    if options.profile_dir is None:
        raise ConfigurationError("프로필 준비에는 지속적으로 사용할 profile_dir를 지정하세요.")
    if isinstance(options.profile_dir, str) and not options.profile_dir.strip():
        raise ConfigurationError("profile_dir는 비어 있지 않은 전용 프로필 경로여야 합니다.")
    if options.headless:
        raise ConfigurationError("프로필 준비는 headless=False인 GUI 브라우저에서 실행하세요.")
    if (type(observe_seconds) not in (int, float) or not math.isfinite(observe_seconds)
            or not 1 <= observe_seconds <= 60):
        raise ConfigurationError("관찰 시간은 1~60초 사이여야 합니다.")
    if type(include_alert_text) is not bool:
        raise ConfigurationError("include_alert_text는 bool이어야 합니다.")
    if wait_for_user is not None and not callable(wait_for_user):
        raise ConfigurationError("wait_for_user는 인자 없는 호출 가능 객체여야 합니다.")
    if wait_for_user is None:
        if sys.stdin is None or not sys.stdin.isatty():
            raise ConfigurationError("프로필 준비는 대화형 터미널에서 실행하거나 wait_for_user 콜백을 지정하세요.")
        wait_for_user = _terminal_wait

    version, stage = "unknown", "browser_start"
    manual_step_completed = False
    try:
        with open_browser(options) as driver:
            version = driver.capabilities.get("browserVersion", "unknown")
            stage = "navigation"
            try:
                _navigate(driver, include_alert_text=include_alert_text)
            except (BankNotice, SecurityProgramRequired, AuthenticationError):
                # The user must be able to read and handle the initial notice.
                # Other startup/navigation failures do not enter manual setup.
                pass
            stage = "manual_setup"
            try:
                wait_for_user()
            except EOFError:
                raise ConfigurationError("사용자 완료 입력을 받지 못해 프로필 준비를 중단했습니다.") from None
            except ConfigurationError:
                raise
            except Exception:
                raise ConfigurationError("사용자 대기 콜백이 실패하여 프로필 준비를 중단했습니다.") from None
            manual_step_completed = True
            # The original Agent check may have expired while the user acted.
            # Re-enter once, without dismissing notices or retrying credentials.
            stage = "navigation"
            _navigate(driver, include_alert_text=include_alert_text)
            stage = "probe"
            result = probe_page(driver, seconds=observe_seconds, include_alert_text=include_alert_text)
    except ConfigurationError:
        raise
    except IBKError as error:
        result = {"fields": [], "readonly_fields": [], **error.diagnostic()}

    return {
        "browser_permissions": {"loopback-network": "unknown", "local-network": "unknown"},
        **result,
        "scope": "entry_page_only",
        "credentials_submitted": False,
        "stage": result.get("stage", stage),
        "browser_version": version,
        "checked_at": datetime.now(KST).isoformat(),
        "headless": False,
        "profile_mode": "persistent",
        "manual_step_completed": manual_step_completed,
    }
