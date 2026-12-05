"""model_v2-style bundle: seven inputs (two categorical), Platt-calibrated
wrapper, linear SHAP from a saved training mean. Built here the same way the
study notebooks build it, on random data (no study data is used)."""
import io

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from services import bundle_predictor as bp
from services import model_bundle, model_inputs

NUM = ["first_yr_1st_sem", "income_level", "tes_grantee", "internet_access", "device_shared"]
CAT = ["residence_type", "personal_concern"]
FEATS = NUM + CAT
RES = ["Boarding House", "Own Household", "Unknown", "With Parents/Family"]
CON = ["Financial concern", "Not a concern", "Dealing with anger"]


def _train(n=400, seed=0):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({
        "first_yr_1st_sem": rng.uniform(1, 5, n),
        "income_level": rng.integers(1, 8, n).astype(float),
        "tes_grantee": rng.integers(0, 2, n).astype(float),
        "internet_access": rng.integers(0, 2, n).astype(float),
        "device_shared": rng.integers(0, 2, n).astype(float),
        "residence_type": rng.choice(RES, n),
        "personal_concern": rng.choice(CON, n),
    })
    y = ((X["first_yr_1st_sem"] > 3) ^ (rng.random(n) < .2)).astype(int)
    return X, y


@pytest.fixture(scope="module")
def data():
    X, y = _train()
    base = Pipeline([
        ("prep", ColumnTransformer([
            ("num", Pipeline([("impute", SimpleImputer(strategy="median")),
                              ("scale", StandardScaler())]), NUM),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CAT)])),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=1000))])
    final = CalibratedClassifierCV(base, method="sigmoid", cv=5, ensemble=False).fit(X, y)
    explain = final.calibrated_classifiers_[0].estimator
    return {"model": final, "explain_model": explain, "features": FEATS,
            "numeric": NUM, "categorical": CAT, "version": "v2",
            "shap_background_mean": explain.named_steps["prep"].transform(X).mean(axis=0),
            "threshold": 0.338,
            "threshold_table": [
                {"flag_share": "20%", "probability_threshold": 0.408},
                {"flag_share": "30%", "probability_threshold": 0.338},
                {"flag_share": "40%", "probability_threshold": 0.29}],
            "_X": X}


@pytest.fixture
def bundle_file(data, tmp_path, monkeypatch):
    monkeypatch.setattr(model_bundle.AuthService, "is_admin", staticmethod(lambda: True))
    d = {k: v for k, v in data.items() if k != "_X"}
    path = tmp_path / "model_v2.joblib"
    joblib.dump(d, path)
    return path


def _loaded(data):
    """What load_active returns, without a database."""
    d = joblib.load(io.BytesIO(_dump(data)))
    return {"kind": "bundle", "model": d["model"], "feature_names": d["features"],
            "canonical": [model_inputs.resolve(f) for f in d["features"]],
            "numeric": d["numeric"], "categorical": d["categorical"],
            "explain_model": bp.explain_pipeline(d),
            "shap_background_mean": d["shap_background_mean"], "input_ranges": {}}


def _dump(data):
    buf = io.BytesIO()
    joblib.dump({k: v for k, v in data.items() if k != "_X"}, buf)
    return buf.getvalue()


def _merged(**over):
    """One row as the merge engine produces it (unified column names)."""
    row = {"Student_ID": "1", "First_Yr_1st_Sem": "3.4",
           "Family_Income": "Below ₱9,520.00 per month", "TES_Grantee": "No",
           "Internet_Access": "No", "Device_Availability": "Shared",
           "Residence_Type": "boarding house", "Personal_Concern": "Financial concern"}
    row.update(over)
    return pd.DataFrame([row])


def test_every_v2_input_is_recognised():
    assert all(model_inputs.resolve(f) for f in FEATS)


def test_v2_bundle_passes_every_check(bundle_file):
    rep = model_bundle.inspect_bundle(str(bundle_file))
    failed = [(c.label, c.detail) for c in rep.checks if not c.ok]
    assert rep.ok, failed
    assert rep.meta["thresholds"] == {"high": 0.408, "moderate": 0.29}
    assert rep.meta["threshold_table"][1]["threshold"] == 0.338
    assert rep.meta["model_name"].startswith("Logistic regression (calibrated)")


def test_explicit_thresholds_win(data, tmp_path, monkeypatch):
    monkeypatch.setattr(model_bundle.AuthService, "is_admin", staticmethod(lambda: True))
    d = {k: v for k, v in data.items() if k != "_X"}
    d["thresholds"] = {"high": 0.36, "moderate": 0.28}
    p = tmp_path / "m.joblib"; joblib.dump(d, p)
    assert model_bundle.inspect_bundle(str(p)).meta["thresholds"] == {"high": 0.36, "moderate": 0.28}


def test_categorical_bundle_without_background_is_rejected(data, tmp_path, monkeypatch):
    monkeypatch.setattr(model_bundle.AuthService, "is_admin", staticmethod(lambda: True))
    d = {k: v for k, v in data.items() if k not in ("_X", "shap_background_mean")}
    p = tmp_path / "m.joblib"; joblib.dump(d, p)
    rep = model_bundle.inspect_bundle(str(p))
    assert not rep.ok
    assert any(c.label == "Contributing factors can be shown" and not c.ok for c in rep.checks)


def test_merged_row_is_encoded_like_the_notebook(data):
    X, problems, _ = bp.build_inputs(_merged(), _loaded(data))
    assert problems == [[]]
    r = X.iloc[0]
    assert (r["income_level"], r["tes_grantee"], r["internet_access"], r["device_shared"]) == (1, 0, 0, 1)
    assert r["residence_type"] == "Boarding House"          # case fixed to the training spelling
    assert r["personal_concern"] == "Financial concern"


@pytest.mark.parametrize("over, expected", [
    ({"Personal_Concern": ""}, "Main personal concern: missing"),
    ({"Personal_Concern": "Homesick"}, "Main personal concern: cannot read 'Homesick'"),
    ({"Device_Availability": ""}, "Shared device: missing"),
])
def test_unreadable_v2_inputs_are_explained(data, over, expected):
    _, problems, _ = bp.build_inputs(_merged(**over), _loaded(data))
    assert expected in problems[0]


def test_blank_residence_becomes_unknown_like_the_notebook(data):
    X, problems, _ = bp.build_inputs(_merged(Residence_Type=""), _loaded(data))
    assert problems == [[]] and X.iloc[0]["residence_type"] == "Unknown"


def test_other_device_answers_are_not_shared(data):
    X, _, _ = bp.build_inputs(_merged(Device_Availability="Own device"), _loaded(data))
    assert X.iloc[0]["device_shared"] == 0


def test_linear_shap_adds_up_to_the_logit(data):
    b = _loaded(data)
    X = data["_X"].iloc[:50].reset_index(drop=True)
    phi = bp.linear_shap(b, X)
    explain = b["explain_model"]
    logit = explain.decision_function(X)
    base = explain.named_steps["clf"].intercept_[0] + float(
        np.dot(b["shap_background_mean"], explain.named_steps["clf"].coef_[0]))
    assert np.allclose(phi.sum(axis=1).to_numpy() + base, logit)
    assert list(phi.columns) == FEATS


def test_bars_keep_the_ui_format(data):
    b = _loaded(data)
    X, _, _ = bp.build_inputs(_merged(), b)
    bars = bp.contributions(b["model"], X, b)[0]
    assert bars and all(len(t) == 4 for t in bars)
    assert abs(sum(t[3] for t in bars) - 100) <= len(bars)
    labels = {t[0]: t[2] for t in bars}
    if "device_shared" in labels:
        assert labels["device_shared"] == "Yes"
    if "residence_type" in labels:
        assert labels["residence_type"] == "Boarding House"


def test_v2_scores_are_the_calibrated_probability(data):
    b = _loaded(data)
    X, _, _ = bp.build_inputs(_merged(), b)
    p = b["model"].predict_proba(X)[:, 1]
    assert 0 < p[0] < 1
