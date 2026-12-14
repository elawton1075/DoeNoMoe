"""ValueRange model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass
class ValueRange:
    """An inclusive min and max, where either bound may be unknown.

    A single known bound is an open end: it means "at least" or "at most" the
    known value, not an exact one. Open ends display as the bare known value and
    the JSON keeps the unknown side null, while `overlaps` treats the unknown
    side as unbounded, so a partial range can never cause a false unmatch
    against a full range it contains. Two unknown bounds overlap nothing.
    """

    min_value: Optional[int] = None
    max_value: Optional[int] = None

    @property
    def is_known(self) -> bool:
        return self.min_value is not None or self.max_value is not None

    @property
    def _bounds(self) -> Optional[Tuple[int, int]]:
        """(low, high) from whichever bounds are set, or None when neither is."""
        values = [value for value in (self.min_value, self.max_value) if value is not None]
        return (min(values), max(values)) if values else None

    @property
    def range_text(self) -> str:
        """Display form: "22-30", "22", or "N/A".

        A lone known bound shows as that bare value; the JSON keeps the unknown
        side null so consumers can see the range is partial.
        """
        bounds = self._bounds
        if bounds is None:
            return "N/A"
        low, high = bounds
        return str(low) if low == high else f"{low}-{high}"

    def overlaps(self, other: "ValueRange") -> bool:
        """True when both ranges are known and share at least one value.

        A single known bound is open on the unknown side (unbounded), not a
        point: collapsing it to the known value would create false unmatches.
        """
        if not self.is_known or not other.is_known:
            return False
        my_low = self.min_value if self.min_value is not None else float("-inf")
        my_high = self.max_value if self.max_value is not None else float("inf")
        their_low = other.min_value if other.min_value is not None else float("-inf")
        their_high = other.max_value if other.max_value is not None else float("inf")
        return my_low <= their_high and their_low <= my_high

    def to_dict(self) -> Dict[str, Any]:
        return {"Min": self.min_value, "Max": self.max_value}




