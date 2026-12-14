# CLAUDE.md

Guidance for working in the DoeNoMoe repo.

## What this is

A Python pipeline that pulls missing, unidentified, and unclaimed person records from the public NamUs API and parses them into typed models. The end goal is automated cross-set matching, eventually AI-assisted.

## Commands

```bash
# tests, fully offline, no network needed
.venv/bin/python -m unittest discover -s UnitTests -t .

# always use the venv python, not bare python3
.venv/bin/python CaseOrchestrator.py --take 5
```

Run the tests before and after any change. The suite is the safety net, it covers the parse and serialize path field by field against captured live payloads.

## Layout

- `MissingPerson.py`, `UnidentifiedPerson.py`, `UnclaimedPerson.py`, one per case set. Each is a CLI plus a library with `build_search_params`, `server_payload`, `fetch_case_detail`, `fetch_cases`, `normalize_case`, `matches_filters`.
- `MissingFullExport.py`, `UnidentifiedFullExport.py`, full payload export, wrap the case-set modules.
- `CaseOrchestrator.py`, fetches Missing and Unidentified in parallel, parses, renders text or JSON.
- `CaseCounts.py`, count only, never touches detail records or `CaseParser`.
- `CaseParser.py`, the single parser. Raw payload in, typed models out. Does no date math of its own.
- `CaseTimeFrames.py`, every date, age, and interval rule, plus the condition buckets. Change time logic here, not in the parser.
- `CaseMatch.py`, scores one missing case against one unidentified case. Weights and tolerance live here.
- `CaseModels/`, 22 dataclasses, one file per class, all re-exported from `CaseModels/__init__.py`.
- `UnitTests/`, three test files and `fixtures/` of captured API payloads.

## Things that will bite you

**Filter flags are inert in the export, orchestrator, and count flows.** `server_payload` only forwards `take`, `skip`, `projections`, `predicates`, `orderBy`. Client-side filtering only happens in `fetch_cases`. If you're asked to "fix the filters not working", that's the cause, not a bug in the flag parsing.

**The three case-set modules look like duplicates but aren't.** `extract_state` reads `case["sighting"]["address"]` for Missing and `case["circumstances"]["address"]` for the other two. `extract_sex` checks `subjectDescription` for Missing, `subjectIdentification` for Unclaimed. `normalize_case` produces three completely different schemas. This is real API shape difference, not copy paste. Do not fold these into a shared module.

**`to_dict` on the nested models is live even though nothing calls it by name.** It's a recursive chain: `ParsedCase.to_output_dict` calls `breakdown.to_dict()`, which calls it on eleven nested models. Grepping a model name and finding no call site does not mean it's dead. Check the chain before deleting.

**Unclaimed Persons is deliberately not in the orchestrator.** It's still a goal, the module is unfinished work, not dead code. Don't delete it and don't wire it in without asking.

**The NamUs API is unfriendly.** Search returns only `namus2Number` IDs and accepts no server-side filters, so every query is a search plus N detail fetches. Don't assume you can filter server side.

**NamUs sends reversed range bounds on real records.** Case 5296 had `estimatedAgeFrom: 53` with `To: 44`, and birth years 1939 down to 1930. `CaseTimeFrames.ordered_range` sorts them. If you add a new range, order it, because an inverted range makes `overlaps()` return false for years it plainly contains.

**A lone bound stays open.** "At least 40" does not rule out someone older, so the other side stays `null` rather than being filled from the known one. This matches how `ValueRange.overlaps` already treats a single bound.

**Marker matching needs detail on both sides.** A bare kind like "fracture" with no subject and no location cannot confirm a match, or a skull injury agrees with a wrist fracture. Locations must be compatible when both are known. Also do not read `PhysicalFeatureItem.type` as a described subject: it holds the NamUs feature category, a label like "Tattoo", not anything the record says about the mark.

**The date ordering penalty softens, it never switches off.** A missing person's last contact date is often recorded late, so a small overshoot costs less. But a body cannot predate the person, and a blanket exemption once let MP21441 climb to 55%.

**Do not weight geography or agency.** County, city, state, and investigating agency are deliberately unscored in `CaseMatch.py`. A body and a missing person in the same county is common, and it is what made the MP21441 / UP735 pair look like a match. Same for sex and ethnicity, which are capped at weight 6 because they rule people out rather than confirm a match.

**Read coverage alongside a match percentage.** A field with no data on either side leaves the ceiling, so a pair judged on three fields can read high while telling you nothing. Batch mode sorts on score times coverage for that reason.

**NamUs has no structured dental, fingerprint, or DNA field.** Permanent marks are free text in `physicalFeatureDescriptions`. Do not look for a structured field, and treat an empty marker list as unknown rather than disagreement.

**`fetch_cases` normalizes and discards the raw payload.** It returns seven keys, not the record the parser needs. Anything that wants to parse a case has to fetch detail records directly, which is what `CaseMatch._fetch_and_parse` does.

**Condition of remains is a weak clock.** It buckets into a decomposition state, but across live cases the signal is loose: complete skeleton had a median PMI of 6 months with a p90 of 36. The forensic ranges in `CaseTimeFrames` are literature estimates with citations, not NamUs data. Don't let matching treat them as measurements.

## Conventions

- Dataclasses in `CaseModels/`, one class per file, with a `to_dict` returning a dict keyed the way the JSON output should read.
- Comments explain why, variable names are descriptive, no single letters.
- Every value is stored in exactly one nested model. Derived values are properties, never duplicated fields.
- Tests: one rule per test, named after the behavior it pins, so a failure names what broke.
- Unknown numerics from NamUs: `0` is a sentinel for "unknown year", not a real value. Drop it, don't floor or cap it.

## Adding a field

1. Add it to the relevant dataclass in `CaseModels/` and to that class's `to_dict`.
2. Populate it in `CaseParser.py`.
3. Add a test to `test_parsing.py` (which raw field maps where) and `test_mapping.py` (that it shows up in the output).
4. If it affects the text report, check `format_case_text` in `CaseOrchestrator.py`.

The live fixtures in `UnitTests/fixtures/live_*.json` are verbatim API responses. Don't hand-edit them to make a test pass. Capture a new case instead.