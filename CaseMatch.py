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
# Only a field this heavy, when unjudged, is worth a human look. Birth year and
# eye color carry real information when they are missing; permanent marks and
# injuries are absent on nearly every record, and listing those put every pair
# on the review list for the same unhelpful reason. Injuries weigh 14, above this
# bar, so they are excluded by name rather than by weight.
REVIEW_WORTHY_FIELD_WEIGHT = 12
# Fields that are simply absent on most NamUs records, so their absence is
# unremarkable and must not surface as a review reason.
_RARELY_RECORDED_FIELDS = frozenset({"Permanent Marks", "Injuries"})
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

# Injuries are tracked apart from generic marks. A healed skull fracture is far
# more identifying than a mole, and the Ronald Norman match turned on a skull
# injury rather than on the mere presence of a mark.
INJURY_KEYWORDS = (
    "fracture",
    "fractured",
    "skull injury",
    "cranial",
    "healed break",
    "broken nose",
    "depressed fracture",
    "orbital",
    "malunited",
    "old injury",
    "head injury",
)

# Words that make a marker specific rather than generic. "Tattoo" alone is worth
# little, because plenty of people have one. "Unicorn tattoo" is worth a lot, and
# the Paula Davis identification came from exactly that: a unique unicorn and rose
# tattoo, matched by her sister reading NamUs records.
_MARKER_STOP_WORDS = frozenset(
    {
        "on", "the", "a", "an", "of", "and", "or", "with", "in", "at", "to", "for",
        "left", "right", "upper", "lower", "body", "arm", "leg", "back", "chest",
        "shoulder", "forearm", "wrist", "ankle", "neck", "hand", "foot", "abdomen",
        "approximately", "about", "inch", "inches", "cm", "small", "large", "faded",
        "visible", "seen", "located", "area", "region", "side", "part",
    }
)

# Specificity score for a marker description. Generic markers earn little, and a
# description naming a distinct subject earns the most.
MARKER_SPECIFICITY_GENERIC = 0.3  # "tattoo" with nothing else
MARKER_SPECIFICITY_WITH_SUBJECT = 1.0  # "unicorn tattoo on left shoulder"

# Weight for injuries, above generic marks and below birth year.
WEIGHT_INJURY = 14

# Clothing is compared on the described item, not just the category. Blue jeans
# matching blue jeans is worth something; "Clothing" matching "Clothing" is not.
WEIGHT_CLOTHING_ITEM = 6

# A missing person's last contact date is often recorded late. Volunteers
# deliberately search last contact dates "up to a few months after the Doe was
# found, just in case the MP's last contact date is inaccurate", so a small
# overshoot is normal and must not be read as a contradiction.
DATE_ORDERING_TOLERANCE_DAYS = 90
# Past this, a body found before the person was last seen is a real problem
# rather than a recording artifact, and carries the large penalty.
DATE_ORDERING_IMPOSSIBLE_DAYS = 14

# Distance is a weak signal, not a filter. Paula Davis was matched from Missouri
# to Ohio, so geography must never block or veto a pair.
WEIGHT_DISTANCE = 4
# Miles at which the distance signal is fully spent.
DISTANCE_TOLERANCE_MILES = 500.0
# A measurement this far outside human range is a transcription error, not a
# mismatch. Volunteers flag records reading 63 inches as 6 foot 3.
PLAUSIBLE_HEIGHT_INCHES = (48, 84)
PLAUSIBLE_WEIGHT_POUNDS = (60, 600)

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
    # True when a value looked like bad data rather than a real disagreement,
    # such as a height transcription error. Goes to the review list.
    suspect: bool = False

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
            "Suspect": self.suspect,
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
        suspect = [s.name for s in self.scores if s.suspect]
        if suspect:
            lines.append("Suspect data, likely a transcription error: " + ", ".join(suspect))
        return " ".join(lines)

    def needs_review(self) -> List[str]:
        """Why a human should look at this pair despite the score.

        The Davis and Fernandez identifications both came from people reading
        records rather than from a threshold, so the pairs a filter would drop
        are exactly the ones worth surfacing.
        """
        reasons: List[str] = []
        for score in self.scores:
            if score.suspect:
                reasons.append(f"suspect {score.name}: {score.detail}")
            # Only a heavy field being unjudged is worth a human look. Permanent
            # marks and injuries are absent on nearly every record, so listing
            # them put every pair on the review list for the same unhelpful
            # reason and drowned out the pairs that mattered.
            elif (
                not score.compared
                and score.weight >= REVIEW_WORTHY_FIELD_WEIGHT
                and score.name not in _RARELY_RECORDED_FIELDS
            ):
                reasons.append(f"unjudged {score.name}: {score.detail}")
        return reasons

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


def _measurement_is_plausible(value: Optional[float], bounds: Tuple[int, int]) -> bool:
    """False when a measurement is outside human range.

    Volunteers flag transcription errors in these records, like a 63 inch height
    being read as 6 foot 3. Such a value is bad data rather than a real
    disagreement, and should go to review instead of scoring as a mismatch.
    """
    if value is None:
        return True
    low, high = bounds
    return low <= value <= high


def _certainty_scale(certainty: Any) -> float:
    """How much to trust a measurement, from the record's own certainty field.

    NamUs carries ``heightCertainty`` and ``weightCertainty`` with values like
    "Measured". A measured height beats a family's estimate, and until now the
    parser had these fields and the scorer never read them.
    """
    text = _normalise(certainty)
    if not text:
        return 0.7  # unknown certainty, neither trusted nor distrusted
    if "measur" in text:
        return 1.0
    if "estimat" in text or "approx" in text or "guess" in text:
        return 0.5
    return 0.7


def _score_height(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    mine = _midpoint(
        missing.physical_description.height_min_inches, missing.physical_description.height_max_inches
    )
    theirs = _midpoint(
        remains.physical_description.height_min_inches, remains.physical_description.height_max_inches
    )
    if mine is None or theirs is None:
        return FieldScore("Height", WEIGHT_HEIGHT, 0.0, "one side has no measurement", compared=False)

    if not (_measurement_is_plausible(mine, PLAUSIBLE_HEIGHT_INCHES)
            and _measurement_is_plausible(theirs, PLAUSIBLE_HEIGHT_INCHES)):
        return FieldScore(
            "Height", WEIGHT_HEIGHT, 0.0,
            f"{mine:.0f} vs {theirs:.0f} inches, outside the plausible human range, likely a transcription error",
            compared=False, suspect=True,
        )

    distance = abs(mine - theirs)
    tolerance = _scaled_tolerance(mine, HEIGHT_TOLERANCE_FRACTION, floor=1.0)
    # A measured height on either side earns more trust than an estimate, since
    # the record itself says how it was obtained.
    certainty = (
        _certainty_scale(missing.physical_description.height_certainty)
        + _certainty_scale(remains.physical_description.height_certainty)
    ) / 2
    return FieldScore(
        "Height",
        WEIGHT_HEIGHT,
        _steep_then_flat(distance, tolerance) * certainty,
        f"{mine:.0f} vs {theirs:.0f} inches, {distance:.1f} apart, tolerance {tolerance:.1f}, "
        f"certainty {certainty:.1f}",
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

    if not (_measurement_is_plausible(mine, PLAUSIBLE_WEIGHT_POUNDS)
            and _measurement_is_plausible(theirs, PLAUSIBLE_WEIGHT_POUNDS)):
        return FieldScore(
            "Weight", WEIGHT_WEIGHT, 0.0,
            f"{mine:.0f} vs {theirs:.0f} pounds, outside the plausible human range, likely a transcription error",
            compared=False, suspect=True,
        )

    distance = abs(mine - theirs)
    tolerance = _scaled_tolerance(mine, WEIGHT_TOLERANCE_FRACTION, floor=10.0)
    certainty = (
        _certainty_scale(missing.physical_description.weight_certainty)
        + _certainty_scale(remains.physical_description.weight_certainty)
    ) / 2
    return FieldScore(
        "Weight",
        WEIGHT_WEIGHT,
        _steep_then_flat(distance, tolerance) * certainty,
        f"{mine:.0f} vs {theirs:.0f} pounds, {distance:.1f} apart, tolerance {tolerance:.1f}, "
        f"certainty {certainty:.1f}",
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


@dataclass
class Marker:
    """One permanent mark, as specific as the record's prose allows."""

    kind: str
    # Subject words beyond the kind, like {"unicorn", "rose"} for a unicorn
    # tattoo. Empty for a bare "tattoo" with nothing described.
    subjects: frozenset
    location: str

    @property
    def specificity(self) -> float:
        """How identifying this marker is on its own.

        A bare kind is weak: plenty of people have a tattoo. Naming a subject
        makes it close to unique, which is what the Paula Davis identification
        turned on.
        """
        return MARKER_SPECIFICITY_WITH_SUBJECT if self.subjects else MARKER_SPECIFICITY_GENERIC

    @property
    def has_detail(self) -> bool:
        """Whether the record says anything that distinguishes this marker.

        A bare kind with no subject and no location cannot confirm a match:
        "fracture" alone would let a skull injury agree with a wrist injury.
        """
        return bool(self.subjects) or bool(self.location)

    def matches(self, other: "Marker") -> bool:
        """The kind must match, and the smaller subject set must be contained.

        Records describe the same mark differently, so exact equality is wrong:
        a bare "rose" tattoo and a "rose and unicorn" tattoo are plausibly the
        same mark, since the Paula Davis record named both. Requiring the smaller
        set to be fully contained keeps that working while still refusing a rose
        against a skull.

        Both sides need some detail, though. A bare "fracture" would otherwise
        agree with a "healed skull fracture" and with a wrist fracture alike.
        """
        if self.kind != other.kind:
            return False
        if not (self.has_detail and other.has_detail):
            return False
        # Locations have to be compatible when both are known. A skull injury and
        # a wrist fracture share the kind "fracture" and are plainly different
        # injuries, so the kind alone cannot confirm anything.
        if self.location and other.location and self.location != other.location:
            return False
        if not self.subjects or not other.subjects:
            # The kinds and locations matched, so a subject on only one side does
            # not contradict the other.
            return True
        smaller, larger = (
            (self.subjects, other.subjects)
            if len(self.subjects) <= len(other.subjects)
            else (other.subjects, self.subjects)
        )
        return smaller <= larger

    def describe(self) -> str:
        subject_text = f" ({', '.join(sorted(self.subjects))})" if self.subjects else ""
        where = f" on {self.location}" if self.location else ""
        return f"{self.kind}{subject_text}{where}"


def _extract_markers(breakdown: CaseBreakdown, keywords: Tuple[str, ...]) -> List[Marker]:
    """Pull markers out of the free text physical features.

    NamUs has no structured field for these, so this is pattern matching over
    prose. The subject words are whatever remains once the marker kind and the
    filler are stripped out.
    """
    markers: List[Marker] = []
    for item in breakdown.physical_features.items:
        # Deliberately not including item.type here. It holds the NamUs feature
        # category, a classification label like "Tattoo" or "Injury", rather than
        # anything the record says about the mark. Counting it as a described
        # subject made every marker of one category look detailed, so a bare
        # "Fracture" and a "Healed skull fracture" both looked specific.
        haystack = " ".join(
            part for part in (item.location, item.value, item.description) if part
        ).lower()
        for keyword in keywords:
            if keyword not in haystack:
                continue
            # Strip the marker kind and body location words, keep what is left
            # as the subject. Digits are kept, since "missing two fingers" and
            # "scar 3 inches" carry meaning.
            remaining = haystack.replace(keyword, " ")
            words = [
                word.strip(".,;:()")
                for word in remaining.split()
            ]
            subjects = frozenset(
                word for word in words
                if word
                and word not in _MARKER_STOP_WORDS
                and len(word) > 1
                and not word.isdigit()
            )
            markers.append(
                Marker(kind=keyword, subjects=subjects, location=_normalise(item.location))
            )
    return markers


def _marker_keywords(breakdown: CaseBreakdown) -> set:
    """Marker kinds found on a case, for the tests and the review list."""
    return {marker.kind for marker in _extract_markers(breakdown, MARKER_KEYWORDS)}


def _injury_markers(breakdown: CaseBreakdown) -> List[Marker]:
    return _extract_markers(breakdown, INJURY_KEYWORDS)


def _score_markers(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """A shared permanent mark is strong corroboration; a missing list is not.

    Agencies often record no physical features at all, so one side being empty
    is unknown rather than disagreement. A shared kind is not enough on its own:
    the described subject has to line up too, and the score rises with how
    specific the description is.
    """
    mine = _extract_markers(missing, MARKER_KEYWORDS)
    theirs = _extract_markers(remains, MARKER_KEYWORDS)
    if not mine or not theirs:
        return FieldScore(
            "Permanent Marks", WEIGHT_MARKER, 0.0,
            "no markers recorded on at least one side, treated as unknown", compared=False,
        )
    # Neither side describes the mark in any detail, so there is nothing to
    # compare. Unknown, not a disagreement.
    if not (any(m.has_detail for m in mine) and any(m.has_detail for m in theirs)):
        return FieldScore(
            "Permanent Marks", WEIGHT_MARKER, 0.0,
            "no marker described in detail on at least one side, treated as unknown",
            compared=False,
        )

    shared = [
        (ours, theirs_)
        for ours in mine
        for theirs_ in theirs
        if ours.matches(theirs_)
    ]
    if not shared:
        mine_text = ", ".join(sorted({marker.describe() for marker in mine}))
        theirs_text = ", ".join(sorted({marker.describe() for marker in theirs}))
        return FieldScore(
            "Permanent Marks", WEIGHT_MARKER, 0.0, f"no shared marker: {mine_text} vs {theirs_text}"
        )

    best = max(shared, key=lambda pair: (pair[0].specificity + pair[1].specificity) / 2)
    specificity = (best[0].specificity + best[1].specificity) / 2
    return FieldScore(
        "Permanent Marks",
        WEIGHT_MARKER,
        specificity,
        f"shared {best[0].describe()} (specificity {specificity:.1f})",
    )


def _score_injuries(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """A shared injury is more identifying than a shared mark.

    The Ronald Norman match came through a skull injury alongside clothing and
    dental traits. Injuries are tracked as their own class because a healed
    fracture narrows the field far more than a mole does.
    """
    mine = _injury_markers(missing)
    theirs = _injury_markers(remains)
    if not mine or not theirs:
        return FieldScore(
            "Injuries", WEIGHT_INJURY, 0.0,
            "no injury recorded on at least one side, treated as unknown", compared=False,
        )
    # Neither side says anything distinguishing, so there is nothing to compare.
    # That is unknown, not a disagreement.
    if not (any(m.has_detail for m in mine) and any(m.has_detail for m in theirs)):
        return FieldScore(
            "Injuries", WEIGHT_INJURY, 0.0,
            "no injury described in detail on at least one side, treated as unknown",
            compared=False,
        )
    shared = [
        (ours, theirs_) for ours in mine for theirs_ in theirs if ours.matches(theirs_)
    ]
    if not shared:
        return FieldScore(
            "Injuries", WEIGHT_INJURY, 0.0,
            f"no shared injury: {sorted({m.describe() for m in mine})} vs {sorted({m.describe() for m in theirs})}",
        )
    best = max(shared, key=lambda pair: (pair[0].specificity + pair[1].specificity) / 2)
    specificity = (best[0].specificity + best[1].specificity) / 2
    return FieldScore(
        "Injuries", WEIGHT_INJURY, specificity, f"shared {best[0].describe()}"
    )


def _clothing_categories(breakdown: CaseBreakdown) -> set:
    return {_normalise(item.category) for item in breakdown.clothing_and_accessories.items if _is_known(item.category)}


# Colour words worth comparing, since a grey striped shirt is not a white one.
_CLOTHING_COLOURS = (
    "white", "black", "grey", "gray", "blue", "navy", "red", "brown", "tan", "beige",
    "green", "yellow", "orange", "purple", "pink", "gold", "silver", "khaki", "striped",
)

_CLOTHING_ITEM_WORDS = (
    "jeans", "shirt", "shoe", "shoes", "boots", "jacket", "coat", "hat", "cap",
    "belt", "socks", "sneakers", "loafers", "dress", "pants", "trousers", "sweater",
    "hoodie", "gloves", "scarf", "underwear", "briefs", "boxers",
)


def _clothing_colours(item: Any) -> set:
    """Colour words found on a clothing item, from its own field or the text."""
    haystack = " ".join(
        part for part in (item.color, item.description, item.type) if part
    ).lower()
    return {colour for colour in _CLOTHING_COLOURS if colour in haystack}


def _clothing_item_words(item: Any) -> set:
    """What kind of garment it is, from the structured type or the description."""
    haystack = " ".join(
        part for part in (item.type, item.description) if part
    ).lower()
    return {word for word in _CLOTHING_ITEM_WORDS if word in haystack}


def _score_clothing(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """Compare the described item, not just the category.

    "Clothing" matching "Clothing" is worthless, since every case has clothing.
    Blue jeans matching blue jeans is worth something, and a grey striped shirt
    is not a white short sleeve. Colour and garment words carry that detail, so
    they are compared alongside the category. The score stays well below the
    immutable fields, because clothing descriptions are free prose written by
    different people about the same outfit.
    """
    mine_items = missing.clothing_and_accessories.items
    theirs_items = remains.clothing_and_accessories.items
    if not mine_items or not theirs_items:
        return FieldScore("Clothing", WEIGHT_CLOTHING, 0.0, "one side has no clothing recorded", compared=False)

    agreements: List[float] = []
    details: List[str] = []
    for mine_item in mine_items:
        mine_words = _clothing_item_words(mine_item) | _clothing_colours(mine_item)
        if not mine_words:
            continue
        best_item_agreement = 0.0
        best_their_item = None
        for theirs_item in theirs_items:
            theirs_words = _clothing_item_words(theirs_item) | _clothing_colours(theirs_item)
            if not theirs_words:
                continue
            shared = mine_words & theirs_words
            agreement = len(shared) / max(len(mine_words), len(theirs_words))
            if agreement > best_item_agreement:
                best_item_agreement = agreement
                best_their_item = theirs_item
        if best_item_agreement > 0:
            agreements.append(best_item_agreement)
            shared_words = sorted(
                (_clothing_item_words(mine_item) | _clothing_colours(mine_item))
                & (_clothing_item_words(best_their_item) | _clothing_colours(best_their_item))
            )
            details.append("/".join(shared_words[:4]))

    if not agreements:
        return FieldScore(
            "Clothing", WEIGHT_CLOTHING, 0.0,
            "no shared garment or colour detail between the two descriptions",
        )
    # Best matching item first, the rest weighted lightly, so one distinctive
    # item is not diluted by everything else that happens to differ.
    agreements.sort(reverse=True)
    score = (agreements[0] + 0.5 * sum(agreements[1:])) / (1.0 + 0.5 * max(0, len(agreements) - 1))
    return FieldScore(
        "Clothing", WEIGHT_CLOTHING, score,
        f"shared item detail: {'; '.join(details[:3])}",
    )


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
        # A missing person's last contact date is routinely recorded late, so a
        # small overshoot is likelier a recording artifact than a contradiction.
        # Volunteers deliberately search last contact dates up to a few months
        # after a Doe was found for exactly this reason.
        #
        # The tolerance only softens the penalty, it never removes it. A body
        # cannot be in the water before someone goes missing however sloppy the
        # record is, and a blanket exemption let the MP21441 pair, whose body
        # was found two days before last contact, climb to 55%. A two day gap
        # still costs most of the penalty; a 60 day gap costs much less.
        softened = max(0.0, 1.0 - days / float(DATE_ORDERING_TOLERANCE_DAYS))
        return FieldScore(
            "Date Ordering",
            -WEIGHT_DATE_IMPOSSIBLE,
            softened,
            f"remains found {days} day(s) BEFORE the person was last seen "
            f"({found.isoformat()} vs {last_seen.isoformat()}), "
            f"penalty softened to {softened:.2f} by the {DATE_ORDERING_TOLERANCE_DAYS} day "
            f"tolerance for a late recorded last contact date",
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


def _distance_miles(missing: CaseBreakdown, remains: CaseBreakdown) -> Optional[float]:
    """Great circle miles between the last seen point and where the body was found.

    Missing Persons carry ``sighting.publicGeolocation`` and Unidentified Persons
    carry ``circumstances.publicGeolocation``. Coverage is uneven, so a missing
    value means no signal rather than no agreement.
    """
    import math

    mine = missing.circumstances.geolocation
    theirs = remains.circumstances.geolocation
    if mine is None or theirs is None:
        return None
    if mine.latitude is None or mine.longitude is None or theirs.latitude is None or theirs.longitude is None:
        return None

    earth_radius_miles = 3958.8
    lat_delta = math.radians(theirs.latitude - mine.latitude)
    lon_delta = math.radians(theirs.longitude - mine.longitude)
    haversine = (
        math.sin(lat_delta / 2) ** 2
        + math.cos(math.radians(mine.latitude)) * math.cos(math.radians(theirs.latitude))
        * math.sin(lon_delta / 2) ** 2
    )
    return 2 * earth_radius_miles * math.asin(math.sqrt(haversine))


def _score_distance(missing: CaseBreakdown, remains: CaseBreakdown) -> FieldScore:
    """A weak signal, deliberately.

    Paula Davis was matched from Missouri to Ohio after 22 years, so geography
    must never block or veto a pair. It only nudges a close pair slightly ahead
    of an equally good distant one.
    """
    miles = _distance_miles(missing, remains)
    if miles is None:
        return FieldScore(
            "Distance", WEIGHT_DISTANCE, 0.0,
            "no coordinates on at least one side, no signal", compared=False,
        )
    agreement = max(0.0, 1.0 - miles / DISTANCE_TOLERANCE_MILES)
    return FieldScore(
        "Distance", WEIGHT_DISTANCE, agreement, f"{miles:.0f} miles apart"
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
        _score_injuries(missing.breakdown, remains.breakdown),
        _score_height(missing.breakdown, remains.breakdown),
        _score_weight(missing.breakdown, remains.breakdown),
        _score_age_at_death(missing.breakdown, remains.breakdown),
        _score_hair_color(missing.breakdown, remains.breakdown),
        _score_clothing(missing.breakdown, remains.breakdown),
        _score_distance(missing.breakdown, remains.breakdown),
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
    review: List[Dict[str, Any]] = []
    for missing in missing_cases:
        for remains in unidentified_cases:
            if not plausible_pair(missing, remains, birth_year_window=birth_year_window):
                continue
            result = score_pair(missing, remains)
            entry = {
                "missing": _case_label(missing),
                "unidentified": _case_label(remains),
                "result": result,
            }
            # Sort on score times coverage. A body with no height, weight, eye
            # color or clothing recorded can only be scored on birth years, and
            # on a small ceiling that can read high while telling you almost
            # nothing. Coverage multiplies the score so a pair resting on three
            # fields cannot outrank one judged on eight.
            entry["rank_score"] = result.total * result.coverage
            if result.percent >= min_percent:
                ranked.append(entry)
            # Below the threshold but with a reason a human could resolve:
            # suspect data, or a heavy field that could not be judged. The
            # Davis and Fernandez identifications both came from people reading
            # records, so these are the pairs worth surfacing rather than
            # dropping.
            if result.needs_review():
                review.append(entry)
    ranked.sort(key=lambda entry: entry["rank_score"], reverse=True)
    review.sort(key=lambda entry: entry["rank_score"], reverse=True)
    # Entries already on the ranked list do not need to appear twice.
    ranked_ids = {id(entry["result"]) for entry in ranked}
    review = [entry for entry in review if id(entry["result"]) not in ranked_ids]
    return ranked, review


# How many identifying fields a case actually carries, before scoring anything.
_MATCHABLE_FIELDS = (
    "birth years", "sex", "ethnicity", "eye color", "height", "weight",
    "hair color", "permanent marks", "injuries", "coordinates",
)


def matchability(case: ParsedCase) -> Dict[str, Any]:
    """How much usable identifying data a case carries.

    Volunteers describe the hardest cases as skeletal remains with no skull and
    no photo, where the pool of possible missing people is enormous, or as Does
    with no reconstruction at all. A low score on such a case is expected, not a
    dead end, and saying so up front stops that being read as a failure.
    """
    breakdown = case.breakdown
    available: List[str] = []
    if breakdown.age.time_frames and breakdown.age.time_frames.birth_years.is_resolved:
        available.append("birth years")
    for label, value in (
        ("sex", breakdown.demographics.sex),
        ("ethnicity", ",".join(e.name for e in breakdown.demographics.ethnicities)),
        ("eye color", breakdown.physical_description.eye_color),
        ("height", str(breakdown.physical_description.height_min_inches or "")),
        ("weight", str(breakdown.physical_description.weight_min_pounds or "")),
        ("hair color", breakdown.physical_description.hair_color),
    ):
        if value and _normalise(value) not in _UNKNOWN_VALUES:
            available.append(label)
    if breakdown.physical_features.items:
        available.append("permanent marks" if _marker_keywords(breakdown) else "injuries")
    if breakdown.circumstances.geolocation is not None:
        available.append("coordinates")

    count = len(available)
    if count >= 8:
        verdict = "well documented, a match is findable"
    elif count >= 5:
        verdict = "partially documented, expect partial coverage"
    else:
        verdict = (
            "little to match on, likely skeletal or unreconstructed remains. "
            "A low score here is expected and is not a dead end"
        )
    return {"Available": available, "Count": count, "Verdict": verdict}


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
    ranked, review = rank_case_sets(missing_cases, remains_cases, min_percent=args.min_percent)

    if as_json:
        print(json.dumps({
            "ranked": [
                {**entry["missing"], **entry["unidentified"], "result": entry["result"].to_dict()}
                for entry in ranked
            ],
            "review": [
                {
                    **entry["missing"],
                    **entry["unidentified"],
                    "reasons": entry["result"].needs_review(),
                    "result": entry["result"].to_dict(),
                }
                for entry in review
            ],
        }, indent=2))
        return 0

    if not ranked and not review:
        print(f"no pair scored above {args.min_percent}%, and nothing needed review")
        return 0

    for title, entries in (("Ranked", ranked), ("Worth a human look", review)):
        if not entries:
            continue
        print(f"\n{title}:")
        for entry in entries:
            missing, remains, result = entry["missing"], entry["unidentified"], entry["result"]
            # Lead with the ranking score, not the percentage. The list is sorted
            # on total times coverage, and showing only the percentage made a
            # pair with thin evidence look like it was out of order.
            print(
                f"  rank {entry['rank_score']:6.1f}  "
                f"({result.percent:3.0f}% of {result.coverage * 100:3.0f}% judged)  "
                f"{missing.get('Name') or missing.get('Case Number')} "
                f"<-> {remains.get('Name') or remains.get('Case Number')}"
            )
            print(f"      {result.explain()}")
            for reason in result.needs_review():
                print(f"      review: {reason}")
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