from __future__ import annotations

from services.system_config import SystemConfig
from services.address_utils import municipality_from_address


def _risk_high_threshold() -> float:
    return SystemConfig.risk_high_threshold()


def _risk_moderate_threshold() -> float:
    return SystemConfig.risk_moderate_threshold()


def classify_risk(score: float, binary_pred=None) -> str:
    """
    Classify a student's risk level from probability score and binary prediction.
    Handles both integer (0/1) and string ('at_risk'/'not_at_risk') predictions.
    """
    risk_high     = _risk_high_threshold()
    risk_moderate = _risk_moderate_threshold()

    _POSITIVE = {1, '1', 'at_risk', 'at-risk', True}
    is_positive = binary_pred in _POSITIVE

    if is_positive:
        return "high_risk" if score >= risk_high else "moderate_risk"
    if score >= risk_high:
        return "high_risk"
    elif score >= risk_moderate:
        return "moderate_risk"
    return "low_risk"


RISK_HIGH_LABEL     = "High Risk"
RISK_MODERATE_LABEL = "Moderate Risk"
RISK_LOW_LABEL      = "Low Risk"


def risk_label(category: str) -> str:
    return {
        "high_risk":     RISK_HIGH_LABEL,
        "moderate_risk": RISK_MODERATE_LABEL,
        "low_risk":      RISK_LOW_LABEL,
    }.get(category, "Unknown")


class PredictionEngine:
    """
    Entry point for scoring. Scoring itself is done by the active model
    bundle (services/bundle_predictor.py); this class keeps the shared
    student-detail extraction (_prepare) and the summary.
    """

    @classmethod
    def run(
        cls,
        model_data:      dict,
        unified_dataset: dict,
        progress_cb      = None,
    ) -> "PredictionResult":

        cb = progress_cb or (lambda s, p: None)

        if not model_data or model_data.get("kind") != "bundle":
            return PredictionResult(success=False, errors=[
                "No prediction model is active. The Guidance admin must register "
                "and activate the model bundle in Model Administration."])
        if not unified_dataset or not unified_dataset.get("rows"):
            return PredictionResult(success=False, errors=[
                "No unified dataset found. Complete Stage 2 (Data Merge) first."])
        from services import bundle_predictor
        return bundle_predictor.run(model_data, unified_dataset, cb)

    # ------------------------------------------------------------------
    # Feature preparation
    # ------------------------------------------------------------------

    @classmethod
    def _prepare(
        cls,
        headers:       list,
        rows:          list,
        feature_names: list,
        target_col:    str,
        preprocessor   = None,
    ) -> tuple[list, list, list, list]:
        """
        Returns (X, student_ids, student_meta, raw_feature_rows).

        raw_feature_rows is a list of dicts {feature_name: float_value}
        containing the PRE-SCALING numeric value for each feature and student.
        These are used by _shap_factors() to produce per-student explanations.
        """

        col_idx   = {h: i for i, h in enumerate(headers)}
        feat_idxs = [col_idx.get(f) for f in feature_names]

        student_id_keywords = [
            "student_id", "id_no", "id", "keyid", "systemcode",
            "student code", "studentid"
        ]
        id_col = next(
            (c for c in headers if c.lower() in student_id_keywords), None
        )
        if not id_col:
            id_col = next(
                (c for c in headers if "id" in c.lower() or "code" in c.lower()),
                headers[0]
            )
        id_idx = col_idx.get(id_col, 0)

        def _idx(*keys):
            for k in keys:
                v = col_idx.get(k)
                if v is not None:
                    return v
            return None

        fname_idx        = _idx("firstname", "first_name", "First_Name",
                                "FIRSTNAME", "FIRST_NAME", "fname", "FNAME",
                                "given_name", "Given_Name", "GIVEN_NAME")
        lname_idx        = _idx("lastname", "last_name", "Last_Name",
                                "LASTNAME", "LAST_NAME", "lname", "LNAME",
                                "surname", "Surname", "SURNAME")
        fullname_idx     = _idx("full_name", "Full_Name", "FULL_NAME",
                                "name", "NAME", "student_name",
                                "Student_Name", "STUDENT_NAME")
        program_idx      = _idx("Program",   "program",    "PROGRAM",   "program_code")
        college_idx      = _idx("College",   "college",    "COLLEGE")
        department_idx   = _idx("Department", "department", "DEPARTMENT")
        gwa_idx          = _idx("Final_Avg_GRD", "final_avg_grd", "FINAL_AVG_GRD")
        abs_idx          = _idx("Attendance_Rate", "absences")
        seccode_idx      = _idx("SecCode",                  "seccode",                  "sec_code")
        year_idx         = _idx("Year",                     "year",                     "year_level")
        sex_idx          = _idx("Sex_code",                 "sex_code",                 "gender", "GENDER")
        address_idx      = _idx("Home_Address",             "home_address",             "HOME_ADDRESS")
        cur_address_idx  = _idx("current_address",          "Current_Address",          "CURRENT_ADDRESS")
        municipality_idx = _idx("Municipality",             "municipality",             "home_municipality", "MUNICIPALITY")
        civil_idx        = _idx("Civil_Status",             "civil_status",             "CIVIL_STATUS")
        birthdate_idx    = _idx("Birthdate",                "birthdate",                "BIRTHDATE")
        yr_enrolled_idx  = _idx("Year_Enrolled",            "year_enrolled",            "YEAR_ENROLLED")
        exam_score_idx   = _idx("Entrance_Exam_Score",      "entrance_exam_score",      "ENTRANCE_EXAM_SCORE")
        income_idx       = _idx("Family_Income",            "family_income_bracket",    "family_income", "FAMILY_INCOME",
                                "household_income_level",   "Household_Income_Level",   "HOUSEHOLD_INCOME_LEVEL",
                                "household_income",         "income_level")
        parent_edu_idx   = _idx("Parent_Highest_Education", "parent_highest_education", "PARENT_HIGHEST_EDUCATION")
        hs_gpa_idx       = _idx("HS_GPA",                   "hs_gpa",                   "HS_GPA")
        yr_grad_idx      = _idx("Year_Graduated",           "year_graduated",           "YEAR_GRADUATED")
        strand_idx       = _idx("SHS_Strand",               "shs_strand",               "SHS_STRAND")
        hs_type_idx      = _idx("HS_Type",                  "hs_type",                  "HS_TYPE")
        honors_idx       = _idx("Graduation_Honors",        "graduation_honors",        "GRADUATION_HONORS")
        hs_school_idx    = _idx("HS_School",                "hs_school",                "HS_SCHOOL", "hs_school_name")
        scholar_idx      = _idx("Scholarship_Applicant",    "scholarship_applicant",    "SCHOLARSHIP_APPLICANT")
        scholar_type_idx = _idx("Scholarship_Type",         "scholarship_type",         "SCHOLARSHIP_TYPE")
        religion_idx     = _idx("Religion",                 "religion",                 "RELIGION")

        _resolved = {
            "program": program_idx, "college": college_idx,
            "department": department_idx,
            "gwa": gwa_idx, "sec_code": seccode_idx, "year_level": year_idx,
            "sex_code": sex_idx, "home_address": address_idx,
            "municipality": municipality_idx, "civil_status": civil_idx,
            "birthdate": birthdate_idx, "year_enrolled": yr_enrolled_idx,
            "entrance_exam_score": exam_score_idx, "family_income": income_idx,
            "parent_edu": parent_edu_idx, "hs_gpa": hs_gpa_idx,
            "year_graduated": yr_grad_idx, "shs_strand": strand_idx,
            "hs_type": hs_type_idx, "honors": honors_idx,
            "hs_school": hs_school_idx, "scholarship": scholar_idx,
            "scholarship_type": scholar_type_idx, "religion": religion_idx,
        }
        _missing = [k for k, v in _resolved.items() if v is None]
        _found   = [k for k, v in _resolved.items() if v is not None]
        print(f"[PredictionEngine] Resolved {len(_found)}/{len(_resolved)} meta columns")
        if _missing:
            print(f"[PredictionEngine] NULL columns (not in headers): {_missing}")

        X_raw         = []
        X             = []
        student_ids   = []
        student_meta  = []
        raw_feat_rows = []   # list of {feature_name: float} per student

        def _cell(row, idx):
            if idx is not None and idx < len(row):
                return str(row[idx]).strip()
            return ""

        from services.data_store import DataStore
        raw_meta: dict = DataStore.get().raw_meta_snapshot or {}

        # Normalise snapshot keys: strip whitespace + remove '.0' suffix
        # that pandas adds when reading numeric-looking IDs from Excel.
        def _norm_sid(raw_sid: str) -> str:
            s = str(raw_sid).strip()
            return s[:-2] if s.endswith(".0") else s

        raw_meta_norm: dict = {_norm_sid(k): v for k, v in raw_meta.items()}

        for row in rows:
            sid = _norm_sid(_cell(row, id_idx) or "")
            if not sid or sid in ("", "nan", "None"):
                continue

            raw_feature_row = {}
            float_feature_row = []
            raw_vals: dict[str, float] = {}

            for feat, idx in zip(feature_names, feat_idxs):
                if idx is None or idx >= len(row):
                    raw_feature_row[feat] = ""
                    float_feature_row.append(0.0)
                    raw_vals[feat] = 0.0
                else:
                    val = row[idx].strip()
                    raw_feature_row[feat] = val
                    try:
                        fval = float(val)
                    except ValueError:
                        fval = 0.0
                    float_feature_row.append(fval)
                    raw_vals[feat] = fval

            X_raw.append(raw_feature_row)
            X.append(float_feature_row)
            raw_feat_rows.append(raw_vals)
            student_ids.append(sid)

            first_name = _cell(row, fname_idx)
            last_name  = _cell(row, lname_idx)
            snap = raw_meta_norm.get(sid, {})

            # Try snapshot for first/last name
            if not first_name:
                first_name = (
                    snap.get("First_Name") or snap.get("FIRSTNAME")
                    or snap.get("firstname") or snap.get("first_name")
                    or snap.get("fname") or snap.get("given_name") or ""
                )
            if not last_name:
                last_name = (
                    snap.get("Last_Name") or snap.get("LASTNAME")
                    or snap.get("lastname") or snap.get("last_name")
                    or snap.get("lname") or snap.get("surname") or ""
                )

            # Try combined full_name column as last resort
            full_name = f"{first_name} {last_name}".strip()
            if not full_name:
                full_name = (
                    _cell(row, fullname_idx)
                    or snap.get("full_name") or snap.get("FULL_NAME")
                    or snap.get("student_name") or snap.get("STUDENT_NAME")
                    or snap.get("name") or snap.get("NAME") or sid
                )

            meta = {
                # Displayed identifier is the student ID only — real
                # names are never shown in the UI, per the anonymization
                # requirement. first_name/last_name below are still
                # captured and passed through separately so
                # RiskPersistenceService can correctly encrypt and store
                # the real name in dim_student; this "name" field is
                # display-only and intentionally never the real name.
                "name":    sid,
                "program": _cell(row, program_idx) or snap.get("Program") or "—",
                "college": _cell(row, college_idx) or snap.get("College") or "—",
                "department": (_cell(row, department_idx)
                               or snap.get("Department") or snap.get("DEPARTMENT") or ""),
                "gwa":     _cell(row, gwa_idx)     or snap.get("Final_Avg_GRD") or "—",
                "absences":_cell(row, abs_idx)     or "—",
                "first_name":               first_name,
                "last_name":                last_name,
                "sex_code":                 _cell(row, sex_idx)         or snap.get("Sex_code", ""),
                "birthdate":                _cell(row, birthdate_idx)   or snap.get("Birthdate", ""),
                "civil_status":             _cell(row, civil_idx)       or snap.get("Civil_Status", ""),
                "home_address":             _cell(row, address_idx)     or snap.get("Home_Address", ""),
                "current_address":          _cell(row, cur_address_idx),
                # No municipality column? Take the town from the address
                # ("Malingin, Daanbantayan, Cebu" -> "Daanbantayan").
                "home_municipality":        (_cell(row, municipality_idx)
                                             or snap.get("Municipality", "")
                                             or municipality_from_address(
                                                 _cell(row, address_idx) or snap.get("Home_Address", ""))
                                             or municipality_from_address(_cell(row, cur_address_idx))),
                "family_income_bracket":    _cell(row, income_idx)      or snap.get("Family_Income", ""),
                "parent_highest_education": _cell(row, parent_edu_idx)  or snap.get("Parent_Highest_Education", ""),
                "hs_school_name":           _cell(row, hs_school_idx)   or snap.get("HS_School", ""),
                "hs_type":                  _cell(row, hs_type_idx)     or snap.get("HS_Type", ""),
                "shs_strand":               _cell(row, strand_idx)      or snap.get("SHS_Strand", ""),
                "graduation_honors":        _cell(row, honors_idx)      or snap.get("Graduation_Honors", ""),
                "scholarship_type":         _cell(row, scholar_type_idx)or snap.get("Scholarship_Type", ""),
                "religion":                 _cell(row, religion_idx)    or snap.get("Religion", ""),
                "sec_code":                 _cell(row, seccode_idx)      or snap.get("SecCode", ""),
                "year_level":               _cell(row, year_idx)         or snap.get("Year", ""),
                "entrance_exam_score":      _cell(row, exam_score_idx)   or "",
                "hs_gpa":                   _cell(row, hs_gpa_idx)       or snap.get("HS_GPA", ""),
                "year_enrolled":            _cell(row, yr_enrolled_idx)  or snap.get("Year_Enrolled", ""),
                "year_graduated":           _cell(row, yr_grad_idx)      or snap.get("Year_Graduated", ""),
                "family_income":            _cell(row, income_idx)       or snap.get("Family_Income", ""),
                "scholarship_applicant":    _cell(row, scholar_idx)      or snap.get("Scholarship_Applicant", ""),
            }
            student_meta.append(meta)

        # ── pd.get_dummies fallback (no preprocessor — mirrors TrainingEngine) ─
        # TrainingEngine uses pd.get_dummies on categoricals rather than a fitted
        # LabelEncoder preprocessor. When no preprocessor is saved we replicate
        # that encoding here so categoricals are not silently converted to 0.0.
        if preprocessor is None and X_raw and feature_names:
            import pandas as pd
            import numpy as np

            _CATEGORICAL = {"Program", "Age_Group", "Distance_Bucket", "Strand_Program_Match"}

            try:
                df_raw = pd.DataFrame(X_raw, columns=feature_names)

                # Force numeric on continuous columns
                num_cols = [c for c in feature_names if c not in _CATEGORICAL]
                for col in num_cols:
                    if col in df_raw.columns:
                        df_raw[col] = pd.to_numeric(
                            df_raw[col], errors="coerce"
                        ).fillna(0.0)

                # One-hot encode categoricals — same as TrainingEngine
                cat_present = [c for c in _CATEGORICAL if c in df_raw.columns]
                if cat_present:
                    df_raw = pd.get_dummies(df_raw, columns=cat_present, dtype=float)

                df_raw = df_raw.fillna(0.0)

                # Align to the model's stored feature_names (includes dummy cols
                # produced during training). Missing → 0, extra → dropped.
                missing_cols = [c for c in feature_names if c not in df_raw.columns]
                aligned_cols = [c for c in feature_names if c in df_raw.columns]

                for mc in missing_cols:
                    df_raw[mc] = 0.0

                df_raw = df_raw[feature_names]
                df_raw = df_raw.fillna(0.0)

                import numpy as np
                X_arr = np.array(df_raw.values, dtype=float)
                X_arr = np.nan_to_num(X_arr, nan=0.0, posinf=0.0, neginf=0.0)
                X = X_arr.tolist()

                print(
                    f"[PredictionEngine] get_dummies encoding — "
                    f"{len(aligned_cols)}/{len(feature_names)} matched, "
                    f"{len(missing_cols)} defaulted to 0"
                )

            except Exception as enc_exc:
                print(f"[PredictionEngine] get_dummies fallback failed: {enc_exc}")

        # ── Apply preprocessor (encode + scale) if available ─────────────────
        if preprocessor is not None and X_raw and feature_names:
            import pandas as pd
            try:
                df_pred = pd.DataFrame(X_raw, columns=feature_names)

                for col, le in preprocessor._encoders.items():
                    if col in df_pred.columns:
                        filled = df_pred[col].fillna("__MISSING__").astype(str)
                        known  = set(le.classes_)
                        filled = filled.apply(
                            lambda v: v if v in known else le.classes_[0]
                        )
                        df_pred[col] = le.transform(filled)
                    else:
                        df_pred[col] = 0

                for col in df_pred.columns:
                    df_pred[col] = pd.to_numeric(
                        df_pred[col], errors="coerce"
                    ).fillna(0.0)

                df_pred = df_pred.fillna(0.0)

                if preprocessor._scaler is not None and preprocessor._numerical_columns:
                    scale_cols = [c for c in preprocessor._numerical_columns
                                  if c in df_pred.columns]
                    if scale_cols:
                        import numpy as _np
                        scale_df = pd.DataFrame(
                            df_pred[scale_cols].values, columns=scale_cols
                        )
                        scaled = preprocessor._scaler.transform(scale_df)
                        scaled = _np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0)
                        df_pred[scale_cols] = scaled

                df_pred = df_pred.fillna(0.0)

                avail = [f for f in feature_names if f in df_pred.columns]
                if len(avail) == len(feature_names):
                    X = df_pred[feature_names].values.tolist()
                elif avail:
                    X = df_pred[avail].values.tolist()

                import numpy as _np2
                X_arr = _np2.array(X, dtype=float)
                nan_count = _np2.isnan(X_arr).sum()
                if nan_count > 0:
                    print(f"[PredictionEngine] WARNING: {nan_count} NaN in X "
                          f"after preprocessing — filling with 0")
                    X_arr = _np2.nan_to_num(X_arr, nan=0.0)
                    X = X_arr.tolist()

                print(f"[PredictionEngine] Preprocessor applied — "
                      f"{len(avail)}/{len(feature_names)} features encoded+scaled")

            except Exception as prep_exc:
                print(f"[PredictionEngine] WARNING: preprocessor failed "
                      f"({prep_exc}), using raw float values")

        return X, student_ids, student_meta, raw_feat_rows

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    @staticmethod
    def _build_summary(predictions: list) -> "PredictionSummary":
        total    = len(predictions)
        high     = sum(1 for p in predictions if p["category"] == "high_risk")
        moderate = sum(1 for p in predictions if p["category"] == "moderate_risk")
        low      = sum(1 for p in predictions if p["category"] == "low_risk")
        avg_score = (
            round(sum(p["score"] for p in predictions) / total, 1)
            if total else 0.0
        )
        by_college: dict[str, dict] = {}
        for p in predictions:
            col = p["college"]
            if col not in by_college:
                by_college[col] = {"total": 0, "high": 0, "moderate": 0}
            by_college[col]["total"] += 1
            if p["category"] == "high_risk":
                by_college[col]["high"] += 1
            elif p["category"] == "moderate_risk":
                by_college[col]["moderate"] += 1

        return PredictionSummary(
            total         = total,
            high_risk     = high,
            moderate_risk = moderate,
            low_risk      = low,
            avg_score     = avg_score,
            by_college    = by_college,
        )


# =====================================
# RESULT CLASSES
# =====================================

class PredictionSummary:
    def __init__(
        self,
        total:         int   = 0,
        high_risk:     int   = 0,
        moderate_risk: int   = 0,
        low_risk:      int   = 0,
        avg_score:     float = 0.0,
        by_college:    dict  = None,
    ):
        self.total         = total
        self.high_risk     = high_risk
        self.moderate_risk = moderate_risk
        self.low_risk      = low_risk
        self.avg_score     = avg_score
        self.by_college    = by_college or {}

    @property
    def high_risk_pct(self) -> float:
        return round(self.high_risk / self.total * 100, 1) if self.total else 0.0

    @property
    def overall_risk_score(self) -> str:
        return f"{self.avg_score}%"


class PredictionResult:
    def __init__(
        self,
        success:     bool               = False,
        predictions: list               = None,
        summary:     "PredictionSummary" = None,
        errors:      list               = None,
        is_mock:     bool               = False,
    ):
        self.success     = success
        self.predictions = predictions or []
        self.summary     = summary or PredictionSummary()
        self.errors      = errors or []
        self.is_mock     = is_mock