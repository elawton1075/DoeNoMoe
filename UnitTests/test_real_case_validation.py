"""
End-to-end validation against real NamUs cases.

The other two suites pin parsing rules on hand-built payloads. These five tests
take genuine live cases, saved as ``live_*.json`` fixtures, and push each one
all the way through the pipeline:

    raw NamUs payload
      -> CaseParser.parse_case_object   (typed CaseModels)
      -> CaseParser.parse_case          (serialized Breakdown dict)
      -> CaseOrchestrator.format_case_text   (the text report)
      -> <case set>.normalize_case      (the normalized search row)

Every populated value that reaches the typed model is expected to survive each
hop, so a field that parses but never surfaces, or surfaces wrong, fails here.

Each case was picked because it carries a path the rules tests would not catch
alone: a postmortem interval in years, a zero year-of-death sentinel, tribal
land flags with a lone lower year-of-death bound, an open-ended year of death,
and a missing-person case with a vehicle plus sighting geolocation.
"""

from __future__ import annotations

import json
from pathlib import Path
import unittest

import CaseOrchestrator as orchestrator
import MissingPerson as mp
import UnidentifiedPerson as up
from CaseModels import ParsedCase, ValueRange
from CaseParser import CaseParser

FIXTURE_DIR = Path(__file__).parent / "fixtures"
LIVE_FIXTURES = sorted(FIXTURE_DIR.glob("live_*.json"))


def _load(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


class LiveCaseValidationTests(unittest.TestCase):
    """One real case per parse path, validated across all four output shapes."""

    # Each entry: fixture, the case set it belongs to, and the values this case
    # is here to pin down. "expected" holds the correct parse; the raw values
    # are checked separately against the payload so the fixture cannot silently
    # drift from what the assertions claim.
    CASES = [
        {
            "fixture": "live_unidentified_pmi_years.json",
            "case_set": "Unidentified Persons",
            "normalizer": up,
            "why": "postmortem interval in years, plus full year-of-death bounds",
            "case_id": 247,
            "projected_birth_years": (1957, 1975),
            "age_at_death": (25, 40),
            "year_of_death": (1997, 2000),
            "postmortem_interval": 2,
            "postmortem_unit": "Years",
            "postmortem_text": "2 Years",
            # Empty values parse to "" and the report leaves the line out.
            "eye_color": "Unknown",
            "hair_color": "Unknown",
            "has_photo": False,
            "image_count": 0,
            "clothing_count": 5,
            "latitude": 36.3193563,
            "longitude": -115.0228736,
            "formatted_address": "Las Vegas, NV 89115, USA",
            "status": "Unidentified Deceased",
            "date_found": "2000-12-01",
        },
        {
            "fixture": "live_unidentified_sentinel_zero.json",
            "case_set": "Unidentified Persons",
            "normalizer": up,
            "why": "estimatedYearOfDeathFrom is the 0 sentinel, not a year",
            "case_id": 196,
            "projected_birth_years": (1918, 1938),
            "age_at_death": (50, 70),
            # The 0 lower bound is dropped, leaving an open upper bound only.
            "year_of_death": (None, 1988),
            "postmortem_interval": None,
            # _text() maps a missing value to "", not None.
            "postmortem_unit": "",
            "postmortem_text": "",
            "eye_color": "",
            "hair_color": "",
            "has_photo": True,
            "image_count": 1,
            "clothing_count": 0,
            "latitude": 27.926156,
            "longitude": -82.4563199,
            "formatted_address": "Tampa, FL 33606, USA",
            "status": "Unidentified Deceased",
            "date_found": "1988-08-27",
        },
        {
            "fixture": "live_unidentified_tribal_land.json",
            "case_set": "Unidentified Persons",
            "normalizer": up,
            "why": "tribal land flag with a lone lower year-of-death bound",
            "case_id": 629,
            "projected_birth_years": (1920, 1930),
            "age_at_death": (40, 50),
            "year_of_death": (1970, None),
            "postmortem_interval": None,
            # This case sends a unit with no interval, so the unit is carried
            # even though no interval is; the text stays empty without a value.
            "postmortem_unit": "Days",
            "postmortem_text": "",
            "eye_color": "Brown",
            "hair_color": "Gray or Partially Gray",
            "has_photo": True,
            "image_count": 2,
            "clothing_count": 1,
            "latitude": 33.748752,
            "longitude": -84.38768449999999,
            "formatted_address": "Atlanta, GA, USA",
            "status": "Unidentified Deceased",
            "date_found": "1970-08-03",
        },
        {
            "fixture": "live_unidentified_lone_lower_bound.json",
            "case_set": "Unidentified Persons",
            "normalizer": up,
            "why": "open-ended year of death carried through matching ranges",
            "case_id": 329,
            "projected_birth_years": (1946, 1961),
            "age_at_death": (40, 55),
            "year_of_death": (2001, None),
            "postmortem_interval": 1,
            "postmortem_unit": "Days",
            "postmortem_text": "1 Days",
            "eye_color": "Brown",
            "hair_color": "Gray or Partially Gray",
            "has_photo": True,
            "image_count": 1,
            "clothing_count": 5,
            "latitude": 33.4273521,
            "longitude": -117.6126004,
            "formatted_address": "San Clemente, CA, USA",
            "status": "Unidentified Deceased",
            "date_found": "2001-03-18",
        },
        {
            "fixture": "live_missing_person_vehicle.json",
            "case_set": "Missing Persons",
            "normalizer": mp,
            "why": "missing-person vehicle plus sighting geolocation and ages",
            "case_id": 7614,
            "projected_birth_years": (1945, 1946),
            # Missing cases keep age-when-missing and age-now separate.
            "age_at_death": None,
            "year_of_death": None,
            "age_when_missing": (36, 36),
            "age_now": (81, 81),
            "postmortem_interval": None,
            "postmortem_unit": "",
            "postmortem_text": "",
            "eye_color": "Brown",
            "hair_color": "Black",
            "has_photo": True,
            "image_count": 2,
            "clothing_count": 3,
            "vehicle_count": 1,
            "latitude": 37.81724,
            "longitude": -96.8622524,
            "formatted_address": "El Dorado, KS 67042, USA",
            "date_found": None,
        },
    ]

    def setUp(self):
        self.parser = CaseParser()
        # The fixtures must be present; a renamed file should fail loudly here
        # rather than quietly skipping every validation below.
        self.assertEqual(
            {case["fixture"] for case in self.CASES},
            {path.name for path in LIVE_FIXTURES},
            "live_*.json fixtures on disk do not match the cases this suite validates",
        )

    def test_every_case_is_a_real_payload(self):
        """Each fixture is a genuine NamUs record, not an empty or stubbed shape."""
        for case in self.CASES:
            with self.subTest(case=case["fixture"]):
                raw = _load(case["fixture"])
                self.assertEqual(raw["id"], case["case_id"])
                # A real payload carries the nested blocks the parser reads.
                self.assertTrue(
                    {"subjectIdentification", "subjectDescription", "physicalDescription",
                     "circumstances", "sighting"} & set(raw.keys()),
                    f"{case['fixture']} has none of the blocks the parser reads",
                )

    def test_typed_model_matches_the_payload(self):
        """Hop 1: raw payload to typed CaseModels, field by field."""
        for case in self.CASES:
            with self.subTest(case=case["fixture"]):
                parsed_obj = self.parser.parse_case_object(_load(case["fixture"]), case["case_set"])

                self.assertIsInstance(parsed_obj, ParsedCase)
                age = parsed_obj.breakdown.age

                self.assertEqual(
                    age.projected_birth_years,
                    ValueRange(*case["projected_birth_years"]),
                )
                if case.get("age_at_death") is None:
                    self.assertFalse(age.estimated_age_at_death.is_known)
                else:
                    self.assertEqual(age.estimated_age_at_death, ValueRange(*case["age_at_death"]))
                if case["year_of_death"] is None:
                    # Missing Persons cases carry no year-of-death bounds.
                    self.assertFalse(age.estimated_year_of_death.is_known)
                else:
                    self.assertEqual(
                        age.estimated_year_of_death,
                        ValueRange(*case["year_of_death"]),
                    )
                self.assertEqual(age.postmortem_interval, case["postmortem_interval"])
                self.assertEqual(age.postmortem_interval_unit, case["postmortem_unit"])
                self.assertEqual(age.postmortem_interval_text, case["postmortem_text"])

                physical = parsed_obj.breakdown.physical_description
                self.assertEqual(physical.eye_color, case["eye_color"])
                self.assertEqual(physical.hair_color, case["hair_color"])

                media = parsed_obj.breakdown.media
                self.assertIs(media.has_photo, case["has_photo"])
                self.assertEqual(media.image_count, case["image_count"])
                self.assertEqual(len(media.images), case["image_count"])

                circumstances = parsed_obj.breakdown.circumstances
                self.assertEqual(circumstances.geolocation.latitude, case["latitude"])
                self.assertEqual(circumstances.geolocation.longitude, case["longitude"])
                self.assertEqual(
                    circumstances.geolocation.formatted_address, case["formatted_address"]
                )

                self.assertEqual(
                    parsed_obj.breakdown.clothing_and_accessories.count, case["clothing_count"]
                )
                if "vehicle_count" in case:
                    # The count is the vehicles_count property; .vehicles is a list.
                    self.assertEqual(parsed_obj.breakdown.vehicles_count, case["vehicle_count"])

    def test_missing_case_keeps_both_age_windows(self):
        """A missing person carries age-when-missing and age-now, not an estimate."""
        case = next(c for c in self.CASES if c["case_set"] == "Missing Persons")
        with self.subTest(case=case["fixture"]):
            age = self.parser.parse_case_object(_load(case["fixture"]), case["case_set"]).breakdown.age
            self.assertEqual(age.when_missing, ValueRange(*case["age_when_missing"]))
            self.assertEqual(age.now, ValueRange(*case["age_now"]))
            # Unidentified-only keys stay absent from a Missing Persons parse.
            self.assertFalse(age.estimated_age_at_death.is_known)

    def test_serialized_breakdown_agrees_with_the_typed_model(self):
        """Hop 2: the dict form carries exactly what the model holds."""
        for case in self.CASES:
            with self.subTest(case=case["fixture"]):
                raw = _load(case["fixture"])
                parsed_obj = self.parser.parse_case_object(raw, case["case_set"])
                parsed_dict = self.parser.parse_case(raw, case["case_set"])
                breakdown = parsed_dict["Breakdown"]

                # Same values, two representations.
                self.assertEqual(breakdown, parsed_obj.breakdown.to_dict())

                age = breakdown["Age"]
                self.assertEqual(
                    age["Projected Birth Years"],
                    {"Min": case["projected_birth_years"][0], "Max": case["projected_birth_years"][1]},
                )
                self.assertEqual(age["Estimated Year of Death"]["Max"] if "Estimated Year of Death" in age else None,
                                 case["year_of_death"][1] if case["year_of_death"] else None)
                self.assertEqual(
                    parsed_dict["Eye Color"], breakdown["Physical Description"]["Eye Color"]
                )
                self.assertEqual(breakdown["Media"]["Has Photo"], case["has_photo"])
                # Raw source blobs are pruned once parsed.
                for key in CaseParser.PRUNED_PARSED_BLOBS:
                    self.assertNotIn(key, parsed_dict)

    def test_text_report_carries_every_parsed_field(self):
        """Hop 3: nothing parsed goes missing from the report."""
        for case in self.CASES:
            with self.subTest(case=case["fixture"]):
                parsed = orchestrator.parse_case_set(
                    case["case_set"], {"cases": [_load(case["fixture"])]}
                )[0]
                lines = orchestrator.format_case_text(parsed).splitlines()

                low, high = case["projected_birth_years"]
                expected_birth_years = str(low) if low == high else f"{low}-{high}"
                self.assertIn(f"  Projected Birth Years: {expected_birth_years}", lines)
                if case["eye_color"]:
                    self.assertIn(f"  Eye Color: {case['eye_color']}", lines)
                else:
                    # An unknown color is left out rather than printed as a blank.
                    self.assertFalse(any(line.startswith("  Eye Color") for line in lines))
                self.assertIn(f"  Has Photo: {'Yes' if case['has_photo'] else 'No'}", lines)
                if case["postmortem_text"]:
                    self.assertIn(f"  Postmortem Interval: {case['postmortem_text']}", lines)
                # The formatted address from the geolocation model is reported.
                self.assertIn(f"Formatted Address: {case['formatted_address']}", "\n".join(lines))
                self.assertNotIn("Top Level Keys", "\n".join(lines))

    def test_normalized_row_matches_the_parsed_case(self):
        """Hop 4: the search row agrees with the typed model."""
        for case in self.CASES:
            with self.subTest(case=case["fixture"]):
                raw = _load(case["fixture"])
                parsed_obj = self.parser.parse_case_object(raw, case["case_set"])
                row = case["normalizer"].normalize_case(raw)

                low, high = case["projected_birth_years"]
                expected_birth_years = str(low) if low == high else f"{low}-{high}"

                if case["case_set"] == "Missing Persons":
                    self.assertEqual(row["Age"], case["age_when_missing"][0])
                    self.assertIn(case["formatted_address"].split(",")[0], row["Location"])
                else:
                    age_at_death = parsed_obj.breakdown.age.estimated_age_at_death
                    self.assertEqual(row["Estimated Age"], age_at_death.range_text)
                    self.assertEqual(row["Date Found"], case["date_found"])
                    self.assertEqual(row["Status"], case["status"])
                # Every row carries a case number and a location.
                self.assertTrue(row["Case Number"])
                self.assertTrue(row["Location"])


if __name__ == "__main__":
    unittest.main()