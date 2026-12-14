# DoeNoMoe

Automated matching pipeline for [NamUs](https://www.namus.gov/), the U.S. National Missing and Unidentified Persons System.

- Missing Persons: https://www.namus.gov/MissingPersons/Search
- Unidentified Persons: https://www.namus.gov/UnidentifiedPersons/Search
- Unclaimed Persons: https://www.namus.gov/UnclaimedPersons/Search

## Why this exists

NamUs already does some matching, but most matches still come from people searching by hand. Web sleuths spend hours cross-referencing missing and unidentified records. This project pulls both case sets from the public API and builds the foundation for automated matching, eventually AI-assisted, so tips surface faster and families get closure sooner.

The long term goal is to discover possible matches automatically and (eventually) report them back to NamUs.

The matching rules are not invented here. They are tuned against documented identifications and against how volunteers who work these cases by hand actually do it, which is recorded in [Sources](#sources) and explained where each rule appears.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 5 most recent missing persons cases
.venv/bin/python MissingPerson.py --take 5

# score one missing case against one unidentified case
.venv/bin/python CaseMatch.py --missing-id 21441 --unidentified-id 735

# 264 tests, fully offline
.venv/bin/python -m unittest discover -s UnitTests -t .
```

Requires Python 3.10+ (developed on 3.12) and `requests`.

If you use JetBrains IDEs, point the interpreter at `.venv/bin/python` via **File → Project Structure → Project SDK → Add SDK → Python SDK → Existing environment**.

## Repo layout

| File | Purpose |
|---|---|
| `MissingPerson.py` | CLI + library for the **Missing Persons** case set |
| `UnidentifiedPerson.py` | CLI + library for the **Unidentified Persons** case set |
| `UnclaimedPerson.py` | CLI + library for the **Unclaimed Persons** case set (not yet wired into the orchestrator) |
| `MissingFullExport.py` | Full-payload export for missing-person cases, adds `Case Link` |
| `UnidentifiedFullExport.py` | Full-payload export for unidentified cases, adds `Case Link` and `Has Photo` |
| `CaseOrchestrator.py` | Fetches Missing + Unidentified in parallel, parses them, prints a text report or JSON |
| `CaseCounts.py` | Count-only CLI across all three case sets, never fetches detail records |
| `CaseParser.py` | Parses raw NamUs payloads into typed models, plus the shared `has_case_photo` rule |
| `CaseTimeFrames.py` | Every date, age, and interval rule, plus the condition buckets and their confidence |
| `CaseMatch.py` | Scores one Missing Persons case against one Unidentified Persons case, plus batch ranking |
| `CaseModels/` | 22 typed dataclasses for parsed case details, one file per class |
| `UnitTests/test_parsing.py` | Raw payload → typed models: source fields, ages, birth-year projection, photo presence |
| `UnitTests/test_mapping.py` | Parsed data → output shapes: `Breakdown`, text report, normalized dicts, search payload, filters |
| `UnitTests/test_real_case_validation.py` | Five live NamUs cases pushed through every hop of the pipeline |
| `UnitTests/test_time_frames.py` | Birth years, death years, condition buckets, PMI units, and the sentinels |
| `UnitTests/test_case_match.py` | The scorer, built on the real pair that looked like a match and is not |
| `UnitTests/fixtures/` | Captured API payloads the tests run against |

## How the API is used

The NamUs `Search` endpoint only projects `namus2Number` and accepts no server-side filters for state, sex, or age. So every case-set script does four things:

1. **Search** — POST to `/api/CaseSets/NamUs/{CaseSet}/Search` for a list of IDs, ordered by `dateOfLastContact` descending.
2. **Detail fetch** — GET `/api/CaseSets/NamUs/{CaseSet}/Cases/{id}` for each ID, in a thread pool.
3. **Client-side filter** — apply `state`, `sex`, age, ethnicity, and status filters against the detail records.
4. **Normalize** — flatten each record into a stable dict schema.

The export scripts and orchestrator use steps 1 and 2 only. That's why their filter flags do nothing, see [Filter behaviour](#filter-behaviour).

## Case set scripts

### Missing Persons

```bash
.venv/bin/python MissingPerson.py --take 5
.venv/bin/python MissingPerson.py --take 100 --state FL --sex Female --age-min 18 --age-max 65 --json
```

Flags: `--take`, `--skip`, `--state`, `--age-min`, `--age-max`, `--sex`, `--json`.

Normalized fields: `Case Number`, `Name`, `Date of Birth`, `Age`, `Sex`, `Location`, `Details`.

### Unidentified Persons

```bash
.venv/bin/python UnidentifiedPerson.py --take 3
.venv/bin/python UnidentifiedPerson.py --take 100 --state TX --sex Male \
    --age-min 30 --age-max 45 --status "Unidentified Deceased" --json
```

Flags: `--take`, `--skip`, `--state`, `--age-min`, `--age-max`, `--sex`, `--race-ethnicity`, `--status`, `--json`.

Age filtering uses interval-overlap matching against each case's `[estimatedAgeFrom, estimatedAgeTo]` range. Cases with `Condition of Remains` equal to `Not recognizable` are excluded from `fetch_cases` output.

Normalized fields: `Case Number`, `NCMEC Number`, `Status`, `Estimated Age`, `Sex`, `Ethnicity`, `Date Found`, `Location`, `Condition of Remains`, `Details`.

### Unclaimed Persons

Unclaimed cases are decedents who **have** been identified (they have a name) but no next-of-kin has claimed the body. Because the person is named, filters work off `yearOfBirth` and optionally age at recovery (`year(dateBodyFound) - yearOfBirth`).

```bash
.venv/bin/python UnclaimedPerson.py --take 3
.venv/bin/python UnclaimedPerson.py --take 100 --state GA --sex Male \
    --yob-min 1940 --yob-max 1970 --only-unresolved --json
.venv/bin/python UnclaimedPerson.py --take 100 --age-min 25 --age-max 45
```

Flags: `--take`, `--skip`, `--state`, `--sex`, `--race-ethnicity`, `--yob-min`, `--yob-max`, `--age-min`, `--age-max`, `--only-unresolved`, `--json`.

Normalized fields: `Case Number`, `Name`, `Year of Birth`, `Age at Recovery`, `Sex`, `Ethnicity`, `Date Body Found`, `Location`, `Investigating Agency`, `Case Resolved`.

### Using them as libraries

```python
import MissingPerson as mp
import UnidentifiedPerson as up
import UnclaimedPerson as ucp

mp_cases  = mp.fetch_cases(mp.build_search_params(take=50, state="CA"))
up_cases  = up.fetch_cases(up.build_search_params(take=50, state="TX", status="Unidentified Deceased"))
ucp_cases = ucp.fetch_cases(ucp.build_search_params(take=50, state="GA", only_unresolved=True))
```

All three `fetch_cases` calls take an optional `session=requests.Session()` and a `detail_fetcher=` hook, useful for tests and for injecting a cache.

## Orchestrator

```bash
# Text report across both case sets
.venv/bin/python CaseOrchestrator.py --take 10

# Full JSON
.venv/bin/python CaseOrchestrator.py --take 50 --fetch-all --json
```

Flags: `--take` (default 5 per case set), `--skip`, `--state`, `--age-min`, `--age-max`, `--sex`, `--race-ethnicity`, `--status`, `--fetch-all`, `--max-workers`, `--json`.

Both case sets fetch in parallel, each with its own detail pool. Unclaimed Persons is intentionally not included.

Without `--json`, each case prints a readable report of everything in its `Breakdown`: the case set and name (or case number) on the first line, then one section per model. Empty values are left out, and a section with nothing to show prints `None`.

The JSON payload has `counts` (rows per case set), `total`, and `cases`, each tagged with `Case Set`.

## Full exports

```bash
.venv/bin/python MissingFullExport.py --take 100 --output missing_full_cases.json
.venv/bin/python UnidentifiedFullExport.py --take 100 --output unidentified_full_cases.json

# Every page, parsed instead of raw
.venv/bin/python MissingFullExport.py --fetch-all --parsed --output missing_parsed.json
.venv/bin/python UnidentifiedFullExport.py --fetch-all --parsed --output unidentified_parsed.json
```

Both keep the full NamUs detail payload and add `Case Link` (and `Has Photo` for unidentified). Flags: `--take`, `--skip`, `--fetch-all`, `--state`, `--age-min`, `--age-max`, `--sex`, `--race-ethnicity`, `--status` (unidentified only), `--max-workers`, `--output`, `--print-json`, `--parsed`.

## Counts

```bash
.venv/bin/python CaseCounts.py
.venv/bin/python CaseCounts.py --json
```

Returns `counts` per case set and `total`. Filter flags are accepted but do not change the numbers, since counts are nationwide totals from the Search response. To count a filtered subset, run a case-set script with `--json` and count the rows.

Snapshot as of November 7, 2026:

| Case set | Count |
|---|---|
| Total | 65790 |
| Missing Persons | 26607 |
| Unidentified Persons | 15521 |
| Unclaimed Persons | 23662 |

## The parsed Breakdown

Add `--parsed` to either export, or use `--json` on the orchestrator, and each case carries a `Breakdown`. Each value lives in exactly one nested object.

- **Identifiers**: case numbers, NCMEC number, agency case number, resolved flag, case link. The NamUs case ID is not a standalone field, it's carried by the case link and the raw top-level `id`.
- **Demographics**: name parts, date and year of birth, sex, gender, race, `Nicknames`, and a single `Ethnicities` list of `{ID, Name, Localized Name, Display Name}` objects.
- **Age**: `{Min, Max}` ranges. `When Missing` and `Now` are filled for Missing Persons. `Projected Birth Years` is the comparison field for both sets (see below). Unidentified cases also carry `Estimated Age At Death`, `Estimated Year of Death`, and `Postmortem Interval` with its unit, each omitted from JSON when unknown.
- **Physical Description**: height and weight ranges, eye and hair attributes, distinctive features, `Eye Description`, and for unidentified cases `Height Certainty` / `Weight Certainty`.
- **Clothing and Accessories**: item count and parsed items with category, type, color, size, brand, description, and location.
- **Physical Features**: item count and parsed items with type, location, value, description.
- **Circumstances**: status, location and date fields, disappearance and recovery narratives, tribal-land flags, `GPS Coordinates`, an `Agency QA Reviewed` date when present, and a `Geolocation` object from `circumstances.publicGeolocation` (unidentified) or `sighting.publicGeolocation` (missing).
- **Recovery Details**: the `detailsOfRecovery` block. Missing Persons payloads have no such block, so every value is `null`.
- **Investigating Agencies**: each with id, case owner flag, name, city, state, county, case number, date reported, and a `Selection` holding the agency record and its `Contact` person.
- **Media**: photo flag, image count, document count, and a parsed `Images` list. `Has Photo` is set by `CaseParser.has_case_photo`, true only when the case has resolved `images` or a populated `defaultImage`. The `hrefDefaultImage*` pointer URLs are **not** a photo signal, NamUs ships them on every case and they resolve to a placeholder when there's no photo.
- **Vehicles**: count and parsed items (make, model, color, comment).
- **Top Level Keys**: sorted list of keys available in the raw payload.

Each case row also repeats four derived fields at top level for easier matching: `Eye Color`, `Hair Color`, `Physical Features Summary`, `Investigating Agency Summary`. Raw nested blobs that were parsed into these fields are pruned from the output.

### Projected birth years

This is how Missing and Unidentified cases get compared on the same scale. An age of N means N <= age < N + 1, so the oldest possible birth year is `year - max_age - 1` and the youngest is `year - min_age`.

| Case set | Birth years come from |
|---|---|
| Missing Persons | An exact birth date or year when NamUs has one, otherwise the age when missing and the last contact date (`dateOfLastContact`, or `sighting.date`) |
| Unidentified Persons | NamUs's own `estimatedYearOfBirth*` estimate when present, otherwise the estimated age range and `dateFound` |

The range stays empty when the needed age or date is missing. Some unidentified cases only carry an age group like "Adult - Pre 40" instead of numeric ages, and those are not projected.

NamUs stores `0` for an unknown year bound. Zero is not a year and is dropped, nothing is floored, capped, or flipped, so case 2009 (sent 0 and 2004) reads `2004` and case 629 (sent only 1970) reads `1970`.

When NamUs sent no real bound at all, the parser derives one from the case's own data (Eleanor's rule, 2026-12-05): with a postmortem interval, the year of the date found minus the interval (Units seen live: Years, Months, Weeks, Days, Hours); without one, the year found, which is NamUs's own habit for the bound (case 388: found 1979-05-21 with no bounds and no PMI reads `1979`). The derived range keeps its lower bound `null` and open. With no date found either, the key is omitted rather than inventing a year.

A range with only one known bound displays as the bare year, and `overlaps()` treats the unknown side as unbounded, so a partial range can never cause a false unmatch.

```python
missing.breakdown.age.projected_birth_years.overlaps(
    unidentified.breakdown.age.projected_birth_years
)
```

`CaseParser.parse_case_object(case, case_set)` returns a typed `ParsedCase` before serialization, if you want the objects rather than the dict.

## Time frames

`CaseTimeFrames.py` owns every date, age, and interval rule. `CaseParser` calls into it rather than doing date math itself.

Each resolved value carries a **confidence** so matching can weigh it:

| Level | Means |
|---|---|
| `exact` | Came straight from a NamUs date field |
| `derived` | We computed it, from an age and a date, or from a forensic estimate |
| `unknown` | Nothing usable was on the record |

Two ranges carry the comparison signal across case sets: **birth years** and **death years**, both compared with `ValueRange.overlaps()`. A missing person has a birth frame and no death frame, since the case set isn't resolved as deceased.

```python
frames = parsed.breakdown.age.time_frames
frames.birth_years.overlaps(other.breakdown.age.time_frames.birth_years)
```

In the JSON, `Age.Time Frames` holds the resolved ranges with their confidence and the evidence behind each:

```json
"Time Frames": {
  "Birth Years": {"Min": 1957, "Max": 1975, "Confidence": "exact", "Source": "namus estimated year of birth"},
  "Death Years": {"Min": 1997, "Max": 2000, "Confidence": "exact", "Source": "namus estimated year of death"},
  "Remains Condition": "SKELETAL_PARTIAL",
  "Date Found": "2000-12-01",
  "Postmortem Interval Months": 24.0,
  "Death Years From PMI": {"Min": null, "Max": 1998, "Confidence": "derived", "Source": "date found minus postmortem interval"},
  "Death Years From Condition": {"Min": 1999, "Max": 2000, "Confidence": "derived", "Source": "date found minus 12 months implied by SKELETAL_PARTIAL"}
}
```

Both death estimates are emitted rather than blended into one number, so matching can pick. In the case above the three sources disagree: NamUs says 1997 to 2000, the PMI says 1998, the skeletal condition says 1999 to 2000.

### Order of preference

**Birth years**: an exact NamUs birth date or year of birth for missing persons, else the age when missing projected back from the last seen date. For unidentified, NamUs's own `estimatedYearOfBirth*` estimate, else the estimated age range projected back from the date found.

**Death years**: NamUs's `estimatedYearOfDeath*`, else the date found minus the postmortem interval, else the year found. NamUs's own estimate wins because it covers far more cases: across 1000 live unidentified cases the death year appears in 726 and the postmortem interval in only 252.

The lower bound on a derived death year stays open. A PMI is an estimate, and ruling out an earlier death would create false unmatches.

### Postmortem interval

Normalised to months. Live data includes Years (63 cases), Months (58), Days (41), Weeks (28), Hours (8), and Minutes (4), plus one case whose unit did not parse. A unit that can't be read yields no interval rather than being treated as zero.

### Remains condition

`detailsOfRecovery.conditionOfRemains` was parsed but never used in any time calculation. It now buckets into a decomposition state. Keyed on the NamUs id integer, since the id is stable while NamUs can reword the label.

| id | Value | Bucket |
|---|---|---|
| 1 | Recognizable face | recent |
| 2 | Traumatic injuries | non temporal |
| 3 | Decomposing/putrefaction | decomposing |
| 4 | Insect/animal activity | non temporal |
| 5 | Charred/burned | charred |
| 6 | Mummified | mummified |
| 7 | Near complete or complete skeleton | skeletal complete |
| 8 | Partial skeletal parts only | skeletal partial |
| 9 | Partial remains with soft tissues | soft tissue partial |

Two of these describe cause or secondary findings rather than duration, so they get a non temporal bucket that contributes no death year at all, instead of pretending the death was recent.

The condition adjusted death year widens backward from the date found by a minimum interval from forensic taphonomy literature, cited in the code. **Treat these as estimates.** Across the live cases that report both a condition and a PMI, the signal is weak: complete skeleton had a median PMI of 6 months with a p10 of 0 and a p90 of 36, and mummified ran 0 to 12 months. Decomposition state correlates with time since death, it does not measure it. Weight it lightly.

### Sentinels and odd data

- NamUs stores `0` for an unknown year bound (90 of 1000 cases). Zero is not a year, so it's dropped, not floored or capped.
- NamUs sends **reversed bounds** on real records. Case 5296 had `estimatedAgeFrom: 53` with `To: 44`, and birth years 1939 down to 1930. Reversed pairs are ordered, since that recovers what was sent rather than inventing anything. Left reversed, `overlaps()` returns false for years the range plainly contains.
- A one sided age leaves the other birth year **open**. "At least 40" does not rule out someone older.
- `dateFound` is always a clean `YYYY-MM-DD` string with no time component.
- There is no exhumed, burial, or interment field anywhere in the payloads, so `conditionOfRemains` is the only structured time signal available.

## Matching

`CaseMatch.py` scores one Missing Persons case against one Unidentified Persons case.

```bash
# One pair
.venv/bin/python CaseMatch.py --missing-id 21441 --unidentified-id 735

# Rank every plausible pair across two case sets
.venv/bin/python CaseMatch.py --batch --take 50 --state TX --min-percent 60
```

### What gets weighted

The rule is that **fields which cannot change carry the score.**

| Weight | Field | Why |
|---|---|---|
| 30 | Birth years | The one field that actually separates people |
| 14 | Injuries | A healed skull fracture narrows the field far more than a mark |
| 12 | Eye color | Immutable, and reasonably rare |
| 10 | Date ordering | A body found before someone went missing is a large penalty |
| 10 | Permanent marks | Tattoos, scars, amputations. Scored on specificity |
| 6 | Height | Mutable, and scaled by how the record measured it |
| 5 | Weight | Mutable, varies most |
| 6 | Age at death | An estimate from dental or skeletal evidence |
| 6 | Sex | Immutable but does not discriminate |
| 6 | Ethnicity | Immutable but does not discriminate |
| 6 | Clothing | Compared on the item, but still weak |
| 4 | Hair color | It grays |
| 4 | Distance | Weak nudge, never a filter |

County, city, state, and investigating agency are **not scored at all**. A body and a missing person in the same county is common, and it's what makes pairs look tempting.

Sex and ethnicity are capped low deliberately. They rule people out rather than confirm a match, and at higher weights they handed 35 free points to almost every pair of men with a Hispanic background.

### Tolerance

Scaled to the size of the value, since a 10 percent error on a tall person is a bigger miss than on a short one. Height is about 3 percent, weight about 15 percent.

Scoring is **steep then flat**. Inside half the tolerance the score barely moves, past it it drops off quickly, so a small miss on a sloppy record still counts and a real divergence is a real zero.

Birth year tolerance follows the `Confidence` from `CaseTimeFrames`: an exact NamUs date earns no slack, a projected range earns some. The missing person side is usually solid, the remains side is an estimate.

**Height and weight are scaled by certainty.** NamUs carries `heightCertainty` and `weightCertainty`, and a measured value outscores an estimated one.

### Date ordering

A body found before the person was last seen is a large penalty, and the penalty **softens with the overshoot rather than switching off**.

A missing person's last contact date is often recorded late, so a small gap is likelier a recording artifact than a contradiction. But a body cannot predate the person however sloppy the record is, so the penalty never disappears. A two day gap costs almost the full penalty, a 60 day gap costs a quarter of it.

A blanket exemption was tried and let the MP21441 pair climb to 55%.

### Reading the output

```
Score -27.6 of 49 (0%), judged on 61% of the comparable fields.
Strongest agreement: Sex, both Male
Biggest conflict: Date Ordering, remains found 2 day(s) BEFORE the person was last seen
Not compared, one side had no data: Eye Color, Permanent Marks, Injuries, Age At Death
```

Read the **coverage** alongside the percentage. A field with no data on either side leaves the ceiling, so a pair judged on three fields cannot be trusted for being confident. Batch mode sorts on score times coverage for that reason, and leads with the ranking score rather than the percentage.

A heavy immutable field that was compared and failed drags the ceiling down too, so weak agreement elsewhere cannot carry a pair whose decisive field disagrees.

**Suspect data** is flagged separately rather than scored as a mismatch. A height of 120 inches is a transcription error, not a real disagreement.

**The review list** surfaces pairs a threshold would drop, because the identifications below were all found by people reading records. Only heavy fields and suspect data make that list. Permanent marks and injuries are excluded by name, since they're absent on nearly every record and listing them put every pair on the list for the same unhelpful reason.

### Matchability

`matchability()` says how much usable identifying data a case carries.

A skeletal Doe with no skull and no photo has almost nothing to match on, and the pool of possible missing people is enormous. A low score on such a case is **expected, not a dead end**, and saying so stops that being read as a failure.

### Where the matching rules come from

The weights and rules were tuned against one real pair, MP21441 against UP735, and against how volunteers who do this by hand actually work.

**Documented identifications**, from the r/gratefuldoe community (see [Sources](#sources)):

- **Paula Beverly Davis**, missing from Missouri since 1987, identified in 2009. Her sister searched NamUs and matched a description of her **unique unicorn and rose tattoos** to an unidentified decedent record in Ohio. Cross state, 22 years later. This is why marker *specificity* is scored rather than just marker presence, and why geography never blocks or vetoes a pair.
- **Ronald Norman**, entered as a missing person in 2008, the first positive identification from NamUs's automated cross-matching in 2011, on matching **clothing, dental traits, and a skull injury**. This is why injuries are a separate category from generic marks, and why clothing is compared on the described item rather than on category alone.
- **Luis Fernandez**, missing from Nebraska since 2007, matched after a **citizen sleuth spotted overlapping details** and alerted investigators. This is why batch mode returns a review list rather than only pairs above a threshold.

**Practitioner guidance**, from the same thread:

- Search last contact dates **up to a few months after the Doe was found**, in case the missing person's last contact date is inaccurate. This is why the date ordering penalty softens with the size of the overshoot rather than switching off. It never switches off, because a body cannot predate the person.
- Height and weight **can be inaccurate**, so don't put sole basis in them. Both are low weighted with tolerance.
- Transcription errors happen, including a 63 inch height read as 6 foot 3. Out of range measurements are flagged as suspect and sent to review rather than scored as a mismatch.
- Search the Doe's state **and surrounding states**, then drop the state filter. Many missing persons lists are never uploaded to NamUs at all, which is a limit this tool cannot fix.
- Skeletal remains with no skull and no photo mean **very little to match on**. `matchability()` says so plainly, so a low score on such a case reads as expected rather than as a dead end.

### Permanent marks and injuries

NamUs has **no structured dental, fingerprint, or DNA field**. Permanent marks exist only as free text in `physicalFeatureDescriptions`, real values like `"Rose tattoo"` and `"Surgical scar"`.

Markers are scored on **specificity**, not just presence, because the Davis identification came from a *unique* tattoo rather than from both people having one:

- A named subject ("unicorn tattoo") scores well above a bare kind ("tattoo")
- Both sides need detail. A bare "fracture" with no subject and no location cannot confirm anything, or a skull injury would agree with a wrist fracture
- Locations must be compatible when both are known
- The smaller subject set must be contained in the larger, so a bare "rose" matches a "rose and unicorn" but not a "skull"

Injuries are tracked as their own category, weighted above generic marks, because the Norman match came through a skull injury rather than through the presence of any mark.

No recorded markers or injuries on either side is treated as **unknown, not disagreement**, since agencies often record none at all.

One caveat: `PhysicalFeatureItem.type` is the NamUs category label, not a description of the mark, so it is deliberately not read as a subject.

### Batch mode

26607 missing cases against 15521 unidentified is 413 million pairs, so it blocks on sex and a wide birth year window before scoring. The block is deliberately wider than the scoring tolerance: it only drops pairs that could never score.

It fetches raw detail records rather than using `fetch_cases`, which normalizes each record down to seven keys and discards the payload the parser needs.

## Filter behaviour

The filter flags are **inert** in `CaseOrchestrator.py`, `MissingFullExport.py`, `UnidentifiedFullExport.py`, and `CaseCounts.py`.

The flags get folded into the search params, and `server_payload` forwards only `take`, `skip`, `projections`, `predicates`, and `orderBy` to the Search endpoint. Unlike `fetch_cases`, those flows never call `matches_filters`, so nothing re-applies them client side either.

Verified against the live API: `MissingFullExport.py --take 5 --state CA --sex Female` returns Male cases.

Client-side filtering only lives in `fetch_cases`, so `--state`, `--sex`, `--age-min`, `--age-max`, `--race-ethnicity`, `--status`, `--yob-min`, `--yob-max`, and `--only-unresolved` work in `MissingPerson.py`, `UnidentifiedPerson.py`, and `UnclaimedPerson.py`, and not anywhere else.

## Tests

Tests live under `UnitTests/` (a Python package, it has `__init__.py`) and run fully offline against `UnitTests/fixtures/`. No network access, no live-API mode.

| File | Tests | Covers |
|---|---|---|
| `test_parsing.py` | 71 | Which raw NamUs field becomes which typed value, the age and birth-year rules, `ValueRange` overlap rules, the expanded models, photo presence |
| `test_mapping.py` | 47 | Serialized `Breakdown` shape and raw-blob pruning, the text report, normalized dicts, the search payload allow-list, client-side filters |
| `test_real_case_validation.py` | 6 | Five genuine live cases pushed through every hop: typed model, serialized `Breakdown`, text report, normalized row |
| `test_time_frames.py` | 62 | Birth years, death years, condition buckets, PMI units, reversed bounds, and the zero sentinel |
| `test_case_match.py` | 78 | Weights, tolerance curves, date ordering, marker specificity, injuries, certainty, suspect data, coverage, batch ranking |

The `live_*.json` fixtures are verbatim API responses. They don't carry the hand-added `Case Set` key the curated fixtures do, each names its own case set. Each live case covers a path the rule tests don't reach alone: a postmortem interval in years, the zero year-of-death sentinel, tribal land flags with a lone year-of-death bound, an open-ended year of death, and a missing-person case with a vehicle plus sighting geolocation.

One rule per test, named after the behavior it pins, so a failure names what broke rather than which table row it was.

```bash
.venv/bin/python -m unittest discover -s UnitTests -t .
```

## Sources

- Matching guidance and documented identifications: r/gratefuldoe thread, "Tips on how to compare missing persons with unidentified individuals?" — https://www.reddit.com/r/gratefuldoe/comments/1v2kdmk/tips_on_how_to_compare_missing_persons_with/
  - Paula Beverly Davis, Ronald Norman, and Luis Fernandez cases described there
  - Practitioner tips on date tolerance, inaccurate measurements, transcription errors, and staged state widening
- The MP21441 / UP735 pair, which is what the scorer's weights were tuned against. `UnitTests/test_case_match.py` rebuilds it as a fixture.

## Roadmap

- [x] Fetch and normalize Missing Persons case data
- [x] Fetch and normalize Unidentified Persons case data
- [x] Fetch and normalize Unclaimed Persons case data
- [x] Normalized time frames: birth and death year ranges with a confidence on each
- [x] Cross-set matching heuristics (`CaseMatch.py`, weighted toward fields that cannot change)
- [x] Confidence-scored match output with a per field breakdown and a review list
- [ ] Staged state widening in batch mode (same state, then surrounding, then nationwide)
- [ ] AI-assisted narrative similarity (circumstances vs. recovery details, physical features)
- [ ] Facial comparison. The API carries photos but nothing here compares them, and that is what volunteers do first when a Doe has a reconstruction
- [ ] Submission workflow back to NamUs

### Known limits

- **NamUs has no structured dental, fingerprint, or DNA field.** Permanent marks are free text only, so marker matching is keyword extraction over prose.
- **Records missing from NamUs entirely.** Many missing persons lists and older unidentified cases are never uploaded, which no amount of matching can fix.
- **The marker keyword lists are unverified.** The Davis record is not in NamUs, so real tattoo descriptions have not been checked against the extractor.
- **The weights are tuned against one pair.** MP21441 against UP735. More pairs would be worth checking them against.
- **No facial comparison.** See the roadmap.