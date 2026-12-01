"""Pricing helpers for the sample application."""


def total(cents: int) -> int:
    """Return the cart total in cents.

    The discount feature will extend this function. Until then, the extra
    keyword argument used by the test does not exist, so the test fails.
    """

    return cents
