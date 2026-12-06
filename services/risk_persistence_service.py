from __future__ import annotations

import json

from services.encryption_utils import encrypt_field
from services.address_utils import municipality_from_address

_FEATURE_HUMAN_LABELS = {
    "Entrance_Exam_Score":      "Entrance Exam Score",
    "entrance_exam_score":      "Entrance Exam Score",
    "HS_GPA":                   "High School GPA",
    "high_school_gpa":          "High School GPA",
    "Financial_Stress":         "Financial Stress Index",
    "Financial_Stress_Index":   "Financial Stress Index",
    "First_Gen_Student":        "First-Generation Student",
    "Gap_Years":                "Gap Years Before College",
    "Distance_Bucket":          "Distance from Campus",
    "Distance_KM":              "Distance from Campus",
    "Strand_Program_Match":     "SHS Strand–Program Alignment",
    "Strand_Program_Alignment": "SHS Strand–Program Alignment",
    "Has_Scholarship":          "Has Scholarship",
    "Has_HS_Honors":            "Graduated with HS Honors",
    "Graduation_Honors":        "Graduated with HS Honors",
    "Private_HS":               "Attended Private High School",
    "HS_Type_Private":          "Attended Private High School",
    "Age_At_Enrollment":        "Age at Enrollment",
    "Age_Group":                "Age at Enrollment",
}


def _extract_primary_factor(pred: dict) -> str | None:
    factors = pred.get("shap_factors") or []
    if not factors:
        return pred.get("factor") or None
    top = factors[0]
    if len(top) == 4:
        return str(top[1])
    if len(top) == 2:
        label_or_feat = str(top[0])
        human = _FEATURE_HUMAN_LABELS.get(label_or_feat)
        return human if human else label_or_feat
    return None


def _shap_factors_to_json(pred: dict) -> str:
    """
    Serialize pred["shap_factors"] verbatim to a JSON string for storage.

    Stored exactly as PredictionEngine produces it — a list of
    [feature_name, human_label, formatted_value, pct] — so the load side
    can reconstruct each student's breakdown with no reshaping.
    """
    factors = pred.get("shap_factors") or []
    try:
        return json.dumps(list(factors))
    except (TypeError, ValueError):
        return "[]"


def _to_numeric(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if s in ("", "nan", "None", "null", "NULL", "—", "-"):
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _score_to_db(pred_score) -> float:
    """
    Convert pred["score"] (always 0–100 from PredictionEngine) to a
    0–1 probability for DB storage.

    Never uses a conditional — the contract is that PredictionEngine
    always emits 0-100, so we always divide by 100.
    """
    raw = _to_numeric(pred_score) or 0.0
    return round(max(0.0, min(1.0, raw / 100.0)), 6)


def _split_name(full_name: str) -> tuple[str, str]:
    """Split 'First Last' into (first, last). Handles single-word names."""
    parts = full_name.strip().split(None, 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return parts[0] if parts else "", ""


def _int(value) -> int | None:
    n = _to_numeric(value)
    return int(n) if n is not None else None


def _clean(value) -> str | None:
    v = str(value or "").strip()
    return None if v.lower() in {"", "—", "none", "nan", "unknown", "null", "n/a", "-"} else v


# Staging fields (row_data keys per office) used to fill dim_student when
# the merged prediction row does not carry them.
_STAGING_FIELDS = {
    "registrar": {"home_municipality": "municipality", "shs_strand": "shs_strand",
                  "hs_type": "hs_type", "graduation_honors": "graduation_honors",
                  "hs_school_name": "hs_school", "first_name": "firstname",
                  "last_name": "lastname"},
    "guidance":  {"family_income_bracket": "family_income_bracket",
                  "parent_highest_education": "parent_highest_education",
                  "home_municipality": "home_municipality",
                  "first_name": "first_name", "last_name": "last_name"},
    "sao":       {"scholarship_type": "scholarship_type"},
    "mis":       {"sex_code": "sex_code", "civil_status": "civil_status",
                  "religion": "religion"},
}

_PRED_KEYS = {
    "shs_strand":               ("SHS_Strand", "shs_strand"),
    "hs_type":                  ("HS_Type", "hs_type"),
    "graduation_honors":        ("Graduation_Honors", "graduation_honors"),
    "hs_school_name":           ("HS_School", "hs_school_name"),
    "sex_code":                 ("Sex_Code", "sex_code"),
    "civil_status":             ("Civil_Status", "civil_status"),
    "home_municipality":        ("Home_Municipality", "home_municipality",
                                 "Municipality", "municipality"),
    "family_income_bracket":    ("Family_Income_Bracket", "family_income_bracket",
                                 "Family_Income", "family_income"),
    "parent_highest_education": ("Parent_Highest_Education", "parent_highest_education",
                                 "Parent_Edu"),
    "scholarship_type":         ("Scholarship_Type", "scholarship_type"),
    "religion":                 ("Religion", "religion"),
}
_STUDENT_COLS = list(_PRED_KEYS)


class RiskPersistenceService:
    """Save prediction results to fact_prediction_result, filling the
    college / department / program / section / student dimensions."""

    @staticmethod
    def save_predictions(
        predictions:   list,
        model_id:      str,
        academic_year: str,
        semester:      str | int,
        model_db_id:   int | None = None,
    ) -> dict:
        """
        model_id is the readable model tag (kept for logs); model_db_id is
        model_registry.model_id. When it is not given, the active model's id
        is used.
        """
        from services.data_store import DataStore
        from services.system_config import SystemConfig
        conn = DataStore.get().db_conn
        if not conn:
            print("[RiskPersistence] No DB connection — skipping save.")
            return {"success": False, "inserted": 0, "errors": 0}

        try:
            term_key = SystemConfig.ensure_term(conn, academic_year, int(semester))
            with conn.cursor() as cur:
                if model_db_id is None:
                    cur.execute("SELECT model_id FROM public.model_registry "
                                "WHERE is_active ORDER BY created_at DESC LIMIT 1")
                    row = cur.fetchone()
                    model_db_id = row[0] if row else None
                cur.execute("SELECT risk_level_id, LOWER(risk_label) FROM public.dim_risk_level")
                levels = {label: rid for rid, label in cur.fetchall()}
            conn.commit()
            print(f"[RiskPersistence] term_key={term_key} ({academic_year}, sem "
                  f"{semester}), model_id={model_db_id}")

            ctx = _SaveContext(term_key, model_db_id, levels)
            inserted = errors = 0
            with conn.cursor() as cur:
                for pred in predictions:
                    # A savepoint per student: one bad row is skipped instead
                    # of aborting the transaction for everyone after it.
                    cur.execute("SAVEPOINT one_student")
                    try:
                        if RiskPersistenceService._upsert_one(cur, pred, ctx):
                            inserted += 1
                        cur.execute("RELEASE SAVEPOINT one_student")
                    except Exception as e:
                        cur.execute("ROLLBACK TO SAVEPOINT one_student")
                        # Rows added inside the rolled-back savepoint are
                        # gone, so forget their cached keys.
                        ctx.forget()
                        errors += 1
                        if errors <= 3:
                            print(f"[RiskPersistence] Row error "
                                  f"(id={pred.get('student_id')}): {e}")
            conn.commit()
            print(f"[RiskPersistence] Done — inserted={inserted}, errors={errors}, "
                  f"term_key={term_key}")
            return {"success": True, "inserted": inserted, "errors": errors}

        except Exception as e:
            print(f"[RiskPersistence] FATAL: {e}")
            try:
                conn.rollback()
            except Exception:
                pass
            return {"success": False, "inserted": 0, "errors": 0}

    # ── Dimensions ────────────────────────────────────────────────────

    @staticmethod
    def _college(cur, ctx, value) -> int | None:
        name = _clean(value)
        if not name:
            return None
        code = name[:20]
        if code not in ctx.colleges:
            cur.execute(
                "INSERT INTO public.dim_college (college_code, college_name) "
                "VALUES (%s, %s) ON CONFLICT (college_code) DO UPDATE "
                "SET college_name = COALESCE(dim_college.college_name, EXCLUDED.college_name) "
                "RETURNING college_key", (code, name[:150]))
            ctx.colleges[code] = cur.fetchone()[0]
        return ctx.colleges[code]

    @staticmethod
    def _department(cur, ctx, value, college_key, college=None) -> int | None:
        name = _clean(value)
        if not name:
            # No DEPARTMENT in the MIS file: keep the program linked to its
            # college (the ERD reaches college only through department)
            # with a clearly named placeholder department.
            college = _clean(college)
            if college_key is None or not college:
                return None
            name = f"{college} (no department given)"
            code = f"{college[:13]}-NODEPT"
        else:
            code = name[:20]
        if code not in ctx.departments:
            cur.execute(
                "INSERT INTO public.dim_department "
                "(department_code, department_name, college_key) VALUES (%s, %s, %s) "
                "ON CONFLICT (department_code) DO UPDATE SET "
                "college_key = COALESCE(dim_department.college_key, EXCLUDED.college_key) "
                "RETURNING department_key", (code, name[:150], college_key))
            ctx.departments[code] = cur.fetchone()[0]
        return ctx.departments[code]

    @staticmethod
    def _program(cur, ctx, value, department_key) -> int | None:
        name = _clean(value)
        if not name:
            return None
        code = name[:50]
        if code not in ctx.programs:
            cur.execute(
                "INSERT INTO public.dim_program (program_code, program_name, department_key) "
                "VALUES (%s, %s, %s) ON CONFLICT (program_code) DO UPDATE SET "
                "department_key = COALESCE(dim_program.department_key, EXCLUDED.department_key) "
                "RETURNING program_key", (code, name[:255], department_key))
            ctx.programs[code] = cur.fetchone()[0]
        return ctx.programs[code]

    @staticmethod
    def _section(cur, ctx, program_key, value, year_level) -> int | None:
        name = _clean(value)
        if not name or program_key is None:
            return None
        key = (program_key, name[:50], year_level)
        if key not in ctx.sections:
            cur.execute(
                "INSERT INTO public.dim_section (program_key, section_name, year_level) "
                "VALUES (%s, %s, %s) ON CONFLICT ON CONSTRAINT uq_section DO UPDATE "
                "SET section_name = EXCLUDED.section_name RETURNING section_key", key)
            ctx.sections[key] = cur.fetchone()[0]
        return ctx.sections[key]

    @staticmethod
    def _staging(cur, ctx, student_id: str) -> dict:
        """This student's uploaded rows for the term, by office."""
        cur.execute("SELECT office, row_data FROM public.stg_office_upload "
                    "WHERE term_key = %s AND student_id = %s",
                    (ctx.term_key, student_id))
        return {office: (data or {}) for office, data in cur.fetchall()}

    @staticmethod
    def _student(cur, ctx, pred: dict) -> int | None:
        """Add or update the student in dim_student. Existing values are
        never overwritten with blanks."""
        student_id = _clean(pred.get("student_id"))
        if not student_id:
            return None
        vals = {col: next((v for v in (_clean(pred.get(k)) for k in keys) if v), None)
                for col, keys in _PRED_KEYS.items()}
        first = _clean(pred.get("first_name"))
        last  = _clean(pred.get("last_name"))
        if any(v is None for v in vals.values()) or not first or not last:
            stg = RiskPersistenceService._staging(cur, ctx, student_id)
            for office, fields in _STAGING_FIELDS.items():
                data = stg.get(office) or {}
                for col, key in fields.items():
                    v = _clean(data.get(key))
                    if not v:
                        continue
                    if col == "first_name":
                        first = first or v
                    elif col == "last_name":
                        last = last or v
                    elif vals.get(col) is None:
                        vals[col] = v
        if vals.get("home_municipality") is None:
            # No municipality column: take the town from the address.
            town = (municipality_from_address(pred.get("home_address"))
                    or municipality_from_address(pred.get("current_address")))
            if not town:
                stg_all = RiskPersistenceService._staging(cur, ctx, student_id)
                for office in ("mis", "guidance", "registrar", "sao"):
                    data = stg_all.get(office) or {}
                    town = next((municipality_from_address(v) for k, v in data.items()
                                 if "address" in str(k).lower()
                                 and municipality_from_address(v)), "")
                    if town:
                        break
            vals["home_municipality"] = _clean(town)
        cols = ["student_id", "first_name", "last_name"] + _STUDENT_COLS
        params = [student_id[:50], encrypt_field(first), encrypt_field(last)] + \
                 [vals[c] for c in _STUDENT_COLS]
        updates = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, dim_student.{c})"
                            for c in cols[1:])
        cur.execute(
            f"INSERT INTO public.dim_student ({', '.join(cols)}) "
            f"VALUES ({', '.join(['%s'] * len(cols))}) "
            f"ON CONFLICT (student_id) DO UPDATE SET {updates} "
            "RETURNING student_key", params)
        return cur.fetchone()[0]

    # ── Fact ──────────────────────────────────────────────────────────

    @staticmethod
    def _risk_level_id(ctx, pred: dict) -> int | None:
        cat = str(pred.get("category") or pred.get("label") or "").lower()
        for prefix in ("high", "moderate", "low"):
            if cat.startswith(prefix) or (prefix == "moderate" and "medium" in cat):
                return next((rid for label, rid in ctx.levels.items()
                             if label.startswith(prefix)), None)
        return None

    @staticmethod
    def _upsert_one(cur, pred: dict, ctx) -> bool:
        student_key = RiskPersistenceService._student(cur, ctx, pred)
        if student_key is None:
            return False
        year_level  = _int(pred.get("year_level"))
        college_key = RiskPersistenceService._college(cur, ctx, pred.get("college"))
        dept_key    = RiskPersistenceService._department(
            cur, ctx, pred.get("department"), college_key, pred.get("college"))
        program_key = RiskPersistenceService._program(
            cur, ctx, pred.get("program"), dept_key)
        section_key = RiskPersistenceService._section(
            cur, ctx, program_key,
            pred.get("sec_code") or pred.get("SecCode") or pred.get("section"),
            year_level)
        score_01 = _score_to_db(pred.get("score", 0))
        cur.execute("""
            INSERT INTO public.fact_prediction_result (
                student_key, program_key, section_key, term_key, risk_level_id,
                model_id, predicted_at, year_level, predicted_risk_score,
                prediction_confidence, primary_factor, shap_factors_json
            ) VALUES (%s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_prediction_student_term DO UPDATE SET
                program_key           = EXCLUDED.program_key,
                section_key           = EXCLUDED.section_key,
                risk_level_id         = EXCLUDED.risk_level_id,
                model_id              = EXCLUDED.model_id,
                predicted_at          = NOW(),
                year_level            = EXCLUDED.year_level,
                predicted_risk_score  = EXCLUDED.predicted_risk_score,
                prediction_confidence = EXCLUDED.prediction_confidence,
                primary_factor        = EXCLUDED.primary_factor,
                shap_factors_json     = EXCLUDED.shap_factors_json
        """, (student_key, program_key, section_key, ctx.term_key,
              RiskPersistenceService._risk_level_id(ctx, pred), ctx.model_db_id,
              year_level, score_01, score_01,
              (_extract_primary_factor(pred) or None) and _extract_primary_factor(pred)[:120],
              _shap_factors_to_json(pred)))
        return True


class _SaveContext:
    """Per-run caches so each college/department/program/section is looked
    up once."""

    def __init__(self, term_key: int, model_db_id, levels: dict):
        self.term_key = term_key
        self.model_db_id = model_db_id
        self.levels = levels
        self.colleges: dict = {}
        self.departments: dict = {}
        self.programs: dict = {}
        self.sections: dict = {}

    def forget(self) -> None:
        self.colleges.clear()
        self.departments.clear()
        self.programs.clear()
        self.sections.clear()
