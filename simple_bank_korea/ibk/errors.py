class IBKError(Exception):
    """An error with a safe, fixed diagnostic message (no bank/secret payload)."""

    code = "ibk_error"
    exit_code = 1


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


class AuthenticationPaused(IBKError):
    code = "authentication_paused"
    exit_code = 15


class RunAlreadyActive(IBKError):
    code = "run_already_active"
    exit_code = 16


class QueryUnconfirmed(IBKError):
    code = "query_unconfirmed"
    exit_code = 17
