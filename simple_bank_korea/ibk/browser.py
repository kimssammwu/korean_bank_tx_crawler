"""Selenium adapter. No security checks or bank-side scripts are disabled.

The live success-page layout remains unverified. Unknown or partial results
must fail closed instead of being written as a successful empty statement.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from ._credentials import Credentials
from .errors import (AuthenticationError, BankNotice, BankUnavailable, BrowserInteractionError, BrowserPermissionRequired, ConfigurationError,
                     IBKError, IncompleteResult, ParseError, QueryUnconfirmed, SecurityProgramRequired,
                     _query_failure_cause, _safe_result_view)
from .models import KST, Snapshot
from .validation import validate_snapshot

QUICK_URL = "https://mybank.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp"
ALLOWED_HOSTS = {"mybank.ibk.co.kr", "kiup.ibk.co.kr"}
FIELD_NAMES = {"account": "in_cus_acn", "password": "acnt_pwd", "birthday": "rnno"}
PERMISSION_NAMES = ("loopback-network", "local-network")
PERMISSION_STATES = {"granted", "prompt", "denied", "unsupported", "unknown"}
_WEBDRIVER_ERRORS = frozenset({
    "ElementClickInterceptedException", "ElementNotInteractableException", "InvalidElementStateException",
    "StaleElementReferenceException", "NoSuchElementException", "InvalidSessionIdException",
    "NoSuchWindowException", "NoSuchFrameException", "TimeoutException", "JavascriptException",
    "SessionNotCreatedException", "NoSuchDriverException", "InvalidArgumentException",
    "InvalidSelectorException", "MoveTargetOutOfBoundsException", "WebDriverException",
})


@dataclass(frozen=True)
class BrowserOptions:
    profile_dir: Path | None = None
    headless: bool = False
    timeout: float = 45.0
    binary: str | None = None
    driver_path: str | None = None
    max_pages: int = 100
    virtual_keypad: bool = False


def validate_options(options: BrowserOptions) -> None:
    if type(options.headless) is not bool:
        raise ConfigurationError("headless는 bool이어야 합니다.")
    if type(options.virtual_keypad) is not bool:
        raise ConfigurationError("virtual_keypad는 bool이어야 합니다.")
    if (type(options.timeout) not in (int, float) or not math.isfinite(options.timeout)
            or not 1 <= options.timeout <= 180):
        raise ConfigurationError("제한시간은 1~180초 사이의 유한한 숫자여야 합니다.")
    if type(options.max_pages) is not int or not 1 <= options.max_pages <= 100:
        raise ConfigurationError("max_pages는 첫 페이지를 포함하여 1~100 사이의 정수여야 합니다.")
    for path in (options.binary, options.driver_path):
        if path is not None and (not isinstance(path, str) or not path.strip() or "\x00" in path):
            raise ConfigurationError("브라우저·드라이버 경로는 비어 있지 않은 문자열이어야 합니다.")


def _private_profile(path: Path) -> Path:
    try:
        path = Path(path).expanduser().absolute()
        if path.is_symlink():
            raise ConfigurationError("조회 전용 프로필에 심볼릭 링크를 사용할 수 없습니다.")
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
        info = path.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise ConfigurationError("조회 전용 프로필 디렉터리가 필요합니다.")
        if os.name == "posix" and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise ConfigurationError("조회 프로필은 사용자 소유·권한 700인 전용 디렉터리여야 합니다.")
        return path
    except (OSError, TypeError, ValueError):
        raise ConfigurationError("조회 전용 브라우저 프로필을 준비하지 못했습니다.") from None


def classify_location(url: str, visible_text: str = "") -> str:
    location = urlsplit(url)
    if location.hostname not in ALLOWED_HOSTS or location.scheme != "https":
        return "unexpected_location"
    if "/common/install" in location.path or "프로그램 통합설치" in visible_text:
        return "security_program_required"
    return "bank_page"


@contextmanager
def open_browser(options: BrowserOptions):
    validate_options(options)
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.service import Service
    except ImportError:
        raise ConfigurationError("Selenium이 필요합니다. 프로젝트를 가상환경에 설치하세요.") from None
    temporary_profile = tempfile.TemporaryDirectory(prefix="ibk-query-", ignore_cleanup_errors=True) if options.profile_dir is None else None
    try:
        profile = _private_profile(Path(temporary_profile.name) if temporary_profile else options.profile_dir)
    except BaseException:
        if temporary_profile:
            temporary_profile.cleanup()
        raise
    chrome_options = webdriver.ChromeOptions()
    chrome_options.add_argument("--user-data-dir=" + str(profile))
    chrome_options.add_argument("--window-size=1280,900")
    # Preserve unexpected notices instead of letting WebDriver accept/dismiss
    # one automatically before we can classify it.
    chrome_options.set_capability("unhandledPromptBehavior", "ignore")
    if options.headless:
        chrome_options.add_argument("--headless=new")
    if options.binary:
        chrome_options.binary_location = options.binary
    driver = None
    try:
        with _browser_step(None, "browser_start"):
            service = Service(executable_path=options.driver_path) if options.driver_path else Service()
            driver = webdriver.Chrome(service=service, options=chrome_options)
            driver.set_page_load_timeout(options.timeout)
            driver.set_script_timeout(min(5.0, options.timeout))
        # A failure thrown through yield belongs to the caller's operation,
        # not Chrome startup. Keep a sanitized fallback for unhandled paths.
        with _browser_step(driver, "browser_session"):
            yield driver
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        if temporary_profile:
            temporary_profile.cleanup()


def _webdriver_error_name(error: Exception) -> str:
    from selenium.common.exceptions import WebDriverException
    if isinstance(error, WebDriverException):
        name = type(error).__name__
        return name if name in _WEBDRIVER_ERRORS else "WebDriverException"
    return "UnexpectedError"


def _field_state(field) -> dict[str, bool | None]:
    """Best-effort flags only. Never read values, text, HTML, or attributes other than readonly."""
    result: dict[str, bool | None] = {"displayed": None, "enabled": None, "readonly": None}
    checks = {
        "displayed": field.is_displayed,
        "enabled": field.is_enabled,
        "readonly": lambda: field.get_attribute("readonly") is not None,
    }
    for name, check in checks.items():
        try:
            value = check()
            result[name] = value if type(value) is bool else None
        except Exception:
            # A stale element/session or a newly appeared alert must not hide
            # the original failed operation or be guessed to mean False.
            pass
    return result


@contextmanager
def _browser_step(driver, stage: str, *, field=None):
    """Attach a fixed operation name without publishing WebDriver error payloads."""
    from selenium.common.exceptions import UnexpectedAlertPresentException
    try:
        yield
    except IBKError as error:
        if error.stage is None:
            error.stage = stage
        raise
    except UnexpectedAlertPresentException as error:
        raise _alert_error(_unexpected_alert_text(driver, error), stage=stage) from None
    except Exception as error:
        kind = _webdriver_error_name(error)
        state = _field_state(field) if field is not None else None
        raise BrowserInteractionError(
            f"브라우저 작업에 실패했습니다 (단계: {stage}, 오류: {kind}). error.diagnostic()으로 상태를 확인하세요.",
            stage=stage, webdriver_error=kind, field_state=state,
        ) from None


def _require_editable(field, stage: str) -> None:
    # These checks deliberately propagate WebDriver errors to _browser_step;
    # only the optional diagnostic snapshot above is best-effort.
    state = {"displayed": field.is_displayed(), "enabled": field.is_enabled(),
             "readonly": field.get_attribute("readonly") is not None}
    if state != {"displayed": True, "enabled": True, "readonly": False}:
        raise BrowserInteractionError(
            f"입력란이 일반 키보드로 입력할 수 있는 상태가 아닙니다 (단계: {stage}). 보안 입력기 상태를 확인하세요.",
            stage=stage, field_state=state,
        )


def _fill_field(driver, label: str, value: str, *, virtual_keypad: bool = False, timeout: float = 45) -> None:
    prefix = "input." + label
    use_keypad = virtual_keypad and label in {"password", "birthday"}
    with _browser_step(driver, prefix + ".locate"):
        _ensure_bank_page(driver)
        field = _find_field(driver, FIELD_NAMES[label])
    with _browser_step(driver, prefix + ".inspect", field=field):
        if use_keypad and field.is_displayed() and not field.is_enabled():
            # A security keypad may already be open. The adapter verifies the
            # associated visible panel and an empty field before any key click.
            from .keypad import fill_keypad
            fill_keypad(driver, FIELD_NAMES[label], value, timeout=timeout)
            return
        if not (use_keypad and field.is_displayed() and field.is_enabled()):
            _require_editable(field, prefix + ".inspect")
    with _browser_step(driver, prefix + ".focus", field=field):
        field.click()
    # A focus handler can replace the element or activate a security keypad.
    # Re-find once and inspect its current state; do not change that state.
    with _browser_step(driver, prefix + ".refind"):
        _ensure_bank_page(driver)
        field = _find_field(driver, FIELD_NAMES[label])
    with _browser_step(driver, prefix + ".inspect_after_focus", field=field):
        if use_keypad and (not field.is_enabled() or field.get_attribute("readonly") is not None):
            from .keypad import fill_keypad
            fill_keypad(driver, FIELD_NAMES[label], value, timeout=timeout)
            return
        _require_editable(field, prefix + ".inspect_after_focus")
    with _browser_step(driver, prefix + ".clear", field=field):
        field.clear()
    with _browser_step(driver, prefix + ".inspect_after_clear", field=field):
        _require_editable(field, prefix + ".inspect_after_clear")
    with _browser_step(driver, prefix + ".type", field=field):
        field.send_keys(value)  # Never retry: an error may follow a partial input.


def _alert_error(text: str | None, *, include_alert_text: bool = False, stage: str | None = None) -> IBKError:
    """Classify notice text without placing it in exception args or tracebacks."""
    text = text if isinstance(text, str) else ""
    compact = re.sub(r"\s+", "", text)
    # Match explicit missing/required Agent notices, not User-Agent metadata or
    # completed installation/removal notices. The wording does not name a product.
    agent_install_required = re.search(
        r"(?<![a-z0-9_-])(?:agent|에이전트)(?:가|이|는|은|를|을)?"
        r"(?:설치되어있지않습니다|설치되지않았습니다|설치가필요합니다|설치해야합니다|설치해주(?:세요|십시오))",
        compact, re.IGNORECASE,
    )
    if (re.search(r"(비밀번호|생년월일|주민|계좌).{0,35}(오류|다릅니다|불일치|틀렸|잘못|일치하지|올바르지)", compact)
            or any(term in compact for term in ("본인확인에실패", "인증에실패", "인증오류"))):
        kind, error_type = "authentication", AuthenticationError
        message = "은행에서 인증 관련 안내를 표시했습니다. 원인을 확인하기 전 자동 재시도를 중단하세요."
    elif any(word in compact.lower() for word in ("지원하지않는운영체제", "지원되지않는운영체제", "지원하지않는브라우저", "지원되지않는브라우저", "브라우저를지원하지", "운영체제를지원하지", "unsupportedbrowser", "unsupportedoperatingsystem")):
        kind, error_type = "unsupported_environment", BankNotice
        message = "은행에서 지원 환경 관련 안내를 표시했습니다. 인증 없는 diagnose()로 내용을 확인하세요."
    elif (agent_install_required or
          any(word in compact.lower() for word in ("프로그램설치", "프로그램을설치", "보안프로그램", "nprotect", "veraport", "ipinside", "touchen"))):
        kind, error_type = "security_program", SecurityProgramRequired
        message = "은행에서 보안프로그램 관련 안내를 표시했습니다. 공식 설치·실행 환경을 확인하세요."
    elif any(word in compact for word in ("서비스점검", "시스템점검", "점검시간", "점검중")):
        kind, error_type = "maintenance", BankNotice
        message = "은행에서 점검 관련 안내를 표시했습니다. 인증 없는 diagnose()로 내용을 확인하세요."
    else:
        kind, error_type = "unknown", BankNotice
        message = "은행 안내창이 표시됐습니다. diagnose(include_alert_text=True)로 인증 없이 내용을 확인하세요."
    alert = {"kind": kind, "id": hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:12]}
    if include_alert_text is True:
        # Only credential-free diagnosis requests this. The text may still
        # contain personal information: this is opt-in, not claimed redaction.
        alert["text"] = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)[:2000]
    return error_type(message, alert=alert, stage=stage)


def _unexpected_alert_text(driver, error) -> str | None:
    """Use preserved exception text, or read a remaining notice once if absent."""
    from selenium.common.exceptions import UnexpectedAlertPresentException, WebDriverException
    if isinstance(error.alert_text, str) and error.alert_text:
        return error.alert_text
    if driver is None:
        return None
    try:
        return driver.switch_to.alert.text
    except UnexpectedAlertPresentException as followup:
        return followup.alert_text
    except WebDriverException:
        return None


def _check_alert(driver, *, include_alert_text: bool = False) -> None:
    from selenium.common.exceptions import NoAlertPresentException, UnexpectedAlertPresentException
    try:
        text = driver.switch_to.alert.text
    except NoAlertPresentException:
        return
    except UnexpectedAlertPresentException as error:
        text = _unexpected_alert_text(driver, error)
    raise _alert_error(text, include_alert_text=include_alert_text) from None


def _ensure_bank_page(driver, *, include_alert_text: bool = False) -> None:
    _check_alert(driver, include_alert_text=include_alert_text)
    body = driver.find_elements("tag name", "body")
    text = body[0].text if body else ""
    state = classify_location(driver.current_url, text)
    if state == "security_program_required":
        raise SecurityProgramRequired("IBK 보안프로그램 설치 페이지로 이동했습니다.")
    if state != "bank_page":
        raise BankUnavailable("예상한 IBK HTTPS 페이지에 도달하지 못했습니다.")


def _find_field(driver, name: str):
    candidates = driver.find_elements("id", name)
    if not candidates:
        candidates = driver.find_elements("name", name)
    visible = [element for element in candidates if element.is_displayed()]
    if len(visible) != 1:
        raise ParseError("조회 입력란을 정확히 식별하지 못했습니다.")
    return visible[0]


def _browser_permissions(driver) -> dict[str, str]:
    """Read permission states only, without requesting access or contacting agents.

    The caller must have checked the IBK HTTPS document first. Only modern names
    are queried: the legacy combined name can crash older Chromium renderers.
    """
    from selenium.common.exceptions import UnexpectedAlertPresentException, WebDriverException
    unknown = {name: "unknown" for name in PERMISSION_NAMES}
    try:
        result = driver.execute_async_script("""
          const done = arguments[arguments.length - 1];
          const names = ['loopback-network', 'local-network'];
          const result = Object.fromEntries(names.map(name => [name, 'unknown']));
          if (!navigator.permissions || typeof navigator.permissions.query !== 'function') {
            done(Object.fromEntries(names.map(name => [name, 'unsupported'])));
            return;
          }
          let finished = false;
          const finish = () => {
            if (!finished) { finished = true; done(result); }
          };
          const timer = setTimeout(finish, 1500);
          Promise.all(names.map(async name => {
            try {
              result[name] = (await navigator.permissions.query({name})).state;
            } catch (error) {
              result[name] = error && error.name === 'TypeError' ? 'unsupported' : 'unknown';
            }
          })).then(() => { clearTimeout(timer); finish(); },
                  () => { clearTimeout(timer); finish(); });
        """)
    except UnexpectedAlertPresentException:
        raise
    except WebDriverException:
        return unknown
    if not isinstance(result, dict):
        return unknown
    return {name: result.get(name) if isinstance(result.get(name), str)
            and result[name] in PERMISSION_STATES else "unknown" for name in PERMISSION_NAMES}


def _require_loopback_permission(probe: dict) -> None:
    permissions = probe.get("browser_permissions")
    if not isinstance(permissions, dict):
        permissions = {}
    states = {name: permissions.get(name) if isinstance(permissions.get(name), str)
              and permissions[name] in PERMISSION_STATES else "unknown" for name in PERMISSION_NAMES}
    if states["loopback-network"] == "granted":
        return
    if states["loopback-network"] in {"unsupported", "unknown"}:
        message = "Chrome의 기기 내 서비스 접근 권한 상태를 확인하지 못했습니다. 지원되는 Chrome과 전용 프로필로 진단하세요."
    else:
        message = "Chrome의 기기 내 서비스 접근 권한이 허용되지 않았습니다. 전용 프로필에서 prepare_profile()로 권한을 확인하세요."
    raise BrowserPermissionRequired(message, browser_permissions=states)


def probe_page(driver, *, seconds: float = 15, clock: Callable[[], float] = time.monotonic,
               sleep: Callable[[float], None] = time.sleep, include_alert_text: bool = False) -> dict:
    """Observe long enough to detect delayed install redirects; never authenticate."""
    from selenium.common.exceptions import UnexpectedAlertPresentException
    if type(include_alert_text) is not bool:
        raise ConfigurationError("include_alert_text는 bool이어야 합니다.")
    deadline = clock() + seconds
    latest = {"scope": "entry_page_only", "status": "not_ready", "fields": [], "readonly_fields": [],
              "browser_permissions": {name: "unknown" for name in PERMISSION_NAMES}}
    while True:
        try:
            _ensure_bank_page(driver, include_alert_text=include_alert_text)
            fields, readonly = [], []
            for label, name in FIELD_NAMES.items():
                try:
                    element = _find_field(driver, name)
                except ParseError:
                    continue
                if element.is_enabled():
                    fields.append(label)
                if element.get_attribute("readonly") is not None:
                    readonly.append(label)
            permissions = _browser_permissions(driver)
        except SecurityProgramRequired as error:
            return {**latest, **error.diagnostic(), "stage": "probe", "fields": [], "readonly_fields": [],
                    "browser_permissions": {name: "unknown" for name in PERMISSION_NAMES}}
        except UnexpectedAlertPresentException as error:
            raise _alert_error(_unexpected_alert_text(driver, error), include_alert_text=include_alert_text, stage="probe") from None
        except IBKError as error:
            error.stage = "probe"
            raise
        latest = {**latest, "status": "form_visible" if len(fields) == 3 else "not_ready",
                  "fields": fields, "readonly_fields": readonly, "browser_permissions": permissions}
        if clock() >= deadline:
            return latest
        sleep(min(0.5, max(0, deadline - clock())))


def _navigate(driver, *, include_alert_text: bool = False) -> None:
    from selenium.common.exceptions import UnexpectedAlertPresentException
    try:
        driver.get(QUICK_URL)
    except UnexpectedAlertPresentException as error:
        raise _alert_error(_unexpected_alert_text(driver, error), include_alert_text=include_alert_text, stage="navigation") from None


def doctor(options: BrowserOptions, *, observe_seconds: float = 15, include_alert_text: bool = False) -> dict:
    if type(observe_seconds) not in (int, float) or not math.isfinite(observe_seconds) or not 1 <= observe_seconds <= 60:
        raise ConfigurationError("관찰 시간은 1~60초 사이여야 합니다.")
    if type(include_alert_text) is not bool:
        raise ConfigurationError("include_alert_text는 bool이어야 합니다.")
    validate_options(options)
    version, stage = "unknown", "browser_start"
    try:
        with open_browser(options) as driver:
            version = driver.capabilities.get("browserVersion", "unknown")
            stage = "navigation"
            _navigate(driver, include_alert_text=include_alert_text)
            stage = "probe"
            result = probe_page(driver, seconds=observe_seconds, include_alert_text=include_alert_text)
    except ConfigurationError:
        raise
    except IBKError as error:
        result = {"fields": [], "readonly_fields": [], **error.diagnostic()}
    return {"browser_permissions": {name: "unknown" for name in PERMISSION_NAMES},
            **result, "scope": "entry_page_only", "credentials_submitted": False,
            "stage": result.get("stage", stage), "browser_version": version,
            "checked_at": datetime.now(KST).isoformat(), "headless": options.headless,
            "profile_mode": "persistent" if options.profile_dir is not None else "temporary"}


def _select_date(driver, prefix: str, value: date) -> None:
    from selenium.webdriver.support.ui import Select
    for suffix, number in (("yy", value.year), ("mm", value.month), ("dd", value.day)):
        element = _find_field(driver, prefix + "_" + suffix)
        if element.tag_name.lower() != "select":
            raise ParseError("예상한 조회기간 선택 요소가 아닙니다.")
        selector = Select(element)
        matches = [o for o in selector.options if re.fullmatch(r"\s*0*" + str(number) + r"\s*", o.text)]
        if len(matches) != 1:
            raise ParseError("조회기간을 화면의 선택지에서 지정하지 못했습니다.")
        selector.select_by_visible_text(matches[0].text)


def _choose_all_transactions(driver) -> None:
    candidates = [e for e in driver.find_elements("css selector", "input[type='radio']")
                  if e.is_displayed() and "전체내역" in (e.accessible_name or "")]
    if len(candidates) != 1:
        raise ParseError("전체 거래내역 선택 요소를 식별하지 못했습니다.")
    if not candidates[0].is_selected():
        candidates[0].click()


def _result_snapshot(driver) -> tuple[str, dict]:
    # Keep result metadata, pager semantics and alert roles together. Remove
    # form values and CSS-hidden nodes in an in-memory clone, never the live DOM.
    # Structural flags are captured in the same operation as the parsed HTML;
    # they contain no page text, field values, amounts, URLs or raw markup.
    snapshot = driver.execute_script("""
      const visible = e => !!(e.getClientRects().length) &&
        getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
      const cssShown = e => {
        for (let node = e; node && node.nodeType === 1; node = node.parentElement) {
          const style = getComputedStyle(node);
          if (node.hidden || node.getAttribute('aria-hidden') === 'true' ||
              style.display === 'none' || style.visibility === 'hidden') return false;
        }
        return true;
      };
      const shown = selector => Array.from(document.querySelectorAll(selector)).filter(visible);
      const bounded = count => Math.min(100000, count);
      const label = button => (button.getAttribute('aria-label') || button.getAttribute('title') ||
        button.textContent || '').trim().toLowerCase();
      const canvases = shown('canvas');
      const fallbackTables = canvases.flatMap(canvas => Array.from(canvas.querySelectorAll('table')));
      const nextButtons = fallbackTables.flatMap(table => Array.from(table.querySelectorAll('tfoot button')))
        .filter(button => label(button) === 'next page');
      // Only the known result grid's accessibility table bypasses the layout
      // box filter. Other hidden tables and every form input stay excluded.
      const preserve = new Set();
      const gridCanvases = shown('#result_area #grid_area canvas').filter(cssShown);
      if (gridCanvases.length === 1) {
        for (const table of gridCanvases[0].querySelectorAll('table')) {
          const buttons = Array.from(table.querySelectorAll('tfoot button'));
          if (buttons.length === 2 && buttons.filter(b => label(b) === 'prev page').length === 1 &&
              buttons.filter(b => label(b) === 'next page').length === 1) {
            preserve.add(table);
            for (const child of table.querySelectorAll('*')) preserve.add(child);
          }
        }
      }
      const one = selector => {
        const elements = document.querySelectorAll(selector);
        return elements.length === 1 ? elements[0] : null;
      };
      const result = one('#result_area');
      const form = result && result.closest('form');
      const query = one('#btn_def'), continuation = one('#btn_def2');
      const loading = shown('.loading').length > 0;
      const view = {
        result_visible: shown('#result_area').length > 0,
        grid_visible: shown('#grid_area').length > 0,
        empty_visible: shown('#no_data').length > 0,
        notice_visible: shown('#ibk_layer_alert, #ibk_layer_err_pop, #n_attention, #n_attentionPop1, #n_attention2').length > 0,
        table_count: bounded(shown('table').length),
        canvas_count: bounded(canvases.length),
        canvas_table_count: bounded(fallbackTables.length),
        canvas_row_count: bounded(fallbackTables.reduce((count, table) => count + table.querySelectorAll('tbody tr').length, 0)),
        canvas_next_present: nextButtons.length > 0,
        canvas_next_enabled: nextButtons.some(button => !button.disabled && button.getAttribute('aria-disabled') !== 'true'),
        query_ready: !!query && visible(query) && cssShown(query) && !loading,
        continuation_ready: !!continuation && cssShown(continuation) && !loading
      };
      // These two named pagination controls contain no credentials. Never read
      // arbitrary form values, the continuation token, or a grid provider.
      const more = one('input#W_SRVR_DATA_DLPR_EN[type="hidden"]');
      if (form && more && more.form === form && (more.value === 'Y' || more.value === 'N')) {
        view.server_has_more = more.value === 'Y';
      }
      const pageIndex = one('input#pageIndex[type="hidden"]');
      if (form && pageIndex && pageIndex.form === form && /^[1-9][0-9]{0,5}$/.test(pageIndex.value) &&
          Number(pageIndex.value) <= 100000) view.server_page = Number(pageIndex.value);
      const clone = document.body.cloneNode(true);
      const original = Array.from(document.body.querySelectorAll('*'));
      const copied = Array.from(clone.querySelectorAll('*'));
      const omit = new Set(['INPUT','SELECT','TEXTAREA','SCRIPT','STYLE','IFRAME','FRAME','OBJECT','EMBED']);
      for (let i = original.length - 1; i >= 0; i--) {
        if (omit.has(original[i].tagName) ||
            (!visible(original[i]) && !(preserve.has(original[i]) && cssShown(original[i])))) copied[i].remove();
      }
      return {html: clone.outerHTML, view};
    """)
    if type(snapshot) is not dict or type(snapshot.get("html")) is not str:
        raise BrowserInteractionError("조회 결과 화면을 읽는 중 예상한 응답을 받지 못했습니다.")
    return snapshot["html"], _safe_result_view(snapshot.get("view"))


def validate_page_context(page, credentials: Credentials, start: date, end: date) -> None:
    if page.account_number is None:
        raise IncompleteResult("결과의 계좌번호를 확인하지 못했습니다.")
    digits = re.sub(r"[\s-]", "", page.account_number)
    if digits != credentials.account:
        raise IncompleteResult("조회 결과의 계좌번호를 정확히 대조하지 못했습니다.")
    if page.period_start != start or page.period_end != end:
        raise IncompleteResult("결과에 표시된 조회기간이 요청 기간과 일치하지 않습니다.")


def _signature(page) -> tuple:
    return tuple((tx.date.isoformat(), tx.amount, tx.balance, tx.transaction_by, tx.time_precision)
                 for tx in page.transactions)


def _read_result(driver, credentials: Credentials, start: date, end: date,
                 timeout: float, previous: tuple | None = None, *, with_view: bool = False,
                 previous_grid: tuple[int, ...] | None = None):
    from .parser import parse_page
    deadline = time.monotonic() + timeout
    last_error = None
    last_view = None
    while time.monotonic() < deadline:
        with _browser_step(driver, "result.read"):
            _ensure_bank_page(driver)
        result_view = None
        try:
            with _browser_step(driver, "result.read"):
                html, result_view = _result_snapshot(driver)
            last_view = result_view
            with _browser_step(driver, "result.parse"):
                page = parse_page(html)
            with _browser_step(driver, "result.context"):
                validate_page_context(page, credentials, start, end)
            with _browser_step(driver, "result.completion"):
                if page.realgrid is not None:
                    _require_realgrid_ready(page, result_view)
                elif previous_grid is not None:
                    raise IncompleteResult("거래내역 접근성 표의 구조가 조회 도중 변경됐습니다.")
            changed = (page.realgrid.row_indices != previous_grid if previous_grid is not None
                       else previous is None or _signature(page) != previous)
            if changed:
                return (page, result_view) if with_view else page
            # A valid but unchanged page supersedes an earlier transient parse
            # failure. The eventual timeout must describe this current state.
            last_error = None
        except (ParseError, IncompleteResult) as error:
            error._result_view = result_view
            last_error = error
        time.sleep(0.5)
    if last_error:
        raise last_error
    error = IncompleteResult("조회 결과 또는 페이지 변경을 확인하지 못했습니다.", stage="result.wait")
    error._result_view = last_view
    raise error


def _require_realgrid_ready(page, view: dict) -> None:
    if view.get("query_ready") is not True or view.get("continuation_ready") is not True:
        raise IncompleteResult("거래내역 화면의 로딩 완료를 확인하지 못했습니다.")
    if view.get("notice_visible") is True:
        raise BankNotice("거래내역 결과에 은행 안내가 표시됐습니다.")
    if view.get("server_has_more") is True or page.has_more:
        raise IncompleteResult("은행 서버에 추가 거래내역이 남아 있어 전체 수집을 완료하지 못했습니다.")
    if view.get("server_has_more") is not False or view.get("server_page") != 1:
        raise IncompleteResult("은행 서버의 거래내역 조회 완료 상태를 확인하지 못했습니다.")


def _click_realgrid_page(driver, page, direction: str = "next") -> None:
    """Invoke one local accessibility pager event, without a form submission."""
    if direction not in {"next", "prev"} or page.realgrid is None:
        raise IncompleteResult("거래내역 접근성 표의 페이지 버튼을 확인하지 못했습니다.")
    state = page.realgrid
    enabled = state.next_enabled if direction == "next" else state.previous_enabled
    if not enabled:
        raise IncompleteResult("거래내역 접근성 표의 페이지 버튼을 확인하지 못했습니다.")
    clicked = driver.execute_script("""
      const expected = arguments[0], direction = arguments[1];
      const visible = e => !!e.getClientRects().length && getComputedStyle(e).display !== 'none' &&
        getComputedStyle(e).visibility !== 'hidden';
      const canvases = Array.from(document.querySelectorAll('#result_area #grid_area canvas')).filter(visible);
      if (canvases.length !== 1) return false;
      const tables = canvases[0].querySelectorAll('table');
      if (tables.length !== 1) return false;
      const table = tables[0];
      const ids = Array.from(table.querySelectorAll('tbody > tr'))
        .filter(row => /^[0-9]+$/.test(row.id)).map(row => Number(row.id));
      if (ids.length !== expected.length || ids.some((id, index) => id !== expected[index])) return false;
      const label = button => (button.getAttribute('aria-label') || button.getAttribute('title') ||
        button.textContent || '').trim().toLowerCase();
      const buttons = Array.from(table.querySelectorAll('tfoot button'));
      if (buttons.length !== 2 || buttons.filter(b => label(b) === 'prev page').length !== 1 ||
          buttons.filter(b => label(b) === 'next page').length !== 1) return false;
      const button = buttons.find(b => label(b) === direction + ' page');
      if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true') return false;
      // Legacy buttons have no type and are inside a form. Cancel only their
      // default form-submit action; the normal grid click handler still runs.
      const cancelDefault = event => event.preventDefault();
      button.addEventListener('click', cancelDefault, {capture: true, once: true});
      try { button.click(); }
      finally { button.removeEventListener('click', cancelDefault, true); }
      return true;
    """, list(state.row_indices), direction)
    if clicked is not True:
        raise IncompleteResult("거래내역 접근성 표가 변경되어 페이지 이동을 중단했습니다.")


def _collect_realgrid(driver, credentials: Credentials, start: date, end: date, page, view: dict,
                      *, timeout: float, max_pages: int) -> Snapshot:
    """Enumerate every DOM row from zero to the verified local/server end."""
    first = page
    rows = []
    pages_read = 0

    def incomplete(message):
        error = IncompleteResult(message, stage="result.completion")
        error._result_view = view
        return error

    while True:
        pages_read += 1
        state = page.realgrid
        if state is None:
            raise incomplete("거래내역 접근성 표의 구조가 조회 도중 변경됐습니다.")
        _require_realgrid_ready(page, view)
        if state.previous_enabled != bool(rows):
            raise incomplete("거래내역 접근성 표의 처음부터 수집했는지 확인하지 못했습니다.")
        if (page.account_number, page.period_start, page.period_end, page.current_balance, page.total_count) != (
                first.account_number, first.period_start, first.period_end, first.current_balance, first.total_count):
            raise incomplete("거래내역의 계좌·기간·잔액 또는 총건수가 수집 도중 변경됐습니다.")
        indices = state.row_indices
        if indices != tuple(range(len(rows), len(rows) + len(page.transactions))):
            raise incomplete("거래내역 접근성 표의 행 번호가 연속되지 않습니다.")
        if not indices and (not state.terminal_empty or state.next_enabled):
            raise incomplete("거래내역 접근성 표의 마지막 페이지를 확인하지 못했습니다.")
        rows.extend(page.transactions)
        if not state.next_enabled:
            if first.total_count is not None and first.total_count != len(rows):
                raise incomplete("총 거래 건수와 수집 결과가 일치하지 않습니다.")
            # The count is established by contiguous DOM row indices, the first
            # and last local boundaries, and the server's explicit no-more flag.
            return validate_snapshot(Snapshot(
                alias=credentials.alias, start=start, end=end, observed_at=datetime.now(KST),
                transactions=tuple(replace(row, source_index=i) for i, row in enumerate(rows)),
                current_balance=first.current_balance, complete=True,
                empty_confirmed=not rows and first.empty_confirmed, expected_count=len(rows)))
        if pages_read >= max_pages:
            raise incomplete("페이지 수 제한에 도달해 전체 수집을 완료하지 못했습니다.")
        with _browser_step(driver, "pagination.realgrid.click"):
            _click_realgrid_page(driver, page)
        with _browser_step(driver, "pagination.realgrid.read"):
            page, view = _read_result(driver, credentials, start, end, timeout,
                                      with_view=True, previous_grid=indices)


def _next_page(driver) -> None:
    controls = driver.find_elements("css selector", "a,button,input[type='button']")
    names = {"다음", "다음페이지", "다음 페이지", "다음페이지로 이동", "다음 페이지로 이동"}
    matches = [e for e in controls if e.is_displayed() and e.is_enabled()
               and e.get_attribute("aria-disabled") != "true"
               and (e.accessible_name or "").strip() in names]
    if len(matches) != 1:
        raise IncompleteResult("다음 페이지 이동 방법을 확인하지 못했습니다.")
    matches[0].click()


@dataclass
class _CollectionProgress:
    submission_attempted: bool = False


def collect(driver, credentials: Credentials, start: date, end: date, *, timeout: float = 45,
            max_pages: int = 100, virtual_keypad: bool = False) -> Snapshot:
    progress = _CollectionProgress()
    try:
        with _browser_step(driver, "collection"):
            return _collect(driver, credentials, start, end, timeout=timeout, max_pages=max_pages,
                            virtual_keypad=virtual_keypad, progress=progress)
    except IBKError as error:
        # A click attempt does not establish whether the bank received it.
        # This describes only the library's query-button operation.
        error.submission_attempted = progress.submission_attempted
        raise


def _collect(driver, credentials: Credentials, start: date, end: date, *,
             timeout: float, max_pages: int, virtual_keypad: bool, progress: _CollectionProgress) -> Snapshot:
    validate_options(BrowserOptions(timeout=timeout, max_pages=max_pages, virtual_keypad=virtual_keypad))
    credentials.validate()
    if type(start) is not date or type(end) is not date or end < start:
        raise ConfigurationError("조회 종료일이 시작일보다 이릅니다.")
    with _browser_step(driver, "navigation"):
        _navigate(driver)
    with _browser_step(driver, "probe"):
        probe = probe_page(driver)
    if probe["status"] == "security_program_required":
        raise SecurityProgramRequired("IBK 공식 보안프로그램 실행 환경을 먼저 확인하세요.", alert=probe.get("alert"), stage="probe")
    if probe["status"] != "form_visible":
        raise ParseError("조회 화면의 입력 구조를 확인하지 못했습니다.")
    allowed_readonly = {"password", "birthday"} if virtual_keypad else set()
    if set(probe["readonly_fields"]) - allowed_readonly:
        raise ConfigurationError("보안 입력기의 직접 키보드 입력 가능 여부가 확인되지 않았습니다.")
    _require_loopback_permission(probe)
    with _browser_step(driver, "period.start"):
        _select_date(driver, "inqy_sttg_ymd", start)
    with _browser_step(driver, "period.end"):
        _select_date(driver, "inqy_eymd", end)
    with _browser_step(driver, "transaction_filter"):
        _choose_all_transactions(driver)
    for label, value in (("account", credentials.account), ("password", credentials.password),
                         ("birthday", credentials.birthday)):
        _fill_field(driver, label, value, virtual_keypad=virtual_keypad, timeout=timeout)
    with _browser_step(driver, "submission.locate"):
        buttons = [e for e in driver.find_elements("link text", "조회") if e.is_displayed() and e.is_enabled()]
        if len(buttons) != 1:
            raise ParseError("조회 제출 버튼을 정확히 식별하지 못했습니다.")
    if virtual_keypad:
        with _browser_step(driver, "submission.verify_inputs"):
            from .keypad import verify_completed_inputs
            verify_completed_inputs(driver)
    try:
        progress.submission_attempted = True
        with _browser_step(driver, "submission"):
            with _browser_step(driver, "submission.click"):
                buttons[0].click()  # Exactly one authentication submission per invocation.
            page, view = _read_result(driver, credentials, start, end, timeout, with_view=True)
            if page.realgrid is not None:
                return _collect_realgrid(driver, credentials, start, end, page, view,
                                         timeout=timeout, max_pages=max_pages)
    except AuthenticationError as error:
        error.stage = "submission"
        raise
    except IBKError as error:
        raise QueryUnconfirmed(
            "조회 제출 이후 정상 결과를 확인하지 못했습니다. 원인을 확인하기 전 자동 재시도를 중단하세요.",
            alert=error.alert, stage="submission", webdriver_error=error.webdriver_error,
            field_state=error.field_state, cause=_query_failure_cause(error),
            result_view=getattr(error, "_result_view", None),
        ) from None
    first = page
    rows = list(page.transactions)
    expected = page.total_count
    if not rows and page.empty_confirmed and not page.has_more:
        expected = 0 if expected is None else expected
    if expected is None:
        raise IncompleteResult("총 거래건수를 확인하지 못해 전체 수집 성공으로 저장하지 않습니다.")
    pages_read = 1
    while True:
        if len(rows) == expected and not page.has_more:
            break
        if len(rows) >= expected:
            raise IncompleteResult("총건수와 페이지 상태가 모순됩니다.")
        if pages_read >= max_pages:
            raise IncompleteResult("페이지 수 제한에 도달해 전체 수집을 완료하지 못했습니다.")
        before = _signature(page)
        with _browser_step(driver, "pagination.next"):
            _next_page(driver)
        with _browser_step(driver, "pagination.result"):
            page = _read_result(driver, credentials, start, end, timeout, previous=before)
        if page.total_count != expected:
            raise IncompleteResult("조회 도중 총건수가 달라졌습니다. 다음 일정에 다시 조회합니다.")
        rows.extend(page.transactions)
        pages_read += 1
    return validate_snapshot(Snapshot(alias=credentials.alias, start=start, end=end, observed_at=datetime.now(KST),
                    transactions=tuple(replace(row, source_index=i) for i, row in enumerate(rows)),
                    current_balance=first.current_balance, complete=True,
                    empty_confirmed=first.empty_confirmed, expected_count=expected))


def collect_snapshot(options: BrowserOptions, credentials: Credentials, start: date, end: date) -> Snapshot:
    with open_browser(options) as driver:
        return collect(driver, credentials, start, end, timeout=options.timeout, max_pages=options.max_pages,
                       virtual_keypad=options.virtual_keypad)
