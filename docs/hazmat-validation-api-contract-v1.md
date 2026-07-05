# Hazmat Validation API — v1 Contract Specification

**Status:** Draft v1 (locked decisions through iteration 2)
**Scope:** 49 CFR Parts 171–180 (HMR), ground/highway fully encoded; air partially encoded per schema-supported patterns
**Input alignment:** Shipium Mega Method (`MegaShipmentProcessCreate`) structures reused wherever possible

---

## 1. Design Decisions (Locked)

| # | Decision | Resolution |
|---|----------|------------|
| 1 | HTTP semantics | Non-compliance is a **successful validation with a negative result** → HTTP 200 with `status: non_compliant`. HTTP 4xx reserved for malformed/contradictory input. |
| 2 | Quantity semantics | `hazmatInfo.quantity` is **per unit** of the order item. Line total = `quantity × orderItem.quantity`. Per-inner-packaging quantity derived by even division across `numberOfInnerPackagings`, overridable via new `perInnerPackagingQuantity` field. |
| 3 | Units & physical form | Expected unit family (mass vs. volume) inferred from the HMT entry. Mismatch → 400 input error. No density conversion in v1. |
| 4 | Identity consistency | `hazmatId` + `properShippingName` + `packingGroup` + `hazardClass` must be mutually consistent with the HMT → contradiction is a 400. New field `classificationId` (deterministic content hash issued by `/classify`) enables stateless tamper detection. |
| 5 | Segregation scope | **Within-package only** (shipper responsibility): §177.848 class matrix + §173.24(e) chemical incompatibility. Cross-package/vehicle segregation out of scope; informational note emitted when cross-package class conflicts are detected. |
| 6 | Mode evaluation | Declared `transportMode` is authoritative and validated. Conflicting modes across items in one package → 400. Optional `evaluateAllModes: true` returns a per-mode compliance map (future carrier-selection input). |
| 7 | Statefulness | **Stateless v1.** Response carries deterministic `validationDigest`; `validationId` reserved (null in v1) for future persistence without contract change. Engine implemented as a pure function to keep the stateful upgrade additive. |
| 8 | Non-hazmat co-pack | Non-hazmat order items are ignored. Documented boundary. |
| 9 | Namespace | Standalone surface: `/api/v1/hazmat/*`. Callable pre-flight without an existing shipment. |
| 10 | Part 178 boundary | UN-spec packaging certification is a shipper **attestation input**, not something the API verifies. |

---

## 2. Endpoints

| Endpoint | Purpose |
|----------|---------|
| `POST /api/v1/hazmat/classify` | Fuzzy classification: free-text material description → ranked HMT candidates with `classificationId` |
| `POST /api/v1/hazmat/validate` | Package compliance validation + relief determinations (LQ / EQ / small lithium battery) + optional all-modes map |

Limited quantity determination is a component of the `/validate` response (`reliefDeterminations`), not a separate endpoint. An advisory pre-packout mode ("could this qualify for LQ if packaged correctly?") is deferred; if added, it becomes an `options.advisory` flag on `/validate`.

---

## 3. `POST /api/v1/hazmat/validate`

### 3.1 Request

Structure mirrors `MegaShipmentProcessCreate` field names and types. All packages are expressed via a `packages[]` array (single-parcel = array of one), matching `MultiParcelShipmentPackageParameters` plus hazmat-specific extensions.

```json
{
  "shipFromAddress": {
    "countryCode": "US",
    "state": "OH",
    "postalCode": "43004"
  },
  "destinationAddress": {
    "countryCode": "US",
    "state": "TN",
    "postalCode": "37122"
  },
  "evaluateAllModes": true,
  "packages": [
    {
      "packageReferenceIdentifier": "pkg-001",
      "packagingType": {
        "packagingMaterial": "box",
        "linearDimensions": { "linearUnit": "in", "length": 14, "width": 12, "height": 10 },
        "packagingWeight": { "weightUnit": "lb", "weight": 1.2 }
      },
      "totalWeight": { "weightUnit": "lb", "weight": 11.5 },
      "attestations": {
        "unSpecPackaging": true,
        "packagingCertificationCode": "4G/Y25/S/26/USA/+AB123"
      },
      "orderItemQuantities": [
        {
          "orderItemReferenceIdentifier": "line-1",
          "productId": "SKU-123",
          "quantity": 3,
          "hazmat": true,
          "hazmatInfo": {
            "category": "defined",
            "classificationId": "cls_9f2ab3e1c44d",
            "hazmatId": "UN1219",
            "properShippingName": "Isopropanol",
            "hazardClass": "class_3_flammable_liquid",
            "packingGroup": "II",
            "subsidiaryClasses": [],
            "transportMode": "ground",
            "quantity": 0.5,
            "quantityType": "net",
            "quantityUnits": "l",
            "containerType": "fiberboard_box",
            "numberOfInnerPackagings": 2,
            "innerPackagingType": "glass bottle",
            "perInnerPackagingQuantity": null
          }
        },
        {
          "orderItemReferenceIdentifier": "line-2",
          "productId": "SKU-456",
          "quantity": 1,
          "hazmat": false
        }
      ]
    }
  ]
}
```

**Field notes**

- **Addresses**: only `countryCode`, `state`, `postalCode` are consumed (lane/regime detection: domestic vs. international, domestic-only reliefs). Full `CSAddress` accepted for Mega Method payload reuse; extra fields ignored. *(Note: these address components are non-PII by policy.)*
- **`hazmatInfo`** is the Mega Method `HazmatInfo` object with two v1 extensions:
  - `classificationId` *(optional, string)* — deterministic content hash from `/classify`. When present, `/validate` recomputes the hash from the identity fields + current `hmtEdition`; mismatch → 400 `CLASSIFICATION_ID_MISMATCH`.
  - `perInnerPackagingQuantity` *(optional, number, same units as `quantityUnits`)* — per-inner-packaging quantity when inners are unequal or when explicitness is desired. When null, engine derives `quantity / numberOfInnerPackagings` and emits `info` code `INNER_QUANTITY_DERIVED_EVEN_SPLIT`.
- **`attestations`** *(per package)*:
  - `unSpecPackaging` *(boolean)* — shipper attests outer packaging is UN performance-tested per Part 178 where required.
  - `packagingCertificationCode` *(optional, string)* — UN marking string; syntactically validated only (format + performance level letter X/Y/Z vs. packing group), never verified against a certification registry.
- **`evaluateAllModes`** *(boolean, default false)* — when true, response includes `modeCompliance` map per package.
- **`hazmat: false` items** — passed through, ignored by all rules (Decision #8).

### 3.2 Quantity aggregation model

Worked example from the request above (3 units of SKU-123, each unit = 2 glass bottles totaling 0.5 L):

| Quantity | Derivation | Value |
|----------|-----------|-------|
| Per unit | `hazmatInfo.quantity` | 0.5 L |
| Per inner packaging | `perInnerPackagingQuantity` ?? `quantity / numberOfInnerPackagings` | 0.25 L |
| Total inner packagings | `numberOfInnerPackagings × orderItem.quantity` | 6 |
| Line aggregate | `quantity × orderItem.quantity` | 1.5 L |
| Package aggregate (per hazmatId) | Σ line aggregates | 1.5 L |

Rule tiers consume these as follows:

- **Per-inner limits** (LQ §173.150–.156, EQ §173.4, column 8A exceptions): evaluated against *per inner packaging*
- **Per-package aggregate limits** (§173.27, HMT columns 9A/9B): evaluated against *package aggregate*
- **Gross weight caps** (e.g., 30 kg LQ outer): evaluated against `totalWeight`
- **Sanity check**: Σ(net material + packaging weight estimate) vs. `totalWeight` → `warning` if implausible (net contents exceed declared gross)

### 3.3 Response — 200

```json
{
  "status": "non_compliant",
  "validationId": null,
  "validationDigest": "sha256:7c1e9a...",
  "engineVersion": "1.0.0",
  "hmtEdition": "49CFR-2025-10-01",
  "evaluatedAt": "2026-07-03T14:22:09Z",
  "regime": "US_DOMESTIC_49CFR",
  "packages": [
    {
      "packageReferenceIdentifier": "pkg-001",
      "status": "non_compliant",
      "violations": [
        {
          "code": "SEGREGATION_PROHIBITED",
          "severity": "blocking",
          "regulation": "49 CFR §177.848(d)",
          "message": "Class 8 (UN1755, PG II) may not be packed in the same package as Class 4.3 (UN1428) — segregation table prohibits co-loading.",
          "itemsInvolved": ["line-1", "line-3"],
          "remediation": "Ship these items in separate packages.",
          "ruleSource": "regulatory"
        }
      ],
      "warnings": [
        {
          "code": "SPECIAL_PROVISION_NOT_EVALUATED",
          "severity": "warning",
          "regulation": "49 CFR §172.102 (SP: IB3)",
          "message": "HMT entry carries special provision IB3, which is not encoded in this engine version. Manual review recommended.",
          "itemsInvolved": ["line-1"],
          "ruleSource": "regulatory"
        }
      ],
      "infos": [
        {
          "code": "INNER_QUANTITY_DERIVED_EVEN_SPLIT",
          "severity": "info",
          "message": "Per-inner-packaging quantity for line-1 derived as 0.25 L by even division across 2 inner packagings."
        }
      ],
      "reliefDeterminations": {
        "limitedQuantity": {
          "eligible": true,
          "basis": "49 CFR §173.150(b)",
          "constraintsSatisfied": [
            "per-inner ≤ 1.0 L for PG II flammable liquid",
            "package gross ≤ 30 kg"
          ],
          "markingRequired": "LQ_ground_mark",
          "modeRestrictions": ["ground_only"]
        },
        "exceptedQuantity": {
          "eligible": false,
          "basis": "49 CFR §173.4",
          "reason": "Per-inner quantity 0.25 L exceeds 30 mL EQ inner limit for PG II"
        },
        "smallLithiumBattery": { "applicable": false }
      },
      "modeCompliance": {
        "ground": { "status": "non_compliant", "violationCodes": ["SEGREGATION_PROHIBITED"] },
        "passenger_and_cargo_aircraft": { "status": "not_evaluated", "reason": "IATA_REGIME_OUT_OF_SCOPE_V1" },
        "cargo_aircraft_only": { "status": "not_evaluated", "reason": "IATA_REGIME_OUT_OF_SCOPE_V1" }
      },
      "derivedQuantities": [
        {
          "orderItemReferenceIdentifier": "line-1",
          "hazmatId": "UN1219",
          "perUnit": { "quantity": 0.5, "units": "l" },
          "perInnerPackaging": { "quantity": 0.25, "units": "l", "derived": true },
          "lineAggregate": { "quantity": 1.5, "units": "l" },
          "totalInnerPackagings": 6
        }
      ]
    }
  ],
  "crossPackageNotes": [],
  "disclaimer": "Decision-support output. The shipper of record retains responsibility for hazardous materials compliance under 49 CFR 171.2."
}
```

**Response semantics**

- **Top-level `status`**: `compliant` | `compliant_with_warnings` | `non_compliant` — worst-of across packages.
- **Package `status`**: same enum, per package.
- **`validationDigest`**: SHA-256 over (canonicalized request JSON + `hmtEdition` + `engineVersion`). Deterministic — same input against same edition always yields same digest. Customers can persist their own audit trail in v1; server-side persistence (populating `validationId`) is a purely additive future change.
- **Finding object** (shared shape for violations/warnings/infos): `code` (machine-readable, stable), `severity` (`blocking` | `warning` | `info`), `regulation` (CFR citation), `message`, `itemsInvolved`, `remediation` (optional), `ruleSource` (`regulatory` | `carrier` | `partner` — carrier/partner reserved for phase 2 overlays), and **`details`** — a structured, machine-readable block carrying everything the message states in prose. Invariant: **anything the message says, `details` says as data.** For threshold findings: `constraint`, `limit {quantity, unit}`, `observed {quantity, unit, derivation: declared|derived_even_split}`, `excess {quantity, unit}`, `appliesTo {hazmatId, packingGroup, scope}`, `sourceRecordId` (reference-data record that supplied the limit). For segregation findings: matrix cell value + both class/divisions. For packaging findings: required vs. attested UN performance level. Limits are always expressed in the canonical SI unit the engine evaluated in. `observed.derivation` matters for remediation: a `derived_even_split` failure may be fixable by declaring `perInnerPackagingQuantity` rather than repackaging.
  Example threshold finding:
  ```json
  {
    "code": "LQ_INNER_QUANTITY_EXCEEDED",
    "severity": "blocking",
    "regulation": "49 CFR §173.150(b)",
    "message": "Per-inner-packaging quantity 1.4 L exceeds the 1.0 L limited quantity limit for a PG II flammable liquid.",
    "itemsInvolved": ["line-1"],
    "ruleSource": "regulatory",
    "details": {
      "constraint": "per_inner_packaging_max",
      "limit": { "quantity": 1.0, "unit": "l" },
      "observed": { "quantity": 1.4, "unit": "l", "derivation": "declared" },
      "excess": { "quantity": 0.4, "unit": "l" },
      "appliesTo": { "hazmatId": "UN1219", "packingGroup": "II", "scope": "per_inner_packaging" },
      "sourceRecordId": "psr_173_150_b_lq"
    }
  }
  ```
- **`modeCompliance`**: present only when `evaluateAllModes: true`. Modes outside encoded scope return `not_evaluated` with a reason code — loud, never silent. Designed as a future input to carrier selection filtering.
- **`crossPackageNotes`**: informational only (Decision #5) — populated when packages that are individually compliant contain classes that the §177.848 matrix would prohibit on the same vehicle.
- **`regime`**: `US_DOMESTIC_49CFR` | `INTERNATIONAL_NOT_EVALUATED` — international lanes detected from addresses return `not_evaluated` findings rather than false assurance.

### 3.4 Response — 400 (input errors)

Reserved for malformed or self-contradictory input. Never used for regulatory non-compliance.

```json
{
  "status": "input_error",
  "errors": [
    {
      "code": "IDENTITY_MISMATCH",
      "fieldPath": "packages[0].orderItemQuantities[0].hazmatInfo",
      "message": "hazardClass 'class_8_corrosive_material' contradicts HMT entry for UN1219 (Class 3). Correct the upstream classification data.",
      "expected": "class_3_flammable_liquid",
      "received": "class_8_corrosive_material"
    }
  ],
  "hmtEdition": "49CFR-2025-10-01"
}
```

**Input error catalog (v1)**

| Code | Trigger |
|------|---------|
| `IDENTITY_MISMATCH` | hazmatId / PSN / packingGroup / hazardClass / subsidiaryClasses mutually inconsistent per HMT |
| `CLASSIFICATION_ID_MISMATCH` | Provided `classificationId` does not match recomputed hash of identity fields (upstream mutation detected) |
| `CLASSIFICATION_ID_STALE_EDITION` | `classificationId` was issued under a prior `hmtEdition` whose entry has materially changed |
| `UNIT_FAMILY_MISMATCH` | Volume units for a solid-form HMT entry, or mass units for a liquid, with no valid basis |
| `TRANSPORT_MODE_CONFLICT` | Items within one package declare different `transportMode` values |
| `UNKNOWN_HAZMAT_ID` | `hazmatId` not present in the loaded HMT edition |
| `INNER_PACKAGING_UNDERSPECIFIED` | Rules requiring per-inner evaluation triggered but `numberOfInnerPackagings` absent |
| `SCHEMA_VALIDATION_FAILED` | Structural/type errors (standard) |

---

## 4. `POST /api/v1/hazmat/classify`

### 4.1 Request

```json
{
  "materialDescription": "70% isopropyl rubbing alcohol, 16oz bottles",
  "productId": "SKU-123",
  "hints": {
    "physicalForm": "liquid",
    "concentrationPercent": 70,
    "casNumber": "67-63-0",
    "flashPointCelsius": null
  }
}
```

### 4.2 Response

```json
{
  "candidates": [
    {
      "classificationId": "cls_9f2ab3e1c44d",
      "hazmatId": "UN1219",
      "properShippingName": "Isopropanol",
      "hazardClass": "class_3_flammable_liquid",
      "packingGroup": "II",
      "subsidiaryClasses": [],
      "confidence": 0.94,
      "matchBasis": ["synonym: isopropyl alcohol", "CAS 67-63-0 exact match", "concentration consistent with PG II"],
      "requiresConfirmation": false
    },
    {
      "classificationId": "cls_1e77dd02ab90",
      "hazmatId": "UN1987",
      "properShippingName": "Alcohols, n.o.s.",
      "hazardClass": "class_3_flammable_liquid",
      "packingGroup": "II",
      "confidence": 0.41,
      "matchBasis": ["token match: alcohol (n.o.s. entry, deprioritized vs. specific match)"],
      "requiresConfirmation": true
    }
  ],
  "hmtEdition": "49CFR-2025-10-01"
}
```

### 4.3 `classificationId` construction (stateless tamper-evidence)

```
classificationId = "cls_" + truncate(
  sha256(hazmatId | properShippingName | packingGroup | hazardClass |
         sorted(subsidiaryClasses) | hmtEdition | idSchemeVersion), 12)
```

Properties:
- **No storage required** — `/validate` recomputes and compares. A mismatch means the identity tuple was mutated between classification and validation.
- **Edition-bound** — an ID minted under a prior edition fails cleanly (`CLASSIFICATION_ID_STALE_EDITION`) when the underlying entry has changed, forcing reclassification against current regs.
- **Persistence-ready** — when stateful mode lands, the same ID becomes the primary key for stored classification events; no contract change.

Matching pipeline (v1, no LLM): normalization → exact CAS/UN match → synonym table → trigram/token scoring against PSN corpus → N.O.S. demotion when specific entries match → confidence calibration → threshold gate for `requiresConfirmation`. LLM-assisted tier deferred to phase 2 for low-confidence residue, consistent with the deterministic-engine architecture decision.

---

## 5. Statelessness Architecture Notes (Decision #7)

The engine core is a **pure function**: `(request, referenceDataEdition, engineVersion) → result`. Consequences:

- Horizontally scalable with zero coordination; reference tables loaded in memory per instance (HMT + matrices ≈ small MBs)
- `validationDigest` gives customers audit capability without server state
- Future stateful mode = a thin persistence decorator around the pure core: store request/result keyed by a newly-minted `validationId`, populate the already-reserved response field. Additive, non-breaking.
- Idempotency is inherent — no idempotency-key machinery needed in v1

---

## 6. Explicit v1 Boundaries

1. **Ground (highway) fully encoded.** Air: only the patterns already modeled in Mega Method `HazmatInfo` (LQ air, small battery exceptions PI965–970); everything else returns `not_evaluated` — never silent.
2. **International lanes** → `regime: INTERNATIONAL_NOT_EVALUATED` findings (IATA DGR / IMDG out of scope).
3. **Special provisions**: top ~30 by frequency for target commodity sets encoded; unencoded SPs surface as `SPECIAL_PROVISION_NOT_EVALUATED` warnings with SP text.
4. **Carrier-specific restrictions** (FedEx/UPS hazmat programs): phase 2 overlay via `ruleSource: carrier`. Data model supports it from day one.
5. **Part 178 packaging certification**: attestation only.
6. **Vehicle-level segregation**: informational notes only; within-package is authoritative scope.
7. **Non-hazmat reactivity** with co-packed hazmat: out of scope (requires product-level chemical data).

---

## 7. Open Items for Next Iterations

1. **Reference data schema** — compiled shapes for: HMT row (all columns incl. 8A/8B/8C, 9A/9B), segregation matrix cell + footnote overlays, §173.24(e) chemical incompatibility supplemental table, LQ/EQ thresholds, special provision records, synonym/CAS lookup. Versioning + eCFR drift-detection pipeline.
2. **Rule engine evaluation model** — rule interface, tier ordering, short-circuit semantics, how `ruleSource` overlays compose.
3. **Classification matcher detail** — synonym table curation strategy, confidence calibration approach, threshold policy.
4. **Non-functionals** — latency target (<50 ms p99 with in-memory tables), auth scope, rate limiting, multi-tenancy posture.
5. **Mega Method integration path** — pre-flight (v1) → optional inline enforcement flag inside `MegaShipmentProcess` that can block label generation (future). Contract designed so this is config, not redesign.
6. **Quantity semantics verification** — confirm with delivery-experience-service owners how `hazmatInfo.quantity` is interpreted today for carrier document generation, to guarantee the validator and label pipeline agree.
