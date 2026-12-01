"""Paths for the public Specter contract tree under ``.specter/``.

The contract tree is committed to the repository and contains approved orders
and grill sessions. It is deliberately separate from ``.specter/local/``, which
is local-only feature state.
"""

from __future__ import annotations

import re
from pathlib import Path

from specter.errors import ConfigError
from specter.paths import current_directory, ensure_within

CONTRACT_DIRECTORY = Path(".specter")
ORDERS_DIRECTORY = "orders"
GRILL_DIRECTORY = "grill"
SESSION_ID_RE = re.compile(r"^grill-[a-z0-9][a-z0-9-]{0,63}$")


def contract_root(start: Path | None = None) -> Path:
    """Return the nearest directory that owns a ``.specter/`` contract tree.

    A repository initialized for the local workflow also counts, even when it
    still uses the legacy ``.delivery/`` directory. When no project is found the
    current directory becomes the root, so ``grill start`` works in a fresh
    repository.
    """

    base = (start or current_directory()).expanduser()
    if base.is_file():
        base = base.parent
    base = base.resolve()
    for candidate in (base, *base.parents):
        if (candidate / CONTRACT_DIRECTORY).is_dir() or (candidate / ".delivery").is_dir():
            return candidate
    return base


def orders_dir(root: Path) -> Path:
    """Return the contained ``.specter/orders`` directory for ``root``."""

    root = root.resolve()
    return ensure_within(root, root / CONTRACT_DIRECTORY / ORDERS_DIRECTORY, label="orders")


def order_dir(root: Path, work_order_id: str) -> Path:
    """Validate an order ID and return its contained directory."""

    from specter.work_order import WORK_ORDER_ID_RE

    if not isinstance(work_order_id, str) or not WORK_ORDER_ID_RE.fullmatch(work_order_id):
        raise ConfigError(f"invalid work order id: {work_order_id!r}")
    candidate = root / CONTRACT_DIRECTORY / ORDERS_DIRECTORY / work_order_id
    return ensure_within(orders_dir(root), candidate, label="order")


def grill_sessions_dir(root: Path) -> Path:
    """Return the contained ``.specter/grill`` directory for ``root``."""

    root = root.resolve()
    return ensure_within(root, root / CONTRACT_DIRECTORY / GRILL_DIRECTORY, label="grill sessions")


def grill_session_dir(root: Path, session_id: str) -> Path:
    """Validate a grill session ID and return its contained directory."""

    if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
        raise ConfigError(
            f"invalid grill session id: {session_id!r}",
            hint="session ids look like 'grill-20261201-refunds'",
        )
    candidate = root / CONTRACT_DIRECTORY / GRILL_DIRECTORY / session_id
    return ensure_within(grill_sessions_dir(root), candidate, label="grill session")
