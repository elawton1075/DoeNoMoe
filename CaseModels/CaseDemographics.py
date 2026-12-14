"""CaseDemographics model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from .NamedValue import NamedValue


@dataclass
class CaseDemographics:
    """Demographic details for one case.

    ``ethnicities`` is the single ethnicity field: the full list of NamUs
    ``ethnicities`` entries. The old ``primaryEthnicity`` summary was merged into
    it rather than kept beside it, so a case with an empty list but a set primary
    loses that primary (an accepted trade-off of the merge).
    """

    first_name: str
    middle_name: str
    last_name: str
    date_of_birth: Any
    year_of_birth: Any
    sex: str
    gender: str
    primary_race: str
    nicknames: List[str] = field(default_factory=list)
    ethnicities: List[NamedValue] = field(default_factory=list)

    @property
    def name(self) -> str:
        """Full name joined from the parts, so it is never stored twice."""
        return " ".join(part for part in (self.first_name, self.middle_name, self.last_name) if part)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Name": self.name,
            "First Name": self.first_name,
            "Middle Name": self.middle_name,
            "Last Name": self.last_name,
            "Date of Birth": self.date_of_birth,
            "Year of Birth": self.year_of_birth,
            "Sex": self.sex,
            "Gender": self.gender,
            "Primary Race": self.primary_race,
            "Nicknames": self.nicknames,
            "Ethnicities": [ethnicity.to_dict() for ethnicity in self.ethnicities],
        }

