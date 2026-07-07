"""§173.27 air-transport rules (Tables 1–3, LQ-air eligibility, capability
requirements). Extends tiers 2/3/5 for declared air modes.

All thresholds come from the edition bundle's ``air_transport_rules`` table
(transcribed from the pinned Part 173 source — DECISIONS D-0023..D-0026);
this module is evaluator logic only.

Fail-closed posture (D-0024, graded): when the inner-packaging material family
is unknown, exceeding the *permissive* (metal/plastic) column blocks; exceeding
only the *strict* (glass/earthenware/fiber) column warns — a legal shipment is
never blocked on an assumption, and the gap is loud.
"""

from __future__ import annotations

from typing import Optional

from compiler.schema import HmtEntry, ModeQuantityLimit
from engine.bundle import EditionBundle
from engine.phase0 import ResolvedItem, ResolvedPackage
from engine.tiers import (
    AIR_MODES,
    PackageEvaluation,
    _active_items,
    _fmt,
    _qty,
)

# --------------------------------------------------------------- materials ---

_STRICT_MATERIAL_CUES = ("glass", "earthenware", "ceramic", "porcelain", "fiber", "fibre")
_PERMISSIVE_MATERIAL_CUES = ("metal", "steel", "alumin", "tin", "plastic", "poly",
                             "hdpe", "ldpe", "pet ", "pet_", "petbottle")

STRICT = "glass_earthenware_fiber"
PERMISSIVE = "metal_plastic"


def inner_material_family(inner_packaging_type: Optional[str]) -> Optional[str]:
    """Free-text innerPackagingType → Table 1/2/3 material column (D-0025)."""
    if not inner_packaging_type:
        return None
    t = inner_packaging_type.lower()
    if any(c in t for c in _STRICT_MATERIAL_CUES):
        return STRICT
    if any(c in t for c in _PERMISSIVE_MATERIAL_CUES) or t.rstrip("s").endswith("pet"):
        return PERMISSIVE
    return None


def _class_root(e: HmtEntry) -> str:
    return (e.hazard_class or "").split(".")[0]


def _subsidiaries(e: HmtEntry) -> set[str]:
    """Label codes beyond the primary (column 6), '1.4S'-style suffixes bared."""
    subs = set()
    for c in e.label_codes[1:]:
        c = c.strip()
        if not c or c == "None":
            continue
        if c[0] == "1" and c[-1].isalpha():
            c = c[:-1]
        subs.add(c)
    return subs


def _mode_limit(e: HmtEntry, mode: str):
    return (e.quantity_limits.passenger_aircraft_rail
            if mode == "passenger_and_cargo_aircraft"
            else e.quantity_limits.cargo_aircraft_only)


# ------------------------------------------------- Tables 1 & 2 (tier 2) -----

def air_inner_limit_checks(rp: ResolvedPackage, ev: PackageEvaluation,
                           bundle: EditionBundle, mode: str) -> None:
    """§173.27(f) Tables 1/2: per-inner caps for combination packagings on the
    fully-regulated air path (UN-spec attested). LQ-relying packages are
    governed by Table 3 (air_lq_checks)."""
    att = rp.package.attestations
    if not (att and att.un_spec_packaging):
        return
    rule = next((r for r in bundle.air_rules.values()
                 if r.get("kind") == "air_inner_limit_table" and r.get("mode") == mode), None)
    if rule is None:
        return

    for item in _active_items(rp, ev):
        e = item.entry
        scope = {"package": rp.package_id, "item": item.line_id}
        limit = _mode_limit(e, mode)
        if not isinstance(limit, ModeQuantityLimit):
            continue  # forbidden handled in tier 1; no numeric bracket otherwise
        form = "liquid" if item.unit_family == "volume" else "solid"
        no_cap = rule["noInnerLimitAbove"][form]
        if limit.quantity > no_cap["quantity"]:
            ev.record(rule["ruleId"], "quantity", scope, "pass",
                      records=[rule["ruleId"], e.entry_id])
            continue

        ov = rule["class9Overrides"][form]
        if e.identification_number in ov["identificationNumbers"]:
            strict_lim, perm_lim, unit = ov["glassEarthenwareFiber"], ov["metalPlastic"], ov["unit"]
            basis = ov["textBasis"]
        else:
            bracket = next((b for b in rule["brackets"][form]
                            if limit.quantity <= b["maxPackageQty"]), None)
            if bracket is None:
                continue
            strict_lim, perm_lim, unit = (bracket["glassEarthenwareFiber"],
                                          bracket["metalPlastic"], bracket["unit"])
            basis = bracket["textBasis"]

        if item.per_inner_qty is None:
            ev.finding("warning",
                code="AIR_INNER_LIMIT_NOT_EVALUABLE",
                regulation=rule["citation"],
                message=(f"{rule['citation']} caps the net capacity of each inner packaging "
                         f"for {e.identification_number} by air, but per-inner quantity is "
                         f"unavailable (declare perInnerPackagingQuantity or "
                         f"numberOfInnerPackagings)."),
                itemsInvolved=[item.line_id],
                sourceBasis="curated",
                details={"constraint": "air_inner_limit_not_evaluable",
                         "mode": mode, "sourceRecordId": rule["ruleId"]})
            ev.record(rule["ruleId"], "quantity", scope, "warning",
                      records=[rule["ruleId"], e.entry_id],
                      finding_code="AIR_INNER_LIMIT_NOT_EVALUABLE")
            continue

        family = inner_material_family(item.inner_packaging_type)
        _graded_inner_check(
            ev, rule["ruleId"], rule["citation"], scope, item, family,
            strict_lim, perm_lim, unit, mode, basis,
            code_exceeded="AIR_INNER_QUANTITY_EXCEEDED",
            code_material_dependent="AIR_INNER_LIMIT_MATERIAL_DEPENDENT")


def _graded_inner_check(ev, rule_id, citation, scope, item, family,
                        strict_lim, perm_lim, unit, mode, basis,
                        code_exceeded, code_material_dependent) -> bool:
    """D-0024 graded enforcement. Returns True if a blocking finding fired."""
    q = item.per_inner_qty
    e = item.entry
    applicable = {STRICT: strict_lim, PERMISSIVE: perm_lim}.get(family)

    def details(lim, extra=None):
        d = {"constraint": "air_per_inner_max", "mode": mode,
             "limit": _qty(lim, unit),
             "observed": {**_qty(q, unit),
                          "derivation": "derived_even_split" if item.per_inner_derived else "declared"},
             "excess": _qty(q - lim, unit),
             "innerPackagingMaterialFamily": family,
             "appliesTo": {"hazmatId": e.identification_number,
                           "packingGroup": e.packing_group,
                           "scope": "per_inner_packaging"},
             "textBasis": basis, "sourceRecordId": rule_id}
        if extra:
            d.update(extra)
        return d

    if applicable is not None:
        if q > applicable:
            ev.finding("blocking",
                code=code_exceeded,
                regulation=citation,
                message=(f"Per-inner-packaging quantity {_fmt(q)} {unit} of "
                         f"{e.identification_number} exceeds the {_fmt(applicable)} {unit} "
                         f"{citation} inner-packaging limit for "
                         f"{family.replace('_', '/')} inners by "
                         f"{mode.replace('_', ' ')}."),
                itemsInvolved=[item.line_id],
                remediation="Use smaller inner packagings or ship by ground.",
                sourceBasis="curated",
                details=details(applicable))
            ev.record(rule_id, "quantity", scope, "violation",
                      records=[rule_id, e.entry_id], finding_code=code_exceeded)
            return True
        ev.record(rule_id, "quantity", scope, "pass", records=[rule_id, e.entry_id])
        return False

    # material family unknown — graded (D-0024)
    if q > perm_lim:
        ev.finding("blocking",
            code=code_exceeded,
            regulation=citation,
            message=(f"Per-inner-packaging quantity {_fmt(q)} {unit} of "
                     f"{e.identification_number} exceeds the {_fmt(perm_lim)} {unit} "
                     f"{citation} inner-packaging limit by {mode.replace('_', ' ')} "
                     f"regardless of inner packaging material."),
            itemsInvolved=[item.line_id],
            remediation="Use smaller inner packagings or ship by ground.",
            sourceBasis="curated",
            details=details(perm_lim, {"materialIndependent": True}))
        ev.record(rule_id, "quantity", scope, "violation",
                  records=[rule_id, e.entry_id], finding_code=code_exceeded)
        return True
    if q > strict_lim:
        ev.finding("warning",
            code=code_material_dependent,
            regulation=citation,
            message=(f"Per-inner-packaging quantity {_fmt(q)} {unit} of "
                     f"{e.identification_number} exceeds the {_fmt(strict_lim)} {unit} "
                     f"{citation} limit for glass, earthenware or fiber inner packagings "
                     f"(metal/plastic limit {_fmt(perm_lim)} {unit} is met). "
                     f"innerPackagingType was not recognizable; confirm the inner "
                     f"packaging material."),
            itemsInvolved=[item.line_id],
            remediation="Declare a recognizable innerPackagingType (e.g. 'plastic_bottle').",
            sourceBasis="curated",
            details=details(strict_lim, {"permissiveLimit": _qty(perm_lim, unit),
                                         "materialUnknown": True}))
        ev.record(rule_id, "quantity", scope, "warning",
                  records=[rule_id, e.entry_id], finding_code=code_material_dependent)
        return False
    ev.record(rule_id, "quantity", scope, "pass", records=[rule_id, e.entry_id])
    return False


# ------------------------------------------------ LQ air (tiers 2 and 3) -----

def _lq_rule(bundle: EditionBundle) -> Optional[dict]:
    return next((r for r in bundle.air_rules.values()
                 if r.get("kind") == "air_limited_quantity"), None)


def air_lq_eligibility(rule: dict, item: ResolvedItem) -> tuple[bool, Optional[str], Optional[str]]:
    """§173.27(f)(2)(i)(A)-(G) → (eligible, reason, basis). Referral rows are
    handled by the Table 3 lookup, not here."""
    e = item.entry
    root = _class_root(e)
    div = e.hazard_class or ""
    subs = _subsidiaries(e)
    psn = e.proper_shipping_name.lower()
    for x in rule["notAuthorized"]:
        basis = f"§173.27{x['basis']}"
        if "packingGroups" in x and e.packing_group in x["packingGroups"]:
            return False, "Packing Group I is not authorized as limited quantity by aircraft", basis
        if "hazardClassRoots" in x and root in x["hazardClassRoots"]:
            if e.identification_number in x.get("exceptIdentificationNumbers", []):
                continue
            return False, x["textBasis"], basis
        if "identificationNumbers" in x and not x.get("selfReactiveOnly") and \
                e.identification_number in x["identificationNumbers"]:
            return False, x["textBasis"], basis
        if "divisions" in x and div in x["divisions"]:
            if x.get("physicalForms") and item.unit_family != \
                    ("volume" if "liquid" in x["physicalForms"] else "mass"):
                continue
            if x.get("selfReactiveOnly"):
                if "self-reactive" in psn or e.identification_number in x.get("identificationNumbers", []):
                    return False, x["textBasis"], basis
                continue
            if e.identification_number in x.get("exceptIdentificationNumbers", []):
                if x.get("exceptCondition") == "no_subsidiary_risk" and subs:
                    return False, x["textBasis"], basis
                continue
            return False, x["textBasis"], basis
        if x.get("primaryOrSubsidiary") and set(x.get("divisions", [])) & subs:
            return False, x["textBasis"], basis
    return True, None, None


def table3_row(rule: dict, item: ResolvedItem) -> Optional[dict]:
    e = item.entry
    root = _class_root(e)
    form = "liquid" if item.unit_family == "volume" else "solid"
    for row in rule["table3"]:
        if row.get("hazardClass") is not None:
            if row["hazardClass"] != e.hazard_class:
                continue
        elif row.get("hazardClassRoot") is not None:
            if row["hazardClassRoot"] != root:
                continue
        if row.get("form") and row["form"] != form:
            continue
        if row.get("packingGroup") and row["packingGroup"] != e.packing_group:
            continue
        return row
    return None


def _row_inner_limits(row: dict, item: ResolvedItem) -> Optional[tuple[float, float, str]]:
    """(strict, permissive, unit) for the item, applying subsidiary and UN-id
    overrides. None → no per-inner limit expressed for this item."""
    e = item.entry
    for m in row.get("innerIdMap", []):
        if e.identification_number in m["identificationNumbers"]:
            if m.get("referTo"):
                return None  # referral rows handled by caller via referTo
            return m["quantity"], m["quantity"], m["unit"]
    if row.get("innerIdMap"):
        return None
    inner = row.get("inner")
    if not inner:
        return None
    strict, perm, unit = inner["glassEarthenwareFiber"], inner["metalPlastic"], inner["unit"]
    subs = _subsidiaries(e)
    for ov in row.get("innerOverrides", []):
        if set(ov["ifSubsidiaryAny"]) & subs:
            strict = min(strict, ov["glassEarthenwareFiber"])
            perm = min(perm, ov["metalPlastic"])
    for ov in row.get("innerIdOverrides", []):
        if e.identification_number in ov["identificationNumbers"]:
            strict = perm = ov["quantity"]
    return strict, perm, unit


def _row_outer_limit(row: dict, item: ResolvedItem) -> Optional[dict]:
    e = item.entry
    subs = _subsidiaries(e)
    outer = row.get("outerMax")
    if outer is None:
        return None
    outer = dict(outer)
    for ov in row.get("outerOverrides", []):
        if set(ov["ifSubsidiaryAny"]) & subs and ov["quantity"] < outer["quantity"]:
            outer["quantity"] = ov["quantity"]
            outer["textBasis"] = ov.get("textBasis")
    for ov in row.get("outerIdOverrides", []):
        if e.identification_number in ov["identificationNumbers"]:
            outer = {**outer, **{k: v for k, v in ov.items() if k != "identificationNumbers"}}
    return outer


def air_lq_checks(rp: ResolvedPackage, ev: PackageEvaluation,
                  bundle: EditionBundle, mode: str) -> None:
    """Tier-2-style blocking checks for packages that *depend* on LQ relief by
    air (no UN-spec attestation) — D-0016 semantics."""
    att = rp.package.attestations
    if att and att.un_spec_packaging:
        return
    rule = _lq_rule(bundle)
    if rule is None:
        return
    active = _active_items(rp, ev)
    if not active:
        return
    rid = rule["ruleId"]

    forms = set()
    for item in active:
        e = item.entry
        scope = {"package": rp.package_id, "item": item.line_id}
        forms.add(item.unit_family)

        # (f)(2)(i) authorization + column 9A authorization
        ok, reason, basis = air_lq_eligibility(rule, item)
        pax_limit = e.quantity_limits.passenger_aircraft_rail
        if ok and pax_limit == "forbidden" and rule.get("requiresPassengerAircraftAuthorization"):
            ok, reason, basis = (False,
                "material is not authorized aboard passenger-carrying aircraft "
                "(§172.101 column 9A: Forbidden), required for limited quantity by aircraft",
                "§173.27(f)(2)(i)")
        if not ok:
            ev.finding("blocking",
                code="AIR_LQ_NOT_AUTHORIZED",
                regulation=f"49 CFR {basis}",
                message=(f"'{e.proper_shipping_name}' ({e.identification_number}) is not "
                         f"authorized for transport as a limited quantity by aircraft: {reason}. "
                         f"No UN-spec packaging is attested, so this package has no lawful "
                         f"air-transport basis."),
                itemsInvolved=[item.line_id],
                remediation="Attest UN-spec packaging to ship fully regulated by air, or ship by ground.",
                sourceBasis="curated",
                details={"constraint": "air_lq_not_authorized", "mode": mode,
                         "basis": basis,
                         "appliesTo": {"hazmatId": e.identification_number,
                                       "packingGroup": e.packing_group},
                         "sourceRecordId": rid})
            ev.record(rid, "quantity", scope, "violation",
                      records=[rid, e.entry_id], finding_code="AIR_LQ_NOT_AUTHORIZED")
            continue

        row = table3_row(rule, item)
        if row is None or row.get("authorized") is False:
            # eligibility above should have caught authorized:false rows; a
            # missing row is a loud gap, never a silent pass
            ev.finding("warning",
                code="AIR_LQ_ROW_NOT_FOUND",
                regulation=rule["citation"],
                message=(f"No Table 3 row matches {e.identification_number} "
                         f"(Class {e.hazard_class}, PG {e.packing_group or 'none'}); "
                         f"air LQ limits were not evaluated for this item."),
                itemsInvolved=[item.line_id],
                sourceBasis="curated",
                details={"constraint": "air_lq_row_not_found", "mode": mode,
                         "sourceRecordId": rid})
            ev.record(rid, "quantity", scope, "warning",
                      records=[rid, e.entry_id], finding_code="AIR_LQ_ROW_NOT_FOUND")
            continue
        if row.get("evaluable") is False or row.get("referTo"):
            ev.finding("warning",
                code="AIR_LQ_SECTION_REFERRED",
                regulation=rule["citation"],
                message=(f"Air limited-quantity treatment of {e.identification_number} is "
                         f"governed by §{row['referTo']}, which is not encoded in this engine "
                         f"version. Manual review required."
                         + (f" Note: {row['note']}" if row.get("note") else "")),
                itemsInvolved=[item.line_id],
                sourceBasis="curated",
                details={"constraint": "not_encoded", "referTo": row.get("referTo"),
                         "mode": mode, "sourceRecordId": f"{rid}:{row['rowId']}"})
            ev.record(rid, "quantity", scope, "warning",
                      records=[rid, e.entry_id], finding_code="AIR_LQ_SECTION_REFERRED")
            continue

        lims = _row_inner_limits(row, item)
        if lims and item.per_inner_qty is not None:
            strict_lim, perm_lim, unit = lims
            family = inner_material_family(item.inner_packaging_type)
            _graded_inner_check(
                ev, f"{rid}:{row['rowId']}", f"{rule['citation']} ({row['rowId']})",
                scope, item, family, strict_lim, perm_lim, unit, mode,
                row.get("note") or rule["citation"],
                code_exceeded="AIR_LQ_INNER_QUANTITY_EXCEEDED",
                code_material_dependent="AIR_LQ_INNER_LIMIT_MATERIAL_DEPENDENT")

        outer = _row_outer_limit(row, item)
        if outer and outer.get("basis") == "net":
            agg = rp.aggregates.get(e.identification_number, 0.0)
            if agg > outer["quantity"]:
                ev.finding("blocking",
                    code="AIR_LQ_OUTER_QUANTITY_EXCEEDED",
                    regulation=rule["citation"],
                    message=(f"Package net quantity {_fmt(agg)} {outer['unit']} of "
                             f"{e.identification_number} exceeds the {_fmt(outer['quantity'])} "
                             f"{outer['unit']} Table 3 maximum per outer package for a "
                             f"PG {e.packing_group} Class {e.hazard_class} "
                             f"{'liquid' if item.unit_family == 'volume' else 'solid'}"
                             + (f" ({outer['textBasis']})" if outer.get("textBasis") else "")
                             + "."),
                    itemsInvolved=[item.line_id],
                    remediation="Split the package, or attest UN-spec packaging to ship fully regulated.",
                    sourceBasis="curated",
                    details={"constraint": "air_lq_outer_max", "mode": mode,
                             "limit": _qty(outer["quantity"], outer["unit"]),
                             "observed": {**_qty(agg, outer["unit"]), "derivation": "declared"},
                             "excess": _qty(agg - outer["quantity"], outer["unit"]),
                             "appliesTo": {"hazmatId": e.identification_number,
                                           "packingGroup": e.packing_group,
                                           "scope": "per_package_aggregate"},
                             "sourceRecordId": f"{rid}:{row['rowId']}"})
                ev.record(rid, "quantity", scope, "violation",
                          records=[rid, e.entry_id], finding_code="AIR_LQ_OUTER_QUANTITY_EXCEEDED")

    # 30 kg gross cap (f)(2)(iii)
    cap = rule["packageConstraints"]["grossWeightMax"]
    if rp.gross_weight_kg is not None and rp.gross_weight_kg > cap["quantity"]:
        ev.finding("blocking",
            code="AIR_LQ_GROSS_WEIGHT_EXCEEDED",
            regulation="49 CFR §173.27(f)(2)(iii)",
            message=(f"Package gross weight {_fmt(rp.gross_weight_kg)} kg exceeds the "
                     f"{_fmt(cap['quantity'])} kg limited-quantity-by-aircraft gross weight cap."),
            itemsInvolved=[i.line_id for i in active],
            remediation="Split the package or attest UN-spec packaging.",
            sourceBasis="curated",
            details={"constraint": "package_gross_weight_max", "mode": mode,
                     "limit": cap,
                     "observed": {**_qty(rp.gross_weight_kg, "kg"), "derivation": "declared"},
                     "excess": _qty(rp.gross_weight_kg - cap["quantity"], "kg"),
                     "appliesTo": {"scope": "package_gross"},
                     "sourceRecordId": rid})
        ev.record(rid, "quantity", {"package": rp.package_id}, "violation",
                  records=[rid], finding_code="AIR_LQ_GROSS_WEIGHT_EXCEEDED")

    # mixed solid+liquid outer totals: 'calculated in kilograms' not computed (D-0026)
    if forms == {"volume", "mass"}:
        ev.finding("warning",
            code="AIR_LQ_MIXED_CONTENTS_NOT_EVALUATED",
            regulation=rule["citation"],
            message=("This package mixes solid and liquid limited-quantity contents; "
                     "§173.27(f)(2)(i) requires the combined maximum net quantity to be "
                     "calculated in kilograms across all represented classes, which is not "
                     "computed in this engine version. Manual review required."),
            itemsInvolved=[i.line_id for i in active],
            sourceBasis="curated",
            details={"constraint": "air_lq_mixed_contents", "mode": mode,
                     "sourceRecordId": rid})
        ev.record(rid, "quantity", {"package": rp.package_id}, "warning",
                  records=[rid], finding_code="AIR_LQ_MIXED_CONTENTS_NOT_EVALUATED")


def air_lq_determination(rp: ResolvedPackage, ev: PackageEvaluation,
                         bundle: EditionBundle, mode: str) -> None:
    """Overlay the tier-3 limitedQuantity determination for declared air modes:
    LQ by aircraft = ground-section LQ eligibility (HMT col 8A) AND
    §173.27(f)(2) authorization AND Table 3 / gross-weight limits."""
    det = ev.determinations.get("limitedQuantity")
    rule = _lq_rule(bundle)
    if det is None or rule is None:
        return
    rid = rule["ruleId"]
    scope = {"package": rp.package_id}
    active = _active_items(rp, ev)

    if not det.value.get("eligible"):
        det.value.setdefault("reason", "")
        det.value["reason"] = (det.value["reason"] + "; " if det.value["reason"] else "") + \
            "air LQ (§173.27(f)(2)) additionally requires the ground LQ section to apply"
        ev.record(rid, "relief", scope, "determination", records=[rid])
        return

    reasons: list[str] = []
    constraints: list[str] = list(det.value.get("constraintsSatisfied") or [])
    referred = False
    for item in active:
        e = item.entry
        ok, reason, basis = air_lq_eligibility(rule, item)
        if ok and rule.get("requiresPassengerAircraftAuthorization") and \
                e.quantity_limits.passenger_aircraft_rail == "forbidden":
            ok, reason = False, "not authorized aboard passenger-carrying aircraft (column 9A)"
            basis = "§173.27(f)(2)(i)"
        if not ok:
            reasons.append(f"{e.identification_number}: {reason} ({basis})")
            continue
        row = table3_row(rule, item)
        if row is None:
            reasons.append(f"{e.identification_number}: no Table 3 row (not evaluable)")
            continue
        if row.get("evaluable") is False or row.get("referTo"):
            referred = True
            continue
        lims = _row_inner_limits(row, item)
        if lims:
            strict_lim, perm_lim, unit = lims
            family = inner_material_family(item.inner_packaging_type)
            lim = {STRICT: strict_lim, PERMISSIVE: perm_lim}.get(family, perm_lim)
            if item.per_inner_qty is None:
                reasons.append(f"{item.line_id}: per-inner quantity unavailable")
            elif item.per_inner_qty > lim:
                reasons.append(f"{item.line_id}: per-inner {_fmt(item.per_inner_qty)} {unit} "
                               f"exceeds Table 3 limit {_fmt(lim)} {unit}")
            else:
                constraints.append(f"air per-inner ≤ {_fmt(lim)} {unit} "
                                   f"(Table 3, {row['rowId']})")
        outer = _row_outer_limit(row, item)
        if outer and outer.get("basis") == "net":
            agg = rp.aggregates.get(e.identification_number, 0.0)
            if agg > outer["quantity"]:
                reasons.append(f"{e.identification_number}: package net {_fmt(agg)} "
                               f"{outer['unit']} exceeds Table 3 outer max "
                               f"{_fmt(outer['quantity'])} {outer['unit']}")
            else:
                constraints.append(f"air outer ≤ {_fmt(outer['quantity'])} {outer['unit']} "
                                   f"(Table 3, {row['rowId']})")
    cap = rule["packageConstraints"]["grossWeightMax"]
    if rp.gross_weight_kg is not None and rp.gross_weight_kg > cap["quantity"]:
        reasons.append(f"package gross {_fmt(rp.gross_weight_kg)} kg exceeds "
                       f"{_fmt(cap['quantity'])} kg (§173.27(f)(2)(iii))")

    basis = f"{det.value.get('basis')} + 49 CFR §173.27(f)(2) Table 3"
    if reasons:
        det.value.clear()
        det.value.update({"eligible": False, "basis": basis,
                          "reason": "; ".join(reasons)})
    elif referred:
        det.value.clear()
        det.value.update({"eligible": False, "basis": basis,
                          "reason": "air LQ treatment governed by a referred section "
                                    "(see AIR_LQ_SECTION_REFERRED warning); not evaluable"})
    else:
        det.value.clear()
        det.value.update({"eligible": True, "basis": basis,
                          "constraintsSatisfied": constraints,
                          "markingRequired": rule["markingRequired"],
                          "modeRestrictions": [mode]})
    ev.record(rid, "relief", scope, "determination", records=[rid])


# ------------------------------------------- capability warnings (tier 5) ----

def air_capability_warnings(rp: ResolvedPackage, ev: PackageEvaluation,
                            bundle: EditionBundle, mode: str) -> None:
    """§173.27(c)/(d)/(e) — applicability is computed; capability is not
    attestable from the v1 request schema, so applicable requirements surface
    as targeted warnings (loud, structured), never as silent passes."""
    active = _active_items(rp, ev)
    if not active:
        return
    scope = {"package": rp.package_id}

    for rule in (r for r in bundle.air_rules.values()
                 if r.get("kind") == "capability_requirement"):
        applies = rule["appliesTo"]
        hit: list = []
        for item in active:
            e = item.entry
            if "liquid" in applies.get("physicalForms", []) and item.unit_family != "volume":
                continue
            if e.identification_number in applies.get("excludeIdentificationNumbers", []):
                continue
            if applies.get("packingGroup") and e.packing_group != applies["packingGroup"]:
                continue
            roots = applies.get("hazardClassRoots")
            if roots:
                root = _class_root(e)
                if root not in roots and (e.hazard_class or "") not in roots:
                    continue
            if applies.get("combinationPackagingOnly") and item.inner_count is None \
                    and item.per_inner_qty is None:
                continue
            hit.append(item)
        if not hit:
            continue
        ev.finding("warning",
            code="AIR_PACKAGING_REQUIREMENT_NOT_ATTESTABLE",
            regulation=rule["citation"],
            message=(f"{rule['citation']} applies to this package by "
                     f"{mode.replace('_', ' ')}: {rule['requirement']['summary']} "
                     f"Compliance cannot be verified from the request (no attestation "
                     f"field in v1); confirm before tendering."),
            itemsInvolved=[i.line_id for i in hit],
            sourceBasis="curated",
            details={"constraint": "air_capability_not_attestable", "mode": mode,
                     "requirement": rule["requirement"],
                     "sourceRecordId": rule["ruleId"]})
        ev.record(rule["ruleId"], "packaging", scope, "warning",
                  records=[rule["ruleId"]],
                  finding_code="AIR_PACKAGING_REQUIREMENT_NOT_ATTESTABLE")


def required_performance_pg(item: ResolvedItem, bundle: EditionBundle,
                            mode: str) -> Optional[str]:
    """§173.27(a): PG III with primary/subsidiary 4.1/4.2/4.3/5.1/8 must meet
    PG II performance by air. Returns the PG whose performance level the
    packaging must satisfy for this item (None → item has no PG)."""
    e = item.entry
    if e.packing_group is None:
        return None
    if mode not in AIR_MODES or e.packing_group != "III":
        return e.packing_group
    rule = next((r for r in bundle.air_rules.values()
                 if r.get("kind") == "performance_requirement"), None)
    if rule is None:
        return e.packing_group
    watch = set(rule["appliesTo"]["hazardClassesPrimaryOrSubsidiary"])
    classes = {e.hazard_class or ""} | _subsidiaries(e)
    classes |= {_class_root(e)}
    if classes & watch:
        return rule["effect"]["requiredPerformanceLevel"]
    return e.packing_group
