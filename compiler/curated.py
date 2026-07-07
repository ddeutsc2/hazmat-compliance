"""Curated-overlay merge (reference-data-schema §10 pipeline note 2).

Loads the source-controlled authored tables from ``data/curated/`` and merges
them into the edition bundle at compile time:

- applies ``material_tag_rules`` to HMT entries (populates ``materialTags`` with
  psn_pattern provenance) — the selectors `chemical_incompatibility` needs;
- applies ``physical_form_overrides`` (provenance → ``curated``);
- builds the ``synonyms`` table from three sources: curated seeds, the HMT's own
  index cross-reference rows ("Accellerene, *see* p-Nitrosodimethylaniline" —
  the table's real synonym corpus), and roman " or " alternate names split from
  PSNs ("Isopropanol or Isopropyl alcohol" → both names);
- generates ``not_encoded`` stub records for every §173 section referenced by
  HMT columns 8A/8B/8C that has no authored packaging rule — satisfying the
  layer-1 invariant that every col-8 reference resolves to a record, loudly.

Unresolvable curated targets (a seed synonym pointing at an ID not in this
edition) are kept with empty ``entryIds`` and surfaced in coverage — never
silently dropped.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from compiler.parse_ecfr import RawHmtRow
from compiler.schema import HmtEntry

CURATED_DIR = Path(__file__).resolve().parent.parent / "data" / "curated"

# connectors/qualifier fragments that are italic in PSNs but are not synonyms
_ITALIC_STOPLIST = {"or", "and", "see", "etc", "etc."}

# generic single words that appear as " or "-split PSN fragments but carry no
# identity ("Nicotine hydrochloride, liquid or solution" → "solution" is NOT an
# alternate name of nicotine hydrochloride)
_GENERIC_ALTERNATES = {
    "solution", "solutions", "liquid", "liquids", "solid", "solids", "mixture",
    "mixtures", "stabilized", "solution stabilized", "in solution", "dry",
    "compressed", "wet", "gas", "powder",
}


def _load(name: str):
    path = CURATED_DIR / name
    if not path.exists():
        return []
    return json.loads(path.read_text())


def load_curated() -> dict:
    return {
        "segregation_matrix": _load("segregation_matrix.json"),
        "segregation_matrix_meta": _load("segregation_matrix_meta.json"),
        "class1_compatibility": _load("class1_compatibility.json"),
        "packaging_section_rules": _load("packaging_section_rules.json"),
        "pg_assignment_criteria": _load("pg_assignment_criteria.json"),
        "chemical_incompatibility": _load("chemical_incompatibility.json"),
        "material_tag_rules": _load("material_tag_rules.json"),
        "physical_form_overrides": _load("physical_form_overrides.json"),
        "synonyms_seed": _load("synonyms_seed.json"),
        "cas_numbers": _load("cas_numbers.json"),
        "air_transport_rules": _load("air_transport_rules.json"),
    }


def apply_material_tags(entries: list[HmtEntry], tag_rules: list[dict]) -> dict[str, int]:
    """Populate entry.material_tags from psn-pattern rules. Returns tag→count."""
    compiled = [(r["tag"], re.compile(r["match"]["psnRegex"], re.IGNORECASE)) for r in tag_rules]
    counts: dict[str, int] = {}
    for e in entries:
        for tag, rx in compiled:
            if rx.search(e.proper_shipping_name) and tag not in e.material_tags:
                e.material_tags.append(tag)
                counts[tag] = counts.get(tag, 0) + 1
    return counts


def apply_form_overrides(entries: list[HmtEntry], overrides: list[dict]) -> int:
    applied = 0
    for ov in overrides:
        for e in entries:
            if e.identification_number == ov["identificationNumber"] and \
                    ov.get("psnContains", "") in e.proper_shipping_name:
                e.physical_form = ov["physicalForm"]
                e.physical_form_provenance = "curated"
                applied += 1
    return applied


def build_synonyms(entries: list[HmtEntry], cross_refs: list[RawHmtRow],
                   seeds: list[dict], cas_numbers: list[dict] | None = None) -> tuple[list[dict], dict]:
    """Synonyms table: seeds + CAS map + cross-reference rows + PSN alternates."""
    by_id: dict[str, list[HmtEntry]] = {}
    by_psn: dict[str, list[HmtEntry]] = {}
    for e in entries:
        by_id.setdefault(e.identification_number, []).append(e)
        by_psn.setdefault(e.proper_shipping_name.lower(), []).append(e)

    records: list[dict] = []
    unresolved = 0

    def norm(t: str) -> str:
        return " ".join(t.lower().split())

    # 1) curated seeds → resolve identificationNumber to entryIds
    for s in seeds:
        target_id = s["target"]["identificationNumber"]
        ids = [e.entry_id for e in by_id.get(target_id, [])]
        if not ids:
            unresolved += 1
        records.append({
            "term": s["term"], "termNormalized": norm(s["term"]),
            "matchType": s["matchType"], "entryIds": ids,
            "weight": s["weight"], "source": "curated_seed",
            "citation": s.get("notes", "curated seed synonym"),
        })

    # punctuation-insensitive PSN key ("Sludge, acid" ≈ "Sludge acid")
    def psn_key(t: str) -> str:
        return " ".join(re.sub(r"[,.]", " ", t.lower()).split())

    by_psn_loose: dict[str, list[HmtEntry]] = {}
    for e in entries:
        by_psn_loose.setdefault(psn_key(e.proper_shipping_name), []).append(e)

    # 1b) curated CAS numbers → matchType cas_number (E2 evidence tier)
    for c in (cas_numbers or []):
        target_id = c["target"]["identificationNumber"]
        ids = [e.entry_id for e in by_id.get(target_id, [])]
        if not ids:
            unresolved += 1
        records.append({
            "term": c["cas"], "termNormalized": norm(c["cas"]),
            "matchType": "cas_number", "entryIds": ids,
            "weight": 0.95, "source": "curated_cas",
            "citation": c.get("substance", ""),
        })

    # 2) HMT index cross-references: italic lead = the synonym term, roman
    #    remainder = the referent PSN ("Accellerene, see p-Nitrosodimethylaniline")
    xref_resolved = 0
    for row in cross_refs:
        # term: text before ", see" (strip the see-connector however italicized)
        m = re.split(r",?\s*\bsee\b", row.psn, maxsplit=1, flags=re.IGNORECASE)
        if len(m) != 2:
            continue
        term, referent = m[0].strip(" ,"), m[1].strip(" ,.")
        # the index frequently writes "Batteries, wet etc" for a PSN family
        referent = re.sub(r",?\s*\betc\.?$", "", referent).strip(" ,")
        if not term or not referent:
            continue
        # resolve: exact → punctuation-loose exact → punctuation-loose prefix
        target = by_psn.get(referent.lower()) or by_psn_loose.get(psn_key(referent))
        if not target:
            rk = psn_key(referent)
            target = [e for e in entries if psn_key(e.proper_shipping_name).startswith(rk)]
        ids = sorted({e.entry_id for e in target})
        if ids:
            xref_resolved += 1
        else:
            unresolved += 1
        records.append({
            "term": term, "termNormalized": norm(term),
            "matchType": "hmt_cross_reference", "entryIds": ids,
            "weight": 0.9, "source": "172.101_table_cross_reference",
            "referentPsn": referent,
        })

    # 3) roman " or " alternate names within one PSN
    for e in entries:
        parts = [p.strip(" ,") for p in re.split(r"\bor\b", e.proper_shipping_name)
                 if p.strip(" ,") and norm(p) not in _ITALIC_STOPLIST]
        if len(parts) < 2:
            continue
        for p in parts:
            key = norm(p)
            if key == norm(e.proper_shipping_name) or key in _GENERIC_ALTERNATES:
                continue
            records.append({
                "term": p, "termNormalized": key,
                "matchType": "psn_alternate_name", "entryIds": [e.entry_id],
                "weight": 0.95, "source": "172.101_psn_alternates",
            })

    stats = {
        "synonymsTotal": len(records),
        "crossReferencesResolved": xref_resolved,
        "synonymTargetsUnresolved": unresolved,
    }
    return records, stats


def build_packaging_stubs(entries: list[HmtEntry], authored: list[dict]) -> list[dict]:
    """A not_encoded stub for every referenced §173 section without an authored rule."""
    covered: set[str] = set()
    for rule in authored:
        m = re.search(r"§173\.(\w+)", rule["citation"])
        if m:
            covered.add(f"173.{m.group(1)}")
    referenced: set[str] = set()
    for e in entries:
        for ref in (e.packaging_authorizations.exceptions,
                    e.packaging_authorizations.non_bulk,
                    e.packaging_authorizations.bulk):
            if ref == "none":
                continue
            for tok in ref.split(","):
                tok = tok.strip()
                if tok.startswith("173."):
                    referenced.add(tok)
    stubs = []
    for section in sorted(referenced - covered):
        stubs.append({
            "ruleId": f"psr_{section.replace('.', '_')}_stub",
            "citation": f"49 CFR §{section}",
            "sectionKind": "unclassified_reference",
            "appliesTo": {},
            "reliefType": None,
            "thresholds": [],
            "encodingStatus": "not_encoded",
            "notes": "Referenced by HMT column 8; not encoded in v1. Engine emits PACKAGING_SECTION_NOT_EVALUATED for items whose evaluation depends on it.",
        })
    return stubs
