from __future__ import annotations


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
    return {"reason": reason, "image_size": list(size) if size is not None else None,
            "image_format": image_format}


class BrowserInteractionError(BankUnavailable):
    """A browser operation failed; diagnostics contain no raw driver message."""

    code = "browser_interaction_failed"
    exit_code = 20

    def __init__(self, message: str, *, keypad_diagnostic: dict | None = None, **context):
        super().__init__(message, **context)
        self.keypad_diagnostic = (
            _safe_keypad_diagnostic(keypad_diagnostic) if keypad_diagnostic is not None else None
        )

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
            # Rebuild the three fields so neither caller mutation nor a returned
            # nested image_size list can add arbitrary diagnostic content.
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
