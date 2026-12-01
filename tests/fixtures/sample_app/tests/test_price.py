"""Acceptance test for the sample discount feature."""

from __future__ import annotations

from sample.price import total


def test_percentage_discount_reduces_the_total() -> None:
    assert total(10_000, discount_percent=10) == 9_000
