"""
Office Portal Window
====================
What MIS, SAO and Registrar accounts see after signing in: their own
office's upload page and their account security settings. Nothing else.

No risk results, no other office's data, no merge or prediction. Those
belong to the Guidance admin's window.
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout,
    QWidget,
)

from services import roles as _roles
from services.auth_service import AuthService
from ui.counselor_window import _Bg

_PAGE_IDX = {"Upload Data": 0, "Settings": 1}


class OfficePortalWindow(_Bg):

    def __init__(self, db_conn=None):
        super().__init__()
        role = _roles.normalize(AuthService.current_role())
        if not _roles.is_office_role(role):
            # The router never sends other roles here; refuse anyway.
            raise PermissionError(
                f"Office portal is for office accounts only (got '{role}').")
        self._db_conn = db_conn
        self._role = role
        self.nav_buttons: dict[str, QPushButton] = {}
        self.setWindowTitle(f"EarlyAlert — {_roles.label(role)} Portal")
        self.resize(1400, 880)
        self._setup_ui()
        self._apply_styles()

    # ── Layout ────────────────────────────────────────────────────────

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_top_bar())

        body = QHBoxLayout()
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(20)
        body.addWidget(self._build_sidebar())

        self.content_area = QFrame()
        self.content_area.setObjectName("contentArea")
        self.content_area.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.content_area.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True)
        content_lo = QVBoxLayout(self.content_area)
        content_lo.setContentsMargins(0, 0, 0, 0)
        self.stacked_widget = QStackedWidget()
        self.stacked_widget.setObjectName("stackedWidget")
        content_lo.addWidget(self.stacked_widget)
        body.addWidget(self.content_area, 1)
        root.addLayout(body, 1)

        from ui.pages.portal_upload_page import PortalUploadPage
        from ui.pages.settings_page import SettingsPage
        # The upload page is fixed to this account's own office.
        self.upload_page = PortalUploadPage(self._role)
        self.settings_page = SettingsPage()   # Security tab only for offices
        for page in (self.upload_page, self.settings_page):
            self.stacked_widget.addWidget(self._scrollable(page))

        self._go("Upload Data")

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("officeTopBar")
        bar.setFixedHeight(52)
        lo = QHBoxLayout(bar)
        lo.setContentsMargins(24, 0, 24, 0)
        lo.setSpacing(14)

        px = QPixmap(
            "assets/images/Cebu_Technological_University_Logo-removebg-preview.png")
        logo = QLabel()
        if not px.isNull():
            logo.setPixmap(px.scaled(
                26, 26, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        logo.setFixedWidth(30)

        name = QLabel("EarlyAlert")
        name.setObjectName("officeSysName")
        pill = QLabel(_roles.label(self._role))
        pill.setObjectName("officeRolePill")
        pill.setFixedHeight(22)
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lo.addWidget(logo)
        lo.addWidget(name)
        lo.addWidget(pill)
        lo.addStretch()

        user = AuthService.current_user() or {}
        user_lbl = QLabel(user.get("full_name", "—"))
        user_lbl.setObjectName("officeUserLbl")
        logout_btn = QPushButton("Sign Out")
        logout_btn.setObjectName("logoutBtn")
        logout_btn.setFixedHeight(28)
        logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        logout_btn.clicked.connect(self._on_logout)
        lo.addWidget(user_lbl)
        lo.addSpacing(8)
        lo.addWidget(logout_btn)
        return bar

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(260)
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(40)
        shadow.setYOffset(10)
        shadow.setColor(QColor(0, 0, 0, 120))
        sidebar.setGraphicsEffect(shadow)

        lo = QVBoxLayout(sidebar)
        lo.setContentsMargins(16, 16, 16, 16)
        lo.setSpacing(10)

        title = QLabel(f"{_roles.label(self._role)} Portal")
        title.setObjectName("systemTitle")
        title.setStyleSheet("#systemTitle { font-size:16px; font-weight:bold; }")
        office = QLabel(_roles.office_for(self._role) or "")
        office.setObjectName("officeName")
        office.setWordWrap(True)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        lo.addWidget(title)
        lo.addWidget(office)
        lo.addWidget(line)

        for section, text, icon, key in (
            ("DATA", "Upload Data", f"assets/icons/{self._role}-portal.svg",
             "Upload Data"),
            ("ACCOUNT", "Settings", "assets/icons/settings-gear.svg", "Settings"),
        ):
            lo.addSpacing(6)
            sec = QLabel(section)
            sec.setObjectName("sectionLabel")
            lo.addWidget(sec)
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setFixedHeight(35)
            btn.setIcon(QIcon(icon))
            btn.clicked.connect(lambda _, k=key: self._go(k))
            self.nav_buttons[key] = btn
            lo.addWidget(btn)

        lo.addStretch()
        note = QLabel(
            "You can upload and manage only your office's data. "
            "The Guidance office combines all offices' data and runs "
            "the risk prediction.")
        note.setObjectName("officeNote")
        note.setWordWrap(True)
        lo.addWidget(note)
        return sidebar

    @staticmethod
    def _scrollable(page: QWidget) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _go(self, key: str):
        for k, btn in self.nav_buttons.items():
            btn.setChecked(k == key)
        self.stacked_widget.setCurrentIndex(_PAGE_IDX[key])

    def _apply_styles(self):
        self.setStyleSheet(self.styleSheet() + """
            #officeTopBar {
                background-color: #13172a;
                border-bottom: 1px solid rgba(255,255,255,0.08);
            }
            #officeSysName {
                color: #e8eaf0; font-size:14px; font-weight:bold;
                background:transparent;
            }
            #officeRolePill {
                color: #60a5fa;
                background: rgba(96,165,250,0.10);
                border: 1px solid rgba(96,165,250,0.28);
                border-radius: 7px;
                font-size: 10px; font-weight:700;
                padding: 2px 9px;
            }
            #officeUserLbl {
                color: rgba(255,255,255,0.45);
                font-size:12px; background:transparent;
            }
            #officeName {
                color: rgba(255,255,255,0.50);
                font-size:11px; background:transparent;
            }
            #officeNote {
                color: rgba(255,255,255,0.38);
                font-size:11px; background:transparent;
            }
        """)

    # ── Sign out ──────────────────────────────────────────────────────

    def _on_logout(self):
        reply = QMessageBox.question(
            self, "Sign Out",
            "Are you sure you want to sign out?\n"
            "You will be returned to the login screen.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        AuthService.logout(self._db_conn)
        self.close()
        # The next person on this computer must not see this office's
        # data left in memory.
        try:
            from services.data_store import DataStore
            DataStore.get().clear_portal(self._role)
        except Exception:
            pass
        from ui.pages.login_dialog import LoginDialog
        from ui.counselor_window import _launch_for_role
        dlg = LoginDialog()
        if dlg.exec() != LoginDialog.DialogCode.Accepted:
            sys.exit(0)
        _launch_for_role(dlg.db_conn)

    def closeEvent(self, event):
        self._bg_timer.stop()
        try:
            from services.data_store import DataStore
            store = DataStore.get()
            for page in (getattr(self, "upload_page", None),):
                if page is not None and hasattr(page, "_on_system_config_updated"):
                    store.remove_listener(page._on_system_config_updated)
        except Exception:
            pass
        super().closeEvent(event)
