"""AgencySelection model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from .AgencyContact import AgencyContact
from .AgencyDetails import AgencyDetails


@dataclass
class AgencySelection:
    """Links an investigating agency entry to its agency record and contact."""

    id: Optional[int]
    agency: Optional[AgencyDetails]
    contact: Optional[AgencyContact] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ID": self.id,
            "Agency": self.agency.to_dict() if self.agency else None,
            "Contact": self.contact.to_dict() if self.contact else None,
        }

