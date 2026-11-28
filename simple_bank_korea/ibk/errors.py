from __future__ import annotations

import math
from pathlib import Path


class IBKError(Exception):
    """A fixed message with context; raw notices require credential-free opt-in."""

    code = "ibk_error"
    exit_code = 1

    def __init__(self, message: str, *, alert: dict[str, str] | None = None, stage: str | None = None,
                 webdriver_error: str | None = None, field_state: dict[str, bool | None] | None = None,
                 submission_attempted: bool | None = None):
        super().__init__(message)
        self.alert = dict(alert) if alert is not None else None
        self.stage = stage
        self.webdriver_error = webdriver_error
        self.field_state = dict(field_state) if field_state is not None else None
        self.submission_attempted = submission_attempted

    def diagnostic(self) -> dict:
        """Structured context; normal collection never attaches raw alert text."""
        result = {"status": self.code, "message": str(self)}
        if self.stage is not None:
            result["stage"] = self.stage
        if self.alert is not None:
            result["alert"] = dict(self.alert)
        if self.webdriver_error is not None:
            result["webdriver_error"] = self.webdriver_error
        if self.field_state is not None:
            result["field_state"] = dict(self.field_state)
        if self.submission_attempted is not None:
            result["submission_attempted"] = self.submission_attempted
        return result


class ConfigurationError(IBKError):
    code = "configuration_error"
    exit_code = 2


class SecurityProgramRequired(IBKError):
    code = "security_program_required"
    exit_code = 10


class AuthenticationError(IBKError):
    code = "authentication_failed"
    exit_code = 11


class ParseError(IBKError):
    code = "parse_failed"
    exit_code = 12


class IncompleteResult(IBKError):
    code = "incomplete"
    exit_code = 13


class BankUnavailable(IBKError):
    code = "bank_unavailable"
    exit_code = 14


_KEYPAD_REASONS = frozenset({
    "unrecognized_keypad", "image_decode_failed", "unsupported_image_format",
    "unsupported_image_size", "image_not_opaque", "cell_shape_unrecognized",
    "digit_ambiguous", "layout_incomplete", "layout_ambiguous",
    "image_changed_during_capture",
})
_KEYPAD_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "GIF", "WEBP", "BMP", "TIFF", "AVIF", "ICO", "OTHER"})
_KEYPAD_CELL_CHECKS = frozenset({
    "empty", "logo_foreign_dark", "logo_geometry", "logo_shape",
    "digit_geometry", "digit_shape", "digit_ambiguous",
})


def _safe_keypad_cell(value) -> dict | None:
    """Keep bounded pixel measurements, never a digit label, mask or input."""
    if type(value) is not dict:
        return None
    index, check = value.get("index"), value.get("check")
    if (type(index) is not int or not 0 <= index < 12
            or type(check) is not str or check not in _KEYPAD_CELL_CHECKS):
        return None
    counts = [value.get("dark_pixels"), value.get("blue_pixels")]
    if any(type(count) is not int or not 0 <= count <= 900 for count in counts):
        return None
    box = value.get("bbox")
    if box is not None:
        if (type(box) not in (list, tuple) or len(box) != 4
                or any(type(number) is not int or not 0 <= number <= 30 for number in box)
                or not box[0] < box[2] or not box[1] < box[3]):
            return None
        box = list(box)
    result = {"index": index, "check": check, "dark_pixels": counts[0],
              "blue_pixels": counts[1], "bbox": box}
    for name in ("distance", "margin"):
        if name in value:
            number = value[name]
            if type(number) not in (int, float) or not 0 <= number <= 1 or not math.isfinite(number):
                return None
            result[name] = round(float(number), 6)
    return result


def _safe_keypad_diagnostic(value) -> dict:
    """Allow only fixed categories and bounded image dimensions, never raw payloads."""
    source = value if type(value) is dict else {}
    reason = source.get("reason")
    if type(reason) is not str or reason not in _KEYPAD_REASONS:
        reason = "unrecognized_keypad"
    size = source.get("image_size")
    if (type(size) is not list or len(size) != 2
            or any(type(dimension) is not int or not 1 <= dimension <= 1_000_000 for dimension in size)):
        size = None
    image_format = source.get("image_format")
    if type(image_format) is str:
        image_format = image_format if image_format in _KEYPAD_IMAGE_FORMATS else "OTHER"
    else:
        image_format = None
    result = {"reason": reason, "image_size": list(size) if size is not None else None,
              "image_format": image_format}
    cell = _safe_keypad_cell(source.get("cell"))
    if cell is not None:
        result["cell"] = cell
    return result


class BrowserInteractionError(BankUnavailable):
    """A browser operation failed; diagnostics contain no raw driver message."""

    code = "browser_interaction_failed"
    exit_code = 20

    def __init__(self, message: str, *, keypad_diagnostic: dict | None = None,
                 keypad_png: bytes | None = None, **context):
        super().__init__(message, **context)
        self.keypad_diagnostic = (
            _safe_keypad_diagnostic(keypad_diagnostic) if keypad_diagnostic is not None else None
        )
        # Only the current failed panel is attached by the keypad collector.
        # No default file write, full-page screenshot or driver reference.
        self._keypad_png = (keypad_png if type(keypad_png) is bytes
                            and 0 < len(keypad_png) <= 1_000_000 else None)

    def save_keypad_image(self, image_path: str | Path) -> bool:
        """Explicitly save the failed panel's original PNG, if one was retained.

        This never takes a new screenshot or reopens the browser. Existing
        files are not overwritten; invalid images or destinations raise
        ConfigurationError. Images are excluded from normal diagnostics.
        """
        if self._keypad_png is None:
            return False
        from .keypad_storage import _image_target, _png_size, _save_png

        _png_size(self._keypad_png)
        target = _image_target(image_path)
        if target is None:
            raise ConfigurationError("키패드 이미지를 저장할 새 PNG 파일 경로가 필요합니다.")
        _save_png(target, self._keypad_png)
        return True

    def __str__(self) -> str:
        message = super().__str__()
        if self.keypad_diagnostic is None:
            return message
        # The normal traceback must be useful without a diagnostic() wrapper.
        # Re-sanitize here too: callers may mutate the public stored metadata.
        context = _safe_keypad_diagnostic(self.keypad_diagnostic)
        size = context["image_size"]
        dimensions = f"{size[0]}x{size[1]}" if size is not None else "unknown"
        image_format = context["image_format"] or "unknown"
        return f"{message} [keypad: {context['reason']}; image: {dimensions} {image_format}]"

    def diagnostic(self) -> dict:
        result = super().diagnostic()
        if self.keypad_diagnostic is not None:
            # Rebuild allowed fields so neither caller mutation nor a returned
            # nested list can add arbitrary diagnostic content.
            result["keypad_diagnostic"] = _safe_keypad_diagnostic(self.keypad_diagnostic)
        return result


class BankNotice(BankUnavailable):
    code = "bank_notice"
    exit_code = 18


class BrowserPermissionRequired(IBKError):
    """Loopback permission is not granted or could not be verified."""

    code = "browser_permission_required"
    exit_code = 19

    def __init__(self, message: str, *, browser_permissions: dict[str, str], stage: str = "probe"):
        super().__init__(message, stage=stage)
        self.browser_permissions = dict(browser_permissions)

    def diagnostic(self) -> dict:
        return {**super().diagnostic(), "browser_permissions": dict(self.browser_permissions)}


class AuthenticationPaused(IBKError):
    code = "authentication_paused"
    exit_code = 15


class RunAlreadyActive(IBKError):
    code = "run_already_active"
    exit_code = 16


# Fixed library messages only. A caller-provided exception message must never
# become a nested cause just because it has a familiar error class or code.
_QUERY_FAILURES = {
    "response_structure_limit": ("parse_failed", "은행 응답 구조가 허용 범위를 넘었습니다."),
    "columns_ambiguous": ("parse_failed", "거래내역 표의 컬럼 의미가 모호합니다."),
    "merged_headers_unsupported": ("parse_failed", "여러 행이나 열을 합친 거래내역 헤더는 아직 지원하지 않습니다."),
    "amount_format_invalid": ("parse_failed", "금액 형식을 확인할 수 없습니다."),
    "amount_out_of_range": ("parse_failed", "금액이 지원 범위를 넘었습니다."),
    "date_format_invalid": ("parse_failed", "조회 기간의 날짜 형식을 확인할 수 없습니다."),
    "date_value_invalid": ("parse_failed", "조회 기간의 날짜가 올바르지 않습니다."),
    "time_format_invalid": ("parse_failed", "거래시간 형식을 확인할 수 없습니다."),
    "time_value_invalid": ("parse_failed", "거래시간 값이 올바르지 않습니다."),
    "timestamp_invalid": ("parse_failed", "거래일시 값이 올바르지 않습니다."),
    "total_row_invalid": ("parse_failed", "거래내역 표의 합계 행을 확인할 수 없습니다."),
    "row_columns_mismatch": ("parse_failed", "거래내역 행의 컬럼 수가 일치하지 않습니다."),
    "amount_missing": ("parse_failed", "거래 금액이 표시되지 않았습니다."),
    "amount_direction_ambiguous": ("parse_failed", "입금과 출금 금액을 명확히 구분할 수 없습니다."),
    "direction_unknown": ("parse_failed", "입출금 구분을 확인할 수 없습니다."),
    "empty_result_conflict": ("parse_failed", "거래내역과 빈 결과 표시가 서로 일치하지 않습니다."),
    "result_completion_missing": ("parse_failed", "거래내역 결과의 정상 종료를 확인할 수 없습니다."),
    "total_count_invalid": ("parse_failed", "총 거래 건수 형식을 확인할 수 없습니다."),
    "account_format_invalid": ("parse_failed", "결과 계좌번호 형식을 확인할 수 없습니다."),
    "metadata_conflict": ("parse_failed", "조회 결과의 요약 정보가 서로 일치하지 않습니다."),
    "period_order_invalid": ("parse_failed", "조회 기간의 시작과 끝이 올바르지 않습니다."),
    "pagination_invalid": ("parse_failed", "조회 결과의 페이지 정보를 확인할 수 없습니다."),
    "response_empty_or_too_large": ("parse_failed", "은행 응답이 비어 있거나 지원 범위를 넘었습니다."),
    "html_structure_invalid": ("parse_failed", "은행 응답의 HTML 구조를 확인할 수 없습니다."),
    "ambiguous_transaction_tables": ("parse_failed", "여러 거래내역 표를 하나의 결과로 확정할 수 없습니다."),
    "unsupported_result": ("parse_failed", "지원하는 거래내역 결과를 찾을 수 없습니다."),
    "grid_layout_invalid": ("parse_failed", "RealGrid 접근성 표의 구조를 확인할 수 없습니다."),
    "grid_pager_invalid": ("parse_failed", "RealGrid 접근성 표의 페이지 버튼을 확인할 수 없습니다."),
    "grid_row_indices_invalid": ("parse_failed", "RealGrid 접근성 표의 행 순번을 확인할 수 없습니다."),
    "grid_page_state_invalid": ("parse_failed", "RealGrid 접근성 표의 페이지 상태와 행 순번이 일치하지 않습니다."),
    "total_count_mismatch": ("incomplete", "총 거래 건수와 수집 결과가 일치하지 않습니다."),
    "empty_result_incomplete": ("incomplete", "빈 결과의 조회 완료 여부를 확인할 수 없습니다."),
    "account_missing": ("incomplete", "결과의 계좌번호를 확인하지 못했습니다."),
    "account_mismatch": ("incomplete", "조회 결과의 계좌번호를 정확히 대조하지 못했습니다."),
    "period_mismatch": ("incomplete", "결과에 표시된 조회기간이 요청 기간과 일치하지 않습니다."),
    "result_timeout": ("incomplete", "조회 결과 또는 페이지 변경을 확인하지 못했습니다."),
    "grid_changed": ("incomplete", "거래내역 접근성 표의 구조가 조회 도중 변경됐습니다."),
    "result_loading": ("incomplete", "거래내역 화면의 로딩 완료를 확인하지 못했습니다."),
    "server_more_remaining": ("incomplete", "은행 서버에 추가 거래내역이 남아 있어 전체 수집을 완료하지 못했습니다."),
    "server_completion_unconfirmed": ("incomplete", "은행 서버의 거래내역 조회 완료 상태를 확인하지 못했습니다."),
    "grid_start_unconfirmed": ("incomplete", "거래내역 접근성 표의 처음부터 수집했는지 확인하지 못했습니다."),
    "result_metadata_changed": ("incomplete", "거래내역의 계좌·기간·잔액 또는 총건수가 수집 도중 변경됐습니다."),
    "grid_rows_discontinuous": ("incomplete", "거래내역 접근성 표의 행 번호가 연속되지 않습니다."),
    "grid_end_unconfirmed": ("incomplete", "거래내역 접근성 표의 마지막 페이지를 확인하지 못했습니다."),
    "page_limit_reached": ("incomplete", "페이지 수 제한에 도달해 전체 수집을 완료하지 못했습니다."),
    "grid_pager_unconfirmed": ("incomplete", "거래내역 접근성 표의 페이지 버튼을 확인하지 못했습니다."),
    "grid_changed_before_click": ("incomplete", "거래내역 접근성 표가 변경되어 페이지 이동을 중단했습니다."),
    "security_installation_required": ("security_program_required", "은행 보안프로그램 설치가 요구됩니다."),
    "security_installation_redirect": ("security_program_required", "IBK 보안프로그램 설치 페이지로 이동했습니다."),
    "authentication_rejected": ("authentication_failed", "은행이 인증 오류를 반환했습니다."),
    "service_unavailable": ("bank_unavailable", "은행 서비스를 현재 이용할 수 없습니다."),
    "unexpected_location": ("bank_unavailable", "예상한 IBK HTTPS 페이지에 도달하지 못했습니다."),
    "result_parse_failed": ("parse_failed", "조회 결과를 해석하는 중 분류되지 않은 오류가 발생했습니다."),
    "result_validation_failed": ("incomplete", "조회 결과의 완결성을 확인하지 못했습니다."),
    "browser_interaction_failed": ("browser_interaction_failed", "조회 제출 또는 결과 확인 중 브라우저 작업에 실패했습니다."),
    "bank_notice": ("bank_notice", "조회 제출 또는 결과 확인 중 은행 안내가 표시됐습니다."),
    "bank_unavailable": ("bank_unavailable", "조회 제출 이후 은행 페이지를 확인하지 못했습니다."),
    "security_program_required": ("security_program_required", "조회 제출 이후 은행 보안프로그램 확인이 필요합니다."),
    "authentication_failed": ("authentication_failed", "조회 제출 이후 인증 오류가 확인됐습니다."),
    "browser_permission_required": ("browser_permission_required", "조회 제출 이후 브라우저 권한 확인이 필요합니다."),
    "configuration_error": ("configuration_error", "조회 제출 이후 실행 설정 오류가 확인됐습니다."),
    "unclassified": ("ibk_error", "조회 제출 이후 분류되지 않은 오류가 발생했습니다."),
}
_QUERY_MESSAGE_REASONS = {value: reason for reason, value in _QUERY_FAILURES.items()}
_QUERY_DEFAULT_REASONS = {
    "parse_failed": "result_parse_failed", "incomplete": "result_validation_failed",
    "browser_interaction_failed": "browser_interaction_failed", "bank_notice": "bank_notice",
    "bank_unavailable": "bank_unavailable", "security_program_required": "security_program_required",
    "authentication_failed": "authentication_failed", "browser_permission_required": "browser_permission_required",
    "configuration_error": "configuration_error", "ibk_error": "unclassified",
}
_QUERY_STAGES = frozenset({
    "submission.click", "result.read", "result.parse", "result.context", "result.wait", "unknown",
    "result.completion", "pagination.realgrid.click", "pagination.realgrid.read",
})


def _safe_query_cause(value) -> dict:
    """Reconstruct an allowed cause; ignore supplied messages and extra fields."""
    source = value if type(value) is dict else {}
    status = source.get("status")
    if type(status) is not str or status not in _QUERY_DEFAULT_REASONS:
        status = "ibk_error"
    reason = source.get("reason")
    if (type(reason) is not str or reason not in _QUERY_FAILURES
            or _QUERY_FAILURES[reason][0] != status):
        reason = _QUERY_DEFAULT_REASONS[status]
    stage = source.get("stage")
    if type(stage) is not str or stage not in _QUERY_STAGES:
        stage = "unknown"
    return {"status": status, "reason": reason, "message": _QUERY_FAILURES[reason][1], "stage": stage}


def _query_failure_cause(error: IBKError) -> dict:
    """Translate a library error without trusting mutable codes or raw text."""
    classes = (
        (BrowserInteractionError, "browser_interaction_failed"), (BankNotice, "bank_notice"),
        (SecurityProgramRequired, "security_program_required"), (AuthenticationError, "authentication_failed"),
        (BrowserPermissionRequired, "browser_permission_required"), (ConfigurationError, "configuration_error"),
        (ParseError, "parse_failed"), (IncompleteResult, "incomplete"), (BankUnavailable, "bank_unavailable"),
    )
    status = next((name for cls, name in classes if isinstance(error, cls)), "ibk_error")
    arguments = error.args if isinstance(error, BaseException) else ()
    message = arguments[0] if type(arguments) is tuple and len(arguments) == 1 and type(arguments[0]) is str else None
    reason = _QUERY_MESSAGE_REASONS.get((status, message), _QUERY_DEFAULT_REASONS[status])
    return _safe_query_cause({"status": status, "reason": reason, "stage": getattr(error, "stage", None)})


def _safe_result_view(value) -> dict:
    """Keep only bounded structural facts; never page text, HTML or values."""
    source = value if type(value) is dict else {}
    result = {}
    for name in ("result_visible", "grid_visible", "empty_visible", "notice_visible",
                 "canvas_next_present", "canvas_next_enabled", "query_ready",
                 "continuation_ready", "server_has_more"):
        item = source.get(name)
        if type(item) is bool:
            result[name] = item
    for name in ("table_count", "canvas_count", "canvas_table_count", "canvas_row_count"):
        item = source.get(name)
        if type(item) is int and 0 <= item <= 100_000:
            result[name] = item
    page = source.get("server_page")
    if type(page) is int and 1 <= page <= 100_000:
        result["server_page"] = page
    return result


class QueryUnconfirmed(IBKError):
    code = "query_unconfirmed"
    exit_code = 17

    def __init__(self, message: str, *, cause: dict | None = None,
                 result_view: dict | None = None, **context):
        super().__init__(message, **context)
        self.cause = _safe_query_cause(cause) if cause is not None else None
        self.result_view = _safe_result_view(result_view) if result_view is not None else None

    def __str__(self) -> str:
        message = super().__str__()
        if self.cause is None:
            return message
        cause = _safe_query_cause(self.cause)
        return f"{message} [cause: {cause['reason']}; stage: {cause['stage']}]"

    def diagnostic(self) -> dict:
        result = super().diagnostic()
        if self.cause is not None:
            result["cause"] = _safe_query_cause(self.cause)
        if self.result_view is not None:
            result["result_view"] = _safe_result_view(self.result_view)
        return result
