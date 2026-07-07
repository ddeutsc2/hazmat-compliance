"""Version constants (NFR §3: engineVersion and hmrEdition version independently).

`ENGINE_VERSION` covers evaluator logic; `MATCHER_VERSION` the classifier
pipeline; `ID_SCHEME_VERSION` the classificationId hash recipe. All three feed
response envelopes and/or the classificationId hash (contract §4.3 + matcher §8).
"""

ENGINE_VERSION = "1.1.0"
MATCHER_VERSION = "1.0.0"
ID_SCHEME_VERSION = 1

DISCLAIMER = (
    "Decision-support output. The shipper of record retains responsibility for "
    "hazardous materials compliance under 49 CFR 171.2."
)
