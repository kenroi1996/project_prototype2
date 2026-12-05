"""
Roles
=====
The account roles EarlyAlert knows about, in one place. They follow the
use case design:

- admin, counselor : the "Guidance Admin" actor (main admin and
               counselors). Both get the same Guidance features: risk
               cut-offs, data submissions, prediction, dashboard, student
               risk profiles, prediction history and interventions. Both
               can also upload the Guidance office's own dataset.
- mis        : MIS Office. Uploads its own data, and also manages user
               accounts (every role), views the activity log, and
               registers model bundles.
- sao,
  registrar  : office accounts. Each uploads only its own office's data.

Every role is an "Office User": log in, change own password, upload its
office's dataset and view its own submission history.
"""
from __future__ import annotations

ADMIN     = "admin"
COUNSELOR = "counselor"
MIS       = "mis"
SAO       = "sao"
REGISTRAR = "registrar"

OFFICE_ROLES   = (MIS, SAO, REGISTRAR)
GUIDANCE_ROLES = (ADMIN, COUNSELOR)
ALL_ROLES      = (*GUIDANCE_ROLES, *OFFICE_ROLES)

# Roles the MIS Office may give to an account: every role. Listed from
# least to most access, so the "new account" form defaults to the safest.
ASSIGNABLE_ROLES = (SAO, REGISTRAR, MIS, COUNSELOR, ADMIN)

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


def is_guidance_role(role: str | None) -> bool:
    """Guidance Admin actor: the main admin and counselors."""
    return normalize(role) in GUIDANCE_ROLES


def is_mis_role(role: str | None) -> bool:
    return normalize(role) == MIS
