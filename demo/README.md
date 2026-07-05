# Demo — clean clone to running demo in under 10 minutes

Everything is offline-reproducible: the pinned CFR source XML is committed, the
edition compiles locally, and the demo runs in-process (no server required).
**Synthetic data only** — fabricated SKUs and lane addresses (country/state/zip).

## One-command path (~3 minutes)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m compiler.compile --date 2026-07-01   # builds the edition bundle (<1 s)
python demo/run_demo.py                        # six scripted flows, in-process
```

Add `--sweep` to also classify all 50 catalog SKUs (`demo/catalog.json`).

The six flows: ① classify → confirm → validate happy path with the LQ
determination; ② LQ inner-quantity violation + repair loop; ③ within-package
segregation violation (§177.848(d) cell X); ④ bad upstream data repaired via
`declaration_conflict` corrections; ⑤ `evaluateAllModes` map; ⑥ Forbidden
material stopped at classify and blocked at validate.

## Live server + request collection

```sh
HAZMAT_API_TOKENS="demo-token:demo" uvicorn api.app:app --port 8080
```

- Import `demo/postman_collection.json` into Postman/Bruno (variables:
  `baseUrl` = `http://localhost:8080`, `token` = `demo-token`).
- Or point the script at it: `python demo/run_demo.py --url http://localhost:8080`.
- Interactive OpenAPI docs: `http://localhost:8080/docs`.

Each token in `HAZMAT_API_TOKENS` (`token:label,token2:label2`) is a distinct,
individually-revocable demo credential (NFR §4 stage 1). Rate limits and request
caps are active by default.

## Verifying the build

```sh
pytest            # full suite: contract round-trip, compiler gates, golden
                  # scenarios, property tests, adversarial set, API layer
```
