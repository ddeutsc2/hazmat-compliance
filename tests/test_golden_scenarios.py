"""M1 golden-scenario suite (rule-evaluation-model §8.1).

Two layers:

1. **Structural (active now):** every golden scenario's ``request`` and
   ``expected`` must be contract-valid against the right models. This catches
   malformed spec fixtures immediately, before any engine exists.

2. **Behavioral (xfail until M4/M5):** run the request through the engine /
   classifier and assert the response equals ``expected``. Encoded as
   ``xfail`` so CI is green while the spec is unimplemented; once the engine
   lands, a passing scenario surfaces as ``XPASS`` — the signal to promote it to
   a hard assertion (see DECISIONS D-0007). This is the "initially all-failing"
   state the brief's M1 DoD asks for.

With no scenarios authored yet, both collect zero items and skip.
"""

from __future__ import annotations

import pytest

from classifier.classify import classify
from engine.evaluate import evaluate
from tests.harness import load_golden_scenarios

SCENARIOS = load_golden_scenarios()


@pytest.mark.skipif(not SCENARIOS, reason="no golden scenarios authored yet (M1 pending source data + review)")
@pytest.mark.parametrize("name,scenario", SCENARIOS, ids=[n for n, _ in SCENARIOS] or None)
def test_golden_scenario_is_contract_valid(name, scenario):
    # request must parse into the endpoint's request model
    scenario.request_model().model_validate(scenario.request)
    # expected must parse into the endpoint's response (or error) model
    scenario.response_model().model_validate(scenario.expected)


@pytest.mark.skipif(not SCENARIOS, reason="no golden scenarios authored yet")
@pytest.mark.parametrize("name,scenario", SCENARIOS, ids=[n for n, _ in SCENARIOS] or None)
def test_golden_scenario_behavior(name, scenario):
    req = scenario.request_model().model_validate(scenario.request)
    try:
        if scenario.endpoint == "validate":
            result = evaluate(req, bundle=None, engine_version="1.0.0")
        else:
            result = classify(req, bundle=None, matcher_version="1.0.0")
    except NotImplementedError as exc:
        pytest.xfail(f"engine not implemented yet: {exc}")
    assert result.to_wire() == scenario.expected
