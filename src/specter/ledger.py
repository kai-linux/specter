"""Append-only, hash-chained audit ledger.

This is an independent implementation of the audit concept used by AI-DLC Lean
(MIT-0); no source code was copied. Each entry commits to the previous entry's
hash, so edits or deletions in the middle of the chain are detectable. Truncating
the tail is not detectable without an external anchor; callers should commit the
ledger or store its head hash elsewhere.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
GENESIS_HASH = "sha256:" + ("0" * 64)


class LedgerError(RuntimeError):
    """Raised when the ledger cannot be appended to safely."""


def canonical_bytes(value: Any) -> bytes:
    """Canonical JSON for hashing: sorted keys, compact separators, UTF-8."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _hash_entry(entry: dict[str, Any]) -> str:
    body = {key: value for key, value in entry.items() if key != "hash"}
    return "sha256:" + hashlib.sha256(canonical_bytes(body)).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_entries(path: Path) -> list[dict[str, Any]]:
    """Read entries; malformed lines raise LedgerError."""

    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                value = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(value, dict):
                raise LedgerError(f"{path}:{line_number}: entry must be an object")
            entries.append(value)
    return entries


def append_event(
    path: Path,
    event: str,
    payload: dict[str, Any],
    *,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Append one event, chaining it to the last entry.

    The caller is responsible for serialising writers. The file is created with
    owner-only permissions on POSIX.
    """

    if not isinstance(event, str) or not event.strip():
        raise LedgerError("event must be a non-empty string")
    if not isinstance(payload, dict):
        raise LedgerError("payload must be an object")

    entries = read_entries(path)
    previous_hash = GENESIS_HASH
    sequence = 1
    if entries:
        last = entries[-1]
        last_hash = last.get("hash")
        sequence = int(last.get("seq", 0)) + 1
        if not isinstance(last_hash, str) or not last_hash.startswith("sha256:"):
            raise LedgerError(f"{path}: last entry has no valid hash")
        previous_hash = last_hash

    entry: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "seq": sequence,
        "created_at": created_at or _utc_now(),
        "event": event,
        "payload": payload,
        "prev_hash": previous_hash,
    }
    entry["hash"] = _hash_entry(entry)
    line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
    descriptor = os.open(path, flags, 0o600)
    try:
        os.write(descriptor, line.encode("utf-8"))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return entry


def verify_ledger(path: Path) -> list[dict[str, str]]:
    """Return findings; an empty list means the chain is internally consistent."""

    if not path.exists():
        return [{"code": "ledger_missing", "line": "0", "message": "ledger file does not exist"}]

    findings: list[dict[str, str]] = []
    entries = read_entries(path)
    previous_hash = GENESIS_HASH
    for index, entry in enumerate(entries, start=1):
        line = str(index)
        if entry.get("schema_version") != SCHEMA_VERSION:
            findings.append(
                {"code": "schema_version", "line": line, "message": f"expected {SCHEMA_VERSION}"}
            )
        if entry.get("seq") != index:
            findings.append(
                {"code": "seq_mismatch", "line": line, "message": f"expected seq {index}"}
            )
        if entry.get("prev_hash") != previous_hash:
            findings.append(
                {
                    "code": "prev_hash_mismatch",
                    "line": line,
                    "message": "entry does not point at the previous hash",
                }
            )
        expected = _hash_entry(entry)
        if entry.get("hash") != expected:
            findings.append(
                {"code": "hash_mismatch", "line": line, "message": "entry hash does not match"}
            )
        previous_hash = str(entry.get("hash", ""))
    return findings


def events(path: Path, kinds: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Read entries, optionally filtered by event name."""

    allowed = set(kinds) if kinds is not None else None
    return [
        entry for entry in read_entries(path) if allowed is None or entry.get("event") in allowed
    ]
