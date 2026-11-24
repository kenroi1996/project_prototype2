"""
Model Inputs
============
The inputs a model bundle may ask for, and the names they may go by.

The six-feature model uses first-semester grade, household income, entrance
exam score, internet access, a dedicated device, and the TES grant. A bundle
lists its inputs by the column names used in the study notebook; this table
maps those names (case, spaces and punctuation ignored) to the input the app
knows how to build from the merged office data.

When the real bundle is registered, its exact names are matched here. If a
name is not recognised, the bundle is rejected until the name is added.
"""
from __future__ import annotations

import re

# canonical input -> (label shown on screen, accepted names in a bundle)
MODEL_INPUTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "first_sem_grade": ("First-semester grade", (
        "first_sem_grade", "first_semester_grade", "sem1_grade", "grade_sem1",
        "y1s1_grade", "first_sem_gpa", "first_semester_gpa", "gwa_sem1",
        "first_yr_1st_sem", "first_year_first_sem", "first_yr_first_sem")),
    "household_income": ("Household income", (
        "household_income", "household_income_rank", "income_rank",
        "income_bracket", "monthly_income_rank", "family_income",
        "household_income_level", "income_level")),
    "entrance_exam_score": ("Entrance exam score", (
        "entrance_exam_score", "entrance_score", "entrance_exam",
        "admission_test_score", "cat_score")),
    "internet_access": ("Internet access", (
        "internet_access", "has_internet", "internet", "has_internet_access")),
    "dedicated_device": ("Dedicated device", (
        "dedicated_device", "has_device", "device", "has_dedicated_device",
        "device_access", "has_gadget", "device_dedicated")),
    "tes_grant": ("TES grant", (
        "tes_grant", "tes", "has_tes", "tes_awarded", "tes_recipient",
        "has_tes_grant", "tes_scholar", "tes_scholarship", "tes_grantee")),
}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


_LOOKUP = {_key(alias): canon
           for canon, (_, aliases) in MODEL_INPUTS.items()
           for alias in aliases}


def resolve(name: str) -> str | None:
    """The canonical input for a bundle's feature name, or None if unknown."""
    return _LOOKUP.get(_key(name))


def label(name: str) -> str:
    canon = resolve(name)
    return MODEL_INPUTS[canon][0] if canon else str(name)
