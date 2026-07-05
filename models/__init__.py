"""Contract DTOs (Pydantic v2) mirroring the v1 API contract one-to-one.

This package is the shared wire vocabulary at the service boundary; the pure
engine core operates on its own plain data structures downstream. Kept as a
top-level package so ``api``, ``engine``, and ``classifier`` share one source of
truth for request/response shapes (DECISIONS D-0005).
"""

from .base import (
    CamelModel,
    InputErrorCode,
    MatchStatus,
    ModeStatus,
    Regime,
    RuleSource,
    Severity,
    Status,
    TransportMode,
)
from .classify import (
    Candidate,
    ClassifyRequest,
    ClassifyResponse,
    Correction,
    Declared,
    Disambiguation,
    Hints,
)
from .errors import InputError, InputErrorResponse
from .validate import (
    AppliesTo,
    Attestations,
    CrossPackageNote,
    CSAddress,
    DerivedQuantity,
    DerivedQuantityMeasure,
    ExceptedQuantity,
    Finding,
    FindingDetails,
    HazmatInfo,
    LimitedQuantity,
    LinearDimensions,
    Measure,
    ModeComplianceEntry,
    ObservedMeasure,
    OrderItemQuantity,
    Package,
    PackageResult,
    PackagingType,
    ReliefDeterminations,
    SmallLithiumBattery,
    ValidateOptions,
    ValidateRequest,
    ValidateResponse,
    Weight,
)

__all__ = [
    "CamelModel",
    "Status",
    "Severity",
    "RuleSource",
    "Regime",
    "TransportMode",
    "ModeStatus",
    "MatchStatus",
    "InputErrorCode",
    # validate
    "ValidateRequest",
    "ValidateResponse",
    "ValidateOptions",
    "CSAddress",
    "Weight",
    "LinearDimensions",
    "PackagingType",
    "Attestations",
    "HazmatInfo",
    "OrderItemQuantity",
    "Package",
    "Measure",
    "ObservedMeasure",
    "AppliesTo",
    "FindingDetails",
    "Finding",
    "LimitedQuantity",
    "ExceptedQuantity",
    "SmallLithiumBattery",
    "ReliefDeterminations",
    "ModeComplianceEntry",
    "DerivedQuantity",
    "DerivedQuantityMeasure",
    "PackageResult",
    "CrossPackageNote",
    # classify
    "Hints",
    "Declared",
    "ClassifyRequest",
    "Disambiguation",
    "Correction",
    "Candidate",
    "ClassifyResponse",
    # errors
    "InputError",
    "InputErrorResponse",
]
