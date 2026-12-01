"""Local HTTP shape tests for the Jira and Confluence adapters.

These bind a loopback server only; no live tracker or external network is
required. The tests prove request construction, response parsing, and that
credentials never appear in errors.
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from specter.handoff import (
    ConfluenceConfig,
    ConfluencePublisher,
    HandoffError,
    JiraConfig,
    JiraTracker,
)


def example_work_order() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "work-order.json"
    return json.loads(path.read_text(encoding="utf-8"))


class Recorder(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []
    fail_issue = False
    base = ""

    def log_message(self, _format: str, *args: object) -> None:
        return

    def _record(self, body: bytes) -> None:
        type(self).requests.append(
            {
                "method": self.command,
                "path": self.path,
                "authorization": self.headers.get("Authorization", ""),
                "body": body,
            }
        )

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self._record(body)
        if self.path == "/rest/api/2/issue":
            if type(self).fail_issue:
                self._send(401, {"errorMessages": ["unauthorized"]})
                return
            self._send(201, {"key": "PROJ-1", "self": self.base + "/rest/api/2/issue/1"})
            return
        if self.path.endswith("/comment"):
            self._send(201, {})
            return
        if self.path == "/wiki/rest/api/content":
            self._send(
                200,
                {
                    "_links": {
                        "base": self.base,
                        "webui": "/pages/123",
                    }
                },
            )
            return
        self._send(404, {"error": "not found"})

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self._record(b"")
        if self.path.startswith("/rest/api/2/issue/PROJ-1"):
            self._send(200, {"fields": {"status": {"name": "In Progress"}}})
            return
        self._send(404, {"error": "not found"})


@pytest.fixture
def server() -> Any:
    Recorder.requests = []
    Recorder.fail_issue = False
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
    Recorder.base = f"http://127.0.0.1:{httpd.server_port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_jira_create_comment_and_status_against_loopback(server: Any) -> None:
    token = "example-not-a-real-token"
    config = JiraConfig(base_url=Recorder.base, email="owner@example.com", token=token)
    tracker = JiraTracker(config, dry_run=False)

    item = tracker.create_item(example_work_order())
    tracker.comment(item, "handoff complete")
    status = tracker.get_status(item)

    assert item.key == "PROJ-1"
    assert item.url.startswith(Recorder.base)
    assert status == "In Progress"
    paths = [request["path"] for request in Recorder.requests]
    assert "/rest/api/2/issue" in paths
    assert "/rest/api/2/issue/PROJ-1/comment" in paths
    assert any("fields=status" in path for path in paths)
    expected = "Basic " + base64.b64encode(f"owner@example.com:{token}".encode()).decode()
    assert all(request["authorization"] == expected for request in Recorder.requests)


def test_jira_http_error_does_not_expose_the_token(server: Any) -> None:
    Recorder.fail_issue = True
    token = "example-not-a-real-token"
    config = JiraConfig(base_url=Recorder.base, email="owner@example.com", token=token)
    tracker = JiraTracker(config, dry_run=False)

    with pytest.raises(HandoffError, match="HTTP 401") as raised:
        tracker.create_item(example_work_order())

    assert token not in str(raised.value)


def test_confluence_publish_against_loopback(server: Any) -> None:
    token = "example-not-a-real-token"
    config = ConfluenceConfig(
        base_url=Recorder.base,
        email="owner@example.com",
        token=token,
        space="ENG",
    )
    publisher = ConfluencePublisher(config, dry_run=False)

    url = publisher.publish(
        example_work_order(),
        Path(".specter/orders/wo-20261201-refunds/work-order.json"),
    )

    assert url == Recorder.base + "/pages/123"
    request = next(item for item in Recorder.requests if item["path"] == "/wiki/rest/api/content")
    payload = json.loads(request["body"])
    assert payload["space"]["key"] == "ENG"
    assert payload["title"] == "Specter spec: refunds"
    assert token not in json.dumps(payload)
