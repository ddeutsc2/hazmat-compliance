"""M3 reference-data conformance checks (DoD: conformance passes; every record
carries citation + encodingStatus).

Runs against the curated sources in ``data/curated/`` and a full compile, so a
bad authored record fails CI before any engine consumes it. These same checks
conceptually run at engine startup (fail-closed, NFR §6) once M4 lands.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
CURATED = REPO / "data" / "curated"
PART172 = REPO / "fixtures" / "source" / "ecfr-title49-2026-07-01-part172.xml"

pytestmark = pytest.mark.skipif(not PART172.exists(), reason="source snapshot not fetched")


def _load(name):
    return json.loads((CURATED / name).read_text())


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    from compiler.compile import compile_edition
    out = tmp_path_factory.mktemp("edition")
    edition_dir, report = compile_edition("2026-07-01", out_dir=out)
    assert report.ok
    return edition_dir


# --- DoD: citation + encodingStatus on every authored record ------------------

AUTHORED_FILES = [
    "segregation_matrix.json",
    "packaging_section_rules.json",
    "pg_assignment_criteria.json",
    "chemical_incompatibility.json",
    "material_tag_rules.json",
    "physical_form_overrides.json",
]


@pytest.mark.parametrize("filename", AUTHORED_FILES)
def test_every_authored_record_carries_citation_and_encoding_status(filename):
    records = _load(filename)
    assert records, f"{filename} is empty"
    for r in records:
        assert r.get("citation"), f"{filename}: record {r.get('ruleId') or r.get('matrixId') or r.get('tag') or '?'} missing citation"
        assert r.get("encodingStatus") in {"encoded", "partial", "not_encoded"}, \
            f"{filename}: bad encodingStatus {r.get('encodingStatus')!r}"


def test_synonym_seeds_carry_source_and_status():
    for s in _load("synonyms_seed.json"):
        assert s.get("source") == "curated"
        assert s.get("encodingStatus") == "encoded"
        assert s.get("target", {}).get("identificationNumber")


# --- segregation matrix --------------------------------------------------------

def test_segregation_matrix_symmetric_and_legend_valid():
    records = _load("segregation_matrix.json")
    meta = _load("segregation_matrix_meta.json")
    legend = set(meta["valueLegend"]) - {"blank"}
    cell = {}
    for r in records:
        assert r["value"] in legend, f"{r['matrixId']}: value {r['value']!r} not in legend"
        assert not r["meaning"].startswith("unrecognized"), r["matrixId"]
        cell[((r["classA"], r["classAQualifier"]), (r["classB"], r["classBQualifier"]))] = r["value"]
    asym = [(a, b) for (a, b), v in cell.items() if cell.get((b, a)) != v]
    assert not asym, f"asymmetric cells: {asym[:5]}"
    # spot-check known values against the printed table
    def get(a, aq, b, bq):
        return cell.get(((a, aq), (b, bq)))
    assert get("2.1", None, "1.1-1.2", None) == "X"
    assert get("4.3", None, "8", "liquids_only") == "O"   # real table (D-0013)
    assert get("3", None, "5.1", None) == "O"
    assert get("1.3", None, "1.4", None) == "*"


def test_segregation_lq_exemption_encoded_in_meta():
    meta = _load("segregation_matrix_meta.json")
    conds = {e["condition"] for e in meta["exemptions"]}
    assert "limited_quantity_relief_active" in conds  # §177.848(a) downgrade path


# --- packaging rules -----------------------------------------------------------

def test_lq_thresholds_are_si_and_match_regulation_text():
    rules = {r["ruleId"]: r for r in _load("packaging_section_rules.json")}
    lq3 = rules["psr_173_150_b_lq"]
    by_pg = {t["packingGroup"]: t for t in lq3["thresholds"]}
    assert by_pg["I"]["perInnerPackagingMax"] == {"quantity": 0.5, "unit": "l"}
    assert by_pg["II"]["perInnerPackagingMax"] == {"quantity": 1.0, "unit": "l"}
    assert by_pg["III"]["perInnerPackagingMax"] == {"quantity": 5.0, "unit": "l"}
    assert lq3["packageConstraints"]["grossWeightMax"] == {"quantity": 30, "unit": "kg"}
    eq = rules["psr_173_4_smallq"]
    liquid = next(t for t in eq["thresholds"] if t["form"] == "liquid" and "appliesToSubset" not in t)
    assert liquid["perInnerPackagingMax"] == {"quantity": 0.03, "unit": "l"}  # 30 mL
    assert eq["packageConstraints"]["grossWeightMax"] == {"quantity": 29, "unit": "kg"}


def test_every_hmt_col8_reference_resolves_to_a_packaging_record(compiled):
    """Schema §10.2 layer-1 invariant, made real by generated stubs."""
    entries = json.loads((compiled / "hmt_entries.json").read_text())
    rules = json.loads((compiled / "packaging_section_rules.json").read_text())
    covered = set()
    for r in rules:
        m = re.search(r"§173\.(\w+)", r["citation"])
        if m:
            covered.add(f"173.{m.group(1)}")
    missing = set()
    for e in entries:
        pa = e.get("packagingAuthorizations", {})
        for key in ("exceptions", "nonBulk", "bulk"):
            ref = pa.get(key, "none")
            if ref == "none":
                continue
            for tok in ref.split(","):
                tok = tok.strip()
                if tok.startswith("173.") and tok not in covered:
                    missing.add(tok)
    assert not missing, f"col-8 references without packaging records: {sorted(missing)[:10]}"


# --- chemical incompatibility + tags -------------------------------------------

def test_incompatibility_selectors_resolve_to_tagged_entries(compiled):
    entries = json.loads((compiled / "hmt_entries.json").read_text())
    tag_counts = {}
    for e in entries:
        for t in e.get("materialTags", []):
            tag_counts[t] = tag_counts.get(t, 0) + 1
    for rec in _load("chemical_incompatibility.json"):
        for side in ("groupA", "groupB"):
            sel = rec[side]
            assert sel["selector"] == "tag"
            assert tag_counts.get(sel["value"], 0) > 0, \
                f"{rec['incompatibilityId']}: tag {sel['value']!r} matches no HMT entry"


# --- pg criteria -----------------------------------------------------------------

def test_pg_criteria_class3_encoded_class8_partial():
    recs = {r["criteriaId"]: r for r in _load("pg_assignment_criteria.json")}
    c3 = recs["pgc_class3_173_121"]
    assert c3["encodingStatus"] == "encoded"
    assert set(c3["requiredHints"]) == {"flashPointCelsius", "initialBoilingPointCelsius"}
    pgs = {c["packingGroup"] for c in c3["criteria"]}
    assert pgs == {"I", "II", "III"}
    assert recs["pgc_class8_173_137"]["encodingStatus"] == "partial"


# --- synonyms --------------------------------------------------------------------

def test_synonyms_built_and_mostly_resolved(compiled):
    syn = json.loads((compiled / "synonyms.json").read_text())
    assert len(syn) > 1000
    xrefs = [s for s in syn if s["matchType"] == "hmt_cross_reference"]
    resolved = [s for s in xrefs if s["entryIds"]]
    assert len(resolved) / len(xrefs) > 0.7  # unresolved remainder is loud in coverage
    # curated seed sanity: bleach → UN1791 entries
    bleach = next(s for s in syn if s["term"] == "bleach")
    assert bleach["entryIds"], "bleach seed did not resolve"
    # alternate-name split: 'Isopropyl alcohol' resolves to the UN1219 entry
    alt = [s for s in syn if s["matchType"] == "psn_alternate_name" and s["termNormalized"] == "isopropyl alcohol"]
    assert alt and alt[0]["entryIds"] == ["hmt_un1219_pgii"]
