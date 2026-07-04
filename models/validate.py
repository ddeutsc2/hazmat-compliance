"""`POST /api/v1/hazmat/validate` request and response models (contract §3).

Field names, nesting, and optionality mirror the contract JSON one-to-one.
Regulatory judgment lives in the engine, not here — these models constrain
*shape*, not *legality*. So e.g. ``hazardClass`` is a free string (the engine
checks it against the HMT), ``packingGroup`` is nullable (Class 9 articles),
and quantity units are strings canonicalized later by the engine's normalizer.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import ConfigDict, Field

from .base import CamelModel

# --- Shared value objects ----------------------------------------------------


class CSAddress(CamelModel):
    """Mega Method CSAddress. The engine consumes only countryCode / state /
    postalCode (all non-PII); any additional CSAddress fields (name, phone,
    street) are accepted for payload reuse and ignored (contract §3.1 notes)."""

    model_config = ConfigDict(
        alias_generator=CamelModel.model_config["alias_generator"],
        populate_by_name=True,
        extra="ignore",  # names/phones/street silently dropped at the boundary
    )

    country_code: str
    state: Optional[str] = None
    postal_code: Optional[str] = None


class Weight(CamelModel):
    weight_unit: str
    weight: float


class LinearDimensions(CamelModel):
    linear_unit: str
    length: float
    width: float
    height: float


class PackagingType(CamelModel):
    packaging_material: str
    linear_dimensions: Optional[LinearDimensions] = None
    packaging_weight: Optional[Weight] = None


class Attestations(CamelModel):
    """Shipper attestations (contract §3.1). UN-spec certification is an
    attestation input, never verified by the API (Decision #10)."""

    un_spec_packaging: bool = False
    packaging_certification_code: Optional[str] = None


class HazmatInfo(CamelModel):
    """Mega Method HazmatInfo + v1 extensions (classificationId,
    perInnerPackagingQuantity, technicalName)."""

    category: Optional[str] = None
    classification_id: Optional[str] = None
    hazmat_id: str
    proper_shipping_name: str
    # null for Forbidden materials, which have no class or ID in the §172.101
    # table and are referenced by exact PSN (DECISIONS D-0018)
    hazard_class: Optional[str] = None
    packing_group: Optional[str] = None  # null is legitimate (e.g. Class 9)
    subsidiary_classes: list[str] = Field(default_factory=list)
    # transportMode is validated against TransportMode by the engine; kept as
    # str in the DTO so an unknown mode surfaces as a domain finding, not a 422.
    transport_mode: str = "ground"
    quantity: float
    quantity_type: Optional[str] = None  # net | gross
    quantity_units: str
    container_type: Optional[str] = None
    number_of_inner_packagings: Optional[int] = None
    inner_packaging_type: Optional[str] = None
    per_inner_packaging_quantity: Optional[float] = None
    # Matcher §7/§8 delta: technical name for G-symbol (n.o.s.) entries.
    technical_name: Optional[str] = None


class OrderItemQuantity(CamelModel):
    order_item_reference_identifier: str
    product_id: Optional[str] = None
    quantity: int
    hazmat: bool = False
    # Absent for non-hazmat items (Decision #8); required-in-practice for hazmat
    # items, enforced by the engine's phase 0, not the schema.
    hazmat_info: Optional[HazmatInfo] = None


class Package(CamelModel):
    package_reference_identifier: str
    packaging_type: Optional[PackagingType] = None
    total_weight: Optional[Weight] = None
    attestations: Optional[Attestations] = None
    order_item_quantities: list[OrderItemQuantity] = Field(default_factory=list)


class ValidateOptions(CamelModel):
    """Rule model §9.1 delta."""

    include_evaluation_trace: bool = False


class ValidateRequest(CamelModel):
    ship_from_address: Optional[CSAddress] = None
    destination_address: Optional[CSAddress] = None
    evaluate_all_modes: bool = False
    # NFR §3 delta: edition pinning. hmtEdition accepted as read alias (D-0004).
    hmr_edition: Optional[str] = Field(default=None, alias="hmrEdition")
    options: Optional[ValidateOptions] = None
    packages: list[Package] = Field(default_factory=list)


# --- Response value objects (200) --------------------------------------------


class Measure(CamelModel):
    """A quantity + unit (canonical SI in engine output)."""

    quantity: float
    unit: str


class ObservedMeasure(CamelModel):
    quantity: float
    unit: str
    derivation: Optional[str] = None  # declared | derived_even_split


class AppliesTo(CamelModel):
    hazmat_id: Optional[str] = None
    packing_group: Optional[str] = None
    scope: Optional[str] = None


class FindingDetails(CamelModel):
    """Structured mirror of the finding message (contract §3.3 invariant:
    anything the message says, details says as data). Shape varies by finding
    family (threshold / segregation / packaging), so all fields are optional and
    extra keys are allowed — the engine emits exactly the relevant subset."""

    model_config = ConfigDict(
        alias_generator=CamelModel.model_config["alias_generator"],
        populate_by_name=True,
        extra="allow",
    )

    # threshold-family
    constraint: Optional[str] = None
    limit: Optional[Measure] = None
    observed: Optional[ObservedMeasure] = None
    excess: Optional[Measure] = None
    applies_to: Optional[AppliesTo] = None
    source_record_id: Optional[str] = None


class Finding(CamelModel):
    """Shared shape for violations / warnings / infos (contract §3.3)."""

    code: str
    severity: str
    regulation: Optional[str] = None
    message: str
    items_involved: Optional[list[str]] = None
    remediation: Optional[str] = None
    rule_source: Optional[str] = None
    details: Optional[FindingDetails] = None
    # schema §11.4 delta: audit-honesty flag for curated (non-verbatim) tables.
    source_basis: Optional[str] = None


class LimitedQuantity(CamelModel):
    eligible: bool
    basis: Optional[str] = None
    constraints_satisfied: Optional[list[str]] = None
    marking_required: Optional[str] = None
    mode_restrictions: Optional[list[str]] = None
    reason: Optional[str] = None


class ExceptedQuantity(CamelModel):
    eligible: bool
    basis: Optional[str] = None
    constraints_satisfied: Optional[list[str]] = None
    reason: Optional[str] = None


class SmallLithiumBattery(CamelModel):
    applicable: bool
    eligible: Optional[bool] = None
    basis: Optional[str] = None
    reason: Optional[str] = None


class ReliefDeterminations(CamelModel):
    limited_quantity: Optional[LimitedQuantity] = None
    excepted_quantity: Optional[ExceptedQuantity] = None
    small_lithium_battery: Optional[SmallLithiumBattery] = None


class ModeComplianceEntry(CamelModel):
    status: str
    violation_codes: Optional[list[str]] = None
    reason: Optional[str] = None


class DerivedQuantityMeasure(CamelModel):
    quantity: float
    units: str
    derived: Optional[bool] = None


class DerivedQuantity(CamelModel):
    order_item_reference_identifier: str
    hazmat_id: str
    per_unit: Optional[DerivedQuantityMeasure] = None
    per_inner_packaging: Optional[DerivedQuantityMeasure] = None
    line_aggregate: Optional[DerivedQuantityMeasure] = None
    total_inner_packagings: Optional[int] = None


class PackageResult(CamelModel):
    package_reference_identifier: str
    status: str
    violations: list[Finding] = Field(default_factory=list)
    warnings: list[Finding] = Field(default_factory=list)
    infos: list[Finding] = Field(default_factory=list)
    relief_determinations: Optional[ReliefDeterminations] = None
    # present only when evaluateAllModes: true
    mode_compliance: Optional[dict[str, ModeComplianceEntry]] = None
    derived_quantities: Optional[list[DerivedQuantity]] = None


class CrossPackageNote(CamelModel):
    code: str
    message: str
    packages_involved: Optional[list[str]] = None
    regulation: Optional[str] = None
    details: Optional[dict[str, Any]] = None


class ValidateResponse(CamelModel):
    status: str
    # Reserved for future persistence (Decision #7); explicitly null in v1.
    validation_id: Optional[str] = None
    validation_digest: str
    engine_version: str
    hmr_edition: str
    evaluated_at: str
    regime: str
    packages: list[PackageResult] = Field(default_factory=list)
    cross_package_notes: list[CrossPackageNote] = Field(default_factory=list)
    # rule model §7/§9.1: present only when options.includeEvaluationTrace
    trace: Optional[list[dict[str, Any]]] = None
    disclaimer: str
