"""Optional Confluence publisher for the spec bundle.

Credentials are read from the environment; dry-run is the default.
"""

from __future__ import annotations

import base64
import html
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from specter.handoff.base import HandoffError, issue_summary


@dataclass(frozen=True)
class ConfluenceConfig:
    base_url: str
    email: str
    token: str = field(repr=False)
    space: str
    timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ConfluenceConfig:
        values = os.environ if env is None else env
        missing = [
            name
            for name in (
                "CONFLUENCE_BASE_URL",
                "CONFLUENCE_EMAIL",
                "CONFLUENCE_API_TOKEN",
                "CONFLUENCE_SPACE",
            )
            if not values.get(name)
        ]
        if missing:
            raise HandoffError("missing Confluence configuration: " + ", ".join(missing))
        return cls(
            base_url=values["CONFLUENCE_BASE_URL"].rstrip("/"),
            email=values["CONFLUENCE_EMAIL"],
            token=values["CONFLUENCE_API_TOKEN"],
            space=values["CONFLUENCE_SPACE"],
        )


def build_page(
    work_order: dict[str, Any], work_order_path: Path, config: ConfluenceConfig
) -> dict[str, Any]:
    """Build a Confluence storage-format page payload."""

    handoff = work_order.get("handoff")
    if not isinstance(handoff, dict):
        raise HandoffError("work order has no handoff object")
    title = str(handoff.get("page_title") or f"Specter: {work_order.get('work_order_id')}")
    summary = issue_summary(work_order, work_order_path)
    storage = "<pre>" + html.escape(summary) + "</pre>"
    return {
        "type": "page",
        "title": title,
        "space": {"key": config.space},
        "body": {"storage": {"value": storage, "representation": "storage"}},
    }


class ConfluencePublisher:
    """Create a page; dry-run returns the payload without network access."""

    def __init__(
        self,
        config: ConfluenceConfig,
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

    def publish(self, work_order: dict[str, Any], work_order_path: Path) -> str:
        payload = build_page(work_order, work_order_path, self.config)
        self.last_payload = payload
        if self.dry_run:
            return "dry-run://confluence/page"

        request = urllib.request.Request(
            f"{self.config.base_url}/wiki/rest/api/content",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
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
            raise HandoffError(f"Confluence create failed: HTTP {exc.code} {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise HandoffError(f"Confluence create failed: {exc.reason}") from exc
        except OSError as exc:
            raise HandoffError(f"Confluence create failed: {exc}") from exc
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HandoffError("Confluence returned invalid JSON") from exc
        links = result.get("_links") if isinstance(result, dict) else None
        base = links.get("base") if isinstance(links, dict) else None
        webui = links.get("webui") if isinstance(links, dict) else None
        if isinstance(base, str) and isinstance(webui, str):
            return base.rstrip("/") + webui
        return "confluence://created"
