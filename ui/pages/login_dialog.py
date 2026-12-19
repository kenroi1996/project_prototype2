import math

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QFrame, QGraphicsOpacityEffect,
    QMessageBox, QWidget,
)
from PyQt6.QtCore import (
    Qt, QPropertyAnimation, QEasingCurve, QTimer,
    QThread, pyqtSignal, QRectF, QPointF,
)
from PyQt6.QtGui import (
    QFont, QKeyEvent, QPainter, QColor, QPen,
    QPainterPath, QLinearGradient, QRadialGradient, QPixmap,
)



# ── Background auth worker ────────────────────────────────────────────────────

class _AuthWorker(QThread):
    """
    Runs DB connection + AuthService.login() on a background thread so the
    main thread stays free to animate the spinner.
    """
    finished = pyqtSignal(bool, str, object)   # (ok, message, conn)

    def __init__(self, username: str, password: str):
        super().__init__()
        self._username = username
        self._password = password

    def run(self) -> None:
        try:
            from database.connection import get_connection
            conn = get_connection()
            if conn is None:
                import config
                where = (f"Server {config.DB_HOST}:{config.DB_PORT}, database "
                         f"{config.DB_NAME}.")
                if not config.ENV_FOUND:
                    where += f" No settings file found — put a .env at {config.ENV_FILE}."
                self.finished.emit(False, f"Could not connect to the database. {where}", None)
                return

            from services.auth_service import AuthService
            from database.schema import ensure_schema, OldSchemaError
            try:
                ensure_schema(conn)
            except OldSchemaError as exc:
                conn.close()
                self.finished.emit(False, str(exc), None)
                return

            ok, msg = AuthService.login(conn, self._username, self._password)
            self.finished.emit(ok, msg, conn if ok else None)

        except Exception as exc:
            self.finished.emit(False, f"Connection error: {exc}", None)


# ── Spinner widget ────────────────────────────────────────────────────────────

class _Spinner(QWidget):
    """
    Lightweight arc spinner drawn with QPainter.
    Starts/stops cleanly; no external assets required.
    """
    def __init__(self, parent=None, size: int = 22,
                 color: str = "#4F46E5", thickness: int = 3):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._color     = QColor(color)
        self._thickness = thickness
        self._angle     = 0
        self._timer     = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def start(self) -> None:
        self._angle = 0
        self._timer.start(16)   # ~60 fps
        self.show()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 6) % 360
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        pen = QPen(self._color, self._thickness, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        margin = self._thickness
        rect   = QRectF(margin, margin,
                        self.width()  - margin * 2,
                        self.height() - margin * 2)
        p.drawArc(rect, (-self._angle) * 16, 270 * 16)


# ── Password visibility toggle ──────────────────────────────────────────────

class _EyeToggleButton(QPushButton):
    """
    Password-visibility toggle drawn with QPainter instead of an emoji
    glyph (👁 / 🙈). Emoji rendering varies by OS/font and reads as
    informal; a hand-drawn line icon looks consistent everywhere and
    matches the QPainter-only approach already used for _Spinner and
    the ambient background.

    Unchecked (password hidden)  -> plain open-eye icon  ("click to reveal")
    Checked   (password visible) -> eye icon with a slash ("click to hide")
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText("")   # icon-only; no glyph/text drawn by QPushButton

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)   # QSS background/border/hover chrome

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        color = QColor("#111827") if self.underMouse() else QColor(17, 24, 39, 161)
        pen = QPen(color, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        cx, cy   = self.width() / 2, self.height() / 2
        eye_w    = 17.0
        eye_h    = 9.5

        outline = QPainterPath()
        outline.moveTo(cx - eye_w / 2, cy)
        outline.quadTo(cx, cy - eye_h, cx + eye_w / 2, cy)
        outline.quadTo(cx, cy + eye_h, cx - eye_w / 2, cy)
        p.drawPath(outline)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QRectF(cx - 2.1, cy - 2.1, 4.2, 4.2))

        if self.isChecked():
            # Password currently visible — slash through the eye,
            # matching the standard eye / eye-off icon pairing.
            p.setPen(pen)
            p.drawLine(
                QPointF(cx - eye_w / 2 - 1, cy + eye_h / 2 + 1),
                QPointF(cx + eye_w / 2 + 1, cy - eye_h / 2 - 1),
            )

        p.end()


# ── Ambient background ────────────────────────────────────────────────────────

class _AmbientGlow(QWidget):
    """
    Soft, slow-drifting glow behind the login card — three translucent
    blobs in the app's existing accent colors (blue / purple / green,
    same palette as the Analytics page), each following its own gentle
    sine path so they never move in lockstep. Purely decorative and
    intentionally subtle: WA_TransparentForMouseEvents so it never
    intercepts clicks or the frameless-window drag handled by
    LoginDialog itself. No external assets, no WebEngine — same
    QPainter-only approach already used for _Spinner and the
    Municipality Risk Map.
    """

    _COLORS = ["#FFFFFF", "#A5B4FC", "#60A5FA"]   # soft light glows on blue

    def __init__(self, parent=None, radius: int = 20):
        super().__init__(parent)
        self._radius = radius
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)   # ~25 fps — smooth but easy on CPU

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._t += 0.015
        self.update()

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Clip everything to a rounded rect matching the login card so
        # the whole window reads as one cohesive floating panel.
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), self._radius, self._radius)
        p.setClipPath(path)

        # Base panel — same dark-navy family as #loginCard, with a
        # faint diagonal shift so it isn't perfectly flat.
        base = QLinearGradient(0, 0, w, h)
        # Blue backdrop in the sidebar's blue, deepening toward the bottom
        # corner. The login card itself stays white.
        base.setColorAt(0.0, QColor("#4F46E5"))
        base.setColorAt(1.0, QColor("#3730A3"))
        p.fillRect(QRectF(0, 0, w, h), base)

        # Three drifting glow blobs on independent Lissajous-style paths.
        # Additive blending gives the overlaps a soft "light" bloom
        # instead of muddying into grey.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        specs = [
            (0.30, 0.35, 1.00, 0.7, 0.0),
            (0.72, 0.62, 0.80, 1.0, 2.1),
            (0.48, 0.22, 1.30, 0.6, 4.2),
        ]
        for i, (cx, cy, fx, fy, phase) in enumerate(specs):
            dx = math.sin(self._t * fx + phase) * 0.16
            dy = math.cos(self._t * fy + phase) * 0.12
            x  = (cx + dx) * w
            y  = (cy + dy) * h
            r  = min(w, h) * 0.38

            color = QColor(self._COLORS[i % len(self._COLORS)])
            glow  = QColor(color); glow.setAlpha(46)   # soft light glow on blue
            edge  = QColor(color); edge.setAlpha(0)

            grad = QRadialGradient(x, y, r)
            grad.setColorAt(0.0, glow)
            grad.setColorAt(1.0, edge)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawEllipse(QRectF(x - r, y - r, r * 2, r * 2))

        p.end()


# ── Login Dialog ──────────────────────────────────────────────────────────────

class LoginDialog(QDialog):
    """
    Full-screen-style modal login dialog.
    Accepts on successful authentication, rejects if the user closes it.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("EarlyAlert — Login")
        self.setModal(True)
        self.setFixedSize(500, 720)   # wider blue frame around the card
        self.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._conn      = None
        self.db_conn    = None
        self._drag_pos  = None
        self._worker: _AuthWorker | None = None
        self._build_ui()
        self._apply_styles()

        # Ambient animated backdrop — fills the whole dialog, sits behind
        # the card. Not part of the layout (manual geometry) since it's
        # purely decorative and the window is fixed-size.
        self._bg = _AmbientGlow(self, radius=20)
        self._bg.setGeometry(0, 0, 500, 720)
        self._bg.lower()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 40, 40, 40)

        card = QFrame()
        card.setObjectName("loginCard")
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(40, 36, 40, 36)
        layout.setSpacing(0)

        # Close button
        close_row = QHBoxLayout()
        close_row.addStretch()
        self._close_btn = QPushButton("x")
        self._close_btn.setObjectName("loginCloseBtn")
        self._close_btn.setFixedSize(28, 28)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setToolTip("Exit application")
        self._close_btn.clicked.connect(self._on_close_clicked)
        close_row.addWidget(self._close_btn)
        layout.addLayout(close_row)
        layout.addSpacing(4)

        # Logo
        logo_row = QHBoxLayout()
        logo_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo = QLabel()
        logo.setObjectName("loginLogo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = QPixmap("assets/images/Cebu_Technological_University_Logo-removebg-preview.png")
        if not pixmap.isNull():
            pixmap = pixmap.scaledToHeight(
                120, Qt.TransformationMode.SmoothTransformation)
            logo.setPixmap(pixmap)
        else:
            logo.setText("🎓")   # fallback if the file is ever missing/renamed
        logo_row.addWidget(logo)
        layout.addLayout(logo_row)
        layout.addSpacing(12)

        app_name = QLabel("EarlyAlert")
        app_name.setObjectName("loginAppName")
        app_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(app_name)

        tagline = QLabel("Student Risk Prediction System")
        tagline.setObjectName("loginTagline")
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tagline)
        layout.addSpacing(36)

        # Username
        layout.addWidget(self._field_label("Username"))
        layout.addSpacing(6)
        self._username = QLineEdit()
        self._username.setObjectName("loginInput")
        self._username.setPlaceholderText("Enter your username")
        self._username.returnPressed.connect(self._on_login)
        layout.addWidget(self._username)
        layout.addSpacing(16)

        # Password
        layout.addWidget(self._field_label("Password"))
        layout.addSpacing(6)

        pw_row = QHBoxLayout()
        pw_row.setSpacing(0)
        self._password = QLineEdit()
        self._password.setObjectName("loginInput")
        self._password.setPlaceholderText("Enter your password")
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        self._password.returnPressed.connect(self._on_login)

        self._toggle_btn = _EyeToggleButton()
        self._toggle_btn.setObjectName("loginToggleBtn")
        self._toggle_btn.setFixedSize(36, 38)
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.setCheckable(True)
        self._toggle_btn.toggled.connect(self._toggle_password_visibility)
        pw_row.addWidget(self._password)
        pw_row.addWidget(self._toggle_btn)
        layout.addLayout(pw_row)
        layout.addSpacing(10)

        # Error label
        self._error_lbl = QLabel("")
        self._error_lbl.setObjectName("loginError")
        self._error_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_lbl.setWordWrap(True)
        self._error_lbl.hide()
        layout.addWidget(self._error_lbl)
        layout.addSpacing(20)

        # Sign In button + spinner (side by side, centred)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._login_btn = QPushButton("Sign In")
        self._login_btn.setObjectName("loginBtn")
        self._login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._login_btn.setFixedHeight(44)
        self._login_btn.clicked.connect(self._on_login)

        self._spinner = _Spinner(self, size=22, color="#4F46E5", thickness=3)

        btn_row.addWidget(self._login_btn, 1)
        btn_row.addWidget(self._spinner)
        layout.addLayout(btn_row)
        layout.addSpacing(8)

        # Forgot password
        forgot_row = QHBoxLayout()
        forgot_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._forgot_btn = QPushButton("Forgot password?")
        self._forgot_btn.setObjectName("loginForgotBtn")
        self._forgot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._forgot_btn.setFlat(True)
        self._forgot_btn.clicked.connect(self._on_forgot_password)
        forgot_row.addWidget(self._forgot_btn)
        layout.addLayout(forgot_row)
        layout.addStretch()

        # Footer
        footer = QLabel("Cebu Technological University - Daanbantayan Campus")
        footer.setObjectName("loginFooter")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(footer)

    def _field_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("loginFieldLabel")
        return lbl

    def _toggle_password_visibility(self, checked: bool) -> None:
        self._password.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    # ── Loading state ─────────────────────────────────────────────────────────

    def _set_loading(self, loading: bool) -> None:
        """Toggle the busy state: disable inputs and spin the arc."""
        self._login_btn.setEnabled(not loading)
        self._login_btn.setText("Signing in…" if loading else "Sign In")
        self._username.setEnabled(not loading)
        self._password.setEnabled(not loading)
        self._toggle_btn.setEnabled(not loading)
        self._forgot_btn.setEnabled(not loading)
        self._close_btn.setEnabled(not loading)

        if loading:
            self._error_lbl.hide()
            self._spinner.start()
        else:
            self._spinner.stop()

    # ── Exit confirmation ─────────────────────────────────────────────────────

    def _on_close_clicked(self) -> None:
        self._confirm_exit()

    def _confirm_exit(self) -> bool:
        msg = QMessageBox(self)
        msg.setWindowTitle("Exit EarlyAlert")
        msg.setText("Do you want to exit?")
        msg.setInformativeText("Any unsaved data will be lost.")
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        msg.setDefaultButton(QMessageBox.StandardButton.No)
        msg.setStyleSheet("""
            QMessageBox { background-color: #FFFFFF; }
            QMessageBox QLabel {
                color: #374151; font-size: 13px; background: transparent;
            }
            QMessageBox QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px; color: #374151;
                font-size: 12px; font-weight: 600;
                padding: 8px 24px; min-width: 70px;
            }
            QMessageBox QPushButton:hover {
                background-color: #F3F4F8;
            }
            QMessageBox QPushButton[text="Yes"] {
                background-color: rgba(220, 38, 38, 0.15);
                border-color: rgba(220, 38, 38, 0.35); color: #DC2626;
            }
            QMessageBox QPushButton[text="Yes"]:hover {
                background-color: rgba(220, 38, 38, 0.28);
            }
        """)
        if msg.exec() == QMessageBox.StandardButton.Yes:
            self.reject()
            return True
        return False

    # ── Authentication ────────────────────────────────────────────────────────

    def _on_login(self) -> None:

        if self._worker is not None:
            return

        username = self._username.text().strip()
        password = self._password.text()

        if not username:
            self._show_error("Please enter your username.")
            self._username.setFocus()
            return
        if not password:
            self._show_error("Please enter your password.")
            self._password.setFocus()
            return

        self._set_loading(True)

        self._worker = _AuthWorker(username, password)
        self._worker.finished.connect(self._on_auth_finished)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()

    def _clear_worker(self) -> None:
        """Null our reference first, then schedule C++ cleanup."""
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_auth_finished(self, ok: bool, msg: str, conn) -> None:
        self._set_loading(False)

        if ok:
            self.db_conn = conn
            self.accept()
        else:
            self._show_error(msg)
            self._password.clear()
            self._password.setFocus()
            self._shake()

    def _show_error(self, msg: str) -> None:
        self._error_lbl.setText(msg)
        self._error_lbl.show()

    def _shake(self) -> None:
        card = self.findChild(QFrame, "loginCard")
        if card is None:
            return
        orig    = card.pos()
        offsets = [8, -8, 6, -6, 4, -4, 0]

        def _step(i=0):
            if i >= len(offsets):
                card.move(orig)
                return
            card.move(orig.x() + offsets[i], orig.y())
            QTimer.singleShot(40, lambda: _step(i + 1))

        _step()

    # ── Forgot password ───────────────────────────────────────────────────────

    def _on_forgot_password(self) -> None:
        try:
            if self._conn is None:
                from database.connection import get_connection
                self._conn = get_connection()
                if self._conn is None:
                    self._show_error("Could not connect to the database.")
                    return
            from ui.dialogs.password_dialogs import ForgotPasswordDialog
            dlg = ForgotPasswordDialog(self._conn, self)
            if dlg.exec() == ForgotPasswordDialog.DialogCode.Accepted:
                self._error_lbl.setText(
                    "✓  Password reset successfully. Please log in.")
                self._error_lbl.setStyleSheet(
                    "color:#16A34A; font-size:12px; background:transparent;")
                self._error_lbl.show()
        except Exception as e:
            self._show_error(f"Recovery error: {e}")

    # ── Window guards ─────────────────────────────────────────────────────────

    def done(self, r) -> None:
        # Stop the background animation timer once the dialog is
        # accepted/rejected so it doesn't keep ticking after the login
        # screen is gone.
        self._bg.stop()
        super().done(r)

    def closeEvent(self, event) -> None:
        if self.result() == QDialog.DialogCode.Rejected and not self.isVisible():
            super().closeEvent(event)
            return
        event.ignore()
        self._confirm_exit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._confirm_exit()
        else:
            super().keyPressEvent(event)

    # ── Frameless dragging ────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (self._drag_pos is not None
                and event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    # ── Styles ────────────────────────────────────────────────────────────────

    def _apply_styles(self) -> None:
        self.setStyleSheet("""
            LoginDialog { background: transparent; }

            #loginCard {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 20px;
            }

            #loginCloseBtn {
                background: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 7px;
                color: #6B7280;
                font-size: 13px;
                font-weight: bold;
            }
            #loginCloseBtn:hover {
                background: rgba(220, 38, 38, 0.15);
                border-color: rgba(220, 38, 38, 0.35);
                color: #DC2626;
            }

            #loginLogo    {background: transparent; }
            #loginAppName {
                color: #374151; font-size: 26px; font-weight: 800;
                letter-spacing: 1px; background: transparent;
            }
            #loginTagline {
                color: #6B7280;
                font-size: 12px; background: transparent;
            }
            #loginFieldLabel {
                color: #374151;
                font-size: 12px; font-weight: 600; background: transparent;
            }
            #loginInput {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px; color: #111827;
                font-size: 13px; padding: 10px 14px;
                selection-background-color: #4F46E5;
                selection-color: #FFFFFF;
            }
            #loginInput:focus {
                border-color: #4F46E5;
                background-color: rgba(79, 70, 229, 0.07);
            }
            #loginInput:disabled {
                color: #9CA3AF;
                background-color: #FFFFFF;
            }
            #loginToggleBtn {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-left: none;
                border-radius: 0 8px 8px 0;
                color: #4B5563;
                font-size: 14px;
            }
            #loginToggleBtn:hover {
                background-color: #F3F4F8; color: #111827;
            }
            #loginError {
                color: #DC2626; font-size: 12px; background: transparent;
            }
            #loginBtn {
                background-color: #4F46E5;
                border: none; border-radius: 10px;
                color: white; font-size: 14px; font-weight: 700;
                text-align: center; 
            }
            #loginBtn:hover   { background-color: rgba(79, 70, 229, 0.85); }
            #loginBtn:pressed { background-color: rgba(79, 70, 229, 0.7); }
            #loginBtn:disabled {
                background-color: #F3F4F8;
                color: #9CA3AF;
            }
            #loginForgotBtn {
                color: #6B7280;
                font-size: 11px; background: transparent; border: none;
            }
            #loginForgotBtn:hover { color: #4F46E5; }
            #loginFooter {
                color: #9CA3AF;
                font-size: 11px; background: transparent;
            }
        """)