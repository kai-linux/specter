"""Audit ledger wiring: append events and verify the hash chain."""

from __future__ import annotations

import json
from pathlib import Path

from specter.audit import ledger_file, record_event
from specter.ledger import events, verify_ledger
from tests.support import assert_code, assert_ok, json_stdout, run_cli


def test_recorded_events_form_a_clean_chain(tmp_path: Path) -> None:
    record_event(tmp_path, "work_order.approved", {"work_order_id": "wo-1"})
    record_event(tmp_path, "work_order.handed_off", {"work_order_id": "wo-1"})
    record_event(tmp_path, "work_order.verification", {"work_order_id": "wo-1", "gate": "pass"})

    path = ledger_file(tmp_path)
    assert path == tmp_path / ".specter" / "ledger.jsonl"
    assert verify_ledger(path) == []
    assert [entry["event"] for entry in events(path)] == [
        "work_order.approved",
        "work_order.handed_off",
        "work_order.verification",
    ]


def test_cli_ledger_verify_accepts_a_clean_chain(tmp_path: Path) -> None:
    record_event(tmp_path, "work_order.approved", {"work_order_id": "wo-1"})

    payload = json_stdout(assert_ok(run_cli(tmp_path, "ledger", "verify", "--json")))

    assert payload["ok"] is True
    assert payload["findings"] == []


def test_cli_ledger_verify_detects_tampering(tmp_path: Path) -> None:
    record_event(tmp_path, "work_order.approved", {"work_order_id": "wo-1"})
    record_event(tmp_path, "work_order.handed_off", {"work_order_id": "wo-1"})
    path = ledger_file(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[0])
    entry["payload"]["work_order_id"] = "wo-tampered"
    lines[0] = json.dumps(entry, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = assert_code(run_cli(tmp_path, "ledger", "verify", "--json"), 1)

    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert any(finding["code"] == "hash_mismatch" for finding in payload["findings"])
