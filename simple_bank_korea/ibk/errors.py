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


class BrowserInteractionError(BankUnavailable):
    """A browser operation failed; diagnostics contain no raw driver message."""

    code = "browser_interaction_failed"
    exit_code = 20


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
