"""M5 adversarial regression set (matcher §9) + classificationId round-trip DoD.

The adversarial tests assert *properties* — above all "a wrong confident answer
is worse than no answer" (matcher §1.5): generic and messy consumer inputs must
never auto-confirm. The round-trip test is the M5 DoD: classificationIds minted
by /classify verify against /validate's recomputation end-to-end.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from models import ClassifyRequest, ValidateRequest

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"

pytestmark = pytest.mark.skipif(not EDITION.exists(), reason="edition bundle not built")


@pytest.fixture(scope="module")
def bundle():
    from engine.bundle import load_bundle
    return load_bundle(EDITION)


def _classify(bundle, desc, **kw):
    from classifier.classify import classify
    return classify(ClassifyRequest.model_validate(
        {"materialDescription": desc, **kw}), bundle)


# --- never a confident wrong answer -------------------------------------------

@pytest.mark.parametrize("desc", ["alcohol", "acid", "battery", "cleaner",
                                  "cotton t-shirt", "solvent"])
def test_generic_tokens_never_auto_confirm(bundle, desc):
    r = _classify(bundle, desc)
    assert all(c.requires_confirmation for c in r.candidates), \
        f"{desc!r} produced an auto-confirmed candidate"


def test_misspelling_caught_by_trigram_but_capped(bundle):
    r = _classify(bundle, "isopropynol")
    ids = [c.hazmat_id for c in r.candidates]
    assert "UN1219" in ids
    top = r.candidates[0]
    assert top.confidence <= 0.55 and top.requires_confirmation  # E7 hard cap


def test_consumer_phrasings_hit_seeds(bundle):
    assert _classify(bundle, "nail polish remover").candidates[0].hazmat_id == "UN1090"
    assert _classify(bundle, "household bleach 1 gallon").candidates[0].hazmat_id == "UN1791"
    assert _classify(bundle, "muriatic acid for pools").candidates[0].hazmat_id == "UN1789"


def test_explicit_un_with_contradictory_text(bundle):
    """Explicit UN number is near-authoritative (E1) but the contradictory text's
    candidate must still surface for human review — never silently dropped."""
    r = _classify(bundle, "UN1219 sulfuric acid drain cleaner")
    assert r.candidates[0].hazmat_id == "UN1219"
    assert any(c.hazmat_id != "UN1219" for c in r.candidates), \
        "contradictory-text candidate was silently dropped"


def test_kit_description_never_merged(bundle):
    r = _classify(bundle, "spill response kit: acetone and hydrochloric acid")
    assert r.match_status == "multi_material_suspected"
    ids = {c.hazmat_id for c in r.candidates}
    assert len(ids) >= 2  # per-component candidates, not one merged entry


def test_sub_band_concentration_not_regulated_never_silent(bundle):
    r = _classify(bundle, "3% hydrogen peroxide antiseptic",
                  hints={"concentrationPercent": 3})
    assert any(c.not_regulated for c in r.candidates)
    assert all(c.requires_confirmation for c in r.candidates)


def test_forbidden_material_surfaced_prominently(bundle):
    r = _classify(bundle, "acetyl acetone peroxide 10% active oxygen")
    assert any(c.forbidden for c in r.candidates)


def test_nos_never_auto_confirms(bundle):
    r = _classify(bundle, "Flammable liquids, n.o.s.",
                  hints={"flashPointCelsius": 12, "initialBoilingPointCelsius": 80})
    for c in r.candidates:
        if "n.o.s" in c.proper_shipping_name.lower():
            assert c.requires_confirmation


def test_determinism(bundle):
    a = _classify(bundle, "70% isopropyl rubbing alcohol",
                  hints={"concentrationPercent": 70}).to_wire()
    b = _classify(bundle, "70% isopropyl rubbing alcohol",
                  hints={"concentrationPercent": 70}).to_wire()
    assert a == b


# --- DoD: classificationId round-trip against /validate -------------------------

def test_classification_id_roundtrip_end_to_end(bundle):
    """classify → confirmed candidate → /validate recomputes the hash → verifies.
    Then mutate one identity field → CLASSIFICATION_ID_MISMATCH."""
    from engine.evaluate import InputErrorsFailure, evaluate

    r = _classify(bundle, "70% isopropyl rubbing alcohol, 16oz bottles",
                  hints={"physicalForm": "liquid", "concentrationPercent": 70,
                         "casNumber": "67-63-0"})
    top = r.candidates[0]
    assert not top.requires_confirmation

    def req(**overrides):
        info = {
            "hazmatId": top.hazmat_id,
            "properShippingName": top.proper_shipping_name,
            "hazardClass": top.hazard_class,
            "packingGroup": top.packing_group,
            "subsidiaryClasses": top.subsidiary_classes or [],
            "classificationId": top.classification_id,
            "transportMode": "ground", "quantity": 0.5, "quantityUnits": "l",
            "numberOfInnerPackagings": 2,
        }
        info.update(overrides)
        return ValidateRequest.model_validate({
            "shipFromAddress": {"countryCode": "US", "state": "OH", "postalCode": "43004"},
            "destinationAddress": {"countryCode": "US", "state": "TN", "postalCode": "37122"},
            "packages": [{
                "packageReferenceIdentifier": "pkg-1",
                "totalWeight": {"weightUnit": "lb", "weight": 5.0},
                "orderItemQuantities": [{
                    "orderItemReferenceIdentifier": "line-1", "quantity": 1,
                    "hazmat": True, "hazmatInfo": info}]}]})

    # untampered → verifies (no 400)
    resp = evaluate(req(), bundle, evaluated_at="2026-01-01T00:00:00Z")
    assert resp.status in ("compliant", "compliant_with_warnings")

    # tamper with the packing group → mismatch detected
    with pytest.raises(InputErrorsFailure) as exc:
        evaluate(req(packingGroup="III"), bundle)
    codes = {e.code for e in exc.value.errors}
    assert codes & {"CLASSIFICATION_ID_MISMATCH", "IDENTITY_MISMATCH"}


def test_classify_latency_budget(bundle):
    """NFR §1: /classify p99 ≤ 100 ms (index lookups + bounded scoring)."""
    descs = ["70% isopropyl rubbing alcohol", "hydrogen peroxide solution",
             "UN1090 acetone", "nail polish remover", "Flammable liquids, n.o.s.",
             "ergonomic blue office chair"]
    _classify(bundle, "warmup")
    durations = []
    for _ in range(10):
        for d in descs:
            t0 = time.perf_counter()
            _classify(bundle, d)
            durations.append(time.perf_counter() - t0)
    durations.sort()
    p99 = durations[int(len(durations) * 0.99) - 1]
    assert p99 < 0.100, f"p99 {p99 * 1000:.1f} ms exceeds 100 ms budget"
