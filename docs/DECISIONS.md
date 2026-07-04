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
