"""Authoring aid for the /validate golden scenarios (M1 executable spec).

Defines each scenario's request + intent; runs the engine to produce the
expected output, which is then frozen into the scenario file after review
against the cited CFR text. The frozen JSON — not this script — is the spec;
these fixtures are ground truth pending David's M1 approval, and any future
engine change that shifts an output fails CI until the change is justified.

Run:  PYTHONPATH=. python fixtures/golden/_author_validate.py
"""

from __future__ import annotations

import json
from pathlib import Path

from engine.bundle import load_bundle
from engine.classification_id import mint
from engine.evaluate import InputErrorsFailure, evaluate
from models import InputErrorResponse, ValidateRequest

GOLDEN_DIR = Path(__file__).resolve().parent
EDITION_DIR = GOLDEN_DIR.parent.parent / "data" / "editions" / "49CFR-2026-07-01"
EVALUATED_AT = "2026-07-04T00:00:00Z"

US = {"countryCode": "US", "state": "OH", "postalCode": "43004"}
US2 = {"countryCode": "US", "state": "TN", "postalCode": "37122"}

PSN_PEROXIDE_40_60 = ("Hydrogen peroxide, aqueous solutions with more than 40 percent but "
                      "not more than 60 percent hydrogen peroxide (stabilized as necessary)")
# a single alternate roman name of the six-alternate UN1381 PSN — resolution
# accepts any one alternate (phase0 psn_matches)
PSN_PHOSPHORUS = "Phosphorus, white, under water"


def item(line, hazmat_id, psn, hclass, pg, qty, units, *, inners=None, per_inner=None,
         mode="ground", order_qty=1, cls_id=None, technical_name=None, product="SKU-X",
         inner_type=None):
    info = {
        "category": "defined", "hazmatId": hazmat_id, "properShippingName": psn,
        "hazardClass": hclass, "packingGroup": pg, "subsidiaryClasses": [],
        "transportMode": mode, "quantity": qty, "quantityType": "net",
        "quantityUnits": units, "containerType": "fiberboard_box",
    }
    if inners is not None:
        info["numberOfInnerPackagings"] = inners
    if per_inner is not None:
        info["perInnerPackagingQuantity"] = per_inner
    if cls_id is not None:
        info["classificationId"] = cls_id
    if technical_name is not None:
        info["technicalName"] = technical_name
    if inner_type is not None:
        info["innerPackagingType"] = inner_type
    return {"orderItemReferenceIdentifier": line, "productId": product,
            "quantity": order_qty, "hazmat": True, "hazmatInfo": info}


def package(items, *, pkg_id="pkg-001", gross_lb=11.5, attest=None, cert=None):
    p = {
        "packageReferenceIdentifier": pkg_id,
        "packagingType": {"packagingMaterial": "box",
                          "packagingWeight": {"weightUnit": "lb", "weight": 1.0}},
        "totalWeight": {"weightUnit": "lb", "weight": gross_lb},
        "orderItemQuantities": items,
    }
    if attest is not None or cert is not None:
        p["attestations"] = {"unSpecPackaging": bool(attest)}
        if cert:
            p["attestations"]["packagingCertificationCode"] = cert
    return p


def request(packages, *, all_modes=False, trace=False, dest=US2):
    r = {"shipFromAddress": US, "destinationAddress": dest,
         "evaluateAllModes": all_modes, "packages": packages}
    if trace:
        r["options"] = {"includeEvaluationTrace": True}
    return r


def isopropanol(line="line-1", **kw):
    return item(line, "UN1219", "Isopropanol", "class_3_flammable_liquid", "II",
                0.5, "l", inners=2, **kw)


def scenarios(bundle) -> list[dict]:
    good_cls = mint("UN1219", "Isopropanol", "II", "class_3_flammable_liquid", [],
                    bundle.edition_id)
    S = []

    def add(name, desc, req, expected_status=200):
        S.append({"name": name, "endpoint": "validate", "description": desc,
                  "expectedStatus": expected_status, "request": req})

    # --- happy paths / relief ------------------------------------------------
    add("validate_lq_happy_path",
        "Contract §3.1 example (sans fabricated classificationId): PG II flammable "
        "liquid, 0.25 L inners → compliant, LQ eligible per §173.150(b)(2), EQ "
        "ineligible per §173.4(a)(1)(i), evaluateAllModes map.",
        request([package([isopropanol(order_qty=3),
                          {"orderItemReferenceIdentifier": "line-2", "productId": "SKU-456",
                           "quantity": 1, "hazmat": False}],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")], all_modes=True))

    add("validate_classification_id_verified",
        "Same package with a correctly-minted classificationId → verifies, compliant.",
        request([package([isopropanol(cls_id=good_cls, order_qty=3)])]))

    add("validate_eq_eligible",
        "25 mL inners of PG II flammable liquid → EQ eligible per §173.4 "
        "(30 mL inner / 29 kg gross), LQ also eligible.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.05, "l", inners=2)])]))

    add("validate_small_lithium_applicable",
        "UN3480 lithium ion batteries: smallLithiumBattery applicable, eligibility "
        "not evaluable in v1 (no Wh in schema) → warning; EQ excluded per §173.4(d).",
        request([package([item("line-1", "UN3480",
                               "Lithium ion batteries including lithium ion polymer batteries",
                               "class_9_miscellaneous", None, 2.0, "kg")], attest=True)]))

    # --- input errors (400 paths) ---------------------------------------------
    add("error_unknown_hazmat_id",
        "UN0000 not in edition → 400 UNKNOWN_HAZMAT_ID.",
        request([package([item("line-1", "UN0000", "Mystery", "class_3_flammable_liquid",
                               "II", 1.0, "l", inners=1)])]), 400)

    add("error_identity_mismatch_class",
        "Contract §3.4 example: UN1219 declared class_8 → 400 IDENTITY_MISMATCH.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=1)])]), 400)

    add("error_ambiguous_hmt_entry",
        "UN1993 with packingGroup omitted spans PG I/II/III → 400 AMBIGUOUS_HMT_ENTRY "
        "(schema §11.1 delta).",
        request([package([item("line-1", "UN1993", "Flammable liquids, n.o.s.",
                               "class_3_flammable_liquid", None, 1.0, "l", inners=1,
                               technical_name="toluene mixture")])]), 400)

    add("error_classification_id_mismatch",
        "Tampered identity: classificationId minted for PG II presented with PG III "
        "entry data → 400 CLASSIFICATION_ID_MISMATCH.",
        request([package([item("line-1", "UN1170",
                               "Ethanol or Ethyl alcohol or Ethanol solutions or Ethyl alcohol solutions",
                               "class_3_flammable_liquid", "III", 1.0, "l", inners=1,
                               cls_id=good_cls)])]), 400)

    add("error_unit_family_mismatch",
        "Volume units for a solid-form entry (UN3077, derived_psn solid) → 400 "
        "UNIT_FAMILY_MISMATCH.",
        request([package([item("line-1", "UN3077",
                               "Environmentally hazardous substance, solid, n.o.s.",
                               "class_9_miscellaneous", "III", 1.0, "l", inners=1,
                               technical_name="copper sulfate")])]), 400)

    add("error_transport_mode_conflict",
        "Two items in one package declaring ground vs cargo_aircraft_only → 400 "
        "TRANSPORT_MODE_CONFLICT.",
        request([package([isopropanol(),
                          item("line-2", "UN1090", "Acetone", "class_3_flammable_liquid",
                               "II", 0.5, "l", inners=2, mode="cargo_aircraft_only")])]), 400)

    add("error_inner_packaging_underspecified",
        "LQ per-inner rules apply (col 8A → §173.150) but no numberOfInnerPackagings/"
        "perInnerPackagingQuantity → 400 INNER_PACKAGING_UNDERSPECIFIED.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.5, "l")])]), 400)

    add("error_schema_bad_mode",
        "Unknown transportMode value → 400 SCHEMA_VALIDATION_FAILED.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.5, "l", inners=2,
                               mode="teleport")])]), 400)

    add("error_schema_unknown_unit",
        "Unknown quantityUnits → 400 SCHEMA_VALIDATION_FAILED.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.5, "hogsheads",
                               inners=2)])]), 400)

    # --- violations ------------------------------------------------------------
    add("validate_forbidden_material",
        "Forbidden §172.101 row (blank ID, hazmatId='') resolved by exact PSN → "
        "blocking FORBIDDEN_MATERIAL; downstream rules suppressed (D-0018).",
        request([package([item("line-1", "",
                               "Acetyl acetone peroxide with more than 9 percent by mass active oxygen",
                               None, None, 1.0, "kg", inners=1)])], trace=True))

    add("validate_forbidden_for_mode",
        "UN1541 (9A/9B Forbidden) declared cargo_aircraft_only → blocking "
        "FORBIDDEN_FOR_MODE + AIR_EVALUATION_PARTIAL_V1 warning.",
        request([package([item("line-1", "UN1541", "Acetone cyanohydrin, stabilized",
                               "class_6_1_toxic", "I", 1.0, "kg", inners=1,
                               mode="cargo_aircraft_only")], attest=True)]))

    add("validate_mode_quantity_limit_exceeded",
        "UN1219 aggregate 6 L on passenger aircraft exceeds the 5 L column 9A limit "
        "→ blocking MODE_QUANTITY_LIMIT_EXCEEDED.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 2.0, "l", inners=2,
                               mode="passenger_and_cargo_aircraft", order_qty=3)],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_lq_inner_quantity_exceeded",
        "Contract §3.3 threshold-finding example: 1.4 L declared inners exceed the "
        "1.0 L §173.150(b)(2) PG II limit; no UN-spec attestation → blocking "
        "LQ_INNER_QUANTITY_EXCEEDED with full details block (D-0016).",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 2.8, "l", inners=2,
                               per_inner=1.4)])]))

    add("validate_lq_gross_weight_exceeded",
        "LQ-dependent package gross 77 lb (~35 kg) exceeds the 30 kg §173.150(b) cap "
        "→ blocking LQ_GROSS_WEIGHT_EXCEEDED.",
        request([package([isopropanol(order_qty=3)], gross_lb=77.0)]))

    add("validate_lq_ineligible_unspec_attested",
        "Same 1.4 L inners but UN-spec packaging attested → no violation; LQ "
        "determination ineligible; stub packaging-section warning (D-0016).",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 2.8, "l", inners=2,
                               per_inner=1.4)], attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_unspec_packaging_not_attested",
        "UN1830 sulfuric acid: col 8A §173.154 is not an encoded LQ relief in v1 and "
        "unSpecPackaging is not attested → blocking UN_SPEC_PACKAGING_NOT_ATTESTED.",
        request([package([item("line-1", "UN1830",
                               "Sulfuric acid with more than 51 percent acid",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=2)])]))

    add("validate_performance_level_insufficient",
        "PG I contents with a Y-level UN marking → blocking "
        "PACKAGING_PERFORMANCE_LEVEL_INSUFFICIENT (§178.503(a)(3) syntax-level check).",
        request([package([item("line-1", "UN2015",
                               "Hydrogen peroxide, stabilized or Hydrogen peroxide aqueous solutions, stabilized with more than 60 percent hydrogen peroxide",
                               "class_5_1_oxidizer", "I", 0.5, "l", inners=2)],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_cert_code_invalid",
        "Unparseable UN certification marking → warning PACKAGING_CERT_CODE_INVALID "
        "(syntactic only, never registry-verified — contract decision #10).",
        request([package([isopropanol(order_qty=3)], attest=True, cert="NOT-A-MARKING")]))

    # --- segregation -----------------------------------------------------------
    add("validate_segregation_prohibited",
        "Class 4.2 (UN1381) with Class 8 liquid (UN1789): §177.848(d) cell X → "
        "blocking SEGREGATION_PROHIBITED.",
        request([package([item("line-1", "UN1381", PSN_PHOSPHORUS,
                               "class_4_2_spontaneously_combustible", "I", 1.0, "kg",
                               inners=1),
                          item("line-2", "UN1789", "Hydrochloric acid",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=2)],
                         attest=True, cert="4G/X25/S/26/USA/+AB123")]))

    add("validate_segregation_separation_required",
        "Class 4.3 (UN1428 Sodium) with Class 8 liquid (UN1789): cell O — separation "
        "impossible within one outer packaging → blocking "
        "SEGREGATION_SEPARATION_REQUIRED (schema §5 semantics).",
        request([package([item("line-1", "UN1428", "Sodium", "class_4_3_dangerous_when_wet",
                               "I", 1.0, "kg", inners=1),
                          item("line-2", "UN1789", "Hydrochloric acid",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=2)],
                         attest=True, cert="4G/X25/S/26/USA/+AB123")]))

    add("validate_segregation_class1_not_evaluated",
        "Two Class 1 items: cell * → §177.848(f) compatibility groups not encoded in "
        "v1 → warning SEGREGATION_CLASS1_NOT_EVALUATED, never silence.",
        request([package([item("line-1", "UN0335", "Fireworks", "class_1_explosive",
                               None, 1.0, "kg", inners=1),
                          item("line-2", "UN0336", "Fireworks", "class_1_explosive",
                               None, 1.0, "kg", inners=1)], attest=True)]))

    add("validate_chemical_incompatibility",
        "Cyanide solution (UN1935) with hydrochloric acid (UN1789): §177.848(c)/"
        "§173.24(e)(2) curated pair → blocking CHEMICAL_INCOMPATIBILITY "
        "(sourceBasis: curated).",
        request([package([item("line-1", "UN1935", "Cyanide solutions, n.o.s.",
                               "class_6_1_toxic", "III", 0.5, "l", inners=1,
                               technical_name="sodium cyanide solution"),
                          item("line-2", "UN1789", "Hydrochloric acid",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=2)],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_lq_downgrades_segregation",
        "Class 3 (UN1219) + Class 5.1 (UN2014 peroxide 40-60%): cell O, but both LQ-"
        "eligible → §177.848(a) labeling exemption downgrades to info "
        "SEGREGATION_DOWNGRADED_LQ_EXEMPT (relief→segregation dependency).",
        request([package([isopropanol(),
                          item("line-2", "UN2014", PSN_PEROXIDE_40_60,
                               "class_5_1_oxidizer", "II", 0.5, "l", inners=2)])],
                trace=True))

    # --- §173.27 air rules (engine 1.1.0, D-0023..D-0026) ------------------------
    add("validate_air_inner_limit_exceeded",
        "Fully-regulated cargo-air package (UN-spec attested): 15 L glass inners of "
        "UN1219 exceed the 5 L §173.27(f) Table 2 cap for the ≤60 L 9B bracket → "
        "blocking AIR_INNER_QUANTITY_EXCEEDED.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 30.0, "l", inners=2,
                               mode="cargo_aircraft_only", inner_type="glass_bottle")],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_air_inner_limit_material_dependent",
        "Same lane with 8 L inners and no recognizable innerPackagingType: exceeds "
        "the glass/fiber column (5 L) but not metal/plastic (10 L) → graded warning "
        "AIR_INNER_LIMIT_MATERIAL_DEPENDENT, never over-blocks (D-0024).",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 16.0, "l", inners=2,
                               mode="cargo_aircraft_only")],
                         attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    add("validate_air_lq_happy_path",
        "Passenger-air LQ: 0.4 L plastic inners of UN1219 within §173.150(b) and "
        "§173.27(f)(2) Table 3 (0.5 L inner / 1 L outer) → LQ eligible with "
        "LQ_air_Y_mark; §173.27(c)/(d) capability warnings remain.",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.8, "l", inners=2,
                               mode="passenger_and_cargo_aircraft",
                               inner_type="plastic_bottle")])]))

    add("validate_air_lq_inner_quantity_exceeded",
        "LQ-relying passenger-air package: 0.9 L inner exceeds the 0.5 L Table 3 "
        "PG II Class 3 inner limit → blocking AIR_LQ_INNER_QUANTITY_EXCEEDED "
        "(D-0016 semantics extended to air).",
        request([package([item("line-1", "UN1219", "Isopropanol",
                               "class_3_flammable_liquid", "II", 0.9, "l", inners=1,
                               per_inner=0.9, mode="passenger_and_cargo_aircraft",
                               inner_type="plastic_bottle")])]))

    add("validate_air_lq_not_authorized",
        "UN2803 (Gallium) is excluded from LQ by aircraft per §173.27(f)(2)(i)(F); "
        "no UN-spec attestation → blocking AIR_LQ_NOT_AUTHORIZED; tier-5 attestation "
        "finding suppressed (root cause named).",
        request([package([item("line-1", "UN2803", "Gallium",
                               "class_8_corrosive_material", "III", 0.4, "kg", inners=1,
                               mode="cargo_aircraft_only", inner_type="plastic_jar")])],
                trace=True))

    add("validate_air_performance_bump",
        "PG III Class 8 liquid by cargo air with a Z-level UN marking: §173.27(a) "
        "requires PG II performance for PG III with Class 8 risk → blocking "
        "PACKAGING_PERFORMANCE_LEVEL_INSUFFICIENT citing §173.27(a).",
        request([package([item("line-1", "UN1789", "Hydrochloric acid",
                               "class_8_corrosive_material", "III", 1.0, "l", inners=2,
                               mode="cargo_aircraft_only", inner_type="plastic_bottle")],
                         attest=True, cert="4G/Z25/S/26/USA/+AB123")]))

    # --- suppression / symbols / misc -------------------------------------------
    add("validate_suppression_cascade",
        "Forbidden material + a compliant item in one package: only the root-cause "
        "FORBIDDEN_MATERIAL violation appears; suppressed rules visible in trace only "
        "(rule model §3).",
        request([package([item("line-1", "",
                               "Acetyl acetone peroxide with more than 9 percent by mass active oxygen",
                               None, None, 1.0, "kg", inners=1),
                          isopropanol("line-2")])], trace=True))

    add("validate_a_symbol_not_regulated_ground",
        "UN1841 (symbol A, aircraft-only regulation) on a ground lane → info "
        "NOT_REGULATED_FOR_MODE; no other findings.",
        request([package([item("line-1", "UN1841", "Acetaldehyde ammonia",
                               "class_9_miscellaneous", "III", 1.0, "kg", inners=1)])]))

    add("validate_technical_name_missing",
        "G-symbol n.o.s. entry without technicalName → warning TECHNICAL_NAME_MISSING "
        "(§172.203(k); matcher §7 delta).",
        request([package([item("line-1", "UN1993", "Flammable liquids, n.o.s.",
                               "class_3_flammable_liquid", "II", 0.5, "l", inners=2)])]))

    add("validate_international_not_evaluated",
        "Destination CA → regime INTERNATIONAL_NOT_EVALUATED; warning instead of "
        "false 49 CFR assurance (contract §3.3 regime semantics).",
        request([package([isopropanol()])],
                dest={"countryCode": "CA", "state": "ON", "postalCode": "M5V 3L9"}))

    add("validate_implausible_gross_weight",
        "Declared net solids exceed declared package gross → warning "
        "IMPLAUSIBLE_GROSS_WEIGHT (contract §3.2 sanity check).",
        request([package([item("line-1", "UN1350", "Sulfur", "class_4_1_flammable_solid",
                               "III", 4.0, "kg", inners=1, order_qty=3)],
                         gross_lb=5.0)]))

    add("validate_nonhazmat_copack_ignored",
        "hazmat:false items pass through unevaluated (contract decision #8).",
        request([package([isopropanol(),
                          {"orderItemReferenceIdentifier": "line-2", "productId": "SKU-T",
                           "quantity": 5, "hazmat": False}])]))

    add("validate_cross_package_note",
        "Two individually-compliant packages whose classes the matrix restricts on "
        "one vehicle → informational crossPackageNotes only (contract decision #5).",
        request([package([item("line-1", "UN1381", PSN_PHOSPHORUS,
                               "class_4_2_spontaneously_combustible", "I", 1.0, "kg",
                               inners=1)],
                         pkg_id="pkg-001", attest=True, cert="4G/X25/S/26/USA/+AB123"),
                 package([item("line-2", "UN1789", "Hydrochloric acid",
                               "class_8_corrosive_material", "II", 1.0, "l", inners=2)],
                         pkg_id="pkg-002", attest=True, cert="4G/Y25/S/26/USA/+AB123")]))

    return S


def main() -> int:
    bundle = load_bundle(EDITION_DIR)
    written = 0
    summary = []
    for sc in scenarios(bundle):
        req = ValidateRequest.model_validate(sc["request"])
        try:
            resp = evaluate(req, bundle, evaluated_at=EVALUATED_AT)
            status, expected = 200, resp.to_wire()
            headline = expected["status"] + " " + ",".join(sorted(
                {f["code"] for p in expected["packages"] for f in
                 p.get("violations", []) + p.get("warnings", []) + p.get("infos", [])}))
        except InputErrorsFailure as f:
            status = 400
            expected = InputErrorResponse(errors=f.errors,
                                          hmr_edition=bundle.edition_id).to_wire()
            headline = "400 " + ",".join(e.code for e in f.errors)
        if status != sc["expectedStatus"]:
            print(f"  !! {sc['name']}: intended {sc['expectedStatus']}, engine gave {status} — {headline}")
        out = {"name": sc["name"], "endpoint": "validate",
               "description": sc["description"], "expectedStatus": status,
               "request": sc["request"], "expected": expected}
        (GOLDEN_DIR / f"{sc['name']}.json").write_text(
            json.dumps(out, indent=2, ensure_ascii=False) + "\n")
        written += 1
        summary.append(f"  {sc['name']:44} → {headline[:110]}")
    print(f"wrote {written} golden scenarios")
    print("\n".join(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
