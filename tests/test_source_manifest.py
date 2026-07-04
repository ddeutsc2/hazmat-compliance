"""Guard: committed source snapshots match their recorded pins.

Reproducibility is a hard requirement (reference-data-schema §10): a compile must
be able to trust that ``fixtures/source/*.xml`` are exactly the bytes recorded in
``source_manifest.json``. This test (no network) re-hashes each committed file
and compares to the manifest. Skips cleanly when no source has been fetched yet.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

SOURCE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "source"
MANIFEST = SOURCE_DIR / "source_manifest.json"


@pytest.mark.skipif(not MANIFEST.exists(), reason="no source snapshots fetched yet")
def test_source_files_match_manifest_checksums():
    manifest = json.loads(MANIFEST.read_text())
    files = manifest["sources"]["ecfr"]["files"]
    assert files, "manifest lists no eCFR source files"
    for entry in files:
        path = SOURCE_DIR / entry["file"]
        assert path.exists(), f"manifest references missing file {entry['file']}"
        actual = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == entry["sha256"], (
            f"{entry['file']} checksum drift: manifest {entry['sha256']} != actual {actual}"
        )
        assert path.stat().st_size == entry["bytes"], f"{entry['file']} size drift"
