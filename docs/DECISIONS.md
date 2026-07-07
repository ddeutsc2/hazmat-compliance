# DECISIONS.md — Implementation Decision Log

Per the build brief §5.3 and the top-of-brief conflict rule: where the design
docs are silent, the simplest choice consistent with their principles
(deterministic, cited, loud about gaps, fail closed) is taken and recorded here.
Where regulation text seems to conflict with a design doc, or an authored record
requires interpretation, it is recorded here with a review flag — never a quiet
choice.

Format: one entry per decision, newest last.

---

## D-0001 — Repo root is the existing `hazmat-compliance` git repo, not a nested `hazmat-engine/`

**Milestone:** M0
**Context:** The brief §2 draws the layout under a `hazmat-engine/` root. The build
is happening inside an already-initialized git repo named `hazmat-compliance`.
**Decision:** Create the layout (`docs/`, `fixtures/`, `compiler/`, `data/`,
`engine/`, `classifier/`, `api/`, `demo/`) directly at the repo root rather than
nesting a redundant `hazmat-engine/` directory inside it. The `build-reference/`
copy of the design docs is preserved; the authoritative in-repo copy lives in
`docs/` per the brief.
**Consistency with principles:** Cosmetic; no engine behavior affected.

## D-0002 — Python 3.13 runtime (brief specifies 3.12)

**Milestone:** M0
**Context:** Brief §2 pins Python 3.12; the build environment provides 3.13.2.
**Decision:** Target `>=3.12` (works on 3.13). No 3.13-only features used. If a
3.12 environment is later required, nothing in the codebase blocks it.

## D-0003 — Pydantic models mirror the contract JSON one-to-one; camelCase on the wire

**Milestone:** M0
**Context:** Contract §3 payloads are camelCase (`packageReferenceIdentifier`,
`hazmatInfo`, `perInnerPackagingQuantity`). Brief §2: "models mirror the contract
JSON one-to-one."
**Decision:** Wire field names are camelCase exactly as the contract shows.
Python attributes are snake_case with `alias`/`serialization_alias` via a shared
`CamelModel` base (`populate_by_name=True`, `alias_generator=to_camel`). Round-trip
tests assert byte-for-byte key fidelity against the contract examples.
**Loud-about-gaps note:** unknown request fields are ignored where the contract
says extra fields are accepted (e.g. full `CSAddress`), and forbidden elsewhere;
see model `model_config` per class.

## D-0004 — `hmrEdition` is the canonical response field; `hmtEdition` accepted as input alias

**Milestone:** M0
**Context:** Reference-data schema §11.2 formally renames `hmtEdition` →
`hmrEdition` (the bundle covers more than the HMT) and says "alias maintained if
needed." Contract §3.3 examples still show `hmtEdition`.
**Decision:** Responses emit `hmrEdition`. The request-side edition-pin field
(NFR §3) is `hmrEdition`. `hmtEdition` is accepted as a read alias on input for
back-compat. This is a contract delta already sanctioned by the schema doc; no
new review flag needed. The contract-doc JSON examples still show `hmtEdition`;
the extracted fixtures in `fixtures/contract_examples/` use `hmrEdition` (the one
sanctioned edit), noted in that directory's README.

## D-0005 — Contract DTOs live in a top-level `models/` package

**Milestone:** M0
**Context:** Brief §2's layout lists `engine/`, `classifier/`, `api/` but no
`models/`. The request/response DTOs are the shared wire vocabulary consumed by
all three.
**Decision:** Put the Pydantic contract models in a top-level `models/` package
(`base`, `validate`, `classify`, `errors`) rather than duplicating or burying
them in one consumer. The pure engine core still operates on its own plain data
structures downstream; `models/` is strictly the boundary contract.
**Consistency with principles:** One source of truth for the contract; keeps the
engine's purity intact (it does not depend on FastAPI/HTTP concerns).

## D-0007 — "Initially all-failing" M1 golden tests are encoded as `xfail`

**Milestone:** M1
**Context:** Brief M1 DoD: "CI runs them as (initially all-failing) tests." A
literally-failing suite on `main` breaks CI for every unrelated change until M4.
**Decision:** The behavioral layer of each golden scenario is `pytest.xfail`
(non-strict) while the engine raises `NotImplementedError`. This keeps CI green,
records each scenario as not-yet-passing, and — because non-strict — surfaces a
scenario that starts passing as `XPASS`, the explicit signal to promote it to a
hard assertion. A separate *structural* layer runs as a real (passing) assertion
now, so malformed spec fixtures fail immediately. This satisfies the intent
(executable spec exists, unimplemented) without a permanently-red pipeline.
**Review flag:** none — encoding choice, no regulatory judgment.

## D-0008 — Smoke/golden fixture authoring is gated on source data + M1 review

**Milestone:** M1
**Context:** Working-agreement #3 forbids silent regulatory judgment by the
implementer; the smoke entries must be verified character-by-character against
the printed CFR and the golden expected-outputs approved (brief M1 checkpoint).
**Decision:** The M1 *harness* (fixture schemas, loaders, runners, CI wiring) is
built now, but the ~50 smoke entries and ~40 golden scenarios are NOT fabricated
ahead of the pinned Title 49 snapshots (`fixtures/source/`, supplied by David)
and the review checkpoint. Placeholders would be indistinguishable from verified
data downstream, which the design forbids. Authoring begins once source lands.

## D-0009 — v1 source is eCFR-only; govinfo second source (layer 2) is deferred — ⚠ REVIEW FLAG

**Milestone:** M1/M2
**Context:** reference-data-schema §10.2 makes **layer 2 (dual-source
cross-check)** a *blocking* verification layer: eCFR API XML and govinfo bulk XML
are parsed independently and any cell-level disagreement routes to review. Per
David's direction, the fetch script (`compiler.fetch_source`) currently pulls the
**eCFR source only** (Title 49 parts 170–180, `?part=` scoped). The govinfo bulk
XML is not yet fetched (`source_manifest.json` → `sources.govinfo.status:
not_fetched`).
**Decision — RESOLVED (David, option b):** for the v1 POC, verification **layer 2
(dual-source cross-check) is relaxed from blocking to warning-only**, and v1
compiles from the **eCFR source alone**. Consequences, accepted:
  - The compiler still *runs* a layer-2 step, but with only one source present it
    emits an informational/`warning`-level coverage note ("second source not
    supplied; cell-level cross-check not performed") rather than blocking the
    compile. If a govinfo snapshot is later added, the same step upgrades to the
    designed blocking cross-check with no code change.
  - Correctness for v1 therefore leans harder on the remaining gates, which stay
    **blocking**: layer 1 (structural invariants), layer 3 (~50-entry smoke gate
    verified against the printed CFR), and layer 4 (David's stratified sampling).
  - `manifest.coverage` records the single-source posture so it can't be mistaken
    for a cross-checked edition; `source_manifest.json` keeps `govinfo.status`.
**Why this was flagged:** it trades away a designed correctness gate, so per
working-agreement #3 it is a logged decision, not a quiet choice. The blocking
posture is recoverable simply by supplying the second source later.

## D-0006 — Round-trip fidelity via `exclude_unset`, not `exclude_none`

**Milestone:** M0
**Context:** The contract's `info` finding carries only `code`/`severity`/
`message`, while the top-level response carries `validationId: null` explicitly.
A global `exclude_none` would wrongly drop `validationId`; always-emit would
wrongly add empty keys to the `info` finding.
**Decision:** `CamelModel.to_wire()` uses `model_dump(by_alias=True,
exclude_unset=True)`. Whatever keys were present on input reappear (including
explicit nulls); unsupplied optionals stay absent. This is the mechanism that
makes the M0 round-trip exact and is the intended serialization for API
responses (the engine sets exactly the fields it means to emit).

## D-0010 — PSN is the full printed cell text; italic runs are captured separately — ⚠ DOC-EDIT PROPOSED

**Milestone:** M2
**Context:** reference-data-schema §3/§10.1 says col-2 roman text is the legal PSN
and *italic* text is "descriptive/synonyms" captured as `psnItalicizedTerms`, and
its example shows `properShippingName: "Isopropanol"`, `psnItalicizedTerms:
["isopropyl alcohol"]`. The **actual eCFR rendering contradicts this** in two
load-bearing ways:
  1. UN1219: only the connector "or" is italic; "Isopropyl alcohol" is roman — so
     the entry has two co-equal roman PSNs, not a PSN + italic synonym.
  2. Identity-bearing text is often italic: e.g. the "*Inhalation hazard zone
     A/B/C/D*" qualifier that distinguishes **four** distinct UN3512 entries, and
     the **entirely-italicized** names of Forbidden materials. A roman-only PSN
     silently merged those four UN3512 rows into one and blanked every Forbidden
     name (observed: 262 empty PSNs, forbidden count wrong).
**Decision:** store `properShippingName` = the **full ordered cell text**
(roman + italic), which always reproduces the printed name and never merges
distinct entries. Italic runs are *additionally* captured in
`psnItalicizedTerms` for synonym enrichment (connectors like "or" are filtered by
the synonym-table stoplist in M3/M5). This reduced duplicate natural keys from
403 → 3 and empty PSNs to 0.
**Doc-edit proposed (working-agreement #5):** amend reference-data-schema §3 to
describe PSN as full-text with a separate italic-terms capture, and replace the
idealized Isopropanol example. Flagged for David.

## D-0011 — entryId is the primary key; natural-key collisions are real and non-blocking — ⚠ REVIEW FLAG

**Milestone:** M2
**Context:** schema §3 declares the natural key `(identificationNumber,
properShippingName, packingGroup, symbolScope)` and §10.2 layer 1 lists "no
duplicate natural keys" as a **blocking** invariant. The real HMT has a small
number of rows (3 in the 2026-07-01 snapshot: UN1744 "Bromine solutions" PG I,
UN1757 "Chromic fluoride, solution" PG III, UN3181) that share all four key
fields but differ in special provisions / packaging — genuine regulatory entries,
not parser artifacts.
**Decision:** the surrogate `entryId` is the true primary key and is unique
(disambiguated by order of appearance). Duplicate *natural* keys are a real
property of the source, so layer 1 **reports** them (into `coverage` + a review
list) rather than hard-blocking the compile. At `/validate` time, an identity
tuple resolving to >1 entry returns the contract's `AMBIGUOUS_HMT_ENTRY` — which
is precisely the designed behavior for these rows.
**Review flag:** these collision rows are on the layer-4 sampling list so David
can confirm they are the expected inhalation-hazard-zone / SP-variant pairs.

## D-0012 — Smoke gate compares CFR-printed fields only; physical_form excluded

**Milestone:** M1/M2
**Context:** The layer-3 smoke gate (§10.2) verifies compiled entries "character-
by-character against the printed CFR." `physicalForm` is a *derived* heuristic
(from class + PSN cues), not a value printed in the §172.101 table, so gating it
would test the heuristic against itself and couple the hand-authored fixtures to
engine logic.
**Decision:** `_SMOKE_FIELDS` (compiler/verify.py) compares only CFR-printed
columns: symbolScope, properShippingName, hazardClass, forbidden,
identificationNumber, packingGroup, labelCodes, specialProvisions. `physicalForm`
is validated instead via coverage counts + the layer-4 sampling review. Smoke
fixtures are authored by transcribing source cells (`fixtures/smoke/_author.py`),
independent of `compiler.normalize`, so layer 3 remains a genuine cross-check.
**Status:** 46 smoke fixtures drafted and passing layer 3; pending David's
ecfr.gov verification (updates D-0008).

## D-0013 — Segregation matrix transcribed faithfully; schema-doc example cell differs from real table

**Milestone:** M3
**Context:** §177.848(d) transcribed via `data/curated/_draft_segregation.py` into
173 records (one per printed non-blank cell) + meta (§177.848(a)-(e) preconditions,
LQ exemption, note A, subsidiary-hazard rule) + the §177.848(f) Class 1 table
(stored `not_encoded`). The transcription is perfectly symmetric (asserted in
conformance tests). The reference-data-schema §5 *example* shows 4.3 vs
8-liquids = `X`; the real table cell is **`O`**. No behavioral conflict: within a
single outer packaging the (e)(3) separation requirement cannot be met, so both
X and O are blocking at package level (schema §5 semantics) — but the doc example
should not be mistaken for data.
**Review flag:** David's cell-by-cell M3 review covers all 173 records
(`data/curated/segregation_matrix.json`) against ecfr.gov.

## D-0014 — §173.150(b)(1): PG I *is* LQ-eligible at 0.5 L (schema-doc note wrong) — ⚠ REVIEW FLAG

**Milestone:** M3
**Context:** The reference-data-schema §4 example record carries
`notes: "PG I not eligible for LQ under this section."` The 2026-07-01 regulation
text says otherwise: §173.150(b)(1) grants flammable liquids PG I an LQ at inner
packagings ≤ 0.5 L. Working-agreement #3: regulation-vs-doc tension is logged,
never silently resolved.
**Decision:** Encode per the regulation text (PG I → 0.5 L, PG II → 1.0 L,
PG III/combustible → 5.0 L; 30 kg gross). The schema-doc example note appears to
be stale or a simplification. Doc edit proposed alongside D-0010's.

## D-0015 — Synonym corpus is built from HMT cross-reference rows, not italic PSN terms — ⚠ DOC-EDIT PROPOSED

**Milestone:** M3
**Context:** schema §8 sources `hmt_italicized_synonym` records from italic PSN
text. Per D-0010, the real rendering's italic runs are connectors ("or") or
identity qualifiers ("Inhalation hazard zone A") — not synonyms. The HMT's actual
synonym corpus is the 427 index cross-reference rows ("Accellerene, *see*
p-Nitrosodimethylaniline") that the entry parser excludes.
**Decision:** `synonyms.json` is compiled from three sources: (1) curated seeds
(8, e.g. "bleach"→UN1791), (2) cross-reference rows resolved against the PSN
corpus with punctuation-loose + "etc"-stripped matching (323 resolved, 99
unresolved — kept with empty entryIds, loud in coverage), (3) roman " or "
alternate names split from PSNs ("Isopropyl alcohol"→UN1219). matchType
`hmt_cross_reference` replaces the doc's `hmt_italicized_synonym` as the
table-sourced tier; weights preserved from the doc's hierarchy.
**Doc-edit proposed:** schema §8 matchType list + sourcing description.

## D-0016 — LQ threshold findings are blocking only when the package depends on the relief

**Milestone:** M4
**Context:** Exceeding an LQ inner limit is not per se a violation — a shipper
with UN-spec packaging attested ships fully regulated and never invokes §173.150.
But the contract's example finding (`LQ_INNER_QUANTITY_EXCEEDED`, blocking)
implies threshold failures do block. Reconciliation: they block exactly when the
package *needs* the relief.
**Decision:** Tier-2 threshold evaluation emits blocking `LQ_INNER_QUANTITY_
EXCEEDED` / `LQ_GROSS_WEIGHT_EXCEEDED` only when `attestations.unSpecPackaging`
is false (no relief ⇒ no lawful packaging basis). When attested, thresholds
surface only through the tier-3 determinations (`eligible: false` with reasons)
plus the stub-section warning. The generic `UN_SPEC_PACKAGING_NOT_ATTESTED`
finding is dependency-suppressed when a quantitative threshold failure already
explains the package, so the response names the actionable root cause.

## D-0017 — Division 2.3 / 6.1 inhalation-zone qualifiers assumed most-restrictive — ⚠ REVIEW FLAG

**Milestone:** M4
**Context:** §177.848(d) rows/columns qualify 2.3 by hazard zone (A/B) and 6.1 by
"liquids PG I Zone A"; the request schema does not carry hazard zones.
**Decision:** Fail-closed direction: 2.3 items are evaluated as Zone A (most
restrictive) with an explicit info `SEGREGATION_ZONE_ASSUMED`; 6.1 items map to
the "liquids PG I Zone A" row only when PG I + liquid (zone assumed). May
over-block borderline 2.3-Zone-B packages — flagged for David; the fix is a
request-schema zone field (phase 2), not silent relaxation.

## D-0018 — Forbidden materials are referenced by empty hazmatId + exact PSN

**Milestone:** M4
**Context:** Forbidden §172.101 rows have no identification number, but
`hazmatInfo.hazmatId` is required and identity resolution is ID-first. A
forbidden material must be referenceable or /validate can never block it.
**Decision:** `hazmatInfo.hazardClass` became Optional; a request with
`hazmatId: ""` resolves against the (real) empty-ID group of forbidden entries by
exact PSN match → `FORBIDDEN_MATERIAL` blocking + downstream suppression. The
classifier (M5) emits forbidden candidates with `hazmatId: ""` accordingly.

## D-0019 — evaluateAllModes air entries return not_evaluated: IATA_REGIME_OUT_OF_SCOPE_V1

**Milestone:** M4
**Context:** v1 encodes air only where the HMT models it (9A/9B). The contract
§3.3 example shows air modes in the mode map as `not_evaluated` with reason
`IATA_REGIME_OUT_OF_SCOPE_V1`.
**Decision:** The mode map reproduces the contract example exactly (air →
not_evaluated). A *declared* air mode is still evaluated for what IS encoded
(9A/9B forbidden + numeric limits) and always carries a blanket
`AIR_EVALUATION_PARTIAL_V1` warning — necessary-but-not-sufficient, loud.
International lanes skip rule evaluation entirely and warn
(`INTERNATIONAL_REGIME_NOT_EVALUATED`) — no false 49 CFR assurance (contract §6.2).

## D-0020 — Matcher precision guards beyond the doc's tier table

**Milestone:** M5
**Context:** The matcher doc fixes evidence tiers E1–E7 but leaves three
precision holes discovered against the real corpus.
**Decisions:**
  1. **Single-significant-token entries cap at E7.** "Cotton" sharing one word
     with "cotton t-shirt" is not a strong token match; E6 (0.68) requires ≥2
     significant PSN tokens all present. Exact-PSN/synonym tiers still catch
     single-word materials typed alone ("Acetone" → E3).
  2. **`token_alias` seeds score at the fuzzy tier** (min(0.55, seed weight)),
     not E5 — a bare "peroxide" hint must never combine with modifiers into an
     auto-confirm.
  3. **Generic " or "-fragments are not alternate names**: "Nicotine
     hydrochloride, liquid or solution" must not index "solution" as a synonym
     (it produced 0.91 false candidates). Curated stoplist in the compiler.

## D-0021 — Concentration bands: only bands with a real lower bound decide family selection — ⚠ REVIEW FLAG

**Milestone:** M5
**Context:** Parsed PSN bands measure different things: the peroxide ladder's
"more than 40% but not more than 60%" grades the primary substance, while
UN3149's "with not more than X% peroxyacetic acid" caps a *secondary*
constituent (min=0). Treating cap-qualifiers as deciding bands made a 3% H2O2
query select UN3149 and blocked the not-regulated outcome.
**Decision:** Family selection and the below-lowest-band → `notRegulated` path
use only bands with min > 0; min=0 cap bands neither win selection nor set the
regulatory floor. When notRegulated fires, family members whose only evidence is
the family-name match are dropped with it. Band substance attribution (which
constituent a band measures) is a phase-2 parser upgrade; flagged since a min>0
band about a secondary constituent would still be treated as deciding.

## D-0022 — Golden suite caught cross-process nondeterminism (set-order tiebreak)

**Milestone:** M5
**Context:** Token-index candidate ties were ordered by Python set iteration,
which is hash-randomized per process. Single-process property tests passed;
the frozen goldens failed on re-run — exactly the class of defect the
executable-spec design exists to catch.
**Decision:** All candidate orderings tie-break on entryId. CI-verified across
multiple PYTHONHASHSEED values. Determinism claims for the matcher now mean
cross-process, not just within-process.

## D-0023 — §173.27 air rules encoded from the pinned source; engine 1.1.0 — ⚠ REVIEW FLAG

**Milestone:** post-M6 (customer feedback: `AIR_EVALUATION_PARTIAL_V1`)
**Context:** A customer whose process flow adheres to 49 CFR for air (not IATA)
needs air packaging and air LQ evaluation. §173.27 and Part 175 are in the
pinned 2026-07-01 snapshots (`fixtures/source/part173/175`).
**Decision (David, full-encode option):** encode §173.27 into a new curated
table `data/curated/air_transport_rules.json` + evaluators in `engine/air.py`:
  - **(a)** PG III with primary/subsidiary 4.1/4.2/4.3/5.1/8 → PG II performance
    level required by air (applied in the tier-5 cert-code check).
  - **(b)** already encoded (9A/9B forbidden + numeric limits, v1.0).
  - **(c)/(d)/(e)** pressure, closures, absorbent: applicability computed;
    capability not attestable in the v1 request schema → targeted warning
    `AIR_PACKAGING_REQUIREMENT_NOT_ATTESTABLE` (loud, never a silent pass).
  - **(f) Tables 1/2** per-inner caps for fully-regulated (attested) combination
    packagings, bracketed by the item's 9A/9B limit; >220 L / >200 kg carve-out.
  - **(f)(2) + Table 3** air LQ: eligibility list (A)-(G), inner/outer limits
    with subsidiary-risk and UN-id overrides, 30 kg gross, `LQ_air_Y_mark`.
    Air LQ = ground-section LQ (col 8A) AND §173.27(f)(2); the tier-3
    determination is overlaid for declared air modes. Blocking thresholds
    follow D-0016 (fire only when the package depends on the relief).
  - Kit/§173.230-referred rows (Class 2, 5.2, UN3316/3269/3476-3479, ID8000)
    are `evaluable:false`/`referTo` → `AIR_LQ_SECTION_REFERRED` warning.
  - `AIR_EVALUATION_PARTIAL_V1` **code kept** (consumer stability), message and
    details updated (`air_scope_partial_v2`): remaining gaps are Part 175
    operator/acceptance duties, marking/labeling verification, §172.204(c)(3)
    certification, and referred sections. D-0019 mode-map behavior unchanged.
**Review flag:** the Table 1/2/3 transcription
(`data/curated/air_transport_rules.json`) needs David's cell-by-cell review
against ecfr.gov, like the D-0013 segregation review. Golden suite regenerated
under engine 1.1.0 (all digests shift); behavioral diffs are confined to
air-mode scenarios + the reworded performance-level message.

## D-0024 — Unknown inner-packaging material: graded enforcement, not most-restrictive

**Milestone:** post-M6
**Context:** Tables 1/2/3 split inner limits by material (glass/earthenware/
fiber vs metal/plastic). `innerPackagingType` is free text and often absent.
**Decision (David):** when the material family is unknown, exceeding the
*permissive* (metal/plastic) column is blocking; exceeding only the *strict*
column emits `AIR_INNER_LIMIT_MATERIAL_DEPENDENT` /
`AIR_LQ_INNER_LIMIT_MATERIAL_DEPENDENT` warnings asking for a recognizable
material. Unlike D-0017 (forced binary matrix cell), a graded option exists
here, and over-blocking legal shipments was judged worse than a loud warning.
The air-LQ *determination* uses the permissive column in the same case, with
the warning as the guard.

## D-0025 — innerPackagingType → material-column mapping is a curated keyword heuristic

**Milestone:** post-M6
**Context:** the request field is free text ("glass_bottle", "plastic jar").
**Decision:** `engine.air.inner_material_family` maps by substring cues
(glass/earthenware/ceramic/porcelain/fiber → strict column; metal/steel/
aluminum/tin/plastic/poly/HDPE/LDPE/PET → permissive). Unrecognized → unknown
(D-0024 graded path). Class 9 rows that split metal vs plastic (30 L vs 40 L)
conservatively use the lower value at the family level; the exact split is
retained in the record (`metalPlasticDetail`) for a future finer mapping.

## D-0026 — Air-LQ mixed solid+liquid outer totals are not computed — ⚠ REVIEW FLAG

**Milestone:** post-M6
**Context:** §173.27(f)(2)(i): for mixed-content LQ packages the combined max
net quantity "must be calculated in kilograms" across represented classes.
Counting liquid litres as kilograms is a unit-bridging interpretation the
implementer won't make silently (working-agreement #3).
**Decision:** packages mixing solid and liquid LQ air contents emit
`AIR_LQ_MIXED_CONTENTS_NOT_EVALUATED` (warning, manual review) instead of a
computed total. Single-family aggregates are enforced per Table 3. If David
confirms the 1 L ≡ 1 kg reading, this upgrades to a computed check.
