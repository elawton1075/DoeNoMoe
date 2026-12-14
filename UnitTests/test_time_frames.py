"""Time frame rules: birth years, death years, condition buckets, PMI.

One rule per test, named after the behavior it pins, so a failure names what
broke rather than which table row it was.
"""

from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import CaseTimeFrames as time_frames
from CaseModels import ValueRange
from CaseTimeFrames import (
    CaseTimeFrames,
    Confidence,
    RemainsCondition,
    TimeFrame,
)


class ConfidenceLadderTests(unittest.TestCase):
    def test_a_namus_date_is_exact(self):
        """A birth year straight out of a NamUs field is not a guess."""
        frame = time_frames.resolve_missing_person_birth(
            {"computedDateOfBirth": "1986-03-04"}, None
        )
        self.assertIs(frame.confidence, Confidence.EXACT)

    def test_a_projected_year_is_derived_not_exact(self):
        """Birth years computed from an age must not look like a birth record."""
        frame = time_frames.resolve_missing_person_birth(
            {"computedMissingMinAge": 22, "computedMissingMaxAge": 30}, "2001-06-15"
        )
        self.assertIs(frame.confidence, Confidence.DERIVED)

    def test_nothing_usable_is_unknown_not_an_invented_year(self):
        """With no birth date and no age, the frame stays empty."""
        frame = time_frames.resolve_missing_person_birth({}, None)
        self.assertIs(frame.confidence, Confidence.UNKNOWN)
        self.assertFalse(frame.range_value.is_known)

    def test_an_empty_range_is_never_reported_as_resolved(self):
        """is_resolved must agree with is_known, not just with confidence."""
        frame = TimeFrame(ValueRange(), Confidence.EXACT, "bogus")
        self.assertFalse(frame.is_resolved)


class BirthYearResolutionTests(unittest.TestCase):
    def test_an_exact_birth_date_wins_over_a_bare_year_of_birth(self):
        frame = time_frames.resolve_missing_person_birth(
            {"computedDateOfBirth": "1986-03-04", "yearOfBirth": "1985"}, None
        )
        self.assertEqual(frame.range_value.min_value, 1986)
        self.assertEqual(frame.range_value.max_value, 1986)

    def test_a_bare_year_of_birth_is_used_when_there_is_no_birth_date(self):
        frame = time_frames.resolve_missing_person_birth({"yearOfBirth": "1986"}, None)
        self.assertEqual(frame.range_value.min_value, 1986)

    def test_the_zero_sentinel_is_not_a_birth_year(self):
        """NamUs sends 0 for unknown, and 0 is not a year."""
        frame = time_frames.resolve_missing_person_birth({"yearOfBirth": 0}, None)
        self.assertIs(frame.confidence, Confidence.UNKNOWN)

    def test_an_age_when_missing_projects_back_from_the_last_seen_date(self):
        """Age 22-30 in June 2001 means born 1970-1979."""
        frame = time_frames.resolve_missing_person_birth(
            {"computedMissingMinAge": 22, "computedMissingMaxAge": 30}, "2001-06-15"
        )
        self.assertEqual(frame.range_value.min_value, 1970)
        self.assertEqual(frame.range_value.max_value, 1979)

    def test_a_one_sided_age_leaves_the_other_year_open(self):
        """Only a min age known: 22 in 2001 means born 1978 or earlier, not exactly."""
        frame = time_frames.resolve_missing_person_birth(
            {"computedMissingMinAge": 22}, "2001-06-15"
        )
        self.assertEqual(frame.range_value.max_value, 1979)
        self.assertIsNone(frame.range_value.min_value)

    def test_an_age_without_a_reference_date_projects_nothing(self):
        """An age measured against no date cannot become a birth year."""
        frame = time_frames.resolve_missing_person_birth(
            {"computedMissingMinAge": 22, "computedMissingMaxAge": 30}, None
        )
        self.assertFalse(frame.range_value.is_known)

    def test_reversed_age_bounds_are_ordered_before_projecting(self):
        """Live case 5296 sent estimatedAgeFrom 53 with To 44.

        Projecting the bounds as sent produces an inverted birth year range,
        which then fails to overlap years it plainly contains.
        """
        frame = time_frames.project_birth_years(ValueRange(53, 44), "1983-12-18")
        self.assertLessEqual(frame.range_value.min_value, frame.range_value.max_value)
        # Age 44 to 53 in late 1983: born 1929 (age 53 turning 54) to 1939.
        self.assertTrue(frame.range_value.overlaps(ValueRange(1929, 1939)))
        # And it must not overlap a decade it does not reach.
        self.assertFalse(frame.range_value.overlaps(ValueRange(1950, 1960)))

    def test_reversed_namus_year_bounds_are_ordered(self):
        """The same reversal happens on estimatedYearOfBirthFrom/To."""
        self.assertEqual(
            time_frames.year_range(1939, 1930).to_dict(), {"Min": 1930, "Max": 1939}
        )

    def test_a_lone_year_bound_stays_open_rather_than_becoming_a_point(self):
        """Filling the other side with the known year would invent a wall."""
        frame = time_frames.year_range(1970, 0)
        self.assertEqual(frame.min_value, 1970)
        self.assertIsNone(frame.max_value)

    def test_an_unidentified_case_prefers_the_namus_birth_year_estimate(self):
        """An investigator entered year beats our projection."""
        frame = time_frames.resolve_unidentified_birth(
            {"estimatedYearOfBirthFrom": 1970, "estimatedYearOfBirthTo": 1975,
             "estimatedAgeFrom": 30, "estimatedAgeTo": 45},
            "2001-06-15",
        )
        self.assertEqual(frame.range_value.min_value, 1970)
        self.assertIs(frame.confidence, Confidence.EXACT)

    def test_an_unidentified_case_falls_back_to_projecting_from_the_age(self):
        """Age 30-45 in 2001: oldest born 1955 (45 turning 46), youngest 1971."""
        frame = time_frames.resolve_unidentified_birth(
            {"estimatedAgeFrom": 30, "estimatedAgeTo": 45}, "2001-06-15"
        )
        self.assertEqual(frame.range_value.min_value, 1955)
        self.assertEqual(frame.range_value.max_value, 1971)
        self.assertIs(frame.confidence, Confidence.DERIVED)

    def test_a_zero_birth_year_estimate_is_dropped_not_used(self):
        """NamUs sends 0 for an unknown bound; it must not become 1900 or 0."""
        frame = time_frames.resolve_unidentified_birth(
            {"estimatedYearOfBirthFrom": 0, "estimatedYearOfBirthTo": 0}, "2001-06-15"
        )
        self.assertIs(frame.confidence, Confidence.UNKNOWN)


class PostmortemIntervalTests(unittest.TestCase):
    def test_months_convert_directly(self):
        self.assertEqual(time_frames.postmortem_interval_in_months(6, {"name": "Months"}), 6.0)

    def test_years_convert_to_twelve_months_each(self):
        self.assertEqual(time_frames.postmortem_interval_in_months(10, "Years"), 120.0)

    def test_a_unit_sent_as_an_object_and_as_a_string_both_work(self):
        """NamUs sends units as {name: ...} on some fields and a bare string on others."""
        self.assertEqual(
            time_frames.postmortem_interval_in_months(6, {"name": "Months"}),
            time_frames.postmortem_interval_in_months(6, "Months"),
        )

    def test_minutes_are_understood(self):
        """Live data had 4 cases with a Minutes unit; the old parser dropped them."""
        self.assertLess(time_frames.postmortem_interval_in_months(4, "Minutes"), 0.01)

    def test_an_unrecognised_unit_yields_no_interval(self):
        """A unit we cannot read must not be silently treated as zero."""
        self.assertIsNone(time_frames.postmortem_interval_in_months(6, "Furlongs"))
        self.assertIsNone(time_frames.postmortem_interval_in_months(6, None))

    def test_a_negative_interval_is_not_an_interval(self):
        self.assertIsNone(time_frames.postmortem_interval_in_months(-3, "Days"))

    def test_a_missing_amount_is_not_an_interval(self):
        self.assertIsNone(time_frames.postmortem_interval_in_months(None, "Days"))


class DeathYearFromPostmortemIntervalTests(unittest.TestCase):
    def test_the_death_year_is_the_date_found_minus_the_interval(self):
        frame = time_frames.death_years_from_postmortem_interval(
            {"estimatedPostmortemInterval": 6, "estimatedPostmortemIntervalUnit": {"name": "Months"}},
            "1979-05-21",
        )
        self.assertEqual(frame.range_value.max_value, 1978)

    def test_the_lower_bound_stays_open_because_a_pmi_is_an_estimate(self):
        """Ruling out an earlier death from an estimate would create false unmatches."""
        frame = time_frames.death_years_from_postmortem_interval(
            {"estimatedPostmortemInterval": 6, "estimatedPostmortemIntervalUnit": "Months"},
            "1979-05-21",
        )
        self.assertIsNone(frame.range_value.min_value)

    def test_without_a_pmi_the_year_found_is_the_upper_bound(self):
        """NamUs's own habit is to set the death year to the found year."""
        frame = time_frames.death_years_from_postmortem_interval({}, "1979-05-21")
        self.assertEqual(frame.range_value.max_value, 1979)

    def test_an_interval_shorter_than_a_month_does_not_move_the_year(self):
        frame = time_frames.death_years_from_postmortem_interval(
            {"estimatedPostmortemInterval": 3, "estimatedPostmortemIntervalUnit": "Days"},
            "1979-05-21",
        )
        self.assertEqual(frame.range_value.max_value, 1979)

    def test_without_a_date_found_nothing_can_be_derived(self):
        frame = time_frames.death_years_from_postmortem_interval(
            {"estimatedPostmortemInterval": 6, "estimatedPostmortemIntervalUnit": "Months"}, None
        )
        self.assertFalse(frame.range_value.is_known)


class RemainsConditionBucketTests(unittest.TestCase):
    def test_every_condition_id_seen_live_maps_to_a_bucket(self):
        """The nine ids from 1000 live cases must all resolve."""
        expected = {
            1: RemainsCondition.RECENT,
            2: RemainsCondition.NON_TEMPORAL,
            3: RemainsCondition.DECOMPOSING,
            4: RemainsCondition.NON_TEMPORAL,
            5: RemainsCondition.CHARRED,
            6: RemainsCondition.MUMMIFIED,
            7: RemainsCondition.SKELETAL_COMPLETE,
            8: RemainsCondition.SKELETAL_PARTIAL,
            9: RemainsCondition.SOFT_TISSUE_PARTIAL,
        }
        for condition_id, bucket in expected.items():
            self.assertIs(time_frames.bucket_for_condition_id(condition_id), bucket)

    def test_an_unknown_id_becomes_unknown_rather_than_raising(self):
        """A condition value NamUs adds later cannot break a parse."""
        self.assertIs(time_frames.bucket_for_condition_id(999), RemainsCondition.UNKNOWN)
        self.assertIs(time_frames.bucket_for_condition_id(None), RemainsCondition.UNKNOWN)

    def test_the_two_non_temporal_conditions_do_not_imply_duration(self):
        """Traumatic injuries and insect activity say nothing about time of death."""
        self.assertIs(time_frames.bucket_for_condition_name("Not recognizable - Traumatic injuries"),
                      RemainsCondition.NON_TEMPORAL)
        self.assertIs(time_frames.bucket_for_condition_name("Not recognizable - Insect/animal activity"),
                      RemainsCondition.NON_TEMPORAL)

    def test_a_complete_skeleton_is_distinct_from_a_partial_one(self):
        self.assertIs(
            time_frames.bucket_for_condition_name("Not recognizable - Near complete or complete skeleton"),
            RemainsCondition.SKELETAL_COMPLETE,
        )
        self.assertIs(
            time_frames.bucket_for_condition_name("Not recognizable - Partial skeletal parts only"),
            RemainsCondition.SKELETAL_PARTIAL,
        )

    def test_a_relabelled_condition_still_buckets_by_name(self):
        """The id is the stable key, but the name is the fallback when it is absent."""
        self.assertIs(time_frames.bucket_for_condition_name("Not recognizable - Mummified"),
                      RemainsCondition.MUMMIFIED)


class DeathYearFromConditionTests(unittest.TestCase):
    def test_a_complete_skeleton_widens_the_death_year_backward(self):
        """A body found skeletal did not necessarily die the year it was found."""
        frame = time_frames.death_years_from_condition(
            RemainsCondition.SKELETAL_COMPLETE, "1979-05-21"
        )
        self.assertEqual(frame.range_value.max_value, 1979)
        self.assertEqual(frame.range_value.min_value, 1969)

    def test_the_upper_bound_stays_at_the_year_found(self):
        """Condition widens backward only; death cannot postdate discovery."""
        frame = time_frames.death_years_from_condition(RemainsCondition.MUMMIFIED, "1979-05-21")
        self.assertEqual(frame.range_value.max_value, 1979)

    def test_a_non_temporal_condition_yields_no_death_year_at_all(self):
        """Reporting "no signal" is honest; reporting "recent" would be a lie."""
        frame = time_frames.death_years_from_condition(RemainsCondition.NON_TEMPORAL, "1979-05-21")
        self.assertFalse(frame.range_value.is_known)
        self.assertIs(frame.confidence, Confidence.UNKNOWN)

    def test_a_fresh_condition_does_not_widen_anything(self):
        frame = time_frames.death_years_from_condition(RemainsCondition.RECENT, "1979-05-21")
        self.assertIsNone(frame.range_value.min_value)
        self.assertEqual(frame.range_value.max_value, 1979)

    def test_without_a_date_found_no_condition_can_date_a_death(self):
        frame = time_frames.death_years_from_condition(RemainsCondition.SKELETAL_COMPLETE, None)
        self.assertFalse(frame.range_value.is_known)


class MissingPersonTimeFrameTests(unittest.TestCase):
    def test_a_missing_person_has_a_birth_frame_and_no_death_frame(self):
        """The case set is not resolved as deceased, so inventing a death year is wrong."""
        frames = time_frames.resolve_case_time_frames(
            {"subjectIdentification": {"computedDateOfBirth": "1986-03-04"},
             "circumstances": {"dateOfLastContact": "2001-06-15"}},
            "Missing Persons",
        )
        self.assertIs(frames.birth_years.confidence, Confidence.EXACT)
        self.assertIs(frames.death_years.confidence, Confidence.UNKNOWN)

    def test_the_last_seen_date_is_stored_as_its_own_field(self):
        """Matching needs when they were last seen, not just a projected birth year."""
        frames = time_frames.resolve_case_time_frames(
            {"subjectIdentification": {"computedDateOfBirth": "1986-03-04"},
             "circumstances": {"dateOfLastContact": "2001-06-15"}},
            "Missing Persons",
        )
        self.assertEqual(frames.last_seen_date, date(2001, 6, 15))

    def test_the_sighting_date_is_the_last_seen_fallback(self):
        """NamUs puts the sighting date somewhere else on missing payloads."""
        frames = time_frames.resolve_case_time_frames(
            {"subjectIdentification": {"yearOfBirth": 1986},
             "sighting": {"date": "2001-06-15"}},
            "Missing Persons",
        )
        self.assertEqual(frames.last_seen_date, date(2001, 6, 15))

    def test_age_today_is_derived_from_the_birth_date_not_stored(self):
        """An age goes stale; a birth date does not."""
        frames = time_frames.resolve_case_time_frames(
            {"subjectIdentification": {"computedDateOfBirth": "1986-03-04"}},
            "Missing Persons",
        )
        self.assertEqual(time_frames.age_on(date(2026, 12, 14), date(1986, 3, 4)), 40)

    def test_the_birthday_has_not_passed_yet_this_year(self):
        """December 14 is before a March birthday is reached, so the age is one less."""
        self.assertEqual(time_frames.age_on(date(2026, 3, 3), date(1986, 3, 4)), 39)


class UnidentifiedTimeFrameTests(unittest.TestCase):
    def _case(self, **overrides):
        description = {"estimatedAgeFrom": 30, "estimatedAgeTo": 45}
        description.update(overrides.pop("description", {}))
        circumstances = {"dateFound": "1979-05-21"}
        circumstances.update(overrides.pop("circumstances", {}))
        return {
            "subjectDescription": description,
            "circumstances": circumstances,
            "detailsOfRecovery": {"conditionOfRemains": overrides.pop("condition", {"id": 8})},
        }

    def test_a_namus_death_year_is_primary_over_the_pmi_estimate(self):
        """Death year covers 726/1000 live cases, the PMI only 252/1000."""
        frames = time_frames.resolve_case_time_frames(
            self._case(description={"estimatedYearOfDeathFrom": 1975, "estimatedYearOfDeathTo": 1977}),
            "Unidentified Persons",
        )
        self.assertIs(frames.death_years.confidence, Confidence.EXACT)
        self.assertEqual(frames.death_years.range_value.min_value, 1975)

    def test_the_pmi_estimate_is_the_fallback_when_namus_sent_no_death_year(self):
        frames = time_frames.resolve_case_time_frames(
            self._case(description={"estimatedPostmortemInterval": 6,
                                    "estimatedPostmortemIntervalUnit": {"name": "Months"}}),
            "Unidentified Persons",
        )
        self.assertEqual(frames.death_years.range_value.max_value, 1978)

    def test_both_death_estimates_are_kept_so_matching_can_choose(self):
        """One blended number would hide which evidence produced it."""
        frames = time_frames.resolve_case_time_frames(
            self._case(description={"estimatedPostmortemInterval": 6,
                                    "estimatedPostmortemIntervalUnit": {"name": "Months"}}),
            "Unidentified Persons",
        )
        self.assertTrue(frames.death_years_from_pmi.is_resolved)
        self.assertTrue(frames.death_years_from_condition.is_resolved)
        self.assertNotEqual(
            frames.death_years_from_pmi.to_dict(), frames.death_years_from_condition.to_dict()
        )

    def test_a_zero_death_year_sentinel_falls_through_to_the_pmi_estimate(self):
        """NamUs sends 0 for an unknown bound; that is not a death year."""
        frames = time_frames.resolve_case_time_frames(
            self._case(description={"estimatedYearOfDeathFrom": 0, "estimatedYearOfDeathTo": 0,
                                    "estimatedPostmortemInterval": 6,
                                    "estimatedPostmortemIntervalUnit": {"name": "Months"}}),
            "Unidentified Persons",
        )
        self.assertEqual(frames.death_years.range_value.max_value, 1978)

    def test_a_missing_condition_falls_back_to_the_label(self):
        frames = time_frames.resolve_case_time_frames(
            self._case(condition={"name": "Not recognizable - Mummified"}),
            "Unidentified Persons",
        )
        self.assertIs(frames.condition, RemainsCondition.MUMMIFIED)

    def test_the_date_found_is_stored_as_a_real_date(self):
        frames = time_frames.resolve_case_time_frames(self._case(), "Unidentified Persons")
        self.assertEqual(frames.date_found, date(1979, 5, 21))

    def test_the_postmortem_interval_is_normalised_to_months(self):
        frames = time_frames.resolve_case_time_frames(
            self._case(description={"estimatedPostmortemInterval": 2,
                                    "estimatedPostmortemIntervalUnit": {"name": "Years"}}),
            "Unidentified Persons",
        )
        self.assertEqual(frames.postmortem_interval_months, 24.0)


class MatchingTests(unittest.TestCase):
    def test_two_resolved_frames_overlap_on_a_shared_year(self):
        missing = TimeFrame(ValueRange(1970, 1979), Confidence.DERIVED)
        unidentified = TimeFrame(ValueRange(1975, 1980), Confidence.EXACT)
        self.assertTrue(missing.overlaps(unidentified))

    def test_frames_that_share_no_year_do_not_overlap(self):
        missing = TimeFrame(ValueRange(1970, 1979), Confidence.DERIVED)
        unidentified = TimeFrame(ValueRange(1990, 1995), Confidence.EXACT)
        self.assertFalse(missing.overlaps(unidentified))

    def test_an_unresolved_frame_overlaps_nothing(self):
        """A missing frame must not silently match everything."""
        unknown = TimeFrame(ValueRange(), Confidence.UNKNOWN)
        known = TimeFrame(ValueRange(1970, 1979), Confidence.EXACT)
        self.assertFalse(unknown.overlaps(known))
        self.assertFalse(known.overlaps(unknown))

    def test_an_open_bound_overlaps_a_range_it_contains(self):
        """A one-sided frame is unbounded on the unknown side, not a point."""
        open_ended = TimeFrame(ValueRange(None, 1979), Confidence.DERIVED)
        full = TimeFrame(ValueRange(1960, 1990), Confidence.EXACT)
        self.assertTrue(open_ended.overlaps(full))


class SerializationTests(unittest.TestCase):
    def test_a_time_frame_serializes_with_its_confidence_and_source(self):
        frame = TimeFrame(ValueRange(1970, 1979), Confidence.DERIVED, "projected from age")
        self.assertEqual(
            frame.to_dict(),
            {"Min": 1970, "Max": 1979, "Confidence": "derived", "Source": "projected from age"},
        )

    def test_a_missing_person_does_not_emit_death_estimates(self):
        """Unidentified only fields stay out of the missing output."""
        frames = time_frames.resolve_case_time_frames(
            {"subjectIdentification": {"yearOfBirth": 1986}}, "Missing Persons"
        )
        output = frames.to_dict()
        self.assertNotIn("Death Years From PMI", output)
        self.assertNotIn("Death Years From Condition", output)
        self.assertNotIn("Date Found", output)

    def test_an_unidentified_case_emits_both_death_estimates(self):
        frames = time_frames.resolve_case_time_frames(
            {"subjectDescription": {"estimatedAgeFrom": 30, "estimatedAgeTo": 45},
             "circumstances": {"dateFound": "1979-05-21"},
             "detailsOfRecovery": {"conditionOfRemains": {"id": 7}}},
            "Unidentified Persons",
        )
        output = frames.to_dict()
        self.assertIn("Death Years From PMI", output)
        self.assertIn("Death Years From Condition", output)

    def test_the_condition_is_serialized_by_name(self):
        frames = time_frames.resolve_case_time_frames(
            {"subjectDescription": {}, "circumstances": {},
             "detailsOfRecovery": {"conditionOfRemains": {"id": 3}}},
            "Unidentified Persons",
        )
        self.assertEqual(frames.to_dict()["Remains Condition"], "DECOMPOSING")


class DateHelperTests(unittest.TestCase):
    def test_shifting_months_clamps_the_day_into_a_shorter_month(self):
        """Jan 31 minus one month is Dec 31, and Mar 31 minus one is Feb 28."""
        self.assertEqual(time_frames.shift_months(date(2024, 3, 31), -1), date(2024, 2, 29))
        self.assertEqual(time_frames.shift_months(date(2023, 3, 31), -1), date(2023, 2, 28))

    def test_shifting_years_past_feb_29_lands_on_feb_28(self):
        self.assertEqual(time_frames.shift_years(date(2024, 2, 29), 1), date(2025, 2, 28))

    def test_a_date_string_with_a_time_part_still_parses(self):
        self.assertEqual(time_frames.parse_date("1979-05-21T00:00:00"), date(1979, 5, 21))

    def test_an_unparseable_date_is_none_not_an_exception(self):
        self.assertIsNone(time_frames.parse_date("not a date"))
        self.assertIsNone(time_frames.parse_date(None))
        self.assertIsNone(time_frames.parse_date(1979))


if __name__ == "__main__":
    unittest.main()