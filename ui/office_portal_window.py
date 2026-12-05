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
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QMessageBox,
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

    def _build_sidebar(self) -> QFrame:
        """Same NavSidebar as the Guidance admin window, with this office's
        two pages and its user card (sign-out is in the card)."""
        from ui.components.nav_sidebar import NavSidebar
        nav = NavSidebar(_roles.office_for(self._role) or f"{_roles.label(self._role)} Portal")
        nav.add_section("Data")
        nav.add_item("Upload Data", "Upload Data", "upload")
        nav.add_section("Account")
        nav.add_item("Settings", "Settings", "settings")
        nav.finish()
        nav.item_clicked.connect(self._go)
        self.nav_buttons = nav.buttons
        user = AuthService.current_user() or {}
        nav.set_user(user.get("full_name") or user.get("username") or "User",
                     _roles.label(self._role), self._on_logout)
        return nav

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
                background-color: #FFFFFF;
                border-bottom: 1px solid #E5E7EF;
            }
            #officeSysName {
                color: #374151; font-size:14px; font-weight:bold;
                background:transparent;
            }
            #officeRolePill {
                color: #4F46E5;
                background: rgba(79, 70, 229, 0.1);
                border: 1px solid rgba(79, 70, 229, 0.28);
                border-radius: 7px;
                font-size: 10px; font-weight:700;
                padding: 2px 9px;
            }
            #officeUserLbl {
                color: #6B7280;
                font-size:12px; background:transparent;
            }
            #officeName {
                color: rgba(255, 255, 255, 0.78);
                font-size:11px; background:transparent;
            }
            #officeNote {
                color: rgba(255, 255, 255, 0.72);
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
