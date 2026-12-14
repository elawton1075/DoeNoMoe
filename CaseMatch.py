"""Score how well an Unidentified Persons case matches a Missing Persons case.

The design lesson comes from a real pair, MP21441 against UP735. Same county,
same sheriff's office, body found two days apart, identical ethnicity and sex
and height. It is not a match: the missing person was 33 in 1989 and the body
was estimated at 50 to 60, a 16 year birth gap, and the body was found two days
*before* the person was last seen. Geography and agency agreement are exactly
the things that make a pair look tempting, and they are the weakest signals here.

So the weights follow one rule: **fields that cannot change carry the score.**

Immutable, and weighted highest:
    sex, ethnicity, birth year, eye color

Mutable, and weighted lower with tolerance:
    height, weight, hair color (it grays), age at death (an estimate)

Not scored at all:
    county, city, state, investigating agency. A body and a missing person in
    the same county is common, and it is what made MP21441 look like a match.

Scoring is weights only, no field vetoes. Everything contributes to one number,
except date logic, which is a large negative rather than a veto because a body
cannot be found before someone goes missing.

Tolerance scales with the magnitude of the value and with the ``Confidence``
that :mod:`CaseTimeFrames` already computed: an exact NamUs birth date gets no
slack, a projected range gets slack because the range is already wide.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from CaseModels import CaseBreakdown, ParsedCase
from CaseTimeFrames import Confidence

# Weights. Immutable fields are worth several times a mutable one, so a pair can
# trade height agreement against a birth year conflict and still lose.
WEIGHT_BIRTH_YEAR = 30
WEIGHT_EYE_COLOR = 12
WEIGHT_MARKER = 10
WEIGHT_HEIGHT = 6
WEIGHT_WEIGHT = 5
WEIGHT_AGE_AT_DEATH = 6
WEIGHT_HAIR_COLOR = 4
WEIGHT_CLOTHING = 6
#
# Sex and ethnicity are immutable but they do not discriminate. Almost every
# pair of men with a Hispanic background agrees on both, so at their old weights
# they handed out 35 free points, more than every mutable field combined, and
# carried a pair with a 16 year birth gap all the way to 86%. They rule people
# out rather than confirm a match, so each is capped at a small share of the
# total and the confirming weight sits on the fields that actually separate
# people.
WEIGHT_SEX = 6
WEIGHT_ETHNICITY = 6
# A body found before the person was last seen is not a matter of degree.
WEIGHT_DATE_IMPOSSIBLE = 60
WEIGHT_DATE_ORDERING = 10

# A field this heavy, when it fails, drags the achievable ceiling down with it.
# Set above every mutable weight combined, so weak agreement cannot quietly
# carry a pair whose decisive immutable field disagrees.
HEAVY_FIELD_WEIGHT = 12
# Below this agreement a heavy field counts as failed and its weight leaves the
# ceiling. Anything above still contributes proportionally.
HEAVY_FIELD_PASS_MARK = 0.5
# Never let the ceiling fall below a third of the base, so the number stays
# meaningful rather than collapsing to nothing.
MIN_CEILING_FRACTION = 0.34

# Tolerance as a fraction of the value being compared, since a 10 percent error
# on a tall person is a bigger absolute miss than on a short one.
HEIGHT_TOLERANCE_FRACTION = 0.03  # about 2 inches on a 70 inch person
WEIGHT_TOLERANCE_FRACTION = 0.15  # about 27 pounds on a 180 pound person
AGE_AT_DEATH_TOLERANCE_YEARS = 5  # an estimate from dental or skeletal evidence

# A derived (projected) birth year range is already wide, so it earns slack. An
# exact NamUs birth date earns none.
DERIVED_BIRTH_YEAR_SLACK_YEARS = 2
EXACT_BIRTH_YEAR_SLACK_YEARS = 0

# Marker keywords pulled out of free text physical features. NamUs has no
# structured dental, fingerprint, or DNA field; permanent marks live in
# physicalFeatureDescriptions as prose like "Rose tattoo" or "Surgical scar".
MARKER_KEYWORDS = (
    "tattoo",
    "scar",
    "birthmark",
    "mole",
    "amputat",
    "prosthe",
    "implant",
    "piercing",
    "deformity",
    "surgical",
    "missing digit",
    "missing finger",
    "missing limb",
)

# Fields that mean "no data" rather than "no match".
_UNKNOWN_VALUES = {"", "n/a", "na", "none", "unknown", "unknown"}


@dataclass
class FieldScore:
    """One field's contribution, with enough detail to explain the total."""

    name: str
    weight: int
    # 0.0 to 1.0, how well the two values agree.
    agreement: float
    # Why it scored this. Shown in the breakdown so a human can audit it.
    detail: str
    # False when one side had no data, which is not the same as disagreement.
    compared: bool = True

    @property
    def points(self) -> float:
        """Signed contribution. Negative weight means a penalty."""
        if not self.compared:
            return 0.0
        return self.weight * self.agreement

    def to_dict(self) -> Dict[str, Any]:
        return {
            "Field": self.name,
            "Weight": self.weight,
            "Agreement": round(self.agreement, 3),
            "Points": round(self.points, 2),
            "Compared": self.compared,
            "Detail": self.detail,
        }


@dataclass
class MatchResult:
    """The full verdict on one pair."""

    total: float
    max_possible: float
    scores: List[FieldScore] = field(default_factory=list)
    # Share of the comparable weight that was actually judgeable, 0.0 to 1.0.
    # Read alongside the percentage: a high score on thin evidence is not a
    # strong match, and this is how you can tell.
    coverage: float = 0.0
    # Set when the pair could not be compared at all, such as two missing people.
    note: str = ""

    @property
    def percent(self) -> float:
        if self.max_possible <= 0:
            return 0.0
        return max(0.0, min(100.0, 100.0 * self.total / self.max_possible))

    def strongest(self) -> Optional[FieldScore]:
        compared = [s for s in self.scores if s.compared and s.points > 0]
        return max(compared, key=lambda s: s.points) if compared else None

    def biggest_conflict(self) -> Optional[FieldScore]:
        compared = [s for s in self.scores if s.compared and s.points < 0]
        return min(compared, key=lambda s: s.points) if compared else None

    def explain(self) -> str:
        """A plain language summary of what drove the score."""
        lines: List[str] = []
        if self.note:
            return self.note
        lines.append(
            f"Score {self.total:.1f} of {self.max_possible:.0f} ({self.percent:.0f}%), "
            f"judged on {self.coverage * 100:.0f}% of the comparable fields."
        )
        best = self.strongest()
        if best:
            lines.append(f"Strongest agreement: {best.name}, {best.detail}")
        worst = self.biggest_conflict()
        if worst:
            lines.append(f"Biggest conflict: {worst.name}, {worst.detail}")
        skipped = [s.name for s in self.scores if not s.compared]
        if skipped:
            lines.append("Not compared, one side had no data: " + ", ".join(skipped))
        return " ".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        output: Dict[str, Any] = {
            "Total": round(self.total, 2),
            "MaxPossible": round(self.max_possible, 1),
            "Percent": round(self.percent, 1),
            "Coverage": round(self.coverage, 3),
            "Explanation": self.explain(),
            "Fields": [score.to_dict() for score in self.scores],
        }
        if self.note:
            output["Note"] = self.note
        return output


def _is_known(value: Any) -> bool:
    """False for empty, None, and the placeholder strings NamUs uses."""
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip().lower() not in _UNKNOWN_VALUES
    return True


def _normalise(value: Any) -> str:
    return str(value).strip().lower() if value is not None else ""


def _steep_then_flat(distance: float, tolerance: float) -> float:
    """Agreement that holds up near zero and drops off past the tolerance.

    Inside half the tolerance the score barely moves, so a small miss on a
    sloppy record still counts. Past the tolerance it decays steeply toward
    zero, so a real divergence is a real zero rather than a partial credit.
    """
    if tolerance <= 0:
        return 1.0 if distance <= 0 else 0.0
    ratio = distance / tolerance
    if ratio <= 0.5:
        return 1.0
    if ratio >= 2.0:
        return 0.0
    # Smooth falloff across the 0.5 to 2.0 tolerance band.
    return max(0.0, min(1.0, (2.0 - ratio) / 1.5))


def _scaled_tolerance(value: Optional[float], fraction: float, floor: float) -> float:
    """Tolerance scaled to the size of the value, never smaller than ``floor``."""
    if value is None:
        return floor
    return max(floor, abs(value) * fraction)


def _midpoint(low: Any, high: Any) -> Optional[float]:
    """Centre of a reported range, or the single value when only one is set."""
    numbers = [float(value) for value in (low, high) if _is_known(value)]
    if not numbers:
        return None
    return sum(numbers) / len(numbers)


def _score_exact_text(name: str, weight: int, mine: Any, theirs: Any) -> FieldScore:
    """Immutable categorical field: equal, different, or not comparable."""
    if not (_is_known(mine) and _is_known(theirs)):
        return FieldScore(name, weight, 0.0, "one side has no data", compared=False)
    if _normalise(mine) == _normalise(theirs):
        return FieldScore(name, weight, 1.0, f"both {mine}")
    return FieldScore(name, weight, 0.0, f"{mine} vs {theirs}")


def _score_sex(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    return _score_exact_text("Sex", WEIGHT_SEX, missing.demographics.sex, remains.demographics.sex)


def _score_ethnicity(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """Any shared ethnicity counts, since both sides list several."""
    mine = {_normalise(e.name) for e in missing.demographics.ethnicities if _is_known(e.name)}
    theirs = {_normalise(e.name) for e in remains.demographics.ethnicities if _is_known(e.name)}
    if not mine or not theirs:
        return FieldScore("Ethnicity", WEIGHT_ETHNICITY, 0.0, "one side has no data", compared=False)
    shared = mine & theirs
    if shared:
        return FieldScore("Ethnicity", WEIGHT_ETHNICITY, 1.0, f"both list {', '.join(sorted(shared))}")
    return FieldScore(
        "Ethnicity",
        WEIGHT_ETHNICITY,
        0.0,
        f"{', '.join(sorted(mine))} vs {', '.join(sorted(theirs))}",
    )


def _birth_year_bounds(breakdown: CaseBreakdown) -> Tuple[Optional[int], Optional[int], Confidence]:
    """The resolved birth year range and how much to trust it."""
    frames = breakdown.age.time_frames
    if frames is None:
        return None, None, Confidence.UNKNOWN
    year_range = frames.birth_years.range_value
    return year_range.min_value, year_range.max_value, frames.birth_years.confidence


def _gap_between(low_a: Optional[int], high_a: Optional[int], low_b: Optional[int], high_b: Optional[int]) -> Optional[int]:
    """Years between two ranges, or 0 when they overlap."""
    if None in (low_a, high_a, low_b, high_b):
        return None
    if low_a <= high_b and low_b <= high_a:
        return 0  # they overlap
    return max(low_a - high_b, low_b - high_a)


def _score_birth_year(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """The heaviest field, and the one the MP21441 pair fails on.

    The missing person side is treated as hard when it is an exact NamUs date,
    because that came from a birth certificate or a report. A projected range
    earns slack, because it is already wide. The remains side earns slack from
    the confidence too, since an age at death is an estimate.
    """
    mine_low, mine_high, mine_confidence = _birth_year_bounds(missing)
    their_low, their_high, their_confidence = _birth_year_bounds(remains)
    if mine_low is None and mine_high is None:
        return FieldScore("Birth Years", WEIGHT_BIRTH_YEAR, 0.0, "no birth year on the missing side", compared=False)
    if their_low is None and their_high is None:
        return FieldScore("Birth Years", WEIGHT_BIRTH_YEAR, 0.0, "no birth year on the remains side", compared=False)

    gap = _gap_between(mine_low, mine_high, their_low, their_high)
    if gap is None:
        return FieldScore("Birth Years", WEIGHT_BIRTH_YEAR, 0.0, "one range is open ended", compared=False)

    slack = (
        DERIVED_BIRTH_YEAR_SLACK_YEARS
        if mine_confidence is Confidence.DERIVED or their_confidence is Confidence.DERIVED
        else EXACT_BIRTH_YEAR_SLACK_YEARS
    )
    tolerance = max(slack, 1)
    agreement = _steep_then_flat(float(gap), float(tolerance))
    if gap == 0:
        detail = "birth year ranges overlap"
    else:
        detail = (
            f"{gap} year gap "
            f"({mine_low}-{mine_high} vs {their_low}-{their_high}), "
            f"tolerance {tolerance} year, confidence {mine_confidence.value}/{their_confidence.value}"
        )
    return FieldScore("Birth Years", WEIGHT_BIRTH_YEAR, agreement, detail)


def _score_eye_color(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    return _score_exact_text(
        "Eye Color", WEIGHT_EYE_COLOR,
        missing.physical_description.eye_color, remains.physical_description.eye_color,
    )


def _score_height(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    mine = _midpoint(
        missing.physical_description.height_min_inches, missing.physical_description.height_max_inches
    )
    theirs = _midpoint(
        remains.physical_description.height_min_inches, remains.physical_description.height_max_inches
    )
    if mine is None or theirs is None:
        return FieldScore("Height", WEIGHT_HEIGHT, 0.0, "one side has no measurement", compared=False)
    distance = abs(mine - theirs)
    tolerance = _scaled_tolerance(mine, HEIGHT_TOLERANCE_FRACTION, floor=1.0)
    return FieldScore(
        "Height",
        WEIGHT_HEIGHT,
        _steep_then_flat(distance, tolerance),
        f"{mine:.0f} vs {theirs:.0f} inches, {distance:.1f} apart, tolerance {tolerance:.1f}",
    )


def _score_weight(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    mine = _midpoint(
        missing.physical_description.weight_min_pounds, missing.physical_description.weight_max_pounds
    )
    theirs = _midpoint(
        remains.physical_description.weight_min_pounds, remains.physical_description.weight_max_pounds
    )
    if mine is None or theirs is None:
        return FieldScore("Weight", WEIGHT_WEIGHT, 0.0, "one side has no measurement", compared=False)
    distance = abs(mine - theirs)
    tolerance = _scaled_tolerance(mine, WEIGHT_TOLERANCE_FRACTION, floor=10.0)
    return FieldScore(
        "Weight",
        WEIGHT_WEIGHT,
        _steep_then_flat(distance, tolerance),
        f"{mine:.0f} vs {theirs:.0f} pounds, {distance:.1f} apart, tolerance {tolerance:.1f}",
    )


def _score_hair_color(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """Mutable, and worth little: hair grays, so a mismatch is weak evidence."""
    return _score_exact_text(
        "Hair Color", WEIGHT_HAIR_COLOR,
        missing.physical_description.hair_color, remains.physical_description.hair_color,
    )


def _score_age_at_death(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """Only comparable when both sides carry an age, which is rare.

    An unidentified body's age is an estimate from dental or skeletal evidence,
    so it gets generous tolerance rather than being held to the missing record.
    """
    mine = _midpoint(
        missing.age.estimated_age_at_death.min_value, missing.age.estimated_age_at_death.max_value
    )
    theirs = _midpoint(
        remains.age.estimated_age_at_death.min_value, remains.age.estimated_age_at_death.max_value
    )
    if mine is None or theirs is None:
        return FieldScore("Age At Death", WEIGHT_AGE_AT_DEATH, 0.0, "no age at death on both sides", compared=False)
    distance = abs(mine - theirs)
    return FieldScore(
        "Age At Death",
        WEIGHT_AGE_AT_DEATH,
        _steep_then_flat(distance, float(AGE_AT_DEATH_TOLERANCE_YEARS)),
        f"{mine:.0f} vs {theirs:.0f} years, {distance:.0f} apart, tolerance {AGE_AT_DEATH_TOLERANCE_YEARS}",
    )


def _marker_keywords(breakdown: CaseBreakdown) -> set:
    """Marker types found in the free text physical features.

    NamUs has no structured field for these, so this is pattern matching over
    prose. It is deliberately coarse: it compares the *kind* of mark, not
    whether two roses are the same rose.
    """
    found = set()
    for item in breakdown.physical_features.items:
        haystack = " ".join(
            part for part in (item.type, item.location, item.value, item.description) if part
        ).lower()
        for keyword in MARKER_KEYWORDS:
            if keyword in haystack:
                found.add(keyword)
    return found


def _score_markers(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """A shared permanent mark is strong corroboration; a missing list is not.

    Agencies often record no physical features at all, so one side being empty
    is unknown rather than disagreement. Only a shared marker earns points.
    """
    mine = _marker_keywords(missing)
    theirs = _marker_keywords(remains)
    if not mine or not theirs:
        return FieldScore(
            "Permanent Marks", WEIGHT_MARKER, 0.0,
            "no markers recorded on at least one side, treated as unknown", compared=False,
        )
    shared = mine & theirs
    if shared:
        return FieldScore("Permanent Marks", WEIGHT_MARKER, 1.0, f"both list {', '.join(sorted(shared))}")
    return FieldScore(
        "Permanent Marks",
        WEIGHT_MARKER,
        0.0,
        f"no overlap: {', '.join(sorted(mine))} vs {', '.join(sorted(theirs))}",
    )


def _clothing_categories(breakdown: CaseBreakdown) -> set:
    return {_normalise(item.category) for item in breakdown.clothing_and_accessories.items if _is_known(item.category)}


def _score_clothing(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """Weak by design: blue jeans is the most common thing anybody wears.

    Only the category overlap is compared, not the item text, which is free
    prose that differs in wording between an agency describing what someone was
    wearing and an investigator describing what was found on a body.
    """
    mine = _clothing_categories(missing)
    theirs = _clothing_categories(remains)
    if not mine or not theirs:
        return FieldScore("Clothing", WEIGHT_CLOTHING, 0.0, "one side has no clothing recorded", compared=False)
    shared = mine & theirs
    agreement = len(shared) / max(len(mine), len(theirs))
    if not shared:
        return FieldScore("Clothing", WEIGHT_CLOTHING, 0.0, f"no shared categories: {sorted(mine)} vs {sorted(theirs)}")
    return FieldScore("Clothing", WEIGHT_CLOTHING, agreement, f"shared categories: {', '.join(sorted(shared))}")


def _parse_iso_date(value: Any) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _score_date_ordering(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """A body cannot be found before the person was last seen.

    This is the check that decides MP21441 against UP735: the remains were in
    Greens Bayou on 1989-03-10 and Johnny Trevino was last seen on 1989-03-12.
    Weighted far above every other field, so no amount of county or clothing
    agreement can rescue it, but still expressed as a score rather than a veto.
    """
    last_seen = _parse_iso_date(missing.circumstances.date_last_contact)
    found = _parse_iso_date(remains.circumstances.date_found)
    if last_seen is None:
        return FieldScore("Date Ordering", WEIGHT_DATE_ORDERING, 0.0, "no last seen date", compared=False)
    if found is None:
        return FieldScore("Date Ordering", WEIGHT_DATE_ORDERING, 0.0, "no date found", compared=False)

    if found < last_seen:
        days = (last_seen - found).days
        return FieldScore(
            "Date Ordering",
            -WEIGHT_DATE_IMPOSSIBLE,
            1.0,
            f"remains found {days} day(s) BEFORE the person was last seen "
            f"({found.isoformat()} vs {last_seen.isoformat()})",
        )
    if found == last_seen:
        return FieldScore("Date Ordering", WEIGHT_DATE_ORDERING, 1.0, "found the same day as last seen")
    days = (found - last_seen).days
    # A short gap is consistent; a body found years later says nothing either
    # way, so it is not rewarded.
    if days <= 365:
        agreement = max(0.0, 1.0 - days / 365.0)
        return FieldScore("Date Ordering", WEIGHT_DATE_ORDERING, agreement, f"found {days} day(s) after last seen")
    return FieldScore(
        "Date Ordering", WEIGHT_DATE_ORDERING, 0.0,
        f"found {days} day(s) after last seen, too far apart to be informative",
    )


def score_pair(missing: ParsedCase, remains: ParsedCase) -> MatchResult:
    """Score one Missing Persons case against one Unidentified Persons case.

    The arguments are ordered deliberately: the first is the missing person,
    the second is the remains. Several rules are asymmetric for that reason.
    """
    if missing.breakdown.identifiers.case_set != "Missing Persons" or remains.breakdown.identifiers.case_set != "Unidentified Persons":
        return MatchResult(
            total=0.0,
            max_possible=0.0,
            note=(
                f"expected a Missing Persons case first and an Unidentified Persons case second, "
                f"got {missing.breakdown.identifiers.case_set} and {remains.breakdown.identifiers.case_set}"
            ),
        )

    scores = [
        _score_birth_year(missing.breakdown, remains.breakdown),
        _score_sex(missing.breakdown, remains.breakdown),
        _score_ethnicity(missing.breakdown, remains.breakdown),
        _score_eye_color(missing.breakdown, remains.breakdown),
        _score_date_ordering(missing.breakdown, remains.breakdown),
        _score_markers(missing.breakdown, remains.breakdown),
        _score_height(missing.breakdown, remains.breakdown),
        _score_weight(missing.breakdown, remains.breakdown),
        _score_age_at_death(missing.breakdown, remains.breakdown),
        _score_hair_color(missing.breakdown, remains.breakdown),
        _score_clothing(missing.breakdown, remains.breakdown),
    ]
    total = sum(score.points for score in scores)
    positive = [score for score in scores if score.weight > 0]
    base_ceiling = sum(score.weight for score in positive)

    # The ceiling stays the full weight of everything comparable, and a pair is
    # instead capped by how much of it could actually be judged. Dropping
    # unjudgeable weight from the ceiling was tried and backfired: eye color and
    # permanent marks are blank on most pairs, and removing them from the total
    # made a thin pair score 95% on the strength of six agreeing fields.
    #
    # Capping is the honest version. A pair judged on six of eleven fields cannot
    # be more than six elevenths confident, no matter how well those six agree.
    comparable_weight = sum(score.weight for score in positive if score.compared)
    coverage = comparable_weight / base_ceiling if base_ceiling else 0.0

    # A heavy immutable field that was compared and failed drags the ceiling
    # down as well. Without it, a 16 year birth gap scored 51%, because sex,
    # ethnicity, height, weight and clothing between two men of similar build in
    # one county add up to enough to look plausible.
    failed_heavy_weight = sum(
        score.weight
        for score in positive
        if score.weight >= HEAVY_FIELD_WEIGHT
        and score.compared
        and score.agreement < HEAVY_FIELD_PASS_MARK
    )

    ceiling = base_ceiling * coverage * (1.0 - failed_heavy_weight / base_ceiling)
    ceiling = max(ceiling, MIN_CEILING_FRACTION * base_ceiling)
    return MatchResult(total=total, max_possible=ceiling, scores=scores, coverage=coverage)


def plausible_pair(
    missing: ParsedCase, remains: ParsedCase, birth_year_window: int = 15
) -> bool:
    """Cheap pre-filter for batch runs.

    Blocking on sex and a generous birth year window is what keeps a full
    comparison runnable: 26607 missing cases against 15521 unidentified cases is
    413 million pairs, and almost all of them are impossible on sex alone. This
    is deliberately wider than the scoring tolerance, so it only drops pairs
    that could never score, never pairs that score badly.
    """
    missing_sex = _normalise(missing.breakdown.demographics.sex)
    remains_sex = _normalise(remains.breakdown.demographics.sex)
    if missing_sex and remains_sex and missing_sex != remains_sex:
        return False

    mine_low, mine_high, _ = _birth_year_bounds(missing.breakdown)
    their_low, their_high, _ = _birth_year_bounds(remains.breakdown)
    if mine_low is None and mine_high is None:
        return True  # no birth year, cannot rule it out
    if their_low is None and their_high is None:
        return True
    gap = _gap_between(mine_low, mine_high, their_low, their_high)
    if gap is None:
        return True  # an open range cannot be ruled out
    return gap <= birth_year_window


def rank_case_sets(
    missing_cases: List[ParsedCase],
    unidentified_cases: List[ParsedCase],
    min_percent: float = 60.0,
    birth_year_window: int = 15,
) -> List[Dict[str, Any]]:
    """Score every plausible pair of two case sets, best first.

    Blocking on sex and a birth year window is what makes this runnable at all.
    There are 26607 missing cases and 15521 unidentified cases, which is 413
    million pairs, and nearly all of them are impossible on sex alone. The block
    is deliberately wider than the scoring tolerance, so it only drops pairs that
    could never score rather than pairs that would score badly.

    Returns a ranked list of ``{"missing", "unidentified", "result"}`` entries
    above ``min_percent``, so a shortlist is what comes back rather than every
    pair that was ever judged.
    """
    ranked: List[Dict[str, Any]] = []
    for missing in missing_cases:
        for remains in unidentified_cases:
            if not plausible_pair(missing, remains, birth_year_window=birth_year_window):
                continue
            result = score_pair(missing, remains)
            if result.percent >= min_percent:
                ranked.append(
                    {
                        "missing": _case_label(missing),
                        "unidentified": _case_label(remains),
                        "result": result,
                    }
                )
    # Sort on the percentage, but pull pairs judged on thin evidence down the
    # list. A body with no height, weight, eye color or clothing recorded can
    # only be scored on birth years, and on a small ceiling that can read high
    # while telling you almost nothing. Coverage multiplies the score so a pair
    # resting on three fields cannot outrank one judged on eight.
    ranked.sort(
        key=lambda entry: entry["result"].total * entry["result"].coverage, reverse=True
    )
    return ranked


def _case_label(case: ParsedCase) -> Dict[str, Any]:
    """Enough to identify a case in the output without dumping the whole thing."""
    breakdown = case.breakdown
    return {
        "Case Number": breakdown.identifiers.case_number or "",
        "Name": breakdown.demographics.name,
        "Case Link": breakdown.identifiers.case_link or "",
        "Sex": breakdown.demographics.sex,
        "Birth Years": case.breakdown.age.time_frames.birth_years.range_value.range_text
        if case.breakdown.age.time_frames
        else "N/A",
    }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Score a Missing Persons case against an Unidentified Persons case.")
    parser.add_argument("--missing-id", type=int, help="NamUs Missing Persons case id")
    parser.add_argument("--unidentified-id", type=int, help="NamUs Unidentified Persons case id")
    parser.add_argument("--batch", action="store_true", help="Score every plausible pair across two case sets")
    parser.add_argument("--take", type=int, default=50, help="Cases to pull per set in batch mode (default 50)")
    parser.add_argument("--state", default=None, help="Two letter state code for the batch fetch")
    parser.add_argument("--min-percent", type=float, default=60.0, help="Shortlist threshold (default 60)")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of the text summary")
    return parser.parse_args(argv)


def _score_one_pair(missing_id: int, unidentified_id: int, as_json: bool) -> int:
    import MissingPerson as missing_person_module
    import UnidentifiedPerson as unidentified_person_module
    from CaseParser import CaseParser

    parser = CaseParser()
    missing_raw = missing_person_module.fetch_case_detail(missing_id)
    remains_raw = unidentified_person_module.fetch_case_detail(unidentified_id)
    missing_raw["Case Set"] = "Missing Persons"
    remains_raw["Case Set"] = "Unidentified Persons"
    result = score_pair(
        parser.parse_case_object(missing_raw, "Missing Persons"),
        parser.parse_case_object(remains_raw, "Unidentified Persons"),
    )
    if as_json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(result.explain())
        for score in result.scores:
            marker = "  " if score.compared else "?? "
            print(f"{marker}{score.name}: {score.points:+.1f}  {score.detail}")
    return 0


def _fetch_and_parse(case_set_module: Any, take: int, extra_filters: Dict[str, Any], case_set: str) -> List[ParsedCase]:
    """Search a case set, fetch the raw detail records, and parse each one.

    A failed detail fetch is skipped rather than aborting the run: NamUs returns
    errors on individual ids often enough that one bad record should not lose
    the whole batch.
    """
    import requests

    from CaseParser import CaseParser

    parser = CaseParser()
    session = requests.Session()
    try:
        search_params = case_set_module.build_search_params(take=take, **extra_filters)
        payload = case_set_module.server_payload(search_params)
        response = session.post(
            f"{case_set_module.NAMUS_BASE_URL}/Search", json=payload,
            headers=case_set_module.DEFAULT_HEADERS, timeout=60,
        )
        response.raise_for_status()
        ids = [row["namus2Number"] for row in response.json().get("results", []) if "namus2Number" in row]

        parsed: List[ParsedCase] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for raw in pool.map(lambda case_id: case_set_module.fetch_case_detail(case_id, session=session), ids):
                try:
                    raw["Case Set"] = case_set
                    parsed.append(parser.parse_case_object(raw, case_set))
                except Exception as error:  # one malformed record should not lose the batch
                    print(f"skipped a {case_set} case: {error!r}", file=sys.stderr)
        return parsed
    finally:
        session.close()


def _score_batch(args: argparse.Namespace, as_json: bool) -> int:
    """Pull two case sets and rank the plausible pairs between them."""
    import MissingPerson as missing_person_module
    import UnidentifiedPerson as unidentified_person_module
    from CaseParser import CaseParser

    parser = CaseParser()
    shared_filters = {"state": args.state} if args.state else {}

    # Deliberately not fetch_cases: it normalizes each record down to seven keys
    # and discards the raw payload the parser needs. Search for ids, then fetch
    # the detail records directly.
    missing_cases = _fetch_and_parse(
        missing_person_module, args.take, shared_filters, "Missing Persons"
    )
    remains_cases = _fetch_and_parse(
        unidentified_person_module, args.take, shared_filters, "Unidentified Persons"
    )
    print(
        f"parsed {len(missing_cases)} missing and {len(remains_cases)} unidentified cases",
        file=sys.stderr,
    )
    ranked = rank_case_sets(missing_cases, remains_cases, min_percent=args.min_percent)

    if as_json:
        print(json.dumps([
            {**entry["missing"], **entry["unidentified"], "result": entry["result"].to_dict()}
            for entry in ranked
        ], indent=2))
        return 0

    if not ranked:
        print(f"no pair scored above {args.min_percent}%")
        return 0
    for entry in ranked:
        missing, remains, result = entry["missing"], entry["unidentified"], entry["result"]
        # Lead with the ranking score, not the percentage. The list is sorted on
        # total times coverage, and showing only the percentage made a pair with
        # thin evidence look like it was out of order.
        print(
            f"rank {result.total * result.coverage:6.1f}  "
            f"({result.percent:3.0f}% of {result.coverage * 100:3.0f}% judged)  "
            f"{missing.get('Name') or missing.get('Case Number')} "
            f"<-> {remains.get('Name') or remains.get('Case Number')}"
        )
        print(f"        {result.explain()}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.batch:
        return _score_batch(args, args.json)
    if not args.missing_id or not args.unidentified_id:
        print("give both --missing-id and --unidentified-id, or use --batch", file=sys.stderr)
        return 2
    return _score_one_pair(args.missing_id, args.unidentified_id, args.json)


if __name__ == "__main__":
    raise SystemExit(main())