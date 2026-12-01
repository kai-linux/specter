"""Stage machine, approvals, blockage, and atomic persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from specter import util
from specter.errors import ConfigError, StateError
from specter.state import (
    approve,
    block,
    load_state,
    new_state,
    parse_state,
    save_state,
    transition,
    unblock,
)
from specter.util import parse_timestamp


def _feature_root(tmp_path: Path) -> Path:
    root = tmp_path
    (root / ".specter/local" / "features" / "demo").mkdir(parents=True)
    return root


def _planned() -> object:
    state = new_state("demo", title="Demo")
    transition(state, "specified")
    transition(state, "planned")
    return state


def test_new_state_is_draft() -> None:
    state = new_state("demo", title="Demo")
    assert state.stage == "draft"
    assert state.approvals == {}
    assert state.title == "Demo"
    assert parse_timestamp(state.updated_at) >= parse_timestamp(state.created_at)


def test_full_legal_path() -> None:
    state = _planned()
    approve(state, "design", "kai")
    assert state.stage == "approved"
    approve(state, "build", "kai")
    transition(state, "building")
    transition(state, "built")
    transition(state, "verified")
    assert state.stage == "verified"
    assert state.verified_at is not None


def test_illegal_transitions_are_rejected() -> None:
    state = new_state("demo")
    with pytest.raises(StateError):
        transition(state, "approved")
    with pytest.raises(StateError):
        transition(state, "building")
    state = _planned()
    with pytest.raises(StateError):
        transition(state, "verified")


def test_gate_order_is_enforced() -> None:
    state = new_state("demo")
    with pytest.raises(StateError):
        approve(state, "design", "kai")
    state = _planned()
    with pytest.raises(StateError):
        approve(state, "build", "kai")
    approve(state, "design", "kai")
    with pytest.raises(ConfigError):
        approve(state, "build", "")


def test_design_approval_is_idempotent_and_updates_actor() -> None:
    state = _planned()
    first = approve(state, "design", "kai")
    second = approve(state, "design", "ada")
    assert state.stage == "approved"
    assert state.approvals["design"].by == "ada"
    assert parse_timestamp(second.at) > parse_timestamp(first.at)


def test_block_requires_reason_and_restores_stage() -> None:
    state = new_state("demo")
    with pytest.raises(StateError):
        block(state, "")
    transition(state, "specified")
    transition(state, "planned")
    approve(state, "design", "kai")
    block(state, "waiting for API", by="kai")
    assert state.stage == "blocked"
    assert state.blocked_from == "approved"
    assert state.blocked_reason == "waiting for API"
    assert state.blocked_by == "kai"
    with pytest.raises(StateError):
        transition(state, "building")
    unblock(state, "API ready", by="ada")
    assert state.stage == "approved"
    assert state.blocked_reason is None
    assert state.last_unblocked is not None
    assert state.last_unblocked["reason"] == "API ready"
    assert state.last_unblocked["by"] == "ada"


def test_block_from_draft_is_rejected() -> None:
    state = new_state("demo")
    with pytest.raises(StateError):
        block(state, "not yet")


def test_blocking_twice_is_rejected() -> None:
    state = _planned()
    approve(state, "design", "kai")
    block(state, "hold")
    with pytest.raises(StateError):
        block(state, "again")


def test_timestamps_are_monotonic() -> None:
    state = new_state("demo")
    previous = parse_timestamp(state.updated_at)
    for stage in ("specified", "planned"):
        transition(state, stage)
        current = parse_timestamp(state.updated_at)
        assert current > previous
        previous = current


def test_state_round_trip_and_validation(tmp_path: Path) -> None:
    root = _feature_root(tmp_path)
    state = _planned()
    approve(state, "design", "kai")
    block(state, "hold", by="kai")
    save_state(root, state)
    loaded = load_state(root, "demo")
    assert loaded.stage == "blocked"
    assert loaded.blocked_from == "approved"
    assert loaded.approvals["design"].by == "kai"
    assert loaded.blocked_by == "kai"
    assert loaded.title == "Demo"


def test_corrupt_state_fails_closed(tmp_path: Path) -> None:
    root = _feature_root(tmp_path)
    path = root / ".specter/local" / "features" / "demo" / "state.json"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_state(root, "demo")


def test_missing_schema_version_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        parse_state(
            {
                "feature": "demo",
                "stage": "draft",
                "created_at": "2026-12-01T08:00:00Z",
                "updated_at": "2026-12-01T08:00:00Z",
                "approvals": {},
                "blocked_reason": None,
            },
            "demo",
        )


def test_unknown_stage_fails() -> None:
    state = new_state("demo").to_dict()
    state["stage"] = "teleported"
    with pytest.raises(ConfigError):
        parse_state(state, "demo")


def test_verified_state_requires_timestamp() -> None:
    state = _planned()
    approve(state, "design", "kai")
    approve(state, "build", "kai")
    transition(state, "building")
    transition(state, "built")
    transition(state, "verified")
    data = state.to_dict()
    del data["verified_at"]
    with pytest.raises(ConfigError):
        parse_state(data, "demo")


def test_interrupted_state_write_leaves_old_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _feature_root(tmp_path)
    state = new_state("demo")
    save_state(root, state)
    transition(state, "specified")

    def fail_replace(source: object, destination: object) -> None:
        raise OSError("simulated interruption")

    monkeypatch.setattr(util.os, "replace", fail_replace)
    with pytest.raises(OSError):
        save_state(root, state)
    loaded = load_state(root, "demo")
    assert loaded.stage == "draft"
    feature = root / ".specter/local" / "features" / "demo"
    assert list(feature.glob(".state.json.*.tmp")) == []
