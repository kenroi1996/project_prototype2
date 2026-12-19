"""
PostgreSQL database service: office uploads.

Each office's uploaded rows are kept in public.stg_office_upload, one row
per office + term + student. row_data (JSONB) holds:
  - every column of the uploaded file, exactly as typed, under "_raw",
    with the file's column order in "_columns";
  - the columns the app knows (PORTAL_SOURCE_CONFIGS below) again under
    their database names, as numbers where they are numbers, for the
    dashboard and analytics queries.
Uploads go to the current term. The Guidance Admin's merge reads them back
(pull_data) with every uploaded column, so the prediction can pick
whichever columns the active model needs.
"""

import psycopg2
from psycopg2.extras import Json
from typing import Optional, List, Dict, Any
import logging

import config

logger = logging.getLogger(__name__)


# ── Portal source table configurations ─────────────────────────────

PORTAL_SOURCE_CONFIGS = {
    "mis": {
        "id_field": "id_no",
        "field_map": {
            "ID_NO": "id_no",
            "SYSTEMCODE": "systemcode",
            "PROGRAM": "program",
            "COLLEGE": "college",
            "DEPARTMENT": "department",
            "SECCODE": "seccode",
            "YEAR": "year",
            "SEX_CODE": "sex_code",
            "HOME_ADDRESS": "home_address",
            "CIVIL_STATUS": "civil_status",
            "RELIGION": "religion",
            "FINAL_AVG_GRD": "final_avg_grd",
        },
        "numeric_fields": {"year": int, "final_avg_grd": float},
    },
    "sao": {
        "id_field": "student_id",
        "field_map": {
            "STUDENT_ID": "student_id",
            "SCHOLARSHIP_APPLICANT": "scholarship_applicant",
            "SCHOLARSHIP_TYPE": "scholarship_type",
            "GENDER": "gender",
            "BIRTHDATE": "birthdate",
            "MUNICIPALITY": "municipality",
            "PROGRAM": "program",
            "TES_AWARD_NO": "tes_award_no",
        },
        # Other names SAO's own export uses for the same columns.
        "aliases": {"student_id": ["IDNO", "ID_NO"],
                    "scholarship_type": ["SCHOLARSHIP_PROGRAM"]},
        "numeric_fields": {},
        "boolean_fields": {"scholarship_applicant": lambda v: str(v).strip().lower() in ("true", "1", "yes", "t", "y", "with", "approved", "scholar")},
    },
    "registrar": {
        "id_field": "student_id",
        "field_map": {
            "student_id": "student_id",
            "lastname": "lastname",
            "firstname": "firstname",
            "gender": "gender",
            "hs_gpa": "hs_gpa",
            "year_graduated": "year_graduated",
            "shs_strand": "shs_strand",
            "hs_type": "hs_type",
            "graduation_honors": "graduation_honors",
            "hs_school": "hs_school",
            "municipality": "municipality",
            "home_address": "home_address",
            "year_enrolled": "year_enrolled",
            "first_yr_1st_sem": "first_yr_1st_sem",
        },
        "numeric_fields": {"hs_gpa": float, "year_graduated": int, "year_enrolled": int,
                           "first_yr_1st_sem": float},
    },
    "guidance": {
        "id_field": "student_id",
        "field_map": {
            "Date": "exam_date",
            "student_id": "student_id",
            "systemcode": "systemcode",
            "last_name": "last_name",
            "first_name": "first_name",
            "entrance_exam_score": "entrance_exam_score",
            "family_income_bracket": "family_income_bracket",
            "parent_highest_education": "parent_highest_education",
            "applicant_age": "applicant_age",
            "home_municipality": "home_municipality",
            "program_code": "program_code",
            "internet_access": "internet_access",
            "dedicated_device": "dedicated_device",
        },
        "numeric_fields": {"entrance_exam_score": float, "applicant_age": int},
    },
}


def match_columns(config: Dict[str, Any], headers: List[str]) -> Dict[str, int]:
    """
    Map each database column of a portal to its index in the uploaded
    headers. Matching ignores letter case, surrounding spaces, and
    spaces vs underscores, and also accepts the portal's known aliases.
    """
    header_lookup = {h.upper().strip().replace(" ", "_"): h for h in headers}
    header_lower_lookup = {h.lower(): h for h in headers}

    col_indices: Dict[str, int] = {}
    for csv_col, db_col in config["field_map"].items():
        if csv_col in headers:
            col_indices[db_col] = headers.index(csv_col)
        elif csv_col.upper() in header_lookup:
            col_indices[db_col] = headers.index(header_lookup[csv_col.upper()])
        elif csv_col.lower() in header_lower_lookup:
            col_indices[db_col] = headers.index(header_lower_lookup[csv_col.lower()])
    for db_col, names in (config.get("aliases") or {}).items():
        if db_col in col_indices:
            continue
        for name in names:
            if name.upper() in header_lookup:
                col_indices[db_col] = headers.index(header_lookup[name.upper()])
                break
    return col_indices


# Template columns whose name does not itself name the model input they
# supply (the rest are matched through model_inputs' accepted names).
_SUPPLIES: Dict[str, Dict[str, str]] = {
    "sao":      {"TES_AWARD_NO": "tes_grant"},        # TES grant = has an award no.
    "guidance": {"family_income_bracket": "household_income"},
}


def required_columns(portal_key: str, model_features: List[str]) -> List[str]:
    """The office's template columns that supply an input of the active
    model (e.g. the Registrar's first_yr_1st_sem for the first-semester
    grade). Without a model, none beyond the student ID."""
    from services import model_inputs
    config = PORTAL_SOURCE_CONFIGS.get(portal_key)
    if not config or not model_features:
        return []
    canon = {model_inputs.resolve(f) for f in model_features} - {None}
    keys = {model_inputs._key(f) for f in model_features}
    extra = _SUPPLIES.get(portal_key, {})
    out = []
    for csv_col, db_col in config["field_map"].items():
        if db_col == config["id_field"]:
            continue
        c = extra.get(csv_col) or model_inputs.resolve(csv_col)
        if (c and c in canon) or model_inputs._key(csv_col) in keys:
            out.append(csv_col)
    return out


def active_model_features(conn) -> List[str]:
    """Input names of the active model bundle, read from its registry
    record (no need to load the model itself). [] if none or on error."""
    if conn is None:
        return []
    try:
        from services.model_bundle import active_version
        v = active_version(conn)
        return list((v or {}).get("meta", {}).get("features") or [])
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return []


def check_upload_columns(portal_key: str, headers: List[str],
                         model_features: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    FR3: check an office's file has the columns the system needs.

    Returns {"id_column": name of the student ID column,
             "has_id": bool,            # without it the upload is refused
             "missing": [expected column names not found],
             "missing_required": [missing columns the active model needs]}.
    """
    config = PORTAL_SOURCE_CONFIGS.get(portal_key)
    if not config:
        return {"id_column": "", "has_id": False, "missing": [], "missing_required": []}
    found = match_columns(config, headers)
    by_db = {db: csv for csv, db in config["field_map"].items()}
    id_field = config["id_field"]
    missing = [csv for csv, db in config["field_map"].items() if db not in found]
    required = required_columns(portal_key, model_features or [])
    return {
        "id_column": by_db.get(id_field, id_field),
        "has_id": id_field in found,
        "missing": missing,
        "missing_required": [c for c in required if c in missing],
    }


STAGING_TABLE = "public.stg_office_upload"


def _convert(db_col: str, value, config: Dict[str, Any]):
    """Text from the file -> the value kept in row_data (numbers as numbers,
    blanks as null). Unreadable numbers become null, as before."""
    numeric = config.get("numeric_fields", {})
    boolean = config.get("boolean_fields", {})
    if db_col in boolean:
        return bool(boolean[db_col](value))
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    if db_col in numeric:
        try:
            num = float(text)
            return int(num) if numeric[db_col] is int else num
        except (ValueError, TypeError):
            return None
    return text


class DatabaseService:
    def __init__(self, host=None, port=None, database=None,
                 user=None, password=None):
        self.conn_params = {
            "host": host or config.DB_HOST,
            "port": port or config.DB_PORT,
            "database": database or config.DB_NAME,
            "user": user or config.DB_USER,
            "password": password if password is not None else config.DB_PASSWORD,
        }
        self._conn: Optional[psycopg2.extensions.connection] = None

    def connect(self) -> bool:
        try:
            self._conn = psycopg2.connect(**self.conn_params)
            logger.info("Connected to PostgreSQL: %s", self.conn_params["database"])
            return True
        except psycopg2.Error as e:
            logger.error("Failed to connect: %s", e)
            print(f"[DB CONNECT ERROR] {e}")
            return False

    def disconnect(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()
        return False

    def _term_key(self) -> int:
        from services.system_config import SystemConfig
        key = SystemConfig.current_term_key(self._conn)
        self._conn.commit()
        return key

    # ── PULL: staging -> headers/rows ─────────────────────────────────

    def pull_data(self, portal_key: str, limit: Optional[int] = None,
                  where_clause: Optional[str] = None,
                  term_key: Optional[int] = None) -> Dict[str, Any]:
        """This office's uploaded rows for the current term (or term_key),
        as {headers, rows} with every column that was uploaded."""
        if not self._conn:
            raise RuntimeError("Not connected to database")
        config = PORTAL_SOURCE_CONFIGS.get(portal_key)
        if not config:
            return {"success": False, "error": f"Unknown portal: {portal_key}"}
        if term_key is None:
            term_key = self._term_key()
        sql = (f"SELECT row_data FROM {STAGING_TABLE} "
               "WHERE office = %s AND term_key = %s ORDER BY student_id")
        params: list = [portal_key, term_key]
        if limit:
            sql += " LIMIT %s"
            params.append(int(limit))
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            records = [data or {} for (data,) in cur.fetchall()]

        # Every column that was uploaded, in the file's order. Rows saved
        # before uploads kept every column only have the known columns.
        csv_for_db = {db: csv for csv, db in config["field_map"].items()}
        headers: list = []
        for data in records:
            cols = data.get("_columns") or [csv_for_db[k] for k in data
                                             if k in csv_for_db]
            for c in cols:
                if c not in headers:
                    headers.append(c)
        rows = []
        for data in records:
            raw = data.get("_raw")
            if raw is None:   # older row: known columns only
                raw = {csv_for_db[k]: ("" if v is None else str(v))
                       for k, v in data.items() if k in csv_for_db}
            rows.append([str(raw.get(h, "")) for h in headers])
        self._conn.commit()
        return {"success": True, "headers": headers, "rows": rows,
                "total": len(rows), "table": "stg_office_upload"}

    # ── PUSH: uploaded file -> staging ────────────────────────────────

    def _count(self, portal_key: str, term_key: int) -> int:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {STAGING_TABLE} "
                        "WHERE office = %s AND term_key = %s", (portal_key, term_key))
            return cur.fetchone()[0]

    def push_data(self, portal_key: str, headers: List[str], rows: List[List[str]]) -> Dict[str, Any]:
        """
        Save an office's rows for the current term. A student already
        uploaded this term is replaced, not duplicated. Returns counts so
        the screen can say how many rows were processed and how many are
        new: a student listed twice in the same file counts once.
        """
        if not self._conn:
            raise RuntimeError("Not connected to database")
        config = PORTAL_SOURCE_CONFIGS.get(portal_key)
        if not config:
            return {"success": False, "error": f"Unknown portal: {portal_key}", "inserted": 0}

        id_field = config["id_field"]
        col_indices = match_columns(config, headers)
        if id_field not in col_indices:
            return {"success": False, "inserted": 0,
                    "error": f"No student ID column for {portal_key}."}

        from services.auth_service import AuthService
        uid = AuthService.current_user_id()
        uploaded_by = int(uid) if uid else None

        term_key = self._term_key()
        count_before = self._count(portal_key, term_key)

        # Columns the app knows, by position -> their standard name.
        known_name = {idx: csv for csv, db in config["field_map"].items()
                      for d, idx in col_indices.items() if d == db}
        records: Dict[str, Dict[str, Any]] = {}
        duplicate_id_examples: List[str] = []
        errors: List[str] = []
        for i, row in enumerate(rows):
            data = {db_col: _convert(db_col, row[idx] if idx < len(row) else None, config)
                    for db_col, idx in col_indices.items()}
            # Every uploaded column, as typed. A known column is stored
            # under its standard name (e.g. "id no" -> "ID_NO") so the
            # merge recognises it; any other column keeps its own name.
            columns = [known_name.get(i, str(h).strip()) for i, h in enumerate(headers)]
            data["_columns"] = columns
            data["_raw"] = {col: ("" if i >= len(row) or row[i] is None else str(row[i]))
                            for i, col in enumerate(columns)}
            sid = data.get(id_field)
            # The student_id column holds the ID in the merge's normalized
            # form (lower case, no dashes or spaces), the same form saved in
            # dim_student, so the two can be joined. row_data keeps the ID
            # exactly as the office typed it.
            from services.merge_engine import MergeEngine
            sid = MergeEngine._normalize_id("" if sid is None else str(sid))
            if not sid:
                errors.append(f"Row {i + 1}: no student ID")
                continue
            if sid in records and len(duplicate_id_examples) < 10:
                duplicate_id_examples.append(sid)
            records[sid] = data          # last occurrence wins, as before
        n_duplicate_ids = len(rows) - len(errors) - len(records)

        from psycopg2.extras import execute_values
        try:
            with self._conn.cursor() as cur:
                execute_values(cur, f"""
                    INSERT INTO {STAGING_TABLE}
                        (office, term_key, student_id, row_data, uploaded_by, uploaded_at)
                    VALUES %s
                    ON CONFLICT (office, term_key, student_id) DO UPDATE
                       SET row_data    = EXCLUDED.row_data,
                           uploaded_by = EXCLUDED.uploaded_by,
                           uploaded_at = EXCLUDED.uploaded_at
                """, [(portal_key, term_key, sid[:50], Json(data), uploaded_by)
                      for sid, data in records.items()],
                    template="(%s, %s, %s, %s, %s, now())", page_size=1000)
            self._conn.commit()
        except psycopg2.Error as e:
            self._conn.rollback()
            return {"success": False, "inserted": 0, "error": str(e)}

        actual_count = self._count(portal_key, term_key)
        self._conn.commit()
        print(f"[DB] {portal_key}: rows={len(rows)}, saved={len(records)}, "
              f"no_id={len(errors)}, duplicates={n_duplicate_ids}, "
              f"in_term={actual_count}")
        return {
            "success": True,
            "inserted": len(records),
            "errors": errors,
            "total": len(rows),
            "table": "stg_office_upload",
            "actual_db_count": actual_count,
            "count_before": count_before,
            "net_new_rows": actual_count - count_before,
            "duplicate_ids_in_source": n_duplicate_ids,
            "duplicate_id_examples": duplicate_id_examples,
        }

    def get_stats(self, portal_key: str) -> Dict[str, Any]:
        """Rows this office has uploaded for the current term."""
        empty = {"total_records": 0, "table": "stg_office_upload", "programs": []}
        if not self._conn:
            return {**empty, "error": "Not connected to database"}
        if portal_key not in PORTAL_SOURCE_CONFIGS:
            return {**empty, "error": f"Unknown portal: {portal_key}"}
        try:
            term_key = self._term_key()
            with self._conn.cursor() as cur:
                count = self._count(portal_key, term_key)
                cur.execute(f"SELECT DISTINCT row_data->>'program' FROM {STAGING_TABLE} "
                            "WHERE office = %s AND term_key = %s "
                            "AND row_data->>'program' IS NOT NULL ORDER BY 1",
                            (portal_key, term_key))
                programs = [r[0] for r in cur.fetchall()]
            self._conn.commit()
        except psycopg2.Error as e:
            self._conn.rollback()
            return {**empty, "error": str(e)}
        return {"total_records": count, "table": "stg_office_upload",
                "programs": programs}

    def get_all_stats(self) -> Dict[str, Any]:
        return {key: self.get_stats(key) for key in PORTAL_SOURCE_CONFIGS}
