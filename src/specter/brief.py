"""Structural validation for ``brief.md`` and Markdown section helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

REQUIRED_SECTIONS = (
    "problem",
    "goals",
    "non goals",
    "acceptance criteria",
    "constraints",
    "risks",
)

HEADING_RE = re.compile(r"^( {0,3})(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
LIST_MARKER_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME)\b|\{\{[^{}\n]{1,80}\}\}|<[^<>\n]{1,80}>",
    re.IGNORECASE,
)
AUTOLINK_RE = re.compile(r"^<(?:(?:https?|mailto):|/)[^>]*>$", re.IGNORECASE)
KNOWN_HTML_TAGS = frozenset(
    {
        "a",
        "b",
        "br",
        "code",
        "div",
        "em",
        "i",
        "img",
        "li",
        "ol",
        "p",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
GIVEN_WHEN_THEN_RE = re.compile(
    r"\bgiven\b[\s\S]{0,600}?\bwhen\b[\s\S]{0,600}?\bthen\b", re.IGNORECASE
)
FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Section:
    """One Markdown section and its body."""

    title: str
    normalized: str
    line: int
    body: str


def normalize_heading(title: str) -> str:
    """Normalize a heading for tolerant matching."""

    cleaned = title.strip()
    cleaned = re.sub(r"^\d+[.)]\s+", "", cleaned)
    cleaned = re.sub(r"[*_`]", "", cleaned)
    cleaned = cleaned.rstrip(":").strip()
    cleaned = re.sub(r"[-_]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).casefold()


def parse_sections(text: str) -> list[Section]:
    """Split Markdown into level-agnostic sections, ignoring fenced code."""

    sections: list[Section] = []
    current_title: str | None = None
    current_line = 0
    current_body: list[str] = []
    in_fence = False
    for line_number, line in enumerate(text.splitlines(), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        match = None if in_fence else HEADING_RE.match(line)
        if match is not None:
            if current_title is not None:
                sections.append(
                    Section(
                        title=current_title,
                        normalized=normalize_heading(current_title),
                        line=current_line,
                        body="\n".join(current_body),
                    )
                )
            current_title = match.group(3).strip()
            current_line = line_number
            current_body = []
            continue
        if current_title is not None:
            current_body.append(line)
    if current_title is not None:
        sections.append(
            Section(
                title=current_title,
                normalized=normalize_heading(current_title),
                line=current_line,
                body="\n".join(current_body),
            )
        )
    return sections


def section_index(text: str) -> dict[str, list[Section]]:
    index: dict[str, list[Section]] = {}
    for section in parse_sections(text):
        index.setdefault(section.normalized, []).append(section)
    return index


def strip_comments(text: str) -> str:
    return COMMENT_RE.sub("", text)


def visible_lines(body: str) -> list[str]:
    """Return non-empty content lines with comments and list markers removed."""

    visible: list[str] = []
    for line in strip_comments(body).splitlines():
        cleaned = LIST_MARKER_RE.sub("", line.strip())
        cleaned = cleaned.strip()
        if cleaned:
            visible.append(cleaned)
    return visible


def has_content(body: str) -> bool:
    return any(re.search(r"[A-Za-z0-9]", line) for line in visible_lines(body))


def placeholder_issues(text: str) -> list[str]:
    """Find unresolved placeholders in visible Markdown."""

    issues: list[str] = []
    seen: set[tuple[str, int]] = set()
    for line_number, line in enumerate(strip_comments(text).splitlines(), start=1):
        for match in PLACEHOLDER_RE.finditer(line):
            token = match.group(0)
            if token.startswith("<") and token.endswith(">"):
                inner = token[1:-1].strip().casefold()
                if AUTOLINK_RE.match(token) or inner in KNOWN_HTML_TAGS:
                    continue
            key = (token.casefold(), line_number)
            if key in seen:
                continue
            seen.add(key)
            issues.append(f"unresolved placeholder {token!r} at line {line_number}")
    return issues


def brief_issues(text: str) -> list[str]:
    """Return all structural problems with a brief."""

    issues: list[str] = []
    index = section_index(text)
    for required in REQUIRED_SECTIONS:
        matches = index.get(required, [])
        if not matches:
            issues.append(f"missing required section: {required.title()}")
            continue
        if len(matches) > 1:
            issues.append(
                f"duplicate required section: {matches[0].title} "
                f"(lines {', '.join(str(section.line) for section in matches)})"
            )
        if not has_content(matches[0].body):
            issues.append(f"section is empty: {matches[0].title}")
    goals = index.get("goals", [])
    if goals and not has_content(goals[0].body):
        issues.append("Goals must contain at least one goal")
    acceptance = index.get("acceptance criteria", [])
    if acceptance:
        body = strip_comments(acceptance[0].body)
        if not GIVEN_WHEN_THEN_RE.search(body):
            issues.append(
                "Acceptance criteria need at least one criterion in "
                "'Given ... When ... Then ...' form"
            )
    issues.extend(placeholder_issues(text))
    return issues
