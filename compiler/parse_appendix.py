"""§172.101 Appendix A/B parsers (reference-data-schema §10.1).

Ingested as supplemental tables — `not_evaluated` in v1, but captured now
(re-parsing later to add a column is pure waste) and useful as CAS/synonym +
future RQ-marking enrichment. Located as tables inside the §172.101 section,
identified by their header:

- **Appendix A** — "Hazardous substance | Reportable quantity (RQ)" (+ a sibling
  radionuclide RQ table).
- **Appendix B** — "S.M.P. | Marine pollutant".

Rows are captured verbatim; group sub-headers (a cell with no data) are skipped.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET


def _s101(root: ET.Element) -> ET.Element | None:
    return next((d for d in root.iter("DIV8") if d.get("N") == "172.101"), None)


def _tables(root: ET.Element) -> list[ET.Element]:
    s = _s101(root)
    return s.findall(".//TABLE") if s is not None else []


def _header0(table: ET.Element) -> str:
    thead = table.find(".//THEAD")
    if thead is None or thead.find("TR") is None:
        return ""
    return " ".join("".join(thead.find("TR")[0].itertext()).split())


def _rows(table: ET.Element) -> list[list[str]]:
    body = table.find(".//TBODY")
    if body is None:
        return []
    out = []
    for tr in body.findall("TR"):
        out.append([" ".join("".join(c.itertext()).split()) for c in tr])
    return out


def parse_appendix_a(root: ET.Element) -> list[dict]:
    """Hazardous substances + reportable quantities."""
    for table in _tables(root):
        if _header0(table).lower().startswith("hazardous substance"):
            records = []
            for cells in _rows(table):
                if len(cells) < 2 or not cells[0] or not cells[1]:
                    continue  # group sub-header / blank
                records.append({"hazardousSubstance": cells[0], "reportableQuantity": cells[1]})
            return records
    return []


def parse_radionuclide_rq(root: ET.Element) -> list[dict]:
    for table in _tables(root):
        if "radionuclide" in _header0(table).lower():
            records = []
            for cells in _rows(table):
                if len(cells) < 3 or not cells[0]:
                    continue
                records.append({"radionuclide": cells[0], "atomicNumber": cells[1], "reportableQuantity": cells[2]})
            return records
    return []


def parse_appendix_b(root: ET.Element) -> list[dict]:
    """Marine pollutants (S.M.P. = severe marine pollutant flag)."""
    for table in _tables(root):
        if _header0(table).lower().startswith("s.m.p"):
            records = []
            for cells in _rows(table):
                if len(cells) < 2 or not cells[1]:
                    continue
                records.append({"severeMarinePollutant": cells[0].strip() == "PP", "marinePollutant": cells[1]})
            return records
    return []
