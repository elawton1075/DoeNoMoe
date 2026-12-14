"""RecoveryDetails model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from .NamedValue import NamedValue


@dataclass
class RecoveryDetails:
    """The detailsOfRecovery block carried by Unidentified Persons cases.

    Missing Persons payloads have no such block, so every field stays None.
    """

    condition_of_remains: Optional[NamedValue]
    all_parts_recovered: Optional[bool]
    hands_not_recovered: Optional[bool]
    limbs_not_recovered: Optional[bool]
    torso_not_recovered: Optional[bool]

    @property
    def is_known(self) -> bool:
        return any(
            value is not None
            for value in (
                self.condition_of_remains,
                self.all_parts_recovered,
                self.hands_not_recovered,
                self.limbs_not_recovered,
                self.torso_not_recovered,
            )
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Condition of Remains": self.condition_of_remains.to_dict() if self.condition_of_remains else None,
            "All Parts Recovered": self.all_parts_recovered,
            "Hands Not Recovered": self.hands_not_recovered,
            "Limbs Not Recovered": self.limbs_not_recovered,
            "Torso Not Recovered": self.torso_not_recovered,
        }