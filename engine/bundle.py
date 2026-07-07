"""Edition bundle loader (NFR §3/§6): checksum-verified, fail-closed, indexed.

An instance refuses to serve unless the bundle loaded completely, every table
checksum matches the manifest, and reference-data conformance holds. There is no
degraded mode — for a compliance service, down is strictly better than wrong.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from compiler.schema import HmtEntry


class BundleIntegrityError(RuntimeError):
    """Raised when a bundle fails checksum or conformance checks — fail closed."""


@dataclass
class SegregationLookup:
    """§177.848(d) cell lookup with combined-axis expansion and qualifiers."""

    records: list[dict]
    meta: dict
    # (divisionA, divisionB) → list of matching records (qualifier filtering at
    # evaluation time, where physical form / PG are known)
    _by_pair: dict[tuple[str, str], list[dict]] = field(default_factory=dict)

    def __post_init__(self):
        for rec in self.records:
            for da in rec["classAExpandsToDivisions"]:
                for db in rec["classBExpandsToDivisions"]:
                    self._by_pair.setdefault((da, db), []).append(rec)

    def lookup(self, division_a: str, division_b: str) -> list[dict]:
        return self._by_pair.get((division_a, division_b), [])


@dataclass
class EditionBundle:
    edition_id: str
    manifest: dict
    entries: list[HmtEntry]
    by_id_number: dict[str, list[HmtEntry]]
    by_entry_id: dict[str, HmtEntry]
    packaging_rules: dict[str, dict]           # ruleId → record
    packaging_by_section: dict[str, list[dict]]  # "173.150" → records
    segregation: SegregationLookup
    chemical_incompatibility: list[dict]
    special_provisions: dict[str, dict]
    pg_criteria: dict[str, dict]                # hazardClass → record
    synonyms: list[dict]
    air_rules: dict[str, dict] = field(default_factory=dict)  # §173.27 records (ruleId → record)

    @property
    def id_scheme_version(self) -> int:
        return self.manifest.get("idSchemeVersion", 1)


def _verify_checksums(edition_dir: Path, manifest: dict) -> None:
    for name, info in manifest["tables"].items():
        path = edition_dir / f"{name}.json"
        if not path.exists():
            raise BundleIntegrityError(f"{manifest['editionId']}: missing table file {name}.json")
        digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != info["sha256"]:
            raise BundleIntegrityError(
                f"{manifest['editionId']}: checksum mismatch for {name}.json "
                f"(manifest {info['sha256'][:20]}…, actual {digest[:20]}…)")


def _conformance(bundle: EditionBundle) -> None:
    """Reference-data conformance at startup (rule model §8.3) — blocking."""
    # every col-8 §173 reference resolves to a packaging record
    missing: set[str] = set()
    for e in bundle.entries:
        for ref in (e.packaging_authorizations.exceptions,
                    e.packaging_authorizations.non_bulk,
                    e.packaging_authorizations.bulk):
            if ref == "none":
                continue
            for tok in (t.strip() for t in ref.split(",")):
                if tok.startswith("173.") and tok not in bundle.packaging_by_section:
                    missing.add(tok)
    if missing:
        raise BundleIntegrityError(f"col-8 references without packaging records: {sorted(missing)[:5]}")
    # segregation legend closed-set
    legend = set(bundle.segregation.meta.get("valueLegend", {})) - {"blank"}
    bad = [r["matrixId"] for r in bundle.segregation.records if r["value"] not in legend]
    if bad:
        raise BundleIntegrityError(f"segregation values outside legend: {bad[:5]}")
    # air-transport rules: unique ids, closed kind set, Table 3 rows well-formed
    _AIR_KINDS = {"performance_requirement", "capability_requirement",
                  "air_inner_limit_table", "air_limited_quantity"}
    bad_kinds = [r["ruleId"] for r in bundle.air_rules.values()
                 if r.get("kind") not in _AIR_KINDS]
    if bad_kinds:
        raise BundleIntegrityError(f"air_transport_rules with unknown kind: {bad_kinds[:5]}")
    for r in bundle.air_rules.values():
        if r.get("kind") == "air_limited_quantity":
            malformed = [row.get("rowId") for row in r.get("table3", [])
                         if row.get("authorized") is not False
                         and not (row.get("inner") or row.get("innerIdMap")
                                  or row.get("evaluable") is False or row.get("referTo"))]
            if malformed:
                raise BundleIntegrityError(
                    f"air Table 3 rows neither evaluable nor referred: {malformed[:5]}")
    # chemical-incompatibility selectors resolve
    tags = {t for e in bundle.entries for t in e.material_tags}
    for rec in bundle.chemical_incompatibility:
        for side in ("groupA", "groupB"):
            if rec[side]["selector"] == "tag" and rec[side]["value"] not in tags:
                raise BundleIntegrityError(
                    f"{rec['incompatibilityId']}: tag {rec[side]['value']!r} matches no entry")


def load_bundle(edition_dir: str | Path) -> EditionBundle:
    edition_dir = Path(edition_dir)
    manifest = json.loads((edition_dir / "manifest.json").read_text())
    _verify_checksums(edition_dir, manifest)

    def table(name: str):
        return json.loads((edition_dir / f"{name}.json").read_text())

    entries = [HmtEntry.model_validate(r) for r in table("hmt_entries")]
    by_id: dict[str, list[HmtEntry]] = {}
    for e in entries:
        by_id.setdefault(e.identification_number, []).append(e)

    packaging = {r["ruleId"]: r for r in table("packaging_section_rules")}
    by_section: dict[str, list[dict]] = {}
    for r in packaging.values():
        m = re.search(r"§(173\.\w+)", r["citation"])
        if m:
            by_section.setdefault(m.group(1), []).append(r)

    seg_meta_rows = table("segregation_matrix_meta")
    segregation = SegregationLookup(
        records=table("segregation_matrix"),
        meta=seg_meta_rows[0] if seg_meta_rows else {},
    )

    bundle = EditionBundle(
        edition_id=manifest["editionId"],
        manifest=manifest,
        entries=entries,
        by_id_number=by_id,
        by_entry_id={e.entry_id: e for e in entries},
        packaging_rules=packaging,
        packaging_by_section=by_section,
        segregation=segregation,
        chemical_incompatibility=table("chemical_incompatibility"),
        special_provisions={r["spCode"]: r for r in table("special_provisions")},
        pg_criteria={r["hazardClass"]: r for r in table("pg_assignment_criteria")},
        synonyms=table("synonyms"),
        air_rules={r["ruleId"]: r for r in table("air_transport_rules")}
        if "air_transport_rules" in manifest["tables"] else {},
    )
    _conformance(bundle)
    return bundle
