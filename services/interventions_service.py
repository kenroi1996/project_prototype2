"""
services/interventions_service.py
===================================
Backend workers and business logic for the AI Intervention Advisor.

Consumed by:
  ui/pages/interventions_page.py  — main page
  ui/pages/interventions_page.py  — log/detail dialogs

Nothing in this file imports from PyQt6.QtWidgets; only QtCore signals
are used so that workers can live on QThreads.
"""
from __future__ import annotations
import json
import re

from PyQt6.QtCore import QThread, pyqtSignal, QTimer

from services.data_store    import DataStore
from services.system_config import SystemConfig
from services import warehouse_sql as W


# Interventions link to the student, term and prediction by key; these
# joins give back the student ID, term and risk score/label for display.
_I_FROM = """
    FROM public.interventions i
    JOIN public.dim_academic_term t ON t.term_key = i.term_key
    LEFT JOIN public.dim_student ds ON ds.student_key = i.student_key
    LEFT JOIN public.fact_prediction_result f ON f.prediction_id = i.prediction_id
    LEFT JOIN public.dim_risk_level rl ON rl.risk_level_id = f.risk_level_id
"""
_I_COLS = """
    i.intervention_id, ds.student_id, i.counselor_id,
    t.academic_year, t.semester, i.mode,
    ROUND(f.predicted_risk_score * 100, 2) AS risk_score,
    COALESCE(rl.risk_label, CASE WHEN i.mode = 'cohort' THEN i.notes END) AS risk_label,
    i.risk_factors, i.review_decision
"""


def set_review_decision(conn, intervention_id: int, decision: str | None) -> None:
    """NFR4: record the counselor's decision on an AI suggestion
    ('accepted', 'modified', 'rejected', or None for not yet reviewed)."""
    if decision not in (None, "accepted", "modified", "rejected"):
        raise ValueError(f"Unknown decision '{decision}'.")
    with conn.cursor() as cur:
        cur.execute("UPDATE public.interventions SET review_decision = %s "
                    "WHERE intervention_id = %s", (decision, int(intervention_id)))
    from services.activity_logger import ActivityLogger
    ActivityLogger.log(conn, action="INTERVENTION_REVIEWED", entity_type="INTERVENTION",
                       entity_id=str(intervention_id),
                       description=f"Counselor decision on intervention #{intervention_id}: "
                                   f"{decision or 'not reviewed yet'}.",
                       new_values={"review_decision": decision})
    conn.commit()


# ── Manual interventions (FR14: a counselor records what was done) ─────────

INTERVENTION_TYPES = (
    "Counseling session",
    "Academic advising",
    "Referral to tutoring / peer support",
    "Financial aid or scholarship referral",
    "Parent or guardian conference",
    "Referral to health or wellness services",
    "Follow-up check-in",
    "Other",
)


def log_manual(conn, student_id: str, kind: str, action_date, notes: str) -> int:
    """Record an intervention a counselor carried out for a student, with or
    without an AI plan. Tied to the student's latest saved prediction.
    Returns the new intervention_id. Raises ValueError for bad input."""
    from services.auth_service import AuthService
    if not AuthService.is_guidance():
        raise PermissionError("Only the Guidance Office can record interventions.")
    notes = (notes or "").strip()
    if kind not in INTERVENTION_TYPES:
        raise ValueError("Choose the type of intervention.")
    if len(notes) < 5:
        raise ValueError("Describe what was done (at least a few words).")
    date_txt = action_date.isoformat() if hasattr(action_date, "isoformat") else str(action_date)
    user = AuthService.current_user() or {}
    counselor_id = int(user["user_id"]) if user.get("user_id") else None
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ds.student_key, f.term_key, f.prediction_id,
                       t.academic_year, t.semester, COALESCE(f.primary_factor, '')
                FROM   public.dim_student ds
                JOIN   public.fact_prediction_result f ON f.student_key = ds.student_key
                JOIN   public.dim_academic_term t ON t.term_key = f.term_key
                WHERE  ds.student_id = %s
                ORDER  BY t.academic_year DESC, t.semester DESC
                LIMIT  1
            """, (str(student_id),))
            row = cur.fetchone()
            if row is None:
                raise ValueError(f"Student {student_id} has no saved prediction.")
            student_key, term_key, prediction_id, ay, sem, factor = row
            rec = {"type": kind, "action": notes, "rationale": "",
                   "timeline": f"Done on {date_txt}", "date": date_txt,
                   "manual": True}
            cur.execute("""
                INSERT INTO public.interventions
                    (student_key, term_key, prediction_id, counselor_id, mode,
                     risk_factors, recommendations, review_decision, notes, logged_at)
                VALUES (%s, %s, %s, %s, 'manual', %s, %s::jsonb, NULL, %s, NOW())
                RETURNING intervention_id
            """, (student_key, term_key, prediction_id, counselor_id, factor,
                  json.dumps([rec]), notes))
            new_id = cur.fetchone()[0]
        from services.activity_logger import ActivityLogger
        ActivityLogger.log(conn, action="INTERVENTION_SAVED", entity_type="INTERVENTION",
                           entity_id=str(new_id),
                           description=f"Intervention recorded for student {student_id}: "
                                       f"{kind} on {date_txt} ({ay}, semester {sem}).",
                           new_values={"mode": "manual", "type": kind, "date": date_txt,
                                       "student_id": str(student_id)})
        conn.commit()
        return new_id
    except Exception:
        conn.rollback()
        raise


def student_history(conn, student_id: str) -> list[dict]:
    """Every intervention for one student, newest first: AI plans,
    cohort-free manual records, with term, counselor and decision."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT i.intervention_id, i.mode, i.recommendations, i.notes,
                   i.review_decision, i.logged_at, t.academic_year, t.semester,
                   COALESCE(u.full_name, u.username, '') AS counselor
            FROM   public.interventions i
            JOIN   public.dim_student ds ON ds.student_key = i.student_key
            JOIN   public.dim_academic_term t ON t.term_key = i.term_key
            LEFT JOIN public.users u ON u.user_id = i.counselor_id
            WHERE  ds.student_id = %s
            ORDER  BY i.logged_at DESC
        """, (str(student_id),))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.commit()
    for r in rows:
        recs = r.get("recommendations")
        if isinstance(recs, str):
            try:
                recs = json.loads(recs)
            except Exception:
                recs = []
        r["recommendations"] = recs if isinstance(recs, list) else []
    return rows


def get_recommendations(conn, intervention_id: int) -> list:
    """
    Lazy-load the recommendations JSON for a single intervention record.
    Moved here from ui/dialogs/intervention_log_dialog.py.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT recommendations FROM public.interventions "
                "WHERE intervention_id = %s",
                (intervention_id,),
            )
            row = cur.fetchone()
        recs = row[0] if row else []
    except Exception:
        return []

    if isinstance(recs, str):
        try:
            return json.loads(recs)
        except Exception:
            return []
    return recs or []


def get_available_terms(conn) -> list[tuple]:
    """
    Distinct (academic_year, semester) pairs that have intervention
    records, newest first. Moved here from ui/dialogs/term_select_dialog.py.
    """
    with conn.cursor() as cur:
        cur.execute(
            """SELECT DISTINCT t.academic_year, t.semester
               FROM public.interventions i
               JOIN public.dim_academic_term t ON t.term_key = i.term_key
               ORDER BY t.academic_year DESC, t.semester DESC"""
        )
        return cur.fetchall()


def _safe_cleanup(worker: QThread) -> None:
    """
    Safely destroy a QThread worker regardless of which signal triggered
    the cleanup call.

    Rule: deleteLater() must never be called while run() is still executing.
    Qt guarantees that the `finished` signal fires AFTER run() returns, so
    connecting deleteLater to `finished` is safe.  The `error` signal is
    emitted FROM INSIDE run(), so the thread is still alive — calling
    deleteLater there causes "QThread: Destroyed while thread is still running".

    This helper uses wait() + a zero-delay QTimer so the event loop
    processes the thread-finished event before the C++ object is destroyed,
    making it safe to call from either signal.
    """
    if worker is None:
        return
    try:
        # Disconnect everything first so no slot fires after we start teardown
        worker.finished.disconnect()
    except RuntimeError:
        pass
    try:
        worker.error.disconnect()
    except RuntimeError:
        pass
    try:
        # Block up to 3 s for run() to return (near-instant for error path)
        if worker.isRunning():
            worker.quit()
            worker.wait(3000)
    except RuntimeError:
        pass
    # One event-loop tick so Qt can process the thread-finished event
    QTimer.singleShot(0, worker.deleteLater)


# ══════════════════════════════════════════════════════════════════════════════
# Prompts
# ══════════════════════════════════════════════════════════════════════════════

SYSTEM_PER_STUDENT = """You are a JSON API. Output only raw JSON. No explanation, no prose, no markdown.
Given a student risk profile, return a JSON array of 3 intervention objects.
Each object has these exact keys: type, action, rationale, timeline, priority.
type values: Academic Support, Financial Aid, Counseling, Program Guidance, Peer Support
timeline values: Immediate, Within 2 weeks, This semester
Start your response with [ and end with ]"""

USER_PER_STUDENT = """Student: {name} | {program} | {college}
Risk: {score}% {risk_label} | Top factor: {factors}
Exam: {exam_score} | HS GPA: {hs_gpa}

["""

SYSTEM_COHORT = """You are a JSON API. Output only raw JSON. No explanation, no prose, no markdown.
Given cohort risk data, return a JSON array of 3 systemic issue objects.
Each object has these exact keys: issue, affected_count, description, recommended_action, priority.
Start your response with [ and end with ]"""

USER_COHORT = """Cohort: {term} | At-risk: {total} (High={high}, Moderate={moderate})
Top factors: {factors_summary}
By college: {college_summary}

["""


# ══════════════════════════════════════════════════════════════════════════════
# JSON utilities
# ══════════════════════════════════════════════════════════════════════════════

def parse_json_response(raw: str) -> list:
    """
    Robustly extract a JSON array from whatever the model returns.
    Handles: clean JSON, think-block prefixes, markdown fences,
    truncated responses, and trailing-comma quirks.
    """
    if not raw:
        return []
    try:
        result = json.loads(raw)
        if isinstance(result, list):
            return result
    except Exception:
        pass

    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    cleaned = re.sub(r"```(?:json)?", "", cleaned).replace("```", "").strip()
    try:
        result = json.loads(cleaned)
        if isinstance(result, list):
            return result
    except Exception:
        pass

    # Walk bracket depth to find the first complete [...] block
    depth = 0
    start_idx = None
    for i, ch in enumerate(cleaned):
        if ch == "[":
            if start_idx is None:
                start_idx = i
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0 and start_idx is not None:
                candidate = cleaned[start_idx:i + 1]
                try:
                    result = json.loads(candidate)
                    if isinstance(result, list):
                        return result
                except Exception:
                    candidate = re.sub(r",\s*}", "}", candidate)
                    candidate = re.sub(r",\s*]", "]", candidate)
                    try:
                        result = json.loads(candidate)
                        if isinstance(result, list):
                            return result
                    except Exception:
                        pass
                break

    # Last resort: recover as many complete objects as possible from a
    # truncated response by walking backwards through "}" positions.
    if start_idx is not None:
        search_end = len(cleaned)
        while search_end > start_idx:
            last_brace = cleaned.rfind("}", start_idx, search_end)
            if last_brace == -1:
                break
            truncated = cleaned[start_idx:last_brace + 1] + "]"
            try:
                result = json.loads(truncated)
                if isinstance(result, list) and result:
                    print(f"[interventions_service] Recovered "
                          f"{len(result)} items from truncated response")
                    return result
            except Exception:
                pass
            search_end = last_brace

    print(f"[interventions_service] Could not parse: {raw[:300]}")
    return []


def build_ollama_prompt(system: str, user: str) -> str:
    """Construct the chat-ML prefilled prompt for qwen3 / chatml models."""
    return (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        f"<|im_start|>assistant\n["
    )


# ══════════════════════════════════════════════════════════════════════════════
# Ollama workers
# ══════════════════════════════════════════════════════════════════════════════

class OllamaWorker(QThread):
    """
    Single Ollama call — used for Ollama health-check and cohort summary.
    Emits the raw response string (already prefixed with "[").
    """
    finished = pyqtSignal(str)
    error    = pyqtSignal(str)

    def __init__(self, system: str, user: str):
        super().__init__()
        self._system = system
        self._user   = user

    def run(self):
        try:
            import requests
            url    = SystemConfig.ollama_url().rstrip("/")
            model  = SystemConfig.ollama_model()
            prompt = build_ollama_prompt(self._system, self._user)

            resp = requests.post(
                f"{url}/api/generate",
                json={
                    "model":  model,
                    "prompt": prompt,
                    "stream": True,
                    "raw":    True,
                    "options": {
                        "temperature": 0.2,
                        "top_p":       0.9,
                        "num_predict": 4096,
                        "num_ctx":     4096,
                        "stop":        ["<|im_end|>"],
                    },
                },
                stream=True,
                timeout=(10, None),
            )
            if resp.status_code != 200:
                self.error.emit(
                    f"Ollama HTTP {resp.status_code}: {resp.text[:200]}")
                return

            raw = ""
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                    raw  += chunk.get("response", "")
                    if chunk.get("done"):
                        break
                except Exception:
                    continue

            raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
            raw = re.sub(r"```(?:json)?", "", raw).replace("```", "").strip()
            if not raw.strip().startswith("["):
                raw = "[" + raw
            self.finished.emit(raw)

        except Exception as e:
            self.error.emit(str(e))


class BatchWorker(QThread):
    """
    Iterates all high-risk students sequentially, calling Ollama once per
    student — but only if no existing intervention record exists for that
    student in the same academic year/semester.

    Signals
    -------
    progress(done, total, current_name)
    one_done(student_dict, recommendations_list, skipped: bool)
        skipped=True  → existing record found, Ollama was NOT called,
                        recs are the previously saved recommendations.
        skipped=False → Ollama was called and produced new recommendations.
    one_failed(student_dict, reason)
        Ollama could not be reached, answered with an error, or gave no
        usable suggestions. Nothing is saved for that student, so the next
        run tries again (TC-25). When Ollama cannot be reached at all, the
        run stops after the first student and error() is emitted.
    finished()
    cancelled()
    error(message)
    """
    progress  = pyqtSignal(int, int, str)
    one_done  = pyqtSignal(dict, list, bool)   # student, recs, skipped
    one_failed = pyqtSignal(dict, str)         # student, reason (nothing saved)
    finished  = pyqtSignal()
    cancelled = pyqtSignal()
    error     = pyqtSignal(str)

    def __init__(self, students: list[dict], academic_year: str, semester: int):
        super().__init__()
        self._students      = students
        self._academic_year = academic_year
        self._semester      = semester
        self._cancel        = False

    def cancel(self):
        self._cancel = True

    # ── Helpers ───────────────────────────────────────────────────────

    def _existing_recs(self, conn, student_id: str) -> list | None:
        """
        Return the existing recommendations list if this student already
        has a per_student intervention record for the current term,
        or None if no record exists.
        """
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT i.recommendations
                    FROM   public.interventions i
                    JOIN   public.dim_student ds ON ds.student_key = i.student_key
                    JOIN   public.dim_academic_term t ON t.term_key = i.term_key
                    WHERE  ds.student_id    = %s
                      AND  t.academic_year  = %s
                      AND  t.semester       = %s
                      AND  i.mode           = 'per_student'
                    ORDER  BY i.logged_at DESC
                    LIMIT  1
                """, (student_id, self._academic_year, self._semester))
                row = cur.fetchone()
            if not row:
                return None
            recs = row[0]
            if isinstance(recs, str):
                try:
                    recs = json.loads(recs)
                except Exception:
                    recs = []
            # An empty plan (saved by older versions when Ollama was
            # offline) does not count as analyzed: generate it again.
            return recs if isinstance(recs, list) and recs else None
        except Exception as exc:
            print(f"[BatchWorker] existing_recs check failed: {exc}")
            return None   # treat as no record → proceed with Ollama

    def run(self):
        import requests

        conn    = DataStore.get().db_conn
        url     = SystemConfig.ollama_url().rstrip("/")
        model   = SystemConfig.ollama_model()
        total   = len(self._students)
        api_url = f"{url}/api/generate"

        # A single Session reuses the keep-alive TCP connection to Ollama
        # for every student instead of opening a new connection each time.
        session = requests.Session()

        # Ollama generation options tuned for short structured JSON output.
        # The per-student prompt is ~150 tokens; 3 JSON objects are ~300 tokens.
        # Keeping context and prediction windows small cuts KV-cache allocation
        # time significantly on CPU-only hardware.
        _GEN_OPTIONS = {
            "temperature": 0.2,
            "top_p":       0.9,
            "num_predict": 512,   # was 2048 — JSON output never exceeds ~400 tokens
            "num_ctx":     512,   # was 2048 — prompt fits comfortably in 512 tokens
            "stop":        ["<|im_end|>"],
        }

        try:
            for idx, s in enumerate(self._students):
                if self._cancel:
                    self.cancelled.emit()
                    return

                name = s.get("full_name", "—")
                sid  = str(s.get("student_id", ""))
                self.progress.emit(idx, total, name)

                # ── Check for existing record ─────────────────────────
                if conn:
                    existing = self._existing_recs(conn, sid)
                    if existing is not None:
                        print(f"[BatchWorker] Skipping {name} — existing record found")
                        self.one_done.emit(s, existing, True)
                        continue

                # ── Call Ollama ───────────────────────────────────────
                score_raw = s.get("predicted_risk_score") or 0
                score     = round(float(score_raw) * 100, 1)
                exam      = s.get("entrance_exam_score")
                gpa       = s.get("high_school_gpa")
                factor    = s.get("primary_factor", "Not available")

                user_prompt = USER_PER_STUDENT.format(
                    name       = name,
                    program    = s.get("program", "—"),
                    college    = s.get("college", "—"),
                    score      = f"{score:.1f}",
                    risk_label = s.get("risk_label", "—"),
                    factors    = factor,
                    exam_score = f"{float(exam):.0f}" if exam else "N/A",
                    hs_gpa     = f"{float(gpa):.2f}"  if gpa  else "N/A",
                )
                prompt = build_ollama_prompt(SYSTEM_PER_STUDENT, user_prompt)

                reason = ""
                try:
                    resp = session.post(
                        api_url,
                        json={
                            "model":   model,
                            "prompt":  prompt,
                            "stream":  True,
                            "raw":     True,
                            "options": _GEN_OPTIONS,
                        },
                        stream=True,
                        timeout=(10, None),
                    )
                    raw = ""
                    if resp.status_code != 200:
                        reason = f"Ollama answered with an error (HTTP {resp.status_code})."
                    if resp.status_code == 200:
                        for line in resp.iter_lines():
                            if self._cancel:
                                self.cancelled.emit()
                                return
                            if not line:
                                continue
                            try:
                                chunk = json.loads(line)
                                raw  += chunk.get("response", "")
                                if chunk.get("done"):
                                    break
                            except Exception:
                                continue

                    raw = re.sub(r"<think>.*?</think>", "", raw,
                                 flags=re.DOTALL).strip()
                    raw = re.sub(r"```(?:json)?", "", raw).replace("```", "").strip()
                    if not raw.strip().startswith("["):
                        raw = "[" + raw
                    recs = parse_json_response(raw) if not reason else []

                except requests.exceptions.ConnectionError as exc:
                    # Ollama is not running: no point trying the others.
                    print(f"[BatchWorker] {name}: {exc}")
                    self.one_failed.emit(s, "Ollama is not reachable.")
                    self.error.emit(
                        "Ollama is not reachable — start Ollama and check its "
                        "address in Settings. Nothing was saved for the "
                        "remaining students.")
                    return
                except Exception as exc:
                    recs = []
                    reason = f"The AI request failed: {exc}"
                    print(f"[BatchWorker] {name}: {exc}")

                if not recs:
                    self.one_failed.emit(
                        s, reason or "The AI gave no usable suggestions.")
                    continue
                self.one_done.emit(s, recs, False)

        finally:
            session.close()

        self.progress.emit(total, total, "")
        self.finished.emit()


# ══════════════════════════════════════════════════════════════════════════════
# Database workers
# ══════════════════════════════════════════════════════════════════════════════

class SaveWorker(QThread):
    """Persist a single intervention record to public.interventions."""
    finished = pyqtSignal()
    error    = pyqtSignal(str)

    def __init__(self, record: dict):
        super().__init__()
        self._record = record

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            from services.auth_service import AuthService
            user         = AuthService.current_user() or {}
            counselor_id = int(user["user_id"]) if user.get("user_id") else None
            r            = self._record
            term_key = SystemConfig.ensure_term(
                conn, r.get("academic_year"), int(r.get("semester") or 1))
            with conn.cursor() as cur:
                student_key = prediction_id = None
                if r.get("student_id"):
                    cur.execute("SELECT student_key FROM public.dim_student "
                                "WHERE student_id = %s", (str(r["student_id"]),))
                    row = cur.fetchone()
                    if row is None:
                        raise ValueError(
                            f"Student {r['student_id']} has no saved prediction.")
                    student_key = row[0]
                    cur.execute("SELECT prediction_id FROM public.fact_prediction_result "
                                "WHERE student_key = %s AND term_key = %s",
                                (student_key, term_key))
                    row = cur.fetchone()
                    prediction_id = row[0] if row else None
                # Cohort records have no student or prediction; their
                # summary label is kept in notes.
                notes = r.get("notes")
                if r.get("mode") == "cohort" and not notes:
                    notes = r.get("risk_label")
                # review_decision stays NULL until a counselor reviews the
                # AI's suggestions (NFR4).
                recs = r.get("recommendations", []) or []
                if r.get("mode", "per_student") == "per_student" and student_key and recs:
                    # Replace an empty, unreviewed AI plan left by an earlier
                    # run while Ollama was offline (TC-25).
                    cur.execute("""
                        DELETE FROM public.interventions
                        WHERE  student_key = %s AND term_key = %s
                          AND  mode = 'per_student' AND review_decision IS NULL
                          AND  COALESCE(jsonb_array_length(recommendations), 0) = 0
                    """, (student_key, term_key))
                cur.execute("""
                    INSERT INTO public.interventions
                        (student_key, term_key, prediction_id, counselor_id,
                         mode, risk_factors, recommendations, review_decision,
                         notes, logged_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, NOW())
                    RETURNING intervention_id
                """, (
                    student_key, term_key, prediction_id, counselor_id,
                    r.get("mode", "per_student"),
                    r.get("risk_factors"),
                    json.dumps(r.get("recommendations", [])),
                    r.get("review_decision"),
                    notes,
                ))
                new_id = cur.fetchone()[0]
            from services.activity_logger import ActivityLogger
            kind = {"per_student": "AI plan", "cohort": "AI cohort summary",
                    "manual": "Intervention"}.get(r.get("mode", "per_student"), "Intervention")
            ActivityLogger.log(
                conn, action="INTERVENTION_SAVED", entity_type="INTERVENTION",
                entity_id=str(new_id),
                description=(f"{kind} saved"
                             + (f" for student {r['student_id']}" if r.get("student_id") else "")
                             + f" ({r.get('academic_year')}, semester {r.get('semester')})."),
                new_values={"mode": r.get("mode", "per_student"),
                            "student_id": r.get("student_id")})
            conn.commit()
            self.finished.emit()
        except Exception as e:
            try:
                DataStore.get().db_conn.rollback()
            except Exception:
                pass
            self.error.emit(str(e))


class TermLoader(QThread):
    """Load distinct (academic_year, semester) pairs that have predictions."""
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No DB connection.")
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
        except Exception as e:
            self.error.emit(str(e))


class StudentLoader(QThread):
    """Load HIGH-risk students for a given term."""
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    _SQL = f"""
        SELECT
            ds.student_id,
            ds.first_name,
            ds.last_name,
            COALESCE({W.PROGRAM_NAME},'Unknown')        AS program,
            COALESCE({W.COLLEGE_NAME},'—')              AS college,
            COALESCE(rl.risk_label,'High')              AS risk_label,
            fsr.predicted_risk_score,
            {W.ENTRANCE_EXAM}                           AS entrance_exam_score,
            {W.HS_GPA}                                  AS high_school_gpa,
            fsr.primary_factor
        FROM  {W.FACT} fsr
        JOIN  public.dim_academic_term t
              ON t.term_key       = fsr.term_key
        JOIN  public.dim_student ds
              ON ds.student_key   = fsr.student_key
        {W.PROGRAM_JOINS}
        {W.STAGING_JOINS}
        LEFT JOIN public.dim_risk_level rl
              ON rl.risk_level_id = fsr.risk_level_id
        WHERE t.academic_year = %s AND t.semester = %s
          AND rl.risk_label ILIKE '%%high%%'
        ORDER BY fsr.predicted_risk_score DESC NULLS LAST
    """

    def __init__(self, ay: str, sem: int):
        super().__init__()
        self._ay, self._sem = ay, sem

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No DB connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute(self._SQL, (self._ay, self._sem))
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
                for row in rows:
                    # Names are encrypted at rest and never decrypted for
                    # display — the student ID is shown instead, per the
                    # anonymization requirement.
                    row.pop("first_name", None)
                    row.pop("last_name", None)
                    row["full_name"] = str(row.get("student_id", "—"))
                self.finished.emit(rows)
        except Exception as e:
            self.error.emit(str(e))


class InterventionRecordLoader(QThread):
    """Load all intervention records for a given term (used by export)."""
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    def __init__(self, academic_year: str, semester: int):
        super().__init__()
        self._ay  = academic_year
        self._sem = semester

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT """ + _I_COLS + """, i.recommendations, i.notes,
                           i.logged_at
                    """ + _I_FROM + """
                    WHERE t.academic_year = %s AND t.semester = %s
                    ORDER BY i.logged_at ASC
                """, (self._ay, self._sem))
                cols = [d[0] for d in cur.description]
                self.finished.emit(
                    [dict(zip(cols, r)) for r in cur.fetchall()])
        except Exception as e:
            self.error.emit(str(e))


class InterventionReportWorker(QThread):
    """Generate intervention PDF off the main thread."""
    finished = pyqtSignal(str)   # saved file path
    error    = pyqtSignal(str)

    # ✅ Fix
    def __init__(self, records, term_label, academic_year, semester, save_path, config=None):
        super().__init__()
        self._records       = records
        self._term_label    = term_label
        self._academic_year = academic_year
        self._semester      = semester
        self._save_path     = save_path
        self._config        = config

    def run(self):
        try:
            from services.report_generator import InterventionReportGenerator
            gen = InterventionReportGenerator(
                self._records,
                self._term_label,
                self._academic_year,
                self._semester,
                config=self._config,
            )
            buf = gen.build_bytes()
            with open(self._save_path, "wb") as f:
                f.write(buf.getvalue())
            self.finished.emit(self._save_path)
        except Exception as e:
            self.error.emit(str(e))


class LogLoader(QThread):
    """Load intervention log rows with optional filters."""
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    def __init__(self, filters: dict):
        super().__init__()
        self._filters = filters

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            f       = self._filters
            clauses = []
            params  = []

            if f.get("academic_year"):
                clauses.append("t.academic_year = %s")
                params.append(f["academic_year"])
            if f.get("semester"):
                clauses.append("t.semester = %s")
                params.append(int(f["semester"]))
            if f.get("mode"):
                clauses.append("i.mode = %s")
                params.append(f["mode"])
            if f.get("student_id"):
                clauses.append("ds.student_id ILIKE %s")
                params.append(f"%{f['student_id']}%")
            # student_name filtering was removed entirely — names are
            # encrypted at rest and never decrypted for display anywhere
            # in the app, so there is no plaintext name to search by.
            # Searching/filtering intervention logs is done by student_id
            # only (above).
            if f.get("date_from"):
                clauses.append("i.logged_at >= %s")
                params.append(f["date_from"])
            if f.get("date_to"):
                clauses.append("i.logged_at <= %s")
                params.append(f["date_to"] + " 23:59:59")

            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            sql = f"""
                SELECT {_I_COLS},
                    jsonb_array_length(
                        COALESCE(i.recommendations,'[]'::jsonb)) AS rec_count,
                    i.logged_at
                {_I_FROM}
                {where}
                ORDER BY i.logged_at DESC
            """
            with conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]

            # Names are encrypted at rest and never decrypted for display —
            # the student ID is shown instead, per the anonymization
            # requirement. This also means the dim_student join above is
            # no longer needed at all, since nothing from it is displayed.
            for row in rows:
                row["student_name"] = str(row.get("student_id", "—"))

            self.finished.emit(rows)
        except Exception as e:
            self.error.emit(str(e))


class LogDeleter(QThread):
    """Delete a single intervention log record by ID."""
    finished = pyqtSignal(int)   # deleted intervention_id
    error    = pyqtSignal(str)

    def __init__(self, intervention_id: int):
        super().__init__()
        self._id = intervention_id

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM public.interventions "
                    "WHERE intervention_id = %s",
                    (self._id,))
            conn.commit()
            self.finished.emit(self._id)
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            self.error.emit(str(e))


class BatchLogDeleter(QThread):
    """
    Delete multiple intervention log records in a single query.
    Emits finished(deleted_ids) on success.
    """
    finished = pyqtSignal(list)   # list of deleted intervention_ids
    error    = pyqtSignal(str)

    def __init__(self, intervention_ids: list[int]):
        super().__init__()
        self._ids = list(intervention_ids)

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        if not self._ids:
            self.finished.emit([])
            return
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM public.interventions "
                    "WHERE intervention_id = ANY(%s) "
                    "RETURNING intervention_id",
                    (self._ids,)
                )
                deleted = [r[0] for r in cur.fetchall()]
            conn.commit()
            self.finished.emit(deleted)
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            self.error.emit(str(e))


# ══════════════════════════════════════════════════════════════════════════════
# Cohort summary helpers (pure Python, no Qt)
# ══════════════════════════════════════════════════════════════════════════════

def build_cohort_prompt(students: list[dict], ay: str, sem: int) -> str:
    """
    Build the Ollama prompt for a cohort-level systemic issues analysis.
    Returns the formatted user prompt string ready to pass to OllamaWorker.
    """
    total    = len(students)
    high     = sum(1 for s in students
                   if "high" in s.get("risk_label", "").lower())
    moderate = total - high

    fc: dict[str, int] = {}
    for s in students:
        f = s.get("primary_factor")
        if f:
            fc[f] = fc.get(f, 0) + 1
    factors_summary = ", ".join(
        f"{f}({c})" for f, c in
        sorted(fc.items(), key=lambda x: x[1], reverse=True)[:3]
    ) or "No factor data"

    cc: dict[str, int] = {}
    for s in students:
        c = s.get("college", "—")
        cc[c] = cc.get(c, 0) + 1
    college_summary = ", ".join(
        f"{col}({cnt})" for col, cnt in
        sorted(cc.items(), key=lambda x: x[1], reverse=True)[:3]
    ) or "—"

    sem_label = "1st Semester" if sem == 1 else "2nd Semester"
    term      = f"{ay} — {sem_label}"

    return USER_COHORT.format(
        term            = term,
        total           = total,
        high            = high,
        moderate        = moderate,
        factors_summary = factors_summary,
        college_summary = college_summary,
    )