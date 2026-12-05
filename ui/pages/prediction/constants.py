"""Shared constants for the Prediction Center wizard."""

ACCENT = "#4F46E5"

PORTAL_CONFIG = {
    "mis":       {"label": "MIS",       "full": "Management Information System",  "icon": "", "color": "#4F46E5"},
    "sao":       {"label": "SAO",       "full": "Student Affairs Office",         "icon": "", "color": "#4F46E5"},
    "guidance":  {"label": "Guidance",  "full": "Guidance Office",                "icon": "", "color": "#16A34A"},
    "registrar": {"label": "Registrar", "full": "Registrar's Office",             "icon": "", "color": "#D97706"},
}

DATASET_CONFIG = {
    "title":  "Prediction Dataset",
    "office": "Incoming First-Year Students",
    "accent": ACCENT,
}

STEP_META = [
    ("01", "Dataset Details"),
    ("02", "Office Submissions"),
    ("03", "Merge & Clean"),
    ("04", "Run & Predict"),
]