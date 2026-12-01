"""Tests for the Specter work-order v1 contract and validator."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from specter.errors import CheckFailed, ConfigError
from specter.work_order import (
    canonical_bytes,
    compute_security_privacy_hash,
    compute_spec_hash,
    load_work_order,
    validate_work_order,
    verify_security_privacy_hash,
    verify_work_order_hash,
)
from tests.support import REPO_ROOT, assert_code, assert_ok, run_cli

EXAMPLE_PATH = REPO_ROOT / "docs" / "examples" / "work-order.json"
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def example() -> dict[str, Any]:
    return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))


def codes(findings: list[dict[str, str]]) -> set[str]:
    return {finding["code"] for finding in findings}


def findings_for(data: dict[str, Any]) -> list[dict[str, str]]:
    return validate_work_order(data)


def test_example_is_valid() -> None:
    assert validate_work_order(example()) == []


def test_cli_valid_example_returns_empty_array() -> None:
    result = assert_ok(
        run_cli(
            REPO_ROOT,
            "work-order",
            "validate",
            "--path",
            str(EXAMPLE_PATH),
            "--json",
        )
    )
    assert json.loads(result.stdout) == []


def test_cli_mutated_example_exits_one(tmp_path: Path) -> None:
    data = example()
    data["acceptance_criteria"][0]["verification"] = "pytest"
    path = tmp_path / "work-order.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = assert_code(
        run_cli(REPO_ROOT, "work-order", "validate", "--path", str(path), "--json"), 1
    )
    payload = json.loads(result.stdout)
    assert isinstance(payload, list)
    assert any(finding["path"] == "$.acceptance_criteria[0].verification" for finding in payload)
    assert "error" not in result.stderr.lower()


def test_cli_missing_file_is_usage_error(tmp_path: Path) -> None:
    result = assert_code(
        run_cli(
            REPO_ROOT,
            "work-order",
            "validate",
            "--path",
            str(tmp_path / "missing.json"),
            "--json",
        ),
        2,
    )
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "config"


def test_cli_invalid_json_is_usage_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    result = assert_code(run_cli(REPO_ROOT, "work-order", "validate", "--path", str(path)), 2)
    assert "not valid JSON" in result.stderr


def test_missing_approval_fails() -> None:
    data = example()
    del data["approval"]
    findings = findings_for(data)
    assert codes(findings) == {"MISSING_FIELD"}
    assert findings[0]["path"] == "$.approval"


def test_acceptance_without_verification_fails() -> None:
    data = example()
    del data["acceptance_criteria"][0]["verification"]
    findings = findings_for(data)
    assert "MISSING_FIELD" in codes(findings)
    assert any(finding["path"] == "$.acceptance_criteria[0].verification" for finding in findings)


def test_acceptance_missing_from_map_fails() -> None:
    data = example()
    data["test_plan"]["acceptance_map"] = data["test_plan"]["acceptance_map"][1:]
    findings = findings_for(data)
    assert "ACCEPTANCE_NOT_MAPPED" in codes(findings)
    assert any("AC-1" in finding["message"] for finding in findings)


def test_shell_string_instead_of_argv_fails() -> None:
    data = example()
    data["test_plan"]["commands"][0]["argv"] = "python -m pytest -q"
    findings = findings_for(data)
    assert "INVALID_ARGV" in codes(findings)
    assert any(finding["path"] == "$.test_plan.commands[0].argv" for finding in findings)


def test_artifact_traversal_fails() -> None:
    data = example()
    data["artifacts"]["brief"] = "../escape.md"
    findings = findings_for(data)
    assert "UNSAFE_PATH" in codes(findings)
    assert any(finding["path"] == "$.artifacts.brief" for finding in findings)


def test_unknown_field_fails() -> None:
    data = example()
    data["unexpected"] = True
    findings = findings_for(data)
    assert "UNKNOWN_FIELD" in codes(findings)
    assert any(finding["path"] == "$.unexpected" for finding in findings)


def test_duplicate_acceptance_ids_fail() -> None:
    data = example()
    data["acceptance_criteria"][1]["id"] = "AC-1"
    findings = findings_for(data)
    assert "DUPLICATE_ID" in codes(findings)


def test_unknown_command_reference_fails() -> None:
    data = example()
    data["test_plan"]["acceptance_map"][0]["commands"] = ["cmd-missing"]
    findings = findings_for(data)
    assert "UNKNOWN_COMMAND" in codes(findings)


def test_approval_before_creation_fails() -> None:
    data = example()
    data["approval"]["at"] = "2026-11-01T00:00:00Z"
    findings = findings_for(data)
    assert "APPROVAL_BEFORE_CREATION" in codes(findings)


def test_invalid_hash_format_fails() -> None:
    data = example()
    data["approval"]["spec_hash"] = "deadbeef"
    findings = findings_for(data)
    assert "INVALID_VALUE" in codes(findings)
    assert any(finding["path"] == "$.approval.spec_hash" for finding in findings)


def test_secret_patterns_are_rejected_without_echoing_value(tmp_path: Path) -> None:
    data = example()
    data["goal"] = f"Ship the refunds feature using {FAKE_TOKEN} for the demo."
    findings = findings_for(data)
    assert "SECRET_PATTERN" in codes(findings)
    serialized = json.dumps(findings)
    assert FAKE_TOKEN not in serialized
    path = tmp_path / "work-order.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = assert_code(
        run_cli(REPO_ROOT, "work-order", "validate", "--path", str(path), "--json"), 1
    )
    assert FAKE_TOKEN not in result.stdout


def test_findings_are_sorted_and_stable() -> None:
    data = example()
    data["unexpected_a"] = 1
    data["unexpected_b"] = 2
    data["goal"] = "short"
    first = findings_for(data)
    second = findings_for(copy.deepcopy(data))
    assert first == second
    keys = [(finding["path"], finding["code"], finding["message"]) for finding in first]
    assert keys == sorted(keys)


def test_finding_shape_is_machine_readable() -> None:
    data = example()
    del data["owner"]
    findings = findings_for(data)
    assert findings
    for finding in findings:
        assert set(finding) == {"code", "path", "message"}
        assert all(isinstance(value, str) for value in finding.values())


def test_canonical_bytes_are_compact_sorted_utf8_with_lf() -> None:
    payload = {"b": 2, "a": "ü"}
    assert canonical_bytes(payload) == '{"a":"ü","b":2}\n'.encode()


def make_artifacts(repo: Path, data: dict[str, Any]) -> dict[str, Path]:
    artifacts: dict[str, Path] = {}
    for name, raw in data["artifacts"].items():
        path = repo / raw
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{name} contents\n", encoding="utf-8")
        artifacts[name] = path
    return artifacts


def test_security_privacy_hash_is_stable_and_changes_with_obligations() -> None:
    data = example()
    first = compute_security_privacy_hash(data)
    second = compute_security_privacy_hash(copy.deepcopy(data))
    assert first == second
    assert first.startswith("sha256:")
    data["security_privacy"][0]["mitigation"] = "A different mitigation."
    assert compute_security_privacy_hash(data) != first


def test_security_privacy_hash_is_required() -> None:
    data = example()
    del data["approval"]["security_privacy_hash"]
    findings = validate_work_order(data)
    assert any(
        finding["code"] == "MISSING_FIELD" and finding["path"] == "$.approval.security_privacy_hash"
        for finding in findings
    )


def test_security_privacy_verifier_rejects_tampering() -> None:
    data = example()
    verify_security_privacy_hash(data)
    data["security_privacy"][0]["severity"] = "low"
    with pytest.raises(CheckFailed, match="security/privacy hash mismatch"):
        verify_security_privacy_hash(data)


def test_spec_hash_is_stable_and_changes_with_artifacts(tmp_path: Path) -> None:
    data = example()
    artifacts = make_artifacts(tmp_path, data)
    first = compute_spec_hash(data, artifacts)
    second = compute_spec_hash(copy.deepcopy(data), artifacts)
    assert first == second
    assert first.startswith("sha256:")
    assert len(first) == len("sha256:") + 64
    artifacts["brief"].write_text("changed\n", encoding="utf-8")
    assert compute_spec_hash(data, artifacts) != first


def test_spec_hash_does_not_cover_security_privacy(tmp_path: Path) -> None:
    data = example()
    artifacts = make_artifacts(tmp_path, data)
    spec = compute_spec_hash(data, artifacts)
    security = compute_security_privacy_hash(data)
    data["security_privacy"][0]["mitigation"] = "A different mitigation."
    assert compute_spec_hash(data, artifacts) == spec
    assert compute_security_privacy_hash(data) != security


def test_spec_hash_ignores_dict_order(tmp_path: Path) -> None:
    data = example()
    artifacts = make_artifacts(tmp_path, data)
    first = compute_spec_hash(data, artifacts)
    reordered = dict(reversed(list(data.items())))
    assert compute_spec_hash(reordered, artifacts) == first


def test_verify_work_order_hash_round_trip(tmp_path: Path) -> None:
    data = example()
    artifacts = make_artifacts(tmp_path, data)
    digest = compute_spec_hash(data, artifacts)
    data["approval"]["spec_hash"] = digest
    assert verify_work_order_hash(data, tmp_path) is None
    artifacts["brief"].write_text("tampered\n", encoding="utf-8")
    with pytest.raises(CheckFailed, match="spec hash mismatch"):
        verify_work_order_hash(data, tmp_path)


def test_verify_work_order_hash_rejects_missing_artifact(tmp_path: Path) -> None:
    data = example()
    artifacts = make_artifacts(tmp_path, data)
    data["approval"]["spec_hash"] = compute_spec_hash(data, artifacts)
    artifacts["tasks"].unlink()
    with pytest.raises(CheckFailed, match="missing"):
        verify_work_order_hash(data, tmp_path)


def test_verify_work_order_hash_rejects_traversal(tmp_path: Path) -> None:
    data = example()
    make_artifacts(tmp_path, data)
    data["approval"]["spec_hash"] = "sha256:" + "0" * 64
    data["artifacts"]["brief"] = "../outside.md"
    with pytest.raises(CheckFailed, match="unsafe|escapes"):
        verify_work_order_hash(data, tmp_path)


def test_load_work_order_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_work_order(tmp_path / "missing.json")


def test_schema_file_parses() -> None:
    schema_path = REPO_ROOT / "schemas" / "work-order.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["title"] == "Specter Work Order"
    assert schema["properties"]["schema_version"]["const"] == 1
    assert schema["required"]


def test_validate_does_not_require_artifacts_to_exist() -> None:
    # `work-order validate` is structural; `verify_work_order_hash` is the
    # artifact-aware gate. This keeps the checked-in example valid before its
    # spec bundle is materialized.
    data = example()
    assert data["approval"]["spec_hash"] == "sha256:" + "0" * 64
    assert validate_work_order(data) == []


def test_order_directory_name_must_match_work_order_id(tmp_path: Path) -> None:
    data = example()
    order_dir = tmp_path / ".specter" / "orders" / "wo-20261201-refunds"
    order_dir.mkdir(parents=True)
    path = order_dir / "work-order.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert validate_work_order(data, path=path) == []

    data["work_order_id"] = "wo-20261201-other"
    findings = validate_work_order(data, path=path)
    assert "ID_PATH_MISMATCH" in codes(findings)
    assert findings[0]["path"] == "$.work_order_id"
