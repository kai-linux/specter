"""Hash-chained audit ledger tests."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from specter.ledger import (
    GENESIS_HASH,
    LedgerError,
    append_event,
    events,
    read_entries,
    verify_ledger,
)


def test_append_and_verify_chain(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    first = append_event(path, "approval", {"gate": "design", "by": "kai"})
    second = append_event(path, "verification", {"result": "pass"})

    assert first["seq"] == 1
    assert first["prev_hash"] == GENESIS_HASH
    assert second["seq"] == 2
    assert second["prev_hash"] == first["hash"]
    assert verify_ledger(path) == []


def test_read_entries_returns_written_events(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    append_event(path, "approval", {"gate": "design"})
    append_event(path, "approval", {"gate": "build"})

    entries = read_entries(path)
    assert [entry["event"] for entry in entries] == ["approval", "approval"]
    assert events(path, {"approval"})[1]["payload"] == {"gate": "build"}


def test_tampering_payload_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    append_event(path, "approval", {"gate": "design"})
    append_event(path, "verification", {"result": "pass"})

    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["payload"]["gate"] = "build"
    lines[0] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    codes = {finding["code"] for finding in verify_ledger(path)}
    assert "hash_mismatch" in codes


def test_deleting_a_middle_entry_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    append_event(path, "one", {})
    append_event(path, "two", {})
    append_event(path, "three", {})

    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")

    codes = {finding["code"] for finding in verify_ledger(path)}
    assert "seq_mismatch" in codes
    assert "prev_hash_mismatch" in codes


def test_malformed_json_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    path.write_text("{not json}\n", encoding="utf-8")

    try:
        read_entries(path)
    except LedgerError as exc:
        assert "invalid JSON" in str(exc)
    else:
        raise AssertionError("expected LedgerError")


def test_missing_ledger_is_reported(tmp_path: Path) -> None:
    findings = verify_ledger(tmp_path / "missing.jsonl")
    assert findings[0]["code"] == "ledger_missing"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions only")
def test_ledger_is_owner_only_on_posix(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    append_event(path, "approval", {})
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600
