
from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from services.data_store import DataStore


class _UserLoader(QThread):
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT u.user_id, u.username, u.full_name, u.email,
                           r.role_name, u.office, u.is_active, u.created_at,
                           u.last_login
                    FROM   public.users u
                    JOIN   public.roles r ON r.role_id = u.role_id
                    ORDER  BY u.created_at ASC
                """)
                rows = [dict(zip(
                    ["user_id","username","full_name","email",
                     "role","office","is_active","created_at","last_login"],
                    r
                )) for r in cur.fetchall()]
            self.finished.emit(rows)
        except Exception as e:
            self.error.emit(str(e))


class _UserDeleter(QThread):
    """
    Permanently removes a user account. Their activity log entries and
    interventions are kept, no longer linked to the account.
    Refuses unless the caller is the MIS Office, and never deletes the
    caller's own account.
    """
    finished = pyqtSignal()
    error    = pyqtSignal(str)

    def __init__(self, user_id: int):
        super().__init__()
        self._user_id = user_id

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        from services.auth_service import AuthService
        ok, err = AuthService.check_can_manage(conn, self._user_id)
        if not ok:
            self.error.emit(err)
            return
        try:
            who = AuthService._account_name(conn, self._user_id)
            with conn.cursor() as cur:
                # The account's interventions and activity log entries are
                # kept: their counselor_id / user_id become NULL through
                # the foreign keys (ON DELETE SET NULL), so the audit
                # trail survives (NFR2).
                cur.execute(
                    "DELETE FROM public.users WHERE user_id = %s",
                    (self._user_id,),
                )
                if cur.rowcount == 0:
                    raise ValueError(
                        "User not found — may have already been deleted.")
            AuthService._audit(conn, "USER_DELETED", self._user_id,
                               f"Permanently deleted the account of {who}.")
            conn.commit()
            self.finished.emit()
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            self.error.emit(str(exc))


class _ConfigLoader(QThread):
    finished = pyqtSignal(dict)
    error    = pyqtSignal(str)

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No DB connection.")
            return
        try:
            from services.system_config import SystemConfig
            cfg = SystemConfig.snapshot(conn)
            self.finished.emit(cfg)
        except Exception as e:
            self.error.emit(str(e))


class _AuditLoader(QThread):
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    def __init__(self, username: str):
        super().__init__()
        self._username = username

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No DB connection.")
            return
        try:
            with conn.cursor() as cur:
                # This account's sign-ins, plus failed attempts made with
                # its username (those have no user_id).
                cur.execute("""
                    SELECT a.log_timestamp, a.action, a.description, a.status
                    FROM   public.activity_log a
                    LEFT JOIN public.users u ON u.user_id = a.user_id
                    WHERE  a.action IN ('LOGIN', 'LOGIN_FAILED', 'LOGOUT')
                      AND  (u.username = %s
                            OR (a.user_id IS NULL AND a.entity_id = %s))
                    ORDER  BY a.log_timestamp DESC
                    LIMIT  20
                """, (self._username, self._username))
                rows = cur.fetchall()
            self.finished.emit(rows)
        except Exception as e:
            self.error.emit(str(e))


class _AllActivityLoader(QThread):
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
            if f.get("username"):
                clauses.append("(u.username ILIKE %s OR u.full_name ILIKE %s)")
                params += [f"%{f['username']}%"] * 2
            if f.get("action"):
                clauses.append("al.action = %s")
                params.append(f["action"])
            if f.get("status"):
                clauses.append("al.status = %s")
                params.append(f["status"])
            if f.get("date_from"):
                clauses.append("al.log_timestamp >= %s")
                params.append(f["date_from"])
            if f.get("date_to"):
                clauses.append("al.log_timestamp <= %s")
                params.append(f["date_to"] + " 23:59:59")
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            sql = f"""
                SELECT al.log_id, al.log_timestamp,
                       COALESCE(u.full_name, al.entity_id) AS user_name,
                       al.action, al.description, al.status
                FROM   public.activity_log al
                LEFT JOIN public.users u ON u.user_id = al.user_id
                {where}
                ORDER  BY al.log_timestamp DESC
                LIMIT  500
            """
            with conn.cursor() as cur:
                cur.execute(sql, params)
                cols = [d[0] for d in cur.description]
                self.finished.emit([dict(zip(cols, r)) for r in cur.fetchall()])
        except Exception as exc:
            self.error.emit(str(exc))


class _ActivityLogCleaner(QThread):
    finished = pyqtSignal(int)
    error    = pyqtSignal(str)

    def __init__(self, ids: list[int] | None = None,
                 filters: dict | None = None):
        super().__init__()
        self._ids     = ids
        self._filters = filters or {}

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                if self._ids is not None:
                    cur.execute(
                        "DELETE FROM public.activity_log "
                        "WHERE log_id = ANY(%s) RETURNING log_id",
                        (self._ids,)
                    )
                else:
                    f       = self._filters
                    clauses = []
                    params  = []
                    if f.get("username"):
                        clauses.append(
                            "user_id IN (SELECT user_id FROM public.users "
                            "WHERE username ILIKE %s OR full_name ILIKE %s)")
                        params += [f"%{f['username']}%"] * 2
                    if f.get("action"):
                        clauses.append("action = %s")
                        params.append(f["action"])
                    if f.get("status"):
                        clauses.append("status = %s")
                        params.append(f["status"])
                    if f.get("date_from"):
                        clauses.append("log_timestamp >= %s")
                        params.append(f["date_from"])
                    if f.get("date_to"):
                        clauses.append("log_timestamp <= %s")
                        params.append(f["date_to"] + " 23:59:59")
                    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
                    cur.execute(
                        f"DELETE FROM public.activity_log {where} RETURNING log_id",
                        params
                    )
                deleted = len(cur.fetchall())
            conn.commit()
            self.finished.emit(deleted)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            self.error.emit(str(exc))