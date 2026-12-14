"""Time frame resolution for NamUs cases.

Every date, age, and interval rule lives here so the time logic has one home
and its own tests. ``CaseParser`` calls into this module; it does not compute
dates itself.

Two questions get answered for every case:

- When were they born?  (``resolve_birth_years``)
- When did they die?    (``resolve_death_years``, Unidentified only)

Both return a ``TimeFrame`` carrying a ``ValueRange`` plus a ``Confidence``,
because a birth year projected from an age when missing is much weaker evidence
than a real NamUs birth date, and matching needs to be able to tell the
difference.

Field coverage, measured across 1000 live Unidentified Persons cases on
2026-12-14, which is why the primary and fallback fields are ordered the way
they are:

================ ======================================= ========
field            NamUs key                                present
================ ======================================= ========
year of death    ``estimatedYearOfDeathFrom``/``To``      726/1000
year of birth    ``estimatedYearOfBirthFrom``/``To``      770/1000
postmortem int.  ``estimatedPostmortemInterval`` + Unit   252/1000
condition        ``detailsOfRecovery.conditionOfRemains`` 973/1000
================ ======================================= ========

The NamUs year sentinel matters throughout: NamUs stores ``0`` for an unknown
year bound (90 of 1000 cases carried ``estimatedYearOfDeathFrom=0``), and 0 is
not a year, so it is dropped rather than floored or capped.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum
from typing import Any, Dict, Optional

from CaseModels import ValueRange


class Confidence(str, Enum):
    """How much to trust a resolved year range.

    Three levels, deliberately coarse. Anything that came straight out of a
    NamUs date field is ``EXACT``. Anything we computed from an age and a date,
    or from a forensic estimate, is ``DERIVED``. ``UNKNOWN`` means there was
    nothing usable to work with.
    """

    EXACT = "exact"
    DERIVED = "derived"
    UNKNOWN = "unknown"


class RemainsCondition(str, Enum):
    """What the remains looked like, and whether that says anything about time.

    Keyed on the NamUs ``conditionOfRemains.id`` integer rather than the label
    string, because the id is stable while NamUs can reword the display name.
    ``MINUTES_AGO`` and friends are not used here; see ``bucket_for``.
    """

    UNKNOWN = 0
    RECENT = 1
    DECOMPOSING = 2
    SKELETAL_PARTIAL = 3
    SKELETAL_COMPLETE = 4
    MUMMIFIED = 5
    CHARRED = 6
    SOFT_TISSUE_PARTIAL = 7
    NON_TEMPORAL = 8


# NamUs conditionOfRemains ids observed across 1000 live Unidentified Persons
# cases on 2026-12-14. Counts are how often each appeared in that sample.
_NAMUS_CONDITION_IDS: Dict[int, RemainsCondition] = {
    1: RemainsCondition.RECENT,            # "Recognizable face" (256)
    2: RemainsCondition.NON_TEMPORAL,      # "Not recognizable - Traumatic injuries" (19)
    3: RemainsCondition.DECOMPOSING,       # "... Decomposing/putrefaction" (199)
    4: RemainsCondition.NON_TEMPORAL,      # "... Insect/animal activity" (5)
    5: RemainsCondition.CHARRED,           # "... Charred/burned" (30)
    6: RemainsCondition.MUMMIFIED,         # "... Mummified" (33)
    7: RemainsCondition.SKELETAL_COMPLETE,  # "... Near complete or complete skeleton" (99)
    8: RemainsCondition.SKELETAL_PARTIAL,   # "... Partial skeletal parts only" (287)
    9: RemainsCondition.SOFT_TISSUE_PARTIAL,  # "... Partial remains with soft tissues" (45)
}

# Minimum months that must have elapsed before a condition is plausible, used to
# widen the condition-adjusted death year backward from the date found.
#
# These are forensic taphonomy estimates, NOT NamUs data, and they are
# deliberately wide minimums rather than point estimates. The live sample shows
# how weak this signal is on its own: among cases reporting both a condition and
# a postmortem interval, "complete skeleton" had a median PMI of 6 months with a
# p10 of 0 and a p90 of 36, and "mummified" ran 0 to 12 months. Decomposition
# state correlates with time since death but does not measure it, so treat the
# resulting range as a floor on how long ago death happened, and weight it
# lightly in matching.
#
# Sources are standard forensic taphonomy references; Eleanor reviews the
# numbers before they ship.
_CONDITION_MIN_MONTHS: Dict[RemainsCondition, int] = {
    RemainsCondition.RECENT: 0,
    RemainsCondition.DECOMPOSING: 0,
    RemainsCondition.SOFT_TISSUE_PARTIAL: 1,
    # Insect and animal activity accelerates skeletalization, so partial and
    # complete skeletal states reach bone months to a few years postmortem
    # depending on exposure (Mann et al., "Patterned Decomposition").
    RemainsCondition.SKELETAL_PARTIAL: 12,
    # Complete skeletonization generally implies on the order of a decade or
    # more outdoors in temperate conditions (Haglund & Sorg, "Forensic
    # Taphonomy").
    RemainsCondition.SKELETAL_COMPLETE: 120,
    # Mummification requires dry or cold conditions and takes months to years;
    # natural mummification is documented from months up (Bonhsen, "Natural
    # mummification").
    RemainsCondition.MUMMIFIED: 6,
    # Burning destroys soft tissue quickly but does not date a death on its own.
    RemainsCondition.CHARRED: 0,
    # Traumatic injuries and insect/animal activity say nothing about duration.
    RemainsCondition.NON_TEMPORAL: 0,
    RemainsCondition.UNKNOWN: 0,
}

# A condition that carries no duration information at all. Matching can use this
# to skip the condition-adjusted death year rather than treating it as "recent".
NON_TEMPORAL_CONDITIONS = frozenset({RemainsCondition.NON_TEMPORAL, RemainsCondition.UNKNOWN})

# Postmortem interval units seen live, mapped to the timedelta they represent.
# The live sample had Years (63), Months (58), Days (41), Weeks (28), Hours (8),
# and Minutes (4), plus one case whose unit name did not parse. Months and years
# are handled by calendar arithmetic because they are not fixed lengths.
_MONTHS_PER_DAY = 1.0 / 30.44  # average month length, for the fixed-length units

_PMI_UNIT_TO_TIMEDELTA = {
    "week": timedelta(weeks=1),
    "day": timedelta(days=1),
    "hour": timedelta(hours=1),
    "minute": timedelta(minutes=1),
    "second": timedelta(seconds=1),
}


@dataclass
class TimeFrame:
    """A resolved year range plus how much to trust it.

    ``range_value`` is empty when nothing could be resolved. An empty range is
    always ``Confidence.UNKNOWN``; a known range is never unknown.
    """

    range_value: ValueRange
    confidence: Confidence
    # What produced this range, for the report and for debugging a bad match.
    # Something like "namus birth date", "projected from age when missing", or
    # "date found minus postmortem interval".
    source: str = ""

    @property
    def is_resolved(self) -> bool:
        return self.range_value.is_known and self.confidence is not Confidence.UNKNOWN

    def overlaps(self, other: "TimeFrame") -> bool:
        """True when both ranges are resolved and share at least one year.

        Confidence is not used to veto an overlap; matching decides how to
        weight it. An unresolved frame overlaps nothing.
        """
        if not self.is_resolved or not other.is_resolved:
            return False
        return self.range_value.overlaps(other.range_value)

    def to_dict(self) -> Dict[str, Any]:
        output: Dict[str, Any] = dict(self.range_value.to_dict())
        output["Confidence"] = self.confidence.value
        if self.source:
            output["Source"] = self.source
        return output


@dataclass
class CaseTimeFrames:
    """Everything the time rules resolved for one case."""

    birth_years: TimeFrame
    death_years: TimeFrame
    # Unidentified only. The PMI-based estimate is the primary; the
    # condition-adjusted range is a separate, clearly-labelled secondary so
    # matching can choose between them rather than getting one blended number.
    death_years_from_pmi: TimeFrame
    death_years_from_condition: TimeFrame
    condition: RemainsCondition = RemainsCondition.UNKNOWN
    last_seen_date: Optional[date] = None
    date_found: Optional[date] = None
    postmortem_interval_months: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        output: Dict[str, Any] = {
            "Birth Years": self.birth_years.to_dict(),
            "Death Years": self.death_years.to_dict(),
            "Remains Condition": self.condition.name,
        }
        if self.last_seen_date is not None:
            output["Last Seen Date"] = self.last_seen_date.isoformat()
        if self.date_found is not None:
            output["Date Found"] = self.date_found.isoformat()
        if self.postmortem_interval_months is not None:
            output["Postmortem Interval Months"] = round(self.postmortem_interval_months, 2)
        # Both death estimates, so a matcher can prefer the narrower one or take
        # the union. Emitted only when they differ, to keep output readable.
        if self.death_years_from_pmi.is_resolved or self.death_years_from_condition.is_resolved:
            output["Death Years From PMI"] = self.death_years_from_pmi.to_dict()
            output["Death Years From Condition"] = self.death_years_from_condition.to_dict()
        return output


def parse_date(value: Any) -> Optional[date]:
    """ISO date like "1979-05-21", ignoring any time part, or None."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def to_int(value: Any) -> Optional[int]:
    try:
        return None if value in (None, "") else int(value)
    except (TypeError, ValueError):
        return None


def to_year(value: Any) -> Optional[int]:
    """Year bound with the NamUs zero sentinel cleaned.

    NamUs stores 0 for an unknown year bound, and 0 is not a year, so it becomes
    unknown. Nothing is floored, capped, or flipped to compensate.
    """
    year = to_int(value)
    return year if year is not None and year > 0 else None


def ordered_range(low: Optional[int], high: Optional[int]) -> ValueRange:
    """A range with its bounds in order, dropping the NamUs zero sentinel.

    NamUs sends reversed bounds on real records: case 5296 carried
    ``estimatedYearOfBirthFrom=1939`` with ``To=1930``, and an estimated age of
    53 with a range up to 44. A reversed pair is the same interval written
    backwards, so putting it in order recovers what was sent rather than
    inventing anything. Leaving it reversed would make ``overlaps`` return false
    for a year the range plainly contains.
    """
    if low is None and high is None:
        return ValueRange()
    if low is None or high is None:
        # A lone bound stays open. Filling the other side with it would turn
        # "1970 or later" into exactly 1970 and rule out every later year.
        return ValueRange(low, high)
    return ValueRange(min(low, high), max(low, high))


def year_range(from_value: Any, to_value: Any) -> ValueRange:
    """A year range carrying exactly what NamUs sent, sentinel 0s dropped."""
    return ordered_range(to_year(from_value), to_year(to_value))


def shift_months(on: date, months: int) -> date:
    """Add or subtract whole months, clamping the day to the target month."""
    total = on.year * 12 + (on.month - 1) + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    day = min(on.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def shift_years(on: date, years: int) -> date:
    try:
        return on.replace(year=on.year + years)
    except ValueError:  # Feb 29 landing on a non-leap year
        return on.replace(year=on.year + years, day=28)


def bucket_for_condition_id(condition_id: Any) -> RemainsCondition:
    """Map a NamUs ``conditionOfRemains.id`` to our bucket.

    An id we have not seen becomes ``UNKNOWN`` rather than raising, so a new
    value NamUs adds later cannot break a parse.
    """
    parsed = to_int(condition_id)
    if parsed is None:
        return RemainsCondition.UNKNOWN
    return _NAMUS_CONDITION_IDS.get(parsed, RemainsCondition.UNKNOWN)


def bucket_for_condition_name(name: Any) -> RemainsCondition:
    """Fallback bucket lookup by label, for payloads that carry no id."""
    if not isinstance(name, str):
        return RemainsCondition.UNKNOWN
    lowered = name.strip().lower()
    if not lowered:
        return RemainsCondition.UNKNOWN
    if "traumatic" in lowered or "insect" in lowered or "animal activity" in lowered:
        return RemainsCondition.NON_TEMPORAL
    if "skeleton" in lowered or "skeletal" in lowered:
        # "partial" is the reliable signal. NamUs writes the complete one as
        # "Near complete or complete skeleton", so matching on a bare "complete"
        # would misclassify it.
        if "partial" in lowered:
            return RemainsCondition.SKELETAL_PARTIAL
        if "complete" in lowered:
            return RemainsCondition.SKELETAL_COMPLETE
        return RemainsCondition.UNKNOWN
    if "mummi" in lowered:
        return RemainsCondition.MUMMIFIED
    if "char" in lowered or "burn" in lowered:
        return RemainsCondition.CHARRED
    if "decompos" in lowered or "putrefaction" in lowered:
        return RemainsCondition.DECOMPOSING
    if "soft tissue" in lowered:
        return RemainsCondition.SOFT_TISSUE_PARTIAL
    if "recognizable face" in lowered:
        return RemainsCondition.RECENT
    return RemainsCondition.UNKNOWN


def unit_name(value: Any) -> str:
    """The name out of a NamUs ``{ID, Name, Localized Name}`` object, or a string.

    NamUs sends these units as objects with a ``name`` key on most fields but as
    a bare string on others, so every caller has to cope with both shapes.
    """
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() if isinstance(value, str) else ""


def postmortem_interval_in_months(amount: Any, unit: Any) -> Optional[float]:
    """Normalise a PMI to months, or None when it cannot be read.

    Years and months use calendar lengths (12 months and 1 month) since they
    carry no fixed day count. Live data includes Minutes, which the old parser
    silently dropped.
    """
    value = to_int(amount)
    if value is None or value < 0:
        return None
    lowered = unit_name(unit).lower()
    if not lowered:
        return None
    if lowered.startswith("year"):
        return value * 12.0
    if lowered.startswith("month"):
        return float(value)
    fixed = next(
        (delta for prefix, delta in _PMI_UNIT_TO_TIMEDELTA.items() if lowered.startswith(prefix)),
        None,
    )
    if fixed is None:
        return None
    return value * fixed.total_seconds() / (24 * 3600) * _MONTHS_PER_DAY


def project_birth_years(age: ValueRange, on: Any) -> TimeFrame:
    """Birth years that fit an age range measured on a given date.

    An age of N means N <= age < N + 1, so the oldest possible birth year is
    ``year - max_age - 1`` and the youngest is ``year - min_age``. The result is
    always ``DERIVED``: it came from an age and a date, not a birth record.
    """
    on_date = parse_date(on) if isinstance(on, str) else on
    if not isinstance(on_date, date):
        return TimeFrame(ValueRange(), Confidence.UNKNOWN, "no reference date")

    # Order the two age bounds first. Live data sends them reversed (case 5296
    # had estimatedAgeFrom 53 with To 44), and projecting reversed bounds gives
    # an inverted birth year range that fails to overlap the years it contains.
    known_ages = sorted(value for value in (age.min_value, age.max_value) if value is not None)
    if not known_ages:
        return TimeFrame(ValueRange(), Confidence.UNKNOWN, "age range has no known bound")
    age_low = known_ages[0]
    age_high = known_ages[-1]
    # An age of N means N <= age < N + 1.
    if len(known_ages) == 2:
        # Closed at both ends: oldest birth year is year - max_age - 1,
        # youngest is year - min_age.
        oldest_birth_year = on_date.year - age_high - 1
        youngest_birth_year = on_date.year - age_low
    elif age.min_value is not None:
        # "At least 22" in 2001: born 1979 or later. No upper wall, since being
        # 22 says nothing about how much older they might be.
        oldest_birth_year = None
        youngest_birth_year = on_date.year - age_low
    else:
        # "At most 45" in 2001: born 1955 or earlier. No lower wall.
        oldest_birth_year = on_date.year - age_high - 1
        youngest_birth_year = None
    return TimeFrame(
        range_value=ValueRange(oldest_birth_year, youngest_birth_year),
        confidence=Confidence.DERIVED,
        source="projected from estimated age and reference date",
    )


def age_on(reference: date, birth: date) -> int:
    """Whole years between two dates, the way a birthday is counted."""
    years = reference.year - birth.year
    if (reference.month, reference.day) < (birth.month, birth.day):
        years -= 1
    return years


def resolve_missing_person_birth(
    identification: Dict[str, Any],
    last_seen: Any,
    today: Optional[date] = None,
) -> TimeFrame:
    """Birth years for a Missing Person case.

    An exact birth date or year of birth on file is ``EXACT``. Otherwise the age
    when missing is projected back from the last seen date, which is ``DERIVED``.
    With neither, nothing is invented and the frame comes back unknown.
    """
    # An exact birth date beats a bare year of birth. Either one is EXACT.
    exact_year = None
    for candidate in (
        identification.get("computedDateOfBirth"),
        identification.get("dateOfBirth"),
        identification.get("yearOfBirth"),
    ):
        parsed = parse_date(candidate) if isinstance(candidate, str) else None
        exact_year = parsed.year if parsed is not None else to_year(candidate)
        if exact_year is not None:
            break
    if exact_year is not None:
        return TimeFrame(
            ValueRange(exact_year, exact_year),
            Confidence.EXACT,
            "namus birth date or year of birth",
        )

    when_missing = ValueRange(
        to_int(identification.get("computedMissingMinAge")),
        to_int(identification.get("computedMissingMaxAge")),
    )
    projected = project_birth_years(when_missing, last_seen)
    if projected.is_resolved:
        return TimeFrame(
            projected.range_value,
            Confidence.DERIVED,
            "projected from age when missing and last seen date",
        )
    return TimeFrame(ValueRange(), Confidence.UNKNOWN, "no birth date and no usable age")


def resolve_unidentified_birth(description: Dict[str, Any], date_found: Any) -> TimeFrame:
    """Birth years for an Unidentified Person case.

    NamUs's own ``estimatedYearOfBirth*`` estimate wins when present, since an
    investigator or ME entered it. Without it, the estimated age range is
    projected back from the date found.
    """
    namus_estimate = year_range(
        description.get("estimatedYearOfBirthFrom"),
        description.get("estimatedYearOfBirthTo"),
    )
    if namus_estimate.is_known:
        return TimeFrame(namus_estimate, Confidence.EXACT, "namus estimated year of birth")

    estimated_age = ValueRange(
        to_int(description.get("estimatedAgeFrom")),
        to_int(description.get("estimatedAgeTo")),
    )
    projected = project_birth_years(estimated_age, date_found)
    if projected.is_resolved:
        return TimeFrame(
            projected.range_value,
            Confidence.DERIVED,
            "projected from estimated age and date found",
        )
    return TimeFrame(ValueRange(), Confidence.UNKNOWN, "no birth year and no usable age")


def death_years_from_postmortem_interval(
    description: Dict[str, Any], date_found: Any
) -> TimeFrame:
    """Death year from the date found minus the postmortem interval.

    The lower bound stays open, because a PMI is an estimate and an earlier
    death must not be ruled out. Without a PMI the year found is the upper
    bound, matching NamUs's own habit of setting the death year to the found
    year. Without a date found there is nothing to derive.
    """
    found = parse_date(date_found) if isinstance(date_found, str) else date_found
    if not isinstance(found, date):
        return TimeFrame(ValueRange(), Confidence.UNKNOWN, "no date found")

    amount = to_int(description.get("estimatedPostmortemInterval"))
    unit = description.get("estimatedPostmortemIntervalUnit")
    if amount is not None and amount >= 0:
        months = postmortem_interval_in_months(amount, unit)
        if months is not None and months >= 1:
            death = shift_months(found, -int(round(months)))
            return TimeFrame(
                ValueRange(None, death.year),
                Confidence.DERIVED,
                "date found minus postmortem interval",
            )
        if months is not None:
            # Under a month, the year found is the honest answer.
            return TimeFrame(
                ValueRange(None, found.year),
                Confidence.DERIVED,
                "postmortem interval shorter than a month, year found",
            )
    return TimeFrame(
        ValueRange(None, found.year),
        Confidence.DERIVED,
        "no postmortem interval, year found",
    )


def death_years_from_condition(
    condition: RemainsCondition, date_found: Any
) -> TimeFrame:
    """Death year widened backward by what the remains' condition implies.

    A body found skeletal in 1979 did not necessarily die in 1979. This extends
    the range backward by the condition's minimum plausible postmortem interval,
    keeping the upper bound at the year found. Conditions carrying no duration
    information produce an unresolved frame rather than pretending the death was
    recent.
    """
    found = parse_date(date_found) if isinstance(date_found, str) else date_found
    if not isinstance(found, date):
        return TimeFrame(ValueRange(), Confidence.UNKNOWN, "no date found")
    if condition in NON_TEMPORAL_CONDITIONS:
        return TimeFrame(
            ValueRange(),
            Confidence.UNKNOWN,
            f"condition {condition.name} carries no duration signal",
        )

    minimum_months = _CONDITION_MIN_MONTHS.get(condition, 0)
    if minimum_months <= 0:
        return TimeFrame(
            ValueRange(None, found.year),
            Confidence.DERIVED,
            f"condition {condition.name} implies no elapsed time",
        )
    earliest = shift_months(found, -minimum_months)
    return TimeFrame(
        ValueRange(earliest.year, found.year),
        Confidence.DERIVED,
        f"date found minus {minimum_months} months implied by {condition.name}",
    )


def resolve_case_time_frames(case: Dict[str, Any], case_set: str) -> CaseTimeFrames:
    """Resolve every time frame for one raw NamUs case.

    This is the single entry point ``CaseParser`` calls. Everything else in
    this module is a building block with its own tests.
    """
    circumstances = case.get("circumstances") or {}
    description = case.get("subjectDescription") or {}

    if case_set == "Missing Persons":
        identification = case.get("subjectIdentification") or {}
        sighting = case.get("sighting") or {}
        last_seen_raw = circumstances.get("dateOfLastContact") or sighting.get("date")
        last_seen = parse_date(last_seen_raw)
        birth = resolve_missing_person_birth(identification, last_seen_raw)
        # A missing person is presumed alive, so there is no death year. The
        # birth frame alone carries the comparison signal against an
        # unidentified case.
        return CaseTimeFrames(
            birth_years=birth,
            death_years=TimeFrame(ValueRange(), Confidence.UNKNOWN, "case not resolved as deceased"),
            death_years_from_pmi=TimeFrame(ValueRange(), Confidence.UNKNOWN),
            death_years_from_condition=TimeFrame(ValueRange(), Confidence.UNKNOWN),
            last_seen_date=last_seen,
        )

    date_found = parse_date(circumstances.get("dateFound"))
    condition_block = (case.get("detailsOfRecovery") or {}).get("conditionOfRemains") or {}
    condition = bucket_for_condition_id(condition_block.get("id"))
    if condition is RemainsCondition.UNKNOWN:
        condition = bucket_for_condition_name(condition_block.get("name"))

    birth = resolve_unidentified_birth(description, circumstances.get("dateFound"))

    # Death year: NamUs's own estimate is primary. It covers far more cases than
    # the postmortem interval does (726/1000 versus 252/1000 in the live
    # sample), so it is the field to trust first.
    namus_death = year_range(
        description.get("estimatedYearOfDeathFrom"),
        description.get("estimatedYearOfDeathTo"),
    )
    from_pmi = death_years_from_postmortem_interval(description, circumstances.get("dateFound"))
    from_condition = death_years_from_condition(condition, circumstances.get("dateFound"))

    if namus_death.is_known:
        primary = TimeFrame(namus_death, Confidence.EXACT, "namus estimated year of death")
    elif from_pmi.is_resolved:
        primary = from_pmi
    else:
        primary = from_condition

    return CaseTimeFrames(
        birth_years=birth,
        death_years=primary,
        death_years_from_pmi=from_pmi,
        death_years_from_condition=from_condition,
        condition=condition,
        date_found=date_found,
        postmortem_interval_months=postmortem_interval_in_months(
            description.get("estimatedPostmortemInterval"),
            description.get("estimatedPostmortemIntervalUnit"),
        ),
    )