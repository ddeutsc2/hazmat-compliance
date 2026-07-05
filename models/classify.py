"""`POST /api/v1/hazmat/classify` request and response models.

Contract §4 plus the matcher-doc deltas (§8): three-mode input shape with an
optional ``declared`` identity block, ``regime`` param, extended ``hints``, and
candidate fields for forbidden/technical-name/notRegulated/disambiguation/
corrections. ``matchStatus`` and ``matcherVersion`` are matcher-doc additions;
the contract §4.2 example omits them, so both are optional and only appear when
set (exclude_unset round-trip).
"""

from __future__ import annotations

from typing import Optional

from pydantic import Field

from .base import CamelModel


class Hints(CamelModel):
    physical_form: Optional[str] = None
    concentration_percent: Optional[float] = None
    cas_number: Optional[str] = None
    flash_point_celsius: Optional[float] = None
    # matcher §5/§8 delta
    initial_boiling_point_celsius: Optional[float] = None


class Declared(CamelModel):
    """Identity subset of hazmatInfo only (matcher §2) — no packaging facts."""

    hazmat_id: Optional[str] = None
    proper_shipping_name: Optional[str] = None
    packing_group: Optional[str] = None
    hazard_class: Optional[str] = None
    subsidiary_classes: Optional[list[str]] = None
    technical_name: Optional[str] = None


class ClassifyRequest(CamelModel):
    material_description: str
    product_id: Optional[str] = None
    hints: Optional[Hints] = None
    declared: Optional[Declared] = None
    regime: Optional[str] = "domestic"
    hmr_edition: Optional[str] = Field(default=None, alias="hmrEdition")


class Disambiguation(CamelModel):
    missing_hints: Optional[list[str]] = None
    reason: Optional[str] = None


class Correction(CamelModel):
    """Populated on declaration_conflict (matcher §2/§8)."""

    field: str
    declared_value: Optional[str] = None
    proposed_value: Optional[str] = None
    evidence: Optional[str] = None


class Candidate(CamelModel):
    classification_id: str
    hazmat_id: str
    proper_shipping_name: str
    # None for Forbidden materials (no class in §172.101) and notRegulated outcomes
    hazard_class: Optional[str] = None
    packing_group: Optional[str] = None
    subsidiary_classes: Optional[list[str]] = None
    confidence: float
    match_basis: list[str] = Field(default_factory=list)
    requires_confirmation: bool
    # matcher §7/§8 candidate additions (present only when relevant)
    forbidden: Optional[bool] = None
    technical_name_required: Optional[bool] = None
    not_regulated: Optional[bool] = None
    disambiguation: Optional[Disambiguation] = None
    corrections: Optional[list[Correction]] = None


class ClassifyResponse(CamelModel):
    candidates: list[Candidate] = Field(default_factory=list)
    # matcher §8 additions
    match_status: Optional[str] = None
    near_misses: Optional[list[Candidate]] = None
    hmr_edition: str
    matcher_version: Optional[str] = None
