"""
Submission Service
==================
A log of every time an office saves its data to the database, so the
Guidance Admin can see who submitted what and when (FR8), and each office
keeps an upload history that survives signing out (FR4).

Stored in activity_log as action 'UPLOAD', entity_type 'SUBMISSION',
entity_id = the office key, with the details in metadata. The functions
below return the same fields as the old portal_submissions table.

Access rules (checked here, not only in the screens):
- An office account (MIS, SAO, Registrar) reads and writes only its own
  office's submissions.
- The Guidance admin may read every office's submissions and preview any
  office's saved data. It also submits Guidance's own data.
- Counselors cannot read or write submissions.
"""
from __future__ import annotations

from typing import Any, Optional

from services import roles as _roles
from services.auth_service import AuthService

# Portal keys whose data the merge needs, in display order.
SUBMISSION_PORTALS = ("mis", "sao", "registrar", "guidance")
PORTAL_LABELS = {
    "mis": "MIS Office",
    "sao": "SAO Office",
    "registrar": "Registrar's Office",
    "guidance": "Guidance Office",
}


def _own_portal() -> Optional[str]:
    """The portal key the current user may submit to, or None."""
    role = _roles.normalize(AuthService.current_role())
    if _roles.is_guidance_role(role):   # main admin and counselors
        return "guidance"
    if _roles.is_office_role(role):
        return role
    return None


def _ready(conn) -> None:
    """Clear a failed transaction left on the shared connection by another query."""
    try:
        import psycopg2.extensions as ext
        if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
            conn.rollback()
    except Exception:
        pass


def can_submit(portal_key: str) -> bool:
    return _own_portal() == portal_key


def can_read(portal_key: str) -> bool:
    return AuthService.is_guidance() or _own_portal() == portal_key


# A submission log entry is an upload (action UPLOAD) or a Guidance
# deletion of that office's uploaded data (action DELETE_UPLOAD).
_SUB_SELECT = """
    SELECT a.log_id                                AS submission_id,
           a.action                                AS action,
           a.entity_id                             AS portal_key,
           a.metadata->>'file_name'                AS file_name,
           COALESCE((a.metadata->>'rows_submitted')::int, 0) AS rows_submitted,
           (a.metadata->>'rows_in_table')::int     AS rows_in_table,
           u.username                              AS submitted_by,
           u.full_name                             AS submitter_name,
           a.log_timestamp                         AS submitted_at,
           (a.metadata->>'term_key')::int          AS term_key,
           t.academic_year, t.semester
    FROM   public.activity_log a
    LEFT JOIN public.dim_academic_term t
           ON t.term_key = (a.metadata->>'term_key')::int
    LEFT JOIN public.users u ON u.user_id = a.user_id
    WHERE  a.action IN ('UPLOAD', 'DELETE_UPLOAD') AND a.entity_type = 'SUBMISSION'
"""


def _rows(cur) -> list[dict[str, Any]]:
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _rows_in_term(conn) -> dict[str, int]:
    """{office: rows saved for the current term}."""
    from services.system_config import SystemConfig
    term_key = SystemConfig.current_term_key(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT office, COUNT(*) FROM public.stg_office_upload "
                    "WHERE term_key = %s GROUP BY office", (term_key,))
        return {o: n for o, n in cur.fetchall()}


class SubmissionService:
    @staticmethod
    def ensure_schema(conn) -> None:
        """Nothing to create: submissions are activity_log rows."""
        return None

    @staticmethod
    def record(conn, portal_key: str, file_name: str, rows_submitted: int,
               rows_in_table: Optional[int]) -> tuple[bool, str]:
        """Log one save to the database. Only the portal's own office may log it."""
        if not can_submit(portal_key):
            return False, "This account cannot submit data for that office."
        _ready(conn)
        from services.activity_logger import ActivityLogger
        from services.system_config import SystemConfig
        try:
            term_key = SystemConfig.current_term_key(conn)
            ok = ActivityLogger.log(
                conn,
                action="UPLOAD", entity_type="SUBMISSION", entity_id=portal_key,
                description=(f"{PORTAL_LABELS.get(portal_key, portal_key)} submitted "
                             f"{int(rows_submitted):,} rows"
                             + (f" ({file_name})" if file_name else "")),
                metadata={"office": portal_key,
                          "file_name": (file_name or "")[:255],
                          "rows_submitted": int(rows_submitted),
                          "rows_in_table": rows_in_table,
                          "term_key": term_key},
            )
            if not ok:
                conn.rollback()
                return False, "Could not write the submission to the activity log."
            conn.commit()
            return True, ""
        except Exception as exc:
            conn.rollback()
            return False, str(exc)

    @staticmethod
    def history(conn, portal_key: str, limit: int = 10) -> list[dict[str, Any]]:
        """Recent submissions for one office, newest first."""
        if not can_read(portal_key):
            raise PermissionError("Not allowed to view this office's submissions.")
        _ready(conn)
        with conn.cursor() as cur:
            cur.execute(_SUB_SELECT + " AND a.entity_id = %s "
                        "ORDER BY a.log_timestamp DESC, a.log_id DESC LIMIT %s",
                        (portal_key, int(limit)))
            out = _rows(cur)
        conn.commit()
        return out

    @staticmethod
    def all_history(conn, limit: int = 50) -> list[dict[str, Any]]:
        """Every office's submissions, newest first. Guidance accounts only."""
        if not AuthService.is_guidance():
            raise PermissionError("Only Guidance accounts can view all submissions.")
        _ready(conn)
        with conn.cursor() as cur:
            cur.execute(_SUB_SELECT + " ORDER BY a.log_timestamp DESC, a.log_id DESC "
                        "LIMIT %s", (int(limit),))
            out = _rows(cur)
        conn.commit()
        return out

    @staticmethod
    def latest_by_portal(conn) -> dict[str, Optional[dict[str, Any]]]:
        """The newest submission of each office. Guidance accounts only."""
        if not AuthService.is_guidance():
            raise PermissionError("Only Guidance accounts can view all submissions.")
        out: dict[str, Optional[dict[str, Any]]] = {k: None for k in SUBMISSION_PORTALS}
        _ready(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT ON (portal_key) * FROM ("
                        + _SUB_SELECT + ") s WHERE action = 'UPLOAD' "
                        "ORDER BY portal_key, submitted_at DESC, submission_id DESC")
            latest = {d["portal_key"]: d for d in _rows(cur)}
        counts = _rows_in_term(conn)
        for key in out:
            # An office counts as submitted only while it has data saved
            # for the current term (not after Guidance deleted it, and not
            # with an upload from an earlier term).
            if key in latest and counts.get(key, 0) > 0:
                out[key] = {**latest[key], "rows_in_term": counts[key]}
        conn.commit()
        return out

    @staticmethod
    def delete_upload(conn, portal_key: str) -> int:
        """
        Delete one office's uploaded data for the current term from the
        database (Guidance accounts only). Logs the deletion in the
        submission log. Returns the number of student rows deleted.
        """
        if not AuthService.is_guidance():
            raise PermissionError("Only Guidance accounts can delete uploaded data.")
        if portal_key not in SUBMISSION_PORTALS:
            raise ValueError(f"Unknown office '{portal_key}'.")
        _ready(conn)
        from services.activity_logger import ActivityLogger
        from services.system_config import SystemConfig
        try:
            term_key = SystemConfig.current_term_key(conn)
            with conn.cursor() as cur:
                cur.execute("DELETE FROM public.stg_office_upload "
                            "WHERE office = %s AND term_key = %s",
                            (portal_key, term_key))
                deleted = cur.rowcount
            label = PORTAL_LABELS.get(portal_key, portal_key)
            if not ActivityLogger.log(
                conn, action="DELETE_UPLOAD", entity_type="SUBMISSION",
                entity_id=portal_key,
                description=(f"{label} upload deleted by the Guidance Office "
                             f"({deleted:,} rows, {SystemConfig.term_label()})"),
                metadata={"office": portal_key,
                          "file_name": "Deleted by the Guidance Office",
                          "rows_submitted": deleted, "rows_in_table": 0,
                          "term_key": term_key},
            ):
                raise RuntimeError("Could not write the deletion to the activity log.")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        try:
            from services.data_store import DataStore
            DataStore.get().clear_portal(portal_key)
        except Exception:
            pass
        return deleted

    @staticmethod
    def rows_in_term(conn, portal_key: str) -> int:
        """Rows this office has saved for the current term."""
        return _rows_in_term(conn).get(portal_key, 0)
