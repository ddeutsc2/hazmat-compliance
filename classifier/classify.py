"""`POST /api/v1/hazmat/classify` — deterministic fuzzy matcher (matcher doc).

Pipeline (§3): normalize → deterministic extraction → candidate generation
(exact → synonym → token → trigram) → expansion (sibling PGs, D/I variants) →
evidence-tier scoring with bounded modifiers → concentration bands → PG
resolution → gating & assembly. Reproducible from (input, bundle,
matcherVersion) alone; no sampling, no external calls.

Posture (§1): proposes, never decides; explainable (every candidate carries
matchBasis); honest about uncertainty; a wrong confident answer is worse than
no answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from compiler.schema import HmtEntry
from engine.bundle import EditionBundle
from engine.classification_id import mint
from engine.versions import MATCHER_VERSION
from models import Candidate, ClassifyRequest, ClassifyResponse

from classifier import config as cfg
from classifier.indexes import ClassifierIndex, extract, normalize_text, tokens_of

_INDEX_CACHE: dict[str, ClassifierIndex] = {}


def _index(bundle: EditionBundle) -> ClassifierIndex:
    idx = _INDEX_CACHE.get(bundle.edition_id)
    if idx is None or idx.bundle is not bundle:
        idx = ClassifierIndex(bundle)
        _INDEX_CACHE[bundle.edition_id] = idx
    return idx


@dataclass
class Seed:
    entry: HmtEntry
    tier: int                    # 1..7 (E1..E7)
    base: float
    basis: list[str] = field(default_factory=list)
    forced_confirmation: bool = False
    modifiers: float = 0.0
    disambiguation: dict | None = None
    corrections: list[dict] | None = None
    not_regulated: bool = False

    @property
    def confidence(self) -> float:
        return max(0.0, min(1.0, round(self.base + self.modifiers, 4)))


def _seed(pool: dict[str, Seed], entry: HmtEntry, tier: int, base: float, basis: str):
    """Keep the strongest single evidence class per entry (not additive soup)."""
    existing = pool.get(entry.entry_id)
    if existing is None or tier < existing.tier or (tier == existing.tier and base > existing.base):
        merged_basis = ([*existing.basis] if existing else [])
        merged_basis.append(basis)
        pool[entry.entry_id] = Seed(entry=entry, tier=tier, base=base, basis=merged_basis)
    else:
        existing.basis.append(basis)


def _family_key(e: HmtEntry) -> tuple[str, ...]:
    """Concentration-band family: shared leading significant tokens."""
    toks = [t for t in tokens_of(e.proper_shipping_name) if t not in cfg.GENERIC_TOKENS]
    return tuple(toks[:2])


def _phrase_in(term_norm: str, desc_norm: str) -> bool:
    return re.search(rf"(?:^| ){re.escape(term_norm)}(?: |$)", desc_norm) is not None


def classify(request: ClassifyRequest, bundle: EditionBundle,
             matcher_version: str = MATCHER_VERSION) -> ClassifyResponse:
    idx = _index(bundle)
    desc = request.material_description or ""
    desc_norm = normalize_text(desc)
    desc_tokens = tokens_of(desc)
    ex = extract(desc, request.hints)
    declared = request.declared
    regime = (request.regime or "domestic").lower()

    # --- multi-material detection (§7, precision-first) -----------------------
    low = desc.lower()
    if any(re.search(rf"\b{cue}\b", low) for cue in cfg.KIT_CUES) or " + " in low:
        parts = [p.strip() for p in re.split(r"\+|,| and |:", low)
                 if p.strip() and not any(re.search(rf"\b{c}\b", p) for c in cfg.KIT_CUES)]
        component_candidates: list[Candidate] = []
        for part in parts[:4]:
            sub = classify(ClassifyRequest(material_description=part, regime=request.regime),
                           bundle, matcher_version)
            if sub.candidates:
                component_candidates.append(sub.candidates[0])
        return ClassifyResponse.model_validate({
            "candidates": [c.to_wire() for c in component_candidates],
            "matchStatus": "multi_material_suspected",
            "hmrEdition": bundle.edition_id,
            "matcherVersion": matcher_version,
        })

    pool: dict[str, Seed] = {}

    # --- E1: explicit UN/NA number in text, or declared hazmatId ---------------
    e1_numbers = list(ex.un_numbers)
    if declared and declared.hazmat_id:
        e1_numbers.append(declared.hazmat_id.upper())
    for num in e1_numbers:
        for e in bundle.by_id_number.get(num, []):
            src = "declared hazmatId" if declared and declared.hazmat_id and \
                num == declared.hazmat_id.upper() else "identification number in text"
            _seed(pool, e, 1, cfg.E1_UN_EXPLICIT, f"{src}: {num}")

    # --- E2: CAS exact ----------------------------------------------------------
    for cas in ex.cas_numbers:
        for syn in idx.by_synonym(normalize_text(cas)):
            if syn["matchType"] != "cas_number":
                continue
            for eid in syn["entryIds"]:
                _seed(pool, bundle.by_entry_id[eid], 2, cfg.E2_CAS_EXACT,
                      f"CAS {cas} exact match")

    # --- E3: exact PSN (description, or declared PSN) ---------------------------
    for e in idx.by_exact_psn(desc_norm):
        _seed(pool, e, 3, cfg.E3_PSN_EXACT, "exact proper shipping name match")
    if declared and declared.proper_shipping_name:
        for e in idx.by_exact_psn(normalize_text(declared.proper_shipping_name)):
            _seed(pool, e, 3, cfg.E3_PSN_EXACT, "declared properShippingName exact match")

    # --- E4/E5: synonym table (phrase containment on normalized text) -----------
    for term_norm, syns in idx.synonyms.items():
        if not term_norm or not _phrase_in(term_norm, desc_norm):
            continue
        for syn in syns:
            mt = syn["matchType"]
            if mt == "cas_number":
                continue
            if mt in ("hmt_cross_reference", "psn_alternate_name", "hmt_italicized_synonym"):
                tier, base = 4, cfg.E4_TABLE_SYNONYM
            elif mt == "token_alias":
                # weak curated hint ("peroxide"): fuzzy tier, seed's own weight,
                # never a confident answer on its own
                tier, base = 7, min(cfg.E7_FUZZY_CAP, float(syn.get("weight", 0.5)))
            else:
                tier, base = 5, cfg.E5_CURATED_NAME
            for eid in syn["entryIds"]:
                _seed(pool, bundle.by_entry_id[eid], tier, base,
                      f"synonym ({mt}): {syn['term']}")

    # --- banded-family base names: the concentration qualifier is not identity;
    # "hydrogen peroxide" in text seeds the whole band family (matcher §6)
    for base_norm, fam_entries in idx.band_base_names.items():
        if _phrase_in(base_norm, desc_norm):
            for e in fam_entries:
                _seed(pool, e, 6, cfg.E6_STRONG_TOKEN,
                      f"banded-family name match: '{base_norm}'")

    # --- E6/E7: token index ------------------------------------------------------
    significant = [t for t in desc_tokens if t not in cfg.GENERIC_TOKENS]
    if significant:
        for eid, matched_idf, total_idf in idx.token_candidates(desc_tokens):
            e = bundle.by_entry_id[eid]
            if total_idf <= 0:
                continue
            entry_sig = [t for t in idx.entry_tokens[eid] if t not in cfg.GENERIC_TOKENS]
            coverage = matched_idf / (total_idf + 1e-9)
            if coverage >= 0.999 and len(entry_sig) >= 2:
                _seed(pool, e, 6, cfg.E6_STRONG_TOKEN,
                      "token match: all significant PSN tokens present")
            elif coverage >= 0.999:
                # single-significant-token entries ("Cotton", "Acetone"): one
                # shared word is not a strong match — cap at fuzzy tier
                _seed(pool, e, 7, cfg.E7_FUZZY_CAP,
                      "single-token PSN overlap (capped at fuzzy tier)")
            elif coverage > 0.3:
                base = round(cfg.E7_FUZZY_CAP * min(1.0, coverage), 4)
                _seed(pool, e, 7, base,
                      f"partial token match ({coverage:.0%} of PSN token weight)")

    # --- E7: trigram fuzzy (catch-all for misspellings) --------------------------
    if len(pool) < 3:
        for eid, sim in idx.trigram_candidates(desc, cfg.TRIGRAM_FLOOR):
            e = bundle.by_entry_id[eid]
            _seed(pool, e, 7, min(cfg.E7_FUZZY_CAP, round(sim, 4)),
                  f"trigram similarity {sim:.2f} (fuzzy)")

    # --- expansion: sibling PG rows + D/I variants (§3.4) -------------------------
    for seed in list(pool.values()):
        e = seed.entry
        for sib in bundle.by_id_number.get(e.identification_number, []):
            if sib.entry_id in pool:
                continue
            if normalize_text(sib.proper_shipping_name) == normalize_text(e.proper_shipping_name):
                _seed(pool, sib, seed.tier, seed.base,
                      f"sibling row of {e.entry_id} (PG/regime variant)")

    # --- modifiers -----------------------------------------------------------------
    has_specific = any(s.tier <= 5 and not s.entry.is_nos for s in pool.values())
    tier_counts: dict[int, int] = {}
    for s in pool.values():
        tier_counts[s.tier] = tier_counts.get(s.tier, 0) + 1

    for s in pool.values():
        e = s.entry
        agreement = 0.0
        if ex.form_cue and e.physical_form != "indeterminate":
            if ex.form_cue == e.physical_form:
                agreement += 0.03
                s.basis.append(f"physical form '{ex.form_cue}' consistent with entry")
            else:
                s.modifiers += cfg.HINT_CONTRADICTION
                s.forced_confirmation = True
                s.basis.append(f"hint contradiction: form cue '{ex.form_cue}' vs entry "
                               f"form '{e.physical_form}'")
        if ex.concentration is not None and e.concentration_bands:
            band = e.concentration_bands[0]
            if band.contains(ex.concentration):
                agreement += 0.03
                s.basis.append(f"concentration {ex.concentration:g}% within entry band "
                               f"({band.text_basis})")
        s.modifiers += min(agreement, cfg.HINT_AGREEMENT_MAX)

        if e.is_nos and has_specific:
            s.modifiers += cfg.NOS_DEMOTION
            s.forced_confirmation = True
            s.basis.append("n.o.s. entry deprioritized vs specific match")

        scopes = set(e.symbol_scope)
        if regime == "domestic" and "I" in scopes and "D" not in scopes:
            s.modifiers += cfg.REGIME_VARIANT_DEMOTION
            s.basis.append("international (I) regime variant on domestic request")
        elif regime == "international" and "D" in scopes:
            s.modifiers += cfg.REGIME_VARIANT_DEMOTION
            s.basis.append("domestic (D) entry on international request")

    # --- concentration bands (§6) ----------------------------------------------
    banded = [s for s in pool.values() if s.entry.concentration_bands]
    families: dict[tuple, list[Seed]] = {}
    for s in banded:
        families.setdefault(_family_key(s.entry), []).append(s)
    not_regulated_candidates: list[Seed] = []
    for fam, seeds in families.items():
        if len(seeds) < 2:
            continue
        # "deciding" bands have a real lower bound (graduated concentration
        # ladder). A "not more than X%" band (min 0) is a cap qualifier — often
        # about a *different* constituent (e.g. UN3149's peroxyacetic acid) —
        # and neither wins selection nor blocks the not-regulated floor.
        deciding = [s for s in seeds
                    if (s.entry.concentration_bands[0].min_percent or 0.0) > 0]
        if ex.concentration is not None and deciding:
            inside = [s for s in deciding
                      if s.entry.concentration_bands[0].contains(ex.concentration)]
            if inside:
                for s in deciding:
                    if s not in inside:
                        pool.pop(s.entry.entry_id, None)  # band decides among family
            else:
                lowest = min(s.entry.concentration_bands[0].min_percent for s in deciding)
                if ex.concentration < lowest:
                    # below-lowest band → explicitly not regulated (never silence)
                    proto = min(deciding,
                                key=lambda s: s.entry.concentration_bands[0].min_percent)
                    nr = Seed(entry=proto.entry, tier=proto.tier, base=proto.base,
                              basis=[f"concentration {ex.concentration:g}% is below the lowest "
                                     f"regulated band (≥{lowest:g}%) of this family — not "
                                     f"regulated under this HMT family"],
                              not_regulated=True, forced_confirmation=True)
                    not_regulated_candidates.append(nr)
                    for s in deciding:
                        pool.pop(s.entry.entry_id, None)
                    # family members whose ONLY evidence is the family-name match
                    # go too — the name alone shouldn't outrank "not regulated"
                    for s in seeds:
                        if s not in deciding and all(
                                b.startswith("banded-family") for b in s.basis):
                            pool.pop(s.entry.entry_id, None)
        elif ex.concentration is None:
            for s in seeds:
                s.forced_confirmation = True
                s.disambiguation = {"missingHints": ["concentrationPercent"],
                                    "reason": "concentration_banded_family"}

    # --- PG resolution (§5) -------------------------------------------------------
    groups: dict[tuple[str, str], list[Seed]] = {}
    for s in pool.values():
        groups.setdefault(
            (s.entry.identification_number, normalize_text(s.entry.proper_shipping_name)),
            []).append(s)
    for (_idn, _psn), seeds in groups.items():
        pgs = {s.entry.packing_group for s in seeds}
        if len(seeds) < 2 or len(pgs) < 2:
            continue
        hclass = seeds[0].entry.hazard_class or ""
        criteria = bundle.pg_criteria.get(hclass) or bundle.pg_criteria.get(hclass.split(".")[0])
        resolved = None
        if criteria and criteria["encodingStatus"] == "encoded" and request.hints:
            h = request.hints
            have = {"flashPointCelsius": h.flash_point_celsius,
                    "initialBoilingPointCelsius": h.initial_boiling_point_celsius}
            if all(have.get(k) is not None for k in criteria["requiredHints"]):
                fp, ibp = have["flashPointCelsius"], have["initialBoilingPointCelsius"]
                for crit in criteria["criteria"]:
                    w = crit["when"]
                    ok = True
                    if "initialBoilingPointCelsius" in w:
                        c = w["initialBoilingPointCelsius"]
                        ok &= all([("lte" not in c or ibp <= c["lte"]),
                                   ("gt" not in c or ibp > c["gt"])])
                    if "flashPointCelsius" in w:
                        c = w["flashPointCelsius"]
                        ok &= all([("lt" not in c or fp < c["lt"]),
                                   ("gte" not in c or fp >= c["gte"]),
                                   ("lte" not in c or fp <= c["lte"])])
                    if ok:
                        resolved = crit["packingGroup"]
                        basis_txt = (f"PG {resolved} per {criteria['citation']}: "
                                     f"flash point {fp:g}°C, IBP {ibp:g}°C")
                        break
        if resolved and any(s.entry.packing_group == resolved for s in seeds):
            for s in seeds:
                if s.entry.packing_group == resolved:
                    s.basis.append(basis_txt)
                else:
                    pool.pop(s.entry.entry_id, None)
        else:
            reason = ("criteria_not_encoded" if not criteria else
                      "criteria_not_hint_resolvable" if criteria["encodingStatus"] != "encoded"
                      else "insufficient_hints")
            missing = criteria["requiredHints"] if criteria else []
            for s in seeds:
                s.forced_confirmation = True
                if s.disambiguation is None:
                    s.disambiguation = {"missingHints": list(missing), "reason": reason}

    # --- declared-field contradiction detection (§2) --------------------------------
    ranked = sorted(pool.values(), key=lambda s: (-s.confidence, s.entry.entry_id))
    declaration_conflict = False
    if declared and ranked:
        top = ranked[0]
        corrections = []
        checks = [
            ("hazmatId", declared.hazmat_id, top.entry.identification_number),
            ("properShippingName", declared.proper_shipping_name, top.entry.proper_shipping_name),
            ("packingGroup", declared.packing_group, top.entry.packing_group),
            ("hazardClass", declared.hazard_class, top.entry.hazard_class_enum),
        ]
        for fname, declared_v, proposed_v in checks:
            if declared_v is None or proposed_v is None:
                continue
            if fname == "properShippingName":
                # any legitimate alternate roman name of the entry agrees
                # ("Isopropanol" vs "Isopropanol or Isopropyl alcohol")
                alt_keys = {normalize_text(p) for p in
                            re.split(r"\bor\b", str(proposed_v)) if p.strip()}
                alt_keys.add(normalize_text(str(proposed_v)))
                same = normalize_text(str(declared_v)) in alt_keys
            else:
                same = str(declared_v) == str(proposed_v)
            if not same:
                corrections.append({
                    "field": fname, "declaredValue": str(declared_v),
                    "proposedValue": str(proposed_v),
                    "evidence": "; ".join(top.basis[:2]),
                })
        if corrections:
            declaration_conflict = True
            top.corrections = corrections
            top.forced_confirmation = True

    # --- gating & assembly (§3.7) ------------------------------------------------
    ranked = sorted(pool.values(), key=lambda s: (-s.confidence, s.entry.entry_id))
    kept = [s for s in ranked if s.confidence >= cfg.FLOOR][:cfg.TOP_N]
    near = [s for s in ranked if s.confidence < cfg.FLOOR][:cfg.NEAR_MISS_MAX]
    kept.extend(not_regulated_candidates)
    kept.sort(key=lambda s: (-s.confidence, s.entry.entry_id))

    # same-tier ambiguity: two candidates at the same tier pointing at different
    # numbers → both require confirmation (§4)
    by_tier: dict[int, set[str]] = {}
    for s in kept:
        by_tier.setdefault(s.tier, set()).add(s.entry.identification_number)
    for s in kept:
        if len(by_tier.get(s.tier, set())) > 1:
            s.forced_confirmation = True

    def to_candidate(s: Seed) -> dict:
        e = s.entry
        conf = s.confidence
        requires = s.forced_confirmation or conf < cfg.AUTO_CONFIRM or e.is_nos
        c: dict = {
            "classificationId": mint(e.identification_number, e.proper_shipping_name,
                                     e.packing_group, e.hazard_class_enum or "",
                                     [x for x in e.label_codes[1:] if x != "None"],
                                     bundle.edition_id,
                                     id_scheme_version=bundle.id_scheme_version,
                                     matcher_version=matcher_version),
            "hazmatId": e.identification_number,
            "properShippingName": e.proper_shipping_name,
            "hazardClass": e.hazard_class_enum,
            "packingGroup": e.packing_group,
            "subsidiaryClasses": [x for x in e.label_codes[1:] if x != "None"],
            "confidence": conf,
            "matchBasis": s.basis,
            "requiresConfirmation": bool(requires),
        }
        if e.forbidden:
            c["forbidden"] = True
        if e.requires_technical_name:
            c["technicalNameRequired"] = True
        if s.not_regulated:
            c["notRegulated"] = True
        if s.disambiguation:
            c["disambiguation"] = s.disambiguation
        if s.corrections:
            c["corrections"] = s.corrections
        return c

    candidates = [to_candidate(s) for s in kept]

    if declaration_conflict:
        match_status = "declaration_conflict"
    elif not candidates:
        match_status = "no_match"
    elif not candidates[0]["requiresConfirmation"]:
        match_status = "matched"
    else:
        match_status = "ambiguous"

    body: dict = {
        "candidates": candidates,
        "matchStatus": match_status,
        "hmrEdition": bundle.edition_id,
        "matcherVersion": matcher_version,
    }
    if match_status == "no_match" and near:
        body["nearMisses"] = [
            {**to_candidate(s), "requiresConfirmation": True} for s in near]
    return ClassifyResponse.model_validate(body)
