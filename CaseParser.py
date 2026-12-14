"""
CaseParser.py

Reusable case parser for Missing Persons and Unidentified Persons full payloads.
Builds typed CaseModels objects, then serializes them for dict based callers.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set

from CaseModels import (
    AgencyContact,
    AgencyDetails,
    AgencySelection,
    CaseAge,
    CaseBreakdown,
    CaseCircumstances,
    CaseDemographics,
    CaseGeolocation,
    CaseIdentifiers,
    CaseImage,
    CaseMedia,
    CasePhysicalDescription,
    CaseVehicle,
    ClothingAndAccessories,
    ClothingItem,
    InvestigatingAgency,
    NamedValue,
    ParsedCase,
    PhysicalFeatureItem,
    PhysicalFeatures,
    RecoveryDetails,
    ValueRange,
)

# Keys tried, in order, to turn a NamUs lookup object ({"name": ...}) into text.
_NAME_KEYS = ("displayName", "name", "label", "value", "description")


def has_case_photo(case: Dict[str, Any]) -> bool:
    """Return True when the case has a real photo.

    A real photo is indicated by a non-empty ``images`` list or a populated
    ``defaultImage`` object. The ``hrefDefaultImageThumbnail`` /
    ``hrefDefaultImagePoster`` pointers are deliberately NOT used: NamUs ships
    them on every case, and for a photo-less case the pointer serves a small
    placeholder PNG rather than a photo (verified against live cases, including
    unidentified 413 and missing 163404, whose thumbnails are placeholders while
    every photo-bearing case has resolved ``images``).
    """
    images = case.get("images")
    if isinstance(images, list) and len(images) > 0:
        return True

    default_image = case.get("defaultImage")
    return isinstance(default_image, dict) and len(default_image) > 0


class CaseParser:
    """Parse a NamUs full case payload into typed models and flattened fields."""

    PRUNED_PARSED_BLOBS: Set[str] = {
        "caseIdentification",
        "subjectIdentification",
        "subjectDescription",
        "physicalDescription",
        "physicalFeatureDescriptions",
        "clothingAndAccessoriesArticles",
        "investigatingAgencies",
        "circumstances",
        "sighting",
        "vehicles",
        "detailsOfRecovery",
        "images",
    }

    def parse_case_object(self, case: Dict[str, Any], case_set: str) -> ParsedCase:
        """Return a typed parsed object for one case."""
        case_data = dict(case)
        return ParsedCase(raw_case=case_data, breakdown=self._build_breakdown(case_data, case_set))

    def parse_case(self, case: Dict[str, Any], case_set: str) -> Dict[str, Any]:
        """Return a serialized parsed case for dict based callers."""
        return self.parse_case_object(case, case_set).to_output_dict(self.PRUNED_PARSED_BLOBS)

    def parse_case_objects(self, cases: List[Dict[str, Any]], case_set: str) -> List[ParsedCase]:
        """Tag each raw case with its case set and parse it, leaving the inputs untouched."""
        return [self.parse_case_object({**case, "Case Set": case_set}, case_set) for case in cases]

    def parse_cases(self, cases: List[Dict[str, Any]], case_set: str) -> List[Dict[str, Any]]:
        """Like parse_case_objects, but returns serialized dicts."""
        return [
            parsed.to_output_dict(self.PRUNED_PARSED_BLOBS)
            for parsed in self.parse_case_objects(cases, case_set)
        ]

    # ------------------------------------------------------------------
    # Value helpers
    # ------------------------------------------------------------------
    @staticmethod
    def section(case: Dict[str, Any], key: str) -> Dict[str, Any]:
        """Return a nested object, or an empty dict when missing."""
        value = case.get(key)
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _dict_items(case: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
        """Return the dict entries of a list field, or an empty list when missing."""
        return [item for item in case.get(key) or [] if isinstance(item, dict)]

    @staticmethod
    def _count(case: Dict[str, Any], key: str) -> int:
        value = case.get(key)
        return len(value) if isinstance(value, list) else 0

    @staticmethod
    def _text(value: Any) -> str:
        """Turn a string, number, or NamUs lookup object into stripped text."""
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, (bool, int, float)):
            return str(value)
        if isinstance(value, dict):
            for key in _NAME_KEYS:
                v = value.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
        return ""

    def _first_text(self, *values: Any) -> str:
        return next((text for text in map(self._text, values) if text), "")

    @staticmethod
    def _text_list(value: Any) -> List[str]:
        """Normalize a string or list of strings/lookup objects to text."""
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [text for text in map(CaseParser._text, value) if text]
        return []

    def _named_values(self, value: Any) -> List[NamedValue]:
        """Turn a list of NamUs lookup objects into NamedValue models."""
        return [
            named
            for named in (self._build_named_value(item) for item in value or [])
            if named is not None
        ]

    def _pick(self, source: Dict[str, Any], *keys: str) -> str:
        """First non-empty text among the given keys of ``source``."""
        return self._first_text(*(source.get(key) for key in keys))

    @staticmethod
    def _to_int(value: Any) -> Optional[int]:
        try:
            return None if value in (None, "") else int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_year(value: Any) -> Optional[int]:
        """Year bound with the NamUs sentinel cleaned.

        NamUs stores 0 for an unknown year bound (6 of 40 live cases carried
        estimatedYearOfDeathFrom=0 with the other bound equal to the year the
        remains were found), and 0 is not a real year, so it becomes unknown.
        """
        year = CaseParser._to_int(value)
        return year if year is not None and year > 0 else None

    def _year_range(self, from_value: Any, to_value: Any) -> ValueRange:
        """A year range carrying exactly what NamUs sent.

        Eleanor's rule (2026-12-05, "only sent years"): sentinel 0s are dropped
        and nothing is invented, so there is no floor year, no found-year cap,
        and no bound flipping. A lone known year stays an open range for matching
        (`overlaps` treats the unknown side as unbounded) while the JSON keeps the
        missing bound null, and the report shows the bare sent year. Two unknown
        bounds give an empty range that is omitted rather than inventing a year.
        """
        return ValueRange(
            self._to_year(from_value),
            self._to_year(to_value),
        )

    def _derived_death_year(self, desc: Dict[str, Any], date_found: Any) -> ValueRange:
        """Estimate a year of death from the PMI and the date found.

        Used only when NamUs sent no year-of-death bound at all (Eleanor's rule,
        2026-12-05: "has no death date year, use Postmortem Interval and Date
        Found when applicable"). With a PMI in a known unit (live data shows
        Years, Months, Weeks, Days), death is estimated as the date found minus
        the interval; otherwise the year found is the upper bound, matching
        NamUs's own habit of setting the year-of-death bound to the found year.
        The lower bound stays open (null) so matching can never false-unmatch an
        earlier death year, and without a date found there is nothing to derive.
        """
        found = self._parse_date(date_found)
        if found is None:
            return ValueRange()

        amount = self._to_int(desc.get("estimatedPostmortemInterval"))
        unit = self._text(desc.get("estimatedPostmortemIntervalUnit")).lower()
        death = found
        if amount is not None and amount >= 0:
            if unit.startswith("year"):
                death = self._shift_years(found, -amount)
            elif unit.startswith("month"):
                death = self._shift_months(found, -amount)
            elif unit.startswith("week"):
                death = found - timedelta(weeks=amount)
            elif unit.startswith("day"):
                death = found - timedelta(days=amount)
            elif unit.startswith("hour"):
                death = found - timedelta(hours=amount)
        return ValueRange(None, death.year)

    @staticmethod
    def _parse_date(value: Any) -> Optional[date]:
        """ISO date like "1979-05-21" (a time part is ignored), or None."""
        if not isinstance(value, str):
            return None
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None

    @staticmethod
    def _shift_months(on: date, months: int) -> date:
        total = on.year * 12 + (on.month - 1) + months
        year, month0 = divmod(total, 12)
        month = month0 + 1
        day = min(on.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)

    @staticmethod
    def _shift_years(on: date, years: int) -> date:
        try:
            return on.replace(year=on.year + years)
        except ValueError:  # Feb 29 landing on a non-leap year
            return on.replace(year=on.year + years, day=28)

    def _first_int(self, *values: Any) -> Optional[int]:
        """Integer form of ``a or b or c`` over the given values."""
        chosen = None
        for value in values:
            chosen = value
            if value:
                break
        return self._to_int(chosen)

    def _address(self, case: Dict[str, Any]) -> Dict[str, Any]:
        circumstances_address = self.section(self.section(case, "circumstances"), "address")
        return circumstances_address or self.section(self.section(case, "sighting"), "address")

    # ------------------------------------------------------------------
    # Section builders
    # ------------------------------------------------------------------
    def _build_identifier_block(self, case: Dict[str, Any]) -> CaseIdentifiers:
        ident = self.section(case, "caseIdentification")
        return CaseIdentifiers(
            case_number=ident.get("caseNumber") or case.get("caseNumber"),
            ncmec_number=ident.get("ncmecNumber"),
            agency_case_number=ident.get("agencyCaseNumber"),
            case_set=case.get("Case Set"),
            case_link=case.get("Case Link"),
            case_resolved=bool(case.get("caseIsResolved", False)),
        )

    def _build_demographics_block(self, case: Dict[str, Any]) -> CaseDemographics:
        desc = self.section(case, "subjectDescription")
        ident = self.section(case, "subjectIdentification")

        def either(key: str) -> str:
            return self._first_text(desc.get(key), ident.get(key))

        first, middle, last = (self._pick(ident, k) for k in ("firstName", "middleName", "lastName"))
        return CaseDemographics(
            first_name=first,
            middle_name=middle,
            last_name=last,
            date_of_birth=ident.get("computedDateOfBirth") or ident.get("dateOfBirth"),
            year_of_birth=self._to_int(ident.get("yearOfBirth")),
            sex=either("sex"),
            gender=either("gender"),
            primary_race=either("primaryRace"),
            nicknames=self._text_list(ident.get("nicknames")),
            ethnicities=self._named_values(desc.get("ethnicities")),
        )

    @staticmethod
    def _year(value: Any) -> Optional[int]:
        """Year from a date string like "1986-03-04"."""
        text = str(value or "")[:4]
        return int(text) if text.isdigit() else None

    @staticmethod
    def _value_range(low: Optional[int], high: Optional[int]) -> ValueRange:
        """Build a range, filling a missing bound from the other one."""
        return ValueRange(
            min_value=low if low is not None else high,
            max_value=high if high is not None else low,
        )

    @classmethod
    def _project_birth_years(cls, age: ValueRange, on_date: Any) -> ValueRange:
        """Birth years that fit an age range on a given date.

        An age of N means N <= age < N + 1, so the oldest possible birth year is
        year - max_age - 1 and the youngest is year - min_age.
        """
        year = cls._year(on_date)
        if not age.is_known or year is None:
            return ValueRange()
        return ValueRange(min_value=year - age.max_value - 1, max_value=year - age.min_value)

    def _last_contact_date(self, case: Dict[str, Any]) -> Any:
        """When a missing person was last seen or heard from."""
        circumstances = self.section(case, "circumstances")
        return circumstances.get("dateOfLastContact") or self.section(case, "sighting").get("date")

    def _build_age_block(self, case: Dict[str, Any], case_set: str) -> CaseAge:
        if case_set == "Missing Persons":
            ident = self.section(case, "subjectIdentification")
            when_missing = self._value_range(
                self._to_int(ident.get("computedMissingMinAge")),
                self._to_int(ident.get("computedMissingMaxAge")),
            )
            now = self._value_range(
                self._to_int(ident.get("currentMinAge")),
                self._to_int(ident.get("currentMaxAge")),
            )

            # An exact birth date or year beats a projection from the age when missing.
            birth_year = self._year(ident.get("computedDateOfBirth") or ident.get("dateOfBirth"))
            if birth_year is None:
                birth_year = self._to_int(ident.get("yearOfBirth"))
            if birth_year is not None:
                projected = ValueRange(birth_year, birth_year)
            else:
                projected = self._project_birth_years(when_missing, self._last_contact_date(case))
            return CaseAge(when_missing=when_missing, now=now, projected_birth_years=projected)

        # Unidentified: age is an estimate at the time found, so project birth years.
        desc = self.section(case, "subjectDescription")
        date_found = self.section(case, "circumstances").get("dateFound")
        estimated = self._value_range(
            self._to_int(desc.get("estimatedAgeFrom")),
            self._to_int(desc.get("estimatedAgeTo")),
        )
        projected = self._project_birth_years(estimated, date_found)
        # Single birth-year range: prefer NamUs's own estimate, else the projection.
        namus_birth_years = self._year_range(
            desc.get("estimatedYearOfBirthFrom"), desc.get("estimatedYearOfBirthTo")
        )
        year_of_death = self._year_range(
            desc.get("estimatedYearOfDeathFrom"), desc.get("estimatedYearOfDeathTo")
        )
        if not year_of_death.is_known:
            year_of_death = self._derived_death_year(desc, date_found)
        return CaseAge(
            when_missing=ValueRange(),
            now=ValueRange(),
            projected_birth_years=namus_birth_years if namus_birth_years.is_known else projected,
            estimated_age_at_death=estimated,
            estimated_year_of_death=year_of_death,
            estimated_age_group=self._text(desc.get("estimatedAgeGroup")),
            postmortem_interval=self._to_int(desc.get("estimatedPostmortemInterval")),
            postmortem_interval_unit=self._text(desc.get("estimatedPostmortemIntervalUnit")),
        )

    def _build_physical_description_block(self, case: Dict[str, Any]) -> CasePhysicalDescription:
        pd = self.section(case, "physicalDescription")
        # Unidentified payloads keep height and weight under subjectDescription.
        sd = self.section(case, "subjectDescription")
        return CasePhysicalDescription(
            height_min_inches=self._first_int(pd.get("heightFrom"), pd.get("heightMin"), sd.get("heightFrom")),
            height_max_inches=self._first_int(pd.get("heightTo"), pd.get("heightMax"), sd.get("heightTo")),
            weight_min_pounds=self._first_int(pd.get("weightFrom"), pd.get("weightMin"), sd.get("weightFrom")),
            weight_max_pounds=self._first_int(pd.get("weightTo"), pd.get("weightMax"), sd.get("weightTo")),
            eye_color=self._pick(pd, "eyeColor", "leftEyeColor", "rightEyeColor"),
            hair_color=self._pick(pd, "hairColor"),
            head_hair=self._pick(pd, "headHairDescription", "headHair", "hairDescription"),
            facial_hair=self._pick(pd, "facialHair", "facialHairDescription"),
            distinctive_features=self._pick(pd, "distinctiveFeatures", "description"),
            eye_description=self._pick(pd, "eyeDescription"),
            height_certainty=self._text(sd.get("heightCertainty")),
            weight_certainty=self._text(sd.get("weightCertainty")),
        )

    def _build_clothing_block(self, case: Dict[str, Any]) -> ClothingAndAccessories:
        return ClothingAndAccessories(
            items=[
                ClothingItem(
                    category=self._pick(article, "articleCategory", "category", "article"),
                    type=self._pick(article, "articleType", "type"),
                    color=self._pick(article, "color"),
                    size=self._pick(article, "size"),
                    brand=self._pick(article, "brand"),
                    description=self._pick(article, "description", "additionalDescription", "comments", "comment"),
                    location=self._pick(article, "location"),
                )
                for article in self._dict_items(case, "clothingAndAccessoriesArticles")
            ]
        )

    def _build_physical_features_block(self, case: Dict[str, Any]) -> PhysicalFeatures:
        return PhysicalFeatures(
            items=[
                PhysicalFeatureItem(
                    type=self._pick(feature, "physicalFeatureType", "physicalFeature", "type", "feature"),
                    location=self._pick(feature, "bodyLocation", "location"),
                    value=self._pick(feature, "value"),
                    description=self._pick(feature, "description", "additionalDescription", "comments", "comment"),
                )
                for feature in self._dict_items(case, "physicalFeatureDescriptions")
            ]
        )

    def _geolocation(self, case: Dict[str, Any]) -> Optional[CaseGeolocation]:
        """The public geolocation, under circumstances (Unidentified) or sighting (Missing)."""
        for source in (self.section(case, "circumstances"), self.section(case, "sighting")):
            geo = source.get("publicGeolocation")
            if not isinstance(geo, dict):
                continue
            coordinates = geo.get("coordinates") if isinstance(geo.get("coordinates"), dict) else {}
            location = CaseGeolocation(
                latitude=coordinates.get("lat"),
                longitude=coordinates.get("lon"),
                formatted_address=geo.get("formattedAddress"),
            )
            if location.is_known:
                return location
        return None

    def _build_circumstances_block(self, case: Dict[str, Any]) -> CaseCircumstances:
        circumstances = self.section(case, "circumstances")
        sighting = self.section(case, "sighting")
        address = self._address(case)
        return CaseCircumstances(
            status=self._pick(circumstances, "status"),
            date_found=circumstances.get("dateFound"),
            date_body_found=circumstances.get("dateBodyFound"),
            date_last_contact=self._last_contact_date(case),
            city=address.get("city"),
            county=self._pick(address, "county"),
            state=self._pick(address, "state"),
            country=self._pick(address, "country"),
            zip_code=address.get("zip") or address.get("postalCode") or address.get("zipCode"),
            circumstances_of_disappearance=circumstances.get("circumstancesOfDisappearance"),
            circumstances_of_recovery=circumstances.get("circumstancesOfRecovery"),
            missing_from_tribal_land=self._text(sighting.get("missingFromTribalLand")),
            primary_residence_on_tribal_land=self._text(sighting.get("primaryResidenceOnTribalLand")),
            found_on_tribal_land=self._text(circumstances.get("foundOnTribalLand")),
            gps_coordinates=circumstances.get("gpsCoordinates"),
            geolocation=self._geolocation(case),
            agency_qa_reviewed=circumstances.get("agencyQAReviewed"),
        )

    def _build_vehicles(self, case: Dict[str, Any]) -> List[CaseVehicle]:
        return [
            CaseVehicle(
                make=vehicle.get("vehicleMake"),
                model=vehicle.get("vehicleModel"),
                color=vehicle.get("vehicleColor"),
                comment=vehicle.get("comment"),
            )
            for vehicle in self._dict_items(case, "vehicles")
        ]

    def _build_recovery_details(self, case: Dict[str, Any]) -> RecoveryDetails:
        details = self.section(case, "detailsOfRecovery")
        return RecoveryDetails(
            condition_of_remains=self._build_named_value(details.get("conditionOfRemains")),
            all_parts_recovered=details.get("allPartsRecovered"),
            hands_not_recovered=details.get("handsNotRecovered"),
            limbs_not_recovered=details.get("limbsNotRecovered"),
            torso_not_recovered=details.get("torsoNotRecovered"),
        )

    def _build_images(self, case: Dict[str, Any]) -> List[CaseImage]:
        return [
            CaseImage(
                id=image.get("id"),
                caption=image.get("caption"),
                category=self._build_named_value(image.get("category")),
                is_public=image.get("isPublic"),
                href_download=image.get("hrefDownload"),
            )
            for image in self._dict_items(case, "images")
        ]

    def _build_named_value(self, value: Any) -> Optional[NamedValue]:
        if not isinstance(value, dict):
            return None
        return NamedValue(
            id=value.get("id"),
            name=value.get("name"),
            localized_name=value.get("localizedName"),
            display_name=value.get("displayName"),
        )

    def _build_agency_details(self, agency: Any) -> Optional[AgencyDetails]:
        if not isinstance(agency, dict):
            return None
        return AgencyDetails(
            id=agency.get("id"),
            name=agency.get("name"),
            street1=agency.get("street1"),
            street2=agency.get("street2"),
            city=agency.get("city"),
            county=self._build_named_value(agency.get("county")),
            zip_code=agency.get("zipCode"),
            state=self._build_named_value(agency.get("state")),
            phone=agency.get("phone"),
            jurisdiction=self._build_named_value(agency.get("jurisdiction")),
            agency_type=self._build_named_value(agency.get("agencyType")),
            approved=agency.get("approved"),
            website_url=agency.get("websiteUrl"),
            email=agency.get("email"),
        )

    def _build_agency_contact(self, contact: Any) -> Optional[AgencyContact]:
        if not isinstance(contact, dict):
            return None
        return AgencyContact(
            id=contact.get("id"),
            first_name=contact.get("firstName"),
            last_name=contact.get("lastName"),
            job_title=contact.get("jobTitle"),
            role=contact.get("role"),
        )

    def _build_agency_selection(self, selection: Any) -> Optional[AgencySelection]:
        if not isinstance(selection, dict):
            return None
        return AgencySelection(
            id=selection.get("id"),
            agency=self._build_agency_details(selection.get("agency")),
            contact=self._build_agency_contact(selection.get("contact")),
        )

    def build_agencies(self, case: Dict[str, Any]) -> List[InvestigatingAgency]:
        return [
            InvestigatingAgency(
                id=agency.get("id"),
                is_case_owner=agency.get("isCaseOwner"),
                name=agency.get("name"),
                city=agency.get("city"),
                state=self._build_named_value(agency.get("state")),
                county=self._build_named_value(agency.get("county")),
                selection=self._build_agency_selection(agency.get("selection")),
                case_number=agency.get("caseNumber"),
                date_reported=agency.get("dateReported"),
            )
            for agency in self._dict_items(case, "investigatingAgencies")
        ]

    def build_media(self, case: Dict[str, Any]) -> CaseMedia:
        has_photo = has_case_photo(case)
        return CaseMedia(
            has_photo=has_photo,
            document_count=self._count(case, "documents"),
            images=self._build_images(case),
            # The default-image pointers only mean something when there is a real
            # photo; for a photo-less case they resolve to a placeholder, so they
            # are left out rather than shown as noise.
            default_image_thumbnail=case.get("hrefDefaultImageThumbnail") if has_photo else None,
            default_image_poster=case.get("hrefDefaultImagePoster") if has_photo else None,
        )

    def _build_breakdown(self, case: Dict[str, Any], case_set: str) -> CaseBreakdown:
        return CaseBreakdown(
            identifiers=self._build_identifier_block(case),
            demographics=self._build_demographics_block(case),
            age=self._build_age_block(case, case_set),
            physical_description=self._build_physical_description_block(case),
            clothing_and_accessories=self._build_clothing_block(case),
            physical_features=self._build_physical_features_block(case),
            circumstances=self._build_circumstances_block(case),
            investigating_agencies=self.build_agencies(case),
            media=self.build_media(case),
            vehicles=self._build_vehicles(case),
            recovery_details=self._build_recovery_details(case),
            top_level_keys=sorted(case.keys()),
        )


