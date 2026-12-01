"""Secret-pattern detection, redaction, and false-positive controls."""

from __future__ import annotations

import pytest

from specter.redact import find_secrets, redact_text

FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_GITHUB = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
FAKE_STRIPE = "sk_" + "live_" + "abcdefghijklmnopqrstuvwx"
FAKE_SLACK = "xox" + "b-" + "123456789012-" + "abcdefghijkl"
FAKE_JWT = (
    "ey"
    + "JhbGciOiJIUzI1NiJ9."
    + "ey"
    + "JzdWIiOiIxMjM0NTY3ODkwIn0."
    + "abcdefghijklmnopqrstuvwxyz"
)
FAKE_DB = "postgres" + "://app:" + "supersecret" + "@db.example.com:5432/app"
FAKE_PEM = (
    "-----BEGIN "
    + "RSA PRIVATE KEY-----\n"
    + "FAKEKEYMATERIAL\n"
    + "-----END "
    + "RSA PRIVATE KEY-----"
)
FAKE_ASSIGNMENT = "API_KEY" + "=" + "Zx9Qw2Er4Ty6Ui8Op0As3Df5Gh7Jk1Lm"


@pytest.mark.parametrize(
    "text, kind",
    [
        (FAKE_AWS, "aws-access-key"),
        (FAKE_GITHUB, "github-token"),
        (FAKE_STRIPE, "stripe-key"),
        (FAKE_SLACK, "slack-token"),
        (FAKE_JWT, "jwt"),
        (FAKE_DB, "database-url"),
        (FAKE_PEM, "pem-private-key"),
    ],
)
def test_known_secret_patterns_are_detected(text: str, kind: str) -> None:
    hits = find_secrets(f"prefix {text} suffix")
    assert any(hit.kind == kind for hit in hits)
    assert all("FAKE" not in hit.describe() for hit in hits)


def test_assignment_heuristic_detects_high_entropy_values() -> None:
    hits = find_secrets(f"config line: {FAKE_ASSIGNMENT}")
    assert any(hit.kind == "secret-assignment" for hit in hits)


def test_redaction_removes_values_and_keeps_context() -> None:
    text = f"github={FAKE_GITHUB}\naws={FAKE_AWS}\nnormal=value"
    redacted, count = redact_text(text)
    assert FAKE_GITHUB not in redacted
    assert FAKE_AWS not in redacted
    assert "[REDACTED:github-token]" in redacted
    assert "[REDACTED:aws-access-key]" in redacted
    assert "normal=value" in redacted
    assert count == 2


@pytest.mark.parametrize(
    "text",
    [
        "timeout_seconds=600",
        "max_output_bytes=200000",
        "token: <YOUR_TOKEN_HERE>",
        "password=${DB_PASSWORD}",
        "secret: changeme",
        "test id 1234567890",
        "documentation uses ghp_... as a placeholder",
        "secret_findings = _scan_feature_secrets(root, slug)",
        "token = get_token()",
    ],
)
def test_obvious_non_secrets_are_not_redacted(text: str) -> None:
    redacted, count = redact_text(text)
    assert redacted == text
    assert count == 0


def test_find_secrets_reports_locations_without_values() -> None:
    text = f"line one\nkey: {FAKE_GITHUB}\n"
    hits = find_secrets(text)
    hit = next(hit for hit in hits if hit.kind == "github-token")
    assert hit.line == 2
    assert FAKE_GITHUB not in hit.describe()
