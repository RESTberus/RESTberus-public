import random
import string
from typing import Callable, TypeVar

__all__ = ["mean", "count_with_filter", "generate_random_string"]

T = TypeVar("T")
STRING_CHARSET = string.ascii_lowercase + string.digits


def mean(values: list[float | int | None]) -> float:
    """Calculate the mean of a list of numbers, ignoring None values."""
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else 0.0


def count_with_filter(values: list[T], filter_fn: Callable[[T], bool]) -> int:
    """Calculate the count of values that satisfy a filter function, ignoring None values."""
    return sum(1 for v in values if v is not None and filter_fn(v))


def generate_random_string(length: int = 8) -> str:
    """Return a short random string."""
    return "".join(random.choices(STRING_CHARSET, k=length))
