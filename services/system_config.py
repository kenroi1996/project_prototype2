from __future__ import annotations

_DEFAULTS = {
    "institution_name":       "CTU-Daanbantayan",
    "default_academic_year":  "2024-2025",
    "default_semester":       "1",
    # Risk-score cutoffs on the model's 0-1 scale (six-feature model:
    # High = top 20% of validation scores, Moderate = next 20%).
    "risk_high_threshold":    "0.590",
    "risk_moderate_threshold":"0.503",
    "ollama_url":             "http://localhost:11434",
    "ollama_model":           "qwen3:4b",
}

_cache: dict[str, str] = dict(_DEFAULTS)


class SystemConfig:
    """Static accessor — no instantiation needed."""

    # ── Read ──────────────────────────────────────────────────────────

    @staticmethod
    def get(key: str, fallback: str = "") -> str:
        return _cache.get(key, _DEFAULTS.get(key, fallback))

    @staticmethod
    def institution() -> str:
        return _cache.get("institution_name", _DEFAULTS["institution_name"])

    @staticmethod
    def academic_year() -> str:
        return _cache.get("default_academic_year",
                          _DEFAULTS["default_academic_year"])

    @staticmethod
    def semester() -> int:
        try:
            return int(_cache.get("default_semester",
                                  _DEFAULTS["default_semester"]))
        except ValueError:
            return 1

    @staticmethod
    def semester_label() -> str:
        return "1st Semester" if SystemConfig.semester() == 1 else "2nd Semester"

    @staticmethod
    def semester_label_short() -> str:
        """e.g. 'Sem 1'"""
        return f"Sem {SystemConfig.semester()}"

    @staticmethod
    def term_label() -> str:
        """e.g. '1st Semester AY 2024-25'"""
        ay    = SystemConfig.academic_year()
        sem   = SystemConfig.semester_label()
        # Abbreviate "2024-2025" → "2024-25" for pill labels
        parts = ay.split("-")
        ay_short = f"{parts[0]}-{parts[1][2:]}" if len(parts) == 2 else ay
        return f"{sem} AY {ay_short}"

    @staticmethod
    def term_label_full() -> str:
        """e.g. '1st Semester · Academic Year 2024-2025'"""
        return (f"{SystemConfig.semester_label()}  ·  "
                f"Academic Year {SystemConfig.academic_year()}")

    @staticmethod
    def ollama_url() -> str:
        return _cache.get("ollama_url", _DEFAULTS["ollama_url"])

    @staticmethod
    def ollama_model() -> str:
        return _cache.get("ollama_model", _DEFAULTS["ollama_model"])

    @staticmethod
    def _cutoff(key: str) -> float:
        """
        A threshold on the 0-1 score scale. Values above 1 are the old
        whole-percent settings made for the random forest; they no longer
        apply, so the six-feature model's default is used instead.
        """
        try:
            v = float(_cache.get(key, _DEFAULTS[key]))
        except (TypeError, ValueError):
            v = float(_DEFAULTS[key])
        if not 0.0 < v < 1.0:
            v = float(_DEFAULTS[key])
        return v

    @staticmethod
    def risk_high_cutoff() -> float:
        """High Risk cutoff on the 0-1 score scale, e.g. 0.590."""
        return SystemConfig._cutoff("risk_high_threshold")

    @staticmethod
    def risk_moderate_cutoff() -> float:
        """Moderate Risk cutoff on the 0-1 score scale, e.g. 0.503."""
        return SystemConfig._cutoff("risk_moderate_threshold")

    @staticmethod
    def risk_high_threshold() -> float:
        """High Risk cutoff on the 0-100 scale the stored scores use, e.g. 59.0."""
        return round(SystemConfig.risk_high_cutoff() * 100, 1)

    @staticmethod
    def risk_moderate_threshold() -> float:
        """Moderate Risk cutoff on the 0-100 scale the stored scores use, e.g. 50.3."""
        return round(SystemConfig.risk_moderate_cutoff() * 100, 1)

    # ── Where each setting lives (new schema) ─────────────────────────
    #   risk cut-offs       -> dim_risk_level.min_score / max_score
    #   current term        -> the latest row of dim_academic_term
    #   institution, Ollama -> a settings file on this computer
    #                          (~/.earlyalert/settings.json)

    _LOCAL_KEYS = ("institution_name", "ollama_url", "ollama_model")

    @staticmethod
    def _local_path():
        from pathlib import Path
        return Path.home() / ".earlyalert" / "settings.json"

    @staticmethod
    def _read_local() -> dict:
        import json
        try:
            data = json.loads(SystemConfig._local_path().read_text(encoding="utf-8"))
            return {k: str(v) for k, v in data.items()
                    if k in SystemConfig._LOCAL_KEYS and v not in (None, "")}
        except Exception:
            return {}

    @staticmethod
    def _write_local(values: dict) -> None:
        import json
        path = SystemConfig._local_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = SystemConfig._read_local()
        data.update({k: v for k, v in values.items() if k in SystemConfig._LOCAL_KEYS})
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @staticmethod
    def _read_db(conn) -> dict:
        out: dict[str, str] = {}
        with conn.cursor() as cur:
            cur.execute("SELECT academic_year, semester FROM public.dim_academic_term "
                        "ORDER BY academic_year DESC, semester DESC LIMIT 1")
            row = cur.fetchone()
            if row:
                out["default_academic_year"] = str(row[0])
                out["default_semester"] = str(row[1])
            cur.execute("SELECT LOWER(risk_label), min_score FROM public.dim_risk_level")
            for label, lo in cur.fetchall():
                if lo is None:
                    continue
                if label.startswith("high"):
                    out["risk_high_threshold"] = f"{float(lo):.3f}"
                elif label.startswith("moderate") or label.startswith("medium"):
                    out["risk_moderate_threshold"] = f"{float(lo):.3f}"
        conn.commit()
        return out

    @staticmethod
    def snapshot(conn) -> dict:
        """Every setting as a {key: value} dict, read fresh (also refreshes
        the cache)."""
        global _cache
        values = {**_DEFAULTS, **SystemConfig._read_local()}
        if conn is not None:
            values.update(SystemConfig._read_db(conn))
        _cache = values
        return dict(values)

    @staticmethod
    def load(conn) -> None:
        """Load settings into the in-memory cache. Safe on app startup."""
        global _cache
        try:
            SystemConfig.snapshot(conn)
            print(f"[SystemConfig] Loaded: AY={SystemConfig.academic_year()}, "
                  f"Sem={SystemConfig.semester()}, "
                  f"Inst={SystemConfig.institution()}")
        except Exception as exc:
            print(f"[SystemConfig] Load failed (using defaults): {exc}")
            try:
                conn.rollback()
            except Exception:
                pass
            _cache = {**_DEFAULTS, **SystemConfig._read_local()}

    @staticmethod
    def ensure_term(conn, academic_year: str, semester: int) -> int:
        """term_key of (academic_year, semester), adding the term if new.
        Does not commit."""
        semester = 1 if int(semester) <= 1 else 2
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.dim_academic_term (academic_year, semester, term_label) "
                "VALUES (%s, %s, %s) ON CONFLICT (academic_year, semester) DO NOTHING",
                (academic_year, semester,
                 f"{'1st' if semester == 1 else '2nd'} Semester {academic_year}"))
            cur.execute("SELECT term_key FROM public.dim_academic_term "
                        "WHERE academic_year = %s AND semester = %s",
                        (academic_year, semester))
            return cur.fetchone()[0]

    @staticmethod
    def current_term_key(conn) -> int:
        """term_key of the current term (added if the database has none yet).
        Does not commit."""
        return SystemConfig.ensure_term(
            conn, SystemConfig.academic_year(), SystemConfig.semester())

    @staticmethod
    def save(conn, values: dict) -> None:
        """
        Save settings where they belong. Raises ValueError for a value that
        cannot be saved. Pass the academic year and semester together, and
        both cut-offs together.
        """
        local = {k: v for k, v in values.items() if k in SystemConfig._LOCAL_KEYS}
        try:
            import psycopg2.extensions as ext
            if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
                conn.rollback()
        except Exception:
            pass
        try:
            if "default_academic_year" in values or "default_semester" in values:
                ay  = str(values.get("default_academic_year", SystemConfig.academic_year()))
                sem = int(values.get("default_semester", SystemConfig.semester()))
                latest = SystemConfig._read_db(conn)
                if latest.get("default_academic_year"):
                    if (ay, sem) < (latest["default_academic_year"],
                                    int(latest["default_semester"])):
                        raise ValueError(
                            "The current term is the latest term in the database "
                            f"({latest['default_academic_year']}, semester "
                            f"{latest['default_semester']}); it can only move "
                            "forward. Older terms can still be viewed from each "
                            "page's term selector.")
                SystemConfig.ensure_term(conn, ay, sem)
            if "risk_high_threshold" in values or "risk_moderate_threshold" in values:
                high = float(values.get("risk_high_threshold", SystemConfig.risk_high_cutoff()))
                mod  = float(values.get("risk_moderate_threshold", SystemConfig.risk_moderate_cutoff()))
                if not 0 < mod < high < 1:
                    raise ValueError("Moderate cut-off must be below the High cut-off.")
                with conn.cursor() as cur:
                    for label, lo, hi in (("high", high, 1.0),
                                          ("moderate", mod, high),
                                          ("low", 0.0, mod)):
                        cur.execute(
                            "UPDATE public.dim_risk_level SET min_score = %s, max_score = %s "
                            "WHERE LOWER(risk_label) LIKE %s",
                            (round(lo, 4), round(hi, 4), label + "%"))
            changed = {k: v for k, v in values.items()
                       if k not in SystemConfig._LOCAL_KEYS}
            if changed:
                from services.activity_logger import ActivityLogger
                old = {k: _cache.get(k) for k in changed}
                ActivityLogger.log(conn, action="SETTINGS_CHANGED", entity_type="SETTINGS",
                                   description="Changed settings: " + ", ".join(
                                       f"{k} = {v}" for k, v in changed.items()),
                                   old_values=old, new_values=changed)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if local:
            SystemConfig._write_local(local)
        SystemConfig.snapshot(conn)

    @staticmethod
    def reload(conn) -> None:
        """
        Reload from DB and notify DataStore so all listening pages
        update their labels without a restart.
        """
        SystemConfig.load(conn)
        try:
            from services.data_store import DataStore
            DataStore.get()._notify("system_config")
        except Exception as exc:
            print(f"[SystemConfig] Notify failed: {exc}")

    @staticmethod
    def set_cache(key: str, value: str) -> None:
        """Update a single key in the in-memory cache (no DB write)."""
        _cache[key] = value