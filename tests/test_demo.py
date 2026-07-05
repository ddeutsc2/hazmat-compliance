"""M7 smoke: the demo flows run end-to-end without error (keeps the <10-minute
clean-clone DoD machine-checked), and the catalog is well-formed synthetic data.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
EDITION = REPO / "data" / "editions" / "49CFR-2026-07-01"

pytestmark = pytest.mark.skipif(not EDITION.exists(), reason="edition bundle not built")


def test_demo_flows_run_clean():
    proc = subprocess.run(
        [sys.executable, str(REPO / "demo" / "run_demo.py")],
        capture_output=True, text=True, timeout=120, cwd=REPO)
    assert proc.returncode == 0, proc.stderr[-2000:]
    out = proc.stdout
    for marker in ("FLOW 1", "FLOW 6", "matchStatus=matched",
                   "SEGREGATION_PROHIBITED", "declaration_conflict",
                   "FORBIDDEN_MATERIAL", "Demo complete"):
        assert marker in out, f"demo output missing {marker!r}"


def test_catalog_is_synthetic_and_covers_classes():
    catalog = json.loads((REPO / "demo" / "catalog.json").read_text())
    skus = catalog["skus"]
    assert len(skus) == 50
    assert all(s["sku"].startswith("DEMO-") for s in skus)  # synthetic only
    text = " ".join(s["description"].lower() for s in skus)
    # brief M7: flammables, corrosives, lithium, aerosols, a Forbidden entry,
    # a peroxide concentration family
    for needle in ("isopropyl", "acid", "lithium", "aerosol",
                   "acetyl acetone peroxide", "hydrogen peroxide"):
        assert needle in text
