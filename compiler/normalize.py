"""Normalize raw HMT rows into `HmtEntry` records (reference-data-schema §3).

Pure functions: (RawHmtRow) → HmtEntry. Enum mapping, SI unit canonicalization
(§10.2 note 4), PSN roman/italic interpretation, and a conservative physical-form
heuristic. Anything not confidently derivable is left `indeterminate`/`None` and
surfaces via coverage counts rather than a guess (design principle: loud gaps).
"""

from __future__ import annotations

import re

from compiler.parse_ecfr import RawHmtRow
from compiler.schema import (
    ConcentrationBand,
    HmtEntry,
    ModeQuantityLimit,
    PackagingAuthorizations,
    QuantityLimits,
    VesselStowage,
)

# --- column 3 → contract hazardClass enum (prefix match on class/division) ---
_CLASS_ENUM = {
    "1": "class_1_explosive",
    "2.1": "class_2_1_flammable_gas",
    "2.2": "class_2_2_nonflammable_gas",
    "2.3": "class_2_3_toxic_gas",
    "3": "class_3_flammable_liquid",
    "4.1": "class_4_1_flammable_solid",
    "4.2": "class_4_2_spontaneously_combustible",
    "4.3": "class_4_3_dangerous_when_wet",
    "5.1": "class_5_1_oxidizer",
    "5.2": "class_5_2_organic_peroxide",
    "6.1": "class_6_1_toxic",
    "6.2": "class_6_2_infectious",
    "7": "class_7_radioactive",
    "8": "class_8_corrosive_material",
    "9": "class_9_miscellaneous",
}

# 9A/9B quantity strings → SI. Printed units are L / kg (occasionally g / mL).
_UNIT_TO_SI = {"l": ("l", 1.0), "ml": ("l", 0.001), "kg": ("kg", 1.0), "g": ("kg", 0.001)}
_QTY_RE = re.compile(r"^([\d.]+)\s*([A-Za-z]+)$")
_SECTION_TOKEN_RE = re.compile(r"^\d+[a-z]?$")

# concentration-band qualifiers in PSN text (matcher §6). Ordered: two-bound
# phrasings first so a single-bound pattern never truncates them.
_PCT = r"([\d.]+)\s*(?:percent|%)"
_BAND_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"more than {_PCT} but not more than {_PCT}"), "excl_incl"),
    (re.compile(rf"not less than {_PCT} but not more than {_PCT}"), "incl_incl"),
    (re.compile(rf"not less than {_PCT} but less than {_PCT}"), "incl_excl"),
    (re.compile(rf"at least {_PCT} but not more than {_PCT}"), "incl_incl"),
    (re.compile(rf"not more than {_PCT}"), "zero_incl"),
    (re.compile(rf"more than {_PCT}"), "excl_hundred"),
    (re.compile(rf"less than {_PCT}"), "zero_excl"),
    (re.compile(rf"at least {_PCT}"), "incl_hundred"),
]


def _parse_concentration_bands(psn: str):
    """Parse the first concentration qualifier from a PSN → ConcentrationBand,
    or None. Heuristic by design: unparsed prose simply yields no band (matcher
    behavior degrades to per-entry candidates + disambiguation, never a guess).
    """
    low = psn.lower()
    for rx, kind in _BAND_PATTERNS:
        m = rx.search(low)
        if not m:
            continue
        g = [float(x) for x in m.groups() if x is not None]
        if kind == "excl_incl":
            band = dict(min_percent=g[0], min_inclusive=False, max_percent=g[1], max_inclusive=True)
        elif kind == "incl_incl":
            band = dict(min_percent=g[0], min_inclusive=True, max_percent=g[1], max_inclusive=True)
        elif kind == "incl_excl":
            band = dict(min_percent=g[0], min_inclusive=True, max_percent=g[1], max_inclusive=False)
        elif kind == "zero_incl":
            band = dict(min_percent=0.0, min_inclusive=True, max_percent=g[0], max_inclusive=True)
        elif kind == "excl_hundred":
            band = dict(min_percent=g[0], min_inclusive=False, max_percent=100.0, max_inclusive=True)
        elif kind == "zero_excl":
            band = dict(min_percent=0.0, min_inclusive=True, max_percent=g[0], max_inclusive=False)
        else:  # incl_hundred
            band = dict(min_percent=g[0], min_inclusive=True, max_percent=100.0, max_inclusive=True)
        return ConcentrationBand(**band, text_basis=m.group(0))
    return None


def _symbol_scope(raw_symbols: str) -> list[str]:
    """Split col-1 combos ("G I", "A, W", "+") → normalized scope tokens."""
    tokens = [t for t in re.split(r"[,\s]+", raw_symbols.strip()) if t]
    mapped = []
    for t in tokens:
        mapped.append("plus" if t == "+" else t)
    return mapped or ["none"]


def _split_list(cell: str) -> list[str]:
    if not cell or cell.strip().lower() == "none":
        return []
    return [t.strip() for t in cell.split(",") if t.strip()]


def _split_sp_codes(cell: str) -> list[str]:
    """SP codes are single tokens; real cells occasionally separate them with a
    space rather than a comma (e.g. "B120 IB8"), so split on both."""
    if not cell or cell.strip().lower() == "none":
        return []
    return [t.strip() for t in re.split(r"[,\s]+", cell.strip()) if t.strip()]


def _packaging_ref(cell: str) -> str:
    """"150" → "173.150"; "4b, 150" → "173.4b, 173.150"; "None"/"" → "none"."""
    if not cell or cell.strip().lower() == "none":
        return "none"
    refs = []
    for tok in (t.strip() for t in cell.split(",")):
        if not tok:
            continue
        refs.append(f"173.{tok}" if _SECTION_TOKEN_RE.match(tok) else tok)
    return ", ".join(refs) if refs else "none"


def _quantity_limit(cell: str):
    """"5 L" → ModeQuantityLimit; "Forbidden"/"No limit" → str; "" → None."""
    s = cell.strip()
    if not s:
        return None
    low = s.lower()
    if low == "forbidden":
        return "forbidden"
    if low in ("no limit", "no_limit"):
        return "no_limit"
    m = _QTY_RE.match(s)
    if not m:
        return s  # keep verbatim; layer-1 invariant will flag unparseable cells
    value, unit = float(m.group(1)), m.group(2).lower()
    si_unit, factor = _UNIT_TO_SI.get(unit, (unit, 1.0))
    return ModeQuantityLimit(quantity=round(value * factor, 6), unit=si_unit)


def _physical_form(hazard_class: str, psn_roman: str) -> tuple[str, str]:
    """Conservative form derivation → (form, provenance). Defaults indeterminate."""
    p = psn_roman.lower()
    solid_cues = ("solid", "powder", "granular", "granules", "pellet", "crystalline",
                  "flakes", "dry", "anhydrous, solid")
    liquid_cues = ("solution", "liquid", "molten", "aqueous")
    gas_cues = ("gas", "compressed", "liquefied", "refrigerated liquid", "aerosol")
    if hazard_class.startswith("2"):
        return "gas", "derived_section"
    if any(c in p for c in gas_cues):
        return "gas", "derived_psn"
    if any(c in p for c in solid_cues):
        return "solid", "derived_psn"
    if hazard_class == "3":
        return "liquid", "derived_section"  # flammable liquids are liquid by definition
    if any(c in p for c in liquid_cues):
        return "liquid", "derived_psn"
    return "indeterminate", "indeterminate"


def _entry_id(id_number: str, pg: str, seq: int) -> str:
    base = f"hmt_{id_number.lower()}_pg{(pg or 'none').lower()}"
    return base if seq == 0 else f"{base}_{seq}"


def normalize_row(raw: RawHmtRow, seq: int) -> HmtEntry:
    forbidden = raw.hazard_class.strip().lower() == "forbidden"
    hazard_class = None if forbidden else (raw.hazard_class.strip() or None)
    enum = None
    if hazard_class:
        enum = _CLASS_ENUM.get(hazard_class) or _CLASS_ENUM.get(hazard_class.split(".")[0])

    pg = raw.packing_group.strip() or None
    symbols = _symbol_scope(raw.symbols)
    is_g = "G" in symbols
    # PSN is the FULL printed cell text (roman + italic, in order). In the eCFR
    # rendering the italic portion is frequently identity-bearing — e.g. the
    # "Inhalation hazard zone A/B/C/D" that distinguishes four UN3512 entries, or
    # the entirely-italicized name of a Forbidden material — so a roman-only PSN
    # would silently merge distinct entries and blank forbidden names. Italic
    # runs are ALSO captured in psn_italicized_terms for synonym enrichment.
    # (See DECISIONS D-0010; supersedes the schema §3 idealized example.)
    psn = raw.psn.strip()
    is_nos = "n.o.s." in psn.lower()

    form, provenance = ("indeterminate", "indeterminate") if forbidden else \
        _physical_form(raw.hazard_class.strip(), psn)

    return HmtEntry(
        entry_id=_entry_id(raw.id_number, pg, seq),
        symbol_scope=symbols,
        proper_shipping_name=psn,
        psn_italicized_terms=raw.psn_italic_terms,
        hazard_class=hazard_class,
        hazard_class_enum=enum,
        forbidden=forbidden,
        identification_number=raw.id_number.strip(),
        packing_group=pg,
        label_codes=_split_list(raw.label_codes),
        special_provisions=_split_sp_codes(raw.special_provisions),
        packaging_authorizations=PackagingAuthorizations(
            exceptions=_packaging_ref(raw.exceptions),
            non_bulk=_packaging_ref(raw.non_bulk),
            bulk=_packaging_ref(raw.bulk),
        ),
        quantity_limits=QuantityLimits(
            passenger_aircraft_rail=_quantity_limit(raw.pax_limit),
            cargo_aircraft_only=_quantity_limit(raw.cargo_limit),
        ),
        vessel_stowage=VesselStowage(
            location=raw.vessel_location.strip() or None,
            other=_split_list(raw.vessel_other),
        ),
        physical_form=form,
        physical_form_provenance=provenance,
        concentration_bands=(
            [band] if (band := _parse_concentration_bands(psn)) else None),
        is_nos=is_nos,
        requires_technical_name=is_g,
        citation=f"49 CFR §172.101, entry: {psn}",
        source_row_fingerprint=raw.source_row_fingerprint,
    )


def normalize_all(rows: list[RawHmtRow]) -> list[HmtEntry]:
    """Assign deterministic entryIds, disambiguating (id, pg) collisions by
    order of appearance (e.g. D/I regime variants of the same number+PG)."""
    seen: dict[tuple[str, str | None], int] = {}
    out: list[HmtEntry] = []
    for raw in rows:
        pg = raw.packing_group.strip() or None
        key = (raw.id_number.strip(), pg)
        seq = seen.get(key, 0)
        seen[key] = seq + 1
        out.append(normalize_row(raw, seq))
    return out
