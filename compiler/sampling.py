"""Layer-4 stratified sampling package (reference-data-schema §10.2, brief M2 DoD).

Generates ~150 compiled entries for human review against ecfr.gov: stratified
across hazard classes so every class is represented, and *seeded* with the
entries that most need eyes — the ambiguous natural-key collisions (D-0011), the
classless entry (UN0190), and a sample of the irregular-quantity rows. Fully
deterministic (no RNG): buckets sorted, then an even stride within each bucket.

Emits `sampling_package.json` (structured) and `sampling_package.csv`
(spreadsheet-friendly) into the edition directory.
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from pathlib import Path

from compiler.schema import HmtEntry
from compiler.verify import VerificationReport

_REVIEW_COLUMNS = [
    "reviewReason", "entryId", "identificationNumber", "properShippingName",
    "hazardClass", "packingGroup", "symbolScope", "labelCodes",
    "specialProvisions", "pax9A", "cargo9B", "exceptions8A", "physicalForm",
    "citation", "sourceRowFingerprint",
]


def _bucket(e: HmtEntry) -> str:
    if e.forbidden:
        return "Forbidden"
    return e.hazard_class or "classless"


def _row(e: HmtEntry, reason: str) -> dict:
    ql = e.quantity_limits
    def q(v):
        if v is None:
            return ""
        return f"{v.quantity} {v.unit}" if hasattr(v, "quantity") else str(v)
    return {
        "reviewReason": reason,
        "entryId": e.entry_id,
        "identificationNumber": e.identification_number,
        "properShippingName": e.proper_shipping_name,
        "hazardClass": "Forbidden" if e.forbidden else (e.hazard_class or ""),
        "packingGroup": e.packing_group or "",
        "symbolScope": ",".join(e.symbol_scope),
        "labelCodes": ",".join(e.label_codes),
        "specialProvisions": ",".join(e.special_provisions),
        "pax9A": q(ql.passenger_aircraft_rail),
        "cargo9B": q(ql.cargo_aircraft_only),
        "exceptions8A": e.packaging_authorizations.exceptions,
        "physicalForm": e.physical_form,
        "citation": e.citation,
        "sourceRowFingerprint": e.source_row_fingerprint or "",
    }


def build_sampling_package(entries: list[HmtEntry], report: VerificationReport,
                           target: int = 150) -> list[dict]:
    by_key = {e.entry_id: e for e in entries}
    chosen: dict[str, str] = {}  # entryId → reviewReason (first reason wins)

    def add(e: HmtEntry, reason: str):
        chosen.setdefault(e.entry_id, reason)

    # 1) seed with flagged entries (highest review value)
    flagged_natural_keys = {i.message.split("natural key ")[1].split(" appears")[0]
                            for i in report.warnings if i.code == "DUP_NATURAL_KEY"}
    for e in entries:
        if str(e.natural_key()) in flagged_natural_keys:
            add(e, "ambiguous_natural_key")
    for i in report.warnings:
        if i.code in ("CLASSLESS_ENTRY", "IRREGULAR_QTY") and i.entry_id in by_key:
            add(by_key[i.entry_id], i.code.lower())

    # 2) stratified fill across hazard-class buckets by even stride
    buckets: dict[str, list[HmtEntry]] = defaultdict(list)
    for e in entries:
        buckets[_bucket(e)].append(e)
    remaining = max(0, target - len(chosen))
    per_bucket = max(1, remaining // max(1, len(buckets)))
    for _, bucket in sorted(buckets.items()):
        if len(chosen) >= target:
            break
        stride = max(1, len(bucket) // per_bucket)
        for e in bucket[::stride][:per_bucket]:
            add(e, f"stratified:{_bucket(e)}")

    # deterministic output order: reason then entryId
    return [_row(by_key[eid], reason)
            for eid, reason in sorted(chosen.items(), key=lambda kv: (kv[1], kv[0]))]


def write_sampling_package(edition_dir: Path, entries: list[HmtEntry],
                           report: VerificationReport, target: int = 150) -> int:
    rows = build_sampling_package(entries, report, target)
    (edition_dir / "sampling_package.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_REVIEW_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    (edition_dir / "sampling_package.csv").write_text(buf.getvalue())
    return len(rows)
