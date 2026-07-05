"""Model-level sanity checks that don't depend on the contract fixtures."""

from __future__ import annotations

from models import Finding, InputErrorCode, ValidateRequest


def test_input_error_catalog_complete():
    """All input-error codes from contract §3.4 + the two doc deltas exist."""
    codes = {c.value for c in InputErrorCode}
    expected = {
        "IDENTITY_MISMATCH",
        "CLASSIFICATION_ID_MISMATCH",
        "CLASSIFICATION_ID_STALE_EDITION",
        "UNIT_FAMILY_MISMATCH",
        "TRANSPORT_MODE_CONFLICT",
        "UNKNOWN_HAZMAT_ID",
        "INNER_PACKAGING_UNDERSPECIFIED",
        "SCHEMA_VALIDATION_FAILED",
        "AMBIGUOUS_HMT_ENTRY",   # schema §11.1 delta
        "EDITION_NOT_AVAILABLE",  # NFR §12.1 delta
    }
    assert codes == expected


def test_snake_case_construction_serializes_camelcase():
    """Models can be built from Python snake_case and emit camelCase wire keys."""
    f = Finding(code="X", severity="info", message="hi", items_involved=["line-1"])
    wire = f.to_wire()
    assert wire == {"code": "X", "severity": "info", "message": "hi",
                    "itemsInvolved": ["line-1"]}


def test_extra_csaddress_fields_ignored():
    """Full CSAddress (with PII fields) is accepted; only non-PII components kept."""
    req = ValidateRequest.model_validate({
        "shipFromAddress": {
            "countryCode": "US", "state": "OH", "postalCode": "43004",
            "name": "Jane Doe", "phone": "555-1212", "line1": "1 Main St",
        },
        "packages": [],
    })
    assert req.ship_from_address.to_wire() == {
        "countryCode": "US", "state": "OH", "postalCode": "43004",
    }
