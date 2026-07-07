"""Pure evaluation core (rule model §1):

    evaluate(request, bundle, …) → ValidateResponse

Deterministic: same (request, bundle, engineVersion) ⇒ identical result and
identical validationDigest. No I/O, no clock (``evaluated_at`` is injected), no
RNG. The API layer (M6) wraps this with auth/limits/edition selection.
"""

from __future__ import annotations

import hashlib
import json
from typing import Optional

from engine.air import (
    air_capability_warnings,
    air_inner_limit_checks,
    air_lq_checks,
    air_lq_determination,
)
from engine.bundle import EditionBundle
from engine.phase0 import EvaluationContext, ResolvedPackage, run_phase0
from engine.tiers import (
    AIR_MODES,
    PackageEvaluation,
    tier1_material,
    tier2_quantity,
    tier3_relief,
    tier4_segregation,
    tier5_packaging,
)
from engine.versions import DISCLAIMER, ENGINE_VERSION
from models import ValidateRequest, ValidateResponse

# re-exported for callers that catch phase-0 failures
from engine.phase0 import InputErrorsFailure  # noqa: F401


def compute_digest(request: ValidateRequest, edition_id: str,
                   engine_version: str = ENGINE_VERSION) -> str:
    canonical = json.dumps(request.to_wire(), sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False)
    material = f"{canonical}|{edition_id}|{engine_version}"
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _evaluate_package(rp: ResolvedPackage, bundle: EditionBundle, mode: str,
                      regime: str) -> PackageEvaluation:
    ev = PackageEvaluation()
    tier1_material(rp, ev, bundle, mode, regime)     # 1 material
    tier2_quantity(rp, ev, bundle, mode)             # 2 quantity
    if mode in AIR_MODES:                            # 2a §173.27(f) quantity rules
        air_inner_limit_checks(rp, ev, bundle, mode)   # Tables 1/2 (fully regulated)
        air_lq_checks(rp, ev, bundle, mode)            # (f)(2) + Table 3 (LQ-relying)
    tier3_relief(rp, ev, bundle, mode)               # 3 relief (determinations)
    if mode in AIR_MODES:                            # 3a air overlay on LQ determination
        air_lq_determination(rp, ev, bundle, mode)
    tier4_segregation(rp, ev, bundle)                # 4 segregation (consumes 3)
    tier5_packaging(rp, ev, bundle, mode)            # 5 packaging (incl. §173.27(a) bump)
    if mode in AIR_MODES:
        air_capability_warnings(rp, ev, bundle, mode)  # §173.27(c)/(d)/(e)
        ev.finding("warning",
            code="AIR_EVALUATION_PARTIAL_V1",
            regulation="49 CFR Part 175; §172.204(c)(3)",
            message=("Air-mode evaluation covers the HMT column 9A/9B limits and §173.27 "
                     "(PG II performance bump, Tables 1–3 quantity limits, air LQ "
                     "eligibility; pressure/closure/absorbent requirements surfaced as "
                     "warnings). Not evaluated: Part 175 operator/acceptance duties, "
                     "marking and labeling verification (incl. CARGO AIRCRAFT ONLY per "
                     "§172.402(c)), the §172.204(c)(3) shipper certification statement, "
                     "and kit/§173.230-referred entries. Findings remain necessary but "
                     "not sufficient."),
            itemsInvolved=[i.line_id for i in rp.items],
            details={"constraint": "air_scope_partial_v2", "mode": mode,
                     "encoded": ["172.101 columns 9A/9B", "173.27(a) performance bump",
                                 "173.27(f) Tables 1-2", "173.27(f)(2) + Table 3 (air LQ)",
                                 "173.27(c)/(d)/(e) applicability warnings"],
                     "notEvaluated": ["Part 175 operator/acceptance duties",
                                      "marking and labeling verification",
                                      "172.204(c)(3) certification statement",
                                      "kit/173.230-referred entries"]})
    return ev


def _status(ev: PackageEvaluation) -> str:
    if ev.violations:
        return "non_compliant"
    if ev.warnings:
        return "compliant_with_warnings"
    return "compliant"


def _finding_wire(f: dict) -> dict:
    """Order finding keys for stable, contract-shaped output."""
    out = {}
    for key in ("code", "severity", "regulation", "message", "itemsInvolved",
                "remediation", "ruleSource", "sourceBasis", "details"):
        if key in f and f[key] is not None:
            out[key] = f[key]
    return out


def _derived_quantities(rp: ResolvedPackage) -> list[dict]:
    out = []
    for item in rp.items:
        d: dict = {
            "orderItemReferenceIdentifier": item.line_id,
            "hazmatId": item.entry.identification_number,
            "perUnit": {"quantity": round(item.per_unit_qty, 6), "units": item.unit},
        }
        if item.per_inner_qty is not None:
            per_inner = {"quantity": round(item.per_inner_qty, 6), "units": item.unit}
            if item.per_inner_derived:
                per_inner["derived"] = True
            d["perInnerPackaging"] = per_inner
        d["lineAggregate"] = {"quantity": round(item.line_aggregate, 6), "units": item.unit}
        if item.inner_count is not None:
            d["totalInnerPackagings"] = item.inner_count * item.order_quantity
        out.append(d)
    return out


def _relief_wire(ev: PackageEvaluation) -> dict:
    out = {}
    for key in ("limitedQuantity", "exceptedQuantity", "smallLithiumBattery"):
        det = ev.determinations.get(key)
        if det:
            out[key] = {k: v for k, v in det.value.items() if v is not None}
    return out


def _cross_package_notes(ctx: EvaluationContext, bundle: EditionBundle,
                         evaluations: dict[str, PackageEvaluation]) -> list[dict]:
    """Informational vehicle-level pass (contract decision #5): packages that
    are individually acceptable but whose classes the §177.848 matrix would
    prohibit on one vehicle."""
    from engine.tiers import _axis_keys  # shared axis mapping

    notes = []
    pkgs = ctx.packages
    for i, pa in enumerate(pkgs):
        for pb in pkgs[i + 1:]:
            worst: Optional[dict] = None
            for a in pa.items:
                if a.line_id in evaluations[pa.package_id].suppressed_items:
                    continue
                for b in pb.items:
                    if b.line_id in evaluations[pb.package_id].suppressed_items:
                        continue
                    for ka, qa in _axis_keys(a):
                        for kb, qb in _axis_keys(b):
                            for rec in bundle.segregation.lookup(ka, kb):
                                if rec["classAQualifier"] not in (None, qa):
                                    continue
                                if rec["classBQualifier"] not in (None, qb):
                                    continue
                                if rec["value"] in ("X", "O") and worst is None:
                                    worst = {"rec": rec, "a": a, "b": b}
            if worst:
                rec, a, b = worst["rec"], worst["a"], worst["b"]
                notes.append({
                    "code": "CROSS_PACKAGE_SEGREGATION_NOTE",
                    "message": (f"Packages '{pa.package_id}' and '{pb.package_id}' contain "
                                f"classes ({a.entry.hazard_class} and {b.entry.hazard_class}) "
                                f"that §177.848(d) restricts from loading on the same transport "
                                f"vehicle (cell '{rec['value']}'). Within-package compliance is "
                                f"unaffected; carrier loading practices govern vehicle-level "
                                f"segregation."),
                    "packagesInvolved": [pa.package_id, pb.package_id],
                    "regulation": "49 CFR §177.848(d)",
                    "details": {"matrixCell": rec["value"], "classA": rec["classA"],
                                "classB": rec["classB"], "sourceRecordId": rec["matrixId"]},
                })
    return notes


def evaluate(request: ValidateRequest, bundle: EditionBundle,
             engine_version: str = ENGINE_VERSION,
             other_editions: list[EditionBundle] | None = None,
             evaluated_at: str = "1970-01-01T00:00:00Z") -> ValidateResponse:
    """May raise InputErrorsFailure (→ HTTP 400 at the API layer)."""
    ctx = run_phase0(request, bundle, other_editions)
    include_trace = bool(request.options and request.options.include_evaluation_trace)

    package_results = []
    evaluations: dict[str, PackageEvaluation] = {}

    for rp in ctx.packages:
        if ctx.regime == "INTERNATIONAL_NOT_EVALUATED":
            ev = PackageEvaluation()
            ev.finding("warning",
                code="INTERNATIONAL_REGIME_NOT_EVALUATED",
                regulation="49 CFR §171.22–171.26 (IATA DGR / IMDG out of scope v1)",
                message=("This lane is international; IATA DGR / IMDG requirements govern and "
                         "are not evaluated in v1. No 49 CFR compliance assurance is expressed "
                         "for this package."),
                itemsInvolved=[i.line_id for i in rp.items],
                details={"constraint": "regime_not_evaluated", "regime": ctx.regime})
            ev.record("rule_regime_gate", "material", {"package": rp.package_id},
                      "warning", finding_code="INTERNATIONAL_REGIME_NOT_EVALUATED")
        else:
            ev = _evaluate_package(rp, bundle, rp.transport_mode, ctx.regime)

        evaluations[rp.package_id] = ev

        # phase-0 infos (e.g. INNER_QUANTITY_DERIVED_EVEN_SPLIT) attach to their package
        for info in ctx.infos:
            if info["package"] == rp.package_id:
                ev.infos.insert(0, {"code": info["code"], "severity": "info",
                                    "message": info["message"]})

        result: dict = {
            "packageReferenceIdentifier": rp.package_id,
            "status": _status(ev),
            "violations": [_finding_wire(f) for f in ev.violations],
            "warnings": [_finding_wire(f) for f in ev.warnings],
            "infos": [_finding_wire(f) for f in ev.infos],
            "reliefDeterminations": _relief_wire(ev),
            "derivedQuantities": _derived_quantities(rp),
        }

        if request.evaluate_all_modes and ctx.regime == "US_DOMESTIC_49CFR":
            mode_map: dict = {}
            ground_ev = ev if rp.transport_mode == "ground" else \
                _evaluate_package(rp, bundle, "ground", ctx.regime)
            entry: dict = {"status": _status(ground_ev)}
            if ground_ev.violations:
                entry["violationCodes"] = sorted({f["code"] for f in ground_ev.violations})
            mode_map["ground"] = entry
            for mode in sorted(AIR_MODES):
                mode_map[mode] = {"status": "not_evaluated",
                                  "reason": "IATA_REGIME_OUT_OF_SCOPE_V1"}
            result["modeCompliance"] = mode_map

        package_results.append(result)

    statuses = [r["status"] for r in package_results]
    overall = ("non_compliant" if "non_compliant" in statuses
               else "compliant_with_warnings" if "compliant_with_warnings" in statuses
               else "compliant")

    cross_notes = []
    if ctx.regime == "US_DOMESTIC_49CFR" and len(ctx.packages) > 1:
        cross_notes = _cross_package_notes(ctx, bundle, evaluations)

    body: dict = {
        "status": overall,
        "validationId": None,
        "validationDigest": compute_digest(request, bundle.edition_id, engine_version),
        "engineVersion": engine_version,
        "hmrEdition": bundle.edition_id,
        "evaluatedAt": evaluated_at,
        "regime": ctx.regime,
        "packages": package_results,
        "crossPackageNotes": cross_notes,
        "disclaimer": DISCLAIMER,
    }
    if include_trace:
        # trace is always computed internally (cheap); serialized only on request
        body["trace"] = [step for rp in ctx.packages
                         for step in evaluations[rp.package_id].trace]
    return ValidateResponse.model_validate(body)
