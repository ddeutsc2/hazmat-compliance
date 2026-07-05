# Hazmat Validation Engine — Non-Functional Requirements v1

**Status:** Draft v1
**Companions:** `hazmat-validation-api-contract-v1.md`, `hazmat-reference-data-schema-v1.md`, `hazmat-rule-evaluation-model-v1.md`, `hazmat-classification-matcher-v1.md`

---

## 1. Latency

All request-time work is in-memory against the loaded edition bundle; there are **no network calls in the request path** (no database, no external services). Budgets:

| Operation | p50 | p99 | Notes |
|---|---|---|---|
| `/validate`, single package, ≤10 hazmat items | ≤ 8 ms | ≤ 50 ms | Includes trace computation (always internal) |
| `/validate` + `evaluateAllModes` | ≤ 15 ms | ≤ 80 ms | Mode-sensitive rules only re-run (rule model §2) |
| `/validate`, multi-parcel (≤ 50 packages) | ≤ 40 ms | ≤ 150 ms | Packages evaluate independently → parallelizable |
| `/classify` | ≤ 20 ms | ≤ 100 ms | Index lookups + bounded candidate scoring |

Phase-0 budget note: unit canonicalization and identity resolution are hash lookups; the only super-linear step is pairwise segregation, O(n²) in hazmat items per package — bounded by the payload cap (§5), worst case 200 items ⇒ ~20k pair checks against an in-memory matrix, still sub-millisecond-class.

Cold start: edition load + index build ≤ 10 s per edition. Instances do not join the load balancer until warm (§6).

## 2. Memory & Footprint

| Component | Estimate |
|---|---|
| Edition bundle (raw JSON) | 5–10 MB |
| HMT + rule tables, hydrated | 30–60 MB |
| Classifier indexes (token inverted index, trigram index, synonym maps) | 60–120 MB |
| **Per edition, total** | **~100–200 MB** |
| N + N-1 editions resident | ~200–400 MB |

Per-instance envelope: comfortably inside 1 GB with headroom. Both services (`validate`, `classify`) share the loaded bundle in one process in v1 — separate deployables is a later optimization, not a v1 requirement.

## 3. Edition Serving & Versioning

- Instances serve **N and N-1** editions simultaneously (audit replay support).
- **Contract delta — request-level pinning:** optional request field `hmrEdition`. Absent ⇒ latest served edition (response states which, as today). Present and served ⇒ evaluate against exactly that bundle. Present and *not* served ⇒ **400 `EDITION_NOT_AVAILABLE`** listing served editions — never a silent fallback.
- Edition adoption is decoupled from code deploys: bundles are fetched from the artifact registry at startup, checksum-verified against the manifest. v1 adopts new editions by rolling restart (simple, safe); hot-reload is a later optimization with no contract impact.
- `engineVersion` (code) and `hmrEdition` (data) version independently; every response and log line carries both.
- `classificationId` / `validationDigest` stale-edition semantics per contract and matcher docs apply unchanged.

## 4. Authentication, Tenancy, and the Purity Invariant

- **Two-stage auth posture.** Auth is a pluggable middleware boundary: handlers and the engine receive an authenticated principal and contain no auth logic. The principal is consumed only for rate limiting and logging in v1 (see tenant-independence below), so the layer is deliberately thin.
  - **Stage 1 — POC/demo (v1 build target):** static bearer tokens checked against service config. `Authorization: Bearer <token>` — the same header shape as every Shipium API, so demo requests are indistinguishable in form from a production Mega Method integration. Distinct token per demo audience, individually revocable. No OAuth server, no platform dependency, no token exchange.
  - **Stage 2 — platform integration (productization):** swap the static-token adapter for JWT validation against `auth.shipium.com` with a new scope `hazmat-validation-service`, registered with the platform team and enforced at the gateway. One adapter changes; contract, handlers, and engine are untouched.
  - **POC constraints:** demo tokens are shared secrets → no real customer data through demo deployments (synthetic catalogs and fabricated addresses only); §5 request limits and rate limiting are active from day one on any reachable deployment.
- Callable standalone in both stages — no shipment, no delivery-experience-service dependency.
- **v1 responses are tenant-independent.** The rule registry is regulatory-only; no partner configuration exists in the evaluation path. Consequences: horizontally scalable with zero tenant isolation surface; responses are memoizable by `validationDigest` (§8); support can reproduce any customer result without customer context.
- **Purity invariant for phase 2:** carrier/partner overlays are resolved *outside* the pure core — the request handler composes the effective rule registry (regulatory + tenant's overlays) and passes it in as an input. The core function never reads tenant state. This keeps determinism, testability, and the digest semantics intact when tenancy arrives; `validationDigest` gains the overlay-set identifier as a hash input at that time (documented now so it isn't a surprise).

## 5. Request Limits & Sizing

| Limit | Value | Behavior on breach |
|---|---|---|
| Packages per request | 50 | 400 `SCHEMA_VALIDATION_FAILED` |
| Order items per package | 200 | 400 |
| Hazmat items per package | 200 | 400 |
| `materialDescription` length | 2,000 chars | 400 |
| Request body | 2 MB | 413 |
| Rate limit | Per-partner, aligned with platform API tiering | 429 with Retry-After |

Response size: trace off by default keeps typical `/validate` responses < 50 KB; with `includeEvaluationTrace` on a 50-package request, responses can reach low-single-digit MB — documented, not limited.

## 6. Availability & Failure Posture

- Target SLO: 99.9% availability. Statelessness makes HA a load-balancer problem: any instance answers any request.
- **Fail closed — no degraded modes.** An instance refuses to serve (and fails readiness) unless: the edition bundle loaded completely, every table checksum matches the manifest, and reference-data conformance checks (rule model §8.3) pass. There is no "serve without segregation data" or "serve with a stale unverified bundle" state. For a compliance service, down is strictly better than wrong, and the design refuses to create the choice.
- No request-path dependencies ⇒ the only external failure domain is the artifact registry, which is a startup-time dependency only.

## 7. Observability

- **Metrics:** request rate/latency/error by endpoint and edition; **per-finding-code counts by partner** — deliberately first-class, because this stream answers: which unencoded SPs fire most (encoding priority), which carrier overlays matter first, and what a prospect's violation profile looks like. Also: suppression counts (root-cause clustering), relief-eligibility rates, classifier `matchStatus` distribution and auto-confirm rate.
- **Logging:** every request logs `validationDigest`, `hmrEdition`, `engineVersion`, status, finding codes, and timing — sufficient for support correlation and replay without payload logging. **Request payloads are not logged by default.** Payloads can contain full `CSAddress` blocks (names, phone numbers, street addresses) passed through for Mega Method compatibility even though the engine consumes only countryCode/state/postalCode; the logging policy is scoped so only the consumed, non-PII address components (country, state, postal code) ever appear in logs or metrics dimensions. Debug-level payload capture, if ever enabled, must strip contact fields.
- **Tracing:** the evaluation trace (rule model §7) is the domain-level trace; standard distributed tracing applies to the HTTP layer.

## 8. Caching & Idempotency

- Inherent idempotency (pure function) — no idempotency-key machinery.
- Response memoization by `validationDigest` is *possible* and tenant-safe in v1, but **not implemented in v1**: at sub-50 ms compute cost, a cache adds an invalidation surface (edition rollover) for negligible win. Revisit only if a batch-validation endpoint materializes.

## 9. Capacity Planning (initial)

- Single instance, 4 vCPU: conservatively ≥ 500 validate req/s at p99 budget (CPU-bound, no I/O). Three instances across AZs covers launch-scale traffic with N+1 headroom by a wide margin.
- Scaling trigger: CPU, not memory. Memory is flat per edition count.
- Multi-parcel parallelism (per-package evaluation) is the first optimization lever if large-batch customers appear — no contract impact.

## 10. Security Posture

- Input handling: strict schema validation before any processing; size caps (§5); no dynamic evaluation of any input-derived expression; reference data is trusted-at-build via signed/checksummed bundles.
- Data at rest: none in v1 (stateless) — the service's data-protection surface is logs only, governed by §7.
- Data in transit: platform-standard TLS.
- Regulatory reference data is public-domain; customer payloads (shipment contents) are confidential business data and treated per platform data-handling standards.
- The `disclaimer` field (contract §3.3) is a fixed, non-configurable string — liability posture is product-level, not per-tenant.

## 11. Correctness as an Operational Property

Availability SLOs are standard; this service also needs a **correctness gate** treated with the same rigor:

1. Golden scenario suite (rule model §8.1) runs in CI on every code change *and* on every edition promotion (against N and N-1).
2. Any golden-suite diff on an edition promotion must be explained by the edition changelog, with human signoff — this is the runtime extension of the compile gate.
3. Auto-confirm precision (matcher §9) is monitored post-launch via sampled human review of auto-confirmed classifications; regression below target freezes the auto-confirm threshold upward.

## 12. Contract Deltas Introduced by This Document

1. Optional request field **`hmrEdition`** (both endpoints) — edition pinning; unserved edition ⇒ 400 **`EDITION_NOT_AVAILABLE`** (new input-error code) listing served editions.
2. Request limits (§5) formalized as schema constraints.
3. Forward notice: `validationDigest` hash inputs will gain the overlay-set identifier when phase-2 tenancy lands (§4).
