"""Regression tests for the fixes made after the functional test run
(worksheet TC-07, TC-15, TC-21, TC-22)."""
from services.database_service import check_upload_columns, required_columns
from services import model_bundle

_APP = None


# TC-07: missing columns the active model needs are named at upload
def test_registrar_missing_first_sem_grade_is_named():
    feats = ["first_yr_1st_sem", "entrance_exam_score"]
    assert required_columns("registrar", feats) == ["first_yr_1st_sem"]
    check = check_upload_columns("registrar", ["student_id", "lastname"], feats)
    assert check["has_id"] and check["missing_required"] == ["first_yr_1st_sem"]


def test_no_model_means_only_the_id_is_required():
    check = check_upload_columns("registrar", ["student_id"], [])
    assert check["missing_required"] == []


def test_columns_that_supply_inputs_under_another_name():
    assert required_columns("sao", ["tes_grantee"]) == ["TES_AWARD_NO"]
    assert required_columns("guidance", ["household_income"]) == ["family_income_bracket"]


# TC-15: inputs that match no known input and no column are refused
def test_unknown_inputs_without_a_column_are_listed(monkeypatch):
    monkeypatch.setattr(model_bundle, "available_columns",
                        lambda conn=None: ["Student_ID", "residence_type", "Program"])
    assert model_bundle.unmatched_inputs(["shoe_size", "residence_type"]) == ["shoe_size"]


# TC-22: the score is called a probability only for calibrated models
def test_calibration_flag_and_wording():
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.linear_model import LogisticRegression
    import numpy as np
    X = np.array([[0.0], [1.0], [2.0], [3.0], [4.0], [5.0]]); y = [0, 0, 0, 1, 1, 1]
    assert model_bundle.is_calibrated(CalibratedClassifierCV(LogisticRegression(), cv=2).fit(X, y))
    assert not model_bundle.is_calibrated(LogisticRegression().fit(X, y))
    assert model_bundle.meta_is_calibrated({"model_name": "CalibratedClassifierCV, 7 inputs (v2)"})
    assert not model_bundle.meta_is_calibrated({"model_name": "Logistic regression, 6 inputs",
                                                "calibrated": False})
    assert model_bundle.score_name(True) == "Calibrated probability"
    assert model_bundle.score_name(False) == "Risk score"


# TC-21: the college chart's Moderate bar excludes Low-risk students
def test_college_chart_counts_moderate_on_its_own():
    global _APP
    from PyQt6.QtWidgets import QApplication
    _APP = QApplication.instance() or QApplication([])   # keep a reference
    from ui.components.chart_widgets import RiskAnalyticsChart
    ch = RiskAnalyticsChart()
    ch.update_chart({"CTE": {"total": 15, "high": 2, "moderate": 5}})
    sets = ch.chart().series()[0].barSets()
    assert [s.at(0) for s in sets] == [2, 5]
