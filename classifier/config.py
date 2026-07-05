"""Matcher configuration (classification-matcher §4): fixed, versioned tables.

Scores are lookups, not learned weights — determinism is the point. Calibration
against a labeled dataset is the defined phase-2 upgrade (matcher §9); these
values are the doc's v1 assignments.
"""

# Evidence-tier base confidence (strongest single evidence class wins)
E1_UN_EXPLICIT = 0.97
E2_CAS_EXACT = 0.95
E3_PSN_EXACT = 0.92
E4_TABLE_SYNONYM = 0.88      # HMT-sourced synonyms (cross-refs / PSN alternates, D-0015)
E5_CURATED_NAME = 0.80       # technical / curated trade & common names
E6_STRONG_TOKEN = 0.68       # all significant tokens matched
E7_FUZZY_CAP = 0.55          # partial token / trigram — hard cap

# Modifiers (bounded)
HINT_AGREEMENT_MAX = 0.06
HINT_CONTRADICTION = -0.15   # also forces requiresConfirmation
NOS_DEMOTION = -0.20         # n.o.s. never auto-confirms when a specific match exists
REGIME_VARIANT_DEMOTION = -0.05  # I-entry on domestic lane (and vice versa)

# Gating thresholds
AUTO_CONFIRM = 0.85          # ≥ → requiresConfirmation: false
FLOOR = 0.35                 # < → candidate dropped
TRIGRAM_FLOOR = 0.55
TOP_N = 5
NEAR_MISS_MAX = 3

# normalization: spelling-variant folds (the HMT itself is inconsistent)
SPELLING_FOLDS = {
    "sulphur": "sulfur",
    "sulphuric": "sulfuric",
    "aluminium": "aluminum",
    "caesium": "cesium",
}

# marketing-noise stoplist (curated)
MARKETING_STOPLIST = {
    "premium", "industrial", "grade", "multi-pack", "multipack", "value",
    "brand", "professional", "heavy", "duty", "original", "pack", "bottle",
    "bottles", "jug", "can", "cans", "count", "ct",
}

# generic tokens that carry little identity on their own (IDF handles ranking;
# this set additionally blocks single-generic-token "strong" matches)
GENERIC_TOKENS = {
    "acid", "alcohol", "battery", "batteries", "liquid", "solid", "solution",
    "solutions", "gas", "compound", "compounds", "mixture", "material", "n",
    "o", "s", "nos", "n.o.s.",
}

# multi-material cues (matcher §7) — precision-first
KIT_CUES = {"kit", "kits", "set", "sets", "bundle", "bundles", "assortment"}
