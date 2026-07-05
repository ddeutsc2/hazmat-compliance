"""classificationId minting + verification (contract §4.3, matcher §8).

    classificationId = "cls_" + truncate(
        sha256(hazmatId | properShippingName | packingGroup | hazardClass |
               sorted(subsidiaryClasses) | hmrEdition | idSchemeVersion |
               matcherVersion), 12)

Stateless tamper-evidence: `/classify` mints, `/validate` recomputes and
compares. `matcherVersion` is in the hash per the matcher §8 delta — re-minting
on matcher upgrades is intentional and surfaces via the stale-edition flow.
"""

from __future__ import annotations

import hashlib

from engine.versions import ID_SCHEME_VERSION, MATCHER_VERSION


def mint(hazmat_id: str, proper_shipping_name: str, packing_group: str | None,
         hazard_class: str | None, subsidiary_classes: list[str] | None,
         hmr_edition: str,
         id_scheme_version: int = ID_SCHEME_VERSION,
         matcher_version: str = MATCHER_VERSION) -> str:
    # None fields normalize to "" so Forbidden materials (no class, no PG) mint
    # and re-verify identically on both sides of the classify→validate loop.
    material = "|".join([
        hazmat_id or "",
        proper_shipping_name,
        packing_group or "",
        hazard_class or "",
        ",".join(sorted(subsidiary_classes or [])),
        hmr_edition,
        str(id_scheme_version),
        matcher_version,
    ])
    return "cls_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]
