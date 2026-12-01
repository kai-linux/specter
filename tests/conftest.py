"""Pytest configuration for specter's own test suite.

The sample application under ``tests/fixtures`` has its own tests that are
meant to run inside a temporary copy with that fixture as the project root.
They are excluded from the specter package's own collection.
"""

from __future__ import annotations

collect_ignore_glob = ["fixtures/*"]
