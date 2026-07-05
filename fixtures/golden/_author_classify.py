"""Authoring aid for the /classify golden scenarios (M1 executable spec, M5).

Same freeze-after-review workflow as _author_validate.py.

Run:  PYTHONPATH=. python fixtures/golden/_author_classify.py
"""

from __future__ import annotations

import json
from pathlib import Path

from engine.bundle import load_bundle
from classifier.classify import classify
from models import ClassifyRequest

GOLDEN_DIR = Path(__file__).resolve().parent
EDITION_DIR = GOLDEN_DIR.parent.parent / "data" / "editions" / "49CFR-2026-07-01"

SCENARIOS = [
    ("classify_contract_example",
     "Contract §4.1 example: CAS + common-name + concentration evidence → UN1219 "
     "auto-confirmed (matched); n.o.s. sibling demoted.",
     {"materialDescription": "70% isopropyl rubbing alcohol, 16oz bottles",
      "productId": "SKU-123",
      "hints": {"physicalForm": "liquid", "concentrationPercent": 70,
                "casNumber": "67-63-0", "flashPointCelsius": None}}),

    ("classify_exact_psn",
     "Exact proper-shipping-name match (E3) → matched, auto-confirmed.",
     {"materialDescription": "Isopropanol"}),

    ("classify_common_name",
     "Curated common name (E5, 0.80 < autoConfirm) → ambiguous, confirmation required.",
     {"materialDescription": "nail polish remover"}),

    ("classify_un_explicit",
     "Explicit UN number in text (E1, near-authoritative) → matched.",
     {"materialDescription": "UN1090 acetone bulk drums"}),

    ("classify_declared_verification_agreement",
     "Verification mode (matcher §2): full declared tuple agrees with the "
     "evidence → confirmed candidate, matched; declared PSN may be any alternate "
     "roman name.",
     {"materialDescription": "isopropyl alcohol 70%",
      "declared": {"hazmatId": "UN1219", "properShippingName": "Isopropanol",
                   "packingGroup": "II", "hazardClass": "class_3_flammable_liquid"}}),

    ("classify_declaration_conflict",
     "Repair mode: declared hazardClass contradicts UN/description evidence → "
     "declaration_conflict with a corrections[] block naming the field.",
     {"materialDescription": "isopropyl alcohol 70%",
      "declared": {"hazmatId": "UN1219", "hazardClass": "class_8_corrosive_material"}}),

    ("classify_pg_resolved_by_criteria",
     "Multi-PG UN1993 + flash point/IBP hints → single PG II candidate citing "
     "§173.121(a) (pg_assignment_criteria).",
     {"materialDescription": "Flammable liquids, n.o.s.",
      "hints": {"flashPointCelsius": 12, "initialBoilingPointCelsius": 80}}),

    ("classify_pg_unresolved_disambiguation",
     "Multi-PG number, hints insufficient → one candidate per PG row, each "
     "requiresConfirmation with disambiguation naming the resolving hints.",
     {"materialDescription": "Flammable liquids, n.o.s."}),

    ("classify_band_selects_entry",
     "Concentration 50% falls in exactly one band → the UN2014 40–60% entry "
     "selected; family siblings dropped (matcher §6).",
     {"materialDescription": "hydrogen peroxide solution",
      "hints": {"concentrationPercent": 50}}),

    ("classify_band_missing_concentration",
     "Banded family without a concentration hint → all band entries, "
     "requiresConfirmation, disambiguation requests concentrationPercent.",
     {"materialDescription": "hydrogen peroxide solution"}),

    ("classify_below_band_not_regulated",
     "3% peroxide is below the lowest regulated band (≥8%) → explicit "
     "notRegulated candidate, never silence (matcher §6/§7).",
     {"materialDescription": "3% hydrogen peroxide first aid antiseptic",
      "hints": {"concentrationPercent": 3}}),

    ("classify_no_match",
     "Non-hazmat description → no_match; the classifier makes no 'not hazmat' "
     "claims (matcher §7).",
     {"materialDescription": "ergonomic blue office chair"}),

    ("classify_multi_material",
     "Kit/bundle cues → multi_material_suspected, per-component candidates "
     "(never merges two materials into one entry).",
     {"materialDescription": "cleaning kit: bleach + ammonia solution"}),

    ("classify_forbidden_by_name",
     "Forbidden material classified and returned prominently (forbidden: true) — "
     "stopping the shipment before packout is the classifier's highest-value "
     "output (matcher §7).",
     {"materialDescription": "acetyl acetone peroxide 10% active oxygen"}),
]


def main() -> int:
    bundle = load_bundle(EDITION_DIR)
    for name, desc, req_body in SCENARIOS:
        req = ClassifyRequest.model_validate(req_body)
        resp = classify(req, bundle)
        wire = resp.to_wire()
        top = wire["candidates"][0] if wire["candidates"] else None
        print(f"  {name:42} → {wire['matchStatus']:24}"
              + (f" top={top['hazmatId'] or '(forbidden)'} conf={top['confidence']}"
                 f" rc={top['requiresConfirmation']}" if top else ""))
        out = {"name": name, "endpoint": "classify", "description": desc,
               "expectedStatus": 200, "request": req_body, "expected": wire}
        (GOLDEN_DIR / f"{name}.json").write_text(
            json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(SCENARIOS)} classify golden scenarios")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
