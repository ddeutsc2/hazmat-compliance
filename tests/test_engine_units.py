"""Engine unit tests for paths the golden suite can't reach with one edition."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from models import ValidateRequest

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"

pytestmark = pytest.mark.skipif(not EDITION.exists(), reason="edition bundle not built")


@pytest.fixture(scope="module")
def bundle():
    from engine.bundle import load_bundle
    return load_bundle(EDITION)


def _req(cls_id: str) -> ValidateRequest:
    return ValidateRequest.model_validate({
        "shipFromAddress": {"countryCode": "US", "state": "OH", "postalCode": "43004"},
        "destinationAddress": {"countryCode": "US", "state": "TN", "postalCode": "37122"},
        "packages": [{
            "packageReferenceIdentifier": "pkg-1",
            "totalWeight": {"weightUnit": "lb", "weight": 10.0},
            "orderItemQuantities": [{
                "orderItemReferenceIdentifier": "line-1", "quantity": 1, "hazmat": True,
                "hazmatInfo": {
                    "hazmatId": "UN1219", "properShippingName": "Isopropanol",
                    "hazardClass": "class_3_flammable_liquid", "packingGroup": "II",
                    "transportMode": "ground", "quantity": 0.5, "quantityUnits": "l",
                    "numberOfInnerPackagings": 2, "classificationId": cls_id,
                }}]}]})


def test_classification_id_stale_edition(bundle):
    """An ID minted under a prior served edition → CLASSIFICATION_ID_STALE_EDITION,
    not MISMATCH (NFR §3 N/N-1 serving; contract §3.4)."""
    from engine.classification_id import mint
    from engine.evaluate import InputErrorsFailure, evaluate

    prior = SimpleNamespace(edition_id="49CFR-2026-04-01", id_scheme_version=1)
    stale_id = mint("UN1219", "Isopropanol", "II", "class_3_flammable_liquid", [],
                    prior.edition_id)
    with pytest.raises(InputErrorsFailure) as exc:
        evaluate(_req(stale_id), bundle, other_editions=[prior])
    codes = [e.code for e in exc.value.errors]
    assert codes == ["CLASSIFICATION_ID_STALE_EDITION"]


def test_classification_id_garbage_is_mismatch(bundle):
    from engine.evaluate import InputErrorsFailure, evaluate
    with pytest.raises(InputErrorsFailure) as exc:
        evaluate(_req("cls_000000000000"), bundle)
    assert [e.code for e in exc.value.errors] == ["CLASSIFICATION_ID_MISMATCH"]


def test_corrupted_bundle_refuses_to_load(tmp_path, bundle):
    """Fail-closed (NFR §6): a tampered table fails checksum → BundleIntegrityError."""
    import shutil

    from engine.bundle import BundleIntegrityError, load_bundle
    corrupt = tmp_path / "edition"
    shutil.copytree(EDITION, corrupt)
    path = corrupt / "segregation_matrix.json"
    path.write_text(path.read_text().replace('"X"', '"Z"', 1))
    with pytest.raises(BundleIntegrityError):
        load_bundle(corrupt)


def test_digest_stable_and_input_sensitive(bundle):
    from engine.evaluate import compute_digest
    r1 = _req("cls_000000000000")
    assert compute_digest(r1, bundle.edition_id) == compute_digest(r1, bundle.edition_id)
    assert compute_digest(r1, bundle.edition_id) != compute_digest(r1, "49CFR-1999-01-01")
