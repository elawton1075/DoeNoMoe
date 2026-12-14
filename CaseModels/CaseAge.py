"""CaseAge model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from .ValueRange import ValueRange


@dataclass
class CaseAge:
    """Age information for one case. Ranges that do not apply stay empty.

    ``projected_birth_years`` is the single birth-year range to compare across
    case sets:

    - Missing Persons also fill ``when_missing`` and ``now``. Birth years are exact
      when a birth date or year is on file, otherwise projected from the age when
      missing and the last contact date.
    - Unidentified Persons prefer NamUs's own ``estimatedYearOfBirth*`` estimate and
      fall back to a projection from the estimated age range and the date found. The
      old separate ``estimated_birth_years`` field was merged into this one, so the
      source of a given range is no longer tracked.

    The other fields are NamUs's own Unidentified Persons estimates:

    - ``estimated_age_at_death`` is the ``estimatedAgeFrom``/``estimatedAgeTo`` range,
      the more accurate of the two age fields (across 40 live cases it matches
      year-of-death minus year-of-birth exactly, while groups are coarse buckets).
      ``estimated_age_group`` (``estimatedAgeGroup``, e.g. "Adult - Pre 40") is never
      serialized on its own: it is the fallback value for ``estimated_age_at_death``
      when no numeric range exists, so one key carries the best age available.
    - ``estimated_year_of_death`` carries the sent ``estimatedYearOfDeath*`` bounds;
      when NamUs sent none, it is derived from the postmortem interval and the date
      found (found minus the PMI, or the found year alone), with an open lower bound.
    - The postmortem interval itself is a direct estimate.
    """

    when_missing: ValueRange
    now: ValueRange
    projected_birth_years: ValueRange
    estimated_age_at_death: ValueRange = field(default_factory=ValueRange)
    estimated_year_of_death: ValueRange = field(default_factory=ValueRange)
    # Fallback source for estimated_age_at_death only; not serialized on its own.
    estimated_age_group: str = ""
    postmortem_interval: Any = None
    postmortem_interval_unit: str = ""
    # Resolved by CaseTimeFrames, not by CaseParser. Carries the birth and death
    # year ranges plus the confidence behind each, which the raw fields above do
    # not. None for a case where time resolution has not been run.
    time_frames: Any = None

    @property
    def estimated_age_at_death_text(self) -> str:
        """Best available age display: the numeric range, else the group label, else ""."""
        if self.estimated_age_at_death.is_known:
            return self.estimated_age_at_death.range_text
        return self.estimated_age_group

    @property
    def postmortem_interval_text(self) -> str:
        """Display form of the estimate, like "6 Months", or "" when unknown."""
        if self.postmortem_interval is None:
            return ""
        return f"{self.postmortem_interval} {self.postmortem_interval_unit}".strip()

    def to_dict(self) -> Dict[str, Any]:
        output = {
            "When Missing": self.when_missing.to_dict(),
            "Now": self.now.to_dict(),
            "Projected Birth Years": self.projected_birth_years.to_dict(),
        }
        # Only Unidentified Persons fill these, so Missing output is unchanged.
        # The range is the accurate form; the group label is the fallback when
        # NamUs has no numeric estimate, and is never emitted as its own key.
        if self.estimated_age_at_death.is_known:
            output["Estimated Age At Death"] = self.estimated_age_at_death.to_dict()
        elif self.estimated_age_group:
            output["Estimated Age At Death"] = self.estimated_age_group
        if self.estimated_year_of_death.is_known:
            output["Estimated Year of Death"] = self.estimated_year_of_death.to_dict()
        if self.postmortem_interval is not None:
            output["Postmortem Interval"] = self.postmortem_interval
            output["Postmortem Interval Unit"] = self.postmortem_interval_unit
        if self.time_frames is not None:
            # The resolved ranges carry a confidence each, so a matcher can tell
            # a real NamUs birth date from one projected out of an age.
            output["Time Frames"] = self.time_frames.to_dict()
        return output
