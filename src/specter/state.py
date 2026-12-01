"""Feature state, the legal stage machine, approvals, and atomic persistence."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from specter.errors import ConfigError, StateError
from specter.paths import feature_file, reject_hardlink, reject_symlink
from specter.util import (
    next_timestamp,
    parse_timestamp,
    read_json,
    require_actor,
    write_json,
)

SCHEMA_VERSION = 1
STAGES = (
    "draft",
    "specified",
    "planned",
    "approved",
    "building",
    "built",
    "verified",
    "blocked",
)
BLOCKABLE_STAGES = frozenset({"approved", "building", "built"})
GATES = ("design", "build")

LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"specified"}),
    "specified": frozenset({"planned"}),
    "planned": frozenset({"approved"}),
    "approved": frozenset({"building", "blocked"}),
    "building": frozenset({"built", "blocked"}),
    "built": frozenset({"verified", "blocked"}),
    "verified": frozenset(),
    "blocked": frozenset(),
}


@dataclass(frozen=True)
class Approval:
    """One human gate approval."""

    by: str
    at: str


@dataclass
class State:
    """Mutable feature state persisted as ``state.json``."""

    feature: str
    stage: str
    created_at: str
    updated_at: str
    approvals: dict[str, Approval] = field(default_factory=dict)
    title: str | None = None
    blocked_reason: str | None = None
    blocked_from: str | None = None
    blocked_by: str | None = None
    build_started_by: str | None = None
    build_started_at: str | None = None
    last_unblocked: dict[str, str] | None = None
    verified_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "feature": self.feature,
            "stage": self.stage,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "approvals": {
                gate: {"by": approval.by, "at": approval.at}
                for gate, approval in sorted(self.approvals.items())
            },
            "blocked_reason": self.blocked_reason,
        }
        if self.title is not None:
            data["title"] = self.title
        if self.blocked_from is not None:
            data["blocked_from"] = self.blocked_from
        if self.blocked_by is not None:
            data["blocked_by"] = self.blocked_by
        if self.build_started_by is not None:
            data["build_started_by"] = self.build_started_by
        if self.build_started_at is not None:
            data["build_started_at"] = self.build_started_at
        if self.last_unblocked is not None:
            data["last_unblocked"] = dict(self.last_unblocked)
        if self.verified_at is not None:
            data["verified_at"] = self.verified_at
        return data


def state_path(root: Path, slug: str) -> Path:
    """Return the container-checked state path for a feature."""

    return feature_file(root, slug, "state.json")


def load_state(root: Path, slug: str) -> State:
    """Load and validate a feature's state document."""

    path = state_path(root, slug)
    if not path.exists():
        raise ConfigError(
            f"state.json is missing for feature {slug!r}",
            hint="the feature directory is incomplete; run 'specter doctor'",
        )
    reject_symlink(path, label=f"{slug}/state.json")
    reject_hardlink(path, label=f"{slug}/state.json")
    data = read_json(path, label=f"{slug}/state.json")
    return parse_state(data, slug)


def parse_state(data: Any, slug: str) -> State:
    """Validate a decoded state document."""

    if not isinstance(data, dict):
        raise ConfigError(f"state.json for {slug!r} must contain a JSON object")
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise ConfigError(
            f"state.json schema_version must be the integer {SCHEMA_VERSION}, "
            f"got {schema_version!r}"
        )
    feature = data.get("feature")
    if feature != slug:
        raise ConfigError(f"state.json feature must be {slug!r}, got {feature!r}")
    stage = data.get("stage")
    if not isinstance(stage, str) or stage not in STAGES:
        raise ConfigError(f"state.json has unknown stage: {stage!r}")
    created_at = data.get("created_at")
    updated_at = data.get("updated_at")
    if not isinstance(created_at, str):
        raise ConfigError("state.json created_at must be a timestamp")
    if not isinstance(updated_at, str):
        raise ConfigError("state.json updated_at must be a timestamp")
    created = parse_timestamp(created_at, field="state.json created_at")
    updated = parse_timestamp(updated_at, field="state.json updated_at")
    if updated < created:
        raise ConfigError("state.json updated_at is earlier than created_at")

    raw_approvals = data.get("approvals", {})
    if not isinstance(raw_approvals, dict):
        raise ConfigError("state.json approvals must be an object")
    approvals: dict[str, Approval] = {}
    for gate, payload in raw_approvals.items():
        if gate not in GATES:
            raise ConfigError(f"state.json approvals contains unknown gate: {gate!r}")
        if not isinstance(payload, dict):
            raise ConfigError(f"state.json approvals.{gate} must be an object")
        by = payload.get("by")
        at = payload.get("at")
        if not isinstance(by, str) or not by.strip():
            raise ConfigError(f"state.json approvals.{gate}.by must be a non-empty string")
        if not isinstance(at, str):
            raise ConfigError(f"state.json approvals.{gate}.at must be a timestamp")
        parse_timestamp(at, field=f"state.json approvals.{gate}.at")
        approvals[gate] = Approval(by=by, at=at)

    title = data.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ConfigError("state.json title must be a non-empty string when present")

    blocked_reason = data.get("blocked_reason")
    if blocked_reason is not None and (
        not isinstance(blocked_reason, str) or not blocked_reason.strip()
    ):
        raise ConfigError("state.json blocked_reason must be a non-empty string when set")
    blocked_from = data.get("blocked_from")
    blocked_by = data.get("blocked_by")
    if blocked_by is not None and (not isinstance(blocked_by, str) or not blocked_by.strip()):
        raise ConfigError("state.json blocked_by must be a non-empty string when set")
    if stage == "blocked":
        if blocked_reason is None:
            raise ConfigError("blocked state must record blocked_reason")
        if blocked_from not in BLOCKABLE_STAGES:
            raise ConfigError("blocked state must record a valid blocked_from stage")
    else:
        if blocked_reason is not None:
            raise ConfigError("state.json blocked_reason must be null when not blocked")
        if blocked_from is not None:
            raise ConfigError("state.json blocked_from must be null when not blocked")
        if blocked_by is not None:
            raise ConfigError("state.json blocked_by must be null when not blocked")

    verified_at = data.get("verified_at")
    if verified_at is not None:
        if not isinstance(verified_at, str):
            raise ConfigError("state.json verified_at must be a timestamp")
        parse_timestamp(verified_at, field="state.json verified_at")
    if stage == "verified" and verified_at is None:
        raise ConfigError("verified state must record verified_at")

    build_started_by = data.get("build_started_by")
    build_started_at = data.get("build_started_at")
    if (build_started_by is None) != (build_started_at is None):
        raise ConfigError("state.json build_started_by and build_started_at must be set together")
    if build_started_by is not None:
        if not isinstance(build_started_by, str) or not build_started_by.strip():
            raise ConfigError("state.json build_started_by must be a non-empty string")
        if not isinstance(build_started_at, str):
            raise ConfigError("state.json build_started_at must be a timestamp")
        parse_timestamp(build_started_at, field="state.json build_started_at")

    last_unblocked = data.get("last_unblocked")
    if last_unblocked is not None:
        if not isinstance(last_unblocked, dict):
            raise ConfigError("state.json last_unblocked must be an object")
        reason = last_unblocked.get("reason")
        at = last_unblocked.get("at")
        if not isinstance(reason, str) or not reason.strip():
            raise ConfigError("state.json last_unblocked.reason must be non-empty")
        if not isinstance(at, str):
            raise ConfigError("state.json last_unblocked.at must be a timestamp")
        parse_timestamp(at, field="state.json last_unblocked.at")
        by = last_unblocked.get("by")
        if by is not None and (not isinstance(by, str) or not by.strip()):
            raise ConfigError("state.json last_unblocked.by must be a non-empty string")

    return State(
        feature=slug,
        stage=stage,
        created_at=created_at,
        updated_at=updated_at,
        approvals=approvals,
        title=title.strip() if isinstance(title, str) else None,
        blocked_reason=blocked_reason,
        blocked_from=blocked_from,
        blocked_by=blocked_by,
        build_started_by=build_started_by,
        build_started_at=build_started_at,
        last_unblocked=last_unblocked,
        verified_at=verified_at,
    )


def save_state(root: Path, state: State) -> None:
    """Persist state atomically with owner-only permissions."""

    path = state_path(root, state.feature)
    write_json(path, state.to_dict())


def new_state(slug: str, *, title: str | None = None) -> State:
    """Create the initial state for a feature in ``draft``."""

    now = next_timestamp(None)
    return State(
        feature=slug,
        stage="draft",
        created_at=now,
        updated_at=now,
        title=title,
    )


def transition(state: State, target: str, *, reason: str | None = None) -> bool:
    """Apply a legal stage transition.

    Returns true when the stage changed. ``blocked`` records the previous stage
    so an explicit ``unblock`` can restore it. Leaving ``blocked`` is not done
    through this function.
    """

    if target not in STAGES:
        raise StateError(f"unknown stage: {target!r}")
    if target == state.stage:
        return False
    if state.stage == "blocked":
        raise StateError("feature is blocked; use 'specter unblock' with a reason")
    if target == "blocked":
        if state.stage not in BLOCKABLE_STAGES:
            raise StateError(
                f"cannot block a feature in stage {state.stage!r}; "
                f"allowed from {', '.join(sorted(BLOCKABLE_STAGES))}"
            )
        cleaned = _reason(reason)
        state.blocked_from = state.stage
        state.blocked_reason = cleaned
        state.stage = "blocked"
        state.updated_at = next_timestamp(state.updated_at)
        return True
    allowed = LEGAL_TRANSITIONS[state.stage]
    if target not in allowed:
        raise StateError(
            f"illegal stage transition {state.stage!r} -> {target!r}",
            hint="use 'specter status' to see the next legal action",
        )
    state.stage = target
    state.updated_at = next_timestamp(state.updated_at)
    if target == "verified":
        state.verified_at = state.updated_at
    return True


def approve(state: State, gate: str, by: str) -> Approval:
    """Record a human approval, enforcing gate ordering.

    A design approval moves ``planned`` to ``approved``. Re-approving an
    already-recorded gate is idempotent for the stage machine but refreshes the
    recorded actor and time.
    """

    if gate not in GATES:
        raise StateError(f"unknown gate: {gate!r}")
    actor = require_actor(by, field="--by")
    if state.stage == "verified":
        raise StateError("a verified feature cannot be re-approved")
    if gate == "design":
        already_approved_later = (
            state.stage in {"approved", "building", "built"} and "design" in state.approvals
        )
        if state.stage != "planned" and not already_approved_later:
            raise StateError(
                f"design approval requires stage 'planned' (current: {state.stage!r})",
                hint="write the design and tasks, then run 'specter check plan'",
            )
    else:
        if "design" not in state.approvals:
            raise StateError(
                "build approval requires a recorded design approval",
                hint="run 'specter approve SLUG --gate design --by NAME' first",
            )
        if state.stage not in {"approved", "building", "built"}:
            raise StateError(
                f"build approval requires stage 'approved' or later (current: {state.stage!r})"
            )
    at = next_timestamp(state.updated_at)
    approval = Approval(by=actor, at=at)
    state.approvals[gate] = approval
    state.updated_at = at
    if gate == "design" and state.stage == "planned":
        transition(state, "approved")
    return approval


def block(state: State, reason: str, *, by: str | None = None) -> None:
    """Explicitly block a feature with a human-readable reason."""

    if state.stage == "blocked":
        raise StateError("feature is already blocked")
    actor = require_actor(by, field="--by") if by is not None else None
    cleaned = _reason(reason)
    transition(state, "blocked", reason=cleaned)
    if actor is not None:
        state.blocked_by = actor


def unblock(state: State, reason: str, *, by: str | None = None) -> None:
    """Resume a blocked feature to its previous stage with an explicit reason."""

    if state.stage != "blocked":
        raise StateError(f"feature is not blocked (current stage: {state.stage!r})")
    cleaned = _reason(reason)
    target = state.blocked_from
    if target not in BLOCKABLE_STAGES:
        raise StateError("blocked feature has no valid stage to resume to")
    actor = require_actor(by, field="--by") if by is not None else None
    at = next_timestamp(state.updated_at)
    record = {"reason": cleaned, "at": at}
    if actor is not None:
        record["by"] = actor
    state.stage = target
    state.blocked_reason = None
    state.blocked_from = None
    state.blocked_by = None
    state.last_unblocked = record
    state.updated_at = at


def _reason(reason: str | None) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise StateError("a non-empty reason is required")
    cleaned = reason.strip()
    if len(cleaned) > 1000:
        raise StateError("reason must be at most 1000 characters")
    if any(ord(character) < 32 and character not in "\n\t" for character in cleaned):
        raise StateError("reason must not contain control characters")
    return cleaned
