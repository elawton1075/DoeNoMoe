"""Match scoring between a Missing Persons case and an Unidentified Persons case.

The pairs here are built from the real MP21441 / UP735 case, the one that
looked like a match on county, agency, ethnicity, sex and height and was not,
because the missing person was 16 years off the body's estimated birth year and
the body was found two days before he was last seen.
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from CaseMatch import (
    HEAVY_FIELD_WEIGHT,
    WEIGHT_SEX,
    WEIGHT_ETHNICITY,
    plausible_pair,
    score_pair,
)
from CaseParser import CaseParser

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"

# A Missing Persons case shaped like MP21441: 33 in 1989, last seen in Cypress TX.
_MISSING_RAW = {
    "Case Set": "Missing Persons",
    "id": 21441,
    "subjectIdentification": {
        "firstName": "Johnny",
        "lastName": "Trevino",
        "computedMissingMinAge": 33,
        "computedMissingMaxAge": 33,
        "sex": {"name": "Male"},
        "ethnicities": [
            {"id": 1, "name": "White / Caucasian"},
            {"id": 2, "name": "Hispanic / Latino"},
        ],
    },
    "physicalDescription": {
        "heightFrom": 70,
        "weightFrom": 175,
        "eyeColor": {"name": "Brown"},
        "hairColor": {"name": "Brown"},
    },
    "circumstances": {
        "dateOfLastContact": "1989-03-12",
        "city": "Cypress",
        "county": "Harris",
        "state": "TX",
    },
    "clothingAndAccessoriesArticles": [
        {"article": {"category": "Clothing"}, "description": "WHITE SHORT SLEEVE, BLUE JEANS"},
    ],
}

# An Unidentified Persons case shaped like UP735: found in Greens Bayou 1989-03-10,
# estimated age 50 to 60, born 1929 to 1939.
_UNIDENTIFIED_RAW = {
    "Case Set": "Unidentified Persons",
    "id": 735,
    "caseIdentification": {"caseNumber": "ML89-1627"},
    "subjectDescription": {
        "estimatedAgeFrom": 50,
        "estimatedAgeTo": 60,
        "estimatedYearOfBirthFrom": 1929,
        "estimatedYearOfBirthTo": 1939,
        "estimatedYearOfDeathFrom": 1989,
        "estimatedYearOfDeathTo": 1989,
        "sex": {"name": "Male"},
        "ethnicities": [
            {"id": 1, "name": "White / Caucasian"},
            {"id": 2, "name": "Hispanic / Latino"},
        ],
    },
    "physicalDescription": {"heightFrom": 70, "weightFrom": 182, "hairColor": {"name": "Brown"}},
    "circumstances": {
        "dateFound": "1989-03-10",
        "county": "Harris",
        "state": "TX",
        "status": "Unidentified Deceased",
    },
    "detailsOfRecovery": {
        "conditionOfRemains": {"id": 3, "name": "Not recognizable - Decomposing/putrefaction"},
    },
    "clothingAndAccessoriesArticles": [
        {"article": {"category": "Clothing"}, "description": "short sleeve grey shirt, blue jeans"},
    ],
}


def _parse(raw: dict, case_set: str):
    """Parse a raw case, stamping the Case Set the parser reads it from."""
    payload = copy.deepcopy(raw)
    payload["Case Set"] = case_set
    return CaseParser().parse_case_object(payload, case_set)


def _missing(**overrides) -> object:
    raw = copy.deepcopy(_MISSING_RAW)
    for key, value in overrides.items():
        target = raw[key] if isinstance(value, dict) and isinstance(raw.get(key), dict) else raw
        target.update(value) if isinstance(target, dict) else None
    return _parse(raw, "Missing Persons")


def _remains(**overrides) -> object:
    raw = copy.deepcopy(_UNIDENTIFIED_RAW)
    raw["subjectDescription"].update(overrides.get("description", {}))
    raw["circumstances"].update(overrides.get("circumstances", {}))
    raw["physicalDescription"].update(overrides.get("physical", {}))
    return _parse(raw, "Unidentified Persons")


class TheCaseThatLookedLikeAMatchTests(unittest.TestCase):
    """MP21441 against UP735 must not score as a match."""

    def setUp(self):
        self.result = score_pair(_missing(), _remains())

    def test_the_real_pair_scores_at_or_below_zero(self):
        """Same county, same agency, same ethnicity, same sex, same height. Still no."""
        self.assertLessEqual(self.result.total, 0.0)
        self.assertLess(self.result.percent, 25.0)

    def test_the_birth_year_gap_is_reported_as_the_reason(self):
        birth_year = next(s for s in self.result.scores if s.name == "Birth Years")
        self.assertEqual(birth_year.points, 0.0)
        self.assertIn("16 year gap", birth_year.detail)

    def test_the_impossible_date_ordering_is_flagged(self):
        """The body was found 1989-03-10, he was last seen 1989-03-12."""
        ordering = next(s for s in self.result.scores if s.name == "Date Ordering")
        self.assertLess(ordering.points, 0)
        self.assertIn("BEFORE", ordering.detail)

    def test_agreement_on_sex_and_ethnicity_cannot_rescue_it(self):
        """Those two agree on almost every pair, so they must not carry a match."""
        agreement = sum(s.points for s in self.result.scores if s.points > 0)
        self.assertLess(agreement, WEIGHT_SEX + WEIGHT_ETHNICITY * 4)


class DateOrderingTests(unittest.TestCase):
    def test_a_body_found_before_the_person_was_last_seen_is_a_large_penalty(self):
        result = score_pair(_missing(), _remains())
        ordering = next(s for s in result.scores if s.name == "Date Ordering")
        self.assertLessEqual(ordering.points, -50)

    def test_a_body_found_soon_after_is_consistent(self):
        remains = _remains(circumstances={"dateFound": "1989-03-20"})
        result = score_pair(_missing(), remains)
        ordering = next(s for s in result.scores if s.name == "Date Ordering")
        self.assertGreater(ordering.points, 0)

    def test_a_body_found_years_later_is_not_rewarded(self):
        """A gap that large says nothing either way, so it earns nothing."""
        remains = _remains(circumstances={"dateFound": "2001-01-01"})
        result = score_pair(_missing(), remains)
        ordering = next(s for s in result.scores if s.name == "Date Ordering")
        self.assertEqual(ordering.points, 0.0)

    def test_a_missing_last_seen_date_compares_nothing(self):
        """No date is unknown, not a mismatch."""
        missing = _parse(
            {k: v for k, v in _MISSING_RAW.items() if k != "circumstances"}
            | {"circumstances": {"state": "TX"}},
            "Missing Persons",
        )
        result = score_pair(missing, _remains())
        ordering = next(s for s in result.scores if s.name == "Date Ordering")
        self.assertFalse(ordering.compared)
        self.assertEqual(ordering.points, 0.0)


class BirthYearTests(unittest.TestCase):
    def test_overlapping_birth_years_score_full_weight(self):
        remains = _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956})
        result = score_pair(_missing(), remains)
        birth_year = next(s for s in result.scores if s.name == "Birth Years")
        self.assertEqual(birth_year.points, 30.0)

    def test_a_one_year_gap_still_scores_well(self):
        """Records are slightly off; a near miss should not be punished hard."""
        remains = _remains(description={"estimatedYearOfBirthFrom": 1957, "estimatedYearOfBirthTo": 1957})
        result = score_pair(_missing(), remains)
        birth_year = next(s for s in result.scores if s.name == "Birth Years")
        self.assertGreater(birth_year.agreement, 0.5)

    def test_a_sixteen_year_gap_scores_nothing(self):
        result = score_pair(_missing(), _remains())
        birth_year = next(s for s in result.scores if s.name == "Birth Years")
        self.assertEqual(birth_year.agreement, 0.0)

    def test_a_failed_birth_year_lowers_the_ceiling(self):
        """Otherwise weak agreement in the other fields carries the pair."""
        bad = score_pair(_missing(), _remains())
        good = score_pair(
            _missing(),
            _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956}),
        )
        self.assertLess(bad.max_possible, good.max_possible)

    def test_a_missing_person_with_no_birth_year_compares_nothing(self):
        missing = _parse(
            {k: v for k, v in _MISSING_RAW.items() if k != "subjectIdentification"}
            | {"subjectIdentification": {"firstName": "Nobody", "sex": {"name": "Male"}}},
            "Missing Persons",
        )
        result = score_pair(missing, _remains())
        birth_year = next(s for s in result.scores if s.name == "Birth Years")
        self.assertFalse(birth_year.compared)


class ToleranceTests(unittest.TestCase):
    def test_a_close_height_still_scores_high(self):
        """Scaled by the record's own certainty, so an exact match is not 1.0."""
        result = score_pair(_missing(), _remains())
        height = next(s for s in result.scores if s.name == "Height")
        self.assertGreater(height.agreement, 0.6)

    def test_an_inch_off_loses_almost_nothing(self):
        """One inch is inside measurement noise."""
        remains = _remains(physical={"heightFrom": 71})
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertGreater(height.agreement, 0.6)

    def test_two_inches_off_still_scores_most_of_it(self):
        """Two inches is around the tolerance, so it keeps most of the weight."""
        remains = _remains(physical={"heightFrom": 72})
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertGreater(height.agreement, 0.4)

    def test_three_inches_off_loses_most_of_it(self):
        """Past the tolerance the decay is steep, and three inches is past it."""
        remains = _remains(physical={"heightFrom": 73})
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertLess(height.agreement, 0.5)

    def test_a_large_height_difference_scores_nothing(self):
        remains = _remains(physical={"heightFrom": 90})
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertEqual(height.agreement, 0.0)

    def test_weight_tolerance_is_wider_than_height_tolerance(self):
        """Weight varies more than height, especially for a recovered body."""
        close = score_pair(_missing(), _remains(physical={"weightFrom": 210}))
        weight = next(s for s in close.scores if s.name == "Weight")
        self.assertGreater(weight.agreement, 0.0)

    def test_a_missing_measurement_compares_nothing(self):
        remains = _remains()
        remains.breakdown.physical_description.height_min_inches = None
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertFalse(height.compared)


class ImmutableVersusMutableTests(unittest.TestCase):
    def test_sex_and_ethnicity_are_capped_below_the_confirming_fields(self):
        """They rule people out, they do not confirm a match."""
        self.assertLess(WEIGHT_SEX, 30)
        self.assertLess(WEIGHT_ETHNICITY, 30)

    def test_immutable_fields_outweigh_all_mutable_fields_combined(self):
        from CaseMatch import (
            WEIGHT_AGE_AT_DEATH,
            WEIGHT_BIRTH_YEAR,
            WEIGHT_CLOTHING,
            WEIGHT_EYE_COLOR,
            WEIGHT_HAIR_COLOR,
            WEIGHT_HEIGHT,
            WEIGHT_MARKER,
            WEIGHT_WEIGHT,
        )

        immutable = WEIGHT_BIRTH_YEAR + WEIGHT_EYE_COLOR + WEIGHT_MARKER
        mutable = (
            WEIGHT_HEIGHT + WEIGHT_WEIGHT + WEIGHT_HAIR_COLOR
            + WEIGHT_AGE_AT_DEATH + WEIGHT_CLOTHING
        )
        self.assertGreater(immutable, mutable)

    def test_hair_color_is_weighted_below_height_and_weight(self):
        """Hair grays, so it is weak evidence either way."""
        from CaseMatch import WEIGHT_HAIR_COLOR, WEIGHT_HEIGHT, WEIGHT_WEIGHT

        self.assertLess(WEIGHT_HAIR_COLOR, WEIGHT_HEIGHT)
        self.assertLess(WEIGHT_HAIR_COLOR, WEIGHT_WEIGHT)


class PermanentMarkerTests(unittest.TestCase):
    def test_a_shared_marker_is_strong_corroboration(self):
        missing = _parse(
            _MISSING_RAW
            | {"physicalFeatureDescriptions": [
                {"physicalFeature": {"name": "Tattoo"}, "description": "Rose tattoo on left arm"}
            ]},
            "Missing Persons",
        )
        remains = _parse(
            _UNIDENTIFIED_RAW
            | {"physicalFeatureDescriptions": [
                {"physicalFeature": {"name": "Tattoo"}, "description": "Rose tattoo"}
            ]},
            "Unidentified Persons",
        )
        result = score_pair(missing, remains)
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertTrue(marker.compared)
        self.assertGreater(marker.points, 0)

    def test_no_recorded_markers_is_unknown_not_a_mismatch(self):
        """Agencies often record no physical features at all."""
        result = score_pair(_missing(), _remains())
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertFalse(marker.compared)
        self.assertEqual(marker.points, 0.0)

    def test_different_markers_do_not_score(self):
        missing = _parse(
            _MISSING_RAW
            | {"physicalFeatureDescriptions": [
                {"physicalFeature": {"name": "Tattoo"}, "description": "Rose tattoo"}
            ]},
            "Missing Persons",
        )
        remains = _parse(
            _UNIDENTIFIED_RAW
            | {"physicalFeatureDescriptions": [
                {"physicalFeature": {"name": "Scar"}, "description": "Surgical scar"}
            ]},
            "Unidentified Persons",
        )
        result = score_pair(missing, remains)
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertTrue(marker.compared)
        self.assertEqual(marker.points, 0.0)


class CoverageTests(unittest.TestCase):
    def test_a_pair_judged_on_thin_evidence_reports_low_coverage(self):
        """Read the coverage alongside the percentage, not the percentage alone."""
        result = score_pair(_missing(), _remains())
        self.assertLess(result.coverage, 1.0)
        self.assertGreater(result.coverage, 0.0)

    def test_coverage_appears_in_the_explanation(self):
        result = score_pair(_missing(), _remains())
        self.assertIn("judged on", result.explain())

    def test_the_explanation_names_the_strongest_agreement_and_the_worst_conflict(self):
        remains = _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956})
        text = score_pair(_missing(), remains).explain()
        self.assertIn("Strongest agreement:", text)
        self.assertIn("Biggest conflict:", text)


class PlausiblePairTests(unittest.TestCase):
    def test_the_real_pair_is_not_plausible(self):
        """The 16 year birth gap is enough to rule it out before scoring."""
        self.assertFalse(plausible_pair(_missing(), _remains()))

    def test_a_matching_pair_is_plausible(self):
        remains = _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956})
        self.assertTrue(plausible_pair(_missing(), remains))

    def test_a_sex_mismatch_is_not_plausible(self):
        remains = _remains(description={"sex": {"name": "Female"}})
        self.assertFalse(plausible_pair(_missing(), remains))

    def test_a_missing_birth_year_does_not_rule_a_pair_out(self):
        missing = _parse(
            {k: v for k, v in _MISSING_RAW.items() if k != "subjectIdentification"}
            | {"subjectIdentification": {"firstName": "Nobody", "sex": {"name": "Male"}}},
            "Missing Persons",
        )
        self.assertTrue(plausible_pair(missing, _remains()))

    def test_the_blocking_window_is_wider_than_the_scoring_tolerance(self):
        """Blocking only drops pairs that could never score."""
        remains = _remains(description={"estimatedYearOfBirthFrom": 1945, "estimatedYearOfBirthTo": 1945})
        # 9 year gap: scored poorly, but still judged rather than blocked.
        self.assertTrue(plausible_pair(_missing(), remains))


class CaseSetGuardTests(unittest.TestCase):
    def test_two_missing_person_cases_cannot_be_scored_against_each_other(self):
        first = _missing()
        result = score_pair(first, first)
        self.assertEqual(result.total, 0.0)
        self.assertIn("expected a Missing Persons case first", result.note)

    def test_reversed_argument_order_is_rejected(self):
        result = score_pair(_remains(), _missing())
        self.assertEqual(result.total, 0.0)
        self.assertTrue(result.note)


class SerializationTests(unittest.TestCase):
    def test_the_result_serializes_with_every_field_contribution(self):
        output = score_pair(_missing(), _remains()).to_dict()
        self.assertIn("Total", output)
        self.assertIn("Percent", output)
        self.assertIn("Coverage", output)
        self.assertIn("Explanation", output)
        self.assertEqual(len(output["Fields"]), 13)
        for entry in output["Fields"]:
            self.assertEqual(
            set(entry),
            {"Field", "Weight", "Agreement", "Points", "Compared", "Suspect", "Detail"},
        )


class BatchRankingTests(unittest.TestCase):
    """rank_case_sets shortlists, and must not let thin evidence float to the top."""

    def test_a_pair_below_the_threshold_is_left_out(self):
        from CaseMatch import rank_case_sets

        ranked, _ = rank_case_sets([_missing()], [_remains()], min_percent=90.0)
        self.assertEqual(ranked, [])

    def test_a_plausible_pair_makes_the_shortlist(self):
        from CaseMatch import rank_case_sets

        # Birth years aligned and the body found after he was last seen, so the
        # date penalty is not what keeps it off the list.
        remains = _remains(
            description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956},
            circumstances={"dateFound": "1989-03-20"},
        )
        ranked, _ = rank_case_sets([_missing()], [remains], min_percent=50.0)
        self.assertEqual(len(ranked), 1)

    def test_an_implausible_pair_is_never_scored(self):
        """The block runs before scoring, which is what keeps a full run runnable."""
        from CaseMatch import rank_case_sets

        ranked, _ = rank_case_sets([_missing()], [_remains()], min_percent=0.0)
        self.assertEqual(ranked, [])

    def test_a_pair_judged_on_thin_evidence_ranks_below_a_better_judged_one(self):
        """A body with almost nothing recorded can read high on a small ceiling."""
        from CaseMatch import rank_case_sets

        thin = _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956})
        thin.breakdown.physical_description.height_min_inches = None
        thin.breakdown.physical_description.weight_min_pounds = None
        thin.breakdown.physical_description.hair_color = ""

        full = _remains(description={"estimatedYearOfBirthFrom": 1956, "estimatedYearOfBirthTo": 1957})

        ranked, _ = rank_case_sets([_missing()], [thin, full], min_percent=0.0)
        self.assertGreater(ranked[0]["result"].coverage, ranked[-1]["result"].coverage)

    def test_each_entry_carries_both_case_labels_and_a_result(self):
        from CaseMatch import rank_case_sets

        remains = _remains(description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956})
        entry = rank_case_sets([_missing()], [remains], min_percent=0.0)[0][0]
        self.assertIn("missing", entry)
        self.assertIn("unidentified", entry)
        self.assertIn("result", entry)
        self.assertIn("Case Link", entry["missing"])


class MarkerSpecificityTests(unittest.TestCase):
    """The Paula Davis identification came from a unique unicorn and rose tattoo.

    A bare "has a tattoo" is not the same evidence as naming the mark, so the
    score has to rise with how specific the description is.
    """

    @staticmethod
    def _case_with(description: str, case_set: str, base: dict) -> object:
        raw = copy.deepcopy(base)
        raw["physicalFeatureDescriptions"] = [
            {"physicalFeature": {"name": "Tattoo"}, "location": "Left Arm", "description": description}
        ]
        return _parse(raw, case_set)

    def test_a_named_subject_scores_above_a_bare_marker(self):
        named = score_pair(
            self._case_with("Rose tattoo", "Missing Persons", _MISSING_RAW),
            self._case_with("Rose tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        bare = score_pair(
            self._case_with("Tattoo", "Missing Persons", _MISSING_RAW),
            self._case_with("Tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        named_marker = next(s for s in named.scores if s.name == "Permanent Marks")
        bare_marker = next(s for s in bare.scores if s.name == "Permanent Marks")
        self.assertGreater(named_marker.points, bare_marker.points)

    def test_a_bare_marker_still_earns_something(self):
        result = score_pair(
            self._case_with("Tattoo", "Missing Persons", _MISSING_RAW),
            self._case_with("Tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertGreater(marker.points, 0.0)

    def test_a_rose_does_not_match_a_skull(self):
        result = score_pair(
            self._case_with("Rose tattoo", "Missing Persons", _MISSING_RAW),
            self._case_with("Skull tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertTrue(marker.compared)
        self.assertEqual(marker.points, 0.0)

    def test_a_thinner_description_matches_a_richer_one(self):
        """Records describe the same mark differently, so equality is wrong."""
        result = score_pair(
            self._case_with("Rose tattoo", "Missing Persons", _MISSING_RAW),
            self._case_with("Unicorn and rose tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertGreater(marker.points, 0.0)

    def test_body_location_words_are_not_treated_as_subjects(self):
        """Otherwise "tattoo on left arm" would never match another arm."""
        first = self._case_with("Tattoo", "Missing Persons", _MISSING_RAW)
        second = self._case_with("Tattoo", "Unidentified Persons", _UNIDENTIFIED_RAW)
        result = score_pair(first, second)
        marker = next(s for s in result.scores if s.name == "Permanent Marks")
        self.assertGreater(marker.points, 0.0)


class InjuryTests(unittest.TestCase):
    """The Ronald Norman match came through a skull injury."""

    @staticmethod
    def _case_with(description: str, case_set: str, base: dict, location: str = "Skull") -> object:
        raw = copy.deepcopy(base)
        raw["physicalFeatureDescriptions"] = [
            {"physicalFeature": {"name": "Injury"}, "location": location, "description": description}
        ]
        return _parse(raw, case_set)

    def test_a_shared_skull_injury_scores(self):
        result = score_pair(
            self._case_with("Healed skull fracture", "Missing Persons", _MISSING_RAW),
            self._case_with("Skull fracture", "Unidentified Persons", _UNIDENTIFIED_RAW),
        )
        injury = next(s for s in result.scores if s.name == "Injuries")
        self.assertTrue(injury.compared)
        self.assertGreater(injury.points, 0.0)

    def test_an_injury_is_weighted_above_a_generic_mark(self):
        from CaseMatch import WEIGHT_INJURY, WEIGHT_MARKER

        self.assertGreater(WEIGHT_INJURY, WEIGHT_MARKER)

    def test_no_injury_on_either_side_is_unknown_not_a_mismatch(self):
        result = score_pair(_missing(), _remains())
        injury = next(s for s in result.scores if s.name == "Injuries")
        self.assertFalse(injury.compared)
        self.assertEqual(injury.points, 0.0)

    def test_a_skull_injury_does_not_match_a_wrist_injury(self):
        """A bare kind would let any fracture agree with any other."""
        result = score_pair(
            self._case_with("Healed skull fracture", "Missing Persons", _MISSING_RAW, location="Skull"),
            self._case_with("Fracture", "Unidentified Persons", _UNIDENTIFIED_RAW, location="Wrist"),
        )
        injury = next(s for s in result.scores if s.name == "Injuries")
        self.assertEqual(injury.points, 0.0)

    def test_a_bare_kind_with_no_detail_at_all_cannot_confirm_a_match(self):
        """Neither side says anything distinguishing, so there is nothing to compare."""
        result = score_pair(
            self._case_with("Fracture", "Missing Persons", _MISSING_RAW, location=""),
            self._case_with("Fracture", "Unidentified Persons", _UNIDENTIFIED_RAW, location=""),
        )
        injury = next(s for s in result.scores if s.name == "Injuries")
        self.assertFalse(injury.compared)


class ClothingDetailTests(unittest.TestCase):
    """Clothing on the described item, not just "Clothing" against "Clothing"."""

    def test_matching_jeans_scores_higher_than_an_unrelated_outfit(self):
        matching = _remains()
        matching.breakdown.clothing_and_accessories.items[0].description = "blue jeans"
        different = _remains()
        different.breakdown.clothing_and_accessories.items[0].description = "leather jacket"

        same = score_pair(_missing(), matching)
        other = score_pair(_missing(), different)
        same_clothing = next(s for s in same.scores if s.name == "Clothing")
        other_clothing = next(s for s in other.scores if s.name == "Clothing")
        self.assertGreater(same_clothing.points, other_clothing.points)

    def test_a_colour_mismatch_is_not_ignored(self):
        """A grey striped shirt is not a white short sleeve."""
        grey = _remains()
        grey.breakdown.clothing_and_accessories.items[0].description = "grey striped shirt"
        result = score_pair(_missing(), grey)
        clothing = next(s for s in result.scores if s.name == "Clothing")
        # The missing side says white, so colour should not all match.
        self.assertLess(clothing.agreement, 1.0)

    def test_clothing_stays_below_the_immutable_fields(self):
        from CaseMatch import WEIGHT_BIRTH_YEAR, WEIGHT_CLOTHING

        self.assertLess(WEIGHT_CLOTHING, WEIGHT_BIRTH_YEAR)


class MeasurementCertaintyTests(unittest.TestCase):
    """NamUs carries heightCertainty and weightCertainty. The parser had them."""

    def test_a_measured_height_outscores_an_estimated_one(self):
        """The parser reads heightCertainty from subjectDescription."""
        measured = _remains(description={"heightCertainty": "Measured"})
        estimated = _remains(description={"heightCertainty": "Estimated"})
        measured_score = next(
            s for s in score_pair(_missing(), measured).scores if s.name == "Height"
        )
        estimated_score = next(
            s for s in score_pair(_missing(), estimated).scores if s.name == "Height"
        )
        self.assertGreater(measured_score.agreement, estimated_score.agreement)

    def test_an_unknown_certainty_sits_between_measured_and_estimated(self):
        from CaseMatch import _certainty_scale

        self.assertGreater(_certainty_scale("Measured"), _certainty_scale(""))
        self.assertGreater(_certainty_scale(""), _certainty_scale("Estimated"))


class SuspectMeasurementTests(unittest.TestCase):
    """Volunteers flag transcription errors, like 63 inches read as 6 foot 3."""

    def test_an_impossible_height_is_flagged_not_scored_as_a_mismatch(self):
        remains = _remains(physical={"heightFrom": 120})
        result = score_pair(_missing(), remains)
        height = next(s for s in result.scores if s.name == "Height")
        self.assertTrue(height.suspect)
        self.assertFalse(height.compared)
        self.assertIn("transcription error", height.detail)

    def test_a_suspect_field_appears_on_the_review_list(self):
        remains = _remains(physical={"heightFrom": 120})
        result = score_pair(_missing(), remains)
        self.assertTrue(result.needs_review())
        self.assertTrue(any("Height" in reason for reason in result.needs_review()))

    def test_a_normal_height_is_not_flagged(self):
        result = score_pair(_missing(), _remains())
        height = next(s for s in result.scores if s.name == "Height")
        self.assertFalse(height.suspect)

    def test_an_impossible_weight_is_flagged(self):
        remains = _remains(physical={"weightFrom": 5000})
        result = score_pair(_missing(), remains)
        weight = next(s for s in result.scores if s.name == "Weight")
        self.assertTrue(weight.suspect)


class DateToleranceTests(unittest.TestCase):
    """A missing person's last contact date is often recorded late."""

    def test_a_small_overshoot_softens_the_penalty_rather_than_removing_it(self):
        """A body still cannot predate the person, however sloppy the record."""
        two_days = score_pair(_missing(), _remains())
        ordering = next(s for s in two_days.scores if s.name == "Date Ordering")
        self.assertLess(ordering.points, -40)

    def test_a_larger_overshoot_costs_less(self):
        from CaseMatch import DATE_ORDERING_TOLERANCE_DAYS, WEIGHT_DATE_IMPOSSIBLE

        sixty_days = score_pair(_missing(), _remains(circumstances={"dateFound": "1989-01-11"}))
        two_days = score_pair(_missing(), _remains())
        sixty_penalty = next(s for s in sixty_days.scores if s.name == "Date Ordering").points
        two_penalty = next(s for s in two_days.scores if s.name == "Date Ordering").points
        self.assertGreater(sixty_penalty, two_penalty)

    def test_the_tolerance_never_fully_erases_the_penalty(self):
        from CaseMatch import DATE_ORDERING_TOLERANCE_DAYS, WEIGHT_DATE_IMPOSSIBLE

        just_inside = score_pair(
            _missing(),
            _remains(circumstances={"dateFound": "1988-12-15"}),  # 87 days early
        )
        ordering = next(s for s in just_inside.scores if s.name == "Date Ordering")
        self.assertLess(ordering.points, 0)

    def test_the_trevino_pair_still_scores_at_or_below_zero(self):
        """The softened penalty must not rescue the pair it was written against."""
        result = score_pair(_missing(), _remains())
        self.assertLessEqual(result.total, 0.0)


class DistanceTests(unittest.TestCase):
    """A weak signal, because Davis was matched from Missouri to Ohio."""

    @staticmethod
    def _with_coords(case: object, lat: float, lon: float) -> object:
        """Attach coordinates, since neither fixture payload carries them."""
        from CaseModels import CaseGeolocation

        case.breakdown.circumstances.geolocation = CaseGeolocation(
            latitude=lat, longitude=lon, formatted_address=""
        )
        return case

    def test_a_nearby_pair_scores_some_distance(self):
        nearby = self._with_coords(_remains(), 29.90, -95.20)
        result = score_pair(self._with_coords(_missing(), 30.01, -95.67), nearby)
        distance = next(s for s in result.scores if s.name == "Distance")
        self.assertTrue(distance.compared)
        self.assertGreater(distance.points, 0.0)

    def test_a_very_far_pair_scores_no_distance(self):
        far = self._with_coords(_remains(), 40.0, -74.0)  # New York
        near = self._with_coords(_missing(), 30.01, -95.67)
        result = score_pair(near, far)
        distance = next(s for s in result.scores if s.name == "Distance")
        self.assertEqual(distance.points, 0.0)

    def test_missing_coordinates_contribute_nothing(self):
        without = _remains()
        without.breakdown.circumstances.geolocation = None
        result = score_pair(self._with_coords(_missing(), 30.01, -95.67), without)
        distance = next(s for s in result.scores if s.name == "Distance")
        self.assertFalse(distance.compared)

    def test_distance_is_weighted_low_enough_never_to_decide_a_match(self):
        from CaseMatch import WEIGHT_BIRTH_YEAR, WEIGHT_DISTANCE

        self.assertLess(WEIGHT_DISTANCE, WEIGHT_BIRTH_YEAR)


class MatchabilityTests(unittest.TestCase):
    """A skeletal Doe with no photo has little to match on, and a low score is expected."""

    def test_a_thin_case_is_called_out_as_hard_to_match(self):
        thin = _remains()
        thin.breakdown.physical_description.height_min_inches = None
        thin.breakdown.physical_description.weight_min_pounds = None
        thin.breakdown.physical_description.hair_color = ""
        thin.breakdown.physical_description.eye_color = ""
        thin.breakdown.demographics.ethnicities = []

        from CaseMatch import matchability

        report = matchability(thin)
        self.assertLess(report["Count"], 5)
        self.assertIn("low score here is expected", report["Verdict"])

    def test_a_richer_case_scores_more_available_fields_than_a_thin_one(self):
        from CaseMatch import matchability

        rich = matchability(_missing())
        thin_case = _remains()
        thin_case.breakdown.physical_description.height_min_inches = None
        thin_case.breakdown.physical_description.weight_min_pounds = None
        thin_case.breakdown.physical_description.hair_color = ""
        thin_case.breakdown.physical_description.eye_color = ""
        thin_case.breakdown.demographics.ethnicities = []
        self.assertGreater(rich["Count"], matchability(thin_case)["Count"])

    def test_the_report_lists_which_fields_are_available(self):
        from CaseMatch import matchability

        report = matchability(_missing())
        self.assertIn("birth years", report["Available"])


class ReviewListTests(unittest.TestCase):
    """Davis and Fernandez were found by people reading records, not filters."""

    def test_rank_case_sets_returns_a_separate_review_list(self):
        from CaseMatch import rank_case_sets

        ranked, review = rank_case_sets([_missing()], [_remains()], min_percent=99.0)
        self.assertIsInstance(ranked, list)
        self.assertIsInstance(review, list)

    def test_a_pair_with_suspect_data_reaches_the_review_list_when_it_is_not_blocked(self):
        from CaseMatch import rank_case_sets

        # The birth year block runs before scoring, so a pair blocked on years is
        # never reviewed. This one lines the years up so the suspect height is
        # what surfaces.
        suspect = _remains(
            description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956,
                         "heightFrom": 120},
        )
        suspect.breakdown.physical_description.height_min_inches = 120
        _, review = rank_case_sets([_missing()], [suspect], min_percent=99.0)
        self.assertTrue(any(entry["result"].needs_review() for entry in review))

    def test_a_rarely_recorded_field_is_not_a_review_reason(self):
        """Permanent marks and injuries are absent on most records.

        Listing them put every pair on the review list for the same unhelpful
        reason and drowned out the pairs that mattered.
        """
        result = score_pair(_missing(), _remains())
        reasons = result.needs_review()
        self.assertFalse(any("Permanent Marks" in reason for reason in reasons))
        self.assertFalse(any("Injuries" in reason for reason in reasons))

    def test_an_unjudged_birth_year_is_a_review_reason(self):
        """Birth year carries real information when it is missing."""
        no_birth = _parse(
            {k: v for k, v in _MISSING_RAW.items() if k != "subjectIdentification"}
            | {"subjectIdentification": {"firstName": "Nobody"}},
            "Missing Persons",
        )
        result = score_pair(no_birth, _remains())
        self.assertTrue(any("Birth Years" in reason for reason in result.needs_review()))

    def test_a_pair_blocked_on_birth_years_is_never_reviewed(self):
        """The block is authoritative, and it is what keeps a full run runnable."""
        from CaseMatch import rank_case_sets

        suspect = _remains(description={"heightFrom": 120})
        suspect.breakdown.physical_description.height_min_inches = 120
        _, review = rank_case_sets([_missing()], [suspect], min_percent=0.0)
        self.assertEqual(review, [])

    def test_a_pair_already_ranked_is_not_listed_for_review_twice(self):
        from CaseMatch import rank_case_sets

        good = _remains(
            description={"estimatedYearOfBirthFrom": 1955, "estimatedYearOfBirthTo": 1956},
            circumstances={"dateFound": "1989-03-20"},
        )
        ranked, review = rank_case_sets([_missing()], [good], min_percent=0.0)
        ranked_ids = {id(entry["result"]) for entry in ranked}
        self.assertTrue(all(id(entry["result"]) not in ranked_ids for entry in review))


if __name__ == "__main__":
    unittest.main()