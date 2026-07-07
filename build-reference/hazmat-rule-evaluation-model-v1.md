# Hazmat Validation Engine — Rule Evaluation Model v1

**Status:** Draft v1
**Companions:** `hazmat-validation-api-contract-v1.md`, `hazmat-reference-data-schema-v1.md`
**Purpose:** Defines how rules are represented, ordered, evaluated, composed, and traced. The engine is a pure function; this document specifies its internals.

---

## 1. Core Model

```
evaluate(normalizedRequest, editionBundle, ruleRegistry) → EvaluationResult
```

- **Deterministic:** same three inputs always produce the identical result (and identical `validationDigest`).
- **No regulatory constants in code:** evaluator *logic* lives in code (versioned by `engineVersion`); all thresholds, matrices, references, and applicability parameters come from the edition bundle (versioned by `hmrEdition`). Every finding cites `(engineVersion, hmrEdition, ruleId)`.
- **Rules as data + typed evaluators:** a rule record binds a reusable evaluator type to parameters. Most of the engine is a small set of evaluator types instantiated many times by reference data.

### 1.1 Rule record

```json
{
  "ruleId": "rule_lq_inner_limit",
  "ruleSource": "regulatory",
  "tier": "relief",
  "evaluatorType": "per_inner_quantity_threshold",
  "paramsRef": { "table": "packaging_section_rules", "selector": "via_hmt_column_8a" },
  "dependsOn": ["rule_identity_resolved", "rule_not_forbidden", "rule_unit_family_valid"],
  "citationTemplate": "from_params",
  "produces": ["finding", "determination:limitedQuantity"]
}
```

- `ruleSource`: `regulatory` | `carrier` | `partner` (carrier/partner reserved for phase 2 overlays; see §6).
- `dependsOn`: rule IDs whose blocking failure suppresses this rule (see §3).
- `produces`: rules emit **findings** (violations/warnings/infos) and/or **determinations** (structured facts consumed by later tiers and surfaced in the response, e.g., relief eligibility).

### 1.2 Evaluator types (v1 set)

| Evaluator type | Consumes | Examples |
|---|---|---|
| `forbidden_check` | HMT entry | Col 3 Forbidden |
| `mode_quantity_limit` | HMT cols 9A/9B | Pax-aircraft/cargo-only limits |
| `symbol_scope_check` | HMT col 1 + regime | D/I/A/W applicability |
| `identity_pg_validity` | HMT natural key | PG valid for entry |
| `per_inner_quantity_threshold` | packaging_section_rules | LQ/EQ inner limits |
| `package_aggregate_threshold` | packaging_section_rules, HMT | Aggregate + gross weight caps |
| `relief_determination` | packaging_section_rules | LQ/EQ/small-battery eligibility synthesis |
| `segregation_matrix_check` | segregation_matrix (+ relief determinations) | §177.848(d) pairs |
| `chemical_incompatibility_check` | chemical_incompatibility + material tags | §173.24(e) pairs |
| `packaging_authorization_check` | packaging_section_rules (nonbulk), attestations | Inner/outer combos, UN level X/Y/Z vs PG |
| `attestation_check` | request attestations | UN-spec required but not attested |
| `sp_overlay` | special_provisions (encoded) | Per-SP effects (§5) |

Adding a rule is normally a data change (new record binding an existing evaluator). New evaluator types are code changes and bump `engineVersion`.

---

## 2. Evaluation Pipeline

### Phase 0 — Normalize & Resolve (pre-rules; failures are HTTP 400)

1. Schema validation
2. Unit canonicalization to SI (fixed conversion table; no density conversion)
3. HMT identity resolution per item → exactly one `entryId` (`IDENTITY_MISMATCH` / `AMBIGUOUS_HMT_ENTRY` / `UNKNOWN_HAZMAT_ID`)
4. `classificationId` verification (recompute; `CLASSIFICATION_ID_MISMATCH` / `_STALE_EDITION`)
5. Unit-family check vs `physicalForm` (`UNIT_FAMILY_MISMATCH`; skipped when `indeterminate`)
6. Per-package `transportMode` consistency (`TRANSPORT_MODE_CONFLICT`)
7. Quantity derivation (per-unit / per-inner / line / package aggregates → `derivedQuantities`)

Phase 0 either fails the request atomically (400) or emits a fully-resolved, unit-canonical **evaluation context**. Rules never see raw input.

### Phases 1–5 — Rule tiers (ordered; failures are findings, never HTTP errors)

| # | Tier | Scope | Emits |
|---|------|-------|-------|
| 1 | `material` | per item | Forbidden, forbidden-for-mode, symbol/regime, PG validity |
| 2 | `quantity` | per item, per package | Inner/aggregate/gross threshold findings |
| 3 | `relief` | per item, per package | **Determinations**: limitedQuantity, exceptedQuantity, smallLithiumBattery (+ findings for near-miss info) |
| 4 | `segregation` | per package (pairwise) | §177.848 matrix + §173.24(e) incompatibility findings — **consumes tier-3 relief determinations** for the §177.848(a) labeling-exemption downgrade |
| 5 | `packaging` | per package | Authorization + attestation findings |

**Ordering is load-bearing at exactly one point:** relief (3) before segregation (4), because segregation applicability is conditional on labeling requirements and LQ relief exempts labeling. All other tiers could theoretically reorder; the fixed order exists for trace readability and dependency simplicity.

Cross-package informational pass (class-conflict notes, contract decision #5) runs after all packages complete.

### Mode-map evaluation (`evaluateAllModes: true`)

Tiers 1–5 re-run per mode with `transportMode` substituted. Mode-independent results (identity, segregation pairs, most relief math) are computed once and shared; only mode-sensitive rules (9A/9B limits, mode applicability of relief, air-specific packaging) re-evaluate. Cost is a fraction of full re-evaluation.

---

## 3. Findings, Suppression, and Short-Circuit Semantics

**Collect-all with dependency suppression.** Blocking findings never halt evaluation — a shipper fixing a package wants every independent problem in one call. But cascading noise from a single root cause is prevented by dependencies:

- Each rule declares `dependsOn`. If any dependency produced a **blocking** finding for the same scope (item or package), the dependent rule is **skipped** and a *suppression record* is written to the evaluation trace (not to findings).
- Example: `Forbidden` material (tier 1, blocking) suppresses that item's quantity checks, relief determinations, and its participation in segregation pairs. Response shows one violation — the root cause — not four echoes.
- Warnings and infos never suppress anything.
- Package-scope rules with a partially-suppressed item set evaluate over the remaining items and note the exclusion in the trace.

**Severity is data, not code:** each rule record's finding template fixes severity, so a future decision to downgrade some rule (e.g., during a customer pilot) is an edition/registry change with review, not a deploy.

**Structured `details` emission is mandatory.** Every evaluator emits its loaded parameters and observed values into the finding's `details` block (contract §3.3): threshold evaluators emit `limit` / `observed` (with `derivation`) / `excess` / `sourceRecordId`; segregation emits the matrix cell and class pair; packaging emits required vs. attested performance level. This is free — evaluators already hold both sides of every comparison — and it is the contract invariant that anything stated in `message` prose exists in `details` as data. Finding templates that produce a `message` without a corresponding `details` field fail reference-data conformance (§8.3).

---

## 4. Determinations

Determinations are typed facts, distinct from findings:

```json
{
  "determinationType": "limitedQuantity",
  "scope": { "package": "pkg-001" },
  "value": { "eligible": true, "basis": "49 CFR §173.150(b)", "constraintsSatisfied": ["…"], "markingRequired": "LQ_ground_mark", "modeRestrictions": ["ground_only"] },
  "producedBy": "rule_lq_relief_determination",
  "consumedBy": ["rule_segregation_applicability"]
}
```

Determinations are (a) surfaced in the response (`reliefDeterminations`), (b) consumable by later-tier rules, and (c) recorded in the trace with producer/consumer links. This is the mechanism that makes the relief→segregation dependency explicit and auditable rather than implicit engine behavior.

---

## 5. Special Provision Composition

Encoded SPs (`special_provisions.encodedRuleRef`) attach as **overlays** on the items whose HMT entries carry them, applied between the base rule's parameter load and its evaluation.

**Effect types (closed set):**

| Effect | Behavior | Example shape |
|---|---|---|
| `tighten_threshold` | Replace a threshold with a stricter value | SP caps inner quantity below §173.150 default |
| `add_constraint` | Add a condition the base rule must also check | SP requires specific inner packaging material |
| `forbid` | Escalate to blocking prohibition for a mode/scope | SP forbids air transport for the entry |
| `grant_exception` | Explicit, reviewed relaxation of a named base rule | SP authorizes an alternative to a col-8 requirement |

**Composition semantics:**

1. Multiple SP overlays on one rule compose **most-restrictive-wins** for `tighten_threshold`; `add_constraint` effects are conjunctive; any `forbid` dominates.
2. `grant_exception` is the *only* relaxing effect and must name the specific base `ruleId` it relaxes — relaxation is never emergent from threshold math. Each `grant_exception` record requires explicit human review flag in the edition bundle.
3. Unencoded SPs never silently alter behavior: parcel-relevant ones emit `SPECIAL_PROVISION_NOT_EVALUATED` warnings (per reference data schema §7); tank/IBC-only ones are suppressed by the `affectsParcelValidation` triage flag.

---

## 6. Overlay Sources and the Regulatory Invariant (Phase 2 forward-compatibility)

Rule registry composition order: `regulatory` → `carrier` → `partner`.

**Invariant (non-negotiable):** carrier and partner overlays may **add** findings and **tighten** constraints; they may never suppress, downgrade, or relax a `regulatory` finding or determination. There is no configuration state in which a regulatory violation disappears from the response.

- Carrier overlay example (phase 2): "Carrier X does not accept Division 4.3 parcels" → blocking finding with `ruleSource: "carrier"`, additive to whatever regulatory findings exist.
- Partner overlays (a shipper's own stricter policies): same mechanics, `ruleSource: "partner"`.
- Overlay findings are visually and programmatically distinguishable via `ruleSource`, so a future inline carrier-selection integration can filter carriers on carrier-sourced findings without conflating them with legal violations.

The v1 registry ships regulatory-only; the composition machinery exists from day one so phase 2 is data + one new registry input, not an engine change.

---

## 7. Evaluation Trace

Optional full-replay record, enabled by new request flag `options.includeEvaluationTrace` (contract delta):

```json
{
  "trace": [
    {
      "ruleId": "rule_segregation_matrix",
      "tier": "segregation",
      "scope": { "package": "pkg-001", "pair": ["line-1", "line-3"] },
      "recordsConsumed": ["seg_4.3_vs_8_liquid", "segregation_matrix_meta"],
      "determinationsConsumed": ["limitedQuantity@pkg-001"],
      "outcome": "violation",
      "findingCode": "SEGREGATION_PROHIBITED"
    },
    {
      "ruleId": "rule_lq_inner_limit",
      "scope": { "item": "line-4" },
      "outcome": "suppressed",
      "suppressedBy": "rule_not_forbidden"
    }
  ]
}
```

Properties: every trace step names the exact reference-data record IDs consumed, so `(request, hmrEdition, engineVersion)` fully explains every finding — replayable, audit-grade, and the primary debugging tool during build. Default off to keep payloads small; always computed internally (cheap), serialized only on request.

---

## 8. Testing Model

1. **Golden scenario suite** — end-to-end request→response fixtures, one per behavior of note: each violation code, each relief determination path, the relief→segregation downgrade, suppression cascades, `evaluateAllModes` maps, each input-error code. These are the executable spec for Claude Code; write scenarios *before* engine code.
2. **Property tests** — invariants across generated inputs: (a) determinism — identical input ⇒ identical digest; (b) monotonicity — adding an overlay never removes a regulatory finding; (c) suppression soundness — a suppressed rule's finding never appears; (d) unit invariance — equivalent quantities in different units yield identical results.
3. **Reference-data conformance** — every `ruleId` referenced by an edition bundle resolves to a registered evaluator; every encoded SP's effect records validate against the closed effect-type set. Runs in the compile gate *and* engine startup.
4. **Regression pinning** — golden suite runs against N and N-1 editions; diffs in outcomes must be explained by the edition changelog.

---

## 9. Contract Deltas Introduced by This Document

1. New request option **`options.includeEvaluationTrace`** (boolean, default false) → response gains `trace` array per §7.
2. Response `reliefDeterminations` formally defined as serialized tier-3 **determinations**; segregation findings affected by the §177.848(a) downgrade reference the consumed determination in their info note.
3. Suppression is documented behavior: consumers should expect *absence* of cascade findings downstream of a blocking root cause, with suppression visible only in the trace.

---

## 10. Open Items for Next Iterations

1. **Classification matcher detail** — pipeline stages, synonym weighting, confidence calibration, threshold policy for `requiresConfirmation`.
2. **Non-functionals** — latency budget (<50 ms p99 target), memory footprint per edition, auth scope, rate limits, multi-tenancy posture, N/N-1 edition serving.
3. **Golden scenario authoring** — enumerate the initial scenario list (candidate: ~40 scenarios) as the first Claude Code work item.
4. **Mega Method integration path** — inline enforcement hook design (config-flag future per contract §7.5).
