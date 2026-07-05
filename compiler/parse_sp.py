"""§172.102 special-provisions parser (reference-data-schema §7).

Each SP code gets a record: verbatim text (where found in §172.102), a category
+ parcel-relevance triage derived from its letter prefix (§172.102(b) code
rules), and `encodingStatus: not_encoded` (encoding into evaluable rules is M3).
Being loud about gaps: a code referenced by the HMT but with no definition text
found is still emitted, flagged `textVerbatim: null`.

Prefix rules (§172.102(b)):
  numbers-only → multimodal;  A → aircraft-only;  B → bulk-only;
  IB/IP → IBC;  N → non-bulk;  T → portable-tank;  TP → portable-tank special;
  W → water/other.
Parcel relevance: IB*, IP*, T*, TP*, B* govern IBC/portable-tank/bulk transport
and are irrelevant to parcel validation (affectsParcelValidation=False,
suppressed from warnings); everything else may affect parcels (True).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

# leading SP code: letters (≤3) + digits, or digits only (e.g. A1, IB2, TP13, 136)
_SP_LEADING = re.compile(r"^([A-Z]{1,3}\d{1,3}|\d{1,3})(?=\s|$)")
_NON_PARCEL_PREFIXES = ("IB", "IP", "TP", "T", "B")


def _prefix(code: str) -> str:
    m = re.match(r"^([A-Z]{1,3})", code)
    return m.group(1) if m else ""


def sp_category(code: str) -> str:
    p = _prefix(code)
    return {
        "": "multimodal", "A": "aircraft_only", "B": "bulk_only",
        "IB": "ibc_authorization", "IP": "ibc_packaging", "N": "non_bulk",
        "T": "portable_tank", "TP": "portable_tank_special", "W": "water_only",
        "H": "other", "R": "other", "AS": "other",
    }.get(p, "other")


def affects_parcel(code: str) -> bool:
    p = _prefix(code)
    # order matters: check 2-letter prefixes before 1-letter
    if code[:2] in ("IB", "IP", "TP"):
        return False
    if p in ("T", "B"):
        return False
    return True


def parse_sp_definitions(part172_root: ET.Element) -> dict[str, str]:
    """Scan §172.102 for `<code> <text>` paragraphs → {code: verbatim text}."""
    sp = next((d for d in part172_root.iter("DIV8") if d.get("N") == "172.102"), None)
    if sp is None:
        return {}
    out: dict[str, str] = {}
    for el in sp.iter():
        if el.tag not in ("P", "FP", "FP-1"):
            continue
        text = " ".join("".join(el.itertext()).split())
        m = _SP_LEADING.match(text)
        if not m:
            continue
        code = m.group(1)
        body = text[m.end():].strip()
        # first definition wins; skip obviously-non-definition short fragments
        if code not in out and body:
            out[code] = text  # keep the full verbatim line incl. the leading code

    # IBC (IB/IP) and portable-tank (T) codes are defined in §172.102 tables,
    # keyed by the first column, not in paragraphs. Capture those too.
    for table in sp.findall(".//TABLE"):
        thead = table.find(".//THEAD")
        header0 = ""
        if thead is not None and thead.find("TR") is not None:
            header0 = " ".join("".join(thead.find("TR")[0].itertext()).split()).lower()
        if not any(k in header0 for k in ("code", "instruction")):
            continue
        tbody = table.find(".//TBODY")
        for tr in (tbody.findall("TR") if tbody is not None else []):
            cells = [" ".join("".join(c.itertext()).split()) for c in tr]
            if len(cells) < 2:
                continue
            code = cells[0].strip()
            if not _SP_LEADING.match(code):
                continue
            text = f"{code} " + " ".join(c for c in cells[1:] if c).strip()
            out.setdefault(code, text.strip())
    return out


def build_sp_records(referenced_codes: set[str],
                     definitions: dict[str, str]) -> list[dict]:
    """One record per code in (referenced ∪ defined), sorted for determinism."""
    codes = sorted(referenced_codes | set(definitions))
    records = []
    for code in codes:
        text = definitions.get(code)
        records.append({
            "spCode": code,
            "textVerbatim": text,
            "category": sp_category(code),
            "encodingStatus": "not_encoded",
            "encodedRuleRef": None,
            "affectsParcelValidation": affects_parcel(code),
            "citation": "49 CFR §172.102",
            "textFound": text is not None,
        })
    return records
