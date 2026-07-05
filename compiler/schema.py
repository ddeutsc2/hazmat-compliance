"""Compiled edition-bundle table schemas (reference-data-schema §2–§9).

These Pydantic models are the compiler's *output* contract: the compiler (M2)
emits records of these shapes, and the verification layers validate against them.
They are also what the M1 smoke fixtures (`fixtures/smoke/*.json`) are authored
as — hand-verified expected `HmtEntry` records that the compiler's output must
reproduce character-for-character (layer-3 gate, §10.2).

v1 scope: the HMT-entry shape (§3) is fully modeled here because M1 needs it.
The other tables (`packaging_section_rules`, `segregation_matrix`, …) are added
in M3 as their authoring begins; stubs are noted where the design defines them.

Reuses the camelCase `CamelModel` base — bundle JSON is camelCase like the wire
contract — but reference data is internal, never a request/response body.
"""

from __future__ import annotations

from typing import Optional, Union

from pydantic import ConfigDict, Field

from models.base import CamelModel


class ModeQuantityLimit(CamelModel):
    """A 9A/9B cell parsed as quantity + unit (SI-canonical at compile time)."""

    quantity: float
    unit: str


# 9A/9B cells are quantity+unit, or the literal strings "forbidden" / "no_limit".
QuantityLimitValue = Union[ModeQuantityLimit, str]


class QuantityLimits(CamelModel):
    passenger_aircraft_rail: Optional[QuantityLimitValue] = None
    cargo_aircraft_only: Optional[QuantityLimitValue] = None


class PackagingAuthorizations(CamelModel):
    """§172.101 columns 8A/8B/8C — §173 section references only, or "none".
    Thresholds live in `packaging_section_rules`; this is deliberate indirection
    (reference-data-schema design principle #3)."""

    exceptions: str = "none"
    non_bulk: str = "none"
    bulk: str = "none"


class VesselStowage(CamelModel):
    location: Optional[str] = None
    other: list[str] = Field(default_factory=list)


class ConcentrationBand(CamelModel):
    """Matcher §6 — banded entries (e.g. hydrogen peroxide families).

    Inclusivity matters at boundaries: "more than 60" excludes 60; "not more
    than 60" includes it. A concentration c is inside the band iff
    (min < c or (min_inclusive and c == min)) and (c < max or (max_inclusive
    and c == max)).
    """

    min_percent: Optional[float] = None
    max_percent: Optional[float] = None
    min_inclusive: bool = True
    max_inclusive: bool = True
    packing_group: Optional[str] = None
    not_regulated: Optional[bool] = None
    text_basis: Optional[str] = None

    def contains(self, c: float) -> bool:
        lo = self.min_percent if self.min_percent is not None else 0.0
        hi = self.max_percent if self.max_percent is not None else 100.0
        above = c > lo or (self.min_inclusive and c == lo)
        below = c < hi or (self.max_inclusive and c == hi)
        return above and below


class HmtEntry(CamelModel):
    """One row of the §172.101 Hazardous Materials Table (reference-schema §3).

    Natural key is (identificationNumber, properShippingName, packingGroup,
    symbolScope) — UN/NA numbers are NOT unique. `entryId` is a surrogate PK.
    Every field traces to a §172.101 column; `citation` and
    `sourceRowFingerprint` anchor drift detection to source text.
    """

    model_config = ConfigDict(
        alias_generator=CamelModel.model_config["alias_generator"],
        populate_by_name=True,
        extra="forbid",  # a stray field in a smoke fixture is a transcription bug
    )

    entry_id: str
    # col 1 — none | D | I | A | W | G | plus (multiple possible)
    symbol_scope: list[str] = Field(default_factory=lambda: ["none"])
    # col 2 — Roman text = legal PSN; italic text captured separately below
    proper_shipping_name: str
    psn_italicized_terms: list[str] = Field(default_factory=list)
    # col 3 — hazard class/division, or Forbidden
    hazard_class: Optional[str] = None
    hazard_class_enum: Optional[str] = None
    forbidden: bool = False
    # col 4 — UN#### / NA#### (prefix preserved)
    identification_number: str
    # col 5 — I | II | III | null (null is legitimate, not missing)
    packing_group: Optional[str] = None
    # col 6 — ordered; first = primary; may include "None"
    label_codes: list[str] = Field(default_factory=list)
    # col 7
    special_provisions: list[str] = Field(default_factory=list)
    # cols 8A/8B/8C
    packaging_authorizations: PackagingAuthorizations = Field(
        default_factory=PackagingAuthorizations
    )
    # cols 9A/9B
    quantity_limits: QuantityLimits = Field(default_factory=QuantityLimits)
    # cols 10A/10B (stored, unevaluated in v1)
    vessel_stowage: Optional[VesselStowage] = None
    # derived / curated
    physical_form: str = "indeterminate"  # liquid | solid | gas | indeterminate
    physical_form_provenance: str = "indeterminate"
    is_nos: bool = False
    requires_technical_name: bool = False
    prefer_over_entries: list[str] = Field(default_factory=list)
    material_tags: list[str] = Field(default_factory=list)  # §6
    concentration_bands: Optional[list[ConcentrationBand]] = None  # matcher §6
    citation: str
    source_row_fingerprint: Optional[str] = None  # set by compiler, not by hand

    def natural_key(self) -> tuple[str, str, Optional[str], tuple[str, ...]]:
        return (
            self.identification_number,
            self.proper_shipping_name,
            self.packing_group,
            tuple(sorted(self.symbol_scope)),
        )
