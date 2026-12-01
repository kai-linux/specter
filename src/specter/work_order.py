"""Work-order loading, structural validation, and canonical spec hashing.

This module implements the v1 contract documented in ``docs/work-order.md`` and
``schemas/work-order.schema.json``. It uses only the standard library.

The CLI's ``work-order validate`` command performs the structural validation and
checks the *format* of ``approval.spec_hash``. Checking that hash against the
artifact contents is a separate operation (:func:`verify_work_order_hash`),
because validation must also work on an example or an order before its artifacts
have been materialized.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Any, TypedDict
from urllib.parse import urlparse

from specter.errors import CheckFailed, ConfigError
from specter.redact import find_secrets
from specter.util import parse_timestamp, read_json, sha256_bytes

SCHEMA_VERSION = 1
WORK_ORDER_ID_RE = re.compile(r"^wo-[a-z0-9][a-z0-9-]{6,63}$")
AC_ID_RE = re.compile(r"^AC-[0-9]{1,3}$")
COMMAND_ID_RE = re.compile(r"^cmd-[a-z0-9][a-z0-9-]{1,31}$")
RISK_ID_RE = re.compile(r"^R-[0-9]{1,3}$")
SECURITY_ID_RE = re.compile(r"^SP-[0-9]{1,3}$")
SPEC_HASH_RE = re.compile(r"^sha256:[a-f0-9]{64}$")

TRACKERS = ("jira", "github", "file")
CODE_HOSTS = ("bitbucket", "github", "local")
EXECUTION_ADAPTERS = ("agent-os", "opencode", "local")
AC_FORMATS = ("ears", "gherkin", "plain")
PRIORITIES = ("must", "should")
VERIFICATION_KINDS = ("test", "command", "manual")
SEVERITIES = ("high", "medium", "low")

TOP_LEVEL_FIELDS = (
    "schema_version",
    "work_order_id",
    "created_at",
    "updated_at",
    "source",
    "owner",
    "repository",
    "goal",
    "non_goals",
    "constraints",
    "acceptance_criteria",
    "test_plan",
    "risks",
    "security_privacy",
    "handoff",
    "execution",
    "approval",
    "artifacts",
    "extensions",
)
REQUIRED_TOP_LEVEL = (
    "schema_version",
    "work_order_id",
    "created_at",
    "owner",
    "repository",
    "goal",
    "non_goals",
    "constraints",
    "acceptance_criteria",
    "test_plan",
    "risks",
    "security_privacy",
    "handoff",
    "execution",
    "approval",
    "artifacts",
)


class Finding(TypedDict):
    """One machine-readable validation finding."""

    code: str
    path: str
    message: str


def load_work_order(path: Path) -> dict[str, Any]:
    """Load a work-order JSON document and require its top level to be an object."""

    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise ConfigError(f"work order not found: {resolved}")
    data = read_json(resolved, label="work order")
    if not isinstance(data, dict):
        raise ConfigError(f"work order must contain a JSON object: {resolved}")
    return data


def validate_work_order(data: Any, *, path: Path | None = None) -> list[Finding]:
    """Return all structural findings for a decoded work order.

    When ``path`` points inside a ``.specter/orders/<work-order-id>/`` directory,
    the directory name must match ``work_order_id``. The result is sorted
    deterministically by ``(path, code, message)`` and is directly
    JSON-serializable. An empty list means the document is valid.
    """

    findings: list[Finding] = []
    if not isinstance(data, dict):
        return [_finding("INVALID_TYPE", "$", "work order must be a JSON object")]
    if not _validate_object(data, "$", REQUIRED_TOP_LEVEL, TOP_LEVEL_FIELDS, findings):
        _add_secret_findings(data, findings)
        return _sorted(findings)

    if "schema_version" in data:
        _validate_schema_version(data, findings)
    if "work_order_id" in data:
        _validate_work_order_id(data, findings)
    created_at = _validate_timestamp(data, "created_at", "$.created_at", findings)
    _validate_timestamp(data, "updated_at", "$.updated_at", findings)
    if "source" in data:
        _validate_source(data["source"], "$.source", findings)
    if "owner" in data:
        _validate_owner(data["owner"], "$.owner", findings)
    if "repository" in data:
        _validate_repository(data["repository"], "$.repository", findings)
    if "goal" in data:
        goal = _expect_string(data.get("goal"), "$.goal", findings, min_length=20)
        if goal is not None:
            data["goal"] = goal
    if "non_goals" in data:
        _validate_string_list(data["non_goals"], "$.non_goals", findings, min_items=1, min_length=3)
    if "constraints" in data:
        _validate_string_list(
            data["constraints"], "$.constraints", findings, min_items=1, min_length=3
        )
    if "acceptance_criteria" in data:
        ac_ids = _validate_acceptance_criteria(
            data["acceptance_criteria"], "$.acceptance_criteria", findings
        )
    else:
        ac_ids = []
    if "test_plan" in data:
        _validate_test_plan(data["test_plan"], ac_ids, findings)
    if "risks" in data:
        _validate_risks(data["risks"], "$.risks", findings)
    if "security_privacy" in data:
        _validate_security_privacy(data["security_privacy"], "$.security_privacy", findings)
    if "handoff" in data:
        _validate_handoff(data["handoff"], "$.handoff", findings)
    if "execution" in data:
        _validate_execution(data["execution"], "$.execution", findings)
    if "approval" in data:
        _validate_approval(data["approval"], "$.approval", created_at, findings)
    if "artifacts" in data:
        _validate_artifacts(data["artifacts"], "$.artifacts", findings)
    extensions = data.get("extensions")
    if "extensions" in data and not isinstance(extensions, dict):
        findings.append(_finding("INVALID_TYPE", "$.extensions", "must be an object"))

    if path is not None:
        _validate_location(data, path, findings)
    _add_secret_findings(data, findings)
    return _sorted(findings)


def _validate_location(data: Mapping[str, Any], path: Path, findings: list[Finding]) -> None:
    order_dir = Path(path).resolve().parent
    if order_dir.parent.name != "orders" or not WORK_ORDER_ID_RE.fullmatch(order_dir.name):
        return
    actual = data.get("work_order_id")
    if actual != order_dir.name:
        findings.append(
            _finding(
                "ID_PATH_MISMATCH",
                "$.work_order_id",
                f"must match the containing order directory {order_dir.name!r}",
            )
        )


def canonical_bytes(value: Any) -> bytes:
    """Serialize a value for hashing: UTF-8, sorted keys, compact JSON, LF."""

    text = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return (text + "\n").encode("utf-8")


def compute_spec_hash(work_order: Mapping[str, Any], artifacts: Mapping[str, Path]) -> str:
    """Compute the approved spec hash over the canonical spec and artifacts.

    The canonical object includes ``goal``, ``non_goals``,
    ``acceptance_criteria``, ``test_plan``, and the SHA-256 digest of every
    supplied artifact file, keyed by artifact name.
    """

    hashes: dict[str, str] = {}
    for name in sorted(artifacts):
        path = Path(artifacts[name])
        try:
            digest = sha256_bytes(path.read_bytes())
        except FileNotFoundError as exc:
            raise ConfigError(f"artifact not found for hashing: {path}") from exc
        except OSError as exc:
            raise ConfigError(f"could not read artifact {path}: {exc}") from exc
        hashes[name] = f"sha256:{digest}"
    return _spec_hash_from_digests(work_order, hashes)


def compute_spec_hash_from_contents(
    work_order: Mapping[str, Any], artifacts: Mapping[str, bytes]
) -> str:
    """Compute the spec hash from in-memory artifact contents.

    Used before artifacts are written, so ``grill check`` can show the owner
    the exact hash they are about to approve.
    """

    hashes = {name: f"sha256:{sha256_bytes(data)}" for name, data in sorted(artifacts.items())}
    return _spec_hash_from_digests(work_order, hashes)


def compute_security_privacy_hash(work_order: Mapping[str, Any]) -> str:
    """Compute the approval hash over the ``security_privacy`` block.

    This is a separate hash so the owner can approve security/privacy
    obligations explicitly without changing the v1 spec-hash definition.
    """

    if "security_privacy" not in work_order:
        raise ConfigError("cannot hash security/privacy obligations: field is missing")
    canonical = {"security_privacy": work_order["security_privacy"]}
    return "sha256:" + hashlib.sha256(canonical_bytes(canonical)).hexdigest()


def _spec_hash_from_digests(
    work_order: Mapping[str, Any], artifact_hashes: Mapping[str, str]
) -> str:
    for field in ("goal", "non_goals", "acceptance_criteria", "test_plan"):
        if field not in work_order:
            raise ConfigError(f"cannot hash work order: missing {field!r}")
    canonical = {
        "acceptance_criteria": work_order["acceptance_criteria"],
        "artifacts": dict(sorted(artifact_hashes.items())),
        "goal": work_order["goal"],
        "non_goals": work_order["non_goals"],
        "test_plan": work_order["test_plan"],
    }
    return "sha256:" + hashlib.sha256(canonical_bytes(canonical)).hexdigest()


def verify_work_order_hash(work_order: Mapping[str, Any], repo: Path) -> None:
    """Verify the approval hash against artifact contents in ``repo``.

    Raises :class:`CheckFailed` when an artifact is missing, escapes the
    repository, or does not match the approved hash.
    """

    repo = Path(repo).expanduser().resolve()
    if not repo.is_dir():
        raise CheckFailed(f"repository is not a directory: {repo}")
    approval = work_order.get("approval")
    if not isinstance(approval, Mapping):
        raise CheckFailed("cannot verify hash: approval is missing")
    expected = approval.get("spec_hash")
    if not isinstance(expected, str) or not SPEC_HASH_RE.fullmatch(expected):
        raise CheckFailed("cannot verify hash: approval.spec_hash is invalid")
    raw_artifacts = work_order.get("artifacts")
    if not isinstance(raw_artifacts, Mapping):
        raise CheckFailed("cannot verify hash: artifacts are missing")
    try:
        resolved_artifacts = artifact_paths(work_order, repo)
    except ConfigError as exc:
        raise CheckFailed(str(exc)) from exc
    for name, target in resolved_artifacts.items():
        if not target.is_file():
            raise CheckFailed(f"artifact {name!r} is missing")

    computed = compute_spec_hash(work_order, resolved_artifacts)
    if computed != expected:
        raise CheckFailed(f"spec hash mismatch: approval has {expected}, computed {computed}")


def verify_security_privacy_hash(work_order: Mapping[str, Any]) -> None:
    """Verify the approval hash over the ``security_privacy`` block."""

    approval = work_order.get("approval")
    if not isinstance(approval, Mapping):
        raise CheckFailed("cannot verify security/privacy hash: approval is missing")
    expected = approval.get("security_privacy_hash")
    if not isinstance(expected, str) or not SPEC_HASH_RE.fullmatch(expected):
        raise CheckFailed(
            "cannot verify security/privacy hash: approval.security_privacy_hash is invalid"
        )
    computed = compute_security_privacy_hash(work_order)
    if computed != expected:
        raise CheckFailed(
            f"security/privacy hash mismatch: approval has {expected}, computed {computed}"
        )


def artifact_paths(work_order: Mapping[str, Any], repo: Path) -> dict[str, Path]:
    """Return contained artifact paths for a work order, without reading them."""

    repo = Path(repo).expanduser().resolve()
    raw_artifacts = work_order.get("artifacts")
    if not isinstance(raw_artifacts, Mapping):
        raise ConfigError("work order artifacts are missing or invalid")
    result: dict[str, Path] = {}
    for name, raw_path in raw_artifacts.items():
        if not isinstance(raw_path, str):
            raise ConfigError(f"artifact path {name!r} must be text")
        problem = _relative_path_problem(raw_path)
        if problem is not None:
            raise ConfigError(f"artifact {name!r} is unsafe: {problem}")
        target = (repo / PurePosixPath(raw_path)).resolve()
        try:
            target.relative_to(repo)
        except ValueError as exc:
            raise ConfigError(f"artifact {name!r} escapes the repository") from exc
        result[str(name)] = target
    return result


def _validate_object(
    value: Any,
    path: str,
    required: tuple[str, ...],
    allowed: tuple[str, ...],
    findings: list[Finding],
) -> bool:
    if not isinstance(value, dict):
        findings.append(_finding("INVALID_TYPE", path, "must be an object"))
        return False
    for field in required:
        if field not in value:
            findings.append(_finding("MISSING_FIELD", _child(path, field), "is required"))
    for field in value:
        if field not in allowed:
            findings.append(
                _finding(
                    "UNKNOWN_FIELD",
                    _child(path, str(field)),
                    "is not allowed by schema version 1",
                )
            )
    return True


def _validate_schema_version(data: Mapping[str, Any], findings: list[Finding]) -> None:
    value = data.get("schema_version")
    if type(value) is not int or value != SCHEMA_VERSION:
        findings.append(
            _finding(
                "INVALID_VALUE",
                "$.schema_version",
                f"must be the integer {SCHEMA_VERSION}",
            )
        )


def _validate_work_order_id(data: Mapping[str, Any], findings: list[Finding]) -> None:
    value = data.get("work_order_id")
    if not isinstance(value, str):
        findings.append(_finding("INVALID_TYPE", "$.work_order_id", "must be a string"))
    elif not WORK_ORDER_ID_RE.fullmatch(value):
        findings.append(
            _finding(
                "INVALID_VALUE",
                "$.work_order_id",
                "must match ^wo-[a-z0-9][a-z0-9-]{6,63}$",
            )
        )


def _validate_timestamp(
    data: Mapping[str, Any], field: str, path: str, findings: list[Finding]
) -> Any:
    if field not in data:
        return None
    value = data.get(field)
    if not isinstance(value, str):
        findings.append(_finding("INVALID_TYPE", path, "must be a timestamp string"))
        return None
    try:
        created = parse_timestamp(value, field=path)
    except ConfigError:
        findings.append(_finding("INVALID_VALUE", path, "must be an ISO 8601 date-time"))
        return None
    return created


def _validate_source(value: Any, path: str, findings: list[Finding]) -> None:
    if not _validate_object(
        value,
        path,
        ("kind",),
        ("kind", "ref", "url"),
        findings,
    ):
        return
    assert isinstance(value, dict)
    kind = value.get("kind")
    if kind not in ("intent", "ticket", "idea"):
        findings.append(
            _finding("INVALID_VALUE", _child(path, "kind"), "must be intent, ticket, or idea")
        )
    _optional_string(value, "ref", path, findings)
    _optional_uri(value, "url", path, findings)


def _validate_owner(value: Any, path: str, findings: list[Finding]) -> None:
    if not _validate_object(value, path, ("name",), ("name", "team", "handle"), findings):
        return
    assert isinstance(value, dict)
    if "name" in value:
        _expect_string(value.get("name"), _child(path, "name"), findings)
    _optional_string(value, "team", path, findings)
    _optional_string(value, "handle", path, findings)


def _validate_repository(value: Any, path: str, findings: list[Finding]) -> None:
    allowed = ("provider", "url", "project", "slug", "base_branch")
    if not _validate_object(value, path, ("provider", "base_branch"), allowed, findings):
        return
    assert isinstance(value, dict)
    provider = value.get("provider")
    if "provider" in value and provider not in CODE_HOSTS:
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, "provider"),
                "must be bitbucket, github, or local",
            )
        )
    _optional_uri(value, "url", path, findings)
    _optional_string(value, "project", path, findings)
    _optional_string(value, "slug", path, findings)
    if "base_branch" in value:
        _expect_string(value.get("base_branch"), _child(path, "base_branch"), findings)


def _validate_string_list(
    value: Any,
    path: str,
    findings: list[Finding],
    *,
    min_items: int = 0,
    min_length: int = 1,
) -> None:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return
    if len(value) < min_items:
        findings.append(
            _finding("INVALID_VALUE", path, f"must contain at least {min_items} item(s)")
        )
    for index, item in enumerate(value):
        _expect_string(item, f"{path}[{index}]", findings, min_length=min_length)


def _validate_acceptance_criteria(value: Any, path: str, findings: list[Finding]) -> list[str]:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return []
    if not value:
        findings.append(_finding("INVALID_VALUE", path, "must contain at least one criterion"))
        return []
    ids: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not _validate_object(
            item,
            item_path,
            ("id", "statement", "verification"),
            ("id", "statement", "format", "priority", "verification"),
            findings,
        ):
            continue
        assert isinstance(item, dict)
        criterion_id = item.get("id")
        if "id" not in item:
            pass
        elif isinstance(criterion_id, str) and AC_ID_RE.fullmatch(criterion_id):
            if criterion_id in seen:
                findings.append(
                    _finding("DUPLICATE_ID", _child(item_path, "id"), "duplicate AC id")
                )
            else:
                seen.add(criterion_id)
                ids.append(criterion_id)
        elif "id" in item:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "id"),
                    "must match ^AC-[0-9]{1,3}$",
                )
            )
        if "statement" in item:
            _expect_string(
                item.get("statement"),
                _child(item_path, "statement"),
                findings,
                min_length=10,
            )
        if "format" in item and item["format"] not in AC_FORMATS:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "format"),
                    "must be ears, gherkin, or plain",
                )
            )
        if "priority" in item and item["priority"] not in PRIORITIES:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "priority"),
                    "must be must or should",
                )
            )
        if "verification" not in item:
            continue
        verification = item.get("verification")
        verification_path = _child(item_path, "verification")
        if not _validate_object(
            verification,
            verification_path,
            ("kind", "ref"),
            ("kind", "ref"),
            findings,
        ):
            continue
        assert isinstance(verification, dict)
        if verification.get("kind") not in VERIFICATION_KINDS:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(verification_path, "kind"),
                    "must be test, command, or manual",
                )
            )
        _expect_string(verification.get("ref"), _child(verification_path, "ref"), findings)
    return ids


def _validate_test_plan(value: Any, acceptance_ids: list[str], findings: list[Finding]) -> None:
    path = "$.test_plan"
    if not _validate_object(
        value,
        path,
        ("commands", "red_green_required", "acceptance_map"),
        ("commands", "red_green_required", "acceptance_map"),
        findings,
    ):
        return
    assert isinstance(value, dict)
    command_ids = _validate_commands(value.get("commands"), f"{path}.commands", findings)
    red_green = value.get("red_green_required")
    if not isinstance(red_green, bool):
        findings.append(_finding("INVALID_TYPE", f"{path}.red_green_required", "must be a boolean"))
    _validate_acceptance_map(
        value.get("acceptance_map"),
        f"{path}.acceptance_map",
        acceptance_ids,
        command_ids,
        findings,
    )


def _validate_commands(value: Any, path: str, findings: list[Finding]) -> list[str]:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return []
    if not value:
        findings.append(_finding("INVALID_VALUE", path, "must contain at least one command"))
        return []
    ids: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not _validate_object(
            item,
            item_path,
            ("id", "argv"),
            ("id", "argv", "cwd", "timeout_seconds", "expect"),
            findings,
        ):
            continue
        assert isinstance(item, dict)
        command_id = item.get("id") if "id" in item else None
        if "id" in item and isinstance(command_id, str) and COMMAND_ID_RE.fullmatch(command_id):
            if command_id in seen:
                findings.append(
                    _finding("DUPLICATE_ID", _child(item_path, "id"), "duplicate command id")
                )
            else:
                seen.add(command_id)
                ids.append(command_id)
        elif "id" in item:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "id"),
                    "must match ^cmd-[a-z0-9][a-z0-9-]{1,31}$",
                )
            )
        if "argv" in item:
            _validate_argv(item["argv"], _child(item_path, "argv"), findings)
        if "cwd" in item:
            cwd = item["cwd"]
            if not isinstance(cwd, str):
                findings.append(
                    _finding("INVALID_TYPE", _child(item_path, "cwd"), "must be a string")
                )
            else:
                problem = _relative_path_problem(cwd)
                if problem is not None:
                    findings.append(_finding("UNSAFE_PATH", _child(item_path, "cwd"), problem))
        if "timeout_seconds" in item:
            timeout = item["timeout_seconds"]
            if type(timeout) is not int or not 1 <= timeout <= 86400:
                findings.append(
                    _finding(
                        "INVALID_VALUE",
                        _child(item_path, "timeout_seconds"),
                        "must be an integer between 1 and 86400",
                    )
                )
        if "expect" in item and item["expect"] not in ("pass", "fail"):
            findings.append(
                _finding("INVALID_VALUE", _child(item_path, "expect"), "must be pass or fail")
            )
    return ids


def _validate_argv(value: Any, path: str, findings: list[Finding]) -> None:
    if not isinstance(value, list):
        findings.append(
            _finding(
                "INVALID_ARGV",
                path,
                "must be an argv array; shell command strings are not allowed",
            )
        )
        return
    if not value:
        findings.append(_finding("INVALID_ARGV", path, "must not be empty"))
        return
    for index, item in enumerate(value):
        if not isinstance(item, str):
            findings.append(_finding("INVALID_ARGV", f"{path}[{index}]", "must be a string"))
        elif not item.strip():
            findings.append(_finding("INVALID_ARGV", f"{path}[{index}]", "must not be blank"))
        elif "\x00" in item:
            findings.append(_finding("INVALID_ARGV", f"{path}[{index}]", "must not contain NUL"))


def _validate_acceptance_map(
    value: Any,
    path: str,
    acceptance_ids: list[str],
    command_ids: list[str],
    findings: list[Finding],
) -> None:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return
    if not value:
        findings.append(_finding("INVALID_VALUE", path, "must contain at least one mapping"))
        return
    acceptance_set = set(acceptance_ids)
    command_set = set(command_ids)
    mapped: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not _validate_object(
            item,
            item_path,
            ("criterion", "commands"),
            ("criterion", "commands", "test_paths"),
            findings,
        ):
            continue
        assert isinstance(item, dict)
        criterion = item.get("criterion") if "criterion" in item else None
        if "criterion" not in item:
            pass
        elif not isinstance(criterion, str) or not AC_ID_RE.fullmatch(criterion):
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "criterion"),
                    "must be an AC id",
                )
            )
        elif criterion not in acceptance_set:
            findings.append(
                _finding(
                    "UNKNOWN_CRITERION",
                    _child(item_path, "criterion"),
                    f"unknown acceptance criterion {criterion}",
                )
            )
        else:
            if criterion in mapped:
                findings.append(
                    _finding(
                        "DUPLICATE_ID",
                        _child(item_path, "criterion"),
                        f"criterion {criterion} is mapped more than once",
                    )
                )
            mapped.add(criterion)
        commands = item.get("commands") if "commands" in item else None
        if "commands" not in item:
            pass
        elif not isinstance(commands, list) or not commands:
            findings.append(
                _finding("INVALID_TYPE", _child(item_path, "commands"), "must be a non-empty array")
            )
        else:
            for command_index, command_id in enumerate(commands):
                command_path = f"{_child(item_path, 'commands')}[{command_index}]"
                if not isinstance(command_id, str):
                    findings.append(_finding("INVALID_TYPE", command_path, "must be a string"))
                elif command_id not in command_set:
                    findings.append(
                        _finding(
                            "UNKNOWN_COMMAND",
                            command_path,
                            f"unknown command {command_id}",
                        )
                    )
        test_paths = item.get("test_paths")
        if test_paths is not None:
            if not isinstance(test_paths, list):
                findings.append(
                    _finding("INVALID_TYPE", _child(item_path, "test_paths"), "must be an array")
                )
            else:
                for test_index, test_path in enumerate(test_paths):
                    test_field = f"{_child(item_path, 'test_paths')}[{test_index}]"
                    if not isinstance(test_path, str):
                        findings.append(_finding("INVALID_TYPE", test_field, "must be a string"))
                        continue
                    problem = _relative_path_problem(test_path)
                    if problem is not None:
                        findings.append(_finding("UNSAFE_PATH", test_field, problem))
    for criterion in acceptance_ids:
        if criterion not in mapped:
            findings.append(
                _finding(
                    "ACCEPTANCE_NOT_MAPPED",
                    path,
                    f"acceptance criterion {criterion} is missing from acceptance_map",
                )
            )


def _validate_risks(value: Any, path: str, findings: list[Finding]) -> None:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not _validate_object(
            item,
            item_path,
            ("id", "description", "mitigation"),
            ("id", "description", "severity", "mitigation"),
            findings,
        ):
            continue
        assert isinstance(item, dict)
        _validate_prefixed_id(
            item.get("id"), _child(item_path, "id"), RISK_ID_RE, "R", seen, findings
        )
        _expect_string(
            item.get("description"), _child(item_path, "description"), findings, min_length=5
        )
        _expect_string(
            item.get("mitigation"), _child(item_path, "mitigation"), findings, min_length=5
        )
        if "severity" in item and item["severity"] not in SEVERITIES:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "severity"),
                    "must be high, medium, or low",
                )
            )


def _validate_security_privacy(value: Any, path: str, findings: list[Finding]) -> None:
    if not isinstance(value, list):
        findings.append(_finding("INVALID_TYPE", path, "must be an array"))
        return
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not _validate_object(
            item,
            item_path,
            ("id", "concern", "mitigation"),
            ("id", "concern", "severity", "mitigation"),
            findings,
        ):
            continue
        assert isinstance(item, dict)
        _validate_prefixed_id(
            item.get("id"), _child(item_path, "id"), SECURITY_ID_RE, "SP", seen, findings
        )
        _expect_string(item.get("concern"), _child(item_path, "concern"), findings, min_length=5)
        _expect_string(
            item.get("mitigation"), _child(item_path, "mitigation"), findings, min_length=5
        )
        if "severity" in item and item["severity"] not in SEVERITIES:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(item_path, "severity"),
                    "must be high, medium, or low",
                )
            )


def _validate_handoff(value: Any, path: str, findings: list[Finding]) -> None:
    allowed = (
        "tracker",
        "project_key",
        "issue_type",
        "labels",
        "components",
        "confluence_space",
        "page_title",
        "code_host",
        "branch_pattern",
        "pr_target",
    )
    if not _validate_object(value, path, ("tracker",), allowed, findings):
        return
    assert isinstance(value, dict)
    if "tracker" in value and value["tracker"] not in TRACKERS:
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, "tracker"),
                "must be jira, github, or file",
            )
        )
    for field in (
        "project_key",
        "issue_type",
        "confluence_space",
        "page_title",
        "branch_pattern",
        "pr_target",
    ):
        _optional_string(value, field, path, findings)
    if "code_host" in value and value["code_host"] not in CODE_HOSTS:
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, "code_host"),
                "must be bitbucket, github, or local",
            )
        )
    for field in ("labels", "components"):
        if field in value:
            items = value[field]
            if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
                findings.append(
                    _finding(
                        "INVALID_TYPE",
                        _child(path, field),
                        "must be an array of strings",
                    )
                )


def _validate_execution(value: Any, path: str, findings: list[Finding]) -> None:
    allowed = (
        "adapter",
        "runner",
        "agent",
        "model",
        "timeout_seconds",
        "worktree_required",
    )
    if not _validate_object(value, path, ("adapter",), allowed, findings):
        return
    assert isinstance(value, dict)
    if "adapter" in value and value["adapter"] not in EXECUTION_ADAPTERS:
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, "adapter"),
                "must be agent-os, opencode, or local",
            )
        )
    for field in ("runner", "agent", "model"):
        _optional_string(value, field, path, findings)
    if "timeout_seconds" in value:
        timeout = value["timeout_seconds"]
        if type(timeout) is not int or not 1 <= timeout <= 86400:
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(path, "timeout_seconds"),
                    "must be an integer between 1 and 86400",
                )
            )
    if "worktree_required" in value and not isinstance(value["worktree_required"], bool):
        findings.append(
            _finding(
                "INVALID_TYPE",
                _child(path, "worktree_required"),
                "must be a boolean",
            )
        )


def _validate_approval(value: Any, path: str, created_at: Any, findings: list[Finding]) -> None:
    allowed = ("by", "at", "spec_hash", "security_privacy_hash", "hash_algorithm")
    if not _validate_object(
        value,
        path,
        ("by", "at", "spec_hash", "security_privacy_hash"),
        allowed,
        findings,
    ):
        return
    assert isinstance(value, dict)
    _expect_string(value.get("by"), _child(path, "by"), findings)
    approved_at = _validate_timestamp({"at": value.get("at")}, "at", _child(path, "at"), findings)
    for field in ("spec_hash", "security_privacy_hash"):
        digest = value.get(field)
        if not isinstance(digest, str):
            findings.append(_finding("INVALID_TYPE", _child(path, field), "must be a string"))
        elif not SPEC_HASH_RE.fullmatch(digest):
            findings.append(
                _finding(
                    "INVALID_VALUE",
                    _child(path, field),
                    "must match sha256:<64 lowercase hex>",
                )
            )
    if "hash_algorithm" in value and value["hash_algorithm"] != "sha256":
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, "hash_algorithm"),
                "must be sha256",
            )
        )
    if created_at is not None and approved_at is not None and approved_at < created_at:
        findings.append(
            _finding(
                "APPROVAL_BEFORE_CREATION",
                _child(path, "at"),
                "approval must not be older than created_at",
            )
        )


def _validate_artifacts(value: Any, path: str, findings: list[Finding]) -> None:
    allowed = ("brief", "design", "tasks", "test_plan", "spec_bundle")
    if not _validate_object(value, path, ("brief", "design", "tasks"), allowed, findings):
        return
    assert isinstance(value, dict)
    for field, item in value.items():
        if not isinstance(item, str):
            findings.append(_finding("INVALID_TYPE", _child(path, str(field)), "must be a string"))
            continue
        problem = _relative_path_problem(item)
        if problem is not None:
            findings.append(_finding("UNSAFE_PATH", _child(path, str(field)), problem))


def _validate_prefixed_id(
    value: Any,
    path: str,
    pattern: re.Pattern[str],
    prefix: str,
    seen: set[str],
    findings: list[Finding],
) -> None:
    if not isinstance(value, str):
        findings.append(_finding("INVALID_TYPE", path, "must be a string"))
        return
    if not pattern.fullmatch(value):
        findings.append(_finding("INVALID_VALUE", path, f"must match {prefix}-<number>"))
        return
    if value in seen:
        findings.append(_finding("DUPLICATE_ID", path, "duplicate id"))
    else:
        seen.add(value)


def _optional_string(
    value: Mapping[str, Any], field: str, path: str, findings: list[Finding]
) -> None:
    if field in value:
        _expect_string(value.get(field), _child(path, field), findings)


def _optional_uri(value: Mapping[str, Any], field: str, path: str, findings: list[Finding]) -> None:
    if field not in value:
        return
    text = _expect_string(value.get(field), _child(path, field), findings)
    if text is None:
        return
    parsed = urlparse(text)
    if not parsed.scheme or any(character.isspace() for character in text):
        findings.append(
            _finding(
                "INVALID_VALUE",
                _child(path, field),
                "must be an absolute URI",
            )
        )


def _expect_string(
    value: Any,
    path: str,
    findings: list[Finding],
    *,
    min_length: int = 1,
) -> str | None:
    if not isinstance(value, str):
        findings.append(_finding("INVALID_TYPE", path, "must be a string"))
        return None
    if len(value.strip()) < min_length:
        findings.append(
            _finding(
                "INVALID_VALUE",
                path,
                f"must contain at least {min_length} non-whitespace character(s)",
            )
        )
        return None
    return value


def _relative_path_problem(value: str) -> str | None:
    if not value or not value.strip():
        return "must not be empty"
    if "\x00" in value:
        return "must not contain NUL"
    if "\\" in value:
        return "must use forward slashes"
    pure = PurePosixPath(value)
    if pure.is_absolute():
        return "must be relative to the repository"
    if any(part in {"..", "."} for part in value.split("/")):
        return "must not contain '.' or '..' components"
    if value.startswith("./") or "//" in value:
        return "must be a normalized relative path"
    return None


def _add_secret_findings(data: Any, findings: list[Finding]) -> None:
    seen: set[tuple[str, str]] = set()
    for path, text in _walk_strings(data, "$"):
        for hit in find_secrets(text):
            key = (path, hit.kind)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                _finding(
                    "SECRET_PATTERN",
                    path,
                    f"recognised secret pattern: {hit.kind}",
                )
            )


def _walk_strings(value: Any, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key in sorted(value, key=str):
            yield from _walk_strings(value[key], _child(path, str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_strings(item, f"{path}[{index}]")


def _child(path: str, field: str) -> str:
    return f"$.{field}" if path == "$" else f"{path}.{field}"


def _finding(code: str, path: str, message: str) -> Finding:
    return {"code": code, "path": path, "message": message}


def _sorted(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda item: (item["path"], item["code"], item["message"]))
