"""CaseMedia model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .CaseImage import CaseImage


@dataclass
class CaseMedia:
    has_photo: bool
    document_count: int
    images: List[CaseImage] = field(default_factory=list)
    # These default-image URL pointers are only set when the case has a real
    # photo. NamUs ships the pointers on every case, but for a photo-less case
    # they resolve to a placeholder image, so they are left out there.
    default_image_thumbnail: Optional[str] = None
    default_image_poster: Optional[str] = None

    @property
    def image_count(self) -> int:
        """Number of parsed images, so the count is never stored twice."""
        return len(self.images)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Has Photo": self.has_photo,
            "Default Image Thumbnail": self.default_image_thumbnail,
            "Default Image Poster": self.default_image_poster,
            "Image Count": self.image_count,
            "Document Count": self.document_count,
            "Images": [image.to_dict() for image in self.images],
        }

