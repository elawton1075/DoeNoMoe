"""CaseVehicle model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class CaseVehicle:
    """One entry from a case's vehicles list."""

    make: Optional[str]
    model: Optional[str]
    color: Optional[str]
    comment: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Make": self.make,
            "Model": self.model,
            "Color": self.color,
            "Comment": self.comment,
        }