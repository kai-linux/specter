"""Deterministic command execution with timeout, capture, and redaction."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from specter.errors import UsageError
from specter.redact import redact_argv, redact_text
from specter.util import sha256_bytes, utc_now

TIMEOUT_EXIT_CODE = 124
NOT_FOUND_EXIT_CODE = 127
NOT_EXECUTABLE_EXIT_CODE = 126


@dataclass(frozen=True)
class RunResult:
    """The complete result of one command execution."""

    argv: tuple[str, ...]
    cwd: Path
    exit_code: int
    result: str
    timed_out: bool
    duration_ms: int
    started_at: str
    finished_at: str
    stdout: str
    stderr: str
    stdout_bytes: int
    stderr_bytes: int
    stdout_sha256: str
    stderr_sha256: str
    truncated: bool
    stdout_truncated: bool
    stderr_truncated: bool
    redactions: int
    decoding_errors: bool
    error: str | None

    @property
    def passed(self) -> bool:
        return self.result == "pass"

    @property
    def display_command(self) -> str:
        cleaned, _ = redact_argv(self.argv)
        return " ".join(cleaned)


def run_command(
    argv: tuple[str, ...] | list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    max_output_bytes: int,
) -> RunResult:
    """Execute an argv list without a shell.

    ``argv`` is never joined into a shell string. Shell metacharacters are
    ordinary characters. The process group is killed on timeout.
    """

    command = tuple(argv)
    _validate_argv(command)
    working_directory = Path(cwd)
    if not working_directory.is_dir():
        raise UsageError(f"working directory does not exist: {working_directory}")

    started_at = utc_now()
    started = time.monotonic()
    popen_kwargs: dict[str, Any] = {
        "cwd": working_directory,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    try:
        process = subprocess.Popen(command, **popen_kwargs)
    except FileNotFoundError:
        return _immediate_failure(
            command,
            working_directory,
            started_at,
            started,
            NOT_FOUND_EXIT_CODE,
            f"command not found: {command[0]}",
        )
    except PermissionError:
        return _immediate_failure(
            command,
            working_directory,
            started_at,
            started,
            NOT_EXECUTABLE_EXIT_CODE,
            f"command is not executable: {command[0]}",
        )
    except OSError as exc:
        return _immediate_failure(
            command,
            working_directory,
            started_at,
            started,
            NOT_EXECUTABLE_EXIT_CODE,
            f"could not start command: {exc}",
        )

    timed_out = False
    try:
        stdout_bytes, stderr_bytes = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(process)
        try:
            stdout_bytes, stderr_bytes = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover - defensive
            process.kill()
            stdout_bytes, stderr_bytes = process.communicate()
    except BaseException:
        _kill_process_tree(process)
        process.wait()
        raise

    duration_ms = max(0, int((time.monotonic() - started) * 1000))
    finished_at = utc_now()
    exit_code = TIMEOUT_EXIT_CODE if timed_out else int(process.returncode or 0)
    error = f"timed out after {timeout_seconds}s" if timed_out else None

    stdout_text, stdout_decoding_error = _decode(stdout_bytes)
    stderr_text, stderr_decoding_error = _decode(stderr_bytes)
    stdout_redacted, stdout_redactions = redact_text(stdout_text)
    stderr_redacted, stderr_redactions = redact_text(stderr_text)
    if timed_out:
        stderr_redacted = (
            stderr_redacted.rstrip()
            + f"\n[specter: command timed out after {timeout_seconds}s; process group killed]\n"
        )
    stdout_stored, stdout_truncated = _truncate(stdout_redacted, max_output_bytes)
    stderr_stored, stderr_truncated = _truncate(stderr_redacted, max_output_bytes)

    return RunResult(
        argv=command,
        cwd=working_directory.resolve(),
        exit_code=exit_code,
        result="pass" if exit_code == 0 and not timed_out else "fail",
        timed_out=timed_out,
        duration_ms=duration_ms,
        started_at=started_at,
        finished_at=finished_at,
        stdout=stdout_stored,
        stderr=stderr_stored,
        stdout_bytes=len(stdout_bytes),
        stderr_bytes=len(stderr_bytes),
        stdout_sha256=sha256_bytes(stdout_bytes),
        stderr_sha256=sha256_bytes(stderr_bytes),
        truncated=stdout_truncated or stderr_truncated,
        stdout_truncated=stdout_truncated,
        stderr_truncated=stderr_truncated,
        redactions=stdout_redactions + stderr_redactions,
        decoding_errors=stdout_decoding_error or stderr_decoding_error,
        error=error,
    )


def _validate_argv(command: tuple[str, ...]) -> None:
    if not command:
        raise UsageError("run requires a command after '--'")
    for index, item in enumerate(command):
        if not isinstance(item, str):
            raise UsageError(f"command argument {index} must be text")
        if not item:
            raise UsageError(f"command argument {index} must not be empty")
        if "\x00" in item:
            raise UsageError(f"command argument {index} must not contain NUL")
    if not command[0].strip():
        raise UsageError("command name must not be blank")


def _immediate_failure(
    command: tuple[str, ...],
    cwd: Path,
    started_at: str,
    started: float,
    exit_code: int,
    message: str,
) -> RunResult:
    safe_message, _ = redact_text(message)
    stderr = f"[specter: {safe_message}]\n"
    return RunResult(
        argv=command,
        cwd=cwd.resolve(),
        exit_code=exit_code,
        result="fail",
        timed_out=False,
        duration_ms=max(0, int((time.monotonic() - started) * 1000)),
        started_at=started_at,
        finished_at=utc_now(),
        stdout="",
        stderr=stderr,
        stdout_bytes=0,
        stderr_bytes=len(stderr.encode("utf-8")),
        stdout_sha256=sha256_bytes(b""),
        stderr_sha256=sha256_bytes(stderr.encode("utf-8")),
        truncated=False,
        stdout_truncated=False,
        stderr_truncated=False,
        redactions=0,
        decoding_errors=False,
        error=safe_message,
    )


def _kill_process_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        with contextlib.suppress(OSError):
            process.kill()
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(OSError):
            process.kill()


def _decode(data: bytes) -> tuple[str, bool]:
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), True


def _truncate(text: str, cap: int) -> tuple[str, bool]:
    encoded = text.encode("utf-8")
    if len(encoded) <= cap:
        return text, False
    cut = encoded[:cap]
    # Do not leave a dangling UTF-8 continuation sequence at the boundary.
    while cut and (cut[-1] & 0xC0) == 0x80:
        cut = cut[:-1]
    clipped = cut.decode("utf-8", errors="ignore")
    marker = f"\n[specter: output truncated at {cap} bytes; original size {len(encoded)} bytes]\n"
    return clipped + marker, True
