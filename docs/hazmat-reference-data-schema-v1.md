# Hazmat Validation Engine — Reference Data Schema v1

**Status:** Draft v1
**Companion to:** `hazmat-validation-api-contract-v1.md`
**Purpose:** Defines the compiled, versioned regulation dataset consumed by the validation and classification engines. All engine decisions trace to records in this dataset; the engine contains no regulatory constants of its own.

---

## 1. Design Principles

1. **Immutable editions.** Reference data ships as a versioned, checksummed bundle (`hmrEdition`). The engine never mutates it; updates are new editions.
2. **Citation-traceable.** Every record carries the CFR citation it was compiled from. Every engine finding cites through to source.
3. **Structure-faithful.** The schema mirrors the regulation's own indirection (HMT column 8 → exception sections → threshold tables) rather than flattening, so amendments localize and determinations are auditable.
4. **Loud about gaps.** Anything not encoded is represented explicitly (`encodingStatus: not_encoded`) so the engine can emit warnings instead of silently skipping.
5. **Language-neutral.** Canonical format is JSON (one file per table + manifest). Engines load to memory; total bundle is single-digit MBs. An optional SQLite build is generated for tooling/analysis convenience but is derived, never canonical.

---

## 2. Edition Bundle Layout

```
hmr-data-49CFR-2025-10-01/
├── manifest.json
├── hmt_entries.json
├── packaging_section_rules.json
├── segregation_matrix.json
├── chemical_incompatibility.json
├── special_provisions.json
├── synonyms.json
└── changelog.json
```

### 2.1 `manifest.json`

```json
{
  "editionId": "49CFR-2025-10-01",
  "sourceEcfrSnapshotDate": "2025-10-01",
  "compilerVersion": "0.4.2",
  "idSchemeVersion": 1,
  "tables": {
    "hmt_entries": { "recordCount": 3187, "sha256": "..." },
    "packaging_section_rules": { "recordCount": 214, "sha256": "..." },
    "segregation_matrix": { "recordCount": 529, "sha256": "..." },
    "chemical_incompatibility": { "recordCount": 41, "sha256": "..." },
    "special_provisions": { "recordCount": 612, "sha256": "..." },
    "synonyms": { "recordCount": 8940, "sha256": "..." }
  },
  "coverage": {
    "specialProvisionsEncoded": 31,
    "specialProvisionsTotal": 612,
    "hmtEntriesWithUnencodedSPs": 1873,
    "physicalFormIndeterminate": 42
  },
  "reviewSignoff": {
    "reviewedBy": "…",
    "reviewedAt": "…",
    "driftReportRef": "changelog.json"
  }
}
```

`coverage` powers honest product claims ("31 of 612 SPs encoded, covering N% of your catalog") and the compile gate: an edition cannot publish without review signoff when the drift report is non-empty.

---

## 3. `hmt_entries` — §172.101 Hazardous Materials Table

**Keying (critical):** UN/NA numbers are *not unique*. One identification number spans multiple rows across packing groups, shipping names, and regime symbols. Primary key is a surrogate `entryId`; natural key is `(identificationNumber, properShippingName, packingGroup, symbolScope)`.

```json
{
  "entryId": "hmt_un1219_pgii_core",
  "symbolScope": ["none"],
  "properShippingName": "Isopropanol",
  "psnItalicizedTerms": ["isopropyl alcohol"],
  "hazardClass": "3",
  "hazardClassEnum": "class_3_flammable_liquid",
  "forbidden": false,
  "identificationNumber": "UN1219",
  "packingGroup": "II",
  "labelCodes": ["3"],
  "specialProvisions": ["IB2", "T4", "TP1"],
  "packagingAuthorizations": {
    "exceptions": "173.150",
    "nonBulk": "173.202",
    "bulk": "173.242"
  },
  "quantityLimits": {
    "passengerAircraftRail": { "quantity": 5, "unit": "l" },
    "cargoAircraftOnly": { "quantity": 60, "unit": "l" }
  },
  "vesselStowage": { "location": "B", "other": [] },
  "physicalForm": "liquid",
  "physicalFormProvenance": "derived_section",
  "isNos": false,
  "requiresTechnicalName": false,
  "preferOverEntries": [],
  "citation": "49 CFR §172.101, entry: Isopropanol",
  "sourceRowFingerprint": "sha256:..."
}
```

**Field semantics**

- `symbolScope` (col 1): `none` | `D` (domestic-only PSN) | `I` (international) | `A` (air-only regulation) | `W` (water-only) | `G` (generic — technical name required per §172.203(k)) | `plus` ("+" fixes PSN/class/PG regardless of definition match). Engine uses this with the request lane/regime.
- `forbidden`: col 3 = "Forbidden" → material may not be offered for transport at all; engine short-circuits with a blocking violation.
- `quantityLimits`: values are quantity+unit, `"forbidden"`, or `"no_limit"`. Consumed by mode tier: `passengerAircraftRail` gates `passenger_and_cargo_aircraft`; `cargoAircraftOnly` gates `cargo_aircraft_only`; ground is ungated at this tier (governed by packaging sections instead).
- `packagingAuthorizations`: **section references only** (or `"none"`). Thresholds live in `packaging_section_rules` (§4). This indirection is deliberate — see Design Principles #3.
- `physicalForm`: `liquid` | `solid` | `gas` | `indeterminate`, with `physicalFormProvenance`: `derived_psn` | `derived_section` | `curated` | `indeterminate`. Powers unit-family enforcement (contract decision #3); `indeterminate` entries skip that enforcement rather than guess.
- `isNos` / `requiresTechnicalName` / `preferOverEntries`: n.o.s. handling. `preferOverEntries` on *specific* entries lists generic entries they supersede — the classifier uses this to demote n.o.s. candidates when a specific match exists.
- `psnItalicizedTerms`: italicized (non-PSN) synonym text from the table — feeds `synonyms.json`, never valid as a declared PSN.
- `sourceRowFingerprint`: hash of the raw parsed eCFR row — anchors drift detection to source text, not to our normalization.

**Resolution contract for `/validate`:** the request identity tuple must resolve to exactly one `entryId` for the request's regime. Zero matches → `IDENTITY_MISMATCH`. Multiple matches (e.g., PG omitted on a multi-PG number) → `AMBIGUOUS_HMT_ENTRY` (new input-error code, added to contract §3.4). Payloads originating from `/classify` are always fully resolved.

---

## 4. `packaging_section_rules` — §173 Exception & Packaging Sections

Each record encodes one referenced section (or subsection) as parameterized thresholds. HMT rows point here via `packagingAuthorizations`.

```json
{
  "ruleId": "psr_173_150_b_lq",
  "citation": "49 CFR §173.150(b)",
  "sectionKind": "exception_limited_quantity",
  "appliesTo": { "hazardClasses": ["3"], "physicalForms": ["liquid"] },
  "reliefType": "limited_quantity",
  "thresholds": [
    { "packingGroup": "II", "perInnerPackagingMax": { "quantity": 1.0, "unit": "l" } },
    { "packingGroup": "III", "perInnerPackagingMax": { "quantity": 5.0, "unit": "l" } }
  ],
  "packageConstraints": {
    "grossWeightMax": { "quantity": 30, "unit": "kg" },
    "outerPackagingRequirement": "strong_outer_packaging",
    "unSpecPackagingRequired": false
  },
  "modeApplicability": {
    "ground": "eligible",
    "passenger_and_cargo_aircraft": "requires_additional_air_rules",
    "cargo_aircraft_only": "requires_additional_air_rules"
  },
  "markingRequired": "LQ_ground_mark",
  "reliefsGranted": ["labeling_exception", "placarding_exception", "shipping_paper_exception_ground"],
  "encodingStatus": "encoded",
  "notes": "PG I not eligible for LQ under this section."
}
```

**Section kinds (v1):**

| `sectionKind` | Examples | Engine role |
|---|---|---|
| `exception_limited_quantity` | §173.150(b), .151(b), .152(b), .153(b), .154(b), .155(b), .306 | LQ relief determination + per-inner enforcement |
| `exception_excepted_quantity` | §173.4, .4a, .4b | EQ relief determination |
| `exception_consumer_commodity` | ORM-D legacy / §173.150(c) | Domestic-only relief flag |
| `exception_other` | small battery §173.185(c), de minimis §173.4b | Category-specific relief |
| `nonbulk_authorization` | §173.202, .203, .213, etc. | Authorized packaging validation (outer/inner combos, UN performance level X/Y/Z vs PG) |
| `bulk_authorization` | §173.242 etc. | Stored, out of v1 evaluation scope (parcel focus) → `not_encoded` behavior |

Non-bulk authorization records enumerate authorized outer/inner packaging combinations mapped to the Mega Method `containerType` / `innerPackagingType` vocabularies, plus required UN performance level per PG. Where the section's combination table is too intricate to encode fully in v1, the record carries `encodingStatus: "partial"` with an `encodedScope` descriptor — the engine validates what's encoded and warns on the remainder.

---

## 5. `segregation_matrix` — §177.848(d) Highway Segregation

One record per ordered-normalized class/division pair, plus the table's applicability preconditions and footnote overlays.

```json
{
  "matrixId": "seg_4.3_vs_8_liquid",
  "classA": "4.3",
  "classB": "8",
  "classBQualifier": "liquids_only",
  "value": "X",
  "meaning": "may_not_be_loaded_transported_or_stored_together",
  "citation": "49 CFR §177.848(d)",
  "footnotes": [],
  "packageLevelApplicable": true
}
```

**Applicability preconditions** (encoded once as `segregation_matrix_meta`):

```json
{
  "citation": "49 CFR §177.848(a)-(c)",
  "appliesOnlyWhen": "materials_require_labeling",
  "exemptions": [
    { "condition": "limited_quantity_relief_active", "citation": "§177.848(a)", "effect": "matrix_not_applicable" }
  ],
  "valueLegend": {
    "X": "may_not_be_loaded_transported_or_stored_together",
    "O": "may_not_be_loaded_together_unless_separated_per_848_e",
    "*": "see_class_1_intro_provisions",
    "blank": "no_restriction"
  }
}
```

Engine semantics for **within-package** evaluation (contract decision #5): `X` between any two items in one package → blocking violation. `O` requires physical separation that is impossible within a single outer packaging → also blocking *at package level*, with the citation explaining the distinction. `*` (Class 1 explosives compatibility groups) → v1 emits `not_evaluated` warning (explosives compatibility-group logic deferred). The LQ exemption precondition is honored: if all items in the package have active LQ relief, matrix findings downgrade per §177.848(a), with an info note.

Class 1 same-class compatibility (§177.848(f) compatibility-group table) is stored as a sibling table with `encodingStatus: not_encoded` in v1 → any multi-item package containing Class 1 yields `not_evaluated` warnings rather than silence.

---

## 6. `chemical_incompatibility` — §173.24(e) Supplemental Table

Class-level segregation is necessary but not sufficient: §173.24(e)(2) prohibits packing materials in the same outer packaging when they could react dangerously, even where the class matrix is silent. This is a **curated** table (the regulation states the principle; the pairs are compiled from PHMSA guidance and industry references) — every record flags `curated: true` with a `sourceBasis`.

```json
{
  "incompatibilityId": "chem_acids_cyanides",
  "groupA": { "selector": "tag", "value": "acid" },
  "groupB": { "selector": "tag", "value": "cyanide" },
  "hazard": "generates_hydrogen_cyanide_gas",
  "severity": "blocking",
  "citation": "49 CFR §173.24(e)(2)",
  "curated": true,
  "sourceBasis": "PHMSA guidance; standard chemical incompatibility references"
}
```

Selectors: `tag` (from a `material_tags` assignment on HMT entries — e.g., `acid`, `oxidizer`, `cyanide`, `peroxide`), `hazardClass`, `hazmatId` (explicit pair). Tag assignments live on the HMT entry records (`materialTags: []`) with their own provenance, compiled from PSN patterns + curated list. Coverage here is intentionally conservative in v1: high-confidence, well-documented incompatibilities only; expansion is a data change, not a code change.

---

## 7. `special_provisions` — §172.102

Every SP code gets a record whether encoded or not — this is what makes the engine loud about gaps.

```json
{
  "spCode": "IB2",
  "textVerbatim": "…full regulatory text…",
  "category": "ibc_authorization",
  "encodingStatus": "not_encoded",
  "encodedRuleRef": null,
  "affectsParcelValidation": false,
  "citation": "49 CFR §172.102(c)(4)"
}
```

- `encodingStatus`: `encoded` | `partial` | `not_encoded`
- `affectsParcelValidation`: triage flag — many SPs (IB*, T*, TP* series) govern IBC/portable-tank transport and are irrelevant to parcel validation. These are marked `false` and *suppressed* from warnings, so customers aren't spammed about tank provisions on a 30 kg box. SPs that plausibly affect parcels and are unencoded surface as `SPECIAL_PROVISION_NOT_EVALUATED` warnings (per contract).
- Encoding priority: rank by frequency across target commodity catalogs (McKesson pharma/chem set as the first concrete prioritization input) → encode top ~30 with `affectsParcelValidation: true`.
- `encodedRuleRef` points to a rule record (rule-engine design doc, next iteration) so SP logic lives in the same evaluated-rule framework as everything else.

---

## 8. `synonyms` — Classification Lookup Corpus

```json
{
  "term": "isopropyl alcohol",
  "termNormalized": "isopropyl alcohol",
  "matchType": "hmt_italicized_synonym",
  "entryIds": ["hmt_un1219_pgii_core"],
  "weight": 0.95,
  "source": "172.101_table_italics"
}
```

`matchType` values: `hmt_italicized_synonym` (from the table itself — highest authority), `cas_number`, `technical_name`, `trade_name` (curated), `common_name` (curated), `token_alias`. CAS mappings compiled from the §172.101 Appendix A/B lists plus curated additions. The classifier's ranking pipeline (contract §4.3) consumes this table plus `isNos`/`preferOverEntries` from HMT entries; classification behavior therefore versions with the edition — a given `classificationId` is reproducible from bundle + input alone.

---

## 9. `changelog.json` — Drift Report

Generated per compile against the prior edition; gates publication.

```json
{
  "priorEdition": "49CFR-2025-07-01",
  "changes": [
    {
      "table": "hmt_entries",
      "entryId": "hmt_un3480_pgii_core",
      "changeType": "modified",
      "fieldsChanged": ["specialProvisions", "quantityLimits.cargoAircraftOnly"],
      "sourceDiff": "…",
      "impact": "classificationIds minted against prior edition for this entry become stale"
    }
  ],
  "summary": { "added": 3, "removed": 1, "modified": 14 }
}
```

Entries whose identity-relevant fields changed feed the `CLASSIFICATION_ID_STALE_EDITION` behavior defined in the contract.

---

## 10. Compilation Pipeline

The HMT and related tables are built **from scratch from eCFR source data** — there is no pre-existing baseline dataset. Correctness is established by the verification layers below, not by reconciliation against prior artifacts.

```
Pinned source snapshots (checked into repo as fixtures):
  A. eCFR API XML   — GET /api/versioner/v1/full/{date}/title-49.xml (ecfr.gov)
  B. govinfo bulk XML — Title 49, same date (independent GPO rendering)
   │  parse (both sources, independently)
   ▼
Raw structured rows (+ sourceRowFingerprint per row)
   │  normalize (enum mapping, unit canonicalization, PSN/italics split)
   ▼
Candidate tables
   │  verify ── Layers 1–4 (below); Layer 1–2 failures block the compile
   │            subsequent compiles additionally diff vs. prior edition (drift report)
   ▼
Human review queue (sampling results + all drift diffs require signoff)
   │  publish
   ▼
Immutable edition bundle (manifest + checksums) → artifact registry → engine deploys pin an editionId
```

### 10.1 Full-column ingestion mandate

The compiler ingests the **complete §172.101 table**, including columns not evaluated in v1 — re-parsing later to add a column is pure waste:

| Column | Content | Parsing notes |
|---|---|---|
| 1 | Symbols: `+`, `A`, `D`, `G`, `I`, `W` | Multiple symbols per entry possible |
| 2 | Proper shipping name | Roman text = legal PSN; *italic* text = descriptive/synonyms → captured separately as `psnItalicizedTerms`. This distinction is load-bearing. |
| 3 | Hazard class or division | Includes literal `Forbidden` |
| 4 | Identification number | `UN\d{4}` or `NA\d{4}`, prefix preserved |
| 5 | Packing group | I / II / III / **null** (e.g., many Class 9 articles) — null is a legitimate value in identity resolution, not missing data |
| 6 | Label codes | Ordered list, first = primary; includes `None` |
| 7 | Special provisions | Code list |
| 8A/8B/8C | Exceptions / Non-bulk / Bulk | §173 section refs or `None` |
| 9A/9B | Passenger aircraft/rail / Cargo aircraft only | Quantity+unit, `Forbidden`, or `No limit` |
| 10A/10B | Vessel stowage location / other provisions | Stored, unevaluated in v1 |

Also ingested in the same pass (stored as supplemental tables, `not_evaluated` in v1):
- **§172.101 Appendix A** — hazardous substances + Reportable Quantities (future RQ-marking determination; doubles as CAS/synonym enrichment source)
- **§172.101 Appendix B** — marine pollutants

### 10.2 Verification without a baseline (four layers)

| Layer | Kind | Gate | Description |
|---|---|---|---|
| 1. Invariant suite | Automated | **Blocking** | Structural rules the parsed table must satisfy: every entry has class or `Forbidden`; PG ∈ {I,II,III,null}; ID matches `UN\d{4}\|NA\d{4}`; every col-8 reference resolves to a real §173 section; 9A/9B values parse cleanly; label codes ∈ known set; no duplicate natural keys. |
| 2. Dual-source cross-check | Automated | **Blocking** | eCFR API XML and govinfo bulk XML parsed independently (different GPO rendering pipelines); any cell-level disagreement routes to review. |
| 3. Known-value smoke tests | Automated | Blocking | ~50 hand-authored fixture entries verified character-by-character against the printed CFR, covering pathological cases: multi-PG numbers (UN1993), null-PG entries, `Forbidden` rows, `G` entries, `+` entries, mid-PSN italics, D/I paired duplicates. Permanent regression suite. |
| 4. Stratified human sampling | Manual | First compile signoff | ~150 entries sampled across hazard classes, reviewed against ecfr.gov rendering. Bounded one-time cost; repeated only when the parser materially changes. |

Layers 1–3 run on **every** compile — they are the permanent quality gate, not just bootstrap verification.

Pipeline notes:

1. **Pinned snapshots, not live endpoints.** Compiles run against source XML snapshots committed to the repo as fixtures (with retrieval date + URL recorded), never against live ecfr.gov/govinfo endpoints — reproducibility of any edition from its inputs is a hard requirement. Fetching a new snapshot is a deliberate, reviewed act that begins a new compile.
2. **Curated tables** (`chemical_incompatibility`, trade-name synonyms, physical-form overrides, material tags) live in a source-controlled overlay repo merged at compile time — regulatory data and editorial data have different change-review workflows but ship in one bundle.
3. **Cadence.** HMR amendments are infrequent (a few final rules/year). Quarterly scheduled compiles + event-driven compiles on Federal Register HMR final-rule publication. Engine supports serving N and N-1 editions simultaneously for pinned-edition replay (audit support).
4. **Unit canonicalization at compile time:** all thresholds stored in SI (l, kg); request-side unit conversion (oz→ml etc.) happens in the engine's input normalizer against a fixed conversion table. No density conversions anywhere (contract decision #3).

---

## 11. Contract Deltas Introduced by This Document

1. New input-error code **`AMBIGUOUS_HMT_ENTRY`** — identity tuple resolves to multiple HMT rows (typically PG omitted on multi-PG identification numbers). Remediation message instructs supplying `packingGroup` and exact PSN, or using `/classify`.
2. `hmtEdition` in API responses formally renamed **`hmrEdition`** (the bundle covers more than the HMT). Alias maintained if needed.
3. Segregation findings may be **downgraded when LQ relief is active** per §177.848(a) — response carries an info note explaining the downgrade with citation.
4. Findings gain an optional `sourceBasis: "curated"` indicator when derived from curated (non-verbatim-regulatory) tables, preserving audit honesty.

---

## 12. Open Items for Next Iterations

1. **Rule engine evaluation model** — rule interface consuming these tables, tier ordering, short-circuit semantics, SP rule plug-ins, carrier overlay composition (`ruleSource`).
2. **Non-bulk authorization vocabulary mapping** — full mapping between §173 packaging terms and Mega Method `containerType`/`innerPackagingType` enums; identify gaps requiring enum extensions.
3. **Material tag curation process** — who owns the curated overlay repo, review SLAs.
4. **Classifier calibration dataset** — assemble labeled description→entry pairs (McKesson catalog candidate) for confidence threshold tuning.
