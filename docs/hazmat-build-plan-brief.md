# Hazmat Validation Engine — Build Plan & Handoff Brief

**Status:** Final design-phase artifact — the entry point for implementation
**Audience:** Claude Code (implementation agent) + David Deutsch (reviewer/product owner)
**Authoritative design set (keep all in-repo; they are the spec):**

1. `hazmat-validation-api-contract-v1.md` — endpoints, request/response, error catalog, locked decisions
2. `hazmat-reference-data-schema-v1.md` — edition bundle tables, compilation pipeline, verification layers
3. `hazmat-rule-evaluation-model-v1.md` — evaluator types, tiers, suppression, determinations, trace, testing model
4. `hazmat-classification-matcher-v1.md` — input modes, pipeline, evidence tiers, PG resolution, edge behaviors
5. `hazmat-nonfunctional-requirements-v1.md` — latency/memory budgets, editions, auth stages, limits, fail-closed posture

Where any code decision conflicts with these documents, the documents win; where the documents are silent, prefer the simplest choice consistent with their principles (deterministic, cited, loud about gaps, fail closed) and record the decision in `DECISIONS.md`.

---

## 1. Scope of This Build (v1 POC)

**In:** `/classify` and `/validate` per contract; edition compiler with verification layers 1–3; ground-mode rules fully; air only where the contract schema already models it; regulatory rule source only; static bearer auth; stateless; demo assets.
**Out (designed, not built):** carrier/partner overlays, persistence/`validationId`, inline Mega Method enforcement, IATA/IMDG regimes, LLM-assisted classification tier, hot edition reload.

## 2. Environment & Stack

- **Language/stack:** Python 3.12, FastAPI, Pydantic v2 (models mirror the contract JSON one-to-one), pytest. Rationale: best-in-class XML wrangling for the compiler, fastest iteration for a POC, and NFR latency budgets are comfortably achievable in-process. The engine core is a pure function over plain data structures — if productization lands on Shipium's JVM stack, the port is mechanical and the golden suite is the port's acceptance test.
- **Source fixtures, not live endpoints:** compiles run only against XML snapshots committed under `fixtures/source/` with retrieval date + URL recorded (reference data schema §10). If the build environment has network access to ecfr.gov/govinfo, fetching a snapshot is a one-time scripted act that commits the result; if not, David supplies the two files. Either way, no test or compile ever depends on the network.
- **Repo layout:**

```
hazmat-engine/
├── docs/                      # the five design docs + this brief + DECISIONS.md
├── fixtures/
│   ├── source/                # pinned eCFR + govinfo XML snapshots
│   ├── smoke/                 # ~50 hand-verified HMT entries (M1)
│   └── golden/                # golden scenario request/response pairs (M1)
├── compiler/                  # XML → edition bundle + verification layers
├── data/
│   ├── curated/               # authored overlay tables (source-controlled, reviewed)
│   └── editions/              # built bundles (generated artifact)
├── engine/                    # pure core: phase 0, tiers, evaluators, trace
├── classifier/                # matcher pipeline + indexes
├── api/                       # FastAPI app, auth middleware, limits, error envelope
└── demo/                      # synthetic catalog, scripted scenarios, collection
```

## 3. Model Policy (implementation agent)

- **Default: Claude Opus 4.8 for all milestones.** The design set removes the judgment calls that demand frontier capability, and correctness is enforced by the test layers, not trusted to the implementer.
- **Escalation candidates (per-task, only on demonstrated struggle):** (a) eCFR/GPO table parsing edge cases in M2; (b) first-draft authoring of `packaging_section_rules` records in M3. Both are bounded tasks; escalate the task, not the project.
- Every milestone ends with its DoD checks green before the next begins — no partial-credit progression.

## 4. Milestones

### M0 — Scaffold
Repo layout, Pydantic models generated from contract §3 (request, response, findings with `details`, error envelope, all input-error codes), CI running an empty test suite, source fixtures committed.
**DoD:** contract example payloads round-trip through the models unchanged.

### M1 — Executable Spec First (before any engine code)
1. **Smoke fixture:** ~50 HMT entries hand-authored per reference schema §10.2 layer 3, covering the pathological cases (multi-PG UN1993, null-PG, Forbidden, G/+ symbols, mid-PSN italics, D/I pairs).
2. **Golden scenarios:** ~40 request→response fixtures per rule model §8.1 — every violation code, every input-error code, each relief path, the relief→segregation downgrade, a suppression cascade, `evaluateAllModes`, `declared`-mode classify cases, `no_match`, `declaration_conflict`.
**Review checkpoint (David):** smoke entries verified against ecfr.gov; golden scenario expected-outputs approved. These fixtures are ground truth for everything after — reviewer time here has the highest leverage in the project.
**DoD:** fixtures merged; CI runs them as (initially all-failing) tests.

### M2 — Compiler + Verification
eCFR parser, govinfo parser, normalizer, invariant suite (layer 1), dual-source cross-check (layer 2), smoke-fixture gate (layer 3), bundle emitter with manifest/checksums/changelog. Appendices A/B ingested as supplemental tables.
**DoD:** layers 1–3 green on a full compile; a stratified ~150-entry sampling package is generated for David's layer-4 review; bundle loads and validates in <10 s.

### M3 — Authored Data, Wave 1
Segregation matrix transcription (§177.848(d) + meta/preconditions); packaging section rules for the LQ/EQ core (§173.150–.153, §173.4) plus non-bulk stubs; `pg_assignment_criteria` for §173.121 and §173.137; minimal curated tables (chemical incompatibility high-confidence set, physical-form overrides, seed synonyms).
**Review checkpoint (David):** cell-by-cell segregation review; record-by-record packaging-rule review against the CFR. Claude Code drafts with citations inline; David verifies.
**DoD:** reference-data conformance checks pass; every record carries citation + encodingStatus.

### M4 — Engine Core
Phase 0 (normalize/resolve, all 400 paths), tiers 1–5 in order, dependency suppression, determinations with producer/consumer links, mandatory `details` emission, trace, digest, `evaluateAllModes`, cross-package notes.
**DoD:** golden suite green; property tests green (determinism, suppression soundness, unit invariance); p99 latency budget met on golden-suite payloads.

### M5 — Classifier
Normalization, extraction, indexes (synonym/token/trigram), evidence-tier scoring, `declared` intake + contradiction detection, PG resolution, concentration bands, all §7 edge behaviors, adversarial regression set.
**DoD:** classify golden + adversarial suites green; classificationId hashes verify against `/validate` recomputation end-to-end.

### M6 — API Layer
FastAPI wiring, static-bearer auth middleware behind the pluggable boundary (NFR §4 stage 1), request limits (NFR §5), rate limiting, logging per NFR §7 (no payload logging; consumed address components only), OpenAPI spec emitted from the Pydantic models, edition pinning via `hmrEdition` incl. `EDITION_NOT_AVAILABLE`.
**DoD:** contract examples execute verbatim against the running service; fail-closed startup verified (corrupted-bundle test refuses to serve).

### M7 — Demo Assets
Synthetic hazmat catalog (~50 SKUs across classes: flammables, corrosives, lithium, aerosols, a Forbidden entry, a peroxide concentration family); scripted demo flows (classify→confirm→validate happy path; segregation violation; LQ determination; repair loop via `declaration_conflict`; `evaluateAllModes` map); request collection (Postman/Bruno); one-command local run.
**DoD:** David can run the full demo script locally from a clean clone in <10 minutes.

## 5. Working Agreements

1. **Tests precede implementation** at every milestone — the fixtures from M1 are the acceptance tests for M2–M6.
2. **Human review is on the critical path exactly twice** (M1, M3) plus the M2 sampling package. Everything else is machine-gated.
3. **No silent regulatory judgment by the implementer.** Any place the regulation text seems to conflict with a design doc, or an authored record requires interpretation, gets a `DECISIONS.md` entry and a review flag — never a quiet choice.
4. **Synthetic data only** in demo deployments and fixtures — no real customer catalogs or contact-bearing addresses (NFR §4/§7).
5. **The five design docs are living**: contract deltas discovered during build are proposed as doc edits first, implemented second.

## 6. Sequencing Rationale (why this order)

M1-before-everything makes the whole build test-driven and makes reviewer effort maximally leveraged. M2/M3 before M4 because the engine is meaningless without data to evaluate — and the compiler's verification layers are the project's riskiest novel work, so they get the earliest start. Classifier after engine because it shares the loaded bundle and its end-to-end test (classificationId round-trip) needs `/validate` alive. API last because it's the thinnest layer over a pure core that is already fully tested underneath it.
