"""Compile-time verification layers (reference-data-schema §10.2).

- **Layer 1 — structural invariants (BLOCKING):** rules the parsed table must
  satisfy regardless of any baseline.
- **Layer 2 — dual-source cross-check:** WARNING-only for v1 (single-source eCFR,
  DECISIONS D-0009); upgrades to blocking when a second source is supplied.
- **Layer 3 — known-value smoke gate (BLOCKING):** compiled entries must match the
  hand-verified `fixtures/smoke/*.json` records for their natural keys. Skipped
  cleanly until those fixtures are authored (M1, DECISIONS D-0008).

`verify()` returns a `VerificationReport`; the compile fails iff it has blocking
errors. Duplicate *natural* keys are reported, not blocked (D-0011).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from compiler.schema import HmtEntry, ModeQuantityLimit

# UN / NA / ID prefixes all occur in the real §172.101 table (ID8000 = consumer
# commodity, NA#### = North America domestic, UN#### = UN number).
_ID_RE = re.compile(r"^(UN|NA|ID)\d{4}$")
_VALID_PG = {None, "I", "II", "III"}
_PKG_REF_RE = re.compile(r"^(none|173\.\w+(?:,\s*173\.\w+)*|\d.*)$")


@dataclass
class Issue:
    layer: int
    code: str
    message: str
    entry_id: str | None = None
    severity: str = "blocking"  # "blocking" | "warning"


@dataclass
class VerificationReport:
    blocking: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.blocking


def _layer1_invariants(entries: list[HmtEntry]) -> list[Issue]:
    issues: list[Issue] = []
    for e in entries:
        # class or Forbidden. A handful of real entries (e.g. UN0190 "Samples,
        # explosive") have a legitimately blank class assigned per procedure — a
        # genuine source gap, surfaced as a review warning, not a parser failure.
        if not e.forbidden and not e.hazard_class:
            issues.append(Issue(1, "CLASSLESS_ENTRY", "entry has no hazard class and is not Forbidden (source gap; review)", e.entry_id, severity="warning"))
        # PG domain (structural — blocking)
        if e.packing_group not in _VALID_PG:
            issues.append(Issue(1, "BAD_PG", f"packingGroup {e.packing_group!r} not in {{I,II,III,null}}", e.entry_id))
        # ID shape (forbidden entries legitimately have no ID number) — blocking
        if e.identification_number and not _ID_RE.match(e.identification_number):
            issues.append(Issue(1, "BAD_ID", f"identificationNumber {e.identification_number!r} not UN/NA/ID####", e.entry_id))
        if not e.forbidden and not e.identification_number:
            issues.append(Issue(1, "MISSING_ID", "non-forbidden entry has no identificationNumber", e.entry_id))
        # 9A/9B: a leftover verbatim string is a real irregular source value
        # ("4 L or 4 kg", "See A105", "30 kg gross"). These gate air modes only,
        # out of v1 ground scope — preserved verbatim + warned (loud gap), not
        # blocking. A future air-mode enhancement parses compound limits.
        for label, val in (("9A", e.quantity_limits.passenger_aircraft_rail),
                           ("9B", e.quantity_limits.cargo_aircraft_only)):
            if isinstance(val, str) and val not in ("forbidden", "no_limit"):
                issues.append(Issue(1, "IRREGULAR_QTY", f"{label} value {val!r} is a non-standard limit (kept verbatim)", e.entry_id, severity="warning"))
        # packaging refs are section refs or 'none'
        for label, ref in (("8A", e.packaging_authorizations.exceptions),
                          ("8B", e.packaging_authorizations.non_bulk),
                          ("8C", e.packaging_authorizations.bulk)):
            if not _PKG_REF_RE.match(ref):
                issues.append(Issue(1, "BAD_PKG_REF", f"{label} ref {ref!r} malformed", e.entry_id))

    # entryId uniqueness (surrogate PK) — BLOCKING
    id_counts = Counter(e.entry_id for e in entries)
    for eid, n in id_counts.items():
        if n > 1:
            issues.append(Issue(1, "DUP_ENTRY_ID", f"entryId {eid!r} appears {n}× (must be unique)", eid))
    return issues


def verify(entries: list[HmtEntry], *, second_source_present: bool = False,
           smoke_entries: list[HmtEntry] | None = None) -> VerificationReport:
    report = VerificationReport()

    # Layer 1 — invariants (split blocking vs review-warning by severity)
    for issue in _layer1_invariants(entries):
        (report.blocking if issue.severity == "blocking" else report.warnings).append(issue)

    # natural-key duplicates: reported, not blocked (D-0011)
    nk = Counter(e.natural_key() for e in entries)
    dup_nk = {k: n for k, n in nk.items() if n > 1}
    for k, n in dup_nk.items():
        report.warnings.append(Issue(1, "DUP_NATURAL_KEY", f"natural key {k} appears {n}× (→ AMBIGUOUS_HMT_ENTRY at resolution)"))

    # Layer 2 — dual-source cross-check
    if not second_source_present:
        report.warnings.append(Issue(2, "SINGLE_SOURCE", "second source (govinfo) not supplied; cell-level cross-check not performed (D-0009)"))

    # Layer 3 — smoke gate (blocking when fixtures exist)
    smoke_checked = 0
    if smoke_entries:
        by_key = {e.natural_key(): e for e in entries}
        for want in smoke_entries:
            smoke_checked += 1
            got = by_key.get(want.natural_key())
            if got is None:
                report.blocking.append(Issue(3, "SMOKE_MISSING", f"smoke entry {want.entry_id} (key {want.natural_key()}) not in compiled output"))
                continue
            diff = _compare_smoke(want, got)
            if diff:
                report.blocking.append(Issue(3, "SMOKE_MISMATCH", f"smoke entry {want.entry_id}: {diff}", got.entry_id))

    report.coverage = {
        "totalEntries": len(entries),
        "forbidden": sum(1 for e in entries if e.forbidden),
        "nullPackingGroupNonForbidden": sum(1 for e in entries if e.packing_group is None and not e.forbidden),
        "physicalFormIndeterminate": sum(1 for e in entries if e.physical_form == "indeterminate"),
        "hazardClassWithoutEnum": sum(1 for e in entries if e.hazard_class and not e.hazard_class_enum),
        "duplicateNaturalKeys": len(dup_nk),
        "classlessEntries": sum(1 for i in report.warnings if i.code == "CLASSLESS_ENTRY"),
        "irregularQuantityLimits": sum(1 for i in report.warnings if i.code == "IRREGULAR_QTY"),
        "gSymbolEntries": sum(1 for e in entries if "G" in e.symbol_scope),
        "smokeEntriesChecked": smoke_checked,
        "secondSourcePresent": second_source_present,
    }
    return report


# Fields the smoke gate compares: only values printed in the CFR table, which a
# reviewer can verify character-by-character against ecfr.gov (§10.2 layer 3).
# physical_form is a DERIVED heuristic (not printed), so it is deliberately NOT
# gated here — it is validated via coverage counts + the layer-4 sampling review.
_SMOKE_FIELDS = (
    "symbol_scope", "proper_shipping_name", "hazard_class", "forbidden",
    "identification_number", "packing_group", "label_codes",
    "special_provisions",
)


def _compare_smoke(want: HmtEntry, got: HmtEntry) -> str:
    diffs = []
    for f in _SMOKE_FIELDS:
        w, g = getattr(want, f), getattr(got, f)
        if w != g:
            diffs.append(f"{f}: expected {w!r} got {g!r}")
    return "; ".join(diffs)
