"""M4 property tests (rule model §8.2): determinism, unit invariance,
suppression soundness — invariants across generated inputs, not fixed examples.
(Monotonicity-under-overlays is deferred with overlays themselves: v1 registry
is regulatory-only.)
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from models import ValidateRequest

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"

pytestmark = pytest.mark.skipif(not EDITION.exists(), reason="edition bundle not built")


@pytest.fixture(scope="module")
def bundle():
    from engine.bundle import load_bundle
    return load_bundle(EDITION)


def _request(qty: float, units: str, inners: int, order_qty: int,
             gross_lb: float, attest: bool) -> ValidateRequest:
    return ValidateRequest.model_validate({
        "shipFromAddress": {"countryCode": "US", "state": "OH", "postalCode": "43004"},
        "destinationAddress": {"countryCode": "US", "state": "TN", "postalCode": "37122"},
        "packages": [{
            "packageReferenceIdentifier": "pkg-1",
            "totalWeight": {"weightUnit": "lb", "weight": gross_lb},
            "attestations": {"unSpecPackaging": attest},
            "orderItemQuantities": [{
                "orderItemReferenceIdentifier": "line-1", "quantity": order_qty,
                "hazmat": True,
                "hazmatInfo": {
                    "hazmatId": "UN1219", "properShippingName": "Isopropanol",
                    "hazardClass": "class_3_flammable_liquid", "packingGroup": "II",
                    "transportMode": "ground", "quantity": qty, "quantityType": "net",
                    "quantityUnits": units, "numberOfInnerPackagings": inners,
                }}]}]})


def _run(bundle, req):
    from engine.evaluate import InputErrorsFailure, evaluate
    try:
        return 200, evaluate(req, bundle, evaluated_at="2026-01-01T00:00:00Z").to_wire()
    except InputErrorsFailure as f:
        return 400, [e.to_wire() for e in f.errors]


@settings(max_examples=40, deadline=None)
@given(qty=st.floats(min_value=0.01, max_value=50, allow_nan=False),
       inners=st.integers(min_value=1, max_value=12),
       order_qty=st.integers(min_value=1, max_value=8),
       gross_lb=st.floats(min_value=0.5, max_value=120, allow_nan=False),
       attest=st.booleans())
def test_determinism(bundle, qty, inners, order_qty, gross_lb, attest):
    """Identical input ⇒ identical result and identical digest, byte for byte."""
    req = _request(qty, "l", inners, order_qty, gross_lb, attest)
    assert _run(bundle, req) == _run(bundle, req)


@settings(max_examples=40, deadline=None)
@given(qty_ml=st.integers(min_value=10, max_value=20000),
       inners=st.integers(min_value=1, max_value=10),
       attest=st.booleans())
def test_unit_invariance(bundle, qty_ml, inners, attest):
    """Equivalent quantities in different units yield identical findings and
    determinations (digest differs — it hashes the raw request by design)."""
    in_l = _request(qty_ml / 1000.0, "l", inners, 1, 20.0, attest)
    in_ml = _request(float(qty_ml), "ml", inners, 1, 20.0, attest)
    s1, r1 = _run(bundle, in_l)
    s2, r2 = _run(bundle, in_ml)
    assert s1 == s2
    if s1 == 200:
        strip = ("validationDigest",)
        for r in (r1, r2):
            for k in strip:
                r.pop(k, None)
        assert r1 == r2
    else:
        codes = lambda errs: sorted(e["code"] for e in errs)  # noqa: E731
        assert codes(r1) == codes(r2)


@settings(max_examples=25, deadline=None)
@given(qty=st.floats(min_value=0.05, max_value=5, allow_nan=False),
       inners=st.integers(min_value=1, max_value=6))
def test_suppression_soundness(bundle, qty, inners):
    """A Forbidden item's downstream findings never appear: the only finding
    naming the forbidden line is FORBIDDEN_MATERIAL itself; suppression is
    visible in the trace, not the findings (rule model §3/§9.3)."""
    req = ValidateRequest.model_validate({
        "shipFromAddress": {"countryCode": "US", "state": "OH", "postalCode": "43004"},
        "destinationAddress": {"countryCode": "US", "state": "TN", "postalCode": "37122"},
        "options": {"includeEvaluationTrace": True},
        "packages": [{
            "packageReferenceIdentifier": "pkg-1",
            "totalWeight": {"weightUnit": "lb", "weight": 10.0},
            "orderItemQuantities": [
                {"orderItemReferenceIdentifier": "line-F", "quantity": 1, "hazmat": True,
                 "hazmatInfo": {
                     "hazmatId": "",
                     "properShippingName": "Acetyl acetone peroxide with more than 9 percent by mass active oxygen",
                     "hazardClass": None, "packingGroup": None, "transportMode": "ground",
                     "quantity": qty, "quantityUnits": "kg", "numberOfInnerPackagings": inners}},
                {"orderItemReferenceIdentifier": "line-OK", "quantity": 1, "hazmat": True,
                 "hazmatInfo": {
                     "hazmatId": "UN1219", "properShippingName": "Isopropanol",
                     "hazardClass": "class_3_flammable_liquid", "packingGroup": "II",
                     "transportMode": "ground", "quantity": 0.5, "quantityUnits": "l",
                     "numberOfInnerPackagings": 2}},
            ]}]})
    status, resp = _run(bundle, req)
    assert status == 200
    pkg = resp["packages"][0]
    findings_for_forbidden = [
        f for f in pkg["violations"] + pkg["warnings"]
        if "line-F" in f.get("itemsInvolved", [])]
    assert [f["code"] for f in findings_for_forbidden] == ["FORBIDDEN_MATERIAL"]
    # suppression recorded in trace
    assert any(t.get("outcome") == "suppressed" and t["scope"].get("item") == "line-F"
               for t in resp["trace"])
    # the healthy item still got its relief determination (collect-all)
    assert pkg["reliefDeterminations"]["limitedQuantity"]["eligible"] is True
