"""Review artifact validation and blocker handling."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from specter.review import inspect_review, review_issues
from tests.support import init_project, new_feature, write_review


def base_review(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "schema_version": 1,
        "feature": "add-discount",
        "reviewer": "independent-reviewer",
        "findings": [],
    }
    data.update(overrides)
    return data


def test_valid_review_has_no_issues() -> None:
    data = base_review(
        findings=[
            {
                "severity": "minor",
                "code": "STYLE",
                "message": "Consider a helper.",
                "path": "src/price.py",
                "line": 4,
            }
        ]
    )
    assert review_issues(data, "add-discount") == []


@pytest.mark.parametrize(
    "data, expected",
    [
        (base_review(schema_version=2), "schema_version"),
        (base_review(feature="other"), "feature"),
        (base_review(reviewer=""), "reviewer"),
        (base_review(findings={}), "findings"),
        (base_review(findings=[{"severity": "nope", "code": "X", "message": "m"}]), "severity"),
        (base_review(findings=[{"severity": "major", "code": "", "message": "m"}]), "code"),
        (base_review(findings=[{"severity": "major", "code": "X", "message": ""}]), "message"),
        (
            base_review(
                findings=[
                    {
                        "severity": "major",
                        "code": "X",
                        "message": "m",
                        "path": "../escape.py",
                    }
                ]
            ),
            "path",
        ),
        (
            base_review(findings=[{"severity": "major", "code": "X", "message": "m", "line": 0}]),
            "line",
        ),
    ],
)
def test_invalid_reviews_are_rejected(data: dict[str, object], expected: str) -> None:
    issues = review_issues(data, "add-discount")
    assert any(expected in issue for issue in issues)


def test_inspect_missing_review(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    outcome = inspect_review(tmp_path, "add-discount")
    assert outcome.present is False
    assert outcome.valid is False
    assert outcome.blockers == []
    assert "missing" in outcome.issues[0]


def test_inspect_blocker_review(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    write_review(
        tmp_path,
        findings=[
            {
                "severity": "blocker",
                "code": "AC_NOT_COVERED",
                "message": "Acceptance criterion 2 has no test.",
                "path": "tests/test_price.py",
                "line": 10,
            }
        ],
    )
    outcome = inspect_review(tmp_path, "add-discount")
    assert outcome.present is True
    assert outcome.valid is True
    assert len(outcome.blockers) == 1
    assert outcome.blockers[0]["code"] == "AC_NOT_COVERED"
    assert outcome.to_dict()["blockers"] == 1


def test_inspect_invalid_json(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    path = tmp_path / ".specter/local" / "features" / "add-discount" / "review.json"
    path.write_text("{bad", encoding="utf-8")
    outcome = inspect_review(tmp_path, "add-discount")
    assert outcome.present is True
    assert outcome.valid is False


def test_review_fixture_written_correctly(tmp_path: Path) -> None:
    init_project(tmp_path)
    new_feature(tmp_path)
    path = write_review(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["feature"] == "add-discount"
    assert data["findings"] == []
