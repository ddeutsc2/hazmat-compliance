"""Edition compiler orchestrator (reference-data-schema §2, §10).

Pipeline: pinned source XML → parse (§172.101 HMT) → normalize → verify
(layers 1-3) → emit immutable edition bundle (per-table JSON + manifest with
per-table checksums + coverage). Layers 1 and 3 blocking; the compile refuses to
emit a bundle if either fails (fail-closed, NFR §6).

v1 scope note: the HMT table is fully compiled here. `special_provisions`,
`chemical_incompatibility`, `segregation_matrix`, `synonyms`, and appendices A/B
are authored/ingested in M3 and are emitted as empty-with-manifest placeholders
for now so the bundle shape is stable. Bulk-authorization thresholds and the
detailed §173 packaging rules are M3.

Usage:
    python -m compiler.compile --date 2026-07-01
    python -m compiler.compile --date 2026-07-01 --out data/editions
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from compiler.curated import (
    apply_form_overrides,
    apply_material_tags,
    build_packaging_stubs,
    build_synonyms,
    load_curated,
)
from compiler.normalize import normalize_all
from compiler.parse_appendix import parse_appendix_a, parse_appendix_b, parse_radionuclide_rq
from compiler.parse_ecfr import load_part, parse_hmt
from compiler.parse_sp import build_sp_records, parse_sp_definitions
from compiler.sampling import write_sampling_package
from compiler.schema import HmtEntry
from compiler.verify import VerificationReport, verify

REPO = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = REPO / "fixtures" / "source"
DEFAULT_OUT = REPO / "data" / "editions"
COMPILER_VERSION = "0.1.0"
ID_SCHEME_VERSION = 1


def _sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _load_smoke_entries() -> list[HmtEntry]:
    smoke_dir = REPO / "fixtures" / "smoke"
    if not smoke_dir.exists():
        return []
    out = []
    for p in sorted(smoke_dir.glob("*.json")):
        out.append(HmtEntry.model_validate(json.loads(p.read_text())))
    return out


def compile_edition(date: str, source_dir: Path = DEFAULT_SOURCE,
                    out_dir: Path = DEFAULT_OUT) -> tuple[Path, VerificationReport]:
    part172 = source_dir / f"ecfr-title49-{date}-part{172}.xml"
    if not part172.exists():
        raise FileNotFoundError(f"missing source snapshot: {part172} (run compiler.fetch_source)")

    # source-manifest provenance (single vs dual source)
    src_manifest_path = source_dir / "source_manifest.json"
    second_source = False
    src_provenance = {}
    if src_manifest_path.exists():
        sm = json.loads(src_manifest_path.read_text())
        src_provenance = {
            "sourceEcfrSnapshotDate": sm.get("sourceEcfrSnapshotDate"),
            "ecfrFiles": [f["file"] for f in sm["sources"]["ecfr"]["files"]],
        }
        second_source = sm["sources"].get("govinfo", {}).get("status") == "fetched"

    root = load_part(part172)
    cross_refs: list = []
    entries = normalize_all(parse_hmt(root, cross_references=cross_refs))

    # curated overlay merge (schema §10 note 2) BEFORE verification so tag/form
    # provenance is part of the verified artifact
    curated = load_curated()
    tag_counts = apply_material_tags(entries, curated["material_tag_rules"])
    forms_applied = apply_form_overrides(entries, curated["physical_form_overrides"])
    synonyms, syn_stats = build_synonyms(entries, cross_refs, curated["synonyms_seed"],
                                         curated.get("cas_numbers"))
    packaging_rules = curated["packaging_section_rules"] + \
        build_packaging_stubs(entries, curated["packaging_section_rules"])

    report = verify(entries, second_source_present=second_source,
                    smoke_entries=_load_smoke_entries())
    report.coverage["crossReferenceRows"] = len(cross_refs)
    report.coverage["materialTagCounts"] = tag_counts
    report.coverage["physicalFormOverridesApplied"] = forms_applied
    report.coverage.update(syn_stats)
    report.coverage["packagingRulesEncoded"] = sum(
        1 for r in packaging_rules if r["encodingStatus"] == "encoded")
    report.coverage["packagingRulesPartial"] = sum(
        1 for r in packaging_rules if r["encodingStatus"] == "partial")
    report.coverage["packagingRuleStubs"] = sum(
        1 for r in packaging_rules if r["encodingStatus"] == "not_encoded")
    report.coverage["segregationRecords"] = len(curated["segregation_matrix"])
    report.coverage["airTransportRules"] = len(curated["air_transport_rules"])
    report.coverage["airTable3Rows"] = sum(
        len(r.get("table3", [])) for r in curated["air_transport_rules"])

    # §172.102 special provisions (all codes referenced by the HMT ∪ all defined)
    referenced_sp: set[str] = set()
    for e in entries:
        referenced_sp.update(e.special_provisions)
    sp_definitions = parse_sp_definitions(root)
    sp_records = build_sp_records(referenced_sp, sp_definitions)
    report.coverage["specialProvisionsReferenced"] = len(referenced_sp)
    report.coverage["specialProvisionsWithText"] = sum(1 for r in sp_records if r["textFound"])
    report.coverage["specialProvisionsAffectingParcel"] = sum(1 for r in sp_records if r["affectsParcelValidation"])

    # §172.101 appendices A/B (supplemental, not_evaluated in v1)
    appendix_a = parse_appendix_a(root)
    radionuclide_rq = parse_radionuclide_rq(root)
    appendix_b = parse_appendix_b(root)
    report.coverage["appendixAHazardousSubstances"] = len(appendix_a)
    report.coverage["appendixBMarinePollutants"] = len(appendix_b)

    edition_id = f"49CFR-{date}"
    edition_dir = out_dir / edition_id
    edition_dir.mkdir(parents=True, exist_ok=True)

    # tables: HMT + SPs + appendices from source; authored/curated tables merged
    # from data/curated/ (M3); synonyms built from seeds + cross-refs + PSN alts.
    tables: dict[str, list] = {
        "hmt_entries": [e.model_dump(by_alias=True, exclude_none=True) for e in entries],
        "special_provisions": sp_records,
        "appendix_a_hazardous_substances": appendix_a,
        "appendix_a_radionuclide_rq": radionuclide_rq,
        "appendix_b_marine_pollutants": appendix_b,
        "packaging_section_rules": packaging_rules,
        "segregation_matrix": curated["segregation_matrix"],
        "segregation_matrix_meta": [curated["segregation_matrix_meta"]] if curated["segregation_matrix_meta"] else [],
        "class1_compatibility": [curated["class1_compatibility"]] if curated["class1_compatibility"] else [],
        "chemical_incompatibility": curated["chemical_incompatibility"],
        "synonyms": synonyms,
        "pg_assignment_criteria": curated["pg_assignment_criteria"],
        "air_transport_rules": curated["air_transport_rules"],
    }

    table_manifest = {}
    for name, records in tables.items():
        payload = json.dumps(records, indent=2, ensure_ascii=False).encode("utf-8")
        (edition_dir / f"{name}.json").write_bytes(payload)
        table_manifest[name] = {"recordCount": len(records), "sha256": _sha256_bytes(payload)}

    manifest = {
        "editionId": edition_id,
        "sourceEcfrSnapshotDate": date,
        "compilerVersion": COMPILER_VERSION,
        "idSchemeVersion": ID_SCHEME_VERSION,
        "sourceProvenance": src_provenance,
        "tables": table_manifest,
        "coverage": report.coverage,
        "verification": {
            "layer1Blocking": len([i for i in report.blocking if i.layer == 1]),
            "layer3Blocking": len([i for i in report.blocking if i.layer == 3]),
            "warnings": [f"L{i.layer}:{i.code}:{i.message}" for i in report.warnings[:50]],
            "singleSource": not second_source,
        },
        "reviewSignoff": {"reviewedBy": None, "reviewedAt": None, "note": "pending M2 layer-4 sampling + M1 smoke gate"},
    }
    (edition_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    # changelog placeholder (drift report generated vs prior edition in a later compile)
    (edition_dir / "changelog.json").write_text(json.dumps({"priorEdition": None, "changes": [], "summary": {}}, indent=2) + "\n")

    # layer-4 stratified sampling package for human review (brief M2 DoD)
    if report.ok:
        n = write_sampling_package(edition_dir, entries, report)
        report.coverage["samplingPackageEntries"] = n

    return edition_dir, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile a 49 CFR edition bundle from pinned source")
    ap.add_argument("--date", required=True, help="snapshot date, e.g. 2026-07-01")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)

    edition_dir, report = compile_edition(args.date, Path(args.source), Path(args.out))
    cov = report.coverage
    print(f"Compiled {cov['totalEntries']} HMT entries → {edition_dir}")
    print(f"  forbidden={cov['forbidden']}  null-PG={cov['nullPackingGroupNonForbidden']}  "
          f"indeterminate-form={cov['physicalFormIndeterminate']}  dup-natural-keys={cov['duplicateNaturalKeys']}")
    for w in report.warnings:
        print(f"  WARN  L{w.layer} {w.code}: {w.message}")
    if not report.ok:
        print(f"\nFAILED: {len(report.blocking)} blocking issue(s):")
        for i in report.blocking[:20]:
            print(f"  BLOCK L{i.layer} {i.code} [{i.entry_id}]: {i.message}")
        return 1
    print("\nLayers 1 & 3: PASS (fail-closed gate satisfied)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
