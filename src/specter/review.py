"""Validation of the independent reviewer's ``review.json`` artifact."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from specter.errors import ConfigError
from specter.paths import feature_file, reject_hardlink, reject_symlink
from specter.util import read_json, require_actor

SCHEMA_VERSION = 1
SEVERITIES = ("blocker", "major", "minor")


@dataclass
class ReviewOutcome:
    """Result of inspecting a review artifact."""

    present: bool
    valid: bool
    issues: list[str] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def blockers(self) -> list[dict[str, Any]]:
        return [finding for finding in self.findings if finding.get("severity") == "blocker"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "present": self.present,
            "valid": self.valid,
            "findings": len(self.findings),
            "blockers": len(self.blockers),
            "issues": list(self.issues),
        }


def review_path(root: Path, slug: str) -> Path:
    return feature_file(root, slug, "review.json")


def inspect_review(root: Path, slug: str) -> ReviewOutcome:
    """Load and validate ``review.json`` without failing the whole command."""

    path = review_path(root, slug)
    if not path.exists():
        return ReviewOutcome(
            present=False,
            valid=False,
            issues=["review.json is missing; run an independent review first"],
        )
    try:
        reject_symlink(path, label=f"{slug}/review.json")
        reject_hardlink(path, label=f"{slug}/review.json")
        data = read_json(path, label=f"{slug}/review.json")
    except ConfigError as exc:
        return ReviewOutcome(present=True, valid=False, issues=[exc.message])
    issues = review_issues(data, slug)
    if issues:
        return ReviewOutcome(present=True, valid=False, issues=issues)
    findings = [dict(finding) for finding in data["findings"]]
    return ReviewOutcome(present=True, valid=True, findings=findings)


def review_issues(data: Any, slug: str) -> list[str]:
    """Return structural and safety problems with a review document."""

    issues: list[str] = []
    if not isinstance(data, dict):
        return ["review.json must contain a JSON object"]
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        issues.append(f"schema_version must be the integer {SCHEMA_VERSION}")
    if data.get("feature") != slug:
        issues.append(f"feature must be {slug!r}")
    try:
        require_actor(data.get("reviewer"), field="reviewer")
    except ConfigError as exc:
        issues.append(exc.message)
    findings = data.get("findings")
    if not isinstance(findings, list):
        return [*issues, "findings must be an array"]
    for index, finding in enumerate(findings):
        prefix = f"findings[{index}]"
        if not isinstance(finding, dict):
            issues.append(f"{prefix} must be an object")
            continue
        severity = finding.get("severity")
        if severity not in SEVERITIES:
            issues.append(f"{prefix}.severity must be one of {', '.join(SEVERITIES)}")
        code = finding.get("code")
        if not isinstance(code, str) or not code.strip():
            issues.append(f"{prefix}.code must be a non-empty string")
        message = finding.get("message")
        if not isinstance(message, str) or not message.strip():
            issues.append(f"{prefix}.message must be a non-empty string")
        path = finding.get("path")
        if path is not None:
            if not isinstance(path, str) or not path.strip():
                issues.append(f"{prefix}.path must be a non-empty string when present")
            else:
                pure = PurePosixPath(path.replace("\\", "/"))
                if pure.is_absolute() or ".." in pure.parts or "\x00" in path:
                    issues.append(f"{prefix}.path must be a relative path without '..'")
        line = finding.get("line")
        if line is not None and (type(line) is not int or line <= 0):
            issues.append(f"{prefix}.line must be a positive integer when present")
    return issues
