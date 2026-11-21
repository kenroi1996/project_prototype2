"""
Submission Service
==================
A log of every time an office saves its data to the database, so the
Guidance admin can see who submitted what and when, and each office keeps
an upload history that survives signing out.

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
    if role == _roles.ADMIN:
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
    return AuthService.is_admin() or _own_portal() == portal_key


class SubmissionService:

    @staticmethod
    def ensure_schema(conn) -> None:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS public.portal_submissions (
                        submission_id   SERIAL PRIMARY KEY,
                        portal_key      VARCHAR(20)  NOT NULL,
                        file_name       VARCHAR(255),
                        rows_submitted  INTEGER      NOT NULL DEFAULT 0,
                        rows_in_table   INTEGER,
                        submitted_by    VARCHAR(100),
                        submitter_name  VARCHAR(150),
                        submitted_at    TIMESTAMP    NOT NULL DEFAULT NOW()
                    )
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_portal_submissions_portal_time
                        ON public.portal_submissions (portal_key, submitted_at DESC)
                """)
            conn.commit()
        except Exception as exc:
            print(f"[SubmissionService] schema error: {exc}")
            try:
                conn.rollback()
            except Exception:
                pass

    @staticmethod
    def record(conn, portal_key: str, file_name: str, rows_submitted: int,
               rows_in_table: Optional[int]) -> tuple[bool, str]:
        """Log one save to the database. Only the portal's own office may log it."""
        if not can_submit(portal_key):
            return False, "This account cannot submit data for that office."
        user = AuthService.current_user() or {}
        _ready(conn)
        from datetime import datetime
        try:
            with conn.cursor() as cur:
                # Time from this computer's clock, so it matches what users see.
                cur.execute(
                    """
                    INSERT INTO public.portal_submissions
                        (portal_key, file_name, rows_submitted, rows_in_table,
                         submitted_by, submitter_name, submitted_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (portal_key, (file_name or "")[:255], int(rows_submitted),
                     rows_in_table, user.get("username"), user.get("full_name"),
                     datetime.now()),
                )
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
            cur.execute(
                """
                SELECT submission_id, portal_key, file_name, rows_submitted,
                       rows_in_table, submitted_by, submitter_name, submitted_at
                FROM public.portal_submissions
                WHERE portal_key = %s
                ORDER BY submitted_at DESC, submission_id DESC
                LIMIT %s
                """,
                (portal_key, int(limit)),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    @staticmethod
    def all_history(conn, limit: int = 50) -> list[dict[str, Any]]:
        """Every office's submissions, newest first. Guidance admin only."""
        if not AuthService.is_admin():
            raise PermissionError("Only the Guidance admin can view all submissions.")
        _ready(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT submission_id, portal_key, file_name, rows_submitted,
                       rows_in_table, submitted_by, submitter_name, submitted_at
                FROM public.portal_submissions
                ORDER BY submitted_at DESC, submission_id DESC
                LIMIT %s
                """,
                (int(limit),),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    @staticmethod
    def latest_by_portal(conn) -> dict[str, Optional[dict[str, Any]]]:
        """The newest submission of each office. Guidance admin only."""
        if not AuthService.is_admin():
            raise PermissionError("Only the Guidance admin can view all submissions.")
        out: dict[str, Optional[dict[str, Any]]] = {k: None for k in SUBMISSION_PORTALS}
        _ready(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (portal_key)
                       submission_id, portal_key, file_name, rows_submitted,
                       rows_in_table, submitted_by, submitter_name, submitted_at
                FROM public.portal_submissions
                ORDER BY portal_key, submitted_at DESC, submission_id DESC
                """
            )
            cols = [d[0] for d in cur.description]
            for r in cur.fetchall():
                d = dict(zip(cols, r))
                if d["portal_key"] in out:
                    out[d["portal_key"]] = d
        return out
