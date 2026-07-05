"""M6 API-layer tests.

DoD: contract examples execute verbatim against the running service; fail-closed
startup verified (corrupted bundle refuses to serve). Plus: auth, NFR §5 limits,
rate limiting, edition pinning, and HTTP↔engine equivalence for a golden scenario.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"
EXAMPLES = REPO / "fixtures" / "contract_examples"

pytestmark = pytest.mark.skipif(not EDITION.exists(), reason="edition bundle not built")

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from api.app import create_app
    from api.auth import StaticTokenAuth
    app = create_app(EDITION.parent, auth=StaticTokenAuth({"test-token": "tester"}))
    return TestClient(app)


# --- auth --------------------------------------------------------------------

def test_missing_token_is_401(client):
    r = client.post("/api/v1/hazmat/classify", json={"materialDescription": "acetone"})
    assert r.status_code == 401


def test_wrong_token_is_401(client):
    r = client.post("/api/v1/hazmat/classify", json={"materialDescription": "acetone"},
                    headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


# --- DoD: contract examples verbatim -------------------------------------------

def test_contract_classify_example_verbatim(client):
    """Contract §4.1 request, byte-for-byte → UN1219 auto-confirmed."""
    body = json.loads((EXAMPLES / "classify_request.json").read_text())
    r = client.post("/api/v1/hazmat/classify", json=body, headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    top = data["candidates"][0]
    assert top["hazmatId"] == "UN1219"
    assert top["requiresConfirmation"] is False
    assert data["matchStatus"] == "matched"
    assert data["hmrEdition"] == "49CFR-2026-07-01"


def test_contract_validate_example_verbatim(client):
    """Contract §3.1 request, byte-for-byte. Its classificationId is a fabricated
    doc placeholder, so the contractually-correct outcome IS the 400
    CLASSIFICATION_ID_MISMATCH tamper-detection path (Decision #4)."""
    body = json.loads((EXAMPLES / "validate_request.json").read_text())
    r = client.post("/api/v1/hazmat/validate", json=body, headers=AUTH)
    assert r.status_code == 400
    data = r.json()
    assert data["status"] == "input_error"
    assert data["errors"][0]["code"] == "CLASSIFICATION_ID_MISMATCH"


def test_contract_validate_example_with_minted_id(client):
    """Same §3.1 request with a legitimately-minted classificationId → the
    contract §3.3 response semantics (compliant, LQ eligible, mode map)."""
    from engine.classification_id import mint
    body = json.loads((EXAMPLES / "validate_request.json").read_text())
    body["packages"][0]["orderItemQuantities"][0]["hazmatInfo"]["classificationId"] = \
        mint("UN1219", "Isopropanol", "II", "class_3_flammable_liquid", [],
             "49CFR-2026-07-01")
    r = client.post("/api/v1/hazmat/validate", json=body, headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "compliant"
    pkg = data["packages"][0]
    assert pkg["reliefDeterminations"]["limitedQuantity"]["eligible"] is True
    assert pkg["modeCompliance"]["ground"]["status"] == "compliant"
    assert pkg["modeCompliance"]["cargo_aircraft_only"]["reason"] == "IATA_REGIME_OUT_OF_SCOPE_V1"
    assert data["validationId"] is None
    assert data["validationDigest"].startswith("sha256:")


def test_http_matches_engine_for_golden_scenario(client):
    """The HTTP layer adds nothing and loses nothing: a golden scenario served
    over HTTP equals its frozen expected output modulo evaluatedAt (real clock)."""
    sc = json.loads((REPO / "fixtures" / "golden" / "validate_lq_inner_quantity_exceeded.json").read_text())
    r = client.post("/api/v1/hazmat/validate", json=sc["request"], headers=AUTH)
    assert r.status_code == 200
    actual = r.json()
    expected = dict(sc["expected"])
    actual["evaluatedAt"] = expected["evaluatedAt"]  # only permitted difference
    assert actual == expected


# --- edition pinning -------------------------------------------------------------

def test_edition_pin_served(client):
    r = client.post("/api/v1/hazmat/classify",
                    json={"materialDescription": "acetone", "hmrEdition": "49CFR-2026-07-01"},
                    headers=AUTH)
    assert r.status_code == 200


def test_edition_pin_not_served_is_400(client):
    r = client.post("/api/v1/hazmat/classify",
                    json={"materialDescription": "acetone", "hmrEdition": "49CFR-1999-01-01"},
                    headers=AUTH)
    assert r.status_code == 400
    err = r.json()["errors"][0]
    assert err["code"] == "EDITION_NOT_AVAILABLE"
    assert err["servedEditions"] == ["49CFR-2026-07-01"]


# --- limits -----------------------------------------------------------------------

def test_package_count_limit(client):
    pkgs = [{"packageReferenceIdentifier": f"p{i}", "orderItemQuantities": []}
            for i in range(51)]
    r = client.post("/api/v1/hazmat/validate", json={"packages": pkgs}, headers=AUTH)
    assert r.status_code == 400
    assert r.json()["errors"][0]["code"] == "SCHEMA_VALIDATION_FAILED"


def test_description_length_limit(client):
    r = client.post("/api/v1/hazmat/classify",
                    json={"materialDescription": "x" * 2001}, headers=AUTH)
    assert r.status_code == 400


def test_body_size_limit_413(client):
    huge = {"materialDescription": "a", "productId": "x" * (2 * 1024 * 1024 + 100)}
    r = client.post("/api/v1/hazmat/classify", json=huge, headers=AUTH)
    assert r.status_code == 413


def test_malformed_body_is_contract_400_envelope(client):
    r = client.post("/api/v1/hazmat/validate", json={"packages": "not-a-list"},
                    headers=AUTH)
    assert r.status_code == 400
    data = r.json()
    assert data["status"] == "input_error"
    assert data["errors"][0]["code"] == "SCHEMA_VALIDATION_FAILED"


# --- rate limiting -------------------------------------------------------------------

def test_rate_limit_429_with_retry_after():
    from fastapi.testclient import TestClient

    from api.app import create_app
    from api.auth import StaticTokenAuth
    app = create_app(EDITION.parent, auth=StaticTokenAuth({"t": "burst"}),
                     rate_limit_per_minute=3)
    c = TestClient(app)
    h = {"Authorization": "Bearer t"}
    for _ in range(3):
        assert c.post("/api/v1/hazmat/classify",
                      json={"materialDescription": "acetone"}, headers=h).status_code == 200
    r = c.post("/api/v1/hazmat/classify", json={"materialDescription": "acetone"}, headers=h)
    assert r.status_code == 429
    assert "retry-after" in {k.lower() for k in r.headers}


# --- fail-closed startup (DoD) ---------------------------------------------------------

def test_corrupted_bundle_refuses_to_serve(tmp_path):
    import shutil

    from api.app import create_app
    from engine.bundle import BundleIntegrityError
    editions = tmp_path / "editions"
    editions.mkdir()
    corrupt = editions / EDITION.name
    shutil.copytree(EDITION, corrupt)
    seg = corrupt / "segregation_matrix.json"
    seg.write_text(seg.read_text().replace('"X"', '"Q"', 1))
    with pytest.raises(BundleIntegrityError):
        create_app(editions)


def test_no_bundles_refuses_to_serve(tmp_path):
    from api.app import create_app
    with pytest.raises(RuntimeError):
        create_app(tmp_path)


# --- surface -----------------------------------------------------------------------------

def test_openapi_and_health(client):
    spec = client.get("/openapi.json").json()
    assert "/api/v1/hazmat/validate" in spec["paths"]
    assert "/api/v1/hazmat/classify" in spec["paths"]
    health = client.get("/healthz").json()
    assert health["servedEditions"] == ["49CFR-2026-07-01"]
