# `fixtures/source/` — pinned 49 CFR source snapshots

The compiler (M2) builds every edition **from scratch** from committed XML
snapshots — never from live endpoints (brief §2; reference-data-schema §10).
Reproducing any edition from its inputs is a hard requirement, so these files are
checked into the repo and a compile pins to them by name + checksum
(`source_manifest.json`).

## How these are fetched

Fetching is a deliberate, reviewed act — run the fetch script (the only network
call in the project; never runs at test/compile time):

```sh
python -m compiler.fetch_source --date 2026-07-01 --parts 170-180
```

This pulls each Part of Title 49 from the eCFR versioner API
(`https://www.ecfr.gov/api/versioner/v1/full/<date>/title-49.xml?part=<NNN>`),
validates each response is well-formed XML for the expected Part, writes one file
per Part (`ecfr-title49-<date>-part<NNN>.xml`), and regenerates
`source_manifest.json` with per-file SHA-256 + retrieval metadata. `<date>` is the
eCFR point-in-time date and becomes the `editionId` (`49CFR-<date>`).

Parts 170–180 were requested for the current edition; Part 170 does not exist in
Title 49 (the HMR subchapter C is Parts 171–180), so it is reported and skipped.
The engine reads primarily Part 172 (§172.101 HMT + §172.102 special provisions +
appendices A/B), Part 173 (packaging/exception sections), and Part 177 (§177.848
segregation); the rest are ingested for completeness (§10.1 full-column mandate).

## Verification-layer-2 status (dual source)

The design's **layer 2** cross-check (reference-data-schema §10.2) parses a second,
independent rendering — govinfo bulk XML — and routes any cell-level disagreement
to review. This directory currently holds the **eCFR source only**; the manifest
marks `govinfo` as `not_fetched`. Adding it (or documenting a POC relaxation of
layer 2) is an open decision — see **DECISIONS D-0009**.

## Integrity guard

`tests/test_source_manifest.py` re-hashes every committed file against the
manifest on each CI run, so a silently-altered snapshot fails the build.
