"""
Model Inputs
============
The inputs a model bundle may ask for, and the names they may go by.

The six-feature model uses first-semester grade, household income, entrance
exam score, internet access, a dedicated device, and the TES grant. A bundle
lists its inputs by the column names used in the study notebook; this table
maps those names (case, spaces and punctuation ignored) to the input the app
knows how to build from the merged office data.

These six have known encodings. Any other input a bundle lists (for
example residence_type or personal_concern) is not rejected: the predictor
finds the merged-data column with the same name and feeds it the way the
bundle's own pipeline expects (see bundle_predictor.input_plan).
"""
from __future__ import annotations

import re

# canonical input -> (label shown on screen, accepted names in a bundle)
MODEL_INPUTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "first_sem_grade": ("First-semester grade", (
        "first_sem_grade", "first_semester_grade", "sem1_grade", "grade_sem1",
        "y1s1_grade", "first_sem_gpa", "first_semester_gpa", "gwa_sem1",
        "first_yr_1st_sem", "first_year_first_sem", "first_yr_first_sem",
        "first_yr_1st_sem_gpa", "first_yr_1st_sem_grade", "first_yr_1st_sem_gwa")),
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
        "device_access", "has_gadget", "device_dedicated", "device_ownership")),
    "tes_grant": ("TES grant", (
        "tes_grant", "tes", "has_tes", "tes_awarded", "tes_recipient",
        "has_tes_grant", "tes_scholar", "tes_scholarship", "tes_grantee")),
    # v2 model inputs
    "shared_device": ("Shared device", (
        "shared_device", "device_shared", "has_shared_device", "shares_device",
        "uses_shared_device", "device_availability", "device_type")),
    "residence_type": ("Residence type", (
        "residence_type", "residence", "living_arrangement", "residence_status",
        "type_of_residence", "living_with")),
    "main_personal_concern": ("Main personal concern", (
        "main_personal_concern", "personal_concern", "main_concern",
        "primary_personal_concern", "personal_concern_main")),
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
    """Screen label: the known label, else the column name made readable
    (e.g. "residence_type" -> "Residence type")."""
    canon = resolve(name)
    if canon and _key(name) not in _OWN_NAME:
        return MODEL_INPUTS[canon][0]
    words = re.sub(r"[_\s]+", " ", str(name)).strip().split(" ")
    if not words or not words[0]:
        return str(name)
    out = [w.upper() if w.lower() in _ACRONYMS else w.lower() for w in words]
    if out[0].islower():
        out[0] = out[0].capitalize()
    return " ".join(out)


# aliases whose values are not Yes/No, so their own name reads better
_OWN_NAME = {"deviceavailability", "devicetype", "deviceownership"}

# Columns a feature may be read from even though its name differs, for
# inputs whose bundle name is not itself one of the dataset's columns.
SOURCE_COLUMNS = {
    "dedicated_device": ("device_availability", "device_type"),
}

_ACRONYMS = {"hs", "shs", "gpa", "gwa", "tes", "id", "pwd", "ip", "abm", "stem",
             "humss", "gas", "ict", "tvl", "sao", "mis"}
