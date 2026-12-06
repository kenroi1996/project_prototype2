"""
Address helpers
===============
Offices often record a student's town only inside a full address, e.g.
"Malingin, Daanbantayan, Cebu" (barangay, municipality, province). The
analytics charts and the risk map group students by municipality, so it is
taken from the address when no separate municipality column was uploaded.
"""
from __future__ import annotations

import re

# Trailing parts that name the province or country, not the town.
_NOT_TOWN = {"cebu", "cebu province", "province of cebu", "philippines", "ph",
             "region vii", "central visayas"}


def municipality_from_address(address) -> str:
    """The municipality in an address, or "" if it cannot be told.

    "Malingin, Daanbantayan, Cebu"  -> "Daanbantayan"
    "Carbon, Bogo City, Cebu"       -> "Bogo City"   (normalised later)
    "Daanbantayan, Cebu"            -> "Daanbantayan"
    "Daanbantayan"                  -> "Daanbantayan"
    """
    text = str(address or "").strip()
    if not text or text.lower() in {"nan", "none", "null", "—", "-", "n/a"}:
        return ""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    parts = [p for p in parts if not re.fullmatch(r"\d{4}", p)]       # zip codes
    while parts and parts[-1].lower() in _NOT_TOWN:
        parts.pop()
    if not parts:
        return ""
    return parts[-1]
