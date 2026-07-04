"""One-shot authoring script for the M1 smoke fixtures.

The `RECORDS` below are hand-transcribed from the §172.101 source cells (the
values a reviewer reads on ecfr.gov) — NOT produced by the compiler's parser, so
the layer-3 gate is a genuine cross-check. Column splitting (symbols, labels, SPs)
uses the documented normalization rules, re-implemented here independently of
compiler.normalize. Each fixture is validated against the HmtEntry schema, then
written as fixtures/smoke/<entryId>.json.

Every entry here awaits David's character-by-character verification against
ecfr.gov (the M1 review checkpoint, DECISIONS D-0008).

Run:  python fixtures/smoke/_author.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from compiler.schema import HmtEntry

SMOKE_DIR = Path(__file__).resolve().parent


def sym_scope(s: str) -> list[str]:
    toks = [t for t in re.split(r"[,\s]+", s.strip()) if t]
    return [("plus" if t == "+" else t) for t in toks] or ["none"]


def labels(s: str) -> list[str]:
    if not s or s.strip().lower() == "none":
        return []
    return [t.strip() for t in s.split(",") if t.strip()]


def sps(s: str) -> list[str]:
    if not s or s.strip().lower() == "none":
        return []
    return [t.strip() for t in re.split(r"[,\s]+", s.strip()) if t.strip()]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48]


# (sym, id, pg, class, PSN, labels, special-provisions) — transcribed from source
RECORDS = [
    # --- multi-PG n.o.s. with G symbol (continuation forward-fill) ---
    ("G", "UN1993", "I", "3", "Flammable liquids, n.o.s.", "3", "T11, TP1, TP27"),
    ("G", "UN1993", "II", "3", "Flammable liquids, n.o.s.", "3", "IB2, T7, TP1, TP8, TP28"),
    ("G", "UN1993", "III", "3", "Flammable liquids, n.o.s.", "3", "B1, B52, IB3, T4, TP1, TP29"),
    ("G", "UN1992", "I", "3", "Flammable liquids, toxic, n.o.s.", "3, 6.1", "T14, TP2, TP13, TP27"),
    ("G", "UN1992", "II", "3", "Flammable liquids, toxic, n.o.s.", "3, 6.1", "IB2, T7, TP2, TP13"),
    ("G", "UN1760", "I", "8", "Corrosive liquids, n.o.s", "8", "A7, B10, T14, TP2, TP27"),
    ("G", "UN1760", "II", "8", "Corrosive liquids, n.o.s", "8", "B2, IB2, T11, TP2, TP27"),
    ("G", "UN1760", "III", "8", "Corrosive liquids, n.o.s", "8", "IB3, T7, TP1, TP28"),
    # --- multi-PG, no symbol ---
    ("", "UN1789", "II", "8", "Hydrochloric acid", "8", "386, A3, B3, B15, B133, IB2, N41, T8, TP2"),
    ("", "UN1789", "III", "8", "Hydrochloric acid", "8", "A3, IB3, T4, TP1"),
    # --- single-PG common, mid-PSN italic "or" ---
    ("", "UN1219", "II", "3", "Isopropanol or Isopropyl alcohol", "3", "IB2, T4, TP1"),
    ("", "UN1090", "II", "3", "Acetone", "3", "IB2, T4, TP1"),
    ("", "UN1170", "II", "3", "Ethanol or Ethyl alcohol or Ethanol solutions or Ethyl alcohol solutions", "3", "24, IB2, T4, TP1"),
    ("", "UN1170", "III", "3", "Ethanol or Ethyl alcohol or Ethanol solutions or Ethyl alcohol solutions", "3", "24, B1, IB3, T2, TP1"),
    ("", "UN1203", "II", "3", "Gasoline includes gasoline mixed with ethyl alcohol, with not more than 10% alcohol", "3", "144, 177, B1, B33, IB2, T4"),
    ("", "UN1830", "II", "8", "Sulfuric acid with more than 51 percent acid", "8", "A3, A7, B3, B83, B84, IB2, N34, T8, TP2"),
    # --- Class 9 / lithium (null PG) ---
    ("", "UN3480", "", "9", "Lithium ion batteries including lithium ion polymer batteries", "9", "388, 422, A54, A100"),
    ("", "UN3090", "", "9", "Lithium metal batteries including lithium alloy batteries", "9", "388, 422, A54"),
    ("G", "UN3082", "III", "9", "Environmentally hazardous substance, liquid, n.o.s.", "9", "8, 146, 173, 335, 441, IB3,T4, TP1, TP29"),
    ("G", "UN3077", "III", "9", "Environmentally hazardous substance, solid, n.o.s.", "9", "8, 146, 335, 384, 441, A112,B54, B120, IB8, IP3,N20, N91, T1, TP33"),
    # --- gases (null PG, Class 2) ---
    ("", "UN1072", "", "2.2", "Oxygen, compressed", "2.2, 5.1", "110, A14"),
    ("", "UN1075", "", "2.1", "Petroleum gases, liquefied or Liquefied petroleum gas", "2.1", "T50, N95"),
    ("", "UN1017", "", "2.3", "Chlorine", "2.3, 5.1, 8", "2, B9, B14, N86, T50, TP19"),
    # --- D/I paired duplicates: same number, different symbol scope + class ---
    ("D", "UN1005", "", "2.2", "Ammonia, anhydrous", "2.2", "13, 379, T50"),
    ("I", "UN1005", "", "2.3", "Ammonia, anhydrous", "2.3, 8", "4, 379, N87, T50"),
    # --- concentration-banded family (hydrogen peroxide) ---
    ("", "UN2014", "II", "5.1", "Hydrogen peroxide, aqueous solutions with more than 40 percent but not more than 60 percent hydrogen peroxide (stabilized as necessary)", "5.1, 8", "12, A60, B53, B80, B81, B85, IB2, IP5, T7, TP2, TP6, TP24, TP37"),
    ("", "UN2015", "I", "5.1", "Hydrogen peroxide, stabilized or Hydrogen peroxide aqueous solutions, stabilized with more than 60 percent hydrogen peroxide", "5.1, 8", "12, B53, B80, B81, B85, T9, TP2, TP6, TP24, TP37"),
    # --- single-symbol examples: D, I, A, W, A W ---
    ("D", "NA9260", "III", "9", "Aluminum, molten", "9", "IB3, T1, TP3"),
    ("I", "UN2590", "III", "9", "Asbestos, chrysotile", "9", "156, IB8, IP2, IP3, T1, TP33"),
    ("A", "UN1841", "III", "9", "Acetaldehyde ammonia", "9", "IB8, IP3, IP7, T1, TP33"),
    ("W", "UN3496", "", "9", "Batteries, nickel-metal hydride see Batteries, dry, sealed, n.o.s. for nickel-metal hydride batteries transported by modes other than vessel", "9", "340"),
    ("A W", "UN1845", "", "9", "Carbon dioxide, solid or Dry ice", "None", ""),
    # --- D/G combos, NA numbers ---
    ("D G", "NA1993", "III", "Comb liq", "Combustible liquid, n.o.s.", "None", "148, IB3, T1, TP1"),
    ("D", "NA1760", "II", "8", "Chemical kit", "8", ""),
    # --- classless (source gap), ID-prefix, + symbol / ambiguous natural key ---
    ("G", "UN0190", "", "", "Samples, explosive, other than initiating explosives", "", "113"),
    ("", "ID8000", "", "9", "Consumer commodity", "9", ""),
    ("+", "UN1744", "I", "8", "Bromine", "8, 6.1", "1, B9, B85, N34, N43, T22, TP2, TP10, TP13"),
    # --- more common commodities ---
    ("", "UN1263", "II", "3", "Paint (including paint, lacquer, enamel, stain, shellac solutions, varnish, polish, liquid filler and liquid lacquer base)", "3", "149, 367, 383, B52, B131, IB2, T4, TP1, TP8, TP28"),
    ("", "UN1791", "II", "8", "Hypochlorite solutions", "8", "148, A7, B2, B15, IB2, IP5, N34, T7, TP2, TP24"),
    ("", "UN2794", "", "8", "Batteries, wet, filled with acid, electric storage", "8", "A51"),
    ("", "UN1863", "II", "3", "Fuel, aviation, turbine engine", "3", "144, IB2, T4, TP1, TP8"),
    # --- irregular 9A/9B limits (kept verbatim; covered by IRREGULAR_QTY warnings) ---
    ("", "UN3363", "", "9", "Dangerous goods in articles or Dangerous goods in machinery or Dangerous goods in apparatus", "9", "136, A105"),
    ("", "UN3373", "", "6.2", "Biological substance, Category B", "", "A82"),
    # --- Forbidden entries (blank ID + present PSN, often fully italic) ---
    ("", "", "", "Forbidden", "Acetyl acetone peroxide with more than 9 percent by mass active oxygen", "", ""),
    ("", "", "", "Forbidden", "Acetyl benzoyl peroxide, solid, or with more than 40 percent in solution", "", ""),
    ("", "", "", "Forbidden", "Acetyl cyclohexanesulfonyl peroxide, with more than 82 percent wetted with less than 12 percent water", "", ""),
]


def main() -> int:
    written = 0
    seen: set[str] = set()
    for sym, idn, pg, cls, psn, lbl, sp in RECORDS:
        forbidden = cls.strip().lower() == "forbidden"
        scope = sym_scope(sym)
        if forbidden:
            eid = f"hmt_forbidden_{slug(psn)}"
        else:
            eid = f"hmt_{idn.lower()}_pg{(pg or 'none').lower()}"
            # disambiguate same-(id,pg) rows that differ by symbol scope (D/I pairs)
            if scope != ["none"]:
                eid += "_" + "".join(scope).lower()
        while eid in seen:
            eid += "_x"
        seen.add(eid)
        entry = HmtEntry(
            entry_id=eid,
            symbol_scope=sym_scope(sym),
            proper_shipping_name=psn,
            hazard_class=None if forbidden else (cls.strip() or None),
            forbidden=forbidden,
            identification_number=idn.strip(),
            packing_group=(pg.strip() or None),
            label_codes=labels(lbl),
            special_provisions=sps(sp),
            citation=f"49 CFR §172.101, entry: {psn}",
        )
        out = SMOKE_DIR / f"{eid}.json"
        out.write_text(json.dumps(entry.model_dump(by_alias=True, exclude_none=True),
                                  indent=2, ensure_ascii=False) + "\n")
        written += 1
    print(f"wrote {written} smoke fixtures to {SMOKE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
