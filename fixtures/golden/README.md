# `fixtures/golden/` — golden scenario suite (the executable spec)

Each `*.json` here is one end-to-end scenario: a request and its exact expected
response. These are authored **before** the engine (rule-model §8.1, brief M1)
and are the acceptance tests for M2–M6.

## Scenario file format

```json
{
  "name": "lq_inner_quantity_exceeded",
  "endpoint": "validate",
  "description": "PG II flammable liquid over the §173.150(b) per-inner LQ limit",
  "expectedStatus": 200,
  "request":  { "...": "a full /validate or /classify request body" },
  "expected": { "...": "the full expected response body" }
}
```

- `endpoint`: `validate` | `classify` — selects the contract models used to
  structurally validate both `request` and `expected`.
- `expectedStatus`: `200` for a normal body, `400` (or other 4xx) for the
  input-error envelope (`expected` is then an `InputErrorResponse`).

## Coverage target (rule-model §8.1, brief M1)

~40 scenarios spanning: every violation code, every input-error code, each relief
path (LQ / EQ / small lithium battery), the relief→segregation downgrade
(§177.848(a)), a suppression cascade, `evaluateAllModes`, `declared`-mode classify
cases, `no_match`, `declaration_conflict`.

## How they run

`tests/test_golden_scenarios.py` runs two layers per scenario:
1. **structural** — `request`/`expected` are contract-valid now;
2. **behavioral** — run through the engine and deep-compare to `expected`;
   `xfail` until M4/M5, then promote to a hard assertion (DECISIONS D-0007).

Authoring these is gated on the pinned source data landing in `fixtures/source/`
and on the M1 review checkpoint — expected regulatory values must trace to the
compiled edition, not be invented.
