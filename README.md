# Hazmat Validation Engine

APIs supporting a hazardous-materials compliance workflow against 49 CFR Parts
171–180 (HMR), ground/highway fully encoded. Two endpoints:

- `POST /api/v1/hazmat/classify` — free-text material → ranked HMT candidates
- `POST /api/v1/hazmat/validate` — package compliance + relief determinations

The authoritative spec is the design set in [`docs/`](docs/); where code and docs
conflict, the docs win. Implementation decisions are logged in
[`docs/DECISIONS.md`](docs/DECISIONS.md).

## Status

Built per [`docs/hazmat-build-plan-brief.md`](docs/hazmat-build-plan-brief.md),
milestone by milestone (each DoD green before the next):

| Milestone | What | State |
|---|---|---|
| **M0** | Scaffold + Pydantic models mirroring the contract | ✅ done — contract examples round-trip through the models |
| M1 | Executable spec: smoke + golden fixtures | 🟡 46 smoke fixtures + 34 golden scenarios authored and passing; **pending David's review** (ground truth approval) |
| **M2** | Compiler + verification layers | 🟡 code-complete — HMT (3260), §172.102 SPs (426), appendices A/B; layers 1/2/3/4 green, compile <1s, reload 37ms. Pending: David's layer-4 sampling review |
| **M3** | Authored reference data, Wave 1 | 🟡 authored + conformance-tested — segregation (173 cells + meta), LQ/EQ/small-lithium packaging rules (8 + 117 stubs), PG criteria (§173.121/.137), chem incompatibility + tags, synonyms (1313). **Pending David's cell-by-cell review** |
| **M4** | Engine core | ✅ DoD green — phase 0 (all 400 paths), tiers 1–5, suppression, determinations, trace, digest, evaluateAllModes, cross-package notes; 34 goldens + property tests pass; p99 ≈0.3 ms (budget 50 ms) |
| **M5** | Classifier | ✅ DoD green — matcher pipeline + indexes; 14 classify goldens + adversarial set; classificationId round-trip verifies vs /validate |
| **M6** | API layer (FastAPI) | ✅ DoD green — contract examples execute verbatim; fail-closed startup verified; auth/limits/rate/edition pinning |
| **M7** | Demo assets | ✅ DoD green — 50-SKU synthetic catalog, 6 scripted flows (`python demo/run_demo.py`), Postman collection, clean-clone <10 min |

## Layout

```
docs/        the five design docs + build brief + DECISIONS.md (the spec)
models/      Pydantic v2 contract DTOs (camelCase wire ↔ snake_case Python)
fixtures/    source/ (pinned CFR XML), smoke/, golden/, contract_examples/
compiler/    XML → edition bundle + verification layers   (M2)
data/        curated/ overlays (source-controlled), editions/ (built artifacts)
engine/      pure evaluation core: phase 0, tiers, evaluators, trace  (M4)
classifier/  matcher pipeline + indexes  (M5)
api/         FastAPI app, auth, limits, error envelope  (M6)
demo/        synthetic catalog, scripted scenarios  (M7)
```

## Develop

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Python 3.12+ (developed on 3.13). CI runs the suite on every push
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).
