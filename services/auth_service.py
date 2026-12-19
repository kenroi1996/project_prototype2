"""
Auth Service
============
Manages user authentication and the current session for EarlyAlert.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from services import roles as _roles

_SESSION: Optional[dict] = None

# ── Login throttling ────────────────────────────────────────────────────
# After MAX_FAILED_ATTEMPTS failed logins for the same username within
# LOCKOUT_WINDOW_MINUTES, further attempts are rejected until the window
# rolls past the oldest of those attempts. Counted against the existing
# activity_log rather than a new table.
MAX_FAILED_ATTEMPTS   = 5
LOCKOUT_WINDOW_MINUTES = 15


class AuthService:

    @staticmethod
    def login(conn, username: str, password: str) -> tuple[bool, str]:
        global _SESSION

        if not username or not password:
            return False, "Username and password are required."

        try:
            import bcrypt

            recent_failures = _recent_failed_attempts(conn, username.strip())
            if recent_failures >= MAX_FAILED_ATTEMPTS:
                _log_failed_attempt(
                    conn, username,
                    f"Locked out — {recent_failures} failed attempts in "
                    f"the last {LOCKOUT_WINDOW_MINUTES} min",
                )
                return False, (
                    f"Too many failed login attempts. "
                    f"Please try again in {LOCKOUT_WINDOW_MINUTES} minutes."
                )

            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT u.user_id, u.username, u.password_hash,
                           u.full_name, u.email, r.role_name, u.office,
                           u.is_active
                    FROM   public.users u
                    JOIN   public.roles r ON r.role_id = u.role_id
                    WHERE  u.username = %s
                    """,
                    (username.strip(),),
                )
                row = cur.fetchone()

            if row is None:
                _log_failed_attempt(conn, username, "User not found")
                return False, "Invalid username or password."

            (user_id, db_username, pw_hash,
             full_name, email, role, office, is_active) = row

            # Disabled accounts show generic message — no hint that the
            # account exists, consistent with security best practice.
            if not is_active:
                _log_failed_attempt(conn, username, "Account disabled")
                return False, "Invalid username or password."

            if not bcrypt.checkpw(password.encode(), pw_hash.encode()):
                _log_failed_attempt(conn, username, "Wrong password")
                return False, "Invalid username or password."

            # ── Update last_login timestamp ───────────────────────────
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE public.users SET last_login = NOW() WHERE user_id = %s",
                        (user_id,),
                    )
            except Exception as _le:
                print(f"[AuthService] last_login update failed (non-fatal): {_le}")

            # ── Build session ─────────────────────────────────────────
            session_id = str(uuid.uuid4())
            _SESSION = {
                "user_id":    str(user_id),
                "username":   db_username,
                "full_name":  full_name,
                "email":      email or "",
                "role":       _roles.normalize(role),
                "office":     office or "",
                "session_id": session_id,
                "login_at":   datetime.now().isoformat(),
            }

            from services.activity_logger import ActivityLogger
            ActivityLogger.log(
                conn,
                action      = "LOGIN",
                entity_type = "SESSION",
                entity_id   = session_id,
                description = f"{full_name} logged in successfully.",
                status      = "SUCCESS",
            )
            conn.commit()

            print(f"[AuthService] Login: {full_name} ({role}) — session {session_id[:8]}…")
            return True, ""

        except Exception as exc:
            print(f"[AuthService] Login error: {exc}")
            return False, f"Database error during login: {exc}"

    # ── Activity log for account changes (FR6) ──────────────────────────
    # Written in the same transaction as the change, so a change is never
    # saved without its log entry (or the other way round).

    @staticmethod
    def _account_name(conn, user_id) -> str:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT username, full_name FROM public.users "
                            "WHERE user_id = %s", (int(user_id),))
                row = cur.fetchone()
            if row:
                return f"{row[1] or row[0]} (@{row[0]})"
        except Exception:
            pass
        return f"user #{user_id}"

    @staticmethod
    def _audit(conn, action: str, user_id, description: str, *,
               old=None, new=None, status: str = "SUCCESS",
               anonymous: bool = False) -> None:
        from services.activity_logger import ActivityLogger
        ActivityLogger.log(conn, action=action, entity_type="USER",
                           entity_id=str(user_id) if user_id is not None else None,
                           description=description, old_values=old, new_values=new,
                           status=status, anonymous=anonymous)

    # ── User account management (FR5: MIS Office) ───────────────────────
    # Every method below refuses unless the logged-in user is an MIS
    # Office account. MIS may create and manage accounts of every role,
    # but never its own account here (so it cannot lock itself out by
    # demoting, disabling or deleting itself). The screens hide those
    # buttons too; these checks are the real lock.

    @staticmethod
    def create_user(conn, username: str, password_hash: str, full_name: str,
                     email: str | None, role: str, office: str | None) -> tuple[bool, str]:
        """Insert a new user account. Returns (ok, error_message)."""
        if not AuthService.is_mis():
            return False, "Only the MIS Office can create accounts."
        role = _roles.normalize(role)
        if role not in _roles.ASSIGNABLE_ROLES:
            return False, f"Unknown role '{role}'."
        office = office or _roles.office_for(role)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.users
                        (username, password_hash, full_name, email, role_id, office)
                    VALUES (%s, %s, %s, %s,
                            (SELECT role_id FROM public.roles WHERE role_name = %s),
                            %s)
                    """,
                    (username, password_hash, full_name, email, role, office),
                )
                cur.execute("SELECT user_id FROM public.users WHERE username = %s",
                            (username,))
                new_id = cur.fetchone()[0]
            AuthService._audit(conn, "USER_CREATED", new_id,
                               f"Created account {full_name} (@{username}) "
                               f"with role {role}.",
                               new={"username": username, "role": role, "office": office})
            conn.commit()
            return True, ""
        except Exception as exc:
            conn.rollback()
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                return False, f"Username '{username}' already exists."
            return False, str(exc)

    @staticmethod
    def user_role(conn, user_id) -> Optional[str]:
        """Stored role of an account, or None if it does not exist."""
        with conn.cursor() as cur:
            cur.execute("SELECT r.role_name FROM public.users u "
                        "JOIN public.roles r ON r.role_id = u.role_id "
                        "WHERE u.user_id=%s", (int(user_id),))
            row = cur.fetchone()
        return _roles.normalize(row[0]) if row else None

    @staticmethod
    def check_can_manage(conn, user_id) -> tuple[bool, str]:
        """
        True if the current user may change, disable, reset or delete
        this account: the caller must be the MIS Office, and the target
        must exist and must not be the caller's own account.
        """
        if not AuthService.is_mis():
            return False, "Only the MIS Office can manage accounts."
        if str(user_id) == str(AuthService.current_user_id()):
            return False, "You cannot change your own account here."
        try:
            target = AuthService.user_role(conn, user_id)
        except Exception as exc:
            conn.rollback()
            return False, str(exc)
        if target is None:
            return False, "User not found — may have already been deleted."
        return True, ""

    @staticmethod
    def set_user_role(conn, user_id: int, role: str) -> tuple[bool, str]:
        role = _roles.normalize(role)
        if role not in _roles.ASSIGNABLE_ROLES:
            return False, f"Unknown role '{role}'."
        ok, err = AuthService.check_can_manage(conn, user_id)
        if not ok:
            return False, err
        try:
            old_role = AuthService.user_role(conn, user_id)
            who = AuthService._account_name(conn, user_id)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.users SET role_id = "
                    "(SELECT role_id FROM public.roles WHERE role_name=%s), "
                    "office=%s WHERE user_id=%s",
                    (role, _roles.office_for(role), user_id),
                )
            AuthService._audit(conn, "ROLE_CHANGED", user_id,
                               f"Changed the role of {who} from {old_role} to {role}.",
                               old={"role": old_role}, new={"role": role})
            conn.commit()
            return True, ""
        except Exception as exc:
            conn.rollback()
            return False, str(exc)

    @staticmethod
    def set_user_active(conn, user_id: int, active: bool) -> tuple[bool, str]:
        ok, err = AuthService.check_can_manage(conn, user_id)
        if not ok:
            return False, err
        try:
            who = AuthService._account_name(conn, user_id)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.users SET is_active=%s WHERE user_id=%s",
                    (active, user_id),
                )
            AuthService._audit(conn, "USER_ENABLED" if active else "USER_DISABLED",
                               user_id,
                               f"{'Enabled' if active else 'Disabled'} the account of {who}.",
                               old={"is_active": not active}, new={"is_active": active})
            conn.commit()
            return True, ""
        except Exception as exc:
            conn.rollback()
            return False, str(exc)

    @staticmethod
    def change_own_password(conn, user_id: int, current_password: str,
                             new_password: str) -> tuple[bool, str]:
        """
        Self-service password change — verifies the current password
        before setting the new one. Distinct from change_password()
        below, which is the admin-forced reset flow with no current-
        password check. Moved here from ui/pages/settings/security_tab.py.
        """
        try:
            import bcrypt

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT password_hash FROM public.users WHERE user_id=%s",
                    (user_id,),
                )
                row = cur.fetchone()

            if not row or not bcrypt.checkpw(current_password.encode(), row[0].encode()):
                AuthService._audit(conn, "PASSWORD_CHANGED", user_id,
                                   "Password change refused: current password incorrect.",
                                   status="FAILED")
                conn.commit()
                return False, "Current password is incorrect."

            new_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.users SET password_hash=%s WHERE user_id=%s",
                    (new_hash, user_id),
                )
            AuthService._audit(conn, "PASSWORD_CHANGED", user_id,
                               f"{AuthService._account_name(conn, user_id)} changed their password.")
            conn.commit()
            return True, ""
        except Exception as exc:
            conn.rollback()
            return False, str(exc)

    @staticmethod
    def logout(conn=None) -> None:
        global _SESSION
        if _SESSION and conn:
            try:
                from services.activity_logger import ActivityLogger
                ActivityLogger.log(
                    conn,
                    action      = "LOGOUT",
                    entity_type = "SESSION",
                    entity_id   = _SESSION.get("session_id", ""),
                    description = f"{_SESSION['full_name']} logged out.",
                    status      = "SUCCESS",
                )
                conn.commit()
            except Exception as exc:
                print(f"[AuthService] Logout log error: {exc}")

        print(f"[AuthService] Session ended for "
              f"{(_SESSION or {}).get('username', '?')}")
        _SESSION = None

    @staticmethod
    def current_user() -> Optional[dict]:
        return _SESSION

    @staticmethod
    def is_logged_in() -> bool:
        return _SESSION is not None

    @staticmethod
    def current_user_id() -> Optional[str]:
        return _SESSION["user_id"] if _SESSION else None

    @staticmethod
    def current_username() -> Optional[str]:
        return _SESSION["username"] if _SESSION else None

    @staticmethod
    def current_full_name() -> str:
        return _SESSION["full_name"] if _SESSION else "Unknown"

    @staticmethod
    def current_session_id() -> Optional[str]:
        return _SESSION["session_id"] if _SESSION else None

    @staticmethod
    def current_role() -> Optional[str]:
        return _SESSION["role"] if _SESSION else None

    @staticmethod
    def is_admin() -> bool:
        """True only for accounts with the stored role 'admin' (the main
        Guidance admin). For Guidance features use is_guidance()."""
        return (_SESSION or {}).get("role") == _roles.ADMIN

    @staticmethod
    def is_guidance() -> bool:
        """Guidance Admin actor: the main admin and counselors (FR8–FR14)."""
        return _roles.is_guidance_role((_SESSION or {}).get("role"))

    @staticmethod
    def is_mis() -> bool:
        """MIS Office: accounts, activity log, model bundles (FR5–FR7)."""
        return _roles.is_mis_role((_SESSION or {}).get("role"))

    @staticmethod
    def is_office_user() -> bool:
        """True for MIS, SAO and Registrar accounts."""
        return _roles.is_office_role((_SESSION or {}).get("role"))

    # ── Password recovery ─────────────────────────────────────────────

    SECURITY_QUESTIONS = [
        "What was the name of your first pet?",
        "What is your mother's maiden name?",
        "What was the name of your primary school?",
        "What was your childhood nickname?",
        "What city were you born in?",
        "What is the name of your favorite teacher?",
    ]

    @staticmethod
    def needs_security_setup(conn) -> bool:
        """Return True if the current user has no security question set."""
        if not _SESSION:
            return False
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT security_question FROM public.users "
                    "WHERE user_id = %s",
                    (_SESSION["user_id"],)
                )
                row = cur.fetchone()
                return row is None or row[0] is None
        except Exception:
            return False

    @staticmethod
    def needs_password_change(conn) -> bool:
        """Return True if the current user must change their password."""
        if not _SESSION:
            return False
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT force_password_change FROM public.users "
                    "WHERE user_id = %s",
                    (_SESSION["user_id"],)
                )
                row = cur.fetchone()
                return bool(row and row[0])
        except Exception:
            return False

    @staticmethod
    def set_security_question(conn, question: str, answer: str) -> tuple[bool, str]:
        """Save security question and hashed answer for the current user."""
        if not _SESSION:
            return False, "Not logged in."
        if not question or not answer:
            return False, "Question and answer are required."
        try:
            import bcrypt
            answer_hash = bcrypt.hashpw(
                answer.strip().lower().encode(), bcrypt.gensalt()
            ).decode()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.users
                    SET    security_question    = %s,
                           security_answer_hash = %s
                    WHERE  user_id = %s
                    """,
                    (question, answer_hash, _SESSION["user_id"])
                )
            conn.commit()
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def get_security_question(conn, username: str) -> tuple[bool, str]:
        """
        Return (found, question) for the given username.
        Returns (False, error_msg) if user not found or no question set.
        """
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT security_question FROM public.users "
                    "WHERE username = %s AND is_active = TRUE",
                    (username.strip(),)
                )
                row = cur.fetchone()
            if row is None:
                return False, "Username not found."
            if not row[0]:
                return False, (
                    "No security question set for this account. "
                    "Please contact your administrator."
                )
            return True, row[0]
        except Exception as e:
            return False, str(e)

    @staticmethod
    def verify_security_answer(
        conn, username: str, answer: str
    ) -> tuple[bool, str]:
        """
        Verify the security answer for a given username.
        Returns (True, "") on success, (False, error_msg) on failure.
        """
        try:
            import bcrypt
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT security_answer_hash FROM public.users "
                    "WHERE username = %s AND is_active = TRUE",
                    (username.strip(),)
                )
                row = cur.fetchone()
            if row is None or not row[0]:
                return False, "Username not found or no security question set."
            if not bcrypt.checkpw(
                answer.strip().lower().encode(), row[0].encode()
            ):
                return False, "Incorrect answer."
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def reset_password_with_answer(
        conn, username: str, new_password: str
    ) -> tuple[bool, str]:
        """
        Reset password after security answer has been verified.
        Call only after verify_security_answer returns True.
        """
        if len(new_password) < 8:
            return False, "Password must be at least 8 characters."
        try:
            import bcrypt
            pw_hash = bcrypt.hashpw(
                new_password.encode(), bcrypt.gensalt()
            ).decode()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.users
                    SET    password_hash         = %s,
                           force_password_change = FALSE
                    WHERE  username = %s
                    RETURNING user_id
                    """,
                    (pw_hash, username.strip())
                )
                row = cur.fetchone()
            if row:
                AuthService._audit(conn, "PASSWORD_RESET", row[0],
                                   f"Password of @{username.strip()} reset with "
                                   "the security question.", anonymous=True)
            conn.commit()
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def admin_reset_password(
        conn, user_id: int, temp_password: str
    ) -> tuple[bool, str]:
        """
        Admin resets another user's password and sets force_password_change.
        The user will be forced to set a new password on next login.
        """
        ok, err = AuthService.check_can_manage(conn, user_id)
        if not ok:
            return False, err
        if len(temp_password) < 8:
            return False, "Temporary password must be at least 8 characters."
        try:
            import bcrypt
            pw_hash = bcrypt.hashpw(
                temp_password.encode(), bcrypt.gensalt()
            ).decode()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.users
                    SET    password_hash         = %s,
                           force_password_change = TRUE
                    WHERE  user_id = %s
                    """,
                    (pw_hash, user_id)
                )
                if cur.rowcount == 0:
                    return False, "User not found."
            AuthService._audit(conn, "PASSWORD_RESET", user_id,
                               f"MIS reset the password of "
                               f"{AuthService._account_name(conn, user_id)}; "
                               "a new password is required at next sign-in.")
            conn.commit()
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def change_password(
        conn, user_id: int, new_password: str
    ) -> tuple[bool, str]:
        """
        Change password for any user (used by forced-change flow).
        Clears force_password_change flag.
        """
        if len(new_password) < 8:
            return False, "Password must be at least 8 characters."
        try:
            import bcrypt
            pw_hash = bcrypt.hashpw(
                new_password.encode(), bcrypt.gensalt()
            ).decode()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.users
                    SET    password_hash         = %s,
                           force_password_change = FALSE
                    WHERE  user_id = %s
                    """,
                    (pw_hash, user_id)
                )
            AuthService._audit(conn, "PASSWORD_CHANGED", user_id,
                               f"{AuthService._account_name(conn, user_id)} set a new "
                               "password after a reset.")
            conn.commit()
            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def ensure_schema(conn) -> None:
        """Kept for older callers: the whole schema now lives in
        database/schema.py and is created at sign-in."""
        from database.schema import ensure_schema
        ensure_schema(conn)


def _log_failed_attempt(conn, username: str, reason: str) -> None:
    try:
        from services.activity_logger import ActivityLogger
        ActivityLogger.log(
            conn,
            action      = "LOGIN_FAILED",
            entity_type = "SESSION",
            entity_id   = (username or "").strip()[:50],
            description = f"Failed login for '{username}': {reason}.",
            status      = "FAILURE",
            anonymous   = True,
        )
        conn.commit()
    except Exception as exc:
        print(f"[AuthService] Could not log failed attempt: {exc}")


def _recent_failed_attempts(conn, username: str) -> int:
    """
    Count LOGIN_FAILED entries for this exact username within the
    lockout window. Applies equally whether or not the username maps
    to a real account, so it doesn't add a new way to enumerate users.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*)
                FROM   public.activity_log
                WHERE  action        = 'LOGIN_FAILED'
                  AND  entity_id     = %s
                  AND  log_timestamp > NOW() - (%s || ' minutes')::interval
                """,
                (username[:50], LOCKOUT_WINDOW_MINUTES),
            )
            row = cur.fetchone()
            return int(row[0]) if row else 0
    except Exception as exc:
        print(f"[AuthService] Could not check recent failed attempts: {exc}")
        # Fail open on a query error rather than locking everyone out
        # because of an unrelated DB hiccup.
        return 0