"""Ordinary indentation-based Python module imported by brace modules."""

import math


def rectangle_diagonal(width: float, height: float) -> float:
    """Return the diagonal of a width x height rectangle."""
    return math.hypot(width, height)
