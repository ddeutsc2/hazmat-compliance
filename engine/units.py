"""Unit canonicalization (rule model §2 phase 0 step 2).

Fixed conversion table to SI (l, kg); no density conversion anywhere (contract
decision #3). Unknown units are a schema-level input error, surfaced by phase 0.
"""

from __future__ import annotations

# unit → (canonical unit, factor, family)
_TABLE: dict[str, tuple[str, float, str]] = {
    # volume → litres
    "l": ("l", 1.0, "volume"),
    "liter": ("l", 1.0, "volume"),
    "litre": ("l", 1.0, "volume"),
    "ml": ("l", 0.001, "volume"),
    "milliliter": ("l", 0.001, "volume"),
    "gal": ("l", 3.785411784, "volume"),
    "gallon": ("l", 3.785411784, "volume"),
    "floz": ("l", 0.0295735295625, "volume"),
    "fl_oz": ("l", 0.0295735295625, "volume"),
    "fluid_ounce": ("l", 0.0295735295625, "volume"),
    "qt": ("l", 0.946352946, "volume"),
    "pt": ("l", 0.473176473, "volume"),
    # mass → kilograms
    "kg": ("kg", 1.0, "mass"),
    "kilogram": ("kg", 1.0, "mass"),
    "g": ("kg", 0.001, "mass"),
    "gram": ("kg", 0.001, "mass"),
    "mg": ("kg", 0.000001, "mass"),
    "lb": ("kg", 0.45359237, "mass"),
    "lbs": ("kg", 0.45359237, "mass"),
    "pound": ("kg", 0.45359237, "mass"),
    "oz": ("kg", 0.028349523125, "mass"),
    "ounce": ("kg", 0.028349523125, "mass"),
}

# `oz` is deliberately mapped to MASS ounces. Fluid ounces must be spelled
# `floz`/`fl_oz` — a silent volume reading of "oz" against a liquid entry would
# be a wrong quantity by ~6% and a wrong unit family; the unit-family check
# turns the ambiguity into a loud 400 instead.


class UnknownUnitError(ValueError):
    def __init__(self, unit: str):
        self.unit = unit
        super().__init__(f"unknown unit {unit!r}")


def canonicalize(quantity: float, unit: str) -> tuple[float, str, str]:
    """→ (quantity in SI, canonical unit, family). Raises UnknownUnitError."""
    key = unit.strip().lower().replace(" ", "_").replace(".", "")
    if key not in _TABLE:
        raise UnknownUnitError(unit)
    canonical, factor, family = _TABLE[key]
    return quantity * factor, canonical, family


def family_of(unit: str) -> str:
    key = unit.strip().lower().replace(" ", "_").replace(".", "")
    if key not in _TABLE:
        raise UnknownUnitError(unit)
    return _TABLE[key][2]
