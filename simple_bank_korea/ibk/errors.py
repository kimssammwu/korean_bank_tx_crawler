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


class QueryUnconfirmed(IBKError):
    code = "query_unconfirmed"
    exit_code = 17
