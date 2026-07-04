"""Fetch pinned 49 CFR source XML snapshots into ``fixtures/source/``.

This is a **deliberate, reviewed act** that begins a new edition
(reference-data-schema §10) — it is NOT run at test or compile time and makes the
only network calls in the project. It pulls each requested Part of Title 49 from
the public eCFR versioner API, validates that each response is well-formed XML,
writes one file per Part, and records a provenance manifest
(``source_manifest.json``) with per-file SHA-256 + retrieval metadata so a later
compile can verify its inputs match their pins.

Usage:
    python -m compiler.fetch_source --date 2026-07-01 --parts 170-180
    python -m compiler.fetch_source --date 2026-07-01 --parts 172,173 --out fixtures/source

The eCFR ``?part=NNN`` scoping keeps each download to single-digit MB (the whole
subchapter is ~10-15 MB) versus the full-title XML. Parts that don't exist for
the given date (e.g. a reserved Part) are reported and skipped, not fatal.

Note on verification layer 2: the design's dual-source cross-check
(reference-data-schema §10.2) wants a second, independent rendering (govinfo bulk
XML). This script fetches the eCFR source only; the manifest marks govinfo as
pending. See DECISIONS D-0009.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ECFR_URL = "https://www.ecfr.gov/api/versioner/v1/full/{date}/title-49.xml?part={part}"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "fixtures" / "source"
USER_AGENT = "hazmat-engine-source-fetch/0.1 (+compiler.fetch_source; one-time CFR snapshot)"


def parse_parts(spec: str) -> list[int]:
    """Parse "170-180" and/or "171,172,175" into a sorted unique int list."""
    parts: set[int] = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, hi = chunk.split("-", 1)
            parts.update(range(int(lo), int(hi) + 1))
        else:
            parts.add(int(chunk))
    return sorted(parts)


def fetch(url: str, timeout: float, retries: int = 2) -> bytes:
    """GET url with a UA header; retry a couple times on transient errors."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
                return resp.read()
        except urllib.error.HTTPError as exc:
            # 404 = part genuinely absent for this date; don't retry.
            if exc.code == 404:
                raise
            last_exc = exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_exc = exc
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def sha256_hex(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch 49 CFR source XML into fixtures/source/")
    ap.add_argument("--date", required=True, help="eCFR point-in-time date, e.g. 2026-07-01")
    ap.add_argument("--parts", default="170-180", help='Parts, e.g. "170-180" or "172,173"')
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output directory")
    ap.add_argument("--timeout", type=float, default=120.0, help="per-request timeout (s)")
    ap.add_argument("--delay", type=float, default=0.5, help="delay between requests (s)")
    args = ap.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    parts = parse_parts(args.parts)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    print(f"Fetching Title 49 parts {parts} @ {args.date} → {out_dir}")
    files: list[dict] = []
    missing: list[int] = []
    errored: list[int] = []

    for i, part in enumerate(parts):
        url = ECFR_URL.format(date=args.date, part=part)
        try:
            data = fetch(url, timeout=args.timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                print(f"  part {part}: 404 (no such part for {args.date}) — skipped")
                missing.append(part)
            else:
                print(f"  part {part}: HTTP {exc.code} {exc.reason} — skipped")
                errored.append(part)
            continue
        except Exception as exc:  # noqa: BLE001 — report and continue
            print(f"  part {part}: fetch failed ({exc!r}) — skipped")
            errored.append(part)
            continue

        # validate well-formed XML and that it's the expected Part
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            print(f"  part {part}: response is not well-formed XML ({exc}) — skipped")
            errored.append(part)
            continue
        if root.get("N") != str(part):
            print(f"  part {part}: unexpected root N={root.get('N')!r} — skipped")
            errored.append(part)
            continue

        fname = f"ecfr-title49-{args.date}-part{part}.xml"
        (out_dir / fname).write_bytes(data)
        digest = sha256_hex(data)
        files.append({
            "part": part,
            "file": fname,
            "url": url,
            "retrievedAt": now,
            "sha256": digest,
            "bytes": len(data),
        })
        print(f"  part {part}: {len(data):>9,} bytes  {digest[:23]}…  → {fname}")
        if i < len(parts) - 1:
            time.sleep(args.delay)

    if not files:
        print("ERROR: no parts fetched successfully.", file=sys.stderr)
        return 1

    manifest = {
        "editionId": f"49CFR-{args.date}",
        "sourceEcfrSnapshotDate": args.date,
        "generatedAt": now,
        "generator": "compiler.fetch_source",
        "sources": {
            "ecfr": {
                "apiBase": "https://www.ecfr.gov/api/versioner/v1/full",
                "title": 49,
                "scope": f"parts {args.parts}",
                "files": files,
            },
            "govinfo": {
                "status": "not_fetched",
                "note": (
                    "Second independent source for verification layer 2 (dual-source "
                    "cross-check, reference-data-schema §10.2). Per DECISIONS D-0009, v1 "
                    "compiles single-source (eCFR) and layer 2 is warning-only; supplying a "
                    "govinfo snapshot later upgrades layer 2 to the designed blocking gate."
                ),
            },
        },
        "partsRequested": parts,
        "partsFetched": [f["part"] for f in files],
        "partsMissing": missing,
        "partsErrored": errored,
        "totalBytes": sum(f["bytes"] for f in files),
    }
    manifest_path = out_dir / "source_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    print(
        f"\nWrote {len(files)} file(s), {manifest['totalBytes']:,} bytes total.\n"
        f"Manifest: {manifest_path}\n"
        f"Fetched parts: {manifest['partsFetched']}"
        + (f"  missing: {missing}" if missing else "")
        + (f"  errored: {errored}" if errored else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
