"""Drafting aid: transcribe §177.848(d) into `segregation_matrix.json` (+ meta).

M3 authored data, draft-then-verify workflow: this script machine-drafts the
transcription from the pinned Part 177 XML; the emitted JSON is the source-
controlled, human-reviewed artifact (David's cell-by-cell M3 checkpoint). Re-run
only against a new snapshot — the JSON, not this script, is what ships.

Faithfulness rules:
- One record per printed non-blank cell, exactly as rendered (row key, column
  key, value). The table is expected to be symmetric; the conformance test
  asserts it, so any real asymmetry is surfaced, never silently collapsed.
- Combined axis "1.1 and 1.2" is kept as one key `1.1-1.2` with
  `expandsToDivisions` listing both; the engine expands at load.
- Axis qualifiers ("gas Zone A/B", "liquids PG I Zone A", "liquids only") are
  captured on both axes.
- The §177.848(f) Class 1 compatibility-group table is transcribed as a sibling
  table with encodingStatus "not_encoded" (schema §5 — v1 emits not_evaluated
  warnings for multi-item Class 1 packages, never silence).

Run:  PYTHONPATH=. python data/curated/_draft_segregation.py
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SOURCE = REPO / "fixtures" / "source" / "ecfr-title49-2026-07-01-part177.xml"
OUT_DIR = Path(__file__).resolve().parent
CITATION_D = "49 CFR §177.848(d)"

# Axis definition, in printed order. (key, qualifier, expandsToDivisions)
AXIS = [
    ("1.1-1.2", None, ["1.1", "1.2"]),
    ("1.3", None, ["1.3"]),
    ("1.4", None, ["1.4"]),
    ("1.5", None, ["1.5"]),
    ("1.6", None, ["1.6"]),
    ("2.1", None, ["2.1"]),
    ("2.2", None, ["2.2"]),
    ("2.3", "gas_zone_a", ["2.3"]),
    ("2.3", "gas_zone_b", ["2.3"]),
    ("3", None, ["3"]),
    ("4.1", None, ["4.1"]),
    ("4.2", None, ["4.2"]),
    ("4.3", None, ["4.3"]),
    ("5.1", None, ["5.1"]),
    ("5.2", None, ["5.2"]),
    ("6.1", "liquids_pg_i_zone_a", ["6.1"]),
    ("7", None, ["7"]),
    ("8", "liquids_only", ["8"]),
]

MEANING = {
    "X": "may_not_be_loaded_transported_or_stored_together",       # (e)(2)
    "O": "may_not_be_loaded_together_unless_separated_per_848_e3",  # (e)(3)
    "*": "see_class_1_compatibility_table_848_f",                   # (e)(4)
}


def _cells(tr: ET.Element) -> list[str]:
    return [" ".join("".join(td.itertext()).split()) for td in tr]


def _slug(key: str, qual: str | None) -> str:
    s = key.replace(".", "_").replace("-", "_")
    return f"{s}_{qual}" if qual else s


def main() -> int:
    root = ET.parse(str(SOURCE)).getroot()
    sec = next(d for d in root.iter("DIV8") if d.get("N") == "177.848")
    seg_table, compat_table = sec.findall(".//TABLE")[:2]

    body_rows = seg_table.find(".//TBODY").findall("TR")
    assert len(body_rows) == len(AXIS), f"expected {len(AXIS)} rows, got {len(body_rows)}"

    records = []
    for row_axis, tr in zip(AXIS, body_rows):
        cells = _cells(tr)
        row_label, row_div, note = cells[0], cells[1], cells[2]
        values = cells[3:]
        assert len(values) == len(AXIS), f"row {row_div}: {len(values)} value cells"
        row_key, row_qual, row_expands = row_axis
        for col_axis, value in zip(AXIS, values):
            if not value.strip():
                continue  # (e)(1): blank = no restriction; no record
            col_key, col_qual, col_expands = col_axis
            rec = {
                "matrixId": f"seg_{_slug(row_key, row_qual)}_vs_{_slug(col_key, col_qual)}",
                "classA": row_key,
                "classAQualifier": row_qual,
                "classAExpandsToDivisions": row_expands,
                "classB": col_key,
                "classBQualifier": col_qual,
                "classBExpandsToDivisions": col_expands,
                "value": value.strip(),
                "meaning": MEANING.get(value.strip(), f"unrecognized_value_{value.strip()}"),
                "rowLabelPrinted": f"{row_label} {row_div}",
                "notes": [note] if note else [],
                "citation": CITATION_D,
                "packageLevelApplicable": True,
                "encodingStatus": "encoded",
            }
            records.append(rec)

    meta = {
        "citation": "49 CFR §177.848(a)-(e)",
        "appliesOnlyWhen": "package_must_be_labeled_or_placarded_per_part_172",  # (a)(1)
        "exemptions": [
            {
                "condition": "limited_quantity_relief_active",
                "citation": "49 CFR §177.848(a)(1) via §173.150(b) labeling exception",
                "effect": "matrix_not_applicable",
                "note": ("LQ packages are excepted from labeling; a package whose items all "
                         "have active LQ relief does not meet the (a)(1) applicability trigger."),
            }
        ],
        "valueLegend": {
            "X": MEANING["X"],
            "O": MEANING["O"],
            "*": MEANING["*"],
            "blank": "no_restriction",
        },
        "noteA": {
            "citation": "49 CFR §177.848(e)(5)",
            "text": ("Notwithstanding 'X', ammonium nitrate (UN1942) and ammonium nitrate "
                     "fertilizer may be loaded or stored with Division 1.1 or 1.5 materials."),
            "appliesToRows": ["1.1-1.2", "1.5", "5.1"],
            "encodingStatus": "not_encoded",
            "engineBehavior": "emit_not_evaluated_warning_when_note_A_pair_with_ammonium_nitrate_detected",
        },
        "subsidiaryHazardRule": {
            "citation": "49 CFR §177.848(e)(6)",
            "text": ("When a package bears a subsidiary hazard label, segregation appropriate "
                     "to the subsidiary hazard applies when more restrictive than the primary."),
            "encodingStatus": "encoded",
            "engineBehavior": "evaluate_pairs_over_primary_and_subsidiary_classes_take_most_restrictive",
        },
        "cyanideAcidRule": {
            "citation": "49 CFR §177.848(c)",
            "text": ("Cyanides, cyanide mixtures or solutions may not be stored, loaded and "
                     "transported with acids if a mixture would generate hydrogen cyanide."),
            "encodedVia": "chemical_incompatibility table (chem_acids_cyanides)",
        },
        "withinPackageSemantics": {
            "X": "blocking_violation",
            "O": ("blocking_violation_at_package_level — the (e)(3) separation requirement "
                  "cannot be satisfied within a single outer packaging (schema §5)"),
            "*": "not_evaluated_warning (Class 1 compatibility groups deferred in v1)",
        },
        "encodingStatus": "encoded",
    }

    # §177.848(f) Class 1 compatibility table — stored, not encoded (v1)
    compat_rows = []
    thead = compat_table.find(".//THEAD")
    col_groups = [c for c in _cells(thead.find("TR"))[1:]]
    for tr in compat_table.find(".//TBODY").findall("TR"):
        cells = _cells(tr)
        compat_rows.append({"group": cells[0], "cells": dict(zip(col_groups, cells[1:]))})
    class1 = {
        "citation": "49 CFR §177.848(f)-(g)",
        "encodingStatus": "not_encoded",
        "engineBehavior": ("any multi-item package containing Class 1 yields not_evaluated "
                           "warnings (schema §5) — never silence"),
        "compatibilityGroups": col_groups,
        "table": compat_rows,
    }

    (OUT_DIR / "segregation_matrix.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    (OUT_DIR / "segregation_matrix_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    (OUT_DIR / "class1_compatibility.json").write_text(
        json.dumps(class1, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(records)} segregation records + meta + class1 table to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
