"""Audit events for the contract layer.

Every approval, handoff, and verification appends a hash-chained entry to
``.specter/ledger.jsonl``. The ledger is append-only and contains identifiers,
hashes, and outcomes, never credentials or spec bodies.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from specter.errors import ConfigError
from specter.ledger import LedgerError, append_event
from specter.paths import ensure_within


def ledger_file(root: Path) -> Path:
    """Return the contained ``.specter/ledger.jsonl`` path for ``root``."""

    root = Path(root).resolve()
    return ensure_within(root, root / ".specter" / "ledger.jsonl", label="ledger")


def record_event(root: Path, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Append one audit event and return the stored entry."""

    try:
        return append_event(ledger_file(root), event, payload)
    except LedgerError as exc:
        raise ConfigError(f"could not append audit event: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"could not write the audit ledger: {exc}") from exc
