"""M2 compiler tests — parser edge cases + full-compile DoD.

Runs against the committed eCFR snapshot (`fixtures/source/`); skips cleanly if
source hasn't been fetched. The edge-case tests pin the behaviors that were
genuine bugs during the build (continuation forward-fill, Forbidden detection,
cross-reference exclusion, identity-bearing italic PSN).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PART172 = REPO / "fixtures" / "source" / "ecfr-title49-2026-07-01-part172.xml"

pytestmark = pytest.mark.skipif(not PART172.exists(), reason="eCFR source snapshot not fetched")


@pytest.fixture(scope="module")
def entries():
    from compiler.normalize import normalize_all
    from compiler.parse_ecfr import load_part, parse_hmt
    return normalize_all(parse_hmt(load_part(PART172)))


def _find(entries, idn, pg=None):
    return [e for e in entries if e.identification_number == idn and (pg is None or e.packing_group == pg)]


def test_continuation_forward_fill_multi_pg(entries):
    """UN1993 anchor (PG I) + continuations (PG II, III) share identity, differ per-PG."""
    un1993 = sorted(_find(entries, "UN1993"), key=lambda e: e.packing_group)
    pgs = {e.packing_group for e in un1993}
    assert {"I", "II", "III"} <= pgs
    for e in un1993:
        assert e.proper_shipping_name == "Flammable liquids, n.o.s."  # inherited
        assert e.hazard_class == "3"                                   # inherited
    # per-PG columns really differ (9A: 1/5/60 L)
    by_pg = {e.packing_group: e for e in un1993}
    assert by_pg["I"].quantity_limits.passenger_aircraft_rail.quantity == 1.0
    assert by_pg["III"].quantity_limits.passenger_aircraft_rail.quantity == 60.0


def test_forbidden_entries_detected(entries):
    """Forbidden rows (blank ID, present PSN) are entries, not continuations."""
    forb = [e for e in entries if e.forbidden]
    assert len(forb) > 100
    assert all(e.hazard_class is None for e in forb)
    assert all(e.proper_shipping_name for e in forb)  # names preserved (D-0010)


def test_cross_references_excluded(entries):
    """'X, see Y' index rows (no class, no ID) are not emitted as entries."""
    assert not any("see" in e.proper_shipping_name.lower() and not e.hazard_class
                   and not e.identification_number and not e.forbidden for e in entries)


def test_identity_bearing_italic_psn_kept(entries):
    """UN3512 inhalation hazard zones A–D are 4 distinct entries (italic qualifier)."""
    un3512 = _find(entries, "UN3512")
    zones = {e.proper_shipping_name for e in un3512}
    assert len([z for z in zones if "Inhalation hazard zone" in z]) >= 4


def test_isopropanol_full_psn(entries):
    e = _find(entries, "UN1219", "II")[0]
    assert e.proper_shipping_name == "Isopropanol or Isopropyl alcohol"
    assert e.quantity_limits.passenger_aircraft_rail.unit == "l"


def test_entry_ids_unique(entries):
    ids = [e.entry_id for e in entries]
    assert len(ids) == len(set(ids))


def test_full_compile_passes_and_emits_bundle(tmp_path):
    """M2 DoD: layers 1 & 3 green on a full compile; bundle loads+validates <10s."""
    from compiler.compile import compile_edition
    from compiler.schema import HmtEntry

    t0 = time.perf_counter()
    edition_dir, report = compile_edition("2026-07-01", out_dir=tmp_path)
    elapsed = time.perf_counter() - t0

    assert report.ok, [f"{i.code}:{i.message}" for i in report.blocking[:10]]
    assert elapsed < 10.0
    assert 3000 < report.coverage["totalEntries"] < 4000

    # bundle shape + reload
    import json
    manifest = json.loads((edition_dir / "manifest.json").read_text())
    assert set(manifest["tables"]) >= {"hmt_entries", "segregation_matrix", "special_provisions"}
    reloaded = [HmtEntry.model_validate(r)
                for r in json.loads((edition_dir / "hmt_entries.json").read_text())]
    assert len(reloaded) == report.coverage["totalEntries"]
    # sampling package emitted for layer-4 review
    assert (edition_dir / "sampling_package.csv").exists()
    assert report.coverage["samplingPackageEntries"] >= 100

    # §172.102 SPs + §172.101 appendices ingested
    assert manifest["tables"]["special_provisions"]["recordCount"] > 300
    assert manifest["tables"]["appendix_a_hazardous_substances"]["recordCount"] > 1000
    assert manifest["tables"]["appendix_b_marine_pollutants"]["recordCount"] > 100


def test_special_provision_triage(entries):
    """Every HMT-referenced SP gets a record; tank/IBC codes are parcel-suppressed."""
    from compiler.parse_ecfr import load_part, parse_hmt
    from compiler.parse_sp import affects_parcel, build_sp_records, parse_sp_definitions

    root = load_part(PART172)
    referenced = set()
    for e in entries:
        referenced.update(e.special_provisions)
    records = build_sp_records(referenced, parse_sp_definitions(root))
    codes = {r["spCode"] for r in records}
    assert referenced <= codes  # every referenced code has a record
    # prefix-based parcel triage
    assert affects_parcel("N34") is True      # non-bulk → may affect parcels
    assert affects_parcel("IB2") is False     # IBC → suppressed
    assert affects_parcel("T4") is False      # portable tank → suppressed
    assert affects_parcel("TP1") is False
    assert affects_parcel("150") is True      # numeric multimodal
