"""Classifier indexes (matcher §3): exact-PSN, synonym, token inverted (IDF),
trigram. Built once per loaded edition; pure lookups at request time.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from compiler.schema import HmtEntry
from engine.bundle import EditionBundle

from classifier.config import GENERIC_TOKENS, MARKETING_STOPLIST, SPELLING_FOLDS

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-,'.][a-z0-9]+)*")  # keeps 1,1,1-trichloroethane
_SIZE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:oz|floz|fl\s*oz|ml|l|liter|litre|g|kg|lb|lbs|gal|gallon|"
    r"pack|ct|count|quart|pint)s?\b")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent)")
_UN_RE = re.compile(r"\b(un|na|id)\s?(\d{4})\b")
_CAS_RE = re.compile(r"\b(\d{2,7}-\d{2}-\d)\b")


def normalize_text(text: str) -> str:
    """Case fold, spelling-variant fold, size/pack strings removed, marketing
    noise dropped; chemical tokens survive intact (matcher §3.1)."""
    t = text.lower()
    t = _SIZE_RE.sub(" ", t)
    words = []
    for w in _TOKEN_RE.findall(t):
        w = SPELLING_FOLDS.get(w, w)
        if w in MARKETING_STOPLIST:
            continue
        words.append(w)
    return " ".join(words)


def tokens_of(text: str) -> list[str]:
    return [w for w in normalize_text(text).split() if len(w) > 1]


def trigrams(text: str) -> set[str]:
    s = f"  {normalize_text(text)} "
    return {s[i:i + 3] for i in range(len(s) - 2)}


@dataclass
class Extraction:
    """Deterministic extraction results (matcher §3.2)."""

    un_numbers: list[str] = field(default_factory=list)
    cas_numbers: list[str] = field(default_factory=list)
    concentration: float | None = None
    form_cue: str | None = None


def extract(description: str, hints) -> Extraction:
    low = description.lower()
    ex = Extraction()
    ex.un_numbers = [f"{p.upper()}{d}" for p, d in _UN_RE.findall(low)]
    ex.cas_numbers = _CAS_RE.findall(low)
    if hints and hints.cas_number:
        ex.cas_numbers.append(hints.cas_number)
    m = _PCT_RE.search(low)
    if m:
        ex.concentration = float(m.group(1))
    if hints and hints.concentration_percent is not None:
        ex.concentration = hints.concentration_percent
    for cue, form in (("aerosol", "gas"), ("powder", "solid"), ("granular", "solid"),
                      ("granules", "solid"), ("molten", "liquid"), ("solution", "liquid"),
                      ("gel", "liquid"), ("crystals", "solid"), ("pellets", "solid")):
        if cue in low:
            ex.form_cue = form
            break
    if hints and hints.physical_form:
        ex.form_cue = hints.physical_form
    return ex


class ClassifierIndex:
    """All lookup structures over one edition's corpus."""

    def __init__(self, bundle: EditionBundle):
        self.bundle = bundle
        self.exact_psn: dict[str, list[HmtEntry]] = defaultdict(list)
        self.synonyms: dict[str, list[dict]] = defaultdict(list)
        self.token_index: dict[str, set[str]] = defaultdict(set)   # token → entryIds
        self.entry_tokens: dict[str, set[str]] = {}
        # per-alternate trigram sets so a misspelling of ONE alternate name isn't
        # diluted by the full multi-alternate PSN string
        self.entry_trigrams: dict[str, list[set[str]]] = {}
        self.idf: dict[str, float] = {}
        # concentration-banded family base names: "hydrogen peroxide aqueous
        # solutions" → entries (matcher §6 — the qualifier is not identity)
        self.band_base_names: dict[str, list[HmtEntry]] = defaultdict(list)

        for e in bundle.entries:
            alternates = [e.proper_shipping_name] + [
                p.strip(" ,") for p in re.split(r"\bor\b", e.proper_shipping_name)
                if p.strip(" ,")]
            tg: list[set[str]] = []
            for name in alternates:
                key = normalize_text(name)
                if key:
                    self.exact_psn[key].append(e)
                    tg.append(trigrams(name))
            self.entry_trigrams[e.entry_id] = tg
            toks = set(tokens_of(e.proper_shipping_name))
            self.entry_tokens[e.entry_id] = toks
            for t in toks:
                self.token_index[t].add(e.entry_id)

            if e.concentration_bands:
                # base name = PSN text before the "with …" band qualifier
                base = re.split(r"\bwith\b", e.proper_shipping_name.lower())[0]
                base_norm = normalize_text(base)
                if base_norm:
                    self.band_base_names[base_norm].append(e)
                    # each " or "-split alternate of the base
                    for part in re.split(r"\bor\b", base):
                        pn = normalize_text(part)
                        if pn and pn != base_norm:
                            self.band_base_names[pn].append(e)
                    # and the leading two significant tokens ("hydrogen
                    # peroxide") — how consumer text names the family
                    sig = [t for t in base_norm.split() if t not in GENERIC_TOKENS]
                    if len(sig) >= 2:
                        self.band_base_names[" ".join(sig[:2])].append(e)

        n_docs = max(1, len(bundle.entries))
        for t, ids in self.token_index.items():
            self.idf[t] = math.log(n_docs / len(ids))

        for s in bundle.synonyms:
            if s.get("entryIds"):
                self.synonyms[normalize_text(s["term"])].append(s)

    # --- lookups --------------------------------------------------------------

    def by_exact_psn(self, text_norm: str) -> list[HmtEntry]:
        return self.exact_psn.get(text_norm, [])

    def by_synonym(self, text_norm: str) -> list[dict]:
        return self.synonyms.get(text_norm, [])

    def token_candidates(self, toks: list[str], limit: int = 30) -> list[tuple[str, float, float]]:
        """→ [(entryId, matched_idf, total_idf_of_entry_significant_tokens)]"""
        scores: dict[str, float] = defaultdict(float)
        for t in set(toks):
            for eid in self.token_index.get(t, ()):
                scores[eid] += self.idf.get(t, 0.0)
        out = []
        # entryId tiebreak: token_index holds *sets*, whose iteration order is
        # hash-randomized per process — without this, tied candidates flip
        # order across processes and break golden determinism
        for eid, matched in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]:
            total = sum(self.idf.get(t, 0.0) for t in self.entry_tokens[eid]
                        if t not in GENERIC_TOKENS)
            out.append((eid, matched, total))
        return out

    def trigram_candidates(self, text: str, floor: float, limit: int = 10) -> list[tuple[str, float]]:
        q = trigrams(text)
        if not q:
            return []
        out = []
        for eid, tg_sets in self.entry_trigrams.items():
            best = 0.0
            for tg in tg_sets:
                inter = len(q & tg)
                if inter:
                    best = max(best, inter / len(q | tg))
            if best >= floor:
                out.append((eid, best))
        out.sort(key=lambda kv: (-kv[1], kv[0]))
        return out[:limit]
