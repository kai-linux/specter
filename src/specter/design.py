"""Structural validation for ``design.md``."""

from __future__ import annotations

import re

from specter.brief import (
    has_content,
    placeholder_issues,
    section_index,
    strip_comments,
    visible_lines,
)

REQUIRED_SECTIONS = (
    "approach",
    "interfaces",
    "data changes",
    "task breakdown",
    "test strategy",
    "rollback",
)
TEST_STRATEGY_RE = re.compile(
    r"\b(pytest|unittest|tox|nox|test|tests|testing|spec|unit|integration|e2e|"
    r"smoke|contract|property)\b",
    re.IGNORECASE,
)
NONE_VALUES = frozenset(
    {"none", "n/a", "na", "no", "no changes", "no data changes", "not applicable"}
)


def design_issues(text: str) -> list[str]:
    """Return all structural problems with a design document."""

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

    named = False
    for section_name in ("interfaces", "data changes"):
        sections = index.get(section_name, [])
        if not sections:
            continue
        for line in visible_lines(sections[0].body):
            compact = line.strip().strip("`*_ ").casefold().rstrip(".")
            if compact and compact not in NONE_VALUES:
                named = True
                break
        if named:
            break
    if not named:
        issues.append(
            "design must name at least one interface or data change; "
            "Interfaces and Data changes are both empty or say 'none'"
        )

    test_sections = index.get("test strategy", [])
    if test_sections:
        strategy = strip_comments(test_sections[0].body)
        if strategy.strip() and not TEST_STRATEGY_RE.search(strategy):
            issues.append("Test strategy must name the command or test type to be used")

    issues.extend(placeholder_issues(text))
    return issues
