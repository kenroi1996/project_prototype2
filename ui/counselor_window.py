"""
Shared window helpers
=====================
_Bg              - plain background widget used by the office window.
_launch_for_role - after sign-in, open the window for the account's role.

(The separate Counselor window was removed: counselors use the Guidance
window, as the "Guidance Admin" actor in the use case design.)
"""
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QPainter


class _Bg(QWidget):
    """
    Counselor-window counterpart to DashboardWindow's AnimatedBackground —
    same soft drifting glow, kept in sync so admin and counselor shells
    don't feel like two different apps. See AnimatedBackground in
    dashboard_window_new.py for the full rationale/comment.
    """

    _COLORS = ["#4F46E5", "#4F46E5", "#16A34A"]

    def __init__(self):
        super().__init__()
        self._t = 0.0
        self._bg_timer = QTimer(self)
        self._bg_timer.timeout.connect(self._tick)
        pass  # flat background: no animation timer

    def _tick(self) -> None:
        self._t += 0.010
        self.update()

    def paintEvent(self, e):
        # Light theme: a flat, calm page background (no animated glow).
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#F5F6FA"))
        painter.end()




def _launch_for_role(db_conn):
    import sys
    from services.auth_service import AuthService as _AS

    # ── Post-login checks (run on every login path) ────────────────────
    # 1. Forced password change (admin reset the account)
    if _AS.needs_password_change(db_conn):
        from ui.dialogs.password_dialogs import ForcePasswordChangeDialog
        uid = int(_AS.current_user_id())
        dlg = ForcePasswordChangeDialog(db_conn, uid)
        if dlg.exec() != ForcePasswordChangeDialog.DialogCode.Accepted:
            sys.exit(0)

    # 2. Security question not yet set — mandatory on first login
    if _AS.needs_security_setup(db_conn):
        from ui.dialogs.password_dialogs import SecuritySetupDialog
        setup = SecuritySetupDialog(db_conn)
        setup.exec()

    # ── Route to the correct window ────────────────────────────────────
    # Guidance accounts (main admin and counselors, the "Guidance Admin"
    # actor) open the main Guidance window. Office accounts open the
    # office portal. Any other or unknown role is refused rather than
    # falling through to either.
    from services import roles as _roles
    role = _roles.normalize(_AS.current_role())

    app = QApplication.instance()
    app._main_window = None

    if _roles.is_guidance_role(role):
        target = "DashboardWindow"
    elif _roles.is_office_role(role):
        target = "OfficePortalWindow"
    else:
        target = None
    print(f"[Routing] current_role='{role}' → {target or 'refused'}")

    if target is None:
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(
            None, "Sign-in not available",
            "This account has no recognised role. Ask the MIS Office "
            "to check it.")
        _AS.logout(db_conn)
        sys.exit(0)

    if target == "OfficePortalWindow":
        from ui.office_portal_window import OfficePortalWindow
        w = OfficePortalWindow(db_conn=db_conn)
    else:
        from ui.dashboard_window_new import DashboardWindow
        w = DashboardWindow(db_conn=db_conn)

    w.show()
    w.raise_()
    w.activateWindow()
    app._main_window = w
    return w