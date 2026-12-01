"""Minimal Jira Cloud/Server adapter.

Uses the REST API v2 with plain-text descriptions. Credentials are read from the
environment and never written to files or error messages.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from specter.handoff.base import HandoffError, WorkItem, issue_summary


@dataclass(frozen=True)
class JiraConfig:
    base_url: str
    email: str
    token: str = field(repr=False)
    timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> JiraConfig:
        values = os.environ if env is None else env
        missing = [
            name
            for name in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")
            if not values.get(name)
        ]
        if missing:
            raise HandoffError("missing Jira configuration: " + ", ".join(missing))
        return cls(
            base_url=values["JIRA_BASE_URL"].rstrip("/"),
            email=values["JIRA_EMAIL"],
            token=values["JIRA_API_TOKEN"],
        )


def build_payload(
    work_order: dict[str, Any], work_order_path: Path, config: JiraConfig
) -> dict[str, Any]:
    """Build a REST v2 issue payload with the Specter pointer."""

    handoff = work_order.get("handoff")
    if not isinstance(handoff, dict):
        raise HandoffError("work order has no handoff object")
    project_key = handoff.get("project_key")
    if not isinstance(project_key, str) or not project_key:
        raise HandoffError("handoff.project_key is required")

    work_order_id = str(work_order.get("work_order_id") or "")
    goal = str(work_order.get("goal") or "").strip()
    summary = f"[{work_order_id}] {goal}"[:255]

    fields: dict[str, Any] = {
        "project": {"key": project_key},
        "issuetype": {"name": str(handoff.get("issue_type") or "Task")},
        "summary": summary,
        "description": issue_summary(work_order, work_order_path),
    }
    labels = handoff.get("labels")
    if isinstance(labels, list) and labels:
        fields["labels"] = [str(label) for label in labels]
    components = handoff.get("components")
    if isinstance(components, list) and components:
        fields["components"] = [{"name": str(component)} for component in components]
    return {"fields": fields}


class JiraTracker:
    """Create/comment/read Jira issues. Dry-run is the default."""

    def __init__(
        self,
        config: JiraConfig,
        *,
        dry_run: bool = True,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.config = config
        self.dry_run = dry_run
        self._opener = opener or urllib.request.urlopen
        self.last_payload: dict[str, Any] | None = None

    def _auth_header(self) -> str:
        raw = f"{self.config.email}:{self.config.token}".encode()
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"{self.config.base_url}{path}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": self._auth_header(),
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self._opener(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise HandoffError(f"{method} {path} failed: HTTP {exc.code} {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise HandoffError(f"{method} {path} failed: {exc.reason}") from exc
        except OSError as exc:
            raise HandoffError(f"{method} {path} failed: {exc}") from exc
        if not raw.strip():
            return {}
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HandoffError(f"{method} {path} returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise HandoffError(f"{method} {path} returned a non-object")
        return value

    def create_item(self, work_order: dict[str, Any]) -> WorkItem:
        path = (
            Path(".specter") / "orders" / str(work_order.get("work_order_id")) / "work-order.json"
        )
        payload = build_payload(work_order, path, self.config)
        self.last_payload = payload
        if self.dry_run:
            return WorkItem(key="DRY-RUN", url="dry-run://jira/issue")

        result = self._request("POST", "/rest/api/2/issue", payload)
        key = result.get("key")
        if not isinstance(key, str) or not key:
            raise HandoffError("Jira response did not include an issue key")
        url = str(result.get("self") or f"{self.config.base_url}/browse/{key}")
        return WorkItem(key=key, url=url)

    def comment(self, item: WorkItem, body: str) -> None:
        if self.dry_run:
            return
        self._request("POST", f"/rest/api/2/issue/{item.key}/comment", {"body": body})

    def get_status(self, item: WorkItem) -> str:
        if self.dry_run:
            return "DRY-RUN"
        result = self._request("GET", f"/rest/api/2/issue/{item.key}?fields=status")
        fields = result.get("fields")
        if not isinstance(fields, dict):
            raise HandoffError("Jira response did not include fields")
        status = fields.get("status")
        if not isinstance(status, dict):
            raise HandoffError("Jira response did not include status")
        name = status.get("name")
        if not isinstance(name, str):
            raise HandoffError("Jira status has no name")
        return name
