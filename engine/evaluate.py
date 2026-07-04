"""Pure evaluation core entrypoint (rule-evaluation-model §1).

    evaluate(normalizedRequest, editionBundle, ruleRegistry) → EvaluationResult

Implemented in M4. Declared now so the M1 golden-scenario harness can target the
real signature and mark scenarios xfail until the core exists.
"""

from __future__ import annotations

from typing import Any

from models import ValidateRequest, ValidateResponse


def evaluate(
    request: ValidateRequest,
    bundle: Any,
    engine_version: str,
) -> ValidateResponse:
    """Deterministic: same (request, bundle, engineVersion) ⇒ identical result
    and identical validationDigest. Pure function, no I/O, no clock/RNG."""
    raise NotImplementedError("engine core lands in M4")
