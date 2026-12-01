"""Deterministic grill sessions for turning intent into an approved work order.

The CLI is the state machine: it stores answers, returns the next required
question, validates completeness, and freezes the approved order. It never calls
a model and never approves on the owner's behalf.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from specter.audit import record_event
from specter.contract import grill_session_dir, grill_sessions_dir, order_dir
from specter.errors import CheckFailed, ConfigError
from specter.redact import find_secrets
from specter.util import (
    atomic_write_text,
    ensure_private_dir,
    read_json,
    sha256_bytes,
    utc_now,
    write_json,
)
from specter.work_order import (
    AC_ID_RE,
    COMMAND_ID_RE,
    canonical_bytes,
    compute_security_privacy_hash,
    compute_spec_hash_from_contents,
    validate_work_order,
)

SCHEMA_VERSION = 1
REVIEW_OVERALLS = ("PASS", "FAIL", "INCONCLUSIVE")
PLACEHOLDER_RE = re.compile(r"<[^<>\n]{1,60}>")
HASH_RE = re.compile(r"sha256:[a-f0-9]{64}")
WEAK_AC_RE = re.compile(
    r"\b(better|clean|robust|user-friendly|works|improved|nice|fast)\b", re.IGNORECASE
)
OBSERVABLE_RE = re.compile(r"\b(WHEN|IF|WHILE|WHERE|Given)\b", re.IGNORECASE)
MITIGATION_SPLIT_RE = re.compile(r"\s+(?:—|–|->|;)\s+|\s+mitigation:\s*", re.IGNORECASE)
BANNED_ANSWERS = ("tbd", "todo", "???", "as discussed")
EXECUTION_DEFAULT: dict[str, Any] = {
    "adapter": "agent-os",
    "runner": "opencode",
    "agent": "builder",
    "timeout_seconds": 3600,
    "worktree_required": True,
}


@dataclass(frozen=True)
class Question:
    """One fixed grill question."""

    id: str
    section: str
    prompt: str
    required: bool = True
    kind: str = "text"
    min_length: int = 10
    follow_up: str = ""


QUESTION_TREE: tuple[Question, ...] = (
    Question(
        "q.problem",
        "Problem and people",
        "What problem are we solving, in one paragraph?",
        min_length=20,
        follow_up="Name the user-visible symptom, not the solution.",
    ),
    Question(
        "q.users",
        "Problem and people",
        "Who is affected, and what do they do today?",
        follow_up="Include the role and the current workaround.",
    ),
    Question("q.why_now", "Problem and people", "Why now, and what happens if we do nothing?"),
    Question(
        "q.outcome",
        "Outcome",
        "What observable outcome proves this worked?",
        min_length=20,
        follow_up="Describe behavior a test could assert.",
    ),
    Question(
        "q.success_metric",
        "Outcome",
        "What metric, event, or user-visible behavior will show success?",
    ),
    Question("q.in_scope", "Scope", "What is in scope for this work order?"),
    Question(
        "q.non_goals",
        "Scope",
        "What is explicitly out of scope? Give at least one item.",
        kind="list",
    ),
    Question(
        "q.dependencies", "Scope", "What must exist or be true before this can start?", kind="list"
    ),
    Question(
        "q.constraints",
        "Constraints",
        "What technical, policy, time, or compatibility constraints apply?",
        kind="list",
    ),
    Question(
        "q.nfr",
        "Constraints",
        "Any performance, security, privacy, accessibility, or operability limits?",
    ),
    Question(
        "q.acceptance",
        "Acceptance criteria",
        "Give each criterion in EARS or Given/When/Then form (3 to 7).",
        kind="list",
        follow_up="One criterion per line; make it observable.",
    ),
    Question(
        "q.acceptance_verification",
        "Acceptance criteria",
        "For each criterion, name the test or command that proves it.",
        kind="list",
        follow_up="Use 'AC-1: tests/test_x.py::test_y' or 'AC-1: command cmd-test'.",
    ),
    Question(
        "q.test_commands",
        "Test plan",
        "What exact test command(s) run in the repository?",
        kind="list",
        follow_up='One JSON argv array per line, e.g. cmd-test: ["python","-m","pytest","-q"].',
    ),
    Question(
        "q.red_green", "Test plan", "Which test should fail before the change and pass after?"
    ),
    Question(
        "q.fixtures",
        "Test plan",
        "What fixtures, seeds, or environment does the test need?",
        required=False,
        min_length=0,
    ),
    Question("q.risks", "Risks", "What could go wrong, and how do we mitigate it?", kind="list"),
    Question(
        "q.security_privacy",
        "Risks",
        "Any security, privacy, secrets, or data-handling concerns?",
        kind="list",
    ),
    Question("q.rollback", "Risks", "How do we undo or disable the change?"),
    Question(
        "q.repository",
        "Handoff",
        "Repository provider, URL, project/slug, and base branch?",
        follow_up='Answer as JSON: {"provider":"bitbucket","url":"...","base_branch":"main"}',
    ),
    Question(
        "q.tracker",
        "Handoff",
        "Jira project/key, issue type, labels, or GitHub/file equivalent?",
        follow_up='Answer as JSON: {"tracker":"jira","project_key":"PROJ","issue_type":"Task"}',
    ),
    Question(
        "q.code_host",
        "Handoff",
        "Bitbucket/GitHub/local, branch pattern, PR target?",
        follow_up=(
            'Answer as JSON: {"code_host":"bitbucket",'
            '"branch_pattern":"feature/{work_order_id}","pr_target":"main"}'
        ),
    ),
    Question(
        "q.owner",
        "Handoff",
        "Who owns the intent and approves the spec?",
        min_length=2,
        follow_up='Plain name, or JSON: {"name":"Kai","team":"Delivery"}',
    ),
    Question(
        "q.approval",
        "Approval",
        "Does the owner approve these exact spec and security/privacy hashes?",
    ),
)


class DerivationError(ConfigError):
    """An answer cannot be turned into a contract field."""

    def __init__(self, code: str, path: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.path = path


def question(question_id: str) -> Question:
    for item in QUESTION_TREE:
        if item.id == question_id:
            return item
    raise ConfigError(
        f"unknown grill question: {question_id!r}",
        hint="run 'specter grill next' to see the next required question",
    )


def start_session(
    root: Path,
    *,
    intent: str,
    owner: str,
    source_ref: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Create a new open session and return it."""

    clean_intent = " ".join(str(intent).split())
    clean_owner = str(owner).strip()
    if not clean_intent:
        raise ConfigError("--intent must not be empty")
    if not clean_owner:
        raise ConfigError("--owner must not be empty")
    timestamp = now or utc_now()
    sessions = grill_sessions_dir(root)
    sessions.mkdir(parents=True, exist_ok=True)
    session_id = _new_session_id(sessions, timestamp, clean_intent)
    session = {
        "schema_version": SCHEMA_VERSION,
        "session_id": session_id,
        "created_at": timestamp,
        "updated_at": timestamp,
        "intent": clean_intent,
        "owner": {"name": clean_owner},
        "status": "open",
        "answers": {},
        "acceptance_criteria": [],
        "open_questions": [],
        "approval": None,
        "spec_hash": None,
        "work_order_id": None,
    }
    if source_ref:
        session["source"] = {"kind": "intent", "ref": str(source_ref)}
    directory = grill_session_dir(root, session_id)
    ensure_private_dir(directory)
    write_json(directory / "session.json", session)
    return session


def load_session(root: Path, session_id: str) -> dict[str, Any]:
    """Load and validate one grill session."""

    path = grill_session_dir(root, session_id) / "session.json"
    if not path.is_file():
        raise ConfigError(f"grill session not found: {session_id}")
    data = read_json(path, label="grill session")
    if not isinstance(data, dict):
        raise ConfigError(f"grill session must be a JSON object: {path}")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ConfigError(f"unsupported grill session schema: {data.get('schema_version')!r}")
    if data.get("session_id") != session_id:
        raise ConfigError(f"grill session id does not match its directory: {session_id}")
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise ConfigError("grill session answers must be an object")
    return data


def save_session(root: Path, session: dict[str, Any]) -> None:
    """Persist a session atomically."""

    session["updated_at"] = utc_now()
    directory = grill_session_dir(root, str(session["session_id"]))
    ensure_private_dir(directory)
    write_json(directory / "session.json", session)


def next_question(session: dict[str, Any]) -> Question | None:
    """Return the next unanswered required question, or ``None`` when done."""

    answers = session.get("answers", {})
    for item in QUESTION_TREE:
        if not item.required:
            continue
        if not _has_answer(answers, item.id):
            return item
    return None


def progress(session: dict[str, Any]) -> dict[str, int]:
    """Return answered/required counts for display."""

    answers = session.get("answers", {})
    required = [item for item in QUESTION_TREE if item.required]
    answered = sum(1 for item in required if _has_answer(answers, item.id))
    return {"answered": answered, "required": len(required)}


def record_answer(
    root: Path,
    session_id: str,
    question_id: str,
    answers: list[str],
    *,
    open_question: bool = False,
) -> dict[str, Any]:
    """Record one answer, or mark the question open when the owner cannot answer."""

    item = question(question_id)
    values = [str(value) for value in answers if str(value).strip()]
    if not values:
        raise ConfigError(f"answer for {question_id} must not be empty")
    session = load_session(root, session_id)
    stored: str | list[str]
    if item.kind == "list" and not open_question:
        items: list[str] = []
        for value in values:
            items.extend(_split_list_answer(value))
        if not items:
            raise ConfigError(f"answer for {question_id} must contain at least one item")
        stored = items
    else:
        stored = "\n".join(values)
    session["answers"][question_id] = stored
    open_questions = [
        existing for existing in session.get("open_questions", []) if existing != question_id
    ]
    if open_question:
        open_questions.append(question_id)
    session["open_questions"] = sorted(set(open_questions))
    if session.get("status") == "ready":
        session["status"] = "open"
    save_session(root, session)
    upcoming = next_question(session)
    return {
        "session": session,
        "question": item,
        "next": upcoming,
    }


def check_session(root: Path, session_id: str) -> dict[str, Any]:
    """Validate a session, update its status, and return findings and the hash."""

    session = load_session(root, session_id)
    findings = _validate(session)
    errors = [finding for finding in findings if finding["severity"] == "error"]
    spec_hash: str | None
    try:
        work_order = _build_work_order(session, approval=_pending_approval(session))
        artifacts = _render_artifacts(session, work_order["work_order_id"])
        spec_hash = compute_spec_hash_from_contents(
            work_order, {name: bytes for name, bytes in artifacts.items()}
        )
        security_privacy_hash = compute_security_privacy_hash(work_order)
        session["spec_hash"] = spec_hash
        session["security_privacy_hash"] = security_privacy_hash
        session["work_order_id"] = work_order["work_order_id"]
        session["acceptance_criteria"] = work_order["acceptance_criteria"]
    except DerivationError as exc:
        if not any(finding["code"] == exc.code for finding in findings):
            findings.append(
                {
                    "code": exc.code,
                    "path": exc.path,
                    "message": exc.message,
                    "severity": "error",
                }
            )
        spec_hash = session.get("spec_hash")
    errors = [finding for finding in findings if finding["severity"] == "error"]
    approval = session.get("approval")
    if not errors and isinstance(approval, dict) and approval.get("spec_hash") == spec_hash:
        status = "approved"
    else:
        status = "ready" if not errors else "open"
    session["status"] = status
    save_session(root, session)
    upcoming = next_question(session)
    return {
        "session": session,
        "status": status,
        "ok": not errors,
        "findings": _sort_findings(findings),
        "next": upcoming,
        "spec_hash": spec_hash,
        "security_privacy_hash": session.get("security_privacy_hash"),
        "review": _review_summary(session),
        "work_order_id": session.get("work_order_id"),
        "progress": progress(session),
    }


def record_review(
    root: Path,
    session_id: str,
    *,
    reviewer: str,
    overall: str,
    findings: list[dict[str, Any]],
    accepted_by: str | None = None,
    accepted_reason: str | None = None,
) -> dict[str, Any]:
    """Record the adversarial review result for a session.

    A non-PASS review requires an explicit owner acceptance; otherwise it can
    never be used to finalize. The review is bound to the current spec and
    security/privacy hashes, so changing the spec makes the review stale.
    """

    if overall not in REVIEW_OVERALLS:
        raise ConfigError(f"review overall must be one of {', '.join(REVIEW_OVERALLS)}")
    clean_reviewer = str(reviewer).strip()
    if not clean_reviewer:
        raise ConfigError("reviewer must not be empty")
    if not isinstance(findings, list) or any(not isinstance(item, dict) for item in findings):
        raise ConfigError("review findings must be a JSON array of objects")
    findings_text = json.dumps(findings, ensure_ascii=False, sort_keys=True)
    if find_secrets(findings_text):
        raise ConfigError("review findings contain a secret pattern")
    clean_accepted_by = str(accepted_by).strip() if accepted_by else None
    clean_accepted_reason = str(accepted_reason).strip() if accepted_reason else None
    if overall == "PASS":
        if any(str(item.get("severity", "")).casefold() == "critical" for item in findings):
            raise ConfigError("a PASS review cannot contain a critical finding")
        if clean_accepted_by or clean_accepted_reason:
            raise ConfigError("a PASS review must not record an accepted risk")
    else:
        if not clean_accepted_by or not clean_accepted_reason:
            raise ConfigError("a non-PASS review requires --accepted-by and --accepted-reason")

    checked = check_session(root, session_id)
    blocking = [
        finding
        for finding in checked["findings"]
        if finding["severity"] == "error"
        and not (finding["code"] == "QUESTION_MISSING" and finding["path"] == "answers.q.approval")
    ]
    if blocking:
        first = blocking[0]
        raise CheckFailed(
            f"cannot record a review while the session has errors: "
            f"{first['code']} {first['message']}",
            hint="resolve the findings from 'specter grill check' first",
        )
    spec_hash = checked.get("spec_hash")
    security_hash = checked.get("security_privacy_hash")
    if not spec_hash or not security_hash:
        raise CheckFailed("cannot record a review before the spec hashes are computable")

    session = load_session(root, session_id)
    review = {
        "reviewer": clean_reviewer,
        "at": utc_now(),
        "overall": overall,
        "findings": findings,
        "findings_hash": "sha256:" + sha256_bytes(canonical_bytes(findings)),
        "spec_hash": spec_hash,
        "security_privacy_hash": security_hash,
        "accepted_by": clean_accepted_by,
        "accepted_reason": clean_accepted_reason,
    }
    session["review"] = review
    save_session(root, session)
    record_event(
        root,
        "grill.reviewed",
        {
            "session_id": session_id,
            "reviewer": clean_reviewer,
            "overall": overall,
            "findings_hash": review["findings_hash"],
            "spec_hash": spec_hash,
            "security_privacy_hash": security_hash,
            "accepted": bool(clean_accepted_by),
        },
    )
    return {"session": session, "review": review}


def finalize_session(
    root: Path,
    session_id: str,
    *,
    by: str,
    confirm_hash: str,
    confirm_security_hash: str,
) -> dict[str, Any]:
    """Write the approved work order after exact spec and security hash confirmation."""

    approver = str(by).strip()
    if not approver:
        raise ConfigError("--by must not be empty")
    if not HASH_RE.fullmatch(confirm_hash):
        raise ConfigError("--confirm-hash must look like sha256:<64 lowercase hex>")
    if not HASH_RE.fullmatch(confirm_security_hash):
        raise ConfigError("--confirm-security-hash must look like sha256:<64 lowercase hex>")
    checked = check_session(root, session_id)
    if not checked["ok"]:
        first = checked["findings"][0] if checked["findings"] else None
        detail = f": {first['code']} {first['message']}" if first else ""
        raise CheckFailed(
            f"grill session is not ready to finalize{detail}",
            hint="run 'specter grill check'",
        )

    session = load_session(root, session_id)
    work_order = _build_work_order(session, approval=_pending_approval(session))
    artifacts = _render_artifacts(session, work_order["work_order_id"])
    computed = compute_spec_hash_from_contents(
        work_order, {name: bytes for name, bytes in artifacts.items()}
    )
    computed_security = compute_security_privacy_hash(work_order)
    if confirm_hash != computed:
        raise CheckFailed(
            "confirm hash does not match the spec: "
            f"owner confirmed {confirm_hash}, computed {computed}",
            hint="show the owner the hash from 'specter grill check' and ask again",
        )
    if confirm_security_hash != computed_security:
        raise CheckFailed(
            "confirm security hash does not match the obligations: "
            f"owner confirmed {confirm_security_hash}, computed {computed_security}",
            hint="show the owner both hashes from 'specter grill check' and ask again",
        )

    existing = session.get("approval")
    if isinstance(existing, dict):
        if (
            existing.get("spec_hash") == computed
            and existing.get("security_privacy_hash") == computed_security
            and existing.get("by") == approver
        ):
            return _finalize_summary(root, session, computed, computed_security, already=True)
        raise CheckFailed(
            "session is already approved with a different hash or approver",
            hint="start a new grill session for a changed spec",
        )

    review = session.get("review")
    if not isinstance(review, dict):
        raise CheckFailed(
            "the adversarial review is not recorded",
            hint="run 'specter grill review --session ... --overall PASS ...' first",
        )
    if review.get("overall") != "PASS" and not (
        review.get("accepted_by") and review.get("accepted_reason")
    ):
        raise CheckFailed(
            "the adversarial review did not pass and no owner acceptance is recorded",
            hint="resolve the findings or record '--accepted-by/--accepted-reason'",
        )
    if (
        review.get("spec_hash") != computed
        or review.get("security_privacy_hash") != computed_security
    ):
        raise CheckFailed(
            "the adversarial review is stale: the spec changed after review",
            hint="run 'specter grill review' again against the current spec",
        )

    directory = order_dir(root, work_order["work_order_id"])
    if directory.exists():
        raise ConfigError(
            f"order already exists: {directory}",
            hint="start a new grill session with a different intent",
        )

    approval = {
        "by": approver,
        "at": utc_now(),
        "spec_hash": computed,
        "security_privacy_hash": computed_security,
        "hash_algorithm": "sha256",
    }
    work_order["approval"] = approval
    findings = validate_work_order(work_order)
    if findings:
        first = findings[0]
        raise CheckFailed(
            "generated work order is invalid: "
            f"{first['code']} at {first['path']}: {first['message']}"
        )

    ensure_private_dir(directory)
    for name, content in artifacts.items():
        filename = _artifact_filename(name)
        atomic_write_text(directory / filename, content.decode("utf-8"))
    write_json(
        directory / "spec-bundle.json",
        _spec_bundle(work_order, artifacts),
    )
    write_json(directory / "work-order.json", work_order)
    write_json(
        directory / "approval.json",
        {"session_id": session_id, **approval},
    )
    session["status"] = "approved"
    session["approval"] = approval
    session["spec_hash"] = computed
    session["security_privacy_hash"] = computed_security
    session["work_order_id"] = work_order["work_order_id"]
    save_session(root, session)
    record_event(
        root,
        "work_order.approved",
        {
            "work_order_id": work_order["work_order_id"],
            "spec_hash": computed,
            "security_privacy_hash": computed_security,
            "session_id": session_id,
            "by": approver,
            "source": "grill",
        },
    )
    return _finalize_summary(root, session, computed, computed_security, already=False)


def build_work_order(session: dict[str, Any]) -> dict[str, Any]:
    """Expose the deterministic work order for a session (used by tests)."""

    return _build_work_order(session, approval=_pending_approval(session))


def render_artifacts(session: dict[str, Any]) -> dict[str, bytes]:
    """Expose the deterministic artifact bytes for a session (used by tests)."""

    work_order = _build_work_order(session, approval=_pending_approval(session))
    return _render_artifacts(session, work_order["work_order_id"])


def _validate(session: dict[str, Any]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    answers = session.get("answers", {})
    for item in QUESTION_TREE:
        answer = answers.get(item.id)
        if item.required and not _has_answer(answers, item.id):
            findings.append(
                _finding("QUESTION_MISSING", f"answers.{item.id}", "required answer is missing")
            )
            continue
        if answer is None:
            continue
        text = _answer_text(answer)
        if text and len(text) < item.min_length:
            findings.append(
                _finding(
                    "ANSWER_TOO_SHORT",
                    f"answers.{item.id}",
                    f"must be at least {item.min_length} characters",
                )
            )
        elif item.required and 0 < len(text) < 20:
            findings.append(
                _finding(
                    "ANSWER_WEAK",
                    f"answers.{item.id}",
                    "answer is shorter than 20 characters; challenge it or add detail",
                    severity="warning",
                )
            )
        lowered = text.casefold()
        for banned in BANNED_ANSWERS:
            if banned in lowered:
                findings.append(
                    _finding(
                        "ANSWER_PLACEHOLDER", f"answers.{item.id}", f"answer contains {banned!r}"
                    )
                )
        if PLACEHOLDER_RE.search(text):
            findings.append(
                _finding(
                    "ANSWER_PLACEHOLDER", f"answers.{item.id}", "answer contains a <placeholder>"
                )
            )

    for open_question in sorted(set(session.get("open_questions", []))):
        findings.append(
            _finding(
                "OPEN_QUESTION", f"open_questions.{open_question}", "open questions block finalize"
            )
        )

    answer_text = json.dumps(answers, ensure_ascii=False, sort_keys=True)
    for hit in find_secrets(answer_text):
        findings.append(
            _finding("SECRET_IN_ANSWER", "answers", f"answer looks like a secret ({hit.kind})")
        )

    try:
        work_order = _build_work_order(session, approval=_pending_approval(session))
        artifacts = _render_artifacts(session, work_order["work_order_id"])
        spec_hash = compute_spec_hash_from_contents(
            work_order, {name: bytes for name, bytes in artifacts.items()}
        )
    except DerivationError as exc:
        findings.append(_finding(exc.code, exc.path, exc.message))
        return findings

    for finding in validate_work_order(work_order):
        findings.append(
            _finding(
                "WORK_ORDER_" + finding["code"],
                finding["path"],
                finding["message"],
            )
        )

    criteria = work_order["acceptance_criteria"]
    if not 3 <= len(criteria) <= 7:
        findings.append(
            _finding("AC_COUNT", "$.acceptance_criteria", "the grill requires 3 to 7 criteria")
        )
    for criterion in criteria:
        if WEAK_AC_RE.search(criterion["statement"]) and not OBSERVABLE_RE.search(
            criterion["statement"]
        ):
            findings.append(
                _finding(
                    "AC_WEAK",
                    f"$.acceptance_criteria.{criterion['id']}",
                    "criterion uses a subjective adjective; make it observable",
                    severity="warning",
                )
            )

    approval_answer = _answer_text(answers.get("q.approval", ""))
    if approval_answer:
        approved_hashes = set(HASH_RE.findall(approval_answer))
        security_hash = compute_security_privacy_hash(work_order)
        if spec_hash not in approved_hashes:
            findings.append(
                _finding(
                    "APPROVAL_HASH_MISSING",
                    "answers.q.approval",
                    f"approval must contain the spec hash {spec_hash}",
                )
            )
        if security_hash not in approved_hashes:
            findings.append(
                _finding(
                    "APPROVAL_SECURITY_HASH_MISSING",
                    "answers.q.approval",
                    f"approval must contain the security/privacy hash {security_hash}",
                )
            )
        mismatched = approved_hashes - {spec_hash, security_hash}
        if mismatched:
            findings.append(
                _finding(
                    "APPROVAL_HASH_MISMATCH",
                    "answers.q.approval",
                    "approval contains an unknown hash: " + ", ".join(sorted(mismatched)),
                )
            )
    return _sort_findings(findings)


def _build_work_order(session: dict[str, Any], *, approval: dict[str, Any]) -> dict[str, Any]:
    answers = session.get("answers", {})
    intent = str(session.get("intent") or "").strip()
    created_at = str(session.get("created_at") or "")
    work_order_id = _work_order_id(created_at, intent)

    criteria = _acceptance_criteria(answers)
    commands = _commands(answers)
    test_plan = _test_plan(answers, criteria, commands)
    owner = _owner(answers.get("q.owner"))
    repository = _json_answer(
        "q.repository", answers.get("q.repository"), required_keys=("provider", "base_branch")
    )
    tracker = _tracker(answers.get("q.tracker"))
    code_host = _code_host(answers.get("q.code_host"))
    handoff = dict(tracker)
    handoff.update(code_host)

    constraints = _answer_lines(answers.get("q.constraints"))
    nfr = _answer_text(answers.get("q.nfr", "")).strip()
    if nfr:
        constraints.append(nfr)

    work_order: dict[str, Any] = {
        "schema_version": 1,
        "work_order_id": work_order_id,
        "created_at": created_at,
        "owner": owner,
        "repository": repository,
        "goal": _answer_text(answers.get("q.outcome", "")).strip(),
        "non_goals": _answer_lines(answers.get("q.non_goals")),
        "constraints": constraints,
        "acceptance_criteria": criteria,
        "test_plan": test_plan,
        "risks": _risks(answers.get("q.risks")),
        "security_privacy": _security(answers.get("q.security_privacy")),
        "handoff": handoff,
        "execution": dict(EXECUTION_DEFAULT),
        "approval": approval,
        "artifacts": {
            "brief": f".specter/orders/{work_order_id}/brief.md",
            "design": f".specter/orders/{work_order_id}/design.md",
            "tasks": f".specter/orders/{work_order_id}/tasks.json",
            "test_plan": f".specter/orders/{work_order_id}/test-plan.json",
        },
    }
    source = session.get("source")
    if isinstance(source, dict) and source.get("ref"):
        work_order["source"] = source
    return work_order


def _acceptance_criteria(answers: dict[str, Any]) -> list[dict[str, Any]]:
    statements = _answer_lines(answers.get("q.acceptance"))
    if not statements:
        raise DerivationError(
            "AC_MISSING", "answers.q.acceptance", "no acceptance criteria were recorded"
        )
    if not 3 <= len(statements) <= 7:
        raise DerivationError(
            "AC_COUNT",
            "answers.q.acceptance",
            f"the grill requires 3 to 7 criteria, got {len(statements)}",
        )
    verifications = _verifications(answers.get("q.acceptance_verification"), len(statements))
    criteria: list[dict[str, Any]] = []
    for index, statement in enumerate(statements, start=1):
        criterion_id = f"AC-{index}"
        verification = verifications.get(criterion_id)
        if verification is None:
            raise DerivationError(
                "AC_VERIFICATION",
                "answers.q.acceptance_verification",
                f"{criterion_id} has no verification",
            )
        criteria.append(
            {
                "id": criterion_id,
                "statement": statement,
                "format": _ac_format(statement),
                "priority": "must",
                "verification": verification,
            }
        )
    return criteria


def _verifications(value: Any, count: int) -> dict[str, dict[str, str]]:
    lines = _answer_lines(value)
    result: dict[str, dict[str, str]] = {}
    next_index = 1
    for line in lines:
        match = re.match(r"^(AC-\d+)\s*[:>\-–]+\s*(.+)$", line)
        if match:
            criterion_id = match.group(1)
            reference = match.group(2).strip()
        else:
            criterion_id = f"AC-{next_index}"
            reference = line.strip()
            next_index += 1
        if not AC_ID_RE.fullmatch(criterion_id):
            raise DerivationError(
                "AC_VERIFICATION",
                "answers.q.acceptance_verification",
                f"bad criterion id {criterion_id!r}",
            )
        kind = "test"
        lowered = reference.casefold()
        for prefix in ("test", "command", "manual"):
            if lowered.startswith(prefix + " "):
                kind = prefix
                reference = reference[len(prefix) + 1 :].strip()
                break
        if not reference:
            raise DerivationError(
                "AC_VERIFICATION",
                "answers.q.acceptance_verification",
                f"{criterion_id} has an empty verification",
            )
        result[criterion_id] = {"kind": kind, "ref": reference}
    if len(result) != count:
        raise DerivationError(
            "AC_VERIFICATION",
            "answers.q.acceptance_verification",
            f"expected {count} verifications, got {len(result)}",
        )
    return result


def _commands(answers: dict[str, Any]) -> list[dict[str, Any]]:
    lines = _answer_lines(answers.get("q.test_commands"))
    if not lines:
        raise DerivationError(
            "COMMAND_MISSING", "answers.q.test_commands", "no test commands were recorded"
        )
    commands: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, line in enumerate(lines):
        command_id: str | None = None
        payload = line.strip()
        match = re.match(r"^(cmd-[a-z0-9-]+)\s*:\s*(.+)$", payload)
        if match:
            command_id = match.group(1)
            payload = match.group(2).strip()
        try:
            argv = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise DerivationError(
                "COMMAND_ARGV",
                "answers.q.test_commands",
                f"command {index + 1} must be a JSON argv array: {exc.msg}",
            ) from exc
        if (
            not isinstance(argv, list)
            or not argv
            or not all(isinstance(part, str) and part for part in argv)
        ):
            raise DerivationError(
                "COMMAND_ARGV",
                "answers.q.test_commands",
                f"command {index + 1} must be a non-empty JSON array of non-empty strings",
            )
        if command_id is None:
            command_id = "cmd-test" if index == 0 else "cmd-extra-" + str(index)
        if not COMMAND_ID_RE.fullmatch(command_id):
            raise DerivationError(
                "COMMAND_ID", "answers.q.test_commands", f"invalid command id {command_id!r}"
            )
        if command_id in seen:
            raise DerivationError(
                "COMMAND_ID", "answers.q.test_commands", f"duplicate command id {command_id!r}"
            )
        seen.add(command_id)
        commands.append({"id": command_id, "argv": argv, "timeout_seconds": 600, "expect": "pass"})
    return commands


def _test_plan(
    answers: dict[str, Any], criteria: list[dict[str, Any]], commands: list[dict[str, Any]]
) -> dict[str, Any]:
    command_ids = [command["id"] for command in commands]
    acceptance_map: list[dict[str, Any]] = []
    for criterion in criteria:
        verification = criterion["verification"]
        mapped = command_ids[0]
        if verification["kind"] == "command" and verification["ref"] in command_ids:
            mapped = verification["ref"]
        entry: dict[str, Any] = {"criterion": criterion["id"], "commands": [mapped]}
        if verification["kind"] == "test":
            path = verification["ref"].split("::", 1)[0].strip()
            if path:
                entry["test_paths"] = [path]
        acceptance_map.append(entry)
    red_green_text = _answer_text(answers.get("q.red_green", "")).casefold()
    red_green_required = not any(
        marker in red_green_text
        for marker in ("not required", "no red", "not needed", "n/a", "none")
    )
    return {
        "commands": commands,
        "red_green_required": red_green_required,
        "acceptance_map": acceptance_map,
    }


def _risks(value: Any) -> list[dict[str, str]]:
    risks: list[dict[str, str]] = []
    for index, line in enumerate(_answer_lines(value), start=1):
        description, mitigation = _split_mitigation(
            line, "Review the risk during execution and add a regression test."
        )
        risks.append({"id": f"R-{index}", "description": description, "mitigation": mitigation})
    return risks


def _security(value: Any) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for index, line in enumerate(_answer_lines(value), start=1):
        concern, mitigation = _split_mitigation(
            line, "Review data handling and access before execution."
        )
        items.append({"id": f"SP-{index}", "concern": concern, "mitigation": mitigation})
    return items


def _split_mitigation(line: str, fallback: str) -> tuple[str, str]:
    parts = MITIGATION_SPLIT_RE.split(line, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return line.strip(), fallback


def _owner(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return _owner_object(value)
    text = _answer_text(value).strip()
    if not text:
        raise DerivationError("OWNER", "answers.q.owner", "owner is required")
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            return _owner_object(parsed)
    return {"name": text}


def _owner_object(value: dict[str, Any]) -> dict[str, Any]:
    owner = {"name": str(value.get("name") or "").strip()}
    if value.get("team"):
        owner["team"] = str(value["team"]).strip()
    if owner["name"]:
        return owner
    raise DerivationError("OWNER", "answers.q.owner", "owner answer has no name")


def _json_answer(question_id: str, value: Any, *, required_keys: tuple[str, ...]) -> dict[str, Any]:
    if isinstance(value, dict):
        parsed = value
    else:
        text = _answer_text(value).strip()
        if not text:
            raise DerivationError("ANSWER_JSON", f"answers.{question_id}", "answer is required")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            raise DerivationError(
                "ANSWER_JSON", f"answers.{question_id}", "answer must be a JSON object"
            ) from None
    if not isinstance(parsed, dict):
        raise DerivationError(
            "ANSWER_JSON", f"answers.{question_id}", "answer must be a JSON object"
        )
    missing = [key for key in required_keys if not parsed.get(key)]
    if missing:
        raise DerivationError(
            "ANSWER_JSON",
            f"answers.{question_id}",
            "answer is missing " + ", ".join(missing),
        )
    return parsed


def _tracker(value: Any) -> dict[str, Any]:
    value = _maybe_json(value)
    if isinstance(value, str):
        value = {"tracker": value.strip()}
    return _json_answer("q.tracker", value, required_keys=("tracker",))


def _code_host(value: Any) -> dict[str, Any]:
    value = _maybe_json(value)
    if isinstance(value, str):
        value = {"code_host": value.strip()}
    return _json_answer("q.code_host", value, required_keys=("code_host",))


def _maybe_json(value: Any) -> Any:
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return value
        if isinstance(parsed, dict):
            return parsed
    return value


def _render_artifacts(session: dict[str, Any], work_order_id: str) -> dict[str, bytes]:
    answers = session.get("answers", {})
    intent = str(session.get("intent") or "").strip()
    work_order = _build_work_order(session, approval=_pending_approval(session))
    test_plan_text = _json_text(work_order["test_plan"])

    brief_lines = [f"# Brief: {intent}", ""]
    for heading, question_id in (
        ("Problem", "q.problem"),
        ("Users", "q.users"),
        ("Why now", "q.why_now"),
        ("Outcome", "q.outcome"),
        ("Success metric", "q.success_metric"),
        ("In scope", "q.in_scope"),
    ):
        brief_lines.extend(
            [f"## {heading}", "", _answer_text(answers.get(question_id, "")).strip(), ""]
        )
    for heading, question_id in (
        ("Non-goals", "q.non_goals"),
        ("Dependencies", "q.dependencies"),
        ("Constraints", "q.constraints"),
    ):
        brief_lines.extend([f"## {heading}", ""])
        for item in _answer_lines(answers.get(question_id)):
            brief_lines.append(f"- {item}")
        brief_lines.append("")
    nfr = _answer_text(answers.get("q.nfr", "")).strip()
    if nfr:
        brief_lines.extend(["- " + nfr, ""])
    brief_lines.extend(["## Acceptance criteria", ""])
    for criterion in work_order["acceptance_criteria"]:
        brief_lines.append(f"- **{criterion['id']}** — {criterion['statement']}")
    brief_lines.extend(["", "## Risks", ""])
    for risk in work_order["risks"]:
        brief_lines.append(f"- {risk['description']} (mitigation: {risk['mitigation']})")
    brief_lines.extend(["", "## Security and privacy", ""])
    for item in work_order["security_privacy"]:
        brief_lines.append(f"- {item['concern']} (mitigation: {item['mitigation']})")
    brief_lines.extend(
        ["", "## Rollback", "", _answer_text(answers.get("q.rollback", "")).strip(), ""]
    )

    design_lines = [
        f"# Design: {intent}",
        "",
        "## Approach",
        "",
        "Design is deferred to the execution layer. This work order approves the",
        "observable contract, acceptance criteria, and test plan; it does not",
        "prescribe an implementation.",
        "",
        "## Interfaces",
        "",
        "None specified during the grill.",
        "",
        "## Data changes",
        "",
        "None specified during the grill.",
        "",
        "## Task breakdown",
        "",
    ]
    for task in _tasks(work_order):
        design_lines.append(f"- {task['id']}: {task['title']}")
    design_lines.extend(
        [
            "",
            "## Test strategy",
            "",
            "Commands: "
            + ", ".join(command["id"] for command in work_order["test_plan"]["commands"]),
            "",
            "## Rollback",
            "",
            _answer_text(answers.get("q.rollback", "")).strip(),
            "",
        ]
    )

    tasks_text = _json_text({"schema_version": 1, "tasks": _tasks(work_order)})
    return {
        "brief": ("\n".join(brief_lines).strip() + "\n").encode("utf-8"),
        "design": ("\n".join(design_lines).strip() + "\n").encode("utf-8"),
        "tasks": tasks_text.encode("utf-8"),
        "test_plan": test_plan_text.encode("utf-8"),
    }


def _tasks(work_order: dict[str, Any]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for index, criterion in enumerate(work_order["acceptance_criteria"], start=1):
        tasks.append(
            {
                "id": f"T{index}",
                "title": criterion["statement"][:120],
                "status": "todo",
                "depends_on": [],
                "acceptance": [criterion["statement"]],
            }
        )
    return tasks


def _spec_bundle(work_order: dict[str, Any], artifacts: dict[str, bytes]) -> dict[str, Any]:
    from specter.util import sha256_bytes

    return {
        "schema_version": 1,
        "work_order_id": work_order["work_order_id"],
        "goal": work_order["goal"],
        "non_goals": work_order["non_goals"],
        "acceptance_criteria": work_order["acceptance_criteria"],
        "test_plan": work_order["test_plan"],
        "artifacts": {
            name: f"sha256:{sha256_bytes(content)}" for name, content in sorted(artifacts.items())
        },
    }


def _pending_approval(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "by": "pending",
        "at": str(session.get("created_at") or ""),
        "spec_hash": "sha256:" + "0" * 64,
        "security_privacy_hash": "sha256:" + "0" * 64,
        "hash_algorithm": "sha256",
    }


def _review_summary(session: dict[str, Any]) -> dict[str, Any] | None:
    review = session.get("review")
    if not isinstance(review, dict):
        return None
    return {
        "reviewer": review.get("reviewer"),
        "at": review.get("at"),
        "overall": review.get("overall"),
        "findings_count": len(review.get("findings", []))
        if isinstance(review.get("findings"), list)
        else None,
        "findings_hash": review.get("findings_hash"),
        "accepted": bool(review.get("accepted_by")),
    }


def _finalize_summary(
    root: Path,
    session: dict[str, Any],
    spec_hash: str,
    security_privacy_hash: str,
    *,
    already: bool,
) -> dict[str, Any]:
    work_order_id = str(session["work_order_id"])
    directory = grill_session_dir(root, str(session["session_id"]))
    order = order_dir(root, work_order_id)
    return {
        "session_id": session["session_id"],
        "work_order_id": work_order_id,
        "order_directory": order,
        "work_order_path": order / "work-order.json",
        "spec_hash": spec_hash,
        "security_privacy_hash": security_privacy_hash,
        "already_approved": already,
        "session_path": directory / "session.json",
    }


def _new_session_id(sessions: Path, timestamp: str, intent: str) -> str:
    date = timestamp[:10].replace("-", "")
    slug = re.sub(r"[^a-z0-9]+", "-", intent.casefold()).strip("-")[:32].strip("-") or "intent"
    base = f"grill-{date}-{slug}"
    candidate = base
    counter = 2
    while (sessions / candidate).exists():
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def _work_order_id(created_at: str, intent: str) -> str:
    date = created_at[:10].replace("-", "")
    if not re.fullmatch(r"\d{8}", date):
        raise DerivationError(
            "CREATED_AT", "$.created_at", "session created_at is not an ISO timestamp"
        )
    slug = re.sub(r"[^a-z0-9]+", "-", intent.casefold()).strip("-")[:52].strip("-") or "intent"
    return f"wo-{date}-{slug}"


def _artifact_filename(name: str) -> str:
    return {
        "brief": "brief.md",
        "design": "design.md",
        "tasks": "tasks.json",
        "test_plan": "test-plan.json",
    }[name]


def _ac_format(statement: str) -> str:
    from specter.compile import _ac_format as compile_ac_format

    return compile_ac_format(statement)


def _has_answer(answers: dict[str, Any], question_id: str) -> bool:
    value = answers.get(question_id)
    if value is None:
        return False
    return bool(_answer_text(value).strip())


def _answer_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(item) for item in value)
    return str(value)


def _answer_lines(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value)
    lines: list[str] = []
    for line in text.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
        if cleaned:
            lines.append(cleaned)
    return lines


def _split_list_answer(value: str) -> list[str]:
    stripped = value.strip()
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list) and all(isinstance(item, str) for item in parsed):
            return [item.strip() for item in parsed if item.strip()]
    items: list[str] = []
    for line in stripped.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
        if cleaned:
            items.append(cleaned)
    return items


def _json_text(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _finding(code: str, path: str, message: str, *, severity: str = "error") -> dict[str, str]:
    return {"code": code, "path": path, "message": message, "severity": severity}


def _sort_findings(findings: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(findings, key=lambda item: (item["path"], item["code"], item["message"]))


def question_payload(item: Question | None) -> dict[str, Any] | None:
    """Return a JSON-friendly description of a question."""

    if item is None:
        return None
    return {
        "id": item.id,
        "section": item.section,
        "prompt": item.prompt,
        "required": item.required,
        "kind": item.kind,
        "min_length": item.min_length,
        "follow_up": item.follow_up or None,
    }
