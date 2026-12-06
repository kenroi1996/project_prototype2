"""Tests for scoring with a registered model bundle (no database needed)."""
import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from services import bundle_predictor as bp
from services import model_inputs

FEATS = ["first_yr_1st_sem", "household_income_level", "entrance_exam_score",
         "internet_access", "device_dedicated", "tes_scholar"]


@pytest.fixture(scope="module")
def bundle():
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.random((300, 6)), columns=FEATS)
    X["household_income_level"] = rng.integers(1, 8, 300).astype(float)
    for c in ("internet_access", "device_dedicated", "tes_scholar"):
        X[c] = (X[c] > 0.5).astype(float)
    y = (X["first_yr_1st_sem"] + rng.normal(0, .2, 300) > .5).astype(int)
    pipe = Pipeline([
        ("prep", ColumnTransformer([("num", Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler())]), FEATS)])),
        ("clf", LogisticRegression())]).fit(X, y)
    return {"kind": "bundle", "model": pipe, "feature_names": FEATS,
            "canonical": [model_inputs.resolve(f) for f in FEATS],
            "input_ranges": {**{f: [0, 1] for f in FEATS},
                             "household_income_level": [1, 7]}}


def _df(**over):
    row = {"first_yr_1st_sem": "0.4", "Household_Income_Level": "Between ₱19,040.00 and ₱38,080.00 per month",
           "Entrance_Exam_Score": "0.6", "internet_access": "Yes",
           "device_dedicated": "no", "TES_Scholar": "1"}
    row.update(over)
    return pd.DataFrame([row])


def test_complete_row_has_no_problems(bundle):
    X, problems, _ = bp.build_inputs(_df(), bundle)
    assert problems == [[]]
    assert X.iloc[0]["internet_access"] == 1.0
    assert X.iloc[0]["device_dedicated"] == 0.0


@pytest.mark.parametrize("over, expected", [
    ({"first_yr_1st_sem": ""}, "First-semester grade: missing"),
    ({"internet_access": "maybe"}, "Internet access: cannot read 'maybe'"),
    ({"Entrance_Exam_Score": "75"}, "Entrance exam score: 75 is outside 0–1"),
])
def test_incomplete_rows_are_explained(bundle, over, expected):
    _, problems, _ = bp.build_inputs(_df(**over), bundle)
    assert expected in problems[0]


def test_missing_column_is_reported(bundle):
    _, problems, _ = bp.build_inputs(_df().drop(columns=["TES_Scholar"]), bundle)
    assert problems[0][0].startswith("TES grant: not in the merged data")


def test_contributions_are_exact_and_add_to_100(bundle):
    X, _, _ = bp.build_inputs(_df(), bundle)
    pipe = bundle["model"]
    base = bp._baseline(pipe, FEATS, X)
    xb = X.copy()
    for f in FEATS:
        xb[f] = base[f]
    full = bp._log_odds(pipe, X)[0]
    parts = sum(full - bp._log_odds(pipe, X.assign(**{f: base[f]}))[0] for f in FEATS)
    assert parts == pytest.approx(full - bp._log_odds(pipe, xb)[0])
    bars = bp.contributions(pipe, X, bundle)[0]
    if bars:
        assert abs(sum(b[3] for b in bars) - 100) <= len(bars)


def test_levels_follow_cutoffs():
    assert bp.classify(0.60, 0.590, 0.503) == "high_risk"
    assert bp.classify(0.590, 0.590, 0.503) == "high_risk"
    assert bp.classify(0.55, 0.590, 0.503) == "moderate_risk"
    assert bp.classify(0.50, 0.590, 0.503) == "low_risk"


@pytest.mark.parametrize("raw, rank", [
    ("Below ₱9,520.00 per month", 1),
    ("Between ₱19,040.00 and ₱38,080.00 per month", 3),
    ("between php 19,040 and php 38,080 per month", 3),   # spacing/₱/.00 ignored
    ("Above ₱190,400.00 per month", 7),
    ("5", 5),
])
def test_income_bands_rank_like_the_notebook(raw, rank):
    assert bp._income(pd.Series([raw])).iloc[0] == rank


@pytest.mark.parametrize("raw", ["Below 10k", "8", "", "high"])
def test_unknown_income_is_missing(raw):
    assert np.isnan(bp._income(pd.Series([raw])).iloc[0])


def test_income_order_matches_notebook_rule():
    import re
    def income_key(v):   # copied from the study notebook
        return 0.0 if v.startswith("Below") else float(
            re.search(r"[\d,]+\.\d+", v).group().replace(",", ""))
    assert list(bp.INCOME_BANDS) == sorted(bp.INCOME_BANDS, key=income_key)
