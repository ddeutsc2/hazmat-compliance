"""Phase 0 — normalize & resolve (rule model §2). Failures are HTTP 400.

Either raises ``InputErrorsFailure`` (atomic 400 carrying *all* collected input
errors) or returns a fully-resolved, unit-canonical ``EvaluationContext``. Rules
never see raw input.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from compiler.schema import HmtEntry
from engine import classification_id
from engine.bundle import EditionBundle
from engine.units import UnknownUnitError, canonicalize
from models import InputError, Package, ValidateRequest

VALID_MODES = {"ground", "passenger_and_cargo_aircraft", "cargo_aircraft_only"}


class InputErrorsFailure(Exception):
    """Carries the full input-error list for the 400 envelope."""

    def __init__(self, errors: list[InputError]):
        self.errors = errors
        super().__init__(f"{len(errors)} input error(s)")


@dataclass
class ResolvedItem:
    line_id: str
    product_id: Optional[str]
    order_quantity: int
    entry: HmtEntry
    # canonical SI quantities
    per_unit_qty: float
    unit: str                       # canonical: "l" or "kg"
    unit_family: str                # volume | mass
    per_inner_qty: Optional[float]
    per_inner_derived: bool
    inner_count: Optional[int]
    line_aggregate: float
    declared_units: str             # as-received units, for derivedQuantities echo
    declared_per_unit: float
    technical_name: Optional[str]
    transport_mode: str
    # free-text innerPackagingType, mapped to a §173.27 material column by
    # engine.air.inner_material_family (D-0025)
    inner_packaging_type: Optional[str] = None


@dataclass
class ResolvedPackage:
    package_id: str
    package: Package                # original DTO (attestations etc.)
    items: list[ResolvedItem]
    gross_weight_kg: Optional[float]
    packaging_weight_kg: Optional[float]
    transport_mode: str
    # package aggregate per hazmatId (canonical unit per item family)
    aggregates: dict[str, float] = field(default_factory=dict)


@dataclass
class EvaluationContext:
    request: ValidateRequest
    bundle: EditionBundle
    regime: str                     # US_DOMESTIC_49CFR | INTERNATIONAL_NOT_EVALUATED
    packages: list[ResolvedPackage]
    infos: list[dict] = field(default_factory=list)  # phase-0 infos per package


def _err(code, path, message, expected=None, received=None, candidates=None):
    kwargs = dict(code=code, field_path=path, message=message)
    if expected is not None:
        kwargs["expected"] = expected
    if received is not None:
        kwargs["received"] = received
    if candidates is not None:
        kwargs["candidates"] = candidates
    return InputError(**kwargs)


def _detect_regime(request: ValidateRequest) -> str:
    for addr in (request.ship_from_address, request.destination_address):
        if addr is not None and addr.country_code and addr.country_code.upper() != "US":
            return "INTERNATIONAL_NOT_EVALUATED"
    return "US_DOMESTIC_49CFR"


def _resolve_entry(bundle: EditionBundle, info, path: str,
                   errors: list[InputError]) -> Optional[HmtEntry]:
    """Identity tuple → exactly one entryId (schema §3 resolution contract)."""
    candidates = bundle.by_id_number.get(info.hazmat_id)
    if not candidates:
        errors.append(_err("UNKNOWN_HAZMAT_ID", f"{path}.hazmatId",
                           f"hazmatId '{info.hazmat_id}' is not present in HMT edition {bundle.edition_id}.",
                           received=info.hazmat_id))
        return None

    def psn_matches(e: HmtEntry) -> bool:
        if not info.proper_shipping_name:
            return True
        want = " ".join(info.proper_shipping_name.lower().split())
        have = " ".join(e.proper_shipping_name.lower().split())
        if want == have or want in have.split(" or "):
            return True
        # alternate roman names ("Isopropanol or Isopropyl alcohol")
        return want in [p.strip().lower() for p in have.split(" or ")]

    matched = [e for e in candidates if psn_matches(e)]
    if info.packing_group is not None:
        matched = [e for e in matched if e.packing_group == info.packing_group]
    else:
        # null PG in request matches only null-PG entries; a multi-PG number
        # with PG omitted is the AMBIGUOUS_HMT_ENTRY case below
        null_pg = [e for e in matched if e.packing_group is None]
        matched = null_pg or matched

    if not matched:
        expected_desc = "; ".join(
            f"{e.proper_shipping_name} (PG {e.packing_group or 'none'})" for e in candidates[:3])
        errors.append(_err("IDENTITY_MISMATCH", path,
                           f"Identity tuple for {info.hazmat_id} does not match any HMT entry. "
                           f"Known entries: {expected_desc}. Correct the upstream classification data "
                           f"or use /classify verification mode.",
                           received=f"psn={info.proper_shipping_name!r}, pg={info.packing_group!r}"))
        return None

    if len(matched) > 1:
        errors.append(_err("AMBIGUOUS_HMT_ENTRY", path,
                           f"Identity tuple for {info.hazmat_id} resolves to {len(matched)} HMT entries. "
                           f"Supply packingGroup and the exact proper shipping name, or use /classify.",
                           candidates=[e.entry_id for e in matched]))
        return None

    entry = matched[0]
    # class consistency (contract decision #4): declared class must match entry
    if info.hazard_class and entry.hazard_class_enum and \
            info.hazard_class != entry.hazard_class_enum:
        errors.append(_err("IDENTITY_MISMATCH", f"{path}.hazardClass",
                           f"hazardClass '{info.hazard_class}' contradicts HMT entry for "
                           f"{info.hazmat_id} (Class {entry.hazard_class}). Correct the upstream "
                           f"classification data.",
                           expected=entry.hazard_class_enum, received=info.hazard_class))
        return None
    return entry


def _verify_classification_id(bundle: EditionBundle, info, entry: HmtEntry, path: str,
                              errors: list[InputError],
                              other_editions: list[EditionBundle]) -> None:
    if not info.classification_id:
        return
    expected = classification_id.mint(
        info.hazmat_id, info.proper_shipping_name, info.packing_group,
        info.hazard_class, info.subsidiary_classes, bundle.edition_id,
        id_scheme_version=bundle.id_scheme_version)
    if info.classification_id == expected:
        return
    # stale-edition detection: does it verify under another served edition?
    for other in other_editions:
        alt = classification_id.mint(
            info.hazmat_id, info.proper_shipping_name, info.packing_group,
            info.hazard_class, info.subsidiary_classes, other.edition_id,
            id_scheme_version=other.id_scheme_version)
        if info.classification_id == alt:
            errors.append(_err("CLASSIFICATION_ID_STALE_EDITION", f"{path}.classificationId",
                               f"classificationId was minted under edition {other.edition_id}; "
                               f"the entry has materially changed in {bundle.edition_id}. "
                               f"Reclassify via /classify.",
                               expected=expected, received=info.classification_id))
            return
    errors.append(_err("CLASSIFICATION_ID_MISMATCH", f"{path}.classificationId",
                       "classificationId does not match the recomputed hash of the identity "
                       "fields — the tuple was mutated after classification.",
                       expected=expected, received=info.classification_id))


def _requires_per_inner(bundle: EditionBundle, entry: HmtEntry) -> bool:
    """Will any per-inner rule trigger for this entry? (col 8A exception section
    with encoded per-inner thresholds → yes)."""
    ref = entry.packaging_authorizations.exceptions
    if ref == "none":
        return False
    for tok in (t.strip() for t in ref.split(",")):
        for rule in bundle.packaging_by_section.get(tok, []):
            if rule["encodingStatus"] not in ("encoded", "partial"):
                continue
            # only thresholds expressed per inner packaging create the
            # requirement (lithium Wh thresholds, e.g., do not)
            if any("perInnerPackagingMax" in t or "perInnerPackagingMaxSolid" in t
                   for t in rule.get("thresholds", [])):
                return True
    return False


def run_phase0(request: ValidateRequest, bundle: EditionBundle,
               other_editions: list[EditionBundle] | None = None) -> EvaluationContext:
    errors: list[InputError] = []
    infos: list[dict] = []
    other_editions = other_editions or []
    resolved_packages: list[ResolvedPackage] = []

    for p_idx, package in enumerate(request.packages):
        p_path = f"packages[{p_idx}]"
        items: list[ResolvedItem] = []
        modes_seen: dict[str, list[str]] = {}

        for i_idx, oi in enumerate(package.order_item_quantities):
            if not oi.hazmat:
                continue  # non-hazmat co-pack ignored (contract decision #8)
            path = f"{p_path}.orderItemQuantities[{i_idx}].hazmatInfo"
            info = oi.hazmat_info
            if info is None:
                errors.append(_err("SCHEMA_VALIDATION_FAILED", path,
                                   "hazmat=true but hazmatInfo is missing."))
                continue

            if info.transport_mode not in VALID_MODES:
                errors.append(_err("SCHEMA_VALIDATION_FAILED", f"{path}.transportMode",
                                   f"transportMode '{info.transport_mode}' is not one of {sorted(VALID_MODES)}.",
                                   received=info.transport_mode))
                continue
            modes_seen.setdefault(info.transport_mode, []).append(oi.order_item_reference_identifier)

            entry = _resolve_entry(bundle, info, path, errors)
            if entry is None:
                continue
            _verify_classification_id(bundle, info, entry, path, errors, other_editions)

            # unit canonicalization + family check vs physicalForm
            try:
                qty_si, unit_si, family = canonicalize(info.quantity, info.quantity_units)
            except UnknownUnitError:
                errors.append(_err("SCHEMA_VALIDATION_FAILED", f"{path}.quantityUnits",
                                   f"Unknown unit '{info.quantity_units}'.",
                                   received=info.quantity_units))
                continue
            if entry.physical_form == "solid" and family == "volume":
                errors.append(_err("UNIT_FAMILY_MISMATCH", f"{path}.quantityUnits",
                                   f"Volume units ('{info.quantity_units}') for solid-form entry "
                                   f"{entry.entry_id} ({entry.proper_shipping_name}).",
                                   expected="mass units", received=info.quantity_units))
                continue
            if entry.physical_form == "liquid" and family == "mass":
                errors.append(_err("UNIT_FAMILY_MISMATCH", f"{path}.quantityUnits",
                                   f"Mass units ('{info.quantity_units}') for liquid-form entry "
                                   f"{entry.entry_id} ({entry.proper_shipping_name}) with no valid basis.",
                                   expected="volume units", received=info.quantity_units))
                continue
            # gas / indeterminate: enforcement skipped (schema §3 physicalForm note)

            # per-inner derivation (contract decision #2)
            per_inner = None
            derived = False
            if info.per_inner_packaging_quantity is not None:
                per_inner, _, _ = canonicalize(info.per_inner_packaging_quantity, info.quantity_units)
            elif info.number_of_inner_packagings:
                per_inner = qty_si / info.number_of_inner_packagings
                derived = True
                infos.append({
                    "package": package.package_reference_identifier,
                    "code": "INNER_QUANTITY_DERIVED_EVEN_SPLIT",
                    "message": (f"Per-inner-packaging quantity for "
                                f"{oi.order_item_reference_identifier} derived as "
                                f"{round(per_inner, 6)} {unit_si} by even division across "
                                f"{info.number_of_inner_packagings} inner packagings."),
                })
            elif _requires_per_inner(bundle, entry):
                errors.append(_err("INNER_PACKAGING_UNDERSPECIFIED", f"{path}.numberOfInnerPackagings",
                                   f"Per-inner-packaging rules apply to {entry.entry_id} "
                                   f"(via {entry.packaging_authorizations.exceptions}) but "
                                   f"numberOfInnerPackagings is absent."))
                continue

            items.append(ResolvedItem(
                line_id=oi.order_item_reference_identifier,
                product_id=oi.product_id,
                order_quantity=oi.quantity,
                entry=entry,
                per_unit_qty=qty_si,
                unit=unit_si,
                unit_family=family,
                per_inner_qty=per_inner,
                per_inner_derived=derived,
                inner_count=info.number_of_inner_packagings,
                line_aggregate=qty_si * oi.quantity,
                declared_units=info.quantity_units,
                declared_per_unit=info.quantity,
                technical_name=info.technical_name,
                transport_mode=info.transport_mode,
                inner_packaging_type=info.inner_packaging_type,
            ))

        if len(modes_seen) > 1:
            errors.append(_err("TRANSPORT_MODE_CONFLICT", p_path,
                               f"Items within package '{package.package_reference_identifier}' declare "
                               f"conflicting transportMode values: "
                               + "; ".join(f"{m}: {ids}" for m, ids in sorted(modes_seen.items()))))

        gross_kg = None
        pkg_weight_kg = None
        if package.total_weight is not None:
            try:
                gross_kg, _, fam = canonicalize(package.total_weight.weight, package.total_weight.weight_unit)
                if fam != "mass":
                    raise UnknownUnitError(package.total_weight.weight_unit)
            except UnknownUnitError:
                errors.append(_err("SCHEMA_VALIDATION_FAILED", f"{p_path}.totalWeight.weightUnit",
                                   f"Unknown/non-mass weight unit '{package.total_weight.weight_unit}'."))
        if package.packaging_type and package.packaging_type.packaging_weight:
            try:
                pkg_weight_kg, _, _ = canonicalize(
                    package.packaging_type.packaging_weight.weight,
                    package.packaging_type.packaging_weight.weight_unit)
            except UnknownUnitError:
                pkg_weight_kg = None  # optional; ignore quietly is wrong — but it only feeds a warning heuristic

        rp = ResolvedPackage(
            package_id=package.package_reference_identifier,
            package=package,
            items=items,
            gross_weight_kg=gross_kg,
            packaging_weight_kg=pkg_weight_kg,
            transport_mode=next(iter(modes_seen), "ground"),
        )
        for item in items:
            key = item.entry.identification_number
            rp.aggregates[key] = rp.aggregates.get(key, 0.0) + item.line_aggregate
        resolved_packages.append(rp)

    if errors:
        raise InputErrorsFailure(errors)

    return EvaluationContext(
        request=request,
        bundle=bundle,
        regime=_detect_regime(request),
        packages=resolved_packages,
        infos=infos,
    )
