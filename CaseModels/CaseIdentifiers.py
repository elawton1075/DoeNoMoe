"""CaseIdentifiers model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class CaseIdentifiers:
    """The identifying fields of a case.

    The NamUs case ID is deliberately not stored as a standalone field: it is
    carried by the case link (and by the raw top-level ``id`` key), and
    ``namusNumber`` repeats the same value whenever NamUs populates it.
    """

    case_number: Any
    ncmec_number: Any
    agency_case_number: Any
    case_set: Any
    case_link: Any
    case_resolved: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Case Number": self.case_number,
            "NCMEC Number": self.ncmec_number,
            "Agency Case Number": self.agency_case_number,
            "Case Set": self.case_set,
            "Case Link": self.case_link,
            "Case Resolved": self.case_resolved,
        }