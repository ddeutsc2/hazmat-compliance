"""M0 DoD: contract example payloads round-trip through the models unchanged.

Each fixture under ``fixtures/contract_examples/`` is the JSON from the contract
doc (docs/hazmat-validation-api-contract-v1.md). We parse it into the matching
Pydantic model and re-serialize with ``to_wire()`` (by_alias + exclude_unset),
then assert the result is structurally identical to the input.

``exclude_unset`` is the crux: fields explicitly present in the input (including
``validationId: null``) reappear; fields never supplied stay absent (so the
``info`` finding keeps its three keys instead of sprouting empty ones). Numeric
comparison is value-based, so an input ``14`` round-tripping through a ``float``
field as ``14.0`` still compares equal (``14 == 14.0``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from models import (
    ClassifyRequest,
    ClassifyResponse,
    Finding,
    InputErrorResponse,
    ValidateRequest,
    ValidateResponse,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "fixtures" / "contract_examples"

CASES = [
    ("validate_request.json", ValidateRequest),
    ("validate_response_200.json", ValidateResponse),
    ("validate_error_400.json", InputErrorResponse),
    ("threshold_finding.json", Finding),
    ("classify_request.json", ClassifyRequest),
    ("classify_response_200.json", ClassifyResponse),
]


@pytest.mark.parametrize("filename,model", CASES, ids=[c[0] for c in CASES])
def test_contract_example_roundtrips_unchanged(filename, model):
    original = json.loads((EXAMPLES / filename).read_text())
    parsed = model.model_validate(original)
    roundtripped = parsed.to_wire()
    assert roundtripped == original, _diff(original, roundtripped)


def _diff(expected: dict, actual: dict) -> str:
    return (
        "round-trip diverged from contract example\n"
        f"expected: {json.dumps(expected, indent=2, ensure_ascii=False, sort_keys=True)}\n"
        f"actual:   {json.dumps(actual, indent=2, ensure_ascii=False, sort_keys=True)}"
    )
