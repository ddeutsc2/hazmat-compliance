# Hazmat Validation Engine — Classification Matcher v1

**Status:** Draft v1
**Companions:** `hazmat-validation-api-contract-v1.md`, `hazmat-reference-data-schema-v1.md`, `hazmat-rule-evaluation-model-v1.md`
**Purpose:** Detailed design for `POST /api/v1/hazmat/classify` — deterministic fuzzy matching of free-text material descriptions to §172.101 HMT entries. No LLM in v1; the pipeline is reproducible from `(input, editionBundle, matcherVersion)` alone, which is what makes `classificationId` minting sound.

---

## 1. Posture

1. **Proposes, never decides.** Output is ranked candidates; the validation engine only ever consumes a confirmed identity tuple. `requiresConfirmation` is the enforcement mechanism.
2. **Deterministic.** Same description + same edition + same matcher version ⇒ identical candidates, scores, and IDs. No sampling, no external calls.
3. **Explainable.** Every candidate carries `matchBasis[]` — the specific evidence that produced it. No unexplained scores.
4. **Honest about uncertainty.** Confidence is evidence-tiered (ordinal, rule-assigned) in v1, not probabilistic. Calibration is a defined phase-2 upgrade gated on labeled data (§9).
5. **A wrong confident answer is worse than no answer.** Below-floor inputs return `matchStatus: no_match` with zero candidates.

---

## 2. Input Model: Three Modes, One Request Shape

The request shape is **not** `hazmatInfo` — that is the *output* shape, which presumes the answer is known. Input is upstream data:

```json
{
  "materialDescription": "70% isopropyl rubbing alcohol, 16oz bottles",
  "productId": "SKU-123",
  "hints": { "physicalForm": "liquid", "concentrationPercent": 70, "casNumber": null,
             "flashPointCelsius": null, "initialBoilingPointCelsius": null },
  "declared": {
    "hazmatId": null, "properShippingName": null, "packingGroup": null,
    "hazardClass": null, "subsidiaryClasses": null, "technicalName": null
  },
  "regime": "domestic"
}
```

**`declared` (optional)** mirrors the **identity subset** of Mega Method `hazmatInfo` — and only that subset. Packaging facts (`quantity`, `containerType`, `numberOfInnerPackagings`, …) are excluded by design: they contribute nothing to identity and accepting them would blur the service boundary (classify answers *what is this material*; validate answers *is this package legal*).

Three usage modes on this one shape:

| Mode | Input | Behavior |
|---|---|---|
| **Greenfield** | description (+ hints) | Full pipeline as designed |
| **Completion** | description + partial `declared` (e.g., hazmatId from a supplier SDS, no PG) | Declared fields enter as high-tier evidence; pipeline completes the tuple (PG resolution, PSN normalization) |
| **Verification / repair** | description + full `declared` | Classifier audits the tuple; agreement returns the confirmed candidate, disagreement returns corrections. Pairs with `/validate`: an `IDENTITY_MISMATCH` 400 sends the caller here with the same fields to obtain the corrected, fully-resolved candidate and a fresh `classificationId`. |

**Evidence mapping for declared fields:** declared `hazmatId` → E1-equivalent (scopes the candidate set to that number's entries); declared PSN → E3-equivalent; declared class/PG/subsidiaries → filters and modifiers. Declared fields are **evidence, never trusted truth**.

**Contradiction detection:** when declared fields conflict with each other, or with description/CAS evidence (declared `class_8` on a description and hazmatId that agree on Class 3), the response sets `matchStatus: declaration_conflict` and returns candidates annotated with a `corrections` block naming each declared field that disagrees and its proposed value with evidence. Bad upstream data is surfaced and repaired — never silently laundered into a confident candidate.

---

## 3. Pipeline

```
description (+ hints, + declared)
  │ 1. normalize
  │ 2. deterministic extraction  (UN/NA, CAS, %, physical-form cues; declared-field intake)
  │ 3. candidate generation      (exact → synonym → token index → trigram)
  │ 4. candidate expansion       (sibling PG rows, D/I regime variants)
  │ 5. scoring                   (evidence tiers + hint/declared modifiers + specificity + contradiction checks)
  │ 6. PG resolution             (criteria tables when hints suffice)
  │ 7. gating & assembly         (thresholds, top-N, flags, classificationIds)
  ▼
candidates[] | no_match | declaration_conflict
```

### 3.1 Normalization

- Unicode/case folding; punctuation splitting that **preserves chemical tokens** (no stemming of formulas; `1,1,1-trichloroethane` survives intact)
- Spelling-variant folding: `sulfur/sulphur`, `aluminum/aluminium`, `caesium/cesium` — the HMT itself is inconsistent across eras
- Unit/quantity strings extracted and set aside (pack size is not identity: "16oz bottles" informs nothing about which entry)
- Marketing-noise stoplist (curated): `premium`, `industrial grade`, `multi-pack`, brand suffixes

### 3.2 Deterministic extraction (highest-authority evidence)

| Pattern | Effect |
|---|---|
| `UN\d{4}` / `NA\d{4}` in text | Near-authoritative: candidate set = that number's entries |
| CAS number (text or `hints.casNumber`) | Near-authoritative via CAS→entry map (Appendix A + curated) |
| Concentration (`70%`, `hints.concentrationPercent`) | Feeds concentration-banded entry selection (§6) and PG resolution |
| Form cues (`solution`, `powder`, `granular`, `molten`, `aerosol`) | Sets/overrides inferred physical form for filtering |

### 3.3 Candidate generation (in evidence order)

1. **Exact PSN match** (normalized)
2. **Synonym table**: HMT-italicized terms > technical names > curated trade/common names (per `matchType` weights in `synonyms.json`)
3. **Token inverted index**: multi-token overlap against PSN corpus, IDF-weighted so `acid` matters less than `chromic`
4. **Trigram similarity**: floor-thresholded (default 0.55) catch-all for misspellings; fuzzy-only candidates are confidence-capped (§4)

### 3.4 Candidate expansion

- Matched entry → **all sibling PG rows** of the same identification number + PSN (PG resolution happens later, not by text luck)
- D/I regime pairs expand together; regime filter applies at gating (domestic default; international regime returns the I-variant with a regime note)

---

## 4. Scoring: Evidence Tiers

Base confidence comes from the *strongest single evidence class*, not additive soup:

| Tier | Evidence | Base confidence |
|---|---|---|
| E1 | UN/NA number explicit in input | 0.97 |
| E2 | CAS exact match | 0.95 |
| E3 | Exact PSN match | 0.92 |
| E4 | HMT-italicized synonym exact | 0.88 |
| E5 | Technical-name / curated trade-name exact | 0.80 |
| E6 | Strong token match (all significant tokens) | 0.68 |
| E7 | Partial token / trigram fuzzy | ≤ 0.55 (**hard cap**) |

**Modifiers (bounded, ±0.10 total):**
- Hint agreement (physical form matches entry, concentration inside entry band): up to +0.06
- Hint contradiction (form cue says solid, entry is liquid-only): −0.15 **and** forces `requiresConfirmation`
- N.O.S. demotion: when any specific entry (via `preferOverEntries` or higher-tier evidence) is present, `isNos` candidates are demoted −0.20 and never auto-confirm
- Multi-candidate ambiguity at the same tier (two E5 trade names → different entries): both forced to `requiresConfirmation`

**Thresholds (matcher config, versioned):**
- `autoConfirm`: ≥ 0.85 → `requiresConfirmation: false` (still a proposal; the confirming actor is the caller)
- `floor`: < 0.35 → candidate dropped
- All candidates dropped → `matchStatus: no_match`

Determinism note: tiers and modifiers are fixed tables in matcher config; scores are lookups, not learned weights.

---

## 5. Packing Group Resolution — `pg_assignment_criteria` (new reference table)

Text cannot legally assign PG; Part 173 criteria can. New edition-bundle table:

```json
{
  "criteriaId": "pgc_class3_173_121",
  "hazardClass": "3",
  "citation": "49 CFR §173.121(a)",
  "criteria": [
    { "packingGroup": "I",  "when": { "initialBoilingPointCelsius": { "lte": 35 } } },
    { "packingGroup": "II", "when": { "flashPointCelsius": { "lt": 23 }, "initialBoilingPointCelsius": { "gt": 35 } } },
    { "packingGroup": "III","when": { "flashPointCelsius": { "gte": 23, "lte": 60 }, "initialBoilingPointCelsius": { "gt": 35 } } }
  ],
  "requiredHints": ["flashPointCelsius", "initialBoilingPointCelsius"],
  "encodingStatus": "encoded"
}
```

Resolution behavior when a matched identification number spans multiple PGs:

1. **Hints sufficient** (all `requiredHints` present): apply criteria → single PG candidate; `matchBasis` cites the criteria record (`"PG II per §173.121(a): flash point 12°C < 23°C, IBP > 35°C"`).
2. **Hints insufficient**: one candidate **per PG row**, each `requiresConfirmation: true`, plus a `disambiguation` block naming exactly which hints would resolve it.
3. **Criteria not encoded for that class** (v1 encodes Class 3 §173.121 and Class 8 §173.137; others as authored): behavior (2) with `disambiguation.reason: "criteria_not_encoded"`.

`hints` schema additions (contract delta): `initialBoilingPointCelsius`, and the existing `flashPointCelsius` becomes consumed rather than reserved.

---

## 6. Concentration-Banded Entries

Some materials map to different entries/PGs by concentration (hydrogen peroxide is the canonical case: distinct entries at >60%, 20–60%, 8–20%, <8% ranges). Where the PSN encodes bands ("...with not less than X% but not more than Y%"), the compiler parses them into a structured `concentrationBands` field on the HMT entry (with `encodingStatus: partial` fallback where prose defeats parsing). Matcher behavior:

- Concentration hint inside exactly one band → that entry, band cited in `matchBasis`
- Hint outside all bands or absent on banded families → all band entries returned, `requiresConfirmation: true`, `disambiguation` requests concentration
- Below-lowest-band concentrations (e.g., peroxide <8%) may resolve to **not regulated** — returned as an explicit `notRegulated` candidate with citation, never as silence

---

## 7. Edge Behaviors (product decisions)

| Case | Behavior |
|---|---|
| **Forbidden materials** | Fully classified and returned with `forbidden: true`, prominent. Classification of a forbidden material is the classifier's highest-value output — it stops the shipment before packout. Downstream `/validate` blocks it; the classifier's job is to find it. |
| **No match** | `matchStatus: no_match`, empty candidates, plus `nearMisses[]` (below-floor, max 3, clearly labeled) for human triage. Never force a bad match. |
| **G-symbol (n.o.s. technical-name) entries** | Candidate carries `technicalNameRequired: true` (§172.203(k)). Contract delta: `hazmatInfo.technicalName` optional field; `/validate` emits warning `TECHNICAL_NAME_MISSING` for G-entries without it. |
| **Multi-material descriptions** ("first aid kit", "cleaning bundle: bleach + ammonia") | Detected via conjunction/kit cues → `matchStatus: multi_material_suspected`, candidates for each detected component, guidance to classify per-SKU-component. The classifier never merges two materials into one entry. |
| **Non-hazmat descriptions** ("cotton t-shirt") | `no_match` — the classifier makes no "not hazmat" claims (absence of a match ≠ regulatory determination that the item is unregulated). Sole exception: structured `notRegulated` outcomes from concentration bands (§6), which carry citations. |
| **Regime variants** | Domestic regime default; D-entries preferred, I-siblings noted. Explicit `regime` request param flips preference. |

---

## 8. Response Additions (contract deltas consolidated)

- Request gains optional **`declared`** block (identity subset of `hazmatInfo`: hazmatId, properShippingName, packingGroup, hazardClass, subsidiaryClasses, technicalName) — see §2
- `matchStatus`: `matched` | `ambiguous` | `multi_material_suspected` | `no_match` | **`declaration_conflict`**
- Candidate fields added: `forbidden`, `technicalNameRequired`, `notRegulated`, `disambiguation { missingHints[], reason }`, **`corrections[] { field, declaredValue, proposedValue, evidence }`** (populated on declaration conflicts)
- `nearMisses[]` on `no_match` responses
- Request `hints` additions: `initialBoilingPointCelsius`; `regime` param (`domestic` default)
- `matcherVersion` in response envelope (alongside `hmrEdition`); `classificationId` hash input gains `matcherVersion` — re-minting on matcher upgrades is intentional and surfaces as the existing stale-edition flow
- Documented pairing: `/validate` `IDENTITY_MISMATCH` remediation text points callers to `/classify` verification mode with the same fields + a description

---

## 9. Evaluation & Calibration (phase 2, defined now)

**Labeled dataset:** description→correct-entry pairs sourced from a real customer catalog (a pharma/chem distributor catalog is ideal: high hazmat density, messy real-world descriptions). Target ≥1,000 labeled pairs, stratified across hazard classes and evidence tiers.

**Metrics:**
- Top-1 accuracy and top-5 recall, overall and per evidence tier
- `requiresConfirmation` precision: of auto-confirmed (≥0.85) candidates, what fraction are correct — **this is the metric that must be ~perfect**; target ≥99.5%, tune `autoConfirm` upward until met
- No-match precision: of `no_match` responses, fraction genuinely absent from HMT
- Calibration curve: once measured, evidence-tier base scores are re-fit so confidence approximates empirical correctness — the phase-2 upgrade, a config change under the same architecture

**Adversarial regression set** (authored now, part of golden suite): generic single tokens ("alcohol", "battery", "acid"), consumer phrasings ("nail polish remover", "pool shock"), trade names, misspellings, kit descriptions, sub-band concentrations, explicit-UN-number inputs with contradictory text.

**LLM-assisted tier (explicitly deferred):** a phase-2 option for the low-confidence residue only — LLM proposes candidates that must still resolve to real HMT entries and re-enter this pipeline at E5-equivalent trust with mandatory confirmation. Never in the deterministic path; never mints auto-confirmed candidates. Consistent with the deterministic-engine architecture decision.

---

## 10. Open Items

1. Curated trade-name/common-name synonym seeding strategy (initial list size, sourcing, review ownership) — shared with reference-data open item #3
2. Which PG criteria sections beyond §173.121 / §173.137 to encode in v1 (candidates: §173.125 Class 4, §173.127 Class 5.1)
3. Concentration-band parser scope: parse-rate target across banded PSN families, curated fallback list
4. Multi-material detection cue list (conjunctions, "kit", "set", "bundle", "+") — precision-first tuning
