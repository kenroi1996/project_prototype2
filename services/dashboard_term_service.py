"""
services/dashboard_term_service.py

Provides the admin dashboard with term-based prediction loading from the DB.
Mirrors the counselor window's _TermListLoader / _CounselorTermLoader pattern
but lives as a reusable service so DashboardPage stays UI-only.

Usage (from DashboardPage):
    from services.dashboard_term_service import DashboardTermService

    self._term_svc = DashboardTermService(self)
    self._term_svc.terms_loaded.connect(self._on_terms_loaded)
    self._term_svc.terms_error.connect(self._on_terms_error)
    self._term_svc.result_ready.connect(self._on_term_result_ready)
    self._term_svc.result_error.connect(self._on_term_result_error)
    self._term_svc.busy_changed.connect(self._on_term_busy_changed)
    self._term_svc.load_term_list()

Per-student risk-factor breakdown
----------------------------------
fact_prediction_result.shap_factors_json holds each student's exact
per-student breakdown as saved by RiskPersistenceService (a JSON-encoded
list of [feature_name, human_label, formatted_value, pct] tuples). When
present, it's used verbatim so every student shows their own real
breakdown after a reload. Rows saved before this column existed will have
NULL here; those students show no factor bars rather than an
approximation that is not their own.
"""

import json

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from services import warehouse_sql as W

from services.data_store import DataStore
from services.prediction_engine import RISK_LOW_LABEL


# ---------------------------------------------------------------------------
# Worker: fetch distinct terms that have saved prediction data
# ---------------------------------------------------------------------------

class _TermListWorker(QThread):
    """
    Queries distinct (academic_year, semester) pairs that have rows in
    fact_prediction_result, ordered most-recent first.
    """
    finished = pyqtSignal(list)   # list of (ay_str, sem_int)
    error    = pyqtSignal(str)

    def run(self) -> None:
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT DISTINCT t.academic_year, t.semester
                    FROM   public.fact_prediction_result fsr
                    JOIN   public.dim_academic_term t
                           ON t.term_key = fsr.term_key
                    ORDER  BY t.academic_year DESC, t.semester DESC
                """)
                self.finished.emit(cur.fetchall())
        except Exception as exc:
            self.error.emit(str(exc))


# ---------------------------------------------------------------------------
# Worker: load all students for a selected term and build PredictionResult
# ---------------------------------------------------------------------------

class _TermDataWorker(QThread):
    """
    Loads every student for (academic_year, semester) from the DB and
    assembles a PredictionResult-compatible object identical to what
    the ML pipeline produces, so all existing page listeners just work.
    """
    finished = pyqtSignal(object)   # PredictionResult-like
    error    = pyqtSignal(str)

    _SQL = f"""
        SELECT
            ds.student_id,
            ds.first_name,
            ds.last_name,
            COALESCE({W.PROGRAM_NAME}, 'Unknown')       AS program,
            COALESCE({W.COLLEGE_NAME}, '—')              AS college,
            dd.department_name                           AS department,
            sec.section_name                             AS sec_code,
            COALESCE(rl.risk_label,   '{RISK_LOW_LABEL}')        AS risk_label,
            fsr.risk_level_id,
            fsr.predicted_risk_score,
            fsr.predicted_at,
            mr.version                                   AS model_version,
            mr.model_name                                AS model_name,
            mr.metadata->>'calibrated'                   AS model_calibrated,
            fsr.primary_factor,
            fsr.shap_factors_json,
            -- fact columns (pre-enrollment academic)
            fsr.year_level,
            {W.ENTRANCE_EXAM}                            AS entrance_exam_score,
            {W.HS_GPA}                                   AS high_school_gpa,
            -- dim_student demographic / background
            ds.sex_code,
            ds.civil_status,
            ds.home_municipality,
            ds.family_income_bracket,
            ds.parent_highest_education,
            ds.hs_school_name,
            ds.hs_type,
            ds.shs_strand,
            ds.graduation_honors,
            ds.scholarship_type,
            ds.religion
        FROM  {W.FACT} fsr
        JOIN  public.dim_academic_term  t
              ON t.term_key       = fsr.term_key
        JOIN  public.dim_student        ds
              ON ds.student_key   = fsr.student_key
        {W.PROGRAM_JOINS}
        {W.SECTION_JOIN}
        {W.STAGING_JOINS}
        LEFT JOIN public.dim_risk_level rl
              ON rl.risk_level_id = fsr.risk_level_id
        LEFT JOIN public.model_registry mr
              ON mr.model_id = fsr.model_id
        WHERE t.academic_year = %s
          AND t.semester      = %s
        ORDER BY fsr.predicted_risk_score DESC NULLS LAST
    """

    _FEATURE_HUMAN_LABELS = {
        "Entrance_Exam_Score":      "Entrance Exam Score",
        "entrance_exam_score":      "Entrance Exam Score",
        "HS_GPA":                   "High School GPA",
        "high_school_gpa":          "High School GPA",
        "Financial_Stress_Index":   "Financial Stress Index",
        "First_Gen_Student":        "First-Generation Student",
        "Gap_Years":                "Gap Years Before College",
        "Distance_Bucket":          "Distance from Campus",
        "Strand_Program_Alignment": "SHS Strand–Program Alignment",
        "Has_Scholarship":          "Has Scholarship",
        "Graduation_Honors":        "Graduated with HS Honors",
        "HS_Type_Private":          "Attended Private High School",
        "Age_at_Enrollment":        "Age at Enrollment",
    }

    def __init__(self, academic_year: str, semester: int) -> None:
        super().__init__()
        self._ay  = academic_year
        self._sem = semester

    def run(self) -> None:
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute(self._SQL, (self._ay, self._sem))
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            result = self._build_result(rows)
            self.finished.emit(result)
        except Exception as exc:
            self.error.emit(str(exc))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _category(label: str) -> str:
        """Fallback label-based classification (not used for DB loads)."""
        lc = label.lower()
        if "high"                       in lc: return "high_risk"
        if "moderate" in lc or "medium" in lc: return "moderate_risk"
        return "low_risk"

    @staticmethod
    def _category_from_score(score_pct: float) -> str:
        from services.system_config import SystemConfig
        if score_pct >= SystemConfig.risk_high_threshold():     return "high_risk"
        if score_pct >= SystemConfig.risk_moderate_threshold(): return "moderate_risk"
        return "low_risk"

    @staticmethod
    def _parse_shap_json(raw) -> list | None:
        """
        Parse fsr.shap_factors_json into a list of
        [feature_name, human_label, formatted_value, pct] tuples.

        Returns None if the column is NULL/empty/unparseable, so the
        caller shows no factors for that row.
        """
        if not raw:
            return None
        try:
            # psycopg2 may already deserialize JSONB to a Python list,
            # or hand back a raw JSON string depending on registration —
            # handle both.
            data = raw if isinstance(raw, list) else json.loads(raw)
            if not isinstance(data, list) or not data:
                return None
            return [tuple(item) for item in data]
        except (TypeError, ValueError, json.JSONDecodeError):
            return None

    def _build_result(self, rows: list):
        # Global-importance fallback — only used for rows saved before the
        # shap_factors_json migration (where the per-row value is NULL).
        # No stored factors -> show none. (The old fallback showed the
        # random forest's overall importances as if they were each
        # student's own reasons.)
        fallback_shap_factors = []
        fallback_top_factor   = (
            fallback_shap_factors[0][1] if fallback_shap_factors else "—"
        )

        predictions = []
        for r in rows:
            score_raw  = r.get("predicted_risk_score")
            score_dec  = float(score_raw) if score_raw is not None else 0.0
            score      = round(score_dec * 100, 1)
            # The level saved with the prediction (from dim_risk_level, set
            # with the cut-offs in force when it was scored) is used, so the
            # dashboard matches Risk Alerts and the history. The old fixed
            # 50 / 25 split ignored the configured cut-offs.
            cat        = (self._category(r["risk_label"]) if r.get("risk_level_id")
                          else self._category_from_score(score))

            # ── Per-student breakdown, with fallback for pre-migration rows ──
            student_shap = self._parse_shap_json(r.get("shap_factors_json"))
            if student_shap is not None:
                shap_factors = student_shap
                top_factor   = shap_factors[0][1] if shap_factors else "—"
            else:
                shap_factors = fallback_shap_factors
                top_factor   = fallback_top_factor

            db_factor      = r.get("primary_factor")
            student_factor = db_factor if db_factor else top_factor

            # Names are encrypted at rest and are never decrypted for
            # display — the student ID is shown instead, per the study's
            # anonymization requirement. The database write path still
            # stores real names (encrypted); this only affects what the
            # UI is allowed to show.
            full_name = str(r.get("student_id", "—"))

            predictions.append({
                "name":         full_name,
                "id":           str(r.get("student_id", "—")),
                "student_id":   str(r.get("student_id", "—")),
                "program":      r.get("program", "—"),
                "college":      r.get("college", "—"),
                "department":   r.get("department") or "",
                "sec_code":     r.get("sec_code") or "",
                "score":        score,
                "category":     cat,
                "label":        r.get("risk_label", "—"),
                "model_version": r.get("model_version") or "",
                "calibrated":   _calibrated(r),
                "factor":       student_factor,
                "shap_factors": shap_factors,
                "gwa":          None,
                "absences":     None,
                # ── academic background ─────────────────────────────
                "year_level":           r.get("year_level"),
                "entrance_exam_score":  r.get("entrance_exam_score"),
                "high_school_gpa":      r.get("high_school_gpa"),
                "shs_strand":           r.get("shs_strand"),
                "hs_type":              r.get("hs_type"),
                "graduation_honors":    r.get("graduation_honors"),
                # ── personal background ─────────────────────────────
                "sex_code":                  r.get("sex_code"),
                "civil_status":              r.get("civil_status"),
                "home_municipality":         r.get("home_municipality"),
                "family_income_bracket":     r.get("family_income_bracket"),
                "parent_highest_education":  r.get("parent_highest_education"),
                "hs_school_name":            r.get("hs_school_name"),
                "scholarship_type":          r.get("scholarship_type"),
                "religion":                  r.get("religion"),
            })

        total    = len(predictions)
        high     = sum(1 for p in predictions if p["category"] == "high_risk")
        moderate = sum(1 for p in predictions if p["category"] == "moderate_risk")
        low      = total - high - moderate
        scores   = [p["score"] for p in predictions]
        avg      = round(sum(scores) / len(scores), 1) if scores else 0.0
        high_pct = round(high / total * 100, 1) if total else 0.0

        by_college: dict = {}
        for p in predictions:
            col = p["college"]
            if col not in by_college:
                by_college[col] = {"total": 0, "high": 0, "moderate": 0}
            by_college[col]["total"] += 1
            if p["category"] == "high_risk":
                by_college[col]["high"] += 1
            elif p["category"] == "moderate_risk":
                by_college[col]["moderate"] += 1

        class _Summary:
            pass
        s               = _Summary()
        s.total         = total
        s.high_risk     = high
        s.moderate_risk = moderate
        s.low_risk      = low
        s.avg_score     = avg
        s.high_risk_pct = high_pct
        s.by_college    = by_college

        class _Result:
            pass
        result            = _Result()
        # When this term's run was saved (latest predicted_at), for the
        # Dashboard's "Last prediction run" labels.
        stamps = [r.get("predicted_at") for r in rows if r.get("predicted_at")]
        result.last_run   = max(stamps) if stamps else None
        result.success    = True
        result.predictions = predictions
        result.summary    = s
        result._source    = "admin"   # admin dashboard — not counselor
        return result


# ---------------------------------------------------------------------------
# Public service
# ---------------------------------------------------------------------------

class DashboardTermService(QObject):
    """
    Manages term-list fetching and per-term prediction loading for the
    admin DashboardPage.

    Signals
    -------
    terms_loaded(terms: list)
        List of (academic_year: str, semester: int) tuples, most-recent first.
        UI should populate the AY / semester combos from this.

    terms_error(message: str)
        Term-list query failed.

    result_ready(result: object)
        PredictionResult-like object for the selected term.
        Connect directly to DashboardPage._apply_predictions.

    result_error(message: str)
        Term data query failed.

    busy_changed(is_busy: bool)
        True while either worker is running. Use to disable the Load button.
    """

    terms_loaded  = pyqtSignal(list)
    terms_error   = pyqtSignal(str)
    result_ready  = pyqtSignal(object)
    result_error  = pyqtSignal(str)
    busy_changed  = pyqtSignal(bool)

    def __init__(self, parent: QObject = None) -> None:
        super().__init__(parent)
        self._list_worker: _TermListWorker | None = None
        self._data_worker: _TermDataWorker | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load_term_list(self) -> None:
        """
        Fetch available terms from the DB.
        Does nothing if already running.
        """
        if self._list_worker is not None:
            self._list_again = True      # re-read once this one finishes
            return

        self.busy_changed.emit(True)
        self._list_worker = _TermListWorker()
        self._list_worker.finished.connect(self._on_terms_received)
        self._list_worker.error.connect(self._on_terms_error)
        self._list_worker.finished.connect(self._clear_list_worker)
        self._list_worker.error.connect(self._clear_list_worker)
        self._list_worker.start()

    def load_term_data(self, academic_year: str, semester: int) -> None:
        """
        Load all prediction rows for the given (academic_year, semester).
        Cancels any in-progress data load before starting a new one.
        Does nothing if academic_year is blank or a placeholder value.
        """
        if not academic_year or academic_year in ("No data", "Loading…", "Error"):
            return
        if self._data_worker is not None:
            # Already loading: remember the newest request and run it
            # when the current load finishes (the user may change year
            # and semester in quick succession).
            self._pending_term = (academic_year, semester)
            return

        self.busy_changed.emit(True)
        self._data_worker = _TermDataWorker(academic_year, semester)
        self._data_worker.finished.connect(self._on_data_received)
        self._data_worker.error.connect(self._on_data_error)
        self._data_worker.finished.connect(self._clear_data_worker)
        self._data_worker.error.connect(self._clear_data_worker)
        self._data_worker.start()

    def cleanup(self) -> None:
        """Stop all running workers. Call from owning widget's closeEvent."""
        self._stop_worker("_list_worker")
        self._stop_worker("_data_worker")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _stop_worker(self, attr: str) -> None:
        worker = getattr(self, attr, None)
        if worker is None:
            return
        try:
            worker.finished.disconnect()
            worker.error.disconnect()
        except Exception:
            pass
        try:
            if worker.isRunning():
                worker.quit()
                worker.wait(2000)
        except RuntimeError:
            pass
        setattr(self, attr, None)

    def _clear_list_worker(self) -> None:
        worker = self._list_worker
        self._list_worker = None
        if worker is not None:
            worker.deleteLater()
        if getattr(self, "_list_again", False):
            self._list_again = False
            self.load_term_list()
            return
        self._emit_idle_if_done()

    def _clear_data_worker(self) -> None:
        worker = self._data_worker
        self._data_worker = None
        if worker is not None:
            worker.deleteLater()
        pending = getattr(self, "_pending_term", None)
        if pending:
            self._pending_term = None
            self.load_term_data(*pending)
            return
        self._emit_idle_if_done()

    def _emit_idle_if_done(self) -> None:
        # Leave "busy" only once neither the term list nor term data is
        # still loading. Previously a successful term-list load never sent
        # busy=False, so the Load Term button stayed stuck on "Loading…".
        if self._list_worker is None and self._data_worker is None:
            self.busy_changed.emit(False)

    # ------------------------------------------------------------------
    # Private slots
    # ------------------------------------------------------------------

    def _on_terms_received(self, terms: list) -> None:
        # busy=False is sent from _clear_list_worker, which runs right after.
        self.terms_loaded.emit(terms)

    def _on_terms_error(self, message: str) -> None:
        self.terms_error.emit(message)

    def _on_data_received(self, result) -> None:
        # Push into DataStore so other pages (Risk Alerts, Student Cohort) update
        store = DataStore.get()
        store.predictions = result
        store._notify("predictions")
        self.result_ready.emit(result)

    def _on_data_error(self, message: str) -> None:
        self.result_error.emit(message)

def _calibrated(row: dict) -> bool:
    """Whether the model that made this saved prediction is calibrated."""
    from services.model_bundle import meta_is_calibrated
    flag = row.get("model_calibrated")
    meta = {"model_name": row.get("model_name") or ""}
    if flag is not None:
        meta["calibrated"] = str(flag).lower() in ("true", "1")
    return meta_is_calibrated(meta)
