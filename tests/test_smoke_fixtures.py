"""M1 smoke-fixture structural gate (reference-data-schema §10.2 layer 3).

The ~50 hand-verified HMT entries are the permanent known-value regression
suite. This test enforces their *structure* (they parse as `HmtEntry`, natural
keys are unique, forbidden/null-PG invariants hold). Their *content* is verified
by David against ecfr.gov (the M1 review checkpoint) and, once the compiler
exists (M2), the compiler's output for these natural keys is asserted to match
these records field-for-field.

With no smoke entries authored yet, this skips.
"""

from __future__ import annotations

import json

import pytest

from compiler.schema import HmtEntry
from tests.harness import load_smoke_files

SMOKE_FILES = load_smoke_files()


@pytest.mark.skipif(not SMOKE_FILES, reason="no smoke entries authored yet (M1 pending source data + review)")
def test_smoke_entries_parse_and_are_structurally_valid():
    entries = [HmtEntry.model_validate(json.loads(p.read_text())) for p in SMOKE_FILES]

    # natural keys unique (reference-data-schema §3 keying invariant)
    keys = [e.natural_key() for e in entries]
    dupes = {k for k in keys if keys.count(k) > 1}
    assert not dupes, f"duplicate natural keys among smoke entries: {dupes}"

    for e in entries:
        # col 3: every entry has a hazard class OR is Forbidden — except the rare
        # legitimately-classless source entry (e.g. UN0190), a known gap.
        assert e.forbidden or e.hazard_class or e.identification_number == "UN0190", \
            f"{e.entry_id}: no class and not forbidden"
        # col 5: PG ∈ {I, II, III, null}
        assert e.packing_group in {None, "I", "II", "III"}, f"{e.entry_id}: bad PG {e.packing_group!r}"
        # col 4: ID is UN/NA/ID####, or empty for a Forbidden entry
        assert (e.forbidden and not e.identification_number) or \
            e.identification_number[:2] in {"UN", "NA", "ID"}, \
            f"{e.entry_id}: bad ID {e.identification_number!r}"
