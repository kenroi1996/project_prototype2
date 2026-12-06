"""Bundle inputs are taken from the model, not a fixed list."""
import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from services import bundle_predictor as bp, model_inputs

FEATS = ["first_yr_1st_sem_gpa", "dedicated_device", "residence_type"]


@pytest.fixture
def bundle():
    rng = np.random.default_rng(1)
    n = 200
    X = pd.DataFrame({
        "first_yr_1st_sem_gpa": rng.uniform(1, 3, n),
        "dedicated_device": rng.integers(0, 2, n).astype(float),
        "residence_type": rng.choice(["Own Household", "Boarding House",
                                      "With Parents/Family"], n),
    })
    y = (X["first_yr_1st_sem_gpa"] > 2).astype(int)
    pipe = Pipeline([
        ("prep", ColumnTransformer([
            ("num", Pipeline([("imp", SimpleImputer()), ("sc", StandardScaler())]),
             ["first_yr_1st_sem_gpa", "dedicated_device"]),
            ("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")),
                              ("oh", OneHotEncoder(handle_unknown="error"))]),
             ["residence_type"]),
        ])),
        ("clf", LogisticRegression()),
    ]).fit(X, y)
    return {"model": pipe, "feature_names": FEATS,
            "canonical": [model_inputs.resolve(f) for f in FEATS],
            "input_ranges": {}, "categorical": [], "value_maps": {}}


def _df(**over):
    d = {"Student_ID": ["1", "2"],
         "first_yr_1st_sem_gpa": ["2.5", "1.8"],
         "device_availability": ["Dedicated", "Shared"],
         "residence_type": ["boarding house", "Own Household"]}
    d.update(over)
    return pd.DataFrame(d)


def test_plan_reads_pipeline(bundle):
    plan = bp.input_plan(bundle)
    assert plan["residence_type"]["kind"] == "category"
    assert plan["first_yr_1st_sem_gpa"]["kind"] == "number"
    assert not plan["residence_type"]["unknown_ok"]


def test_columns_found_by_alias(bundle):
    cols = bp.find_columns(list(_df().columns), bundle)
    assert cols["dedicated_device"] == "device_availability"
    assert cols["residence_type"] == "residence_type"


def test_text_inputs_encoded(bundle):
    X, problems, _ = bp.build_inputs(_df(), bundle)
    assert problems == [[], []]
    assert X["dedicated_device"].tolist() == [1.0, 0.0]          # Dedicated / Shared
    assert X["residence_type"].tolist() == ["Boarding House", "Own Household"]
    p = bundle["model"].predict_proba(X)[:, 1]
    assert ((0 <= p) & (p <= 1)).all()


def test_unknown_category_is_reported(bundle):
    _, problems, _ = bp.build_inputs(_df(residence_type=["Dorm", "Own Household"]), bundle)
    assert "not a value the model was trained on" in problems[0][0]
    assert problems[1] == []


def test_prefix_match():
    b = {"feature_names": ["first_yr_1st_sem"], "canonical": [None]}
    assert bp.find_columns(["Student_ID", "first_yr_1st_sem_gpa"], b) == {
        "first_yr_1st_sem": "first_yr_1st_sem_gpa"}


def test_binary_text_coded_by_feature_name():
    s = pd.Series(["Shared", "Dedicated", ""])
    out = bp._as_number(s, "shared_device")
    assert out.iloc[0] == 1.0 and out.iloc[1] == 0.0 and np.isnan(out.iloc[2])


def test_readable_labels():
    assert model_inputs.label("hs_strand") == "HS strand"
    assert model_inputs.label("residence_type") == "Residence type"


def test_v2_calibrated_model_with_seven_inputs():
    from sklearn.calibration import CalibratedClassifierCV
    feats = ["first_yr_1st_sem", "household_income_rank", "tes_scholar",
             "internet_access", "shared_device", "residence_type",
             "main_personal_concern"]
    rng = np.random.default_rng(2)
    n = 300
    X = pd.DataFrame({
        "first_yr_1st_sem": rng.uniform(1, 3, n),
        "household_income_rank": rng.integers(1, 8, n).astype(float),
        "tes_scholar": rng.integers(0, 2, n).astype(float),
        "internet_access": rng.integers(0, 2, n).astype(float),
        "shared_device": rng.integers(0, 2, n).astype(float),
        "residence_type": rng.choice(["Own Household", "Boarding House"], n),
        "main_personal_concern": rng.choice(["Not a concern", "Understanding my emotions"], n),
    })
    y = (X["first_yr_1st_sem"] > 2).astype(int)
    cat = ["residence_type", "main_personal_concern"]
    num = [f for f in feats if f not in cat]
    base = Pipeline([("prep", ColumnTransformer([
        ("num", Pipeline([("imp", SimpleImputer()), ("sc", StandardScaler())]), num),
        ("cat", OneHotEncoder(handle_unknown="ignore"), cat)])),
        ("clf", LogisticRegression())])
    model = CalibratedClassifierCV(base, cv=3).fit(X, y)
    b = {"model": model, "feature_names": feats,
         "canonical": [model_inputs.resolve(f) for f in feats],
         "input_ranges": {}, "categorical": [], "value_maps": {}}

    plan = bp.input_plan(b)
    assert [f for f in feats if plan[f]["kind"] == "category"] == cat

    data = pd.DataFrame({
        "Student_ID": ["1", "2"],
        "first_yr_1st_sem_gpa": ["2.4", "1.7"],
        "household_income_level": ["Below ₱9,520.00 per month",
                                   "Above ₱190,400.00 per month"],
        "TES_Grantee": ["Yes", "No"],
        "Internet_Access": ["No", "Yes"],
        "device_availability": ["Shared", "Dedicated"],
        "residence_type": ["boarding house", "Own Household"],
        "personal_concern": ["Not a concern", "Understanding my emotions"],
    })
    X2, problems, cols = bp.build_inputs(data, b)
    assert problems == [[], []]
    assert cols["shared_device"] == "device_availability"
    assert cols["main_personal_concern"] == "personal_concern"
    assert X2["shared_device"].tolist() == [1.0, 0.0]
    assert X2["household_income_rank"].tolist() == [1.0, 7.0]
    p = model.predict_proba(X2)[:, 1]
    assert ((0 <= p) & (p <= 1)).all()
    assert len(bp.contributions(model, X2, b)) == 2
