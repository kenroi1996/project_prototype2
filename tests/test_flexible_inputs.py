"""Inputs are found in the cleaned/merged dataset by name, including close
names (first_yr_1st_sem -> first_yr_1st_sem_gpa) and inputs the app has no
rule for (read from the column with the same name)."""
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from services import bundle_predictor as bp, model_inputs


def _bundle(feats, model=None, categorical=()):
    return {"model": model, "feature_names": feats,
            "canonical": [model_inputs.resolve(f) for f in feats],
            "categorical": list(categorical), "input_ranges": {}}


def test_first_sem_grade_found_in_cleaned_dataset_column():
    b = _bundle(["first_yr_1st_sem"])
    cols = bp.find_columns(["Student_ID", "first_yr_1st_sem_gpa"], b)
    assert cols == {"first_yr_1st_sem": "first_yr_1st_sem_gpa"}
    assert model_inputs.resolve("first_yr_1st_sem_gpa") == "first_sem_grade"


def test_v2_inputs_found_in_cleaned_dataset_columns():
    feats = ["first_yr_1st_sem", "income_level", "tes_grantee", "internet_access",
             "device_shared", "residence_type", "personal_concern"]
    headers = ["Student_ID", "first_yr_1st_sem_gpa", "household_income_level",
               "TES_Grantee", "Internet_Access", "device_availability",
               "residence_type", "personal_concern"]
    cols = bp.find_columns(headers, _bundle(feats))
    assert all(cols.values()), cols
    assert cols["device_shared"] == "device_availability"


def test_unlisted_input_is_read_by_column_name():
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"first_yr_1st_sem": rng.uniform(1, 3, 120),
                      "pwd": rng.integers(0, 2, 120).astype(float),
                      "hs_strand": rng.choice(["STEM", "ABM", "GAS"], 120)})
    y = (X["first_yr_1st_sem"] > 2).astype(int)
    pipe = Pipeline([("prep", ColumnTransformer([
        ("num", StandardScaler(), ["first_yr_1st_sem", "pwd"]),
        ("cat", OneHotEncoder(handle_unknown="ignore"), ["hs_strand"])])),
        ("clf", LogisticRegression())]).fit(X, y)
    b = _bundle(list(X.columns), pipe)
    df = pd.DataFrame({"Student_ID": ["1", "2"], "first_yr_1st_sem_gpa": ["2.5", "1.4"],
                       "pwd": ["Yes", "No"], "hs_strand": ["stem", "GAS"]})
    Xb, problems, _ = bp.build_inputs(df, b)
    assert problems == [[], []]
    assert Xb["pwd"].tolist() == [1.0, 0.0]
    assert Xb["hs_strand"].tolist() == ["STEM", "GAS"]
    assert ((0 <= pipe.predict_proba(Xb)[:, 1]) & (pipe.predict_proba(Xb)[:, 1] <= 1)).all()


def test_readable_labels():
    assert model_inputs.label("hs_strand") == "HS strand"
    assert model_inputs.label("with_honor") == "With honor"
    assert model_inputs.label("device_shared") == "Shared device"
