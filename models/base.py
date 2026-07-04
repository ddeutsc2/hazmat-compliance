"""Shared model base and enums mirroring the v1 API contract.

Wire format is camelCase exactly as the contract examples show (DECISIONS D-0003).
Python attributes are snake_case; the ``CamelModel`` base maps between them via a
camelCase alias generator with ``populate_by_name=True`` so models can be built
either from wire JSON (camelCase) or from Python kwargs (snake_case).

Round-trip fidelity (M0 DoD) relies on ``model_dump(by_alias=True,
exclude_unset=True)``: fields that were present in the input reappear (including
those explicitly set to ``null``, e.g. ``validationId``); fields never supplied
do not materialize as ``null`` keys. This is what lets the contract's ``info``
finding — which carries only ``code``/``severity``/``message`` — round-trip
without sprouting empty ``regulation``/``details`` keys.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """Base for every contract DTO: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        # Extra request fields (e.g. the full CSAddress name/phone block the
        # engine ignores) are tolerated at the boundary; see CSAddress override.
        extra="ignore",
    )

    def to_wire(self) -> dict:
        """Serialize to a camelCase dict preserving exactly the fields set."""
        return self.model_dump(by_alias=True, exclude_unset=True)


# --- Enumerations (string-valued; stable machine tokens) ---------------------


class Status(str, Enum):
    """Top-level and per-package compliance status (contract §3.3)."""

    COMPLIANT = "compliant"
    COMPLIANT_WITH_WARNINGS = "compliant_with_warnings"
    NON_COMPLIANT = "non_compliant"


class Severity(str, Enum):
    BLOCKING = "blocking"
    WARNING = "warning"
    INFO = "info"


class RuleSource(str, Enum):
    """carrier/partner reserved for phase-2 overlays (rule model §6)."""

    REGULATORY = "regulatory"
    CARRIER = "carrier"
    PARTNER = "partner"


class Regime(str, Enum):
    US_DOMESTIC_49CFR = "US_DOMESTIC_49CFR"
    INTERNATIONAL_NOT_EVALUATED = "INTERNATIONAL_NOT_EVALUATED"


class TransportMode(str, Enum):
    GROUND = "ground"
    PASSENGER_AND_CARGO_AIRCRAFT = "passenger_and_cargo_aircraft"
    CARGO_AIRCRAFT_ONLY = "cargo_aircraft_only"


class ModeStatus(str, Enum):
    COMPLIANT = "compliant"
    COMPLIANT_WITH_WARNINGS = "compliant_with_warnings"
    NON_COMPLIANT = "non_compliant"
    NOT_EVALUATED = "not_evaluated"


class MatchStatus(str, Enum):
    """Classifier outcome (matcher §8)."""

    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    MULTI_MATERIAL_SUSPECTED = "multi_material_suspected"
    NO_MATCH = "no_match"
    DECLARATION_CONFLICT = "declaration_conflict"


class InputErrorCode(str, Enum):
    """Input-error catalog: contract §3.4 + schema delta + NFR delta.

    Reserved for malformed/contradictory input (HTTP 4xx). Never used for
    regulatory non-compliance (that is a 200 with status=non_compliant).
    """

    IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
    CLASSIFICATION_ID_MISMATCH = "CLASSIFICATION_ID_MISMATCH"
    CLASSIFICATION_ID_STALE_EDITION = "CLASSIFICATION_ID_STALE_EDITION"
    UNIT_FAMILY_MISMATCH = "UNIT_FAMILY_MISMATCH"
    TRANSPORT_MODE_CONFLICT = "TRANSPORT_MODE_CONFLICT"
    UNKNOWN_HAZMAT_ID = "UNKNOWN_HAZMAT_ID"
    INNER_PACKAGING_UNDERSPECIFIED = "INNER_PACKAGING_UNDERSPECIFIED"
    SCHEMA_VALIDATION_FAILED = "SCHEMA_VALIDATION_FAILED"
    # reference-data-schema §11.1 delta
    AMBIGUOUS_HMT_ENTRY = "AMBIGUOUS_HMT_ENTRY"
    # NFR §12.1 delta
    EDITION_NOT_AVAILABLE = "EDITION_NOT_AVAILABLE"
