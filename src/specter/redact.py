"""Detection and redaction of common secret patterns.

The CLI never stores raw command output without this pass, and ``verify`` uses
the same detection to fail when a feature artifact contains a recognisable
secret. Error messages identify the pattern and location, never the value.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

REDACTION_PREFIX = "[REDACTED:"
PLACEHOLDER_VALUES = (
    "redacted",
    "example",
    "changeme",
    "change-me",
    "dummy",
    "your-",
    "your_",
    "<",
    "${",
    "{{",
    "$",
)


@dataclass(frozen=True)
class SecretHit:
    """A detected secret without its value."""

    kind: str
    start: int
    end: int
    line: int

    def describe(self) -> str:
        return f"{self.kind} at line {self.line}"


@dataclass(frozen=True)
class _Pattern:
    kind: str
    regex: re.Pattern[str]


_PATTERNS = (
    _Pattern(
        "pem-private-key",
        re.compile(
            r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*?"
            r"-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
        ),
    ),
    _Pattern(
        "aws-access-key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    _Pattern(
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    _Pattern(
        "slack-token",
        re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    _Pattern(
        "stripe-key",
        re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}\b"),
    ),
    _Pattern(
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    _Pattern(
        "bearer-token",
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    ),
    _Pattern(
        "database-url",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://"
            r"[^\s:/@]+:[^\s@/]+@[^\s]+"
        ),
    ),
)

_ASSIGNMENT_RE = re.compile(
    r"(?P<key>\b[A-Za-z0-9_.-]{0,60}"
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|ACCESS[_-]?KEY|PRIVATE[_-]?KEY)"
    r"[A-Za-z0-9_.-]{0,60})"
    r"(?P<separator>\s*[:=]\s*)"
    r"(?P<quote>[\"']?)"
    r"(?P<value>[^\s\"'`,;]+)"
    r"(?P=quote)",
    re.IGNORECASE,
)


def find_secrets(text: str) -> list[SecretHit]:
    """Return all recognised secrets in ``text``, without exposing values."""

    hits: list[SecretHit] = []
    for pattern in _PATTERNS:
        for match in pattern.regex.finditer(text):
            hits.append(_hit(pattern.kind, match.start(), match.end(), text))
    for match in _ASSIGNMENT_RE.finditer(text):
        value = match.group("value")
        if _looks_like_secret(value):
            hits.append(_hit("secret-assignment", match.start("value"), match.end("value"), text))
    hits.sort(key=lambda hit: (hit.start, hit.kind))
    return hits


def scan_for_secrets(text: str) -> list[SecretHit]:
    """Alias used by verification code."""

    return find_secrets(text)


def redact_text(text: str) -> tuple[str, int]:
    """Replace recognised secrets with stable placeholders.

    Returns the redacted text and the number of replacements. Known token
    patterns are applied before the generic assignment heuristic so a token is
    labelled with the most specific kind.
    """

    redacted = text
    count = 0
    for pattern in _PATTERNS:
        redacted, replacements = pattern.regex.subn(f"{REDACTION_PREFIX}{pattern.kind}]", redacted)
        count += replacements

    assignment_replacements = 0

    def replace_assignment(match: re.Match[str]) -> str:
        nonlocal assignment_replacements
        value = match.group("value")
        if not _looks_like_secret(value):
            return match.group(0)
        assignment_replacements += 1
        return (
            match.group("key")
            + match.group("separator")
            + match.group("quote")
            + f"{REDACTION_PREFIX}secret-assignment]"
            + match.group("quote")
        )

    redacted = _ASSIGNMENT_RE.sub(replace_assignment, redacted)
    count += assignment_replacements
    return redacted, count


def redact_argv(argv: tuple[str, ...] | list[str]) -> tuple[list[str], int]:
    """Redact secret-looking values from a command argument list."""

    cleaned: list[str] = []
    count = 0
    for item in argv:
        value, replacements = redact_text(item)
        cleaned.append(value)
        count += replacements
    return cleaned, count


def _looks_like_secret(value: str) -> bool:
    candidate = value.strip().strip("\"'")
    if len(candidate) < 16:
        return False
    lowered = candidate.casefold()
    if any(lowered.startswith(prefix) for prefix in PLACEHOLDER_VALUES):
        return False
    if REDACTION_PREFIX.casefold() in lowered:
        return False
    classes = 0
    if any(character.islower() for character in candidate):
        classes += 1
    if any(character.isupper() for character in candidate):
        classes += 1
    if any(character.isdigit() for character in candidate):
        classes += 1
    if any(not character.isalnum() for character in candidate):
        classes += 1
    if classes < 2:
        return False
    if len(set(candidate)) < 8:
        return False
    # Values that contain code punctuation are expressions, not literal
    # credentials (for example ``secret_findings = scan(...)``).
    if any(character in candidate for character in "()[]{}"):
        return False
    return _entropy(candidate) >= 3.0


def _entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = {character: value.count(character) for character in set(value)}
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def _hit(kind: str, start: int, end: int, text: str) -> SecretHit:
    return SecretHit(kind=kind, start=start, end=end, line=text.count("\n", 0, start) + 1)
