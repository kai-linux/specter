"""Typed errors and the process exit codes used by the CLI.

Exit codes are part of the public contract:

* ``0`` -- success
* ``1`` -- a check failed (validation, expectation mismatch, verification)
* ``2`` -- usage, configuration, or state error
* ``3`` -- unexpected internal error
"""

from __future__ import annotations

EXIT_OK = 0
EXIT_CHECK = 1
EXIT_USAGE = 2
EXIT_INTERNAL = 3


class SpecterError(Exception):
    """Base class for errors that map to a stable exit code."""

    exit_code: int = EXIT_USAGE
    code: str = "error"

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class UsageError(SpecterError):
    """The command line or an argument is not usable."""

    exit_code = EXIT_USAGE
    code = "usage"


class ConfigError(SpecterError):
    """Configuration, state, or an artifact is missing or malformed."""

    exit_code = EXIT_USAGE
    code = "config"


class StateError(ConfigError):
    """The requested state transition is not legal."""

    code = "state"


class CheckFailed(SpecterError):
    """A deterministic check did not pass."""

    exit_code = EXIT_CHECK
    code = "check_failed"


class InternalError(SpecterError):
    """An unexpected implementation error."""

    exit_code = EXIT_INTERNAL
    code = "internal"
