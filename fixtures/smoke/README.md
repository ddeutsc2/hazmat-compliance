# `fixtures/smoke/` — hand-verified HMT smoke entries (reference-data-schema §10.2, layer 3)

~50 `HmtEntry` records (see `compiler/schema.py`) hand-authored and verified
character-by-character against the printed CFR, covering the pathological cases:
multi-PG identification numbers (UN1993), null-PG entries, `Forbidden` rows,
`G`-symbol (n.o.s.) entries, `+` entries, mid-PSN italics, D/I paired duplicates.

These are the permanent known-value regression suite: once the compiler exists
(M2), its output for each entry's natural key must match the record here
field-for-field (the layer-3 gate). `tests/test_smoke_fixtures.py` enforces their
structure now; `tests/` will assert compiler equivalence in M2.

**Authoring is gated** on the pinned source snapshots (`fixtures/source/`) and the
M1 review checkpoint (David verifies each against ecfr.gov) — see DECISIONS D-0008.
One file per entry, named by `entryId`, e.g. `hmt_un1219_pgii_core.json`.
