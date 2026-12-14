"""AgencyContact model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class AgencyContact:
    """The contact person attached to an investigating agency selection."""

    id: Optional[int]
    first_name: Optional[str]
    last_name: Optional[str]
    job_title: Optional[str]
    role: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ID": self.id,
            "First Name": self.first_name,
            "Last Name": self.last_name,
            "Job Title": self.job_title,
            "Role": self.role,
        }