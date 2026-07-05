"""Scripted demo flows (M7) — run the full hazmat workflow end to end.

    python demo/run_demo.py                 # in-process (no server needed)
    python demo/run_demo.py --url http://localhost:8080 --token demo-token
    python demo/run_demo.py --sweep         # also classify all 50 catalog SKUs

Every flow prints the narrative a solutions engineer would walk through:
classify → confirm → validate, the violations, the relief determinations, and
the repair loops. Synthetic data only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

US_LANE = {
    "shipFromAddress": {"countryCode": "US", "state": "OH", "postalCode": "43004"},
    "destinationAddress": {"countryCode": "US", "state": "TN", "postalCode": "37122"},
}


class Client:
    """Same interface for in-process TestClient and a live server."""

    def __init__(self, url: str | None, token: str):
        self.headers = {"Authorization": f"Bearer {token}"}
        if url:
            import httpx
            self._client = httpx.Client(base_url=url)
        else:
            from fastapi.testclient import TestClient

            from api.app import create_app
            from api.auth import StaticTokenAuth
            app = create_app(REPO / "data" / "editions",
                             auth=StaticTokenAuth({token: "demo"}))
            self._client = TestClient(app)

    def classify(self, body):
        return self._client.post("/api/v1/hazmat/classify", json=body, headers=self.headers)

    def validate(self, body):
        return self._client.post("/api/v1/hazmat/validate", json=body, headers=self.headers)


def hr(title: str):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def show_candidates(resp: dict, n: int = 2):
    for c in resp["candidates"][:n]:
        flags = "".join([" FORBIDDEN" if c.get("forbidden") else "",
                         " notRegulated" if c.get("notRegulated") else "",
                         " techNameReq" if c.get("technicalNameRequired") else ""])
        print(f"    {c['hazmatId'] or '(no UN number)':8} {(c['packingGroup'] or '-'):3} "
              f"conf={c['confidence']:<6} confirm={'required' if c['requiresConfirmation'] else 'auto'}{flags}")
        print(f"       {c['properShippingName'][:70]}")
        for b in c["matchBasis"][:2]:
            print(f"       · {b[:74]}")


def show_findings(pkg: dict):
    for sev, key in (("VIOLATION", "violations"), ("warning", "warnings"), ("info", "infos")):
        for f in pkg.get(key, []):
            print(f"    [{sev}] {f['code']}  ({f.get('regulation', '')})")
            print(f"       {f['message'][:150]}")


def item(line, cand, qty, units, inners, order_qty=1, per_inner=None):
    info = {
        "hazmatId": cand["hazmatId"], "properShippingName": cand["properShippingName"],
        "hazardClass": cand.get("hazardClass"), "packingGroup": cand.get("packingGroup"),
        "subsidiaryClasses": cand.get("subsidiaryClasses", []),
        "classificationId": cand["classificationId"],
        "transportMode": "ground", "quantity": qty, "quantityType": "net",
        "quantityUnits": units, "numberOfInnerPackagings": inners,
    }
    if per_inner is not None:
        info["perInnerPackagingQuantity"] = per_inner
    return {"orderItemReferenceIdentifier": line, "productId": "DEMO", "quantity": order_qty,
            "hazmat": True, "hazmatInfo": info}


def pkg(items, gross_lb=10.0, attest=False):
    p = {"packageReferenceIdentifier": "pkg-001",
         "totalWeight": {"weightUnit": "lb", "weight": gross_lb},
         "orderItemQuantities": items}
    if attest:
        p["attestations"] = {"unSpecPackaging": True,
                             "packagingCertificationCode": "4G/X25/S/26/USA/+AB123"}
    return p


def flow_happy_path(c: Client):
    hr("FLOW 1 — classify → confirm → validate (happy path, LQ relief)")
    print("  Merchant catalog text: '70% isopropyl rubbing alcohol, 16oz bottles'")
    r = c.classify({"materialDescription": "70% isopropyl rubbing alcohol, 16oz bottles",
                    "hints": {"physicalForm": "liquid", "concentrationPercent": 70,
                              "casNumber": "67-63-0"}}).json()
    print(f"  → matchStatus={r['matchStatus']}")
    show_candidates(r)
    top = r["candidates"][0]
    print("\n  Confirm top candidate; validate a package: 3 units × 2 bottles × 0.25 L")
    v = c.validate({**US_LANE, "packages": [pkg(
        [item("line-1", top, 0.5, "l", 2, order_qty=3)], gross_lb=11.5)]}).json()
    p = v["packages"][0]
    lq = p["reliefDeterminations"]["limitedQuantity"]
    print(f"  → status={v['status']}   digest={v['validationDigest'][:30]}…")
    print(f"  → limited quantity: eligible={lq['eligible']} per {lq['basis']}")
    for con in lq.get("constraintsSatisfied", []):
        print(f"       ✓ {con}")
    print(f"  → marking required: {lq.get('markingRequired')}   modes: {lq.get('modeRestrictions')}")


def flow_lq_repair(c: Client):
    hr("FLOW 2 — LQ inner-quantity violation and the repair loop")
    r = c.classify({"materialDescription": "Isopropanol"}).json()
    top = r["candidates"][0]
    print("  Attempt: 1.4 L inner bottles, no UN-spec attestation")
    v = c.validate({**US_LANE, "packages": [pkg(
        [item("line-1", top, 2.8, "l", 2, per_inner=1.4)])]}).json()
    show_findings(v["packages"][0])
    d = v["packages"][0]["violations"][0]["details"]
    print(f"    details: limit={d['limit']} observed={d['observed']} excess={d['excess']}")
    print("\n  Repair: switch to 1.0 L inners (within the §173.150(b)(2) PG II limit)")
    v2 = c.validate({**US_LANE, "packages": [pkg(
        [item("line-1", top, 2.0, "l", 2, per_inner=1.0)])]}).json()
    print(f"  → status={v2['status']}   LQ eligible="
          f"{v2['packages'][0]['reliefDeterminations']['limitedQuantity']['eligible']}")


def flow_segregation(c: Client):
    hr("FLOW 3 — within-package segregation violation (§177.848(d))")
    a = c.classify({"materialDescription": "Phosphorus, white, under water"}).json()["candidates"][0]
    b = c.classify({"materialDescription": "Hydrochloric acid",
                    "hints": {"concentrationPercent": 31}}).json()["candidates"][0]
    print(f"  Co-packing {a['hazmatId']} (Class 4.2) with {b['hazmatId']} (Class 8 liquid):")
    v = c.validate({**US_LANE, "packages": [pkg(
        [item("line-1", a, 1.0, "kg", 1), item("line-2", b, 1.0, "l", 2)],
        attest=True)]}).json()
    show_findings(v["packages"][0])


def flow_declaration_conflict(c: Client):
    hr("FLOW 4 — bad upstream data repaired via declaration_conflict")
    print("  Upstream system declares UN1219 with hazardClass class_8_corrosive_material:")
    r = c.classify({"materialDescription": "isopropyl alcohol 70%",
                    "declared": {"hazmatId": "UN1219",
                                 "hazardClass": "class_8_corrosive_material"}}).json()
    print(f"  → matchStatus={r['matchStatus']}")
    for corr in r["candidates"][0].get("corrections", []):
        print(f"    correction: {corr['field']}: '{corr['declaredValue']}' → "
              f"'{corr['proposedValue']}'")
    print("\n  Resubmit with corrected tuple (verification mode):")
    r2 = c.classify({"materialDescription": "isopropyl alcohol 70%",
                     "declared": {"hazmatId": "UN1219", "properShippingName": "Isopropanol",
                                  "packingGroup": "II",
                                  "hazardClass": "class_3_flammable_liquid"}}).json()
    print(f"  → matchStatus={r2['matchStatus']} — confirmed, fresh classificationId "
          f"{r2['candidates'][0]['classificationId']}")


def flow_all_modes(c: Client):
    hr("FLOW 5 — evaluateAllModes (future carrier-selection input)")
    top = c.classify({"materialDescription": "Isopropanol"}).json()["candidates"][0]
    v = c.validate({**US_LANE, "evaluateAllModes": True, "packages": [pkg(
        [item("line-1", top, 0.5, "l", 2)])]}).json()
    for mode, entry in v["packages"][0]["modeCompliance"].items():
        extra = f" ({entry['reason']})" if entry.get("reason") else ""
        print(f"    {mode:32} → {entry['status']}{extra}")


def flow_forbidden(c: Client):
    hr("FLOW 6 — Forbidden material stopped before packout")
    r = c.classify({"materialDescription":
                    "acetyl acetone peroxide 10% active oxygen"}).json()
    forb = next(cand for cand in r["candidates"] if cand.get("forbidden"))
    print(f"  classify flags FORBIDDEN: {forb['properShippingName'][:60]}")
    v = c.validate({**US_LANE, "packages": [pkg(
        [item("line-1", forb, 1.0, "kg", 1)])]})
    body = v.json()
    print(f"  validate → status={body['status']}")
    show_findings(body["packages"][0])


def sweep(c: Client):
    hr("CATALOG SWEEP — classify all 50 synthetic SKUs")
    catalog = json.loads((REPO / "demo" / "catalog.json").read_text())
    counts: dict[str, int] = {}
    for sku in catalog["skus"]:
        body = {"materialDescription": sku["description"]}
        if sku.get("hints"):
            body["hints"] = sku["hints"]
        r = c.classify(body).json()
        st = r["matchStatus"]
        counts[st] = counts.get(st, 0) + 1
        top = r["candidates"][0] if r["candidates"] else None
        print(f"  {sku['sku']}  {st:24} "
              + (f"{top['hazmatId'] or '(forbidden)':8} conf={top['confidence']:<6} "
                 f"{sku['description'][:44]}" if top else f"—        {sku['description'][:44]}"))
    print(f"\n  matchStatus distribution: {counts}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Hazmat engine demo flows")
    ap.add_argument("--url", default=None, help="live server URL (default: in-process)")
    ap.add_argument("--token", default="demo-token")
    ap.add_argument("--sweep", action="store_true", help="also classify the full catalog")
    args = ap.parse_args()

    c = Client(args.url, args.token)
    flow_happy_path(c)
    flow_lq_repair(c)
    flow_segregation(c)
    flow_declaration_conflict(c)
    flow_all_modes(c)
    flow_forbidden(c)
    if args.sweep:
        sweep(c)
    print("\nDemo complete. Decision-support output only — the shipper of record "
          "retains responsibility under 49 CFR 171.2.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
