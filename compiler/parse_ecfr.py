"""eCFR §172.101 HMT parser — raw structured rows from Title 49 Part 172 XML.

The HMT renders as one large HTML-style ``<TABLE>`` (the biggest table in Part
172): a ``THEAD`` of the 10 columns (8/9/10 split into A/B/C) and a ``TBODY`` of
~3,700 ``<TR>`` rows of 14 ``<TD>`` cells each.

Two load-bearing behaviors, confirmed against the 2026-07-01 snapshot:

1. **Identity forward-fill.** Multi-PG identification numbers are one *anchor*
   row (non-empty col-4 ID) followed by *continuation* rows that blank the four
   identity columns (1 symbols, 2 PSN, 3 class, 4 ID) and carry only their own
   per-PG columns (5–14). Continuation rows inherit the anchor's identity.

2. **PSN roman/italic split.** ``<E T="03">`` (and ``<I>``) mark italic text in
   col 2. Italic runs are descriptive (synonyms / connectors like "or"); roman
   runs are the legal proper shipping name(s). Captured separately — this
   distinction is load-bearing (reference-data-schema §10.1 col 2 note).

This module does *pure extraction* — enum mapping, unit canonicalization, and
PSN interpretation happen in ``normalize.py``. Every row carries a
``sourceRowFingerprint`` (hash of its raw ``<TR>`` XML) so drift detection anchors
to source text, not to our normalization (schema §3).
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

# 14 physical cells → logical columns
COLS = [
    "symbols", "psn", "hazard_class", "id_number", "packing_group",
    "label_codes", "special_provisions", "exceptions", "non_bulk", "bulk",
    "pax_limit", "cargo_limit", "vessel_location", "vessel_other",
]
IDENTITY_COLS = {"symbols", "psn", "hazard_class", "id_number"}
ITALIC_MARKERS = {"I"}  # <I> element


@dataclass
class RawHmtRow:
    """One HMT row after identity forward-fill; strings are verbatim cell text."""

    symbols: str = ""
    psn: str = ""
    psn_roman: str = ""            # roman-only runs of col 2 (legal PSN text)
    psn_italic_terms: list[str] = field(default_factory=list)  # italic runs
    hazard_class: str = ""
    id_number: str = ""
    packing_group: str = ""
    label_codes: str = ""
    special_provisions: str = ""
    exceptions: str = ""
    non_bulk: str = ""
    bulk: str = ""
    pax_limit: str = ""
    cargo_limit: str = ""
    vessel_location: str = ""
    vessel_other: str = ""
    source_row_fingerprint: str = ""
    is_continuation: bool = False


def _cell_text(td: ET.Element) -> str:
    return "".join(td.itertext()).strip()


def _is_italic(el: ET.Element) -> bool:
    if el.tag in ITALIC_MARKERS:
        return True
    # <E T="03"> is italic; other T values (e.g. bold) are not treated as italic
    return el.tag == "E" and el.get("T") == "03"


def _split_roman_italic(td: ET.Element) -> tuple[str, list[str]]:
    """Return (roman_text, [italic_terms]) for a col-2 cell.

    Walks the element tree collecting text outside italic markers as roman and
    text inside them as italic runs. Whitespace-normalized.
    """
    roman_parts: list[str] = []
    italic_parts: list[str] = []

    def walk(el: ET.Element, italic: bool):
        if el.text:
            (italic_parts if italic else roman_parts).append(el.text)
        for child in el:
            walk(child, italic or _is_italic(child))
            if child.tail:
                (italic_parts if italic else roman_parts).append(child.tail)

    walk(td, False)
    roman = " ".join("".join(roman_parts).split())
    italics = [" ".join(t.split()) for t in italic_parts if t.strip()]
    return roman, [t for t in italics if t]


def find_hmt_table(part172_root: ET.Element) -> ET.Element:
    """The HMT is the largest table in Part 172 by row count."""
    tables = list(part172_root.iter("TABLE"))
    if not tables:
        raise ValueError("no <TABLE> found in Part 172 XML")
    return max(tables, key=lambda t: len(t.findall(".//TR")))


def parse_hmt(
    part172_root: ET.Element,
    cross_references: list[RawHmtRow] | None = None,
) -> list[RawHmtRow]:
    """Return substantive HMT rows (anchors, continuations, Forbidden entries).

    Index cross-reference rows ("X, *see* Y" — no class, no ID, no PG) are NOT
    HMT entries; they are appended to ``cross_references`` if provided (useful as
    synonym/alias data in M3) and excluded from the returned entry set.
    """
    table = find_hmt_table(part172_root)
    tbody = table.find(".//TBODY")
    if tbody is None:
        raise ValueError("HMT table has no TBODY")

    rows: list[RawHmtRow] = []
    anchor: RawHmtRow | None = None

    for tr in tbody.findall("TR"):
        tds = list(tr)
        if len(tds) != 14:
            # rare spanning/section rows — skip but keep them out of the entry set
            continue
        text = [_cell_text(td) for td in tds]
        fingerprint = "sha256:" + hashlib.sha256(
            ET.tostring(tr, encoding="utf-8")
        ).hexdigest()

        # A continuation row (sibling PG of a multi-PG number) blanks BOTH the
        # PSN (col 2) and the ID (col 4). A *Forbidden* entry also has a blank
        # ID but keeps its PSN — so keying on the ID alone would misread it as a
        # continuation and clobber its "Forbidden" class. Require both blank.
        is_cont = text[1] == "" and text[3] == ""
        roman, italics = _split_roman_italic(tds[1])

        row = RawHmtRow(
            symbols=text[0], psn=text[1], psn_roman=roman, psn_italic_terms=italics,
            hazard_class=text[2], id_number=text[3], packing_group=text[4],
            label_codes=text[5], special_provisions=text[6], exceptions=text[7],
            non_bulk=text[8], bulk=text[9], pax_limit=text[10], cargo_limit=text[11],
            vessel_location=text[12], vessel_other=text[13],
            source_row_fingerprint=fingerprint, is_continuation=is_cont,
        )

        if is_cont:
            if anchor is None:
                # continuation with no anchor — malformed; keep for layer-1 to flag
                rows.append(row)
                continue
            # inherit the four identity columns from the anchor
            row.symbols = anchor.symbols
            row.psn = anchor.psn
            row.psn_roman = anchor.psn_roman
            row.psn_italic_terms = list(anchor.psn_italic_terms)
            row.hazard_class = anchor.hazard_class
            row.id_number = anchor.id_number
            rows.append(row)
            continue

        # not a continuation: a row lacking BOTH a hazard class and an ID (and
        # not Forbidden) is an index cross-reference ("X, see Y"), not an entry.
        if not row.id_number and row.hazard_class == "":
            if cross_references is not None:
                cross_references.append(row)
            continue

        if row.id_number:
            # a real anchor (has an ID) — future continuations inherit from it.
            # A Forbidden row with a blank ID is emitted as-is but does NOT become
            # an anchor (nothing should inherit an empty ID).
            anchor = row

        rows.append(row)

    return rows


def load_part(path: str | Path) -> ET.Element:
    return ET.parse(str(path)).getroot()
