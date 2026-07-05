# HANDOFF — Hazmat Validation Engine build

Resume point for picking this up fresh (David or a new Claude session). The
authoritative spec is [`docs/`](.) (the five design docs + brief); every
non-obvious implementation choice is in [`DECISIONS.md`](DECISIONS.md) (D-0001…
D-0012). This file is the "where we are / what's next" layer on top.

_Last updated: ALL MILESTONES M0-M7 BUILT (DoDs green, 171 tests). Open items: David's review gates below._

## How to run

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m compiler.compile --date 2026-07-01      # builds data/editions/49CFR-2026-07-01/
pytest                                            # 171 passed
python demo/run_demo.py                           # six end-to-end demo flows
HAZMAT_API_TOKENS="demo-token:demo" uvicorn api.app:app --port 8080   # live API
```

Source XML is committed under `fixtures/source/` (Title 49 parts 171–180, eCFR).
Re-fetch a new edition: `python -m compiler.fetch_source --date <YYYY-MM-DD> --parts 170-180`.

## Milestone status

| M | State | Notes |
|---|---|---|
| M0 Scaffold + models | ✅ done | `models/` mirrors the contract; round-trip test green |
| M1 Executable spec | 🟡 authored | 46 smoke fixtures + 34 validate golden scenarios, all passing; **awaiting David's review**; ~10 classify goldens authored with M5 |
| M2 Compiler | 🟡 code-complete | HMT 3260 + SPs 426 + appendices; layers 1–4 green; **awaiting David's layer-4 sampling review** |
| M3 Authored data | 🟡 authored | all tables in `data/curated/` + conformance tests green; **awaiting David's cell-by-cell review** (segregation 173 cells; packaging rules record-by-record) |
| M4 Engine core | ✅ DoD green | phase 0 (all 400 paths incl. stale-edition), tiers 1–5, dependency suppression, determinations w/ producer/consumer links, mandatory details, trace, digest, evaluateAllModes, cross-package notes. Property tests (determinism, unit invariance, suppression soundness) green; p99 ≈0.3 ms vs 50 ms budget. Key decisions D-0016..D-0019 |
| M5 Classifier | ✅ DoD green | pipeline + indexes; 14 classify goldens + adversarial set; classificationId round-trip verified; cross-process determinism (D-0022) |
| M6 API layer | ✅ DoD green | contract examples verbatim; fail-closed startup; auth/limits/rate/edition pinning |
| M7 Demo assets | ✅ DoD green | `python demo/run_demo.py` (in-process, 6 flows); 50-SKU synthetic catalog; Postman collection |

## Open items requiring David (review gates)

1. **M1 smoke review** — verify the 46 `fixtures/smoke/*.json` against ecfr.gov.
   These become permanent ground truth; a parser regression is caught by layer 3.
2. **M2 layer-4 sampling review** — `data/editions/49CFR-2026-07-01/sampling_package.csv`
   (107 entries; includes the 3 ambiguous natural keys + UN0190 + irregular limits).
3. **M3 authored-data review** (brief checkpoint #2) — cell-by-cell:
   `data/curated/segregation_matrix.json` (173 cells vs §177.848(d)) and
   record-by-record `packaging_section_rules.json` / `pg_assignment_criteria.json`
   against the cited CFR text (each threshold carries a `textBasis` quote).
4. **Doc edits proposed** — D-0010 (PSN/italics, schema §3), D-0014 (LQ PG I
   eligibility — schema §4 example note is stale vs §173.150(b)(1)), D-0015
   (synonym sourcing, schema §8). Approve/adjust.

## Decisions that shape the code (see DECISIONS.md for full text)

- **D-0009** — v1 is single-source (eCFR only); verification layer 2 is
  warning-only. Adding a govinfo snapshot later flips it back to blocking.
- **D-0010** — PSN stored as full printed text (italic runs are often
  identity-bearing, e.g. UN3512 hazard zones); italics captured separately.
- **D-0011** — `entryId` is the PK; a few natural-key collisions are real and
  surface as `AMBIGUOUS_HMT_ENTRY` at resolution.
- **D-0012** — smoke gate compares CFR-printed fields only (not `physicalForm`).

## What to do next

1. **(David)** Work the review gates above — they are the only open items. The
   build itself is complete: all eight milestone DoDs are green.
2. After review feedback, any corrections flow through the normal loop: fix data
   or code → goldens/smoke/conformance catch drift → regenerate → re-review the
   diff. The executable spec makes review findings cheap to apply.
3. Phase-2 backlog lives in the design docs + DECISIONS review flags (govinfo
   second source D-0009, inhalation zones D-0017, Wh fields for lithium
   eligibility, band substance attribution D-0021, carrier/partner overlays).

## Repo orientation

- `models/` — Pydantic contract DTOs (camelCase wire ↔ snake_case Python).
- `compiler/` — `fetch_source` → `parse_ecfr`/`parse_sp`/`parse_appendix` →
  `normalize` → `verify` (layers 1–4) → `compile` (emits bundle) + `sampling`.
- `compiler/schema.py` — `HmtEntry` + bundle-table shapes.
- `engine/`, `classifier/` — entrypoint stubs (raise NotImplementedError until M4/M5).
- `tests/` — contract round-trip, model sanity, source-manifest integrity,
  compiler (parser edge cases + full-compile DoD), golden/smoke harnesses.
- `data/editions/` — built bundle (gitignored, regenerable).

Work is on branch `build/hazmat-engine`.
