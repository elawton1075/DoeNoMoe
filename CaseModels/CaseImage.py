"""CaseImage model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from .NamedValue import NamedValue


@dataclass
class CaseImage:
    """One entry from a case's images list.

    The raw entry also carries file metadata (storage keys, dimensions); the
    download pointer is the part worth keeping for downstream matching.
    """

    id: Optional[int]
    caption: Optional[str]
    category: Optional[NamedValue]
    is_public: Optional[bool]
    href_download: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ID": self.id,
            "Caption": self.caption,
            "Category": self.category.to_dict() if self.category else None,
            "Is Public": self.is_public,
            "Download URL": self.href_download,
        }