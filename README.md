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
| M1 | Executable spec: smoke + golden fixtures | ⛔ blocked on 49 CFR source data + review |
| M2 | Compiler + verification layers | blocked on M1 / source XML |
| M3 | Authored reference data, Wave 1 | pending |
| M4 | Engine core | pending |
| M5 | Classifier | pending |
| M6 | API layer (FastAPI) | pending |
| M7 | Demo assets | pending |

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
