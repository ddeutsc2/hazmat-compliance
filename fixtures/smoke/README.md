# `fixtures/smoke/` — hand-verified HMT smoke entries (reference-data-schema §10.2, layer 3)

~50 `HmtEntry` records (see `compiler/schema.py`) hand-authored and verified
character-by-character against the printed CFR, covering the pathological cases:
multi-PG identification numbers (UN1993), null-PG entries, `Forbidden` rows,
`G`-symbol (n.o.s.) entries, `+` entries, mid-PSN italics, D/I paired duplicates.

These are the permanent known-value regression suite: once the compiler exists
(M2), its output for each entry's natural key must match the record here
field-for-field (the layer-3 gate). `tests/test_smoke_fixtures.py` enforces their
structure now; `tests/` will assert compiler equivalence in M2.

**Status:** 46 fixtures drafted (`hmt_*.json`), spanning every pathological
category: multi-PG continuation (UN1993/1992/1760/1789), Forbidden (3), G-symbol
n.o.s., `+` (UN1744), D/I pair (UN1005 → 2.2 vs 2.3), W/A/`A W` symbols, `D G`
NA-numbers, mid-PSN italic "or" (UN1219/1170/2015), classless (UN0190), ID-prefix
(ID8000), concentration-banded peroxide (UN2014/2015), and null-PG gases/Class 9.

Authored by transcribing the §172.101 source cells (via `_author.py`),
independent of the compiler's parser, so the layer-3 gate is a true cross-check —
which it currently passes for all 46. **They still await David's
character-by-character verification against ecfr.gov (the M1 review checkpoint,
DECISIONS D-0008).** One file per entry, named by `entryId`.

The layer-3 gate compares only CFR-*printed* fields (symbols, PSN, class,
forbidden, ID, PG, labels, SPs); `physicalForm` is a derived heuristic and is
deliberately not gated (DECISIONS D-0012). To re-author after a source refresh:
`PYTHONPATH=. python fixtures/smoke/_author.py`.
