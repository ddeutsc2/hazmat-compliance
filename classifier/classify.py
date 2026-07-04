"""Classification matcher entrypoint (classification-matcher §1).

Deterministic fuzzy match of free-text material descriptions to §172.101 HMT
entries, reproducible from (input, editionBundle, matcherVersion) alone — which
is what makes classificationId minting sound. Implemented in M5.
"""

from __future__ import annotations

from typing import Any

from models import ClassifyRequest, ClassifyResponse


def classify(
    request: ClassifyRequest,
    bundle: Any,
    matcher_version: str,
) -> ClassifyResponse:
    raise NotImplementedError("classifier lands in M5")
