"""
Roles
=====
The account roles EarlyAlert knows about, in one place.

- admin      : the Guidance admin. Exactly one account. Runs the merge and
               prediction, sees every office's uploads, manages accounts.
- counselor  : Guidance counselors. Risk alerts and interventions only.
- mis, sao,
  registrar  : office accounts. Each uploads only its own office's data.

The stored value for the Guidance admin stays "admin" so existing
accounts keep working; only the label shown on screen changes.
"""
from __future__ import annotations

ADMIN     = "admin"
COUNSELOR = "counselor"
MIS       = "mis"
SAO       = "sao"
REGISTRAR = "registrar"

OFFICE_ROLES = (MIS, SAO, REGISTRAR)
ALL_ROLES    = (ADMIN, COUNSELOR, *OFFICE_ROLES)

# Roles the Guidance admin may give to an account. "admin" is never in this
# list: there is exactly one Guidance admin and it cannot be created,
# copied or given away from inside the app.
ASSIGNABLE_ROLES = (COUNSELOR, *OFFICE_ROLES)

ROLE_LABELS = {
    ADMIN:     "Guidance Admin",
    COUNSELOR: "Guidance Counselor",
    MIS:       "MIS Office",
    SAO:       "SAO Office",
    REGISTRAR: "Registrar's Office",
}

GUIDANCE_OFFICE = "Guidance & Counseling Office"

ROLE_OFFICES = {
    ADMIN:     GUIDANCE_OFFICE,
    COUNSELOR: GUIDANCE_OFFICE,
    MIS:       "Management Information System",
    SAO:       "Student Affairs Office",
    REGISTRAR: "Office of the Registrar",
}


def normalize(role: str | None) -> str:
    return (role or "").strip().lower()


def label(role: str | None) -> str:
    r = normalize(role)
    return ROLE_LABELS.get(r, r.title() or "—")


def office_for(role: str | None) -> str | None:
    return ROLE_OFFICES.get(normalize(role))


def is_office_role(role: str | None) -> bool:
    return normalize(role) in OFFICE_ROLES
