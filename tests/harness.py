"""Shared test harness: golden-scenario + smoke-fixture loading.

Not a test module (no ``test_`` prefix) — imported by the M1 test files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from models import (
    ClassifyRequest,
    ClassifyResponse,
    InputErrorResponse,
    ValidateRequest,
    ValidateResponse,
)

REPO = Path(__file__).resolve().parent.parent
GOLDEN_DIR = REPO / "fixtures" / "golden"
SMOKE_DIR = REPO / "fixtures" / "smoke"

# endpoint → (request model, 200-response model)
REQUEST_MODELS = {"validate": ValidateRequest, "classify": ClassifyRequest}
RESPONSE_MODELS = {"validate": ValidateResponse, "classify": ClassifyResponse}


class GoldenScenario(BaseModel):
    """One executable-spec scenario: a request and its expected response.

    ``endpoint`` selects the contract models used to structurally validate both
    sides. ``expectedStatus`` distinguishes a 200 body from the 400 input-error
    envelope. When the engine (M4) / classifier (M5) exist, the runner replaces
    the xfail with an actual call + deep-equality assertion against ``expected``.
    """

    model_config = {"populate_by_name": True, "extra": "forbid"}

    name: str
    endpoint: str  # "validate" | "classify"
    description: Optional[str] = None
    expected_status: int = 200
    request: dict
    expected: dict

    # allow camelCase in the scenario file
    def __init__(self, **data):
        if "expectedStatus" in data:
            data.setdefault("expected_status", data.pop("expectedStatus"))
        super().__init__(**data)

    def request_model(self):
        return REQUEST_MODELS[self.endpoint]

    def response_model(self):
        if self.expected_status >= 400:
            return InputErrorResponse
        return RESPONSE_MODELS[self.endpoint]


def load_golden_scenarios() -> list[tuple[str, GoldenScenario]]:
    if not GOLDEN_DIR.exists():
        return []
    out = []
    for path in sorted(GOLDEN_DIR.glob("*.json")):
        data = json.loads(path.read_text())
        out.append((path.name, GoldenScenario(**data)))
    return out


def load_smoke_files() -> list[Path]:
    if not SMOKE_DIR.exists():
        return []
    return sorted(SMOKE_DIR.glob("*.json"))
