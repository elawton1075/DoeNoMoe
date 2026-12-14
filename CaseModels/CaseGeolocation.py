"""CaseGeolocation model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class CaseGeolocation:
    """A publicGeolocation object: coordinates plus a formatted address.

    Missing Persons carry one under ``sighting``, Unidentified Persons under
    ``circumstances``.
    """

    latitude: Optional[float]
    longitude: Optional[float]
    formatted_address: Optional[str]

    @property
    def is_known(self) -> bool:
        return (
            self.latitude is not None
            or self.longitude is not None
            or bool(self.formatted_address)
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Latitude": self.latitude,
            "Longitude": self.longitude,
            "Formatted Address": self.formatted_address,
        }