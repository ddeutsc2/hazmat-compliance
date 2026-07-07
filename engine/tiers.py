"""Rule tiers 1–5 (rule model §2) evaluated over one resolved package.

Collect-all with dependency suppression (§3): blocking findings never halt
evaluation, but a blocking root cause suppresses dependent rules for the same
scope, recorded in the trace — the response shows the root cause, not echoes.

Every finding carries a structured ``details`` block mirroring its message
(contract §3.3 invariant: anything the message says, details says as data).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from compiler.schema import HmtEntry, ModeQuantityLimit
from engine.bundle import EditionBundle
from engine.phase0 import ResolvedItem, ResolvedPackage

AIR_MODES = {"passenger_and_cargo_aircraft", "cargo_aircraft_only"}


@dataclass
class Determination:
    determination_type: str
    scope: dict
    value: dict
    produced_by: str
    consumed_by: list[str] = field(default_factory=list)


@dataclass
class PackageEvaluation:
    violations: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    infos: list[dict] = field(default_factory=list)
    determinations: dict[str, Determination] = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    # line_id → ruleId that suppressed it (tier-1 blocking root causes)
    suppressed_items: dict[str, str] = field(default_factory=dict)

    def finding(self, severity: str, **kw) -> dict:
        f = {"severity": severity, "ruleSource": "regulatory", **kw}
        bucket = {"blocking": self.violations, "warning": self.warnings, "info": self.infos}[severity]
        bucket.append(f)
        return f

    def record(self, rule_id: str, tier: str, scope: dict, outcome: str,
               records: list[str] | None = None, determinations: list[str] | None = None,
               finding_code: str | None = None, suppressed_by: str | None = None):
        step: dict[str, Any] = {"ruleId": rule_id, "tier": tier, "scope": scope, "outcome": outcome}
        if records:
            step["recordsConsumed"] = records
        if determinations:
            step["determinationsConsumed"] = determinations
        if finding_code:
            step["findingCode"] = finding_code
        if suppressed_by:
            step["suppressedBy"] = suppressed_by
        self.trace.append(step)


def _qty(v: float, unit: str) -> dict:
    return {"quantity": round(v, 6), "unit": unit}


def _fmt(v: float) -> str:
    return f"{v:g}"


# ---------------------------------------------------------------- tier 1 -----

def tier1_material(rp: ResolvedPackage, ev: PackageEvaluation, bundle: EditionBundle,
                   mode: str, regime: str) -> None:
    for item in rp.items:
        e = item.entry
        scope = {"package": rp.package_id, "item": item.line_id}

        if e.forbidden:
            ev.finding("blocking",
                code="FORBIDDEN_MATERIAL",
                regulation="49 CFR §172.101 column (3)",
                message=(f"'{e.proper_shipping_name}' is designated Forbidden in the "
                         f"§172.101 table and may not be offered for transportation."),
                itemsInvolved=[item.line_id],
                remediation="This material may not be shipped in any quantity or packaging.",
                details={"constraint": "forbidden_material",
                         "appliesTo": {"hazmatId": e.identification_number or None,
                                       "properShippingName": e.proper_shipping_name},
                         "sourceRecordId": e.entry_id})
            ev.suppressed_items[item.line_id] = "rule_not_forbidden"
            ev.record("rule_not_forbidden", "material", scope, "violation",
                      records=[e.entry_id], finding_code="FORBIDDEN_MATERIAL")
            continue
        ev.record("rule_not_forbidden", "material", scope, "pass", records=[e.entry_id])

        # 9A/9B Forbidden for the evaluated air mode
        if mode in AIR_MODES:
            limit = (e.quantity_limits.passenger_aircraft_rail
                     if mode == "passenger_and_cargo_aircraft"
                     else e.quantity_limits.cargo_aircraft_only)
            col = "9A" if mode == "passenger_and_cargo_aircraft" else "9B"
            if limit == "forbidden":
                ev.finding("blocking",
                    code="FORBIDDEN_FOR_MODE",
                    regulation=f"49 CFR §172.101 column ({col})",
                    message=(f"'{e.proper_shipping_name}' ({e.identification_number}) is Forbidden "
                             f"for transport by {mode.replace('_', ' ')}."),
                    itemsInvolved=[item.line_id],
                    remediation="Ship by ground, or select a mode this material is authorized for.",
                    details={"constraint": "forbidden_for_mode", "mode": mode,
                             "appliesTo": {"hazmatId": e.identification_number,
                                           "packingGroup": e.packing_group},
                             "sourceRecordId": e.entry_id})
                ev.suppressed_items.setdefault(item.line_id, "rule_mode_forbidden")
                ev.record("rule_mode_forbidden", "material", scope, "violation",
                          records=[e.entry_id], finding_code="FORBIDDEN_FOR_MODE")

        # symbol scope vs mode/regime (col 1)
        scopes = set(e.symbol_scope)
        if "A" in scopes and mode == "ground":
            ev.finding("info",
                code="NOT_REGULATED_FOR_MODE",
                regulation="49 CFR §172.101(b)(4) (symbol A)",
                message=(f"'{e.proper_shipping_name}' carries symbol A (regulated for aircraft "
                         f"only); it is not subject to HMR requirements for ground transport "
                         f"unless it is a hazardous substance, hazardous waste, or marine pollutant."),
                itemsInvolved=[item.line_id],
                details={"constraint": "symbol_scope", "symbol": "A", "mode": mode,
                         "sourceRecordId": e.entry_id})
            ev.suppressed_items.setdefault(item.line_id, "rule_symbol_scope")
            ev.record("rule_symbol_scope", "material", scope, "info",
                      records=[e.entry_id], finding_code="NOT_REGULATED_FOR_MODE")
        elif "W" in scopes and mode == "ground" and "A" not in scopes:
            ev.finding("info",
                code="NOT_REGULATED_FOR_MODE",
                regulation="49 CFR §172.101(b)(5) (symbol W)",
                message=(f"'{e.proper_shipping_name}' carries symbol W (regulated for vessel "
                         f"only); not subject to HMR for ground transport unless a hazardous "
                         f"substance, hazardous waste, or marine pollutant."),
                itemsInvolved=[item.line_id],
                details={"constraint": "symbol_scope", "symbol": "W", "mode": mode,
                         "sourceRecordId": e.entry_id})
            ev.suppressed_items.setdefault(item.line_id, "rule_symbol_scope")
            ev.record("rule_symbol_scope", "material", scope, "info",
                      records=[e.entry_id], finding_code="NOT_REGULATED_FOR_MODE")
        elif "I" in scopes and "D" not in scopes and regime == "US_DOMESTIC_49CFR":
            ev.finding("warning",
                code="SYMBOL_SCOPE_MISMATCH",
                regulation="49 CFR §172.101(b)(3) (symbol I)",
                message=(f"'{e.proper_shipping_name}' ({e.entry_id}) is the international (I) "
                         f"entry; a domestic (D or unmarked) sibling entry may be the correct "
                         f"identity for a US-domestic lane."),
                itemsInvolved=[item.line_id],
                details={"constraint": "symbol_scope", "symbol": "I",
                         "regime": regime, "sourceRecordId": e.entry_id})
            ev.record("rule_symbol_scope", "material", scope, "warning",
                      records=[e.entry_id], finding_code="SYMBOL_SCOPE_MISMATCH")

        # G symbol → technical name required (§172.203(k); matcher §7 delta)
        if e.requires_technical_name and not item.technical_name:
            ev.finding("warning",
                code="TECHNICAL_NAME_MISSING",
                regulation="49 CFR §172.203(k)",
                message=(f"'{e.proper_shipping_name}' is a G-symbol (n.o.s.) entry; the technical "
                         f"name of the hazardous material must supplement the proper shipping name."),
                itemsInvolved=[item.line_id],
                remediation="Supply hazmatInfo.technicalName.",
                details={"constraint": "technical_name_required",
                         "appliesTo": {"hazmatId": e.identification_number},
                         "sourceRecordId": e.entry_id})
            ev.record("rule_technical_name", "material", scope, "warning",
                      records=[e.entry_id], finding_code="TECHNICAL_NAME_MISSING")


# ---------------------------------------------------------------- helpers ----

def _lq_rule_for(bundle: EditionBundle, e: HmtEntry) -> Optional[dict]:
    ref = e.packaging_authorizations.exceptions
    if ref == "none":
        return None
    for tok in (t.strip() for t in ref.split(",")):
        for rule in bundle.packaging_by_section.get(tok, []):
            if rule.get("reliefType") == "limited_quantity":
                return rule
    return None


def _lq_threshold(rule: dict, item: ResolvedItem) -> Optional[dict]:
    for t in rule.get("thresholds", []):
        if t.get("packingGroup") and t["packingGroup"] == item.entry.packing_group:
            return t
    return None


def _threshold_limit(t: dict, item: ResolvedItem) -> Optional[dict]:
    """Pick the mass or volume limit matching the item's unit family."""
    if item.unit_family == "mass" and t.get("perInnerPackagingMaxSolid"):
        return t["perInnerPackagingMaxSolid"]
    lim = t.get("perInnerPackagingMax")
    if lim and (lim["unit"] == item.unit or
                (lim["unit"] == "l") == (item.unit_family == "volume")):
        return lim
    # alt limit (e.g. 4.1 records carry both kg and L)
    alt = t.get("perInnerPackagingMaxAlt")
    if alt and (alt["unit"] == "l") == (item.unit_family == "volume"):
        return alt
    return lim


def _active_items(rp: ResolvedPackage, ev: PackageEvaluation) -> list[ResolvedItem]:
    return [i for i in rp.items if i.line_id not in ev.suppressed_items]


# ---------------------------------------------------------------- tier 2 -----

def tier2_quantity(rp: ResolvedPackage, ev: PackageEvaluation, bundle: EditionBundle,
                   mode: str) -> None:
    attested = bool(rp.package.attestations and rp.package.attestations.un_spec_packaging)

    for item in rp.items:
        scope = {"package": rp.package_id, "item": item.line_id}
        if item.line_id in ev.suppressed_items:
            ev.record("rule_lq_inner_limit", "quantity", scope, "suppressed",
                      suppressed_by=ev.suppressed_items[item.line_id])
            continue
        e = item.entry

        # air-mode numeric 9A/9B limits (per-package aggregate per material)
        if mode in AIR_MODES:
            limit = (e.quantity_limits.passenger_aircraft_rail
                     if mode == "passenger_and_cargo_aircraft"
                     else e.quantity_limits.cargo_aircraft_only)
            col = "9A" if mode == "passenger_and_cargo_aircraft" else "9B"
            if isinstance(limit, ModeQuantityLimit):
                agg = rp.aggregates.get(e.identification_number, 0.0)
                if agg > limit.quantity:
                    ev.finding("blocking",
                        code="MODE_QUANTITY_LIMIT_EXCEEDED",
                        regulation=f"49 CFR §172.101 column ({col}); §173.27",
                        message=(f"Package aggregate {_fmt(agg)} {limit.unit} of "
                                 f"{e.identification_number} exceeds the {_fmt(limit.quantity)} "
                                 f"{limit.unit} per-package limit for "
                                 f"{mode.replace('_', ' ')}."),
                        itemsInvolved=[item.line_id],
                        remediation="Reduce per-package quantity or ship by ground.",
                        details={"constraint": "mode_package_quantity_max", "mode": mode,
                                 "limit": limit.model_dump(by_alias=True),
                                 "observed": {**_qty(agg, limit.unit), "derivation": "declared"},
                                 "excess": _qty(agg - limit.quantity, limit.unit),
                                 "appliesTo": {"hazmatId": e.identification_number,
                                               "packingGroup": e.packing_group,
                                               "scope": "per_package_aggregate"},
                                 "sourceRecordId": e.entry_id})
                    ev.record("rule_mode_quantity_limit", "quantity", scope, "violation",
                              records=[e.entry_id], finding_code="MODE_QUANTITY_LIMIT_EXCEEDED")

        # LQ per-inner threshold — blocking only when the package depends on the
        # relief (no UN-spec attestation): D-0016
        rule = _lq_rule_for(bundle, e)
        if rule and rule["encodingStatus"] == "encoded" and not attested:
            t = _lq_threshold(rule, item)
            lim = _threshold_limit(t, item) if t else None
            if t and lim and item.per_inner_qty is not None and item.per_inner_qty > lim["quantity"]:
                derivation = "derived_even_split" if item.per_inner_derived else "declared"
                ev.finding("blocking",
                    code="LQ_INNER_QUANTITY_EXCEEDED",
                    regulation=rule["citation"],
                    message=(f"Per-inner-packaging quantity {_fmt(item.per_inner_qty)} "
                             f"{lim['unit']} exceeds the {_fmt(lim['quantity'])} {lim['unit']} "
                             f"limited quantity limit for a PG {e.packing_group} "
                             f"{'liquid' if item.unit_family == 'volume' else 'solid'} "
                             f"(Class {e.hazard_class})."),
                    itemsInvolved=[item.line_id],
                    remediation=("Reduce inner-packaging size, or attest UN-spec packaging "
                                 "to ship fully regulated."
                                 if derivation == "declared" else
                                 "Declare perInnerPackagingQuantity if inners are unequal, "
                                 "reduce inner size, or attest UN-spec packaging."),
                    details={"constraint": "per_inner_packaging_max",
                             "limit": lim,
                             "observed": {**_qty(item.per_inner_qty, lim["unit"]),
                                          "derivation": derivation},
                             "excess": _qty(item.per_inner_qty - lim["quantity"], lim["unit"]),
                             "appliesTo": {"hazmatId": e.identification_number,
                                           "packingGroup": e.packing_group,
                                           "scope": "per_inner_packaging"},
                             "sourceRecordId": rule["ruleId"]})
                ev.record("rule_lq_inner_limit", "quantity", scope, "violation",
                          records=[rule["ruleId"], e.entry_id],
                          finding_code="LQ_INNER_QUANTITY_EXCEEDED")
            else:
                ev.record("rule_lq_inner_limit", "quantity", scope, "pass",
                          records=[rule["ruleId"], e.entry_id])

    # LQ gross-weight cap, relief-dependent (D-0016)
    active = _active_items(rp, ev)
    if active and not attested and rp.gross_weight_kg is not None:
        rules = [r for r in (_lq_rule_for(bundle, i.entry) for i in active) if r]
        caps = [r["packageConstraints"]["grossWeightMax"] for r in rules
                if r.get("packageConstraints", {}).get("grossWeightMax")]
        if caps:
            cap = min(caps, key=lambda c: c["quantity"])
            if rp.gross_weight_kg > cap["quantity"]:
                ev.finding("blocking",
                    code="LQ_GROSS_WEIGHT_EXCEEDED",
                    regulation=rules[0]["citation"],
                    message=(f"Package gross weight {_fmt(rp.gross_weight_kg)} kg exceeds the "
                             f"{_fmt(cap['quantity'])} kg limited-quantity gross weight cap."),
                    itemsInvolved=[i.line_id for i in active],
                    remediation="Split the package or attest UN-spec packaging.",
                    details={"constraint": "package_gross_weight_max",
                             "limit": cap,
                             "observed": {**_qty(rp.gross_weight_kg, "kg"), "derivation": "declared"},
                             "excess": _qty(rp.gross_weight_kg - cap["quantity"], "kg"),
                             "appliesTo": {"scope": "package_gross"},
                             "sourceRecordId": rules[0]["ruleId"]})
                ev.record("rule_lq_gross_weight", "quantity", {"package": rp.package_id},
                          "violation", records=[r["ruleId"] for r in rules],
                          finding_code="LQ_GROSS_WEIGHT_EXCEEDED")

    # gross-weight plausibility (contract §3.2 sanity check; mass items only)
    if rp.gross_weight_kg is not None:
        mass_net = sum(i.line_aggregate for i in rp.items if i.unit_family == "mass")
        if mass_net and all(i.unit_family == "mass" for i in rp.items):
            floor = mass_net + (rp.packaging_weight_kg or 0.0)
            if floor > rp.gross_weight_kg * 1.02:  # small tolerance
                ev.finding("warning",
                    code="IMPLAUSIBLE_GROSS_WEIGHT",
                    regulation="49 CFR §171.2(e)",
                    message=(f"Declared net contents ({_fmt(mass_net)} kg) plus packaging "
                             f"({_fmt(rp.packaging_weight_kg or 0.0)} kg) exceed the declared "
                             f"package gross weight ({_fmt(rp.gross_weight_kg)} kg)."),
                    itemsInvolved=[i.line_id for i in rp.items],
                    details={"constraint": "gross_weight_plausibility",
                             "observed": {**_qty(rp.gross_weight_kg, "kg"), "derivation": "declared"},
                             "limit": _qty(floor, "kg"),
                             "appliesTo": {"scope": "package_gross"}},
                )
                ev.record("rule_gross_weight_sanity", "quantity", {"package": rp.package_id},
                          "warning", finding_code="IMPLAUSIBLE_GROSS_WEIGHT")


# ---------------------------------------------------------------- tier 3 -----

def tier3_relief(rp: ResolvedPackage, ev: PackageEvaluation, bundle: EditionBundle,
                 mode: str) -> None:
    active = _active_items(rp, ev)
    scope = {"package": rp.package_id}

    # --- limitedQuantity (package-level: every active item + package caps) ----
    lq_value: dict
    constraints: list[str] = []
    records: list[str] = []
    reasons: list[str] = []
    evaluable = True
    if not active:
        lq_value = {"eligible": False, "basis": None,
                    "reason": "No evaluable hazmat items in package."}
    else:
        for item in active:
            e = item.entry
            rule = _lq_rule_for(bundle, e)
            if rule is None:
                reasons.append(f"{e.identification_number}: no limited-quantity exception "
                               f"section in HMT column 8A ({e.packaging_authorizations.exceptions})")
                continue
            records.append(rule["ruleId"])
            if rule["encodingStatus"] != "encoded":
                evaluable = False
                reasons.append(f"{e.identification_number}: {rule['citation']} thresholds not "
                               f"evaluable in v1 ({rule.get('encodedScope', 'partial encoding')})")
                continue
            t = _lq_threshold(rule, item)
            if t is None:
                reasons.append(f"{e.identification_number}: PG {e.packing_group or 'none'} has no "
                               f"LQ threshold under {rule['citation']}")
                continue
            lim = _threshold_limit(t, item)
            if item.per_inner_qty is None:
                reasons.append(f"{item.line_id}: per-inner quantity unavailable")
            elif item.per_inner_qty > lim["quantity"]:
                reasons.append(f"{item.line_id}: per-inner {_fmt(item.per_inner_qty)} "
                               f"{lim['unit']} exceeds {_fmt(lim['quantity'])} {lim['unit']} "
                               f"({rule['citation']})")
            else:
                constraints.append(f"per-inner ≤ {_fmt(lim['quantity'])} {lim['unit']} for "
                                   f"PG {e.packing_group} Class {e.hazard_class}")
        # gross cap
        if not reasons and records:
            cap_rule = next(r for r in (bundle.packaging_rules[r] for r in records))
            cap = cap_rule["packageConstraints"]["grossWeightMax"]
            if rp.gross_weight_kg is not None and rp.gross_weight_kg > cap["quantity"]:
                reasons.append(f"package gross {_fmt(rp.gross_weight_kg)} kg exceeds "
                               f"{_fmt(cap['quantity'])} kg cap")
            else:
                constraints.append(f"package gross ≤ {_fmt(cap['quantity'])} kg")

        if reasons:
            lq_value = {"eligible": False,
                        "basis": bundle.packaging_rules[records[0]]["citation"] if records else None,
                        "reason": "; ".join(reasons)}
        elif not records:
            lq_value = {"eligible": False, "basis": None,
                        "reason": "; ".join(reasons) or "No LQ section applies."}
        else:
            rule = bundle.packaging_rules[records[0]]
            mode_restr = [m for m, v in rule["modeApplicability"].items() if v == "eligible"]
            lq_value = {"eligible": True, "basis": rule["citation"],
                        "constraintsSatisfied": constraints,
                        "markingRequired": rule["markingRequired"],
                        "modeRestrictions": ["ground_only"] if mode_restr == ["ground"] else mode_restr}
    if not evaluable:
        ev.finding("warning",
            code="RELIEF_ELIGIBILITY_NOT_EVALUABLE",
            regulation=lq_value.get("basis") or "49 CFR §173.150–.156",
            message="Limited-quantity eligibility could not be fully evaluated: "
                    + "; ".join(reasons),
            itemsInvolved=[i.line_id for i in active],
            details={"constraint": "relief_not_evaluable", "reasons": reasons,
                     "sourceRecordId": records[0] if records else None})
    ev.determinations["limitedQuantity"] = Determination(
        "limitedQuantity", scope, lq_value, "rule_lq_relief_determination")
    ev.record("rule_lq_relief_determination", "relief", scope,
              "determination", records=records or None)

    # --- exceptedQuantity (§173.4 small quantities) ----------------------------
    eq_rule = bundle.packaging_rules.get("psr_173_4_smallq")
    eq_value: dict = {"eligible": False, "basis": "49 CFR §173.4"}
    if eq_rule and active:
        eq_reasons: list[str] = []
        eq_constraints: list[str] = []
        allowed = set(eq_rule["appliesTo"]["hazardClasses"])
        for item in active:
            e = item.entry
            if "lithium" in e.proper_shipping_name.lower():
                eq_reasons.append(f"{e.identification_number}: lithium cells/batteries are not "
                                  f"eligible (§173.4(d))")
                continue
            if (e.hazard_class or "") not in allowed:
                eq_reasons.append(f"{e.identification_number}: Class {e.hazard_class} not within "
                                  f"§173.4(a) authorized classes")
                continue
            pg_restr = eq_rule["appliesTo"].get("packingGroupRestrictions", {}).get(e.hazard_class)
            if pg_restr and e.packing_group not in pg_restr:
                eq_reasons.append(f"{e.identification_number}: PG {e.packing_group} not authorized "
                                  f"for Class {e.hazard_class} under §173.4(a)")
                continue
            lim = next(t["perInnerPackagingMax"] for t in eq_rule["thresholds"]
                       if t["form"] == ("liquid" if item.unit_family == "volume" else "solid")
                       and "appliesToSubset" not in t)
            if item.per_inner_qty is None:
                eq_reasons.append(f"{item.line_id}: per-inner quantity unavailable")
            elif item.per_inner_qty > lim["quantity"]:
                eq_reasons.append(f"Per-inner quantity {_fmt(item.per_inner_qty)} "
                                  f"{lim['unit'].upper() if False else lim['unit']} exceeds "
                                  f"{_fmt(lim['quantity'] * 1000)} m{lim['unit']} EQ inner limit "
                                  f"for PG {e.packing_group}")
            else:
                eq_constraints.append(f"per-inner ≤ {_fmt(lim['quantity'])} {lim['unit']}")
        cap = eq_rule["packageConstraints"]["grossWeightMax"]
        if rp.gross_weight_kg is not None and rp.gross_weight_kg > cap["quantity"]:
            eq_reasons.append(f"package gross {_fmt(rp.gross_weight_kg)} kg exceeds "
                              f"{_fmt(cap['quantity'])} kg cap (§173.4(a)(8))")
        if mode != "ground":
            eq_reasons.append("§173.4 applies to domestic highway/rail only")
        if eq_reasons:
            eq_value["reason"] = "; ".join(eq_reasons)
        else:
            eq_value = {"eligible": True, "basis": "49 CFR §173.4",
                        "constraintsSatisfied": eq_constraints + [f"package gross ≤ {_fmt(cap['quantity'])} kg"]}
    elif not active:
        eq_value["reason"] = "No evaluable hazmat items in package."
    ev.determinations["exceptedQuantity"] = Determination(
        "exceptedQuantity", scope, eq_value, "rule_eq_relief_determination")
    ev.record("rule_eq_relief_determination", "relief", scope, "determination",
              records=["psr_173_4_smallq"] if eq_rule else None)

    # --- smallLithiumBattery ---------------------------------------------------
    lith_rule = bundle.packaging_rules.get("psr_173_185_c_small_lithium")
    lith_ids = set((lith_rule or {}).get("appliesTo", {}).get("identificationNumbers", []))
    lith_items = [i for i in active if i.entry.identification_number in lith_ids]
    if lith_items and lith_rule:
        sb_value = {"applicable": True, "basis": lith_rule["citation"],
                    "reason": ("Eligibility not evaluable in v1: Watt-hour rating / lithium "
                               "content are not carried in the request schema. Governing limits: "
                               "20 Wh/cell, 100 Wh/battery (ion); 1 g/cell, 2 g/battery (metal); "
                               "ground-only enhanced limits per §173.185(c)(1)(iv).")}
        ev.finding("warning",
            code="RELIEF_ELIGIBILITY_NOT_EVALUABLE",
            regulation=lith_rule["citation"],
            message=("Small lithium battery exception applies to this material but eligibility "
                     "cannot be computed: Watt-hour rating / lithium content are not in the "
                     "request schema (v1)."),
            itemsInvolved=[i.line_id for i in lith_items],
            details={"constraint": "relief_not_evaluable",
                     "appliesTo": {"hazmatId": lith_items[0].entry.identification_number},
                     "sourceRecordId": lith_rule["ruleId"]})
    else:
        sb_value = {"applicable": False}
    ev.determinations["smallLithiumBattery"] = Determination(
        "smallLithiumBattery", scope, sb_value, "rule_small_lithium_determination")
    ev.record("rule_small_lithium_determination", "relief", scope, "determination",
              records=[lith_rule["ruleId"]] if lith_items and lith_rule else None)


# ---------------------------------------------------------------- tier 4 -----

# matrix axis mapping: division + context → (axisKey, qualifier applies?)
def _axis_keys(item: ResolvedItem) -> list[tuple[str, Optional[str]]]:
    """Divisions this item occupies on the §177.848(d) axes (primary +
    subsidiary via labelCodes, meta (e)(6)), with qualifier semantics."""
    e = item.entry
    divisions = []
    seen = set()
    for div in [e.hazard_class or ""] + [c for c in e.label_codes if c != "None"]:
        div = div.strip()
        if not div or div in seen:
            continue
        seen.add(div)
        divisions.append(div)
    keys: list[tuple[str, Optional[str]]] = []
    for div in divisions:
        # Class 1 entries carry compatibility-group suffixes ("1.3G", "1.4S");
        # the matrix axes are the bare divisions.
        if div and div[0] == "1" and div[-1].isalpha():
            div = div[:-1]
        if div in ("1.1", "1.2"):
            keys.append(("1.1-1.2", None))
        elif div == "2.3":
            # inhalation zone not in request schema → most restrictive (zone A),
            # fail-closed direction; noted via SEGREGATION_ZONE_ASSUMED info (D-0017)
            keys.append(("2.3", "gas_zone_a"))
        elif div == "6.1":
            # matrix row exists only for liquids PG I zone A
            if item.unit_family == "volume" and e.packing_group == "I":
                keys.append(("6.1", "liquids_pg_i_zone_a"))
        elif div == "8":
            if item.unit_family == "volume":
                keys.append(("8", "liquids_only"))
        else:
            keys.append((div, None))
    return keys


def tier4_segregation(rp: ResolvedPackage, ev: PackageEvaluation, bundle: EditionBundle) -> None:
    active = _active_items(rp, ev)
    lq = ev.determinations.get("limitedQuantity")
    lq_exempt = bool(lq and lq.value.get("eligible"))
    if lq_exempt and lq:
        lq.consumed_by.append("rule_segregation_matrix")

    zone_assumed_emitted = False
    pairs_checked = set()
    for i, a in enumerate(active):
        for b in active[i + 1:]:
            pair_scope = {"package": rp.package_id, "pair": [a.line_id, b.line_id]}
            hits: list[tuple[dict, ResolvedItem, ResolvedItem]] = []
            for ka, qa in _axis_keys(a):
                for kb, qb in _axis_keys(b):
                    for rec in bundle.segregation.lookup(ka, kb):
                        if rec["classAQualifier"] not in (None, qa):
                            continue
                        if rec["classBQualifier"] not in (None, qb):
                            continue
                        hits.append((rec, a, b))
                    if (ka == "2.3" or kb == "2.3") and not zone_assumed_emitted:
                        zone_assumed_emitted = True
                        ev.finding("info",
                            code="SEGREGATION_ZONE_ASSUMED",
                            regulation="49 CFR §177.848(d)",
                            message=("Division 2.3 inhalation hazard zone is not carried in the "
                                     "request; the most restrictive row (Zone A) was applied."),
                            itemsInvolved=[a.line_id, b.line_id],
                            details={"constraint": "zone_assumption", "assumed": "gas_zone_a"})
            if not hits:
                ev.record("rule_segregation_matrix", "segregation", pair_scope, "pass",
                          records=["segregation_matrix_meta"])
                continue
            # most severe cell wins for the pair: X > O > *
            order = {"X": 0, "O": 1, "*": 2}
            rec, a_, b_ = sorted(hits, key=lambda h: order.get(h[0]["value"], 9))[0]
            key = (tuple(sorted([a.line_id, b.line_id])), rec["matrixId"])
            if key in pairs_checked:
                continue
            pairs_checked.add(key)

            ea, eb = a_.entry, b_.entry
            pair_desc = (f"Class {ea.hazard_class} ({ea.identification_number}"
                         f"{', PG ' + ea.packing_group if ea.packing_group else ''}) and "
                         f"Class {eb.hazard_class} ({eb.identification_number}"
                         f"{', PG ' + eb.packing_group if eb.packing_group else ''})")
            details = {"constraint": "segregation_matrix",
                       "matrixCell": rec["value"],
                       "meaning": rec["meaning"],
                       "classA": rec["classA"], "classAQualifier": rec["classAQualifier"],
                       "classB": rec["classB"], "classBQualifier": rec["classBQualifier"],
                       "itemsInvolved": [a.line_id, b.line_id],
                       "sourceRecordId": rec["matrixId"]}

            if rec["value"] == "*":
                ev.finding("warning",
                    code="SEGREGATION_CLASS1_NOT_EVALUATED",
                    regulation="49 CFR §177.848(f)",
                    message=(f"Segregation between Class 1 materials is governed by the "
                             f"compatibility-group table in §177.848(f), which is not encoded "
                             f"in v1. Manual review required for {pair_desc}."),
                    itemsInvolved=[a.line_id, b.line_id],
                    details=details)
                ev.record("rule_segregation_matrix", "segregation", pair_scope, "warning",
                          records=[rec["matrixId"], "segregation_matrix_meta"],
                          finding_code="SEGREGATION_CLASS1_NOT_EVALUATED")
                continue

            if lq_exempt:
                ev.finding("info",
                    code="SEGREGATION_DOWNGRADED_LQ_EXEMPT",
                    regulation="49 CFR §177.848(a)",
                    message=(f"The §177.848(d) segregation table would prohibit co-packing "
                             f"{pair_desc} (cell '{rec['value']}'), but all items in this package "
                             f"qualify for limited-quantity relief, which excepts them from "
                             f"labeling — the segregation table's §177.848(a)(1) applicability "
                             f"condition is not met."),
                    itemsInvolved=[a.line_id, b.line_id],
                    details={**details, "downgradedFrom": "blocking",
                             "determinationConsumed": "limitedQuantity"})
                ev.record("rule_segregation_matrix", "segregation", pair_scope,
                          "downgraded_info", records=[rec["matrixId"], "segregation_matrix_meta"],
                          determinations=["limitedQuantity@" + rp.package_id],
                          finding_code="SEGREGATION_DOWNGRADED_LQ_EXEMPT")
                continue

            if rec["value"] == "X":
                ev.finding("blocking",
                    code="SEGREGATION_PROHIBITED",
                    regulation="49 CFR §177.848(d)",
                    message=(f"{pair_desc} may not be packed in the same package — "
                             f"segregation table prohibits co-loading (cell 'X')."),
                    itemsInvolved=[a.line_id, b.line_id],
                    remediation="Ship these items in separate packages.",
                    details=details)
                ev.record("rule_segregation_matrix", "segregation", pair_scope, "violation",
                          records=[rec["matrixId"], "segregation_matrix_meta"],
                          determinations=(["limitedQuantity@" + rp.package_id] if lq else None),
                          finding_code="SEGREGATION_PROHIBITED")
            else:  # "O"
                ev.finding("blocking",
                    code="SEGREGATION_SEPARATION_REQUIRED",
                    regulation="49 CFR §177.848(d), (e)(3)",
                    message=(f"{pair_desc} may not be transported together unless physically "
                             f"separated (cell 'O'); within a single outer packaging the "
                             f"§177.848(e)(3) separation requirement cannot be met, so this is "
                             f"blocking at package level."),
                    itemsInvolved=[a.line_id, b.line_id],
                    remediation="Ship these items in separate packages.",
                    details=details)
                ev.record("rule_segregation_matrix", "segregation", pair_scope, "violation",
                          records=[rec["matrixId"], "segregation_matrix_meta"],
                          finding_code="SEGREGATION_SEPARATION_REQUIRED")

    # §173.24(e) chemical incompatibility — never downgraded by LQ
    for i, a in enumerate(active):
        for b in active[i + 1:]:
            pair_scope = {"package": rp.package_id, "pair": [a.line_id, b.line_id]}
            for rec in bundle.chemical_incompatibility:
                ta, tb = rec["groupA"]["value"], rec["groupB"]["value"]
                tags_a, tags_b = set(a.entry.material_tags), set(b.entry.material_tags)
                if (ta in tags_a and tb in tags_b) or (ta in tags_b and tb in tags_a):
                    ev.finding("blocking",
                        code="CHEMICAL_INCOMPATIBILITY",
                        regulation=rec["citation"],
                        message=(f"'{a.entry.proper_shipping_name}' ({a.entry.identification_number}) "
                                 f"and '{b.entry.proper_shipping_name}' "
                                 f"({b.entry.identification_number}) may not share an outer "
                                 f"packaging: mixing {ta} and {tb} materials "
                                 f"{rec['hazard'].replace('_', ' ')}."),
                        itemsInvolved=[a.line_id, b.line_id],
                        remediation="Ship these items in separate packages.",
                        sourceBasis="curated",
                        details={"constraint": "chemical_incompatibility",
                                 "groupA": ta, "groupB": tb, "hazard": rec["hazard"],
                                 "itemsInvolved": [a.line_id, b.line_id],
                                 "sourceRecordId": rec["incompatibilityId"]})
                    ev.record("rule_chemical_incompatibility", "segregation", pair_scope,
                              "violation", records=[rec["incompatibilityId"]],
                              finding_code="CHEMICAL_INCOMPATIBILITY")


# ---------------------------------------------------------------- tier 5 -----

_PERF_LEVEL_OK = {"X": {"I", "II", "III"}, "Y": {"II", "III"}, "Z": {"III"}}


def tier5_packaging(rp: ResolvedPackage, ev: PackageEvaluation, bundle: EditionBundle,
                    mode: str = "ground") -> None:
    from engine.air import required_performance_pg  # lazy: air imports this module

    active = _active_items(rp, ev)
    if not active:
        return
    att = rp.package.attestations
    attested = bool(att and att.un_spec_packaging)
    lq = ev.determinations.get("limitedQuantity")
    eq = ev.determinations.get("exceptedQuantity")
    relief_active = bool((lq and lq.value.get("eligible")) or (eq and eq.value.get("eligible")))
    scope = {"package": rp.package_id}

    if relief_active and lq and lq.value.get("eligible"):
        lq.consumed_by.append("rule_attestation_check")

    if not relief_active and not attested:
        # fully-regulated shipment requires UN-spec packaging (col 8B sections);
        # suppressed when a quantity-threshold root cause already explains it
        lq_threshold_failed = any(
            t.get("findingCode") in ("LQ_INNER_QUANTITY_EXCEEDED", "LQ_GROSS_WEIGHT_EXCEEDED",
                                     "AIR_LQ_NOT_AUTHORIZED", "AIR_LQ_INNER_QUANTITY_EXCEEDED",
                                     "AIR_LQ_OUTER_QUANTITY_EXCEEDED",
                                     "AIR_LQ_GROSS_WEIGHT_EXCEEDED")
            for t in ev.trace)
        if lq_threshold_failed:
            ev.record("rule_attestation_check", "packaging", scope, "suppressed",
                      suppressed_by="rule_lq_inner_limit")
        else:
            sections = sorted({i.entry.packaging_authorizations.non_bulk for i in active
                               if i.entry.packaging_authorizations.non_bulk != "none"})
            ev.finding("blocking",
                code="UN_SPEC_PACKAGING_NOT_ATTESTED",
                regulation=f"49 CFR §{sections[0]}" if sections else "49 CFR Part 173 subpart B",
                message=("No relief (LQ/EQ) applies to this package, so UN performance-tested "
                         "packaging per the HMT column 8B authorization is required — but "
                         "attestations.unSpecPackaging is not set."),
                itemsInvolved=[i.line_id for i in active],
                remediation="Package per the authorized non-bulk section and attest unSpecPackaging, "
                            "or repackage to qualify for limited/excepted quantity relief.",
                details={"constraint": "un_spec_packaging_required",
                         "requiredBy": sections,
                         "attested": False,
                         "sourceRecordId": sections[0] if sections else None})
            ev.record("rule_attestation_check", "packaging", scope, "violation",
                      determinations=[f"limitedQuantity@{rp.package_id}",
                                      f"exceptedQuantity@{rp.package_id}"],
                      finding_code="UN_SPEC_PACKAGING_NOT_ATTESTED")
    else:
        ev.record("rule_attestation_check", "packaging", scope, "pass",
                  determinations=[f"limitedQuantity@{rp.package_id}"])

    # syntactic UN certification-code check (attestation input, never verified
    # against a registry — contract decision #10)
    if att and att.packaging_certification_code:
        code = att.packaging_certification_code
        parts = code.split("/")
        perf = ""
        if len(parts) >= 2 and parts[1]:
            perf = parts[1][0].upper()
        if len(parts) < 4 or perf not in _PERF_LEVEL_OK:
            ev.finding("warning",
                code="PACKAGING_CERT_CODE_INVALID",
                regulation="49 CFR §178.503",
                message=(f"packagingCertificationCode '{code}' does not parse as a UN "
                         f"certification marking (expected e.g. '4G/Y25/S/26/USA/+AB123')."),
                itemsInvolved=[i.line_id for i in active],
                details={"constraint": "un_marking_syntax", "received": code})
            ev.record("rule_cert_code_syntax", "packaging", scope, "warning",
                      finding_code="PACKAGING_CERT_CODE_INVALID")
        else:
            # required performance PG per item; §173.27(a) bumps PG III with
            # primary/subsidiary 4.1/4.2/4.3/5.1/8 to PG II performance by air
            required: dict[str, list] = {}
            for i in active:
                req = required_performance_pg(i, bundle, mode)
                if req:
                    required.setdefault(req, []).append(i)
            worst_pg = min(required, key=lambda p: {"I": 0, "II": 1, "III": 2}[p],
                           default=None) if required else None
            if worst_pg and worst_pg not in _PERF_LEVEL_OK[perf]:
                bumped = [i for i in required[worst_pg] if i.entry.packing_group != worst_pg]
                ev.finding("blocking",
                    code="PACKAGING_PERFORMANCE_LEVEL_INSUFFICIENT",
                    regulation="49 CFR §178.503(a)(3)" +
                               ("; §173.27(a)" if bumped else ""),
                    message=(f"Attested packaging performance level '{perf}' is not authorized "
                             f"for contents requiring Packing Group {worst_pg} performance "
                             f"(requires {'X' if worst_pg == 'I' else 'X or Y'})."
                             + (f" §173.27(a): PG III materials with a primary or subsidiary "
                                f"risk of Division 4.1, 4.2, 4.3, 5.1, or Class 8 must meet "
                                f"the PG II performance level by aircraft."
                                if bumped else "")),
                    itemsInvolved=[i.line_id for i in required[worst_pg]],
                    remediation="Use packaging certified to the required performance level.",
                    details={"constraint": "performance_level_vs_pg",
                             "required": "X" if worst_pg == "I" else "X_or_Y",
                             "attested": perf,
                             "airPerformanceBumpApplied": bool(bumped),
                             "appliesTo": {"packingGroup": worst_pg}})
                ev.record("rule_performance_level", "packaging", scope, "violation",
                          finding_code="PACKAGING_PERFORMANCE_LEVEL_INSUFFICIENT")

    # non-bulk authorization sections are stubs in v1 → loud, per item set
    if not relief_active and attested:
        stub_sections = sorted({
            tok.strip() for i in active
            for tok in i.entry.packaging_authorizations.non_bulk.split(",")
            if tok.strip().startswith("173.")
            for r in bundle.packaging_by_section.get(tok.strip(), [])
            if r["encodingStatus"] == "not_encoded"})
        if stub_sections:
            ev.finding("warning",
                code="PACKAGING_SECTION_NOT_EVALUATED",
                regulation="; ".join(f"49 CFR §{s}" for s in stub_sections),
                message=(f"Authorized non-bulk packaging combinations under "
                         f"{', '.join('§' + s for s in stub_sections)} are not encoded in this "
                         f"engine version; inner/outer combination validity was not checked."),
                itemsInvolved=[i.line_id for i in active],
                details={"constraint": "not_encoded",
                         "sections": stub_sections,
                         "sourceRecordId": f"psr_{stub_sections[0].replace('.', '_')}_stub"})
            ev.record("rule_packaging_authorization", "packaging", scope, "warning",
                      records=[f"psr_{s.replace('.', '_')}_stub" for s in stub_sections],
                      finding_code="PACKAGING_SECTION_NOT_EVALUATED")

    # unencoded parcel-relevant special provisions (schema §7)
    for item in active:
        sp_codes = [c for c in item.entry.special_provisions
                    if (sp := bundle.special_provisions.get(c))
                    and sp["encodingStatus"] == "not_encoded"
                    and sp["affectsParcelValidation"]]
        for code in sp_codes:
            sp = bundle.special_provisions[code]
            text = (sp.get("textVerbatim") or "")[:180]
            ev.finding("warning",
                code="SPECIAL_PROVISION_NOT_EVALUATED",
                regulation=f"49 CFR §172.102 (SP: {code})",
                message=(f"HMT entry carries special provision {code}, which is not encoded in "
                         f"this engine version. Manual review recommended."
                         + (f" Text: {text}…" if text else "")),
                itemsInvolved=[item.line_id],
                details={"constraint": "not_encoded", "spCode": code,
                         "affectsParcelValidation": True,
                         "sourceRecordId": f"sp_{code}"})
            ev.record("rule_sp_overlay", "packaging",
                      {"package": rp.package_id, "item": item.line_id, "sp": code},
                      "warning", records=[f"sp_{code}"],
                      finding_code="SPECIAL_PROVISION_NOT_EVALUATED")
