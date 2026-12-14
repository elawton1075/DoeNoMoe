"""
Data parsing tests.

Raw NamUs case payloads in, typed CaseModels values out: which source field
becomes which model value, how ages and birth years are projected, and how the
typed object is built without touching its input.
"""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from CaseModels import (
    AgencyContact,
    AgencyDetails,
    AgencySelection,
    InvestigatingAgency,
    NamedValue,
    ParsedCase,
    ValueRange,
)
from CaseParser import CaseParser, has_case_photo
import CaseOrchestrator as orchestrator

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def _named(id_, name, localized=None, display=None) -> dict:
    return {"ID": id_, "Name": name, "Localized Name": localized, "Display Name": display}


def _bare_agency(name: str) -> dict:
    """Expected agency when the payload only carries a name."""
    return {
        "ID": None,
        "Is Case Owner": None,
        "Name": name,
        "City": None,
        "State": None,
        "County": None,
        "Selection": None,
        "Case Number": None,
        "Date Reported": None,
    }


def _expected_163354() -> dict:
    """Expected parse of unidentified_full_case_response.json."""
    return {
        "Identifiers": {
            "Case Number": "UP-24-163354",
            "NCMEC Number": None,
            "Agency Case Number": "SO-2024-0119",
            "Case Set": "Unidentified Persons",
            "Case Link": "https://www.namus.gov/UnidentifiedPersons/Case#/163354?nav",
            "Case Resolved": False,
        },
        "Demographics": {
            "Name": "",
            "First Name": "",
            "Middle Name": "",
            "Last Name": "",
            "Date of Birth": None,
            "Year of Birth": None,
            "Sex": "Female",
            "Gender": "",
            "Primary Race": "White/Caucasian",
            "Nicknames": [],
            "Ethnicities": [],
        },
        # Found 2024-10-10, estimated age 25 to 35: born 2024 - 35 - 1 through 2024 - 25.
        # No year-of-death bounds were sent, so 2024 is derived from the found year.
        "Age": {
            "When Missing": {"Min": None, "Max": None},
            "Now": {"Min": None, "Max": None},
            "Projected Birth Years": {"Min": 1988, "Max": 1999},
            "Estimated Age At Death": {"Min": 25, "Max": 35},
            "Estimated Year of Death": {"Min": None, "Max": 2024},
            "Time Frames": {
                "Birth Years": {
                    "Min": 1988,
                    "Max": 1999,
                    "Confidence": "derived",
                    "Source": "projected from estimated age and date found",
                },
                "Death Years": {
                    "Min": None,
                    "Max": 2024,
                    "Confidence": "derived",
                    "Source": "no postmortem interval, year found",
                },
                "Remains Condition": "UNKNOWN",
                "Date Found": "2024-10-10",
                "Death Years From PMI": {
                    "Min": None,
                    "Max": 2024,
                    "Confidence": "derived",
                    "Source": "no postmortem interval, year found",
                },
                # This case carries no condition, so nothing is widened.
                "Death Years From Condition": {
                    "Min": None,
                    "Max": None,
                    "Confidence": "unknown",
                    "Source": "condition UNKNOWN carries no duration signal",
                },
            },
        },
        "Physical Description": {
            "Height Min Inches": 62,
            "Height Max Inches": 66,
            "Weight Min Pounds": 115,
            "Weight Max Pounds": 140,
            "Eye Color": "Brown",
            "Hair Color": "Black",
            "Head Hair": "Shoulder length",
            "Facial Hair": "",
            "Distinctive Features": "Mole under left eye",
            "Eye Description": "",
            "Height Certainty": "",
            "Weight Certainty": "",
        },
        "Clothing and Accessories": {
            "Count": 2,
            "Items": [
                {
                    "Category": "Top",
                    "Type": "T-shirt",
                    "Color": "Blue",
                    "Size": "",
                    "Brand": "",
                    "Description": "Blue cotton shirt",
                    "Location": "",
                },
                {
                    "Category": "Jewelry",
                    "Type": "Ring",
                    "Color": "",
                    "Size": "",
                    "Brand": "",
                    "Description": "Silver ring with initials",
                    "Location": "",
                },
            ],
        },
        "Physical Features": {
            "Count": 2,
            "Items": [
                {"Type": "Tattoo", "Location": "Right forearm", "Value": "", "Description": "Rose tattoo"},
                {"Type": "Scar", "Location": "Left knee", "Value": "", "Description": "Surgical scar"},
            ],
        },
        "Circumstances": {
            "Status": "Unidentified",
            "Date Found": "2024-10-10",
            "Date Body Found": None,
            "Date Last Contact": None,
            "City": "Phoenix",
            "County": "Maricopa",
            "State": "Arizona",
            "Country": "United States",
            "Zip": "85004",
            "Circumstances of Disappearance": None,
            "Circumstances of Recovery": "Found near hiking trail",
            "Missing from Tribal Land": "",
            "Primary Residence on Tribal Land": "",
            "Found on Tribal Land": "",
            "GPS Coordinates": None,
            "Geolocation": None,
            "Agency QA Reviewed": None,
        },
        # This fixture has no detailsOfRecovery block, so every value stays None.
        "Recovery Details": {
            "Condition of Remains": None,
            "All Parts Recovered": None,
            "Hands Not Recovered": None,
            "Limbs Not Recovered": None,
            "Torso Not Recovered": None,
        },
        "Investigating Agencies": [
            _bare_agency("Maricopa County Office of the Medical Examiner"),
            _bare_agency("Phoenix Police Department"),
        ],
        "Media": {
            "Has Photo": True,
            "Default Image Thumbnail": None,
            "Default Image Poster": None,
            "Image Count": 1,
            "Document Count": 1,
            "Images": [
                {
                    "ID": 1,
                    "Caption": "facial reconstruction",
                    "Category": None,
                    "Is Public": None,
                    "Download URL": None,
                },
            ],
        },
        "Vehicles": {"Count": 0, "Items": []},
    }


def _expected_163353(raw: dict) -> dict:
    """Expected parse of unidentified_full_case_response_alt.json (live NamUs payload)."""
    circ = raw["circumstances"]
    clothing = raw["clothingAndAccessoriesArticles"]
    return {
        "Identifiers": {
            "Case Number": "86-0099",
            "NCMEC Number": None,
            "Agency Case Number": None,
            "Case Set": "Unidentified Persons",
            "Case Link": "https://www.namus.gov/UnidentifiedPersons/Case#/163353?nav",
            "Case Resolved": False,
        },
        "Demographics": {
            "Name": "",
            "First Name": "",
            "Middle Name": "",
            "Last Name": "",
            "Date of Birth": None,
            "Year of Birth": None,
            "Sex": "Male",
            "Gender": "",
            "Primary Race": "",
            "Nicknames": [],
            "Ethnicities": [
                {
                    "ID": 2,
                    "Name": "Black / African American",
                    "Localized Name": "Black / African American",
                    "Display Name": None,
                },
            ],
        },
        # No numeric age estimate on file, so Estimated Age At Death falls back
        # to the age group label and nothing can be projected. No year-of-death
        # bounds were sent, so 1986 is derived from the found year.
        "Age": {
            "When Missing": {"Min": None, "Max": None},
            "Now": {"Min": None, "Max": None},
            "Projected Birth Years": {"Min": None, "Max": None},
            "Estimated Age At Death": "Adult - Pre 40",
            "Estimated Year of Death": {"Min": None, "Max": 1986},
            "Time Frames": {
                "Birth Years": {
                    "Min": None,
                    "Max": None,
                    "Confidence": "unknown",
                    "Source": "no birth year and no usable age",
                },
                "Death Years": {
                    "Min": None,
                    "Max": 1986,
                    "Confidence": "derived",
                    "Source": "no postmortem interval, year found",
                },
                "Remains Condition": "DECOMPOSING",
                "Date Found": "1986-03-04",
                "Death Years From PMI": {
                    "Min": None,
                    "Max": 1986,
                    "Confidence": "derived",
                    "Source": "no postmortem interval, year found",
                },
                "Death Years From Condition": {
                    "Min": None,
                    "Max": 1986,
                    "Confidence": "derived",
                    "Source": "condition DECOMPOSING implies no elapsed time",
                },
            },
        },
        "Physical Description": {
            "Height Min Inches": 70,
            "Height Max Inches": 71,
            "Weight Min Pounds": 170,
            "Weight Max Pounds": 180,
            "Eye Color": "Brown",
            "Hair Color": "Black",
            "Head Hair": "",
            "Facial Hair": "",
            "Distinctive Features": "",
            "Eye Description": "",
            "Height Certainty": "Estimated",
            "Weight Certainty": "Estimated",
        },
        "Clothing and Accessories": {
            "Count": 2,
            "Items": [
                {
                    "Category": "Accessories",
                    "Type": "",
                    "Color": "",
                    "Size": "",
                    "Brand": "",
                    "Description": clothing[0]["description"].strip(),
                    "Location": "On the Body",
                },
                {
                    "Category": "Clothing",
                    "Type": "",
                    "Color": "",
                    "Size": "",
                    "Brand": "",
                    "Description": clothing[1]["description"].strip(),
                    "Location": "On the Body",
                },
            ],
        },
        "Physical Features": {"Count": 0, "Items": []},
        "Circumstances": {
            "Status": "Unidentified Deceased",
            "Date Found": "1986-03-04",
            "Date Body Found": None,
            "Date Last Contact": None,
            "City": "Columbia",
            "County": "Richland",
            "State": "SC",
            "Country": "",
            "Zip": "29201",
            "Circumstances of Disappearance": None,
            "Circumstances of Recovery": circ["circumstancesOfRecovery"],
            "Missing from Tribal Land": "",
            "Primary Residence on Tribal Land": "",
            "Found on Tribal Land": "No",
            "GPS Coordinates": None,
            "Geolocation": {
                "Latitude": 33.9873389,
                "Longitude": -81.0368211,
                "Formatted Address": "Columbia, SC 29201, USA",
            },
            "Agency QA Reviewed": None,
        },
        "Recovery Details": {
            "Condition of Remains": {
                "ID": 3,
                "Name": "Not recognizable - Decomposing/putrefaction",
                "Localized Name": "Not recognizable - Decomposing/putrefaction",
                "Display Name": None,
            },
            "All Parts Recovered": True,
            "Hands Not Recovered": None,
            "Limbs Not Recovered": None,
            "Torso Not Recovered": None,
        },
        "Investigating Agencies": [
            {
                "ID": 53439,
                "Is Case Owner": False,
                "Name": "Richland County Coroner's Office",
                "City": "Columbia",
                "State": _named(5, "South Carolina", localized="SC"),
                "County": _named(2422, "Richland County", localized="Richland"),
                "Selection": {
                    "ID": 65027,
                    "Agency": {
                        "ID": 43363,
                        "Name": "Richland County Coroner's Office",
                        "Street 1": "6300 Shakespeare Road",
                        "Street 2": None,
                        "City": "Columbia",
                        "County": _named(2422, "Richland County", localized="Richland"),
                        "Zip Code": "29223",
                        "State": _named(5, "South Carolina", localized="SC"),
                        "Phone": "8035761799",
                        "Email": None,
                        "Jurisdiction": _named(3, "County", localized="County"),
                        "Agency Type": _named(3, "Coroner", localized="Coroner"),
                        "Approved": True,
                        "Website URL": "https://rccosc.com/",
                    },
                    "Contact": None,
                },
                "Case Number": "86-0099",
                "Date Reported": "1986-03-04",
            },
            {
                "ID": 53449,
                "Is Case Owner": False,
                "Name": "South Carolina Law Enforcement Division",
                "City": "Columbia",
                "State": _named(5, "South Carolina", localized="SC"),
                "County": _named(2422, "Richland County", localized="Richland"),
                "Selection": {
                    "ID": 65028,
                    "Agency": {
                        "ID": 43618,
                        "Name": "South Carolina Law Enforcement Division",
                        "Street 1": "4400 Broad River Road",
                        "Street 2": None,
                        "City": "Columbia",
                        "County": _named(2422, "Richland County", localized="Richland"),
                        "Zip Code": "29210",
                        "State": _named(5, "South Carolina", localized="SC"),
                        "Phone": None,
                        "Email": None,
                        "Jurisdiction": _named(2, "State", localized="State"),
                        "Agency Type": _named(1, "Law Enforcement", localized="Law Enforcement"),
                        "Approved": True,
                        "Website URL": "https://www.sled.sc.gov/",
                    },
                    "Contact": None,
                },
                "Case Number": "MC-88-0276",
                "Date Reported": None,
            },
        ],
        "Media": {
            "Has Photo": True,
            "Default Image Thumbnail": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/Default/Thumbnail",
            "Default Image Poster": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/Default/Poster",
            "Image Count": 3,
            "Document Count": 0,
            "Images": [
                {
                    "ID": 138079,
                    "Caption": "facial photo",
                    "Category": _named(1, "FacialCaseId", localized="Facial/case ID"),
                    "Is Public": True,
                    "Download URL": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/124769/Download",
                },
                {
                    "ID": 138065,
                    "Caption": "2D facial reconstruction sketch",
                    "Category": _named(23, "ArtistRendering", localized="Artist rendering"),
                    "Is Public": True,
                    "Download URL": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/124755/Download",
                },
                {
                    "ID": 138066,
                    "Caption": "unidentified flyer",
                    "Category": _named(23, "ArtistRendering", localized="Artist rendering"),
                    "Is Public": True,
                    "Download URL": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/124756/Download",
                },
            ],
        },
        "Vehicles": {"Count": 0, "Items": []},
    }


class ValueRangeTests(unittest.TestCase):
    """The range primitive every age and birth-year value is built from."""

    def test_no_values(self):
        value = ValueRange()
        self.assertFalse(value.is_known)
        self.assertEqual(value.range_text, "N/A")
        self.assertEqual(value.to_dict(), {"Min": None, "Max": None})

    def test_range(self):
        value = ValueRange(22, 30)
        self.assertTrue(value.is_known)
        self.assertEqual(value.range_text, "22-30")
        self.assertEqual(value.to_dict(), {"Min": 22, "Max": 30})

    def test_single_value(self):
        self.assertEqual(ValueRange(22, 22).range_text, "22")

    def test_only_one_bound(self):
        # A lone known bound displays as the bare value; the JSON keeps the
        # unknown side null and overlaps treats it as open.
        self.assertEqual(ValueRange(None, 30).range_text, "30")
        self.assertEqual(ValueRange(22, None).range_text, "22")
        self.assertEqual(ValueRange(None, 30).to_dict(), {"Min": None, "Max": 30})
        self.assertTrue(ValueRange(None, 30).is_known)

    def test_zero_is_a_real_value(self):
        self.assertTrue(ValueRange(0, 0).is_known)
        self.assertEqual(ValueRange(0, 0).range_text, "0")
        self.assertEqual(ValueRange(0, 2).range_text, "0-2")

    def test_reversed_bounds_are_ordered(self):
        self.assertEqual(ValueRange(30, 22).range_text, "22-30")

    def test_overlapping_ranges_overlap_in_either_direction(self):
        self.assertTrue(ValueRange(2009, 2010).overlaps(ValueRange(2008, 2010)))
        self.assertTrue(ValueRange(2008, 2010).overlaps(ValueRange(2009, 2010)))

    def test_shared_edge_overlaps(self):
        # Two ranges that touch on a single year share a value, so they match.
        self.assertTrue(ValueRange(2000, 2005).overlaps(ValueRange(2005, 2010)))
        self.assertTrue(ValueRange(2010, 2010).overlaps(ValueRange(2009, 2011)))

    def test_does_not_overlap(self):
        self.assertFalse(ValueRange(1969, 1978).overlaps(ValueRange(2009, 2010)))
        self.assertFalse(ValueRange(2000, 2004).overlaps(ValueRange(2005, 2010)))

    def test_unknown_range_never_overlaps(self):
        self.assertFalse(ValueRange().overlaps(ValueRange(2009, 2010)))
        self.assertFalse(ValueRange(2009, 2010).overlaps(ValueRange()))
        self.assertFalse(ValueRange().overlaps(ValueRange()))

    def test_single_bound_overlaps_as_open_range(self):
        # The unknown side is unbounded, not a point, so a partial range matches
        # anything it contains instead of causing a false unmatch.
        self.assertTrue(ValueRange(None, 2010).overlaps(ValueRange(2009, 2011)))
        self.assertTrue(ValueRange(None, 2020).overlaps(ValueRange(2009, 2011)))
        self.assertTrue(ValueRange(2007, None).overlaps(ValueRange(2010, 2012)))
        self.assertFalse(ValueRange(2007, None).overlaps(ValueRange(2000, 2005)))

    def test_other_side_single_bound_is_also_open(self):
        """The open bound is honoured on the other range too, not just this one.

        Overlap is symmetric, so a lone bound on the argument collapses exactly
        like a lone bound on self. Without this, narrowing the other side to a
        point would report false unmatches for every partial range.
        """
        self.assertTrue(ValueRange(2009, 2011).overlaps(ValueRange(None, 2010)))
        self.assertTrue(ValueRange(2009, 2011).overlaps(ValueRange(2007, None)))
        self.assertFalse(ValueRange(2000, 2005).overlaps(ValueRange(2007, None)))

    def test_two_partial_ranges_overlap_on_the_shared_span(self):
        # Each side is open on one end; they still match on the years both hold.
        self.assertTrue(ValueRange(None, 2010).overlaps(ValueRange(2000, None)))
        self.assertFalse(ValueRange(None, 1990).overlaps(ValueRange(2000, None)))

    def test_zero_bounds_are_not_treated_as_missing(self):
        # Zero is a real year, so a 0 bound must not read as an open end.
        self.assertFalse(ValueRange(0, 2).overlaps(ValueRange(None, None)))
        self.assertTrue(ValueRange(0, 2).overlaps(ValueRange(2, 4)))
        self.assertFalse(ValueRange(0, 0).overlaps(ValueRange(1, 2)))


class CaseParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = CaseParser()

    def test_parse_missing_case(self):
        raw = {
            "id": 1,
            "idFormatted": "MP00001",
            "Case Link": "https://www.namus.gov/MissingPersons/Case#/1?nav",
            "Case Set": "Missing Persons",
            "caseIdentification": {"caseNumber": "CN-1"},
            "subjectIdentification": {
                "firstName": "Jane",
                "lastName": "Doe",
                "computedMissingMinAge": 12,
                "computedMissingMaxAge": 13,
            },
            "physicalDescription": {
                "eyeColor": {"name": "Brown"},
                "hairColor": {"name": "Black"},
            },
            "physicalFeatureDescriptions": [
                {"physicalFeatureType": {"name": "Scar"}, "description": "left cheek"}
            ],
            "investigatingAgencies": [{"name": "Agency One"}, {"name": "Agency Two"}],
            "clothingAndAccessoriesArticles": [
                {"articleType": {"name": "Shirt"}, "description": "Blue"}
            ],
        }

        parsed = self.parser.parse_case(raw, "Missing Persons")

        self.assertEqual(parsed["Breakdown"]["Age"]["When Missing"], {"Min": 12, "Max": 13})
        self.assertEqual(parsed["Breakdown"]["Age"]["Now"], {"Min": None, "Max": None})
        self.assertEqual(parsed["Breakdown"]["Age"]["Projected Birth Years"], {"Min": None, "Max": None})
        self.assertEqual(parsed["Eye Color"], "Brown")
        self.assertEqual(parsed["Hair Color"], "Black")
        self.assertEqual(parsed["Physical Features Summary"], "Scar")
        self.assertEqual(parsed["Investigating Agency Summary"], "Agency One, Agency Two")
        self.assertNotIn("physicalDescription", parsed)
        self.assertNotIn("subjectIdentification", parsed)

    def test_parse_unidentified_case(self):
        raw = {
            "id": 2,
            "idFormatted": "UP00002",
            "Case Link": "https://www.namus.gov/UnidentifiedPersons/Case#/2?nav",
            "Case Set": "Unidentified Persons",
            "subjectDescription": {"estimatedAgeFrom": 22, "estimatedAgeTo": 30},
            "circumstances": {"dateFound": "2000-06-01"},
            "physicalDescription": {
                "eyeColor": {"name": "Blue"},
                "hairColor": {"name": "Brown"},
            },
            "investigatingAgencies": [{"name": "Agency Three"}],
        }

        parsed = self.parser.parse_case(raw, "Unidentified Persons")

        # Found in 2000 aged 22 to 30: born 1969 (oldest) through 1978 (youngest).
        self.assertEqual(parsed["Breakdown"]["Age"]["Projected Birth Years"], {"Min": 1969, "Max": 1978})
        self.assertEqual(parsed["Breakdown"]["Age"]["When Missing"], {"Min": None, "Max": None})
        self.assertEqual(parsed["Breakdown"]["Age"]["Now"], {"Min": None, "Max": None})
        self.assertEqual(parsed["Investigating Agency Summary"], "Agency Three")

    def test_parse_unidentified_full_response_fixture(self):
        raw = _load_fixture("unidentified_full_case_response_alt.json")

        parsed = self.parser.parse_case(raw, "Unidentified Persons")

        self.assertEqual(parsed["id"], 163353)
        empty = {"Min": None, "Max": None}
        self.assertEqual(
            parsed["Breakdown"]["Age"],
            {
                "When Missing": empty,
                "Now": empty,
                "Projected Birth Years": empty,
                "Estimated Age At Death": "Adult - Pre 40",
                # No year-of-death bounds sent, so derived from date found 1986-03-04.
                "Estimated Year of Death": {"Min": None, "Max": 1986},
                "Time Frames": {
                    "Birth Years": {
                        "Min": None,
                        "Max": None,
                        "Confidence": "unknown",
                        "Source": "no birth year and no usable age",
                    },
                    "Death Years": {
                        "Min": None,
                        "Max": 1986,
                        "Confidence": "derived",
                        "Source": "no postmortem interval, year found",
                    },
                    "Remains Condition": "DECOMPOSING",
                    "Date Found": "1986-03-04",
                    "Death Years From PMI": {
                        "Min": None,
                        "Max": 1986,
                        "Confidence": "derived",
                        "Source": "no postmortem interval, year found",
                    },
                    # Decomposing implies no elapsed time, so nothing is widened.
                    "Death Years From Condition": {
                        "Min": None,
                        "Max": 1986,
                        "Confidence": "derived",
                        "Source": "condition DECOMPOSING implies no elapsed time",
                    },
                },
            },
        )
        self.assertEqual(parsed["Eye Color"], "Brown")
        self.assertEqual(parsed["Hair Color"], "Black")
        self.assertEqual(parsed["Breakdown"]["Physical Features"]["Count"], 0)
        self.assertEqual(
            parsed["Investigating Agency Summary"],
            "Richland County Coroner's Office, South Carolina Law Enforcement Division",
        )
        self.assertEqual(parsed["Breakdown"]["Media"]["Has Photo"], True)
        self.assertEqual(parsed["Breakdown"]["Media"]["Image Count"], 3)
        self.assertEqual(parsed["Breakdown"]["Media"]["Document Count"], 0)

        self.assertNotIn("subjectDescription", parsed)
        self.assertNotIn("physicalDescription", parsed)
        self.assertNotIn("physicalFeatureDescriptions", parsed)
        self.assertNotIn("clothingAndAccessoriesArticles", parsed)
        self.assertNotIn("investigatingAgencies", parsed)

    def test_parse_case_object_returns_typed_custom_object(self):
        raw = _load_fixture("unidentified_full_case_response_alt.json")

        parsed_obj = self.parser.parse_case_object(raw, "Unidentified Persons")

        self.assertIsInstance(parsed_obj, ParsedCase)
        self.assertEqual(parsed_obj.breakdown.identifiers.case_number, "86-0099")
        self.assertEqual(parsed_obj.breakdown.physical_description.eye_color, "Brown")
        self.assertEqual(parsed_obj.breakdown.physical_description.hair_color, "Black")
        self.assertEqual(parsed_obj.breakdown.clothing_and_accessories.count, 2)
        self.assertEqual(parsed_obj.breakdown.media.image_count, 3)
        self.assertEqual(len(parsed_obj.breakdown.investigating_agencies), 2)


class CaseParserFixtureTests(unittest.TestCase):
    """Parse every fixture case and verify each parsed field."""

    def setUp(self):
        self.parser = CaseParser()

    def test_fixture_163354_parses_every_field(self):
        raw = _load_fixture("unidentified_full_case_response.json")
        parsed = self.parser.parse_case(raw, "Unidentified Persons")
        self.assertEqual(
            {k: v for k, v in parsed["Breakdown"].items() if k != "Top Level Keys"},
            _expected_163354(),
        )

    def test_fixture_163353_parses_every_field(self):
        raw = _load_fixture("unidentified_full_case_response_alt.json")
        parsed = self.parser.parse_case(raw, "Unidentified Persons")
        self.assertEqual(
            {k: v for k, v in parsed["Breakdown"].items() if k != "Top Level Keys"},
            _expected_163353(raw),
        )

    def test_missing_person_fixture_parses_key_fields(self):
        raw = _load_fixture("missing_full_case_response.json")
        parsed = self.parser.parse_case(raw, "Missing Persons")
        b = parsed["Breakdown"]

        # The standalone ID and NamUs Number were removed as duplicates; the ID
        # is still carried by the Case Link and the raw top-level id.
        self.assertNotIn("ID", b["Identifiers"])
        self.assertNotIn("NamUs Number", b["Identifiers"])
        self.assertEqual(parsed["id"], 163404)
        self.assertNotIn("Formatted ID", b["Identifiers"])
        self.assertEqual(b["Identifiers"]["Case Set"], "Missing Persons")

        self.assertEqual(b["Demographics"]["Name"], "IRIE SAWYER HEINES")
        self.assertEqual(b["Demographics"]["Sex"], "Female")
        self.assertEqual(b["Demographics"]["Ethnicities"][0]["Name"], "White / Caucasian")

        # Missing cases use the known age window, not an estimate.
        # Age when she went missing and her age now are kept separately.
        self.assertEqual(b["Age"]["When Missing"], {"Min": 16, "Max": 16})
        self.assertEqual(b["Age"]["Now"], {"Min": 16, "Max": 16})
        # No birth date on file, so project it: aged 16 on 2026-10-03 means born
        # 2026 - 16 - 1 = 2009 through 2026 - 16 = 2010.
        self.assertEqual(b["Age"]["Projected Birth Years"], {"Min": 2009, "Max": 2010})

        physical = b["Physical Description"]
        self.assertEqual(physical["Height Min Inches"], 69)
        self.assertEqual(physical["Weight Min Pounds"], 120)
        self.assertEqual(physical["Eye Color"], "Blue")
        self.assertEqual(physical["Hair Color"], "Other")
        # Missing payloads call this headHairDescription.
        self.assertEqual(physical["Head Hair"], "HAIR IS BLACK, BLONDE, AND PINK")

        self.assertEqual(b["Clothing and Accessories"]["Count"], 1)
        self.assertEqual(b["Clothing and Accessories"]["Items"][0]["Category"], "Clothing")
        self.assertEqual(parsed["Physical Features Summary"], "Tattoo")

        # Missing payloads put the location and last contact date under sighting.
        circumstances = b["Circumstances"]
        self.assertEqual(circumstances["Date Last Contact"], "2026-10-03")
        self.assertEqual(circumstances["City"], "Yulee")
        self.assertEqual(circumstances["State"], "FL")
        self.assertEqual(circumstances["Zip"], "32097")

        self.assertEqual(parsed["Investigating Agency Summary"], "Nassau County Sheriff's Office")
        # 163404 ships images: [] and defaultImage: null, so it has no real photo;
        # its default-image pointer only resolves to a placeholder.
        self.assertFalse(b["Media"]["Has Photo"])

    def test_investigating_agencies_are_typed_models(self):
        raw = _load_fixture("unidentified_full_case_response_alt.json")
        agencies = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.investigating_agencies

        self.assertEqual(len(agencies), 2)
        for agency in agencies:
            self.assertIsInstance(agency, InvestigatingAgency)
            self.assertIsInstance(agency.state, NamedValue)
            self.assertIsInstance(agency.county, NamedValue)
            self.assertIsInstance(agency.selection, AgencySelection)
            self.assertIsInstance(agency.selection.agency, AgencyDetails)
            self.assertIsInstance(agency.selection.agency.agency_type, NamedValue)

        coroner = agencies[0]
        self.assertEqual(coroner.name, "Richland County Coroner's Office")
        self.assertEqual(coroner.state.localized_name, "SC")
        self.assertEqual(coroner.county.localized_name, "Richland")
        self.assertEqual(coroner.selection.agency.agency_type.name, "Coroner")
        self.assertEqual(coroner.selection.agency.jurisdiction.name, "County")
        self.assertEqual(coroner.selection.agency.phone, "8035761799")
        self.assertTrue(coroner.selection.agency.approved)

        # The source's stateDisplayName and countyDisplayName are not stored twice.
        self.assertFalse(hasattr(coroner, "state_display_name"))
        self.assertFalse(hasattr(coroner, "county_display_name"))


class CaseParserAgeTests(unittest.TestCase):
    def setUp(self):
        self.parser = CaseParser()

    def _age(self, raw: dict, case_set: str) -> dict:
        return self.parser.parse_case(raw, case_set)["Breakdown"]["Age"]

    def test_missing_keeps_age_when_missing_and_age_now_apart(self):
        age = self._age(
            {
                "subjectIdentification": {
                    "computedMissingMinAge": 12,
                    "computedMissingMaxAge": 13,
                    "currentMinAge": 16,
                    "currentMaxAge": 17,
                }
            },
            "Missing Persons",
        )
        self.assertEqual(age["When Missing"], {"Min": 12, "Max": 13})
        self.assertEqual(age["Now"], {"Min": 16, "Max": 17})

    def test_missing_age_zero_is_kept(self):
        age = self._age(
            {
                "subjectIdentification": {
                    "computedMissingMinAge": 0,
                    "computedMissingMaxAge": 0,
                    "currentMinAge": 2,
                    "currentMaxAge": 2,
                }
            },
            "Missing Persons",
        )
        self.assertEqual(age["When Missing"], {"Min": 0, "Max": 0})
        self.assertEqual(age["Now"], {"Min": 2, "Max": 2})

    def test_missing_single_bound_fills_the_other(self):
        age = self._age({"subjectIdentification": {"computedMissingMinAge": 14}}, "Missing Persons")
        self.assertEqual(age["When Missing"], {"Min": 14, "Max": 14})
        self.assertEqual(age["Now"], {"Min": None, "Max": None})

    def test_missing_with_no_age_data_is_empty(self):
        age = self._age({}, "Missing Persons")
        for key in ("When Missing", "Now", "Projected Birth Years"):
            self.assertEqual(age[key], {"Min": None, "Max": None})

    def test_unidentified_projects_birth_years_from_age_and_date_found(self):
        # Age 30 on 1986-03-04 means born 1955-03-05 through 1956-03-04, so a
        # 25 to 35 estimate gives 1986 - 35 - 1 = 1950 through 1986 - 25 = 1961.
        age = self._age(
            {
                "subjectDescription": {"estimatedAgeFrom": 25, "estimatedAgeTo": 35},
                "circumstances": {"dateFound": "1986-03-04"},
            },
            "Unidentified Persons",
        )
        self.assertEqual(age["Projected Birth Years"], {"Min": 1950, "Max": 1961})
        self.assertEqual(age["Estimated Age At Death"], {"Min": 25, "Max": 35})
        self.assertEqual(age["When Missing"], {"Min": None, "Max": None})
        self.assertEqual(age["Now"], {"Min": None, "Max": None})

    def test_unidentified_single_estimate_bound_leaves_the_other_side_open(self):
        """"At least 40" in 2000 means born 1960 or earlier, not 1959-1960.

        Filling both bounds from one known age would assert a precision the data
        does not have and could false-unmatch an older person.
        """
        age = self._age(
            {
                "subjectDescription": {"estimatedAgeFrom": 40},
                "circumstances": {"dateFound": "2000-01-01"},
            },
            "Unidentified Persons",
        )
        self.assertEqual(age["Projected Birth Years"], {"Min": None, "Max": 1960})

    def test_unidentified_age_zero_still_projects(self):
        age = self._age(
            {
                "subjectDescription": {"estimatedAgeFrom": 0, "estimatedAgeTo": 0},
                "circumstances": {"dateFound": "2000-01-01"},
            },
            "Unidentified Persons",
        )
        self.assertEqual(age["Projected Birth Years"], {"Min": 1999, "Max": 2000})

    def test_unidentified_without_date_found_has_no_projection(self):
        age = self._age(
            {"subjectDescription": {"estimatedAgeFrom": 25, "estimatedAgeTo": 35}},
            "Unidentified Persons",
        )
        self.assertEqual(age["Projected Birth Years"], {"Min": None, "Max": None})

    def test_unidentified_with_unreadable_date_found_has_no_projection(self):
        age = self._age(
            {
                "subjectDescription": {"estimatedAgeFrom": 25, "estimatedAgeTo": 35},
                "circumstances": {"dateFound": "unknown"},
            },
            "Unidentified Persons",
        )
        self.assertEqual(age["Projected Birth Years"], {"Min": None, "Max": None})

    def test_unidentified_without_numeric_age_has_no_projection(self):
        age = self._age({"circumstances": {"dateFound": "1986-03-04"}}, "Unidentified Persons")
        self.assertEqual(age["Projected Birth Years"], {"Min": None, "Max": None})

    def test_missing_birth_date_gives_exact_birth_year(self):
        raw = {
            "subjectIdentification": {
                "dateOfBirth": "2010-05-17",
                "computedMissingMinAge": 15,
                "computedMissingMaxAge": 16,
            },
            "sighting": {"date": "2026-10-03"},
        }
        # The exact birth date wins over projecting from the age.
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": 2010, "Max": 2010})

    def test_missing_computed_birth_date_is_used(self):
        raw = {"subjectIdentification": {"computedDateOfBirth": "1999-01-02"}}
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": 1999, "Max": 1999})

    def test_missing_year_of_birth_is_used(self):
        raw = {"subjectIdentification": {"yearOfBirth": 1985}}
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": 1985, "Max": 1985})

    def test_missing_projects_from_age_when_missing_and_sighting_date(self):
        raw = {
            "subjectIdentification": {"computedMissingMinAge": 15, "computedMissingMaxAge": 16},
            "sighting": {"date": "2020-06-01"},
        }
        # 2020 - 16 - 1 = 2003 through 2020 - 15 = 2005.
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": 2003, "Max": 2005})

    def test_missing_projection_prefers_date_of_last_contact(self):
        raw = {
            "subjectIdentification": {"computedMissingMinAge": 10, "computedMissingMaxAge": 10},
            "circumstances": {"dateOfLastContact": "2015-03-03"},
            "sighting": {"date": "2020-06-01"},
        }
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": 2004, "Max": 2005})

    def test_missing_without_any_date_has_no_projection(self):
        raw = {"subjectIdentification": {"computedMissingMinAge": 15, "computedMissingMaxAge": 16}}
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": None, "Max": None})

    def test_missing_without_birth_date_or_age_has_no_projection(self):
        raw = {"sighting": {"date": "2020-06-01"}}
        self.assertEqual(self._age(raw, "Missing Persons")["Projected Birth Years"], {"Min": None, "Max": None})

    def test_year_of_death_sentinel_zero_is_dropped(self):
        # Case 2009's raw shape: From=0 is a sentinel, not a year, so it is
        # dropped and the lone sent year shows bare. The missing lower bound
        # stays null in the JSON and open (unbounded downward) for matching.
        age = self.parser.parse_case_object(
            {
                "subjectDescription": {"estimatedYearOfDeathFrom": 0, "estimatedYearOfDeathTo": 2004},
                "circumstances": {"dateFound": "2004-07-20"},
            },
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": None, "Max": 2004})
        self.assertEqual(age.estimated_year_of_death.range_text, "2004")
        self.assertTrue(age.estimated_year_of_death.overlaps(ValueRange(1965, 1965)))

    def test_year_of_death_all_sentinel_is_omitted(self):
        age = self._age(
            {"subjectDescription": {"estimatedYearOfDeathFrom": 0, "estimatedYearOfDeathTo": 0}},
            "Unidentified Persons",
        )
        self.assertNotIn("Estimated Year of Death", age)

    def test_year_of_birth_sentinel_is_dropped(self):
        age = self.parser.parse_case_object(
            {"subjectDescription": {"estimatedYearOfBirthFrom": 0, "estimatedYearOfBirthTo": 1950}},
            "Unidentified Persons",
        ).breakdown.age

        # Same rule for the birth-year bounds feeding Projected Birth Years:
        # the sentinel is dropped and the lone sent bound stays open for matching.
        self.assertEqual(age.projected_birth_years.to_dict(), {"Min": None, "Max": 1950})
        self.assertTrue(age.projected_birth_years.overlaps(ValueRange(1948, 1952)))

    def test_lone_death_year_shows_as_sent(self):
        # Case 629's shape: From=1970 with no To. Only the sent year is shown;
        # the missing bound stays null in the JSON and open (unbounded upward)
        # for matching, so nothing is invented.
        age = self.parser.parse_case_object(
            {"subjectDescription": {"estimatedYearOfDeathFrom": 1970}},
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": 1970, "Max": None})
        self.assertEqual(age.estimated_year_of_death.range_text, "1970")
        self.assertTrue(age.estimated_year_of_death.overlaps(ValueRange(2010, 2012)))
        self.assertFalse(age.estimated_year_of_death.overlaps(ValueRange(1965, 1965)))

    def test_lone_birth_year_stays_open(self):
        # Birth years keep open ends: a lone lower bound means "that year or
        # later", which is how overlap treats it.
        age = self.parser.parse_case_object(
            {"subjectDescription": {"estimatedYearOfBirthFrom": 1920}},
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.projected_birth_years.to_dict(), {"Min": 1920, "Max": None})
        self.assertEqual(age.projected_birth_years.range_text, "1920")
        self.assertTrue(age.projected_birth_years.overlaps(ValueRange(1930, 1940)))

    def test_death_year_derived_from_date_found_when_no_bounds_sent(self):
        # Case 388's shape: no year-of-death bounds and no PMI, found 1979-05-21.
        # The found year is the derived upper bound, open below.
        age = self.parser.parse_case_object(
            {
                "subjectDescription": {"estimatedAgeFrom": 26, "estimatedAgeTo": 30},
                "circumstances": {"dateFound": "1979-05-21"},
            },
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": None, "Max": 1979})
        self.assertEqual(age.estimated_year_of_death.range_text, "1979")

    def test_death_year_derived_from_postmortem_interval(self):
        # Found 2004-07-20 with a 1-day PMI: death is estimated 2004-07-19.
        age = self.parser.parse_case_object(
            {
                "subjectDescription": {
                    "estimatedPostmortemInterval": 1,
                    "estimatedPostmortemIntervalUnit": {"name": "Days"},
                },
                "circumstances": {"dateFound": "2004-07-20"},
            },
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": None, "Max": 2004})

    def test_postmortem_interval_derivation_crosses_year_boundary(self):
        # Found 2007-03-01 with a 4-month PMI: death is 2006-11-01, so the
        # derived year is 2006, not the found year.
        age = self.parser.parse_case_object(
            {
                "subjectDescription": {
                    "estimatedPostmortemInterval": 4,
                    "estimatedPostmortemIntervalUnit": {"name": "Months"},
                },
                "circumstances": {"dateFound": "2007-03-01"},
            },
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": None, "Max": 2006})

    def test_sent_death_years_beat_derivation(self):
        # Derivation only fills a year of death NamUs sent no bounds for; the
        # sent 1988 upper bound wins over the 2004 found year.
        age = self.parser.parse_case_object(
            {
                "subjectDescription": {
                    "estimatedYearOfDeathFrom": 0,
                    "estimatedYearOfDeathTo": 1988,
                    "estimatedPostmortemInterval": 1,
                    "estimatedPostmortemIntervalUnit": {"name": "Days"},
                },
                "circumstances": {"dateFound": "2004-07-20"},
            },
            "Unidentified Persons",
        ).breakdown.age

        self.assertEqual(age.estimated_year_of_death.to_dict(), {"Min": None, "Max": 1988})

    def test_no_derivation_without_date_found(self):
        age = self._age(
            {"subjectDescription": {"estimatedPostmortemInterval": 1}},
            "Unidentified Persons",
        )
        self.assertNotIn("Estimated Year of Death", age)


class CaseParserModelExpansionTests(unittest.TestCase):
    """Fields that used to be dropped or counted only now parse into models."""

    def setUp(self):
        self.parser = CaseParser()

    def test_vehicles_parse_into_models(self):
        raw = {
            "vehicles": [
                {
                    "id": 7,
                    "vehicleMake": "Honda",
                    "vehicleModel": "Accord",
                    "vehicleColor": "Blue",
                    "comment": "Missing with the person",
                }
            ]
        }
        parsed = self.parser.parse_case(raw, "Missing Persons")
        breakdown = parsed["Breakdown"]

        self.assertEqual(
            breakdown["Vehicles"],
            {
                "Count": 1,
                "Items": [
                    {
                        "Make": "Honda",
                        "Model": "Accord",
                        "Color": "Blue",
                        "Comment": "Missing with the person",
                    }
                ],
            },
        )
        self.assertNotIn("vehicles", parsed)

    def test_details_of_recovery_parse_into_model(self):
        raw = {
            "detailsOfRecovery": {
                "id": 56318,
                "allPartsRecovered": True,
                "conditionOfRemains": {
                    "id": 3,
                    "name": "Not recognizable - Decomposing/putrefaction",
                    "localizedName": "Not recognizable - Decomposing/putrefaction",
                },
                "handsNotRecovered": False,
            }
        }
        parsed_obj = self.parser.parse_case_object(raw, "Unidentified Persons")
        recovery = parsed_obj.breakdown.recovery_details

        self.assertIsInstance(recovery.condition_of_remains, NamedValue)
        self.assertEqual(recovery.condition_of_remains.name, "Not recognizable - Decomposing/putrefaction")
        self.assertIs(recovery.all_parts_recovered, True)
        self.assertIs(recovery.hands_not_recovered, False)
        self.assertIsNone(recovery.limbs_not_recovered)
        self.assertTrue(recovery.is_known)

        parsed = self.parser.parse_case(raw, "Unidentified Persons")
        self.assertNotIn("detailsOfRecovery", parsed)

    def test_missing_case_without_recovery_details_stays_empty(self):
        parsed_obj = self.parser.parse_case_object({}, "Missing Persons")
        self.assertFalse(parsed_obj.breakdown.recovery_details.is_known)

    def test_geolocation_parses_from_sighting_for_missing_cases(self):
        raw = {
            "sighting": {
                "publicGeolocation": {
                    "coordinates": {"lat": 30.6319034, "lon": -81.6064866},
                    "formattedAddress": "Yulee, FL, USA",
                }
            }
        }
        geo = self.parser.parse_case_object(raw, "Missing Persons").breakdown.circumstances.geolocation

        self.assertEqual(geo.latitude, 30.6319034)
        self.assertEqual(geo.longitude, -81.6064866)
        self.assertEqual(geo.formatted_address, "Yulee, FL, USA")

    def test_geolocation_parses_from_circumstances_for_unidentified_cases(self):
        raw = {
            "circumstances": {
                "publicGeolocation": {
                    "coordinates": {"lat": 33.9873389, "lon": -81.0368211},
                    "formattedAddress": "Columbia, SC 29201, USA",
                },
                "gpsCoordinates": "34.0N, 81.0W",
                "foundOnTribalLand": {"name": "No"},
            }
        }
        circumstances = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.circumstances

        self.assertEqual(circumstances.geolocation.formatted_address, "Columbia, SC 29201, USA")
        self.assertEqual(circumstances.gps_coordinates, "34.0N, 81.0W")
        self.assertEqual(circumstances.found_on_tribal_land, "No")

    def test_tribal_land_flags_parse_from_sighting(self):
        raw = {
            "sighting": {
                "missingFromTribalLand": {"name": "Yes"},
                "primaryResidenceOnTribalLand": {"name": "No"},
            }
        }
        circumstances = self.parser.parse_case_object(raw, "Missing Persons").breakdown.circumstances

        self.assertEqual(circumstances.missing_from_tribal_land, "Yes")
        self.assertEqual(circumstances.primary_residence_on_tribal_land, "No")

    def test_unidentified_estimates_parse(self):
        raw = {
            "subjectDescription": {
                "estimatedYearOfBirthFrom": 1990,
                "estimatedYearOfBirthTo": 1995,
                "estimatedYearOfDeathFrom": 2020,
                "estimatedYearOfDeathTo": 2022,
                "estimatedAgeGroup": {"name": "Adult - Pre 40"},
                "estimatedPostmortemInterval": 6,
                "estimatedPostmortemIntervalUnit": {"name": "Months"},
                "heightCertainty": {"name": "Estimated"},
                "weightCertainty": {"name": "Exact"},
            }
        }
        age = self.parser.parse_case(raw, "Unidentified Persons")["Breakdown"]["Age"]

        # estimatedYearOfBirth* is merged into the single Projected Birth Years range.
        self.assertEqual(age["Projected Birth Years"], {"Min": 1990, "Max": 1995})
        self.assertEqual(age["Estimated Year of Death"], {"Min": 2020, "Max": 2022})
        # No numeric age range in this payload, so the group is the fallback value.
        self.assertEqual(age["Estimated Age At Death"], "Adult - Pre 40")
        self.assertEqual(age["Postmortem Interval"], 6)
        self.assertEqual(age["Postmortem Interval Unit"], "Months")

    def test_postmortem_interval_text(self):
        age = self.parser.parse_case_object(
            {"subjectDescription": {"estimatedPostmortemInterval": 6, "estimatedPostmortemIntervalUnit": {"name": "Months"}}},
            "Unidentified Persons",
        ).breakdown.age
        self.assertEqual(age.postmortem_interval_text, "6 Months")

        unknown = self.parser.parse_case_object({}, "Missing Persons").breakdown.age
        self.assertEqual(unknown.postmortem_interval_text, "")

    def test_estimates_omitted_from_json_when_unknown(self):
        age = self.parser.parse_case({}, "Missing Persons")["Breakdown"]["Age"]
        self.assertEqual(
            set(age),
            {"When Missing", "Now", "Projected Birth Years", "Time Frames"},
        )
        # An empty case still resolves, it just resolves to nothing.
        self.assertEqual(age["Time Frames"]["Birth Years"]["Confidence"], "unknown")

    def test_nicknames_and_ethnicities_parse(self):
        raw = {
            "subjectIdentification": {"nicknames": ["John", "Jay"]},
            "subjectDescription": {
                "ethnicities": [
                    {"id": 1, "name": "White / Caucasian", "localizedName": "White / Caucasian"},
                ]
            },
        }
        demographics = self.parser.parse_case_object(raw, "Missing Persons").breakdown.demographics

        self.assertEqual(demographics.nicknames, ["John", "Jay"])
        self.assertIsInstance(demographics.ethnicities[0], NamedValue)
        self.assertEqual(demographics.ethnicities[0].name, "White / Caucasian")

    def test_eye_and_facial_hair_descriptions_parse(self):
        raw = {
            "physicalDescription": {
                "eyeDescription": "Heterochromia",
                "facialHairDescription": "Full beard",
            }
        }
        physical = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.physical_description

        self.assertEqual(physical.eye_description, "Heterochromia")
        self.assertEqual(physical.facial_hair, "Full beard")

    def test_images_parse_into_models_and_raw_blob_is_pruned(self):
        raw = {
            "images": [
                {
                    "id": 138079,
                    "caption": "facial photo",
                    "isPublic": True,
                    "category": {"id": 1, "name": "FacialCaseId", "localizedName": "Facial/case ID"},
                    "hrefDownload": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/163353/Images/124769/Download",
                    "files": {"original": {"storageKey": "abc"}},
                }
            ]
        }
        parsed_obj = self.parser.parse_case_object(raw, "Unidentified Persons")
        image = parsed_obj.breakdown.media.images[0]

        self.assertEqual(image.id, 138079)
        self.assertEqual(image.caption, "facial photo")
        self.assertIsInstance(image.category, NamedValue)
        self.assertIs(image.is_public, True)
        self.assertTrue(image.href_download.endswith("/Download"))

        parsed = self.parser.parse_case(raw, "Unidentified Persons")
        self.assertNotIn("images", parsed)
        # Photo presence keys off the raw resolved images list, not the pruned output.
        self.assertTrue(parsed["Breakdown"]["Media"]["Has Photo"])

    def test_agency_contact_and_email_parse(self):
        raw = {
            "investigatingAgencies": [
                {
                    "name": "Agency One",
                    "selection": {
                        "id": 65027,
                        "agency": {"id": 43363, "name": "Agency One", "email": "tips@agency.gov"},
                        "contact": {
                            "id": 900,
                            "firstName": "Case",
                            "lastName": "Worker",
                            "jobTitle": "Detective",
                            "role": "Primary",
                        },
                    },
                }
            ]
        }
        agency = self.parser.parse_case_object(raw, "Missing Persons").breakdown.investigating_agencies[0]

        self.assertEqual(agency.selection.agency.email, "tips@agency.gov")
        contact = agency.selection.contact
        self.assertIsInstance(contact, AgencyContact)
        self.assertEqual(contact.first_name, "Case")
        self.assertEqual(contact.last_name, "Worker")
        self.assertEqual(contact.job_title, "Detective")
        self.assertEqual(contact.role, "Primary")

    def test_clothing_location_parses(self):
        raw = {
            "clothingAndAccessoriesArticles": [
                {
                    "article": {"name": "Clothing"},
                    "description": "Green jacket",
                    "location": {"id": 2, "name": "Near the Body", "localizedName": "Near the Body"},
                }
            ]
        }
        item = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.clothing_and_accessories.items[0]

        self.assertEqual(item.location, "Near the Body")

    def test_agency_qa_reviewed_date_parses(self):
        raw = {"circumstances": {"agencyQAReviewed": "2008-03-08"}}
        circumstances = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.circumstances

        self.assertEqual(circumstances.agency_qa_reviewed, "2008-03-08")

    def test_agency_street2_parses(self):
        raw = {
            "investigatingAgencies": [
                {
                    "name": "Agency One",
                    "selection": {
                        "agency": {"name": "Agency One", "street1": "1 Main St", "street2": "Suite 4"},
                    },
                }
            ]
        }
        agency = self.parser.parse_case_object(raw, "Missing Persons").breakdown.investigating_agencies[0]

        self.assertEqual(agency.selection.agency.street2, "Suite 4")

    def test_default_image_urls_omitted_when_only_pointers_present(self):
        # NamUs always ships the default-image pointer URLs, but for a case with
        # no resolved images (the shape of 413 and 897) they resolve to a
        # placeholder, so that is not a photo and the URLs are left out.
        raw = {
            "images": [],
            "hrefDefaultImageThumbnail": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/413/Images/Default/Thumbnail",
            "hrefDefaultImagePoster": "/api/CaseSets/NamUs/UnidentifiedPersons/Cases/413/Images/Default/Poster",
        }
        media = self.parser.parse_case_object(raw, "Unidentified Persons").breakdown.media
        output = self.parser.parse_case(raw, "Unidentified Persons")["Breakdown"]["Media"]

        self.assertFalse(media.has_photo)
        self.assertEqual(media.image_count, 0)
        self.assertIsNone(output["Default Image Thumbnail"])
        self.assertIsNone(output["Default Image Poster"])


class HasCasePhotoTests(unittest.TestCase):
    """Photo presence comes from resolved image content, not the pointer URLs."""

    def _case(self, **overrides) -> dict:
        case = {
            "images": [],
            "defaultImage": {},
            "hrefDefaultImageThumbnail": "",
            "hrefDefaultImagePoster": "",
        }
        case.update(overrides)
        return case

    def test_true_when_images_present(self):
        self.assertTrue(has_case_photo(self._case(images=[{"id": 10}])))

    def test_true_when_default_image_present(self):
        self.assertTrue(has_case_photo(self._case(defaultImage={"id": 99})))

    def test_false_when_only_default_image_urls_are_present(self):
        # The pointer URLs ship on every case and resolve to a placeholder when
        # there is no photo, so their presence alone is not evidence of one.
        self.assertFalse(has_case_photo(self._case(hrefDefaultImageThumbnail="/api/.../Thumbnail")))
        self.assertFalse(has_case_photo(self._case(hrefDefaultImagePoster="/api/.../Poster")))


class ParseCaseSetTests(unittest.TestCase):
    def test_does_not_mutate_input_payload(self):
        row = {
            "id": 1,
            "physicalDescription": {"eyeColor": {"name": "Brown"}},
            "investigatingAgencies": [{"name": "Agency One"}],
        }
        payload = {"cases": [row]}

        parsed = orchestrator.parse_case_set("Missing Persons", payload)

        self.assertIsInstance(parsed[0], ParsedCase)
        self.assertEqual(parsed[0].breakdown.identifiers.case_set, "Missing Persons")
        self.assertEqual(parsed[0].breakdown.eye_color, "Brown")
        # The raw payload keeps its original shape.
        self.assertNotIn("Case Set", row)
        self.assertIn("physicalDescription", row)
        self.assertIn("investigatingAgencies", row)

    def test_missing_cases_key_returns_empty_list(self):
        self.assertEqual(orchestrator.parse_case_set("Missing Persons", {}), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)