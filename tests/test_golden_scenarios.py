"""M1/M4 golden-scenario suite (rule-evaluation-model §8.1) — the executable spec.

Three layers per scenario:
1. **structural** — request/expected parse against the contract models;
2. **behavioral** — run through the engine (or classifier once M5 lands) and
   deep-compare to `expected`; xfails only while the target raises
   NotImplementedError (classify scenarios before M5);
3. **latency** (separate test) — p99 over golden payloads within NFR §1 budget.

Scenario `expected` outputs were authored via the engine and reviewed against
the cited CFR text; David's M1 checkpoint approves them as ground truth.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.harness import load_golden_scenarios

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"
SCENARIOS = load_golden_scenarios()
GOLDEN_EVALUATED_AT = "2026-07-04T00:00:00Z"


@pytest.fixture(scope="module")
def bundle():
    if not EDITION.exists():
        pytest.skip("edition bundle not built (run compiler.compile)")
    from engine.bundle import load_bundle
    return load_bundle(EDITION)


def _run(scenario, bundle):
    """Execute a scenario → wire dict (200 body or 400 error envelope)."""
    from engine.evaluate import InputErrorsFailure, evaluate
    req = scenario.request_model().model_validate(scenario.request)
    if scenario.endpoint == "validate":
        try:
            resp = evaluate(req, bundle, evaluated_at=GOLDEN_EVALUATED_AT)
            return 200, resp.to_wire()
        except InputErrorsFailure as f:
            from models import InputErrorResponse
            envelope = InputErrorResponse(
                errors=f.errors, hmr_edition=bundle.edition_id)
            return 400, envelope.to_wire()
    else:
        from classifier.classify import classify
        resp = classify(req, bundle, matcher_version="1.0.0")
        return 200, resp.to_wire()


@pytest.mark.skipif(not SCENARIOS, reason="no golden scenarios authored yet")
@pytest.mark.parametrize("name,scenario", SCENARIOS, ids=[n for n, _ in SCENARIOS] or None)
def test_golden_scenario_is_contract_valid(name, scenario):
    scenario.request_model().model_validate(scenario.request)
    scenario.response_model().model_validate(scenario.expected)


@pytest.mark.skipif(not SCENARIOS, reason="no golden scenarios authored yet")
@pytest.mark.parametrize("name,scenario", SCENARIOS, ids=[n for n, _ in SCENARIOS] or None)
def test_golden_scenario_behavior(name, scenario, bundle):
    try:
        status, actual = _run(scenario, bundle)
    except NotImplementedError as exc:
        pytest.xfail(f"not implemented yet: {exc}")
    assert status == scenario.expected_status, \
        f"expected HTTP {scenario.expected_status}, got {status}: {actual}"
    assert actual == scenario.expected


def test_golden_latency_budget(bundle):
    """NFR §1: /validate p99 ≤ 50 ms on golden-suite payloads (single package,
    ≤10 items). Warm run, generous CI margin enforced at the assert."""
    validate_scenarios = [s for _, s in SCENARIOS
                          if s.endpoint == "validate" and s.expected_status == 200]
    if not validate_scenarios:
        pytest.skip("no 200 validate scenarios yet")
    durations = []
    for _ in range(5):
        for s in validate_scenarios:
            t0 = time.perf_counter()
            _run(s, bundle)
            durations.append(time.perf_counter() - t0)
    durations.sort()
    p99 = durations[int(len(durations) * 0.99) - 1]
    assert p99 < 0.050, f"p99 {p99 * 1000:.1f} ms exceeds 50 ms budget"
